"""The optional modules: all off without settings, each one tried with its setting."""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from test_routines import TMP, fiche, ia, routines  # same sandbox as the suite (systemd faked)

import accounts
import config
import gpu
import hermes
import repair

FAUX_TERM = TMP / "term.sh"
FAUX_TERM.write_text(f"#!/bin/sh\necho \"$3\" >> {TMP}/terminals\necho opened\necho t0123abcd\n")
FAUX_TERM.chmod(0o755)
REPAIR = {"ROUTINES_REPAIR_COMMAND": str(FAUX_TERM), "ROUTINES_REPAIR_URL": "https://example.test/#t/{id}"}


class Off(unittest.TestCase):
    def test_everything_is_off_by_default(self):
        self.assertEqual(hermes.planifiees(), [])
        self.assertFalse(repair.actif())
        self.assertEqual(gpu.local_dispo(), (True, ""))
        self.assertEqual(accounts.projet_et_compte({"ref": "a|x"}, TMP, "p"), ("p", ""))
        self.assertFalse(routines._aimable({"ref": "a|fbc|1"}))


class Settings(unittest.TestCase):
    def test_instance_file(self):
        f = TMP / "instance.env"
        f.write_text('# comment\nROUTINES_X="~/x"\nROUTINES_Y=$HOME/y\nROUTINES_Z=file\n')
        with mock.patch.dict(os.environ, {"ROUTINES_CONFIG": str(f), "ROUTINES_Z": "environment"}):
            config.charger()
            self.assertEqual(os.environ["ROUTINES_X"], str(Path.home() / "x"))
            self.assertEqual(os.environ["ROUTINES_Y"], str(Path.home() / "y"))
            self.assertEqual(os.environ["ROUTINES_Z"], "environment")

    def test_engine_alias_and_extra_marker(self):
        fiche("old", 'nom = "Old"\nquand = "daily"\nmoteur = "was"\n')
        with mock.patch.dict(routines.ALIAS, {"was": "auto"}):
            self.assertEqual(routines.fiche("old")["moteur"], "auto")


class Repair(unittest.TestCase):
    def test_final_failure_opens_one_terminal_and_no_retry_for_its_run(self):
        (TMP / "terminals").unlink(missing_ok=True)
        fiche("broken", 'nom = "Broken"\nquand = "daily"\nmoteur = "script"\ncommande = ["false"]\nreessais = 0\n')
        with mock.patch.dict(os.environ, REPAIR):
            routines.lancer("broken")
            j = routines.passages("broken")[0]
            self.assertEqual(j["reparation"], "t0123abcd")
            self.assertIn("https://example.test/#t/t0123abcd", routines.message(routines.fiche("broken"), j))
            routines.lancer("broken", "reparation")
        self.assertEqual((TMP / "terminals").read_text().count("fix broken"), 1)


class Fallback(unittest.TestCase):
    def test_selector_takes_over_when_nothing_is_loaded(self):
        with mock.patch.object(ia, "local_charge", lambda: ""):
            self.assertEqual(ia.local_repli(), "")
            with mock.patch.dict(os.environ, {"ROUTINES_LOCAL_SELECTOR": "any"}):
                self.assertEqual(ia.local_repli(), "local:any")
                with mock.patch.object(gpu, "local_dispo", lambda: (False, "busy")):
                    self.assertEqual(ia.local_repli(), "")

    def test_fixed_by_the_repairing_run(self):
        runs = [{"tache": "t", "passage": "a", "statut": "echec", "debut": 1},
                {"tache": "t", "passage": "b", "statut": "ok", "debut": 2, "par": "reparation", "a_verifier": 1},
                {"tache": "t", "passage": "c", "statut": "ok", "debut": 3}]
        self.assertEqual(routines.regler_alertes(runs)[0]["regle_par"]["passage"], "b")


class Accounts(unittest.TestCase):
    def test_account_from_the_ref(self):
        d = TMP / "acc"
        d.mkdir(exist_ok=True)
        (d / "a.tsv").write_text("id\tprojet\tnom\tplateforme\tidentifiant\nacc1\tshop\tShop\tTikTok\t@shop\n")
        with mock.patch.dict(os.environ, {"ROUTINES_ACCOUNTS_FILE": "a.tsv"}):
            self.assertEqual(accounts.projet_et_compte({"ref": "acc1|x"}, d, ""), ("shop", "Shop (TikTok)"))


class Likes(unittest.TestCase):
    def test_like_only_then_sent(self):
        fiche("likes", 'nom = "Likes"\nquand = "daily"\nmoteur = "script"\nsortie = "brouillons"\ncommande = ["sh", "-c", '
              '"echo \'[{\\"texte\\": \\"hi\\", \\"ref\\": \\"a|fbc|1\\"}]\' > $ROUTINES_PASSAGE/brouillons.json"]\n')
        routines.lancer("likes")
        p = routines.passages("likes")[0]["passage"]
        with mock.patch.object(routines, "LIKE_KINDS", {"fbc"}):
            self.assertTrue(next(b for b in routines.brouillons_tous() if b["tache"] == "likes")["aimable"])
        b = routines.changer_brouillon("likes", p, "1", "aimer_seul")
        self.assertEqual((b["statut"], b["aimer"], b["sans_reponse"]), ("valide", True, True))
        self.assertTrue(routines.marquer_aime("likes", p, "1")["aime"])


class Alerts(unittest.TestCase):
    def test_alert_log(self):
        f = TMP / "alerts.jsonl"
        with mock.patch.dict(os.environ, {"ROUTINES_ALERT_LOG": str(f)}):
            routines._noter_alerte({"nom": "N"}, {"tache": "n", "passage": "p", "resume": "r"}, "echec")
        self.assertEqual(json.loads(f.read_text())["resume"], "r")


class Hermes(unittest.TestCase):
    def test_jobs_listed(self):
        h = TMP / "hermes"
        (h / "cron").mkdir(parents=True, exist_ok=True)
        (h / "cron/jobs.json").write_text(json.dumps({"jobs": [{"id": "abcdef", "name": "brief", "no_agent": True}]}))
        with mock.patch.dict(os.environ, {"ROUTINES_HERMES_HOME": str(h)}):
            self.assertEqual([j["nom"] for j in hermes.planifiees()], ["brief"])


if __name__ == "__main__":
    unittest.main()
