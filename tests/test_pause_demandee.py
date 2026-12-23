"""A script that writes {"pause": reason} to bilan.json: successful run, task paused, no new attempt, a single message
that stays as long as the pause lasts."""
import json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_routines import TMP, fiche, routines  # same sandbox as the suite (systemd faked)


class PauseDemandee(unittest.TestCase):
    def test_script_se_met_en_pause(self):
        for f in ("appels-run", "appels-rep"):
            (TMP / f).unlink(missing_ok=True)
        cmd = ('import json, os; open(os.path.join(os.environ["ROUTINES_PASSAGE"], "bilan.json"), "w")'
               '.write(json.dumps({"pause": "STOPPED: 7% accepted"}))')
        fiche("garde", f'nom = "Garde"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-c", {json.dumps(cmd)}]\n'
                       'reessais = 1\nreessai_min = 7\n')
        try:
            self.assertEqual(routines.lancer("garde"), 0)
            self.assertEqual(routines.etat()["pauses"]["garde"]["raison"], "STOPPED: 7% accepted")
            d = sorted(routines.dossier_passages("garde").iterdir())[-1]
            j = json.loads((d / "passage.json").read_text())
            self.assertEqual((j["statut"], j["pause_demandee"]), ("ok", "STOPPED: 7% accepted"))
            self.assertFalse(j.get("reessai_min"))
            self.assertFalse((TMP / "appels-run").exists() and "garde" in (TMP / "appels-run").read_text())
            self.assertFalse((TMP / "appels-rep").exists())
            t = routines.fiche("garde")
            self.assertIn("paused itself", routines.message(t, j))
            self.assertEqual(routines._genre(j), "pause")
            m = {"tache": "garde", "passage": d.name, "genre": "pause", "at": 0}
            self.assertFalse(routines._traite(m, {}))
            routines.mettre_en_pause("garde", False)
            self.assertTrue(routines._traite(m, {}))
        finally:
            routines.mettre_en_pause("garde", False)


if __name__ == "__main__":
    unittest.main()
