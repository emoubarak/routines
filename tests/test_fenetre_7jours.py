""""Failures over 7 days" counts 7 real days, not the last 300 runs.

A task that runs every 15 min (400 successful runs over about 4 days) must not push another task's 5-day-old failure
out of the window (core.passages_fenetre, merged in server.etat).
Same sandbox as test_routines (systemd faked): python3 -I -m unittest discover -s tests"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_routines import core, server  # noqa: E402


def faux_passage(ident, start, statut):
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(start))
    d = core.runs_dir(ident) / stamp
    d.mkdir(parents=True, exist_ok=True)
    (d / "run.json").write_text(__import__("json").dumps(
        {"task": ident, "run": stamp, "name": ident, "status": statut, "started": start}))


class Fenetre7Jours(unittest.TestCase):
    def setUp(self):
        now_ts = time.time()
        # fast task: 400 successes every 15 min, the oldest about 4.2 days ago
        for i in range(400):
            faux_passage("rapide", now_ts - i * 900, "ok")
        # another task failed 5 days ago, neither settled nor hidden
        faux_passage("lente", now_ts - 5 * 86400, "echec")
        # etat() reads the systemd inventory: replaced (as in test_routines.Serveur)
        self._lu = server.inventory
        server.inventory = lambda fresh=False: {"timers": [], "crontab": [], "agents": [],
                                                 "read_at": time.time()}

    def tearDown(self):
        server.inventory = self._lu
        for ident in ("rapide", "lente"):
            import shutil
            shutil.rmtree(core.runs_dir(ident), ignore_errors=True)

    def test_echec_vieux_de_5_jours_rest_e_dans_compteurs_alertes(self):
        e = server.overview(fresh=True)
        self.assertGreaterEqual(e["counters"]["alerts"], 1,
                                "the 5-day-old failure must stay in Needs you")
        ouverts = [j for j in e["runs"] if j["task"] == "lente" and j["status"] in core.FAILURES
                   and not j.get("settled")]
        self.assertTrue(ouverts)

    def test_etat_reste_rapide(self):
        start = time.time()
        server.overview(fresh=True)
        self.assertLess(time.time() - start, 2, "the page reads /api/etat every 10 s")

    def test_fenetre_couvre_7_jours_tous_passages(self):
        runs_list = core.runs_since(time.time() - 7 * 86400)
        self.assertIn(("lente", "echec"), {(j["task"], j["status"]) for j in runs_list})
        self.assertTrue(any(j["task"] == "rapide" for j in runs_list))


if __name__ == "__main__":
    unittest.main()
