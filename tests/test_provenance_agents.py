"""Provenance of the browser-agents tasks started by a routine.

Every call to `bin/admin` receives `BROWSER_AGENTS_CREATED_BY = routine:<id>`, the same value for the first run, the
retry and the catch-up (the systemd unit differs between them). The real `bin/admin` is not run: `_processus` is
replaced, and the fake `task add` records what it was given, as the other side does.
"""
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402

_env.set_up()
sys.path.insert(0, str(RACINE))
from routines_core import core  # noqa: E402

CLE = "BROWSER_AGENTS_CREATED_BY"
CLE_VALIDE = re.compile(r"^[A-Za-z0-9._:@/-]+$")


class ProvenanceAgents(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="agents-provenance-"))
        self.appels = []
        self.back_office = {}          # what a real browser-agents task would have recorded
        self._vrai = core._process
        core._process = self._faux

    def tearDown(self):
        core._process = self._vrai
        shutil.rmtree(self.d)

    def _faux(self, cmd, cwd, env, log, limit_s, stdin_text=None):
        self.appels.append((cmd, env))
        if cmd[1:3] == ["task", "add"]:
            self.back_office["created_by"] = env.get(CLE)   # by default the other side would use the systemd unit
            return 0, "42\n"
        if cmd[1] == "run":
            return 0, "working …\n"
        return 0, json.dumps({"status": "termine", "result": "done", "created_by": self.back_office.get("created_by")})

    def _tache(self):
        return {"id": "weekly-check", "name": "Check", "engine": "browser-agents", "profile": "main-profile",
                "instructions": "read the page", "sites": ["example.com"], "time_limit": 30, "directory": str(self.d)}

    def test_les_trois_appels_admin_recoivent_l_identifiant(self):
        log = io.StringIO()
        res = core._execute_agents(self._tache(), self.d, log, 1800)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(len(self.appels), 3)
        for _cmd, env in self.appels:
            self.assertEqual(env.get(CLE), "routine:weekly-check")
            self.assertTrue(CLE_VALIDE.match(env[CLE]), env[CLE])
            self.assertEqual(env.get("PATH"), os.environ.get("PATH"))   # the usual environment is untouched
        # `task add` recorded the task, and `task show` returns it with the same provenance
        self.assertEqual(self.back_office["created_by"], "routine:weekly-check")

    def test_provenance_identique_entre_passage_essai_et_rattrapage(self):
        # the systemd unit differs between runs: the provenance goes through the requested key, always the same
        t = self._tache()
        for by in ("planifie", "reessai", "rattrapage"):
            self.appels.clear()
            self.back_office.clear()
            core._execute({**t, "by": by}, self.d, io.StringIO())
            self.assertEqual(self.back_office["created_by"], "routine:weekly-check", f"{by} filed the task elsewhere")

    def test_usual_environment_is_kept(self):
        os.environ["ROUTINES_TEST_MARKER"] = "a-marker"
        try:
            core._execute(self._tache(), self.d, io.StringIO())
        finally:
            os.environ.pop("ROUTINES_TEST_MARKER", None)
        for _, env in self.appels:
            self.assertEqual(env.get("ROUTINES_TEST_MARKER"), "a-marker")
            self.assertEqual(env.get(CLE), "routine:weekly-check")


if __name__ == "__main__":
    unittest.main()
