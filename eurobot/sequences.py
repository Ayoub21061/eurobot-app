"""Séquences BLEU et JAUNE de chaque PAMI, enregistrées dans un fichier.

Le fichier du Pi est la seule référence : chaque séquence a un code calculé sur
son contenu, le PAMI renvoie le code de celle qu'il a en mémoire, et le Pi la
renvoie tant que les deux diffèrent.
"""
import copy
import json
import os
import zlib
from pathlib import Path

FICHIER = Path(__file__).parent.parent / "donnees" / "sequences.json"
EQUIPES = ("BLEU", "JAUNE")
LETTRES = {"AVANCER": "A", "RECULER": "R", "GAUCHE": "G", "DROITE": "D", "PAUSE": "P"}
MAX_ETAPES = 20                       # doit rester égal à MAX_ETAPES du firmware
DUREE_MIN, DUREE_MAX = 100, 20000     # ms
VITESSE_MIN, VITESSE_MAX = 30, 255

DEFAUT = {
    "BLEU": {"vitesse": 60, "etapes": [["AVANCER", 1500], ["GAUCHE", 1500], ["AVANCER", 1000]]},
    "JAUNE": {"vitesse": 60, "etapes": [["RECULER", 1500], ["DROITE", 1500], ["RECULER", 1000]]},
}


def _entier_dans(v, mini, maxi):
    return isinstance(v, int) and not isinstance(v, bool) and mini <= v <= maxi


def verifier(seqs):
    """Renvoie une copie propre, ou lève ValueError avec un message lisible."""
    propre = {}
    for e in EQUIPES:
        s = seqs.get(e) if isinstance(seqs, dict) else None
        if not isinstance(s, dict) or not isinstance(s.get("etapes"), list):
            raise ValueError(f"{e} : séquence manquante")
        if not _entier_dans(s.get("vitesse"), VITESSE_MIN, VITESSE_MAX):
            raise ValueError(f"{e} : la vitesse doit être entre {VITESSE_MIN} et {VITESSE_MAX}")
        if not 1 <= len(s["etapes"]) <= MAX_ETAPES:
            raise ValueError(f"{e} : il faut entre 1 et {MAX_ETAPES} étapes")
        for i, etape in enumerate(s["etapes"], 1):
            if (not isinstance(etape, (list, tuple)) or len(etape) != 2
                    or etape[0] not in list(LETTRES)
                    or not _entier_dans(etape[1], DUREE_MIN, DUREE_MAX)):
                raise ValueError(f"{e}, étape {i} : mouvement ou durée incorrect")
        propre[e] = {"vitesse": s["vitesse"], "etapes": [list(x) for x in s["etapes"]]}
    return propre


def _contenu(seq):
    return f"{seq['vitesse']}:" + ",".join(f"{LETTRES[m]}{d}" for m, d in seq["etapes"])


def code(seq):
    return f"{zlib.crc32(_contenu(seq).encode()):08x}"


def message(equipe, seq):
    return f"SEQ:{equipe}:{code(seq)}:{_contenu(seq)}"


class Sequences:
    def __init__(self, fichier=FICHIER):
        self.fichier = Path(fichier)
        self.par_robot = {}
        self.erreur = None
        try:
            brut = json.loads(self.fichier.read_text(encoding="utf-8"))
            self.par_robot = {int(i): verifier(s) for i, s in brut.items()}
        except FileNotFoundError:
            pass
        except (ValueError, AttributeError, OSError) as e:
            self.erreur = f"{self.fichier.name} illisible, séquences de départ utilisées ({e})"

    def lire(self, rid):
        return self.par_robot.get(rid, DEFAUT)

    def enregistrer(self, rids, seqs):
        propre = verifier(seqs)
        nouveau = {**self.par_robot, **{r: copy.deepcopy(propre) for r in rids}}
        self.fichier.parent.mkdir(parents=True, exist_ok=True)
        # Écriture dans un fichier à part puis remplacement : une coupure de
        # courant ne peut pas laisser un fichier à moitié écrit.
        temp = self.fichier.with_suffix(".tmp")
        with open(temp, "w", encoding="utf-8") as f:
            json.dump({str(k): nouveau[k] for k in sorted(nouveau)}, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, self.fichier)
        self.par_robot = nouveau
