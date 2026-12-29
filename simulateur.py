"""Faux PAMI, pour tester l'application sans matériel (sur Mac ou sur le Pi).

  python3 simulateur.py                 2 robots
  python3 simulateur.py --robots 4      4 robots
  python3 simulateur.py --pertes 0.3    30 % des messages perdus
  python3 simulateur.py --ancien 1      robot 1 avec l'ancien firmware
  python3 simulateur.py --panne 2       capteur droit du robot 2 bloqué à 1 cm

Reproduit le comportement du firmware : séquences, contournement, blocage.
"""
import argparse
import asyncio
import random
import time

DEPART = {"BLEU": [("AVANCER", 1.5), ("GAUCHE", 1.5), ("AVANCER", 1.0)],
          "JAUNE": [("RECULER", 1.5), ("DROITE", 1.5), ("RECULER", 1.0)]}
NOMS = {"A": "AVANCER", "R": "RECULER", "G": "GAUCHE", "D": "DROITE", "P": "STOP"}


class FauxPami(asyncio.DatagramProtocol):
    def __init__(self, rid, pertes=0.0, panne=False, ancien=False):
        self.ancien = ancien
        self.id, self.pertes, self.panne = rid, pertes, panne
        self.recus = []
        self.redemarrer()

    def redemarrer(self):
        self.debut = time.monotonic()
        self.equipe, self.etat = "AUCUNE", "ATTENTE"
        self.idx, self.reste, self.detours, self.reste_detour = 0, 0.0, 0, 0.0
        self.manuel, self.manuel_t = "STOP", 0.0
        self.departs = 0
        self.seq = dict(DEPART)
        self.codes = {"BLEU": "0", "JAUNE": "0"}

    def connection_made(self, t):
        self.transport = t

    def error_received(self, e):
        pass

    def datagram_received(self, data, _):
        if random.random() < self.pertes:
            return
        c = data.decode().strip()
        self.recus.append(c)
        actif = self.etat in ("EN_COURS", "CONTOURNEMENT")
        if c.startswith("EQUIPE:"):
            if not actif and c[7:] in DEPART:
                self.equipe = c[7:]
        elif c.startswith("SEQ:"):
            if not actif and not self.ancien:
                _, e, code, _, etapes = c.split(":")
                self.seq[e] = [(NOMS[x[0]], int(x[1:]) / 1000) for x in etapes.split(",")]
                self.codes[e] = code
        elif c == "START":
            if not actif and self.equipe in DEPART:
                self.etat, self.idx, self.detours = "EN_COURS", 0, 0
                self.reste = self.seq[self.equipe][0][1]
                self.departs += 1
        elif c == "ABORT":
            self.etat, self.idx = "ATTENTE", 0
        else:
            self.manuel, self.manuel_t = c, time.monotonic()

    def avancer_temps(self, dt):
        if self.etat == "EN_COURS":
            seq = self.seq[self.equipe]
            if seq[self.idx][0] == "AVANCER" and self.panne:
                if self.detours >= 3:
                    self.etat = "BLOQUE"
                else:
                    self.detours += 1
                    self.etat, self.reste_detour = "CONTOURNEMENT", 3.0
                return
            self.reste -= dt
            if self.reste <= 0:
                self.idx += 1
                if self.idx >= len(seq):
                    self.etat = "TERMINE"
                else:
                    self.reste = seq[self.idx][1]
        elif self.etat == "CONTOURNEMENT":
            self.reste_detour -= dt
            if self.reste_detour <= 0:
                self.etat = "EN_COURS"

    def message(self):
        actif = self.etat in ("EN_COURS", "CONTOURNEMENT")
        manuel = time.monotonic() - self.manuel_t < 0.6 and self.manuel != "STOP"
        n = len(self.seq.get(self.equipe, []))
        fw2 = "" if self.ancien else f";fw=2;sb={self.codes['BLEU']};sj={self.codes['JAUNE']}"
        dg = random.randint(80, 110)
        dd = 1 if self.panne else random.randint(80, 110)
        return (f"STATE;id={self.id};moteurs={int(actif or manuel)};obstacle={int(self.panne)};"
                f"equipe={self.equipe};etat={self.etat};etape={self.idx + 1 if actif else 0}/{n};"
                f"dg={dg};dd={dd};bord=0;up={int(time.monotonic() - self.debut)};"
                f"rssi={random.randint(-58, -48)}{fw2}")

    async def vivre(self):
        prochain = 0.0
        while True:
            await asyncio.sleep(0.02)
            self.avancer_temps(0.02)
            if time.monotonic() >= prochain:
                prochain = time.monotonic() + 0.2
                if random.random() >= self.pertes:
                    self.transport.sendto(self.message().encode())


async def creer(rid, port=4211, **k):
    _, p = await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: FauxPami(rid, **k), remote_addr=("127.0.0.1", port))
    p.tache = asyncio.create_task(p.vivre())
    return p


async def principal():
    a = argparse.ArgumentParser()
    a.add_argument("--robots", type=int, default=2)
    a.add_argument("--pertes", type=float, default=0.0)
    a.add_argument("--panne", type=int, default=0, help="ID du robot au capteur défectueux")
    a.add_argument("--ancien", type=int, default=0, help="ID du robot avec l'ancien firmware")
    a.add_argument("--port", type=int, default=4211)
    a = a.parse_args()
    robots = [await creer(i, a.port, pertes=a.pertes, panne=(i == a.panne), ancien=(i == a.ancien))
              for i in range(1, a.robots + 1)]
    print(f"{a.robots} faux PAMI en marche. Ctrl+C pour arrêter.")
    await asyncio.gather(*(r.tache for r in robots))


if __name__ == "__main__":
    try:
        asyncio.run(principal())
    except KeyboardInterrupt:
        pass
