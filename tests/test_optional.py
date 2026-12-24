"""The optional modules: all off without settings, each one tried with its setting."""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from test_routines import TMP, core, engines, sheet  # same sandbox as the suite (systemd faked)

from routines_core import accounts, config, gpu, hermes, repair

FAUX_TERM = TMP / "term.sh"
FAUX_TERM.write_text(f"#!/bin/sh\necho \"$3\" >> {TMP}/terminals\necho opened\necho t0123abcd\n")
FAUX_TERM.chmod(0o755)
REPAIR = {"ROUTINES_REPAIR_COMMAND": str(FAUX_TERM), "ROUTINES_REPAIR_URL": "https://example.test/#t/{id}"}


class Off(unittest.TestCase):
    def test_everything_is_off_by_default(self):
        self.assertEqual(hermes.scheduled(), [])
        self.assertFalse(repair.is_active())
        self.assertEqual(gpu.local_available(), (True, ""))
        self.assertEqual(accounts.project_and_account({"ref": "a|x"}, TMP, "p"), ("p", ""))
        self.assertFalse(core._likeable({"ref": "a|fbc|1"}))


class NoEngine(unittest.TestCase):
    def test_apply_refuses_only_when_a_timer_is_at_stake(self):
        units = TMP / "no-engine-units"
        units.mkdir()
        asleep = {"id": "a", "engine": "sonnet", "active": False}
        with mock.patch.object(engines, "configured", lambda: False), mock.patch.object(core, "UNITS_DIR", units):
            core._refuse_apply([asleep])                                   # a first install: nothing to schedule
            with self.assertRaises(core.Refused):
                core._refuse_apply([{**asleep, "active": True}])
            (units / f"{core.PREFIX}a.timer").write_text(core.MARKERS[0])  # timers exist: never remove them blindly
            with self.assertRaises(core.Refused):
                core._refuse_apply([asleep])


class Settings(unittest.TestCase):
    def test_instance_file(self):
        f = TMP / "instance.env"
        f.write_text('# comment\nROUTINES_X="~/x"\nROUTINES_Y=$HOME/y\nROUTINES_Z=file\n')
        self.addCleanup(config.load)   # the engine tables of the other tests
        with mock.patch.dict(os.environ, {"ROUTINES_CONFIG": str(f), "ROUTINES_Z": "environment"}):
            config.load()
            self.assertEqual(os.environ["ROUTINES_X"], str(Path.home() / "x"))
            self.assertEqual(os.environ["ROUTINES_Y"], str(Path.home() / "y"))
            self.assertEqual(os.environ["ROUTINES_Z"], "environment")

    def test_engine_alias_and_extra_marker(self):
        sheet("old", 'nom = "Old"\nquand = "daily"\nmoteur = "was"\n')
        with mock.patch.dict(core.ALIASES, {"was": "auto"}):
            self.assertEqual(core.sheet("old")["engine"], "auto")


class Repair(unittest.TestCase):
    def test_final_failure_opens_one_terminal_and_no_retry_for_its_run(self):
        (TMP / "terminals").unlink(missing_ok=True)
        sheet("broken", 'nom = "Broken"\nquand = "daily"\nmoteur = "script"\ncommande = ["false"]\nreessais = 0\n')
        with mock.patch.dict(os.environ, REPAIR):
            core.launch("broken")
            j = core.runs("broken")[0]
            self.assertEqual(j["repair"], "t0123abcd")
            self.assertIn("https://example.test/#t/t0123abcd", core.message(core.sheet("broken"), j))
            core.launch("broken", "reparation")
        self.assertEqual((TMP / "terminals").read_text().count("fix broken"), 1)


class Fallback(unittest.TestCase):
    def test_selector_takes_over_when_nothing_is_loaded(self):
        with mock.patch.object(engines, "local_loaded", lambda: ""):
            self.assertEqual(engines.local_fallback(), "")
            with mock.patch.dict(os.environ, {"ROUTINES_LOCAL_SELECTOR": "any"}):
                self.assertEqual(engines.local_fallback(), "local:any")
                with mock.patch.object(gpu, "local_available", lambda: (False, "busy")):
                    self.assertEqual(engines.local_fallback(), "")

    def test_fixed_by_the_repairing_run(self):
        runs = [{"task": "t", "run": "a", "status": "echec", "started": 1},
                {"task": "t", "run": "b", "status": "ok", "started": 2, "by": "reparation", "to_check": 1},
                {"task": "t", "run": "c", "status": "ok", "started": 3}]
        self.assertEqual(core.settle_alerts(runs)[0]["settled_by"]["run"], "b")


class Accounts(unittest.TestCase):
    def test_account_from_the_ref(self):
        d = TMP / "acc"
        d.mkdir(exist_ok=True)
        (d / "a.tsv").write_text("id\tprojet\tnom\tplateforme\tidentifiant\nacc1\tshop\tShop\tTikTok\t@shop\n")
        with mock.patch.dict(os.environ, {"ROUTINES_ACCOUNTS_FILE": "a.tsv"}):
            self.assertEqual(accounts.project_and_account({"ref": "acc1|x"}, d, ""), ("shop", "Shop (TikTok)"))


class Likes(unittest.TestCase):
    def test_like_only_then_sent(self):
        sheet("likes", 'nom = "Likes"\nquand = "daily"\nmoteur = "script"\nsortie = "brouillons"\ncommande = ["sh", "-c", '
              '"echo \'[{\\"texte\\": \\"hi\\", \\"ref\\": \\"a|fbc|1\\"}]\' > $ROUTINES_PASSAGE/brouillons.json"]\n')
        core.launch("likes")
        p = core.runs("likes")[0]["run"]
        with mock.patch.object(core, "LIKE_KINDS", {"fbc"}):
            self.assertTrue(next(b for b in core.all_drafts() if b["task"] == "likes")["likeable"])
        b = core.change_draft("likes", p, "1", "aimer_seul")
        self.assertEqual((b["status"], b["like"], b["no_reply"]), ("valide", True, True))
        self.assertTrue(core.mark_liked("likes", p, "1")["liked"])


class Alerts(unittest.TestCase):
    def test_alert_log(self):
        f = TMP / "alerts.jsonl"
        with mock.patch.dict(os.environ, {"ROUTINES_ALERT_LOG": str(f)}):
            core._log_alert({"name": "N"}, {"task": "n", "run": "p", "summary": "r"}, "echec")
        self.assertEqual(json.loads(f.read_text())["summary"], "r")


class Hermes(unittest.TestCase):
    def test_jobs_listed(self):
        h = TMP / "hermes"
        (h / "cron").mkdir(parents=True, exist_ok=True)
        (h / "cron/jobs.json").write_text(json.dumps({"jobs": [{"id": "abcdef", "name": "brief", "no_agent": True}]}))
        with mock.patch.dict(os.environ, {"ROUTINES_HERMES_HOME": str(h)}):
            self.assertEqual([j["name"] for j in hermes.scheduled()], ["brief"])


if __name__ == "__main__":
    unittest.main()
