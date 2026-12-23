""""Failures over 7 days" counts 7 real days, not the last 300 runs.

A task that runs every 15 min (400 successful runs over about 4 days) must not push another task's 5-day-old failure
out of the window (routines.passages_fenetre, merged in serveur.etat).
Same sandbox as test_routines (systemd faked): python3 -I -m unittest discover -s tests"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_routines import TMP, routines, serveur  # noqa: E402


def faux_passage(ident, debut, statut):
    horodatage = time.strftime("%Y%m%d-%H%M%S", time.localtime(debut))
    d = routines.dossier_passages(ident) / horodatage
    d.mkdir(parents=True, exist_ok=True)
    (d / "passage.json").write_text(__import__("json").dumps(
        {"tache": ident, "passage": horodatage, "nom": ident, "statut": statut, "debut": debut}))


class Fenetre7Jours(unittest.TestCase):
    def setUp(self):
        maintenant = time.time()
        # fast task: 400 successes every 15 min, the oldest about 4.2 days ago
        for i in range(400):
            faux_passage("rapide", maintenant - i * 900, "ok")
        # another task failed 5 days ago, neither settled nor hidden
        faux_passage("lente", maintenant - 5 * 86400, "echec")
        # etat() reads the systemd inventory: replaced (as in test_routines.Serveur)
        self._lu = serveur.inventaire
        serveur.inventaire = lambda frais=False: {"minuteurs": [], "crontab": [], "agents": [], "hermes": [],
                                                 "lu": time.time()}

    def tearDown(self):
        serveur.inventaire = self._lu
        for ident in ("rapide", "lente"):
            import shutil
            shutil.rmtree(routines.dossier_passages(ident), ignore_errors=True)

    def test_echec_vieux_de_5_jours_rest_e_dans_compteurs_alertes(self):
        e = serveur.etat(frais=True)
        self.assertGreaterEqual(e["compteurs"]["alertes"], 1,
                                "the 5-day-old failure must stay in Needs you")
        ouverts = [j for j in e["passages"] if j["tache"] == "lente" and j["statut"] in routines.ECHECS
                   and not j.get("regle")]
        self.assertTrue(ouverts)

    def test_etat_reste_sous_200_ms(self):
        debut = time.time()
        serveur.etat(frais=True)
        self.assertLess(time.time() - debut, 0.2, "the page reads /api/etat every 10 s")

    def test_fenetre_couvre_7_jours_tous_passages(self):
        pas = routines.passages_fenetre(time.time() - 7 * 86400)
        self.assertIn(("lente", "echec"), {(j["tache"], j["statut"]) for j in pas})
        self.assertTrue(any(j["tache"] == "rapide" for j in pas))


if __name__ == "__main__":
    unittest.main()