"""A paused task gets neither a new attempt nor a catch-up."""
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_routines import TMP, core, sheet  # same sandbox as the suite (systemd faked)


class PauseRespectee(unittest.TestCase):
    def test_pas_de_reessai_en_pause(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        sheet("pausee", 'nom = "Paused"\nquand = "daily"\nmoteur = "script"\ncommande = ["false"]\nreessais = 1\nreessai_min = 7\n')
        core.set_paused("pausee", True)
        try:
            t = core.sheet("pausee")
            self.assertIsNone(core.schedule_retry(t, {"status": "echec", "by": "minuteur"}))
            self.assertFalse((TMP / "appels-run").exists() and "pausee" in (TMP / "appels-run").read_text())
        finally:
            core.set_paused("pausee", False)

    def test_pas_de_rattrapage_en_pause(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        sheet("coupee2", 'nom = "Cut 2"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        d = core.runs_dir("coupee2") / "20990101-000000"
        d.mkdir(parents=True, exist_ok=True)
        (d / "run.json").write_text(json.dumps({"task": "coupee2", "run": d.name, "status": "interrompu",
                                                     "started": time.time() - 600, "name": "Cut 2"}))
        core.set_paused("coupee2", True)
        try:
            self.assertNotIn("coupee2", core.catch_up())
        finally:
            core.set_paused("coupee2", False)
        self.assertIn("coupee2", core.catch_up())   # without the pause it is caught up


if __name__ == "__main__":
    unittest.main()
