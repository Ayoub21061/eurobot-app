"""Gestion des robots : découverte, état, commandes.

Protocole :
  PAMI -> Pi  (UDP 4211) : STATE;id=1;moteurs=0;obstacle=0;equipe=BLEU;etat=ATTENTE;...
  Pi -> PAMI  (UDP 4210) : EQUIPE:BLEU, START, ABORT, AVANCER, RECULER, GAUCHE, DROITE, STOP
                           SEQ:BLEU:<code>:<vitesse>:A1500,G700   (firmware 2)

Aucune adresse IP n'est écrite ici : un robot existe dès qu'il envoie son
premier message, et on lui répond à l'adresse d'où il vient d'écrire.
"""
import asyncio
import time
from collections import deque

from .sequences import EQUIPES, Sequences, code, message

PORT_CMD = 4210
PORT_TELEM = 4211
DELAI_DECONNEXION = 2.0   # s sans message = déconnecté
ESSAIS = 15               # nombre max d'envois d'une commande
PAUSE_ESSAI = 0.1         # s entre deux envois
PAUSE_ECHEC = 5.0         # s avant de réessayer une synchronisation refusée
DISTANCE_SUSPECTE = 2     # cm : en dessous, le capteur est sans doute mal câblé

MOUVEMENTS = ("AVANCER", "RECULER", "GAUCHE", "DROITE", "STOP")
ETATS_ACTIFS = ("EN_COURS", "CONTOURNEMENT")


def lire_telemetrie(data: bytes):
    """Transforme 'STATE;id=1;...' en dictionnaire, ou None si invalide."""
    texte = data.decode(errors="ignore").strip()
    if not texte.startswith("STATE;"):
        return None
    champs = dict(m.split("=", 1) for m in texte.split(";")[1:] if "=" in m)
    try:
        champs["id"] = int(champs["id"])
    except (KeyError, ValueError):
        return None
    return champs


def _entier(valeur):
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return None


class Robot:
    def __init__(self, rid, sequences):
        self.id = rid
        self.sequences = sequences
        self.prochain_essai = 0.0
        self.adresse = None
        self.champs = {}
        self.vu = 0.0
        self.messages = 0           # nombre de télémétries reçues
        self.sources = {}           # adresse -> dernier message (détecte 2 cartes avec le même ID)
        self.equipe_voulue = None   # choix fait dans l'application
        self.redemarrages = 0
        self.etait_connecte = False
        self.tache = None           # commande en cours d'envoi

    @property
    def nom(self):
        return f"PAMI {self.id}"

    @property
    def connecte(self):
        return time.monotonic() - self.vu < DELAI_DECONNEXION

    @property
    def etat(self):
        return self.champs.get("etat", "ATTENTE")

    @property
    def equipe(self):
        e = self.champs.get("equipe")
        return e if e in EQUIPES else None

    @property
    def actif(self):
        return self.etat in ETATS_ACTIFS

    @property
    def id_en_double(self):
        limite = time.monotonic() - DELAI_DECONNEXION
        return sum(t > limite for t in self.sources.values()) > 1

    @property
    def programmable(self):
        """Firmware 2 ou plus : accepte les séquences envoyées par le Pi."""
        return (_entier(self.champs.get("fw")) or 1) >= 2

    def sequence_a_jour(self, equipe):
        cle = {"BLEU": "sb", "JAUNE": "sj"}[equipe]
        return self.champs.get(cle) == code(self.sequences.lire(self.id)[equipe])

    def distance(self, cle):
        d = _entier(self.champs.get(cle))
        return None if d is None or d >= 999 else d

    def blocages(self):
        """Raisons qui empêchent de lancer ce robot."""
        if not self.connecte:
            return ["Déconnecté"]
        raisons = []
        if self.id_en_double:
            raisons.append(f"Deux cartes utilisent l'ID {self.id}")
        if self.equipe is None:
            raisons.append("Choisis une équipe")
        elif self.equipe_voulue and self.equipe != self.equipe_voulue:
            raisons.append("Changement d'équipe en cours")
        elif self.programmable and not self.sequence_a_jour(self.equipe):
            raisons.append("Envoi de la séquence")
        return raisons

    def alertes(self):
        """Points à vérifier, qui n'empêchent pas de lancer."""
        if not self.connecte:
            return []
        a = []
        for cle, cote in (("dg", "gauche"), ("dd", "droit")):
            d = self.distance(cle)
            if d is not None and d < DISTANCE_SUSPECTE:
                a.append(f"Capteur {cote} suspect ({d} cm)")
        if self.champs.get("bord") == "1":
            a.append("Switch de bord enfoncé")
        return a

    def vue(self):
        """Ce que l'interface affiche."""
        blocages = self.blocages()
        return {
            "id": self.id, "nom": self.nom,
            "ip": self.adresse[0] if self.adresse else None,
            "connecte": self.connecte,
            "moteurs": self.champs.get("moteurs") == "1",
            "obstacle": self.champs.get("obstacle") == "1",
            "gauche": self.distance("dg"), "droite": self.distance("dd"),
            "equipe": self.equipe, "equipe_voulue": self.equipe_voulue,
            "etat": self.etat, "etape": self.champs.get("etape", "0/0"),
            "actif": self.actif, "rssi": _entier(self.champs.get("rssi")),
            "redemarrages": self.redemarrages,
            "programmable": self.programmable,
            "sequences": self.sequences.lire(self.id),
            "blocages": blocages, "alertes": self.alertes(),
            "pret": not blocages and not self.actif,
        }


class Gestionnaire(asyncio.DatagramProtocol):
    def __init__(self, sequences=None):
        self.sequences = sequences or Sequences()
        self.robots = {}
        self.journal = deque(maxlen=50)
        self.transport = None
        if self.sequences.erreur:
            self.noter(self.sequences.erreur, "erreur")

    # ---------- réseau ----------
    async def demarrer(self, hote="0.0.0.0", port=PORT_TELEM):
        boucle = asyncio.get_running_loop()
        await boucle.create_datagram_endpoint(lambda: self, local_addr=(hote, port))
        self._surveillance = asyncio.create_task(self._surveiller())

    def connection_made(self, transport):
        self.transport = transport

    def error_received(self, exc):
        pass   # robot éteint : la déconnexion est détectée par le délai

    def datagram_received(self, data, adresse):
        champs = lire_telemetrie(data)
        if champs is None:
            return
        rid = champs["id"]
        robot = self.robots.get(rid)
        if robot is None:
            robot = self.robots[rid] = Robot(rid, self.sequences)
        maintenant = time.monotonic()

        avant, apres = _entier(robot.champs.get("up")), _entier(champs.get("up"))
        if avant is not None and apres is not None and apres < avant and not robot.id_en_double:
            robot.redemarrages += 1
            self.noter(f"{robot.nom} a redémarré", "alerte")
        if robot.etat != champs.get("etat") and robot.messages:
            niveau = "erreur" if champs.get("etat") == "BLOQUE" else "info"
            self.noter(f"{robot.nom} : {robot.etat} → {champs.get('etat')}", niveau)

        robot.adresse = adresse
        robot.sources = {a: t for a, t in robot.sources.items() if maintenant - t < 10}
        robot.sources[adresse] = maintenant
        robot.champs = champs
        robot.vu = maintenant
        robot.messages += 1
        if not robot.etait_connecte:
            robot.etait_connecte = True
            self.noter(f"{robot.nom} connecté ({adresse[0]})", "ok")

    def envoyer(self, robot, message):
        if robot.adresse is None or self.transport is None:
            return
        ip, port = robot.adresse
        # Vrai robot : port 4210. Simulateur local : port d'où il écrit.
        cible = (ip, port if ip.startswith("127.") else PORT_CMD)
        self.transport.sendto(message.encode(), cible)

    async def _surveiller(self):
        while True:
            await asyncio.sleep(0.25)
            for r in list(self.robots.values()):
                if r.etait_connecte and not r.connecte:
                    r.etait_connecte = False
                    self.noter(f"{r.nom} déconnecté", "erreur")
                self._synchroniser(r)

    def _synchroniser(self, r):
        """Redonne au robot ce qui lui manque : après un redémarrage, il a oublié
        son équipe et ses séquences ; après une modification, il a l'ancienne."""
        if (not r.connecte or r.actif or r.id_en_double or time.monotonic() < r.prochain_essai
                or (r.tache and not r.tache.done())):
            return
        if r.programmable:
            for e in EQUIPES:
                if not r.sequence_a_jour(e):
                    self._commande(r, message(e, self.sequences.lire(r.id)[e]),
                                   lambda x, e=e: x.sequence_a_jour(e), f"séquence {e}")
                    return
        if r.equipe_voulue and r.equipe != r.equipe_voulue:
            self._envoyer_equipe(r)

    # ---------- commandes confirmées ----------
    def _commande(self, robot, message, confirmee, libelle, minimum=1):
        """Renvoie le message jusqu'à ce que la télémétrie prouve qu'il est appliqué.

        Une nouvelle commande annule la précédente : un ABORT ne peut donc pas
        être suivi d'un START encore en train d'être renvoyé.
        """
        if robot.tache and not robot.tache.done():
            robot.tache.cancel()
        robot.tache = asyncio.create_task(
            self._confirmer(robot, message, confirmee, libelle, minimum))
        return robot.tache

    async def _confirmer(self, robot, message, confirmee, libelle, minimum):
        depart = robot.messages
        for essai in range(1, ESSAIS + 1):
            self.envoyer(robot, message)
            await asyncio.sleep(PAUSE_ESSAI)
            if essai >= minimum and robot.messages > depart and confirmee(robot):
                return True
        robot.prochain_essai = time.monotonic() + PAUSE_ECHEC
        self.noter(f"{robot.nom} n'a pas confirmé : {libelle}", "erreur")
        return False

    def _envoyer_equipe(self, robot):
        e = robot.equipe_voulue
        return self._commande(robot, f"EQUIPE:{e}", lambda r: r.equipe == e, f"équipe {e}")

    def _choisis(self, rid):
        if rid is None:
            return list(self.robots.values())
        return [self.robots[rid]] if rid in self.robots else []

    def choisir_equipe(self, equipe, rid=None):
        if equipe not in EQUIPES:
            return
        for r in self._choisis(rid):
            if r.actif:
                self.noter(f"{r.nom} roule : équipe inchangée", "alerte")
                continue
            r.equipe_voulue = equipe
            if r.connecte:
                self._envoyer_equipe(r)

    def lancer(self, rid=None):
        prets = [r for r in self._choisis(rid) if not r.blocages() and not r.actif]
        if not prets:
            self.noter("Aucun robot prêt à partir", "alerte")
            return []
        for r in prets:
            self._commande(r, "START", lambda x: x.actif, "départ")
        self.noter("Départ : " + ", ".join(f"{r.nom} ({r.equipe})" for r in prets), "ok")
        return [r.id for r in prets]

    def arreter(self, rid=None):
        for r in self._choisis(rid):
            self.envoyer(r, "STOP")
            self._commande(r, "ABORT", lambda x: not x.actif, "arrêt", minimum=3)
        self.noter("Arrêt demandé", "alerte")

    def deplacer(self, rid, mouvement):
        """Pilotage manuel. Le robot s'arrête seul 600 ms après le dernier ordre."""
        r = self.robots.get(rid)
        if r and mouvement in MOUVEMENTS and not r.actif:
            self.envoyer(r, mouvement)

    def enregistrer_sequences(self, rid, seqs, tous=False):
        rids = sorted({rid, *self.robots}) if tous else [rid]
        self.sequences.enregistrer(rids, seqs)
        for i in rids:
            if i in self.robots:
                self.robots[i].prochain_essai = 0.0
                self._synchroniser(self.robots[i])
        self.noter("Séquences enregistrées : " + ", ".join(f"PAMI {i}" for i in rids), "ok")

    def oublier(self, rid):
        r = self.robots.get(rid)
        if r and not r.connecte:
            if r.tache:
                r.tache.cancel()
            del self.robots[rid]

    # ---------- interface ----------
    def noter(self, texte, niveau="info"):
        self.journal.appendleft({"h": time.strftime("%H:%M:%S"), "texte": texte, "niveau": niveau})
        print(f"[{niveau}] {texte}", flush=True)

    def vue(self):
        return {"robots": [self.robots[i].vue() for i in sorted(self.robots)],
                "journal": list(self.journal)}
