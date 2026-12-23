"""Provenance of the browser-agents tasks started by a routine.

Every call to `bin/admin` receives `BROWSER_AGENTS_CREATED_BY = routine:<id>`, the same value for the first run, the
retry and the catch-up (the systemd unit differs between them). The real `bin/admin` is not run: `_processus` is
replaced, and the fake `task add` records what it was given, as the other side does.
"""
import io
import json
import os
import re
import sys
import shutil
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
import routines  # noqa: E402

CLE = "BROWSER_AGENTS_CREATED_BY"
CLE_VALIDE = re.compile(r"^[A-Za-z0-9._:@/-]+$")


class ProvenanceAgents(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="agents-provenance-"))
        self.appels = []
        self.back_office = {}          # what a real browser-agents task would have recorded
        self._vrai = routines._processus
        routines._processus = self._faux

    def tearDown(self):
        routines._processus = self._vrai
        shutil.rmtree(self.d)

    def _faux(self, cmd, cwd, env, journal, delai, entree=None):
        self.appels.append((cmd, env))
        if cmd[1:3] == ["task", "add"]:
            self.back_office["created_by"] = env.get(CLE)   # by default the other side would use the systemd unit
            return 0, "42\n"
        if cmd[1] == "run":
            return 0, "working …\n"
        return 0, json.dumps({"status": "termine", "result": "done", "created_by": self.back_office.get("created_by")})

    def _tache(self):
        return {"id": "weekly-check", "nom": "Check", "moteur": "browser-agents", "profil": "main-profile",
                "consigne": "read the page", "sites": ["example.com"], "delai_max": 30, "dossier": str(self.d)}

    def test_les_trois_appels_admin_recoivent_l_identifiant(self):
        journal = io.StringIO()
        res = routines._executer_agents(self._tache(), self.d, journal, 1800)
        self.assertEqual(res["statut"], "ok")
        self.assertEqual(len(self.appels), 3)
        for cmd, env in self.appels:
            self.assertEqual(env.get(CLE), "routine:weekly-check")
            self.assertTrue(CLE_VALIDE.match(env[CLE]), env[CLE])
            self.assertEqual(env.get("PATH"), os.environ.get("PATH"))   # l'environnement habituel reste intact
        # `task add` recorded the task, and `task show` returns it with the same provenance
        self.assertEqual(self.back_office["created_by"], "routine:weekly-check")

    def test_provenance_identique_entre_passage_essai_et_rattrapage(self):
        # the systemd unit differs between runs: the provenance goes through the requested key, always the same
        # goes through the requested key, always the same
        t = self._tache()
        for par in ("planifie", "reessai", "rattrapage"):
            self.appels.clear()
            self.back_office.clear()
            routines._executer({**t, "par": par}, self.d, io.StringIO())
            self.assertEqual(self.back_office["created_by"], "routine:weekly-check", f"{par} filed the task elsewhere")

    def test_usual_environment_is_kept(self):
        os.environ["ROUTINES_TEST_MARKER"] = "a-marker"
        try:
            routines._executer(self._tache(), self.d, io.StringIO())
        finally:
            os.environ.pop("ROUTINES_TEST_MARKER", None)
        for _, env in self.appels:
            self.assertEqual(env.get("ROUTINES_TEST_MARKER"), "a-marker")
            self.assertEqual(env.get(CLE), "routine:weekly-check")


if __name__ == "__main__":
    unittest.main()
