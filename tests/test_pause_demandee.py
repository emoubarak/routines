"""A script that writes {"pause": reason} to bilan.json: successful run, task paused, no new attempt, a single message
that stays as long as the pause lasts."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_routines import TMP, core, sheet  # same sandbox as the suite (systemd faked)


class PauseDemandee(unittest.TestCase):
    def test_script_se_met_en_pause(self):
        for f in ("appels-run", "appels-rep"):
            (TMP / f).unlink(missing_ok=True)
        cmd = ('import json, os; open(os.path.join(os.environ["ROUTINES_PASSAGE"], "bilan.json"), "w")'
               '.write(json.dumps({"pause": "STOPPED: 7% accepted"}))')
        sheet("garde", f'nom = "Garde"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-c", {json.dumps(cmd)}]\n'
                       'reessais = 1\nreessai_min = 7\n')
        try:
            self.assertEqual(core.launch("garde"), 0)
            self.assertEqual(core.read_state()["pauses"]["garde"]["reason"], "STOPPED: 7% accepted")
            d = sorted(core.runs_dir("garde").iterdir())[-1]
            j = json.loads((d / "run.json").read_text())
            self.assertEqual((j["status"], j["pause_requested"]), ("ok", "STOPPED: 7% accepted"))
            self.assertFalse(j.get("retry_minutes"))
            self.assertFalse((TMP / "appels-run").exists() and "garde" in (TMP / "appels-run").read_text())
            self.assertFalse((TMP / "appels-rep").exists())
            t = core.sheet("garde")
            self.assertIn("paused itself", core.message(t, j))
            self.assertEqual(core._kind_of(j), "pause")
            m = {"task": "garde", "run": d.name, "kind": "pause", "at": 0}
            self.assertFalse(core._handled(m, {}))
            core.set_paused("garde", False)
            self.assertTrue(core._handled(m, {}))
        finally:
            core.set_paused("garde", False)


if __name__ == "__main__":
    unittest.main()
