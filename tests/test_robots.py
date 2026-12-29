"""python3 -m unittest discover tests"""
import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from eurobot.robots import Gestionnaire, lire_telemetrie   # noqa: E402
from simulateur import creer   # noqa: E402

PORT = 14211


async def attendre(condition, delai=4):
    for _ in range(int(delai / 0.02)):
        if condition():
            return True
        await asyncio.sleep(0.02)
    return False


class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.g = Gestionnaire()
        await self.g.demarrer("127.0.0.1", PORT)
        self.faux = []

    async def asyncTearDown(self):
        self.g._surveillance.cancel()
        for f in self.faux:
            f.tache.cancel()
            f.transport.close()
        self.g.transport.close()
        await asyncio.sleep(0.05)

    async def pami(self, rid, **k):
        f = await creer(rid, PORT, **k)
        self.faux.append(f)
        self.assertTrue(await attendre(lambda: rid in self.g.robots))
        return f

    def test_messages_invalides(self):
        for m in (b"", b"bonjour", b"STATE;id=abc", b"STATE;moteurs=1", b"\xff\xfe"):
            self.assertIsNone(lire_telemetrie(m))

    async def test_decouverte_sans_configuration(self):
        for i in (1, 2, 7):
            await self.pami(i)
        self.assertEqual([r["id"] for r in self.g.vue()["robots"]], [1, 2, 7])

    async def test_equipes_differentes_et_depart_ensemble(self):
        a, b = await self.pami(1), await self.pami(2)
        self.g.choisir_equipe("BLEU", 1)
        self.g.choisir_equipe("JAUNE", 2)
        self.assertTrue(await attendre(lambda: all(r["pret"] for r in self.g.vue()["robots"])))
        self.assertEqual((a.equipe, b.equipe), ("BLEU", "JAUNE"))
        self.assertEqual(self.g.lancer(), [1, 2])
        self.assertTrue(await attendre(lambda: a.etat == b.etat == "EN_COURS", 0.1))
        self.assertTrue(await attendre(lambda: a.etat == b.etat == "TERMINE", 6))
        self.assertEqual((a.departs, b.departs), (1, 1))

    async def test_pas_de_depart_sans_equipe(self):
        f = await self.pami(1)
        self.assertEqual(self.g.lancer(), [])
        await asyncio.sleep(0.3)
        self.assertEqual(f.departs, 0)

    async def test_commandes_malgre_40_pourcent_de_pertes(self):
        f = await self.pami(1, pertes=0.4)
        self.g.choisir_equipe("BLEU", 1)
        self.assertTrue(await attendre(lambda: self.g.vue()["robots"][0]["pret"]))
        self.g.lancer()
        self.assertTrue(await attendre(lambda: f.etat == "EN_COURS", 1.5))

    async def test_arret_juste_apres_depart(self):
        f = await self.pami(1)
        self.g.choisir_equipe("BLEU")
        await attendre(lambda: self.g.vue()["robots"][0]["pret"])
        self.g.lancer()
        self.g.arreter()
        await asyncio.sleep(1)
        self.assertEqual(f.etat, "ATTENTE")

    async def test_equipe_rendue_apres_redemarrage(self):
        f = await self.pami(1)
        self.g.choisir_equipe("JAUNE", 1)
        await attendre(lambda: f.equipe == "JAUNE")
        await asyncio.sleep(1.3)
        f.redemarrer()
        self.assertTrue(await attendre(lambda: f.equipe == "JAUNE"))
        self.assertEqual(self.g.robots[1].redemarrages, 1)

    async def test_deux_cartes_meme_id(self):
        await self.pami(1)
        await self.pami(1)
        self.assertTrue(await attendre(lambda: self.g.robots[1].id_en_double))
        self.assertFalse(self.g.robots[1].vue()["pret"])

    async def test_deconnexion_puis_oubli(self):
        f = await self.pami(1)
        self.g.oublier(1)
        self.assertIn(1, self.g.robots)
        f.tache.cancel()
        self.assertTrue(await attendre(lambda: not self.g.robots[1].connecte))
        self.g.oublier(1)
        self.assertNotIn(1, self.g.robots)

    async def test_capteur_suspect_signale(self):
        await self.pami(2, panne=True)
        self.assertIn("Capteur droit suspect (1 cm)", self.g.robots[2].alertes())

    async def test_pilotage_manuel_ignore_pendant_sequence(self):
        f = await self.pami(1)
        self.g.deplacer(1, "AVANCER")
        self.assertTrue(await attendre(lambda: "AVANCER" in f.recus))
        self.g.choisir_equipe("BLEU")
        await attendre(lambda: self.g.vue()["robots"][0]["pret"])
        self.g.lancer()
        await attendre(lambda: self.g.robots[1].actif)
        f.recus.clear()
        self.g.deplacer(1, "RECULER")
        await asyncio.sleep(0.2)
        self.assertNotIn("RECULER", f.recus)


if __name__ == "__main__":
    unittest.main()
