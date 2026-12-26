"""The subscription usage limit and a run cut by a reboot: a fake `claude` returns each real message, an unknown one and
a success. Same sandbox as test_routines (systemd faked).
python3 -I -m unittest discover -s tests"""
import io
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_routines import TMP, core, engines, sentence, sheet  # noqa: E402

FAUX = TMP / "faux-claude"
FAUX.write_text("""#!/usr/bin/env python3
import json, os, sys
sys.stdin.read()
if "--mode" in sys.argv:          # pi (local model)
    print("local answer"); sys.exit(0)
m = open(os.environ["FAUX_CLAUDE_MSG"]).read()
if m == "OK":
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": '{"nom": "x"}' if "--tools" in sys.argv else "All done.", "total_cost_usd": 0.01}))
    sys.exit(0)
print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429 if "hit your" in m else 500, "result": m, "total_cost_usd": 0}))
sys.exit(1)
""")
FAUX.chmod(0o755)
MSG = TMP / "faux-claude-msg"
os.environ["FAUX_CLAUDE_MSG"] = str(MSG)
MESSAGES = {"cinq": "You've hit your 5-hour limit · resets 9:50pm (Europe/Paris)",
            "session": "You've hit your session limit · resets 8:50pm (Europe/Paris)",
            # a date in the future: a fixed past date no longer reads as a reset time
            "semaine": "You've hit your weekly limit · resets " + time.strftime("%b %d", time.localtime(time.time() + 2 * 86400)).replace(" 0", " ")}


def appels():
    p = TMP / "appels-run"
    return p.read_text() if p.exists() else ""


class Base(unittest.TestCase):
    def setUp(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        self.envois = []
        self.p = [mock.patch.object(engines, "_program", lambda n: str(FAUX) if os.path.basename(n) in ("claude", "pi", "agy", "opencode") else n),
                  mock.patch.object(core, "_telegram", lambda: ("jeton", "chat")),
                  mock.patch.object(core, "_api_telegram", lambda j, m, c: self.envois.append(c["text"]) or {})]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()


class LimiteDansUnPassage(Base):
    def test_trois_messages(self):
        for key, m in MESSAGES.items():
            with self.subTest(key):
                MSG.write_text(m)
                (TMP / "appels-run").unlink(missing_ok=True)
                self.envois.clear()
                ident = f"lim-{key}"
                sheet(ident, f'nom = "Lim {key}"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
                self.assertEqual(core.launch(ident), 0)               # not a failed systemd unit
                j = core.runs(ident)[0]
                self.assertEqual(j["status"], "limite")
                self.assertIn("waiting, resumes at", j["summary"])
                self.assertGreater(j["resume_at"], time.time())
                self.assertTrue(j["resume_scheduled"])
                self.assertEqual(self.envois, [])                       # no "failed" alert
                a = appels()
                self.assertIn("--on-calendar=", a)
                self.assertIn(f"lancer {ident} --par limite", a)
                self.assertIn(f"--unit=routine-limite-{ident}-{j['run']}", a)
                self.assertNotIn("--par reessai", a)
                self.assertFalse((core.runs_dir(ident) / j["run"] / "resultat.md").exists())
                self.assertNotIn(j, [x for x in core.settle_alerts(core.runs(ident)) if x.get("status") in core.FAILURES])

    def test_relance_qui_retombe_sur_la_limite(self):
        """The relaunch runs in routine-limite-<id>-<run 1> (timer still active): it sets its own unit."""
        MSG.write_text(MESSAGES["cinq"])
        sheet("lim-2", 'nom = "Lim 2"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        core.launch("lim-2")
        p1 = core.runs("lim-2")[0]["run"]
        time.sleep(1.1)
        (TMP / "appels-run").unlink()
        is_active = mock.patch.object(core, "_systemctl", lambda *a, **k: mock.Mock(
            stdout="active" if a[:2] == ("is-active", f"routine-limite-lim-2-{p1}.timer") else "", returncode=0))
        with is_active:
            core.launch("lim-2", "limite")
        p2 = core.runs("lim-2")[0]["run"]
        self.assertNotEqual(p1, p2)
        self.assertIn(f"--unit=routine-limite-lim-2-{p2}", appels())
        self.assertTrue(core.runs("lim-2")[0]["resume_scheduled"])

    def test_run_qui_reussit_annule_la_relance(self):
        MSG.write_text(MESSAGES["session"])
        sheet("lim-a", 'nom = "Lim a"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        core.launch("lim-a")
        unit = core.runs("lim-a")[0]["resume_unit"]
        time.sleep(1.1)
        MSG.write_text("OK")
        (TMP / "appels").unlink(missing_ok=True)
        core.launch("lim-a", "page")
        self.assertIn(f"stop {unit}.timer", (TMP / "appels").read_text())

    def test_sorties_partielles_mises_de_cote(self):
        """Drafts written before the limit are set aside; the relaunch redoes everything without duplicates."""
        faux = TMP / "faux-claude-partiel"
        faux.write_text(FAUX.read_text().replace("sys.stdin.read()\n", "e = sys.stdin.read()\nimport re\n"
                        "d = re.search(r'file (\\S+)/result.md', e).group(1)\n"
                        "open(d + '/brouillons.json', 'w').write('[{\"texte\": \"a\"}]')\n", 1))
        faux.chmod(0o755)
        MSG.write_text(MESSAGES["cinq"])
        sheet("lim-p", 'nom = "Lim p"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\nsortie = "brouillons"\n')
        with mock.patch.object(engines, "_program", lambda n: str(faux)):
            core.launch("lim-p")
        j = core.runs("lim-p")[0]
        d = core.runs_dir("lim-p") / j["run"]
        self.assertEqual((j["status"], j["drafts"]), ("limite", 0))
        self.assertTrue((d / "drafts-before-limit.json").exists())

    def test_heure_lue(self):
        MSG.write_text(MESSAGES["semaine"])
        sheet("lim-h", 'nom = "Lim h"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        core.launch("lim-h")
        j = core.runs("lim-h")[0]
        lim = engines.limit_of(json.dumps({"is_error": True, "result": MESSAGES["semaine"]}), 1)
        self.assertEqual(j["resume_at"], lim["resume_at"])
        cal = [l for l in appels().splitlines() if "lim-h" in l][0]
        day = time.strftime("%Y-%m-%d", time.localtime(lim["resume_at"]))
        self.assertIn(f"--on-calendar={day} 00:0", cal)               # midnight + 5 min margin + 0 to 3 min offset

    def test_inconnu_et_succes(self):
        MSG.write_text("API Error: 500 upstream connect error")
        sheet("lim-x", 'nom = "Lim x"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        self.assertEqual(core.launch("lim-x"), 1)
        j = core.runs("lim-x")[0]
        self.assertEqual(j["status"], "echec")
        self.assertIn("--par reessai", appels())
        self.assertEqual(len(self.envois), 0)   # silent while an automatic retry is planned
        self.assertEqual(core.launch("lim-x", "reessai"), 1)
        self.assertEqual(len(self.envois), 1)
        self.assertIn("failed", self.envois[0])
        MSG.write_text("OK")
        self.assertEqual(core.launch("lim-x"), 0)
        self.assertEqual(core.runs("lim-x")[0]["status"], "ok")

    def test_local_fallback_of_the_auto_engine(self):
        MSG.write_text(MESSAGES["cinq"])
        sheet("lim-auto", 'nom = "Lim auto"\nquand = "daily"\nmoteur = "auto"\nconsigne = "do it"\n')
        with mock.patch.object(engines, "resolve", lambda c: "sonnet"), mock.patch.object(engines, "local_loaded", lambda: "local:some-model"), \
                mock.patch.object(core, "_free_ram_gb", lambda: 999.0):
            self.assertEqual(core.launch("lim-auto"), 0)
        j = core.run("lim-auto", core.runs("lim-auto")[0]["run"])
        self.assertEqual(j["status"], "ok")
        self.assertEqual(j["fallback"], "local:some-model")
        self.assertIn("run by the local model instead", j["summary"])
        self.assertIn("switching to the local model now", j["log"])
        self.assertIn("local answer", j["result"])
        self.assertNotIn("--par limite", appels())

    def test_no_fallback_without_a_loaded_model(self):
        MSG.write_text(MESSAGES["session"])
        sheet("lim-auto2", 'nom = "Lim auto2"\nquand = "daily"\nmoteur = "auto"\nconsigne = "do it"\n')
        with mock.patch.object(engines, "resolve", lambda c: "sonnet"), mock.patch.object(engines, "local_loaded", lambda: ""):
            core.launch("lim-auto2")
        self.assertEqual(core.runs("lim-auto2")[0]["status"], "limite")

    def test_script_qui_dit_la_limite(self):
        script = TMP / "script-limite.py"
        script.write_text("import json,os,sys,time\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump({'limite_claude':{'libelle':'weekly limit','reprise':time.time()+7200,'heure':'x'}},open(d+'/bilan.json','w'))\n"
                          "sys.exit(4)\n")
        sheet("lim-scr", f'nom = "Lim scr"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\n')
        core.launch("lim-scr")
        j = core.runs("lim-scr")[0]
        self.assertEqual(j["status"], "limite")
        self.assertIn("weekly limit reached", j["summary"])
        self.assertIn("--par limite", appels())
        self.assertEqual(self.envois, [])

    def test_limite_apres_des_brouillons(self):
        """Drafts made before the limit are reported, without "failed"."""
        script = TMP / "script-limite-b.py"
        script.write_text("import json,os,sys,time\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump([{'titre':'R','texte':'merci'}],open(d+'/brouillons.json','w'))\n"
                          "json.dump({'limite_claude':{'libelle':'5-hour limit','reprise':time.time()+7200}},open(d+'/bilan.json','w'))\n"
                          "sys.exit(4)\n")
        sheet("lim-b", f'nom = "Lim b"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        core.launch("lim-b")
        j = core.runs("lim-b")[0]
        self.assertEqual((j["status"], j["drafts"]), ("limite", 1))
        self.assertEqual(len(self.envois), 1)
        self.assertIn("draft to review", self.envois[0])
        self.assertNotIn("failed", self.envois[0])

    def test_rattraper_repose_la_reprise(self):
        MSG.write_text(MESSAGES["cinq"])
        sheet("lim-r", 'nom = "Lim r"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        core.launch("lim-r")
        (TMP / "appels-run").unlink()
        self.assertIn("lim-r", core.catch_up())                    # timer lost on reboot: set again
        self.assertIn("lancer lim-r --par limite", appels())
        self.assertIn("--on-calendar=", appels())
        d = core.runs_dir("lim-r") / core.runs("lim-r")[0]["run"] / "run.json"
        j = json.loads(d.read_text())
        j["resume_at"] = time.time() - 600                                 # the time passed while the machine was off
        d.write_text(json.dumps(j))
        (TMP / "appels-run").unlink()
        core.catch_up()
        self.assertIn("--on-active=60s", appels())

    def test_relance_apres_la_limite_le_dit(self):
        MSG.write_text(MESSAGES["cinq"])
        sheet("lim-j", 'nom = "Lim j"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        core.launch("lim-j")
        time.sleep(1.1)
        MSG.write_text("OK")
        self.assertEqual(core.launch("lim-j", "limite"), 0)
        j = core.run("lim-j", core.runs("lim-j")[0]["run"])
        self.assertIn("started again after the Claude usage limit", j["log"])

    def test_tache_amont_en_limite(self):
        MSG.write_text(MESSAGES["cinq"])
        sheet("lim-amont", 'nom = "Lim amont"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        core.launch("lim-amont")
        waits, text = core._upstream_state("lim-amont")
        self.assertFalse(waits)
        self.assertIn("waiting for the Claude usage limit", text)


class UneReponse(Base):
    def test_limite_dans_la_page(self):
        for m in MESSAGES.values():
            MSG.write_text(m)
            with mock.patch.object(engines, "local_loaded", lambda: ""):
                with self.assertRaises(engines.UsageLimit) as e:
                    engines.answer("haiku", "sys", "texte")
                self.assertIn("resets around", str(e.exception))
                with self.assertRaises(core.Refused) as e2:            # the page: a clear message, not a 500
                    sentence.understand("every day at 8, summarise my mail", "haiku")
                self.assertIn("Claude usage limit reached", str(e2.exception))

    def test_repli_sur_un_modele_deja_charge(self):
        MSG.write_text(MESSAGES["cinq"])

        class Rep(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        corps = json.dumps({"choices": [{"message": {"content": "local"}, "finish_reason": "stop"}]}).encode()
        with mock.patch.object(engines, "local_loaded", lambda: "local:some-model"), mock.patch.object(engines.urllib.request, "urlopen", lambda *a, **k: Rep(corps)):
            text, meta = engines.answer("haiku", "sys", "texte")
        self.assertEqual((text, meta["engine"]), ("local", "local:some-model"))
        self.assertIn("answered by the local model", meta["fallback"])

    def test_inconnu_et_succes(self):
        MSG.write_text("API Error: 500 boom")
        with self.assertRaises(RuntimeError) as e:
            engines.answer("haiku", "sys", "texte")
        self.assertNotIsInstance(e.exception, engines.UsageLimit)
        MSG.write_text("OK")
        self.assertEqual(engines.answer("haiku", "sys", "texte")[0], '{"nom": "x"}')


class RedemarrageDuPC(Base):
    def _coupe(self, ident, arret, reessais=1):
        script = TMP / f"script-{ident}.py"
        script.write_text("import os,signal,time\nos.kill(os.getppid(), signal.SIGTERM)\ntime.sleep(5)\n")
        sheet(ident, f'nom = "{ident}"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nreessais = {reessais}\n')
        with mock.patch.object(core, "pc_stopping", lambda: arret), self.assertRaises(SystemExit):
            core.launch(ident)
        signal_defaut()
        return core.runs(ident)[0]

    def test_redemarrage_sans_alerte_puis_relance(self):
        j = self._coupe("boot", True)
        self.assertEqual((j["status"], j.get("pc_shutdown")), ("interrompu", True))
        self.assertEqual(self.envois, [])                              # no "was interrupted"
        self.assertNotIn("--par reessai", appels())                    # nor a new attempt (the timer would die with the machine)
        self.assertIn("boot", core.catch_up())
        self.assertIn("lancer boot --par rattrapage", appels())
        time.sleep(1.1)
        (TMP / "script-boot.py").write_text("import sys\nsys.exit(3)\n")   # the relaunch fails: then the alert goes out
        self.assertEqual(core.launch("boot", "rattrapage"), 1)
        relance = core.run("boot", core.runs("boot")[0]["run"])
        self.assertIn("was cut by the PC shutdown or restart", relance["log"])
        self.assertEqual(len(self.envois), 1)
        self.assertIn("failed", self.envois[0])
        regles = {x["run"]: x.get("settled") for x in core.settle_alerts(core.runs("boot"))}
        self.assertEqual(regles[j["run"]], "relance")               # the cut does not stay in Needs you
        self.assertIsNone(regles[relance["run"]])

    def test_delai_depasse_alerte_toujours(self):
        j = self._coupe("sigterm", False, reessais=0)
        self.assertEqual(j["status"], "interrompu")
        self.assertFalse(j.get("pc_shutdown"))
        self.assertEqual(len(self.envois), 1)
        self.assertIn("was interrupted", self.envois[0])

    def test_arret_systemd_delibere_sans_alerte(self):
        """A deliberate `systemctl restart` (to pick up new code) sends SIGTERM too: not a failure, no alert, no repair."""
        script = TMP / "script-arret.py"
        script.write_text("import os,signal,time\nos.kill(os.getppid(), signal.SIGTERM)\ntime.sleep(5)\n")
        sheet("arret", f'nom = "arret"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nreessais = 0\n')
        with mock.patch.object(core, "pc_stopping", lambda: False), \
                mock.patch.object(core, "systemd_stop_job", lambda: True), self.assertRaises(SystemExit):
            core.launch("arret")
        signal_defaut()
        j = core.runs("arret")[0]
        self.assertEqual((j["status"], j.get("systemd_stop")), ("interrompu", True))
        self.assertIn("restart or stop on purpose", j["summary"])
        self.assertEqual(self.envois, [])
        self.assertFalse(j.get("repair"))

    def test_job_stop_ou_restart_detecte(self):
        core._RUNNING_UNIT[0] = "routine-x.service"
        try:
            faux = mock.Mock(stdout="JOB UNIT TYPE STATE\n1 routine-x.service restart running\n", stderr="", returncode=0)
            with mock.patch.object(core.subprocess, "run", return_value=faux):
                self.assertTrue(core.systemd_stop_job())
            faux = mock.Mock(stdout="JOB UNIT TYPE STATE\n1 routine-x.service start running\n", stderr="", returncode=0)
            with mock.patch.object(core.subprocess, "run", return_value=faux):
                self.assertFalse(core.systemd_stop_job())   # a time limit keeps the "start" job: still an alert
        finally:
            core._RUNNING_UNIT[0] = ""

    def test_tue_net_avec_un_autre_boot(self):
        """Killed without `finally` (SIGKILL at the end of a shutdown): different boot id, seen as cut by the reboot."""
        d = core.runs_dir("kill") / "20261124-100000"
        d.mkdir(parents=True)
        (d / "run.json").write_text(json.dumps({"task": "kill", "run": "20261124-100000", "name": "kill", "status": "en_cours",
                                                    "started": time.time() - 600, "boot": "un-autre-boot", "pid": 1}))
        j = core.runs("kill")[0]
        self.assertEqual((j["status"], j.get("pc_shutdown")), ("interrompu", True))


def signal_defaut():
    import signal
    signal.signal(signal.SIGTERM, signal.SIG_DFL)


if __name__ == "__main__":
    unittest.main()
