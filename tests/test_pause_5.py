"""A paused task gets neither a new attempt nor a catch-up."""
import json, sys, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_routines import TMP, fiche, routines  # same sandbox as the suite (systemd faked)


class PauseRespectee(unittest.TestCase):
    def test_pas_de_reessai_en_pause(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        fiche("pausee", 'nom = "Paused"\nquand = "daily"\nmoteur = "script"\ncommande = ["false"]\nreessais = 1\nreessai_min = 7\n')
        routines.mettre_en_pause("pausee", True)
        try:
            t = routines.fiche("pausee")
            self.assertIsNone(routines.programmer_reessai(t, {"statut": "echec", "par": "minuteur"}))
            self.assertFalse((TMP / "appels-run").exists() and "pausee" in (TMP / "appels-run").read_text())
        finally:
            routines.mettre_en_pause("pausee", False)

    def test_pas_de_rattrapage_en_pause(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        fiche("coupee2", 'nom = "Cut 2"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        d = routines.dossier_passages("coupee2") / "20990101-000000"
        d.mkdir(parents=True, exist_ok=True)
        (d / "passage.json").write_text(json.dumps({"tache": "coupee2", "passage": d.name, "statut": "interrompu",
                                                     "debut": time.time() - 600, "nom": "Cut 2"}))
        routines.mettre_en_pause("coupee2", True)
        try:
            self.assertNotIn("coupee2", routines.rattraper())
        finally:
            routines.mettre_en_pause("coupee2", False)
        self.assertIn("coupee2", routines.rattraper())   # without the pause it is caught up


if __name__ == "__main__":
    unittest.main()
