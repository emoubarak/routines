"""Tests of routines: python3 -I -m unittest discover -s tests (from the repository root).

Everything happens in a temporary folder: task sheets, data, systemd units; systemctl is replaced by a script that
records its calls. No real timer of the machine is touched."""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402

ROOT_DIR = _env.ROOT
TMP = _env.set_up()
sys.path.insert(0, str(ROOT_DIR))
from routines_core import cli as command_line  # noqa: E402
from routines_core import core, engines, sentence, server  # noqa: E402


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def sheet(ident, text):
    (TMP / "taches" / f"{ident}.toml").write_text(text)


class Quand(unittest.TestCase):
    def test_anglais(self):
        self.assertEqual(core.when("mon 10:30")["text"], "every Monday at 10:30")
        self.assertEqual(core.when("Mon..Fri 9:00")["text"], "Monday to Friday at 09:00")
        self.assertEqual(core.when("*-*-01 07:00")["text"], "on the 1st of each month at 07:00")
        self.assertEqual(core.when("*-*-22 07:00")["text"], "on the 22nd of each month at 07:00")
        self.assertEqual(core.when("hourly")["text"], "every hour on the hour")
        self.assertEqual(core.when("Mon,Thu 12:00")["text"], "every Monday and Thursday at 12:00")
        self.assertEqual(core.when("Sat,Sun 09:00")["text"], "every Saturday and Sunday at 09:00")
        self.assertEqual(core.when("*-*-* 00/3:20")["text"], "every 3 h, at minute 20")
        self.assertEqual(core.when("*:00/15")["text"], "every 15 min")
        self.assertEqual(core.when("*-03-14 07:00")["text"], "every year on 14 March at 07:00")
        self.assertEqual(core.in_english("*-*-* 00/1:00:00"), "every hour")
        self.assertEqual(core.in_english("*-*-* *:00/1:00"), "every minute")
        self.assertEqual(len(core.when("daily", 3)["next_runs"]), 3)

    def test_refus(self):
        with self.assertRaises(core.Refused):
            core.when("n'importe quoi")
        for piege in ("--version", "--help", "daily\nOnCalendar=hourly", ["daily"]):
            with self.assertRaises(core.Refused):
                core.when(piege)

    def test_listes_d_heures_sans_erreur(self):
        self.assertEqual(core.when("*-*-* 09,18:00")["text"], "every day at 09:00 and 18:00")
        self.assertIsInstance(core.when("*:00,30")["text"], str)   # rare form: returned as is, never an error
        self.assertEqual(core.in_english("*-*-* 09,xx:00"), "*-*-* 09,xx:00")


class Fiches(unittest.TestCase):
    def test_verifier(self):
        sheet("bonne", 'nom = "Good"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "do it"\n')
        self.assertEqual(core.check_sheet(core.sheet("bonne")), [])
        sheet("bad", 'nom = "M"\nquand = "never-ish"\nmoteur = "gpt-99"\n')
        problems = " ".join(core.check_sheet(core.sheet("bad")))
        self.assertIn("unknown engine", problems)
        self.assertIn("not readable by systemd", problems)

    def test_types_et_dossiers(self):
        sheet("types", 'nom = "T"\nquand = ["daily"]\nmoteur = 5\nsortie = ["x"]\ndelai_max = true\n')
        problems = " ".join(core.check_sheet(core.sheet("types")))
        for field in ("when", "engine", "output", "time_limit"):
            self.assertIn(field, problems)
        sheet("sans-projet", 'nom = "P"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "c"\nprojet = "nobody/nothing"\n')
        self.assertIn("project not found", " ".join(core.check_sheet(core.sheet("sans-projet"))))
        core.apply()   # broken sheets do not stop apply
        self.assertTrue(any(t["id"] == "types" and t["problems"] for t in core.task_views([])))

    def test_ecrire_refuse_l_injection(self):
        for name in ("ligne\nmoteur = \"script\"", "a\x00b"):
            with self.assertRaises(core.Refused):
                core.write_sheet("injection", {"name": name, "when": "daily", "engine": "haiku", "instructions": "c"})
        self.assertFalse((TMP / "taches" / "injection.toml").exists())

    def test_ecrire_relire(self):
        p = core.write_sheet("ecrite", {"name": "Written “here”", "when": "Mon *-*-* 10:30", "engine": "local:qwen3.8-flash-next",
                                             "instructions": "ligne 1\nligne \"2\"", "output": "brouillons", "time_limit": 12})
        t = core.read_sheet(p)
        self.assertEqual(t["instructions"], 'ligne 1\nligne "2"')
        self.assertEqual(t["name"], "Written “here”")
        self.assertEqual(t["time_limit"], 12)
        with self.assertRaises(core.Refused):
            core.write_sheet("ecrite", {"name": "x"})
        with self.assertRaises(core.Refused):
            core.write_sheet("../evasion", {"name": "x"})
        with self.assertRaises(core.Refused):
            core.write_sheet("sans-heure", {"name": "x", "engine": "haiku", "instructions": "c"})

    def test_appliquer_ne_touche_que_les_siennes(self):
        u = TMP / "unites"
        u.mkdir(exist_ok=True)
        (u / "autre.timer").write_text("[Timer]\n")
        (u / "routine-orpheline.timer").write_text("# Generated by routines\n")
        (u / "routine-a-la-main.timer").write_text("# written by someone\n")
        sheet("planifiee", 'nom = "P"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "c"\n')
        core.apply()
        self.assertTrue((u / "routine-planifiee.timer").exists())
        self.assertIn("OnCalendar=daily", (u / "routine-planifiee.timer").read_text())
        self.assertFalse((u / "routine-orpheline.timer").exists())
        self.assertTrue((u / "routine-a-la-main.timer").exists())
        self.assertTrue((u / "autre.timer").exists())


class Passages(unittest.TestCase):
    def test_script_et_brouillons(self):
        script = TMP / "script.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\nprint('bonjour')\n"
                          "json.dump([{'titre':'Reply to @a','texte':'merci','lien':'javascript:x'},{'texte':''}],open(d+'/brouillons.json','w'))\n")
        sheet("scr", f'nom = "Script"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(core.launch("scr"), 0)
        j = core.runs("scr")[0]
        self.assertEqual(j["status"], "ok")
        self.assertEqual(j["drafts"], 1)
        p = core.run("scr", j["run"])
        self.assertIn("bonjour", p["result"])
        b = p["drafts"][0]
        self.assertEqual(b["link"], "")   # only an http(s) link passes
        core.change_draft("scr", j["run"], b["id"], "valider", "merci beaucoup")
        b2 = core.run("scr", j["run"])["drafts"][0]
        self.assertEqual((b2["status"], b2["text"], b2["proposed"]), ("valide", "merci beaucoup", "merci"))
        with self.assertRaises(core.Refused):
            core.change_draft("scr", j["run"], b["id"], "valider", "   ")

    def test_medias_du_post(self):
        script = TMP / "script-medias.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\nos.mkdir(d+'/medias')\nopen(d+'/medias/a.jpg','w').write('img')\n"
                          "os.symlink('/etc/hostname',d+'/medias/lien.jpg')\n"
                          "json.dump([{'texte':'x','medias':['a.jpg','../passage.json','lien.jpg',3,'x.html']}],open(d+'/brouillons.json','w'))\n")
        sheet("med", f'nom = "Med"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(core.launch("med"), 0)
        p = core.runs("med")[0]["run"]
        self.assertEqual(core.run("med", p)["drafts"][0]["media"], ["a.jpg", "lien.jpg"])
        self.assertEqual(core.media_file("med", p, "a.jpg").read_text(), "img")
        for n in ("lien.jpg", "../passage.json", "absent.jpg", "x.html"):
            with self.assertRaises(core.Refused):
                core.media_file("med", p, n)
        self.assertEqual(core.change_draft("med", p, "1", "valider", "y")["media"], ["a.jpg", "lien.jpg"])

    def test_limite_refuse_la_validation(self):
        script = TMP / "script-limite.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump([{'texte':'x'*12,'limite':10},{'texte':'ok','limite':True}],open(d+'/brouillons.json','w'))\n")
        sheet("lim", f'nom = "Lim"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(core.launch("lim"), 0)
        j = core.runs("lim")[0]
        b1, b2 = core.run("lim", j["run"])["drafts"]
        self.assertEqual((b1.get("limit"), "limit" in b2), (10, False))   # a boolean is not a limit
        with self.assertRaises(core.Refused):
            core.change_draft("lim", j["run"], "1", "valider")
        with self.assertRaises(core.Refused):   # edited text still too long: nothing is saved
            core.change_draft("lim", j["run"], "1", "valider", "y  " * 6)
        self.assertEqual(core.run("lim", j["run"])["drafts"][0]["status"], "a_valider")
        self.assertEqual(core.change_draft("lim", j["run"], "1", "valider", "assez  \n co")["status"], "valide")

    def test_arreter_la_conversation(self):
        script = TMP / "script-arret.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump([{'texte':'merci','ref':'c|ttc|abc'},{'texte':'non','ref':'c|ttc|def'}],open(d+'/brouillons.json','w'))\n")
        sheet("arr", f'nom = "Arr"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(core.launch("arr"), 0)
        j = core.runs("arr")[0]
        b = core.change_draft("arr", j["run"], "1", "arreter")
        self.assertEqual((b["status"], b.get("stopped")), ("rejete", True))
        arretes = lambda: sorted(x["ref"] for x in core.all_drafts() if x["task"] == "arr" and x.get("stopped"))  # noqa: E731
        self.assertEqual(arretes(), ["c|ttc|abc"])
        core.change_draft("arr", j["run"], "1", "remettre")
        self.assertEqual(arretes(), [])
        self.assertEqual(core.run("arr", j["run"])["drafts"][0]["status"], "a_valider")

    def test_publier_seulement_un_valide(self):
        script = TMP / "script2.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump([{'texte':'merci','ref':'yt:abc'},{'texte':'non'}],open(d+'/brouillons.json','w'))\n")
        sheet("pub", f'nom = "Pub"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(core.launch("pub"), 0)
        j = core.runs("pub")[0]
        b1, b2 = core.run("pub", j["run"])["drafts"]
        self.assertEqual(b1["ref"], "yt:abc")
        with self.assertRaises(core.Refused):   # to review: refused
            core.mark_published("pub", j["run"], b1["id"])
        core.change_draft("pub", j["run"], b1["id"], "valider")
        core.mark_published("pub", j["run"], b1["id"], "https://x.example/c")
        b = core.run("pub", j["run"])["drafts"][0]
        self.assertEqual((b["status"], b["link"], b["ref"]), ("publie", "https://x.example/c", "yt:abc"))
        with self.assertRaises(core.Refused):   # published: no longer editable
            core.change_draft("pub", j["run"], b1["id"], "rejeter")

    def test_attente_et_rejeter_en_ligne_de_commande(self):
        import contextlib
        import io
        script = TMP / "script3.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump([{'texte':'a','ref':'r1'},{'texte':'b','ref':'r2'},{'texte':'c','ref':'r3'}],open(d+'/brouillons.json','w'))\n")
        sheet("att", f'nom = "Att"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(core.launch("att"), 0)
        p = core.runs("att")[0]["run"]
        core.change_draft("att", p, "2", "valider")
        core.change_draft("att", p, "3", "rejeter")

        def cli(*a):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = command_line.main(list(a))
            return code, out.getvalue()
        code, out = cli("attente", "att")
        self.assertEqual(code, 0)
        self.assertEqual(sorted((b["ref"], b["statut"]) for b in json.loads(out)), [("r1", "a_valider"), ("r2", "valide")])
        code, out = cli("rejeter", "att", p, "2")   # an approved one: rejected, it will not go out
        self.assertEqual((code, json.loads(out)["statut"]), (0, "rejete"))
        self.assertEqual([b["ref"] for b in json.loads(cli("attente", "att")[1])], ["r1"])
        self.assertEqual(json.loads(cli("valides", "att")[1]), [])
        core.change_draft("att", p, "1", "valider")
        core.mark_published("att", p, "1")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli("rejeter", "att", p, "1")[0], 1)   # published: refused, nothing changes
        self.assertEqual(core.run("att", p)["drafts"][0]["status"], "publie")

    def test_reessai_apres_echec(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        sheet("rate", 'nom = "Failing"\nquand = "daily"\nmoteur = "script"\ncommande = ["false"]\nreessais = 1\nreessai_min = 7\n')
        self.assertEqual(core.launch("rate"), 1)
        appels = (TMP / "appels-run").read_text()
        self.assertIn("--on-active=7m", appels)
        self.assertIn("lancer rate --par reessai", appels)
        self.assertEqual(core.runs("rate")[0]["retry_minutes"], 7)
        (TMP / "appels-run").unlink()
        self.assertEqual(core.launch("rate", "reessai"), 1)   # the new attempt fails too: no other (reessais = 1)
        self.assertFalse((TMP / "appels-run").exists())
        self.assertIsNone(core.runs("rate")[0].get("retry_minutes"))
        self.assertIn("No more automatic retries", core.message(core.sheet("rate"), core.runs("rate")[0]))

    def test_pas_de_reessai_si_zero_ou_ok(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        sheet("zero", 'nom = "Zero"\nquand = "daily"\nmoteur = "script"\ncommande = ["false"]\nreessais = 0\n')
        sheet("bon", 'nom = "Bon"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        core.launch("zero")
        core.launch("bon")
        self.assertFalse((TMP / "appels-run").exists())

    def test_rattraper_les_interrompus(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        sheet("coupee", 'nom = "Cut"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        d = core.runs_dir("coupee") / "20990101-000000"
        d.mkdir(parents=True)
        (d / "run.json").write_text(json.dumps({"task": "coupee", "run": d.name, "status": "interrompu",
                                                     "started": time.time() - 600, "name": "Cut"}))
        self.assertIn("coupee", core.catch_up())
        self.assertIn("lancer coupee --par rattrapage", (TMP / "appels-run").read_text())

    def test_auto_engine(self):
        self.assertFalse(engines.unknown_engine("auto"))
        before = engines.local_models
        try:
            engines.local_models = lambda: [{"id": "some-model", "name": "x", "loaded": True}]
            self.assertEqual(engines.resolve("auto"), "local:some-model")
            engines.local_models = lambda: [{"id": "some-model", "name": "x", "loaded": False}]
            self.assertEqual(engines.resolve("auto"), "agy-carbon")   # not loaded: never loaded on demand
            self.assertEqual(engines.resolve("haiku"), "haiku")
        finally:
            engines.local_models = before

    def test_brouillons_bruts_ne_cassent_rien(self):
        d = core.runs_dir("brut") / "20260102-030405"
        d.mkdir(parents=True)
        (d / "run.json").write_text(json.dumps({"task": "brut", "run": "20260102-030405", "name": "B", "started": 5,
                                                    "status": "interrompu"}))
        (d / "brouillons.json").write_text(json.dumps([{"text": "a", "status": "valide"}, {"id": "1/x", "text": "b"},
                                                       "not an object", {"text": "c", "status": "publie", "id": "1"}]))
        batch = [b for b in core.all_drafts() if b["task"] == "brut"]
        self.assertEqual(sorted(b["id"] for b in batch), ["1", "2", "4"])          # numbers = rank, never duplicated
        self.assertTrue(all(b["status"] == "a_valider" for b in batch))            # the agent approves nothing itself
        core.change_draft("brut", "20260102-030405", "4", "valider")   # killed run: cleaned at the first action
        self.assertTrue(json.loads((d / "run.json").read_text())["drafts_normalized"])
        self.assertEqual([b["status"] for b in core.run("brut", "20260102-030405")["drafts"]], ["a_valider", "a_valider", "valide"])
        core.change_draft("brut", "20260102-030405", "1", "rejeter", "")   # rejecting an emptied text is allowed

    def test_brouillons_d_un_passage_en_cours_caches(self):
        d = core.runs_dir("encours") / "20260102-030405"
        d.mkdir(parents=True)
        (d / "run.json").write_text(json.dumps({"task": "encours", "run": "20260102-030405", "name": "E", "started": 5,
                                                    "status": "en_cours", "pid": os.getpid(), "boot": core._boot_id(),
                                                    "pid_started": core._process_start(os.getpid())}))
        (d / "brouillons.json").write_text('[{"texte": "x"}]')
        self.assertFalse([b for b in core.all_drafts() if b["task"] == "encours"])
        with self.assertRaises(core.Refused):
            core.change_draft("encours", "20260102-030405", "1", "valider")

    def test_numero_repris_apres_reboot(self):
        j = {"status": "en_cours", "pid": os.getpid(), "boot": "un-autre-demarrage", "pid_started": core._process_start(os.getpid())}
        self.assertEqual(core._alive(j)["status"], "interrompu")
        j = {"status": "en_cours", "pid": os.getpid(), "boot": core._boot_id(), "pid_started": "1"}
        self.assertEqual(core._alive(j)["status"], "interrompu")
        j = {"status": "en_cours", "pid": os.getpid(), "boot": core._boot_id(), "pid_started": core._process_start(os.getpid())}
        self.assertEqual(core._alive(j)["status"], "en_cours")

    def test_notifier_jamais_garde_les_brouillons(self):
        envoyes = []
        before = core._telegram
        core._telegram = lambda: ("jeton", "chat")
        vrai = core.urllib.request.urlopen
        class R:
            status = 200
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return b'{"result": {"message_id": 7}}'
        core.urllib.request.urlopen = lambda url, corps, timeout: envoyes.append(corps) or R()
        avant_msgs, core.MESSAGES = core.MESSAGES, Path(tempfile.mkdtemp()) / "telegram.json"
        avant_don, core.DATA = core.DATA, core.MESSAGES.parent
        try:
            t = {"name": "N", "notify": "jamais"}
            self.assertFalse(core.notify(t, {"status": "echec", "task": "n", "run": "p", "summary": ""}))
            self.assertTrue(core.notify(t, {"status": "ok", "drafts": 2, "task": "n", "run": "p"}))
            self.assertEqual(len(envoyes), 1)
        finally:
            core._telegram, core.urllib.request.urlopen = before, vrai
            core.MESSAGES, core.DATA = avant_msgs, avant_don

    def test_message_traite_quitte_le_chat(self):
        import json as _j
        rac = Path(tempfile.mkdtemp())
        before = (core.DATA, core.MESSAGES, core._bot_token, core._api_telegram)
        core.DATA, core.MESSAGES = rac, rac / "telegram.json"
        appels = []
        core._bot_token = lambda: "jeton"
        core._api_telegram = lambda token, method, corps: appels.append((method, corps["message_id"])) or {}
        try:
            d = rac / "passages" / "n" / "20261124-100000"
            d.mkdir(parents=True)
            (d / "run.json").write_text(_j.dumps({"status": "ok", "task": "n", "run": "20261124-100000", "drafts_normalized": True}))
            (d / "brouillons.json").write_text(_j.dumps([{"id": "1", "text": "a", "status": "a_valider"}]))
            core._remember_message({"task": "n", "run": "20261124-100000", "kind": "brouillons", "chat": "c", "mid": 1, "at": time.time()})
            core._remember_message({"task": "n", "run": "20261124-100000", "kind": "brouillons", "chat": "c", "mid": 2, "at": time.time()})
            self.assertEqual(appels, [("deleteMessage", 1)])   # the newer one replaces the older
            self.assertEqual(core.sweep_telegram(), 0)   # one draft is still waiting
            (d / "brouillons.json").write_text(_j.dumps([{"id": "1", "text": "a", "status": "valide"}]))
            self.assertEqual(core.sweep_telegram(), 1)
            self.assertEqual(appels[-1], ("deleteMessage", 2))
            self.assertEqual(core.sweep_telegram(), 0)
        finally:
            core.DATA, core.MESSAGES, core._bot_token, core._api_telegram = before

    def test_no_alert_before_the_retry(self):
        sent = []
        before = (core._telegram, core._api_telegram, core.MESSAGES, core.DATA)
        root = Path(tempfile.mkdtemp())
        core.DATA, core.MESSAGES = root, root / "telegram.json"
        core._telegram = lambda: ("token", "chat")
        core._api_telegram = lambda j, m, c: sent.append(c["text"]) or {"result": {"message_id": 9}}
        try:
            t = {"name": "N", "notify": "echec"}
            self.assertFalse(core.notify(t, {"status": "echec", "task": "n", "run": "p1", "summary": "boom", "retry_minutes": 20}))
            self.assertEqual(sent, [])
            self.assertTrue(core.notify(t, {"status": "echec", "task": "n", "run": "p2", "summary": "boom"}))
            self.assertEqual(len(sent), 1)
        finally:
            core._telegram, core._api_telegram, core.MESSAGES, core.DATA = before

    def test_echec_et_delai(self):
        sheet("rate", 'nom = "Failing"\nquand = "daily"\nmoteur = "script"\ncommande = ["sh", "-c", "echo oops >&2; exit 3"]\n')
        self.assertEqual(core.launch("rate"), 1)
        j = core.runs("rate")[0]
        self.assertEqual(j["status"], "echec")
        self.assertIn("code 3", j["summary"])
        self.assertIn("oops", core.run("rate", j["run"])["log"])

    def test_en_cours_mort_dit_interrompu(self):
        d = core.runs_dir("fantome") / "20260101-000000"
        d.mkdir(parents=True)
        (d / "run.json").write_text(json.dumps({"task": "fantome", "run": "20260101-000000", "name": "F", "started": 1,
                                                    "status": "en_cours", "pid": 999999}))
        self.assertEqual(core.runs("fantome")[0]["status"], "interrompu")

    def test_passage_refuse_les_chemins(self):
        for t, p in (("../x", "20260101-000000"), ("scr", "../../etc")):
            with self.assertRaises(core.Refused):
                core.run(t, p)


def faux_passage(ident, stamp, statut, start, **extra_day):
    d = core.runs_dir(ident) / stamp
    d.mkdir(parents=True, exist_ok=True)
    (d / "run.json").write_text(json.dumps({"task": ident, "run": stamp, "name": ident, "status": statut,
                                                "started": start, **extra_day}))


class Alertes(unittest.TestCase):
    def test_echec_suivi_d_un_succes_est_resolu(self):
        t = time.time()
        faux_passage("alt-a", "20261118-184500", "echec", t - 3000)
        faux_passage("alt-a", "20261118-184837", "echec", t - 2800)
        faux_passage("alt-a", "20261118-190000", "ok", t - 2000)
        faux_passage("alt-b", "20261118-190000", "ok", t - 2000)
        faux_passage("alt-b", "20261118-191500", "delai", t - 1000)   # failure after the last success: stays open
        r = {(j["task"], j["run"]): j.get("settled") for j in core.settle_alerts(core.runs())}
        self.assertEqual(r[("alt-a", "20261118-184500")], "resolu")
        self.assertEqual(r[("alt-a", "20261118-184837")], "resolu")
        self.assertIsNone(r[("alt-b", "20261118-191500")])
        self.assertIsNone(r[("alt-b", "20261118-190000")])

    def test_echec_resolu_dit_quel_passage_l_a_regle(self):
        t = time.time()
        faux_passage("alt-f", "20261205-100000", "echec", t - 3000)
        faux_passage("alt-f", "20261205-100318", "ok", t - 2800, by="page", a_verifier=1)
        faux_passage("alt-f", "20261205-101500", "ok", t - 2000, by="minuteur")
        j = core.run("alt-f", "20261205-100000")   # the run page knows it too
        self.assertEqual(j["settled"], "resolu")
        self.assertEqual(j["settled_by"], {"run": "20261205-101500", "started": t - 2000, "by": "minuteur"})
        self.assertNotIn("regle", core.run("alt-f", "20261205-101500"))

    def test_succes_qui_laisse_a_verifier_ne_regle_rien(self):
        t = time.time()
        faux_passage("alt-v", "20261119-100000", "echec", t - 3000)
        faux_passage("alt-v", "20261119-101500", "ok", t - 2000, a_verifier=1)
        settled = lambda: next(j for j in core.settle_alerts(core.runs("alt-v"))  # noqa: E731
                             if j["status"] == "echec").get("settled")
        self.assertIsNone(settled())
        faux_passage("alt-v", "20261119-103000", "ok", t - 1000, a_verifier=0)
        self.assertEqual(settled(), "resolu")

    def test_bilan_du_script(self):
        script = TMP / "bilan.py"
        script.write_text("import json,os\njson.dump({'a_verifier': 2}, open(os.environ['ROUTINES_PASSAGE']+'/bilan.json','w'))\n")
        sheet("bil", f'nom = "Report"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\n')
        self.assertEqual(core.launch("bil"), 0)
        self.assertEqual(core.runs("bil")[0]["to_check"], 2)

    def test_masquer_et_remettre(self):
        faux_passage("alt-c", "20261119-080000", "echec", time.time())
        settled = lambda: next(j for j in core.settle_alerts(core.runs("alt-c"))).get("settled")  # noqa: E731
        self.assertIsNone(settled())
        core.hide_alert("alt-c", "20261119-080000")
        self.assertEqual(settled(), "masque")
        self.assertEqual(core.runs("alt-c")[0]["status"], "echec")   # still in the history
        core.hide_alert("alt-c", "20261119-080000", on=False)
        self.assertIsNone(settled())
        for ident, h in (("alt-c", "20261119-090000"), ("../x", "20261119-080000"), ("alt-c", "../../etat")):
            with self.assertRaises(core.Refused):
                core.hide_alert(ident, h)


class EnAnglais(unittest.TestCase):
    """The page and its messages are in English; stored values are shown in English."""

    def test_messages_telegram(self):
        t = {"name": "Report", "notify": "toujours"}
        m = core.message(t, {"status": "echec", "task": "bilan", "run": "p", "summary": "boom", "retry_minutes": 5})
        self.assertIn("failed", m)
        self.assertIn("Retrying in 5 min.", m)
        self.assertTrue(m.endswith("/#run/bilan/p"))
        self.assertIn("1 draft to review", core.message(t, {"status": "ok", "task": "bilan", "run": "p", "drafts": 1}))
        deux = core.message(t, {"status": "ok", "task": "bilan", "run": "p", "drafts": 2})
        self.assertIn("2 drafts to review", deux)
        self.assertTrue(deux.endswith("/#to-review"))
        self.assertIn("Done.", core.message(t, {"status": "ok", "task": "bilan", "run": "p"}))

    def test_le_moteur_demande_de_l_anglais_sauf_pour_les_brouillons(self):
        c = core._prompt({"instructions": "Answer briefly, in another language", "output": "brouillons"}, Path("/x"))
        self.assertIn("in English, in the file /x/result.md", c)
        self.assertIn("even if the instructions above ask for another language", c)
        self.assertIn("never translate it to English", c)
        self.assertNotIn("drafts.json", core._prompt({"instructions": "c", "output": "resultat"}, Path("/x")))

    def test_libelles_des_moteurs(self):
        self.assertEqual(engines.label("haiku"), "Claude Haiku 5.5 (subscription)")
        self.assertEqual(engines.label("local:qwen3.8-flash-next"), "qwen3.8-flash-next (local)")
        self.assertEqual(core.OUTPUTS["resultat"], "A result to read")

    def test_la_page_est_en_anglais(self):
        html = (ROOT_DIR / "web" / "index.html").read_text()
        self.assertIn('<html lang="en">', html)
        self.assertEqual(json.loads((ROOT_DIR / "web" / "manifest.webmanifest").read_text())["lang"], "en")
        for file_name in ("index.html", "manifest.webmanifest", "sw.js"):   # no accented text in what the page shows
            text = re.sub(r"<!--.*?-->|^//.*$", "", (ROOT_DIR / "web" / file_name).read_text(), flags=re.S | re.M)
            self.assertFalse(re.search(r"[éèêàçùûôîœ]", text), file_name)


class Phrase(unittest.TestCase):
    """"New task": the sentence is read by a model (here replaced by a canned answer); the code then checks every field."""

    def setUp(self):
        self.vus = []
        self.before = (engines.answer, engines.local_models, sentence.project_list, sentence.agent_profiles)
        engines.local_models = lambda: []
        sentence.project_list, sentence.agent_profiles = (lambda: ["acme/blog"]), (lambda: ["main-profile"])

    def tearDown(self):
        engines.answer, engines.local_models, sentence.project_list, sentence.agent_profiles = self.before

    def parse(self, text, reponse):
        def faux(key, system, context, limit_s=90):
            self.vus.append((system, context))
            return json.dumps(reponse), {"ms": 12, "cost": 0.0, "engine": key}
        engines.answer = faux
        return sentence.understand(text)

    def test_phrase_anglaise(self):
        r = self.parse("every Monday at 11, summarise the channel stats and notify me",
                      {"name": "Weekly channel stats summary", "when": "Mon *-*-* 11:00", "engine": "", "instructions": "summarise the channel stats",
                       "project": "", "profile": "", "sites": [], "output": "resultat", "notify": "toujours", "note": ""})
        f = r["sheet"]
        self.assertEqual((f["name"], f["notify"], f["output"], f["engine"]), ("Weekly channel stats summary", "toujours", "resultat", "agy-carbon"))
        self.assertEqual(f["when"], "Mon *-*-* 11:00:00")
        self.assertEqual(f["when_text"], "every Monday at 11:00")
        self.assertEqual(f["id"], "weekly-channel-stats-summary")
        self.assertEqual(r["warnings"], [])
        system, context = self.vus[0]
        self.assertIn("Request:\nevery Monday at 11, summarise the channel stats and notify me", context)
        self.assertIn("Today: ", context)
        self.assertIn("any language", system)
        self.assertIn("every Monday at 10:30", system)
        self.assertIn("notify me", system)

    def test_le_modele_repond_en_anglais_aux_valeurs_des_fiches(self):
        r = self.parse("notify me about drafts", {"name": "N", "when": "daily", "engine": "", "instructions": "c", "project": "", "profile": "",
                                                  "sites": [], "output": "drafts", "notify": "always", "note": ""})
        self.assertEqual((r["sheet"]["output"], r["sheet"]["notify"]), ("brouillons", "toujours"))
        r = self.parse("x", {"name": "N", "when": "daily", "engine": "", "instructions": "c", "output": "bof", "notify": "bof"})
        self.assertEqual((r["sheet"]["output"], r["sheet"]["notify"]), ("resultat", "echec"))

    def test_avertissements_en_anglais(self):
        r = self.parse("summarise the stats with gpt-99", {"name": "Stats", "when": "", "engine": "gpt-99", "instructions": "summarise the stats",
                                                          "project": "nulle/part", "profile": "", "sites": [], "output": "resultat",
                                                          "notify": "echec", "note": ""})
        self.assertEqual(r["sheet"]["when"], "")
        warnings = " | ".join(r["warnings"])
        self.assertIn("no time found in the sentence: please choose one", warnings)
        self.assertIn("unknown engine ('gpt-99')", warnings)
        self.assertIn("project 'nulle/part' not found in the projects folder: left empty", warnings)
        with self.assertRaises(core.Refused) as e:
            sentence.understand("   ")
        self.assertEqual(str(e.exception), "the sentence is empty")


class EnvEtAmont(unittest.TestCase):
    """A task's environment file, upstream tasks to wait for, Telegram token file."""

    def test_env_fichier_arrive_au_script_sans_fuir(self):
        f = TMP / "jeton.env"
        f.write_text("# comment\nexport JETON_ESSAI='secret-abc123'\nVIDE=\nno equals sign\n")
        self.assertEqual(core.read_env(str(f)), {"JETON_ESSAI": "secret-abc123"})
        self.assertEqual(core.read_env(str(TMP / "absent.env")), {})
        sheet("avecenv", f'nom = "Env"\nquand = "daily"\nmoteur = "script"\n'
                         f'commande = ["sh", "-c", "test -n \\"$JETON_ESSAI\\" && echo recu"]\nenv_fichier = "{f}"\n')
        self.assertEqual(core.launch("avecenv"), 0)
        p = core.run("avecenv", core.runs("avecenv")[0]["run"])
        self.assertIn("recu", p["result"])
        self.assertNotIn("abc123", p["log"] + p["result"])

    def test_telegram_env_file(self):
        before = core.TELEGRAM_ENV
        try:
            core.TELEGRAM_ENV = TMP / "telegram.env"
            core.TELEGRAM_ENV.write_text("# bot\nTELEGRAM_BOT_TOKEN=tok\nTELEGRAM_CHAT_ID='42'\n")
            self.assertEqual(core._telegram(), ("tok", "42"))
            core.TELEGRAM_ENV.write_text("TELEGRAM_BOT_TOKEN=tok\nTELEGRAM_CHAT_ID=\n")
            self.assertIsNone(core._telegram())
            core.TELEGRAM_ENV.unlink()
            self.assertIsNone(core._telegram())
        finally:
            core.TELEGRAM_ENV = before

    def test_apres_inconnue_refusee_et_delai_du_minuteur(self):
        sheet("amont0", 'nom = "Upstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        sheet("aval0", 'nom = "Downstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n'
                       'apres = ["amont0"]\napres_max = 40\ndelai_max = 10\n')
        self.assertEqual(core.check_sheet(core.sheet("aval0")), [])
        self.assertIn("TimeoutStartSec=53min", core.units_of(core.sheet("aval0"))[0])   # 10 + 40 of waiting + 3
        sheet("aval1", 'nom = "Downstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\napres = ["nexiste-pas"]\n')
        self.assertEqual(core.check_sheet(core.sheet("aval1")), [])   # a renamed upstream task must not drop this timer
        self.assertIn("task not found", core._upstream_state("nexiste-pas")[1])
        sheet("aval1b", 'nom = "Downstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\napres = ["aval1b", "Not An Id"]\n')
        self.assertEqual(len(core.check_sheet(core.sheet("aval1b"))), 2)

    def test_amont_fini_echoue_ou_absent_est_dit(self):
        import io
        sheet("amont-ok", 'nom = "Fetch OK"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        sheet("amont-ko", 'nom = "Fetch KO"\nquand = "daily"\nmoteur = "script"\ncommande = ["false"]\nreessais = 0\n')
        sheet("amont-rien", 'nom = "Fetch never run"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        core.launch("amont-ok")
        core.launch("amont-ko")
        sheet("aval2", 'nom = "Downstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n'
                       'apres = ["amont-ok", "amont-ko", "amont-rien"]\n')
        j = io.StringIO()
        text = core._wait_upstream(core.sheet("aval2"), j)   # nothing to wait for: returns at once
        self.assertIn("Fetch OK: finished OK", text)
        self.assertIn("Fetch KO: FAILED", text)
        self.assertIn("Fetch never run: no run in the last 6 h", text)
        self.assertIn("Never present old figures", text)
        self.assertNotIn("waiting for", j.getvalue())
        self.assertIn("Fetch KO: FAILED", core._prompt({**core.sheet("aval2"), "instructions": "Write the report.", "_upstream": text}, TMP))

    def test_amont_en_cours_est_attendu_puis_lu(self):
        import io
        sheet("amont-long", 'nom = "Fetch slow"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        d = core.runs_dir("amont-long") / "20991231-235959"
        d.mkdir(parents=True)
        base = {"task": "amont-long", "run": d.name, "name": "Fetch slow", "started": time.time() - 60, "pid": os.getpid(),
                "boot": core._boot_id(), "pid_started": core._process_start(os.getpid())}
        (d / "run.json").write_text(json.dumps({**base, "status": "en_cours"}))
        self.assertTrue(core._upstream_state("amont-long")[0])
        sheet("aval3", 'nom = "Downstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\napres = ["amont-long"]\n')

        def dormir(_):   # the upstream task finishes while we wait
            (d / "run.json").write_text(json.dumps({**base, "status": "ok", "duration": 120}))
        vrai, core.time.sleep = core.time.sleep, dormir
        try:
            j = io.StringIO()
            text = core._wait_upstream(core.sheet("aval3"), j)
        finally:
            core.time.sleep = vrai
            shutil.rmtree(d.parent, ignore_errors=True)
        self.assertIn("waiting for the tasks this one summarises", j.getvalue())
        self.assertIn("Fetch slow: finished OK", text)


class Serveur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["HOST"], os.environ["PORT"] = "127.0.0.1", "18410"
        cls.srv = server.ThreadingHTTPServer(("127.0.0.1", 18410), server.Page)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        time.sleep(.2)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def req(self, path, corps=None, headers=None):
        r = urllib.request.Request(f"http://127.0.0.1:18410{path}", json.dumps(corps).encode() if corps is not None else None,
                                   {"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r, timeout=20) as x:
                return x.status, json.loads(x.read()) if "json" in x.headers.get("Content-Type", "") else x.read()
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_etat_et_page(self):
        code, d = self.req("/api/etat")
        self.assertEqual(code, 200)
        self.assertIn("taches", d)
        code, html = self.req("/")
        self.assertIn(b"Routines", html)

    def test_ecriture_exige_l_entete(self):
        self.assertEqual(self.req("/api/pause", {"id": "x"})[0], 403)
        self.assertEqual(self.req("/api/pause", {"id": "../x", "paused": True}, {"X-Routines": "1"})[0], 400)

    def test_masquer_une_alerte(self):
        faux_passage("alt-s", "20261119-080000", "echec", time.time())
        ouvertes = lambda: self.req("/api/state")[1]["counters"]["alerts"]  # noqa: E731
        before = ouvertes()
        self.assertEqual(self.req("/api/alert", {"task": "alt-s", "run": "20261119-080000"})[0], 403)
        self.assertEqual(self.req("/api/alert", {"task": "alt-s", "run": "20261119-080000"}, {"X-Routines": "1"})[0], 200)
        self.assertEqual(ouvertes(), before - 1)
        self.assertEqual(self.req("/api/alert", {"task": "alt-s", "run": "20261119-080000", "hide": False},
                                  {"X-Routines": "1"})[0], 200)
        self.assertEqual(ouvertes(), before)
        self.assertEqual(self.req("/api/alert", {"task": "alt-s", "run": "x"}, {"X-Routines": "1"})[0], 400)

    def test_prochain_ne_se_dit_plus_il_y_a(self):
        # while the timer's service runs, systemd keeps the time of the run that just left (it re-arms only at the
        # end): a "next run" in the past must never be shown
        sheet("battement", 'nom = "Battement"\nquand = "*:00/15"\nmoteur = "haiku"\nconsigne = "c"\n')
        mins = [{"unit": "routine-battement.timer", "service": "routine-battement.service", "name": "Battement",
                "when": "every 15 min", "next": time.time() - 30, "last": time.time() - 30,
                "running": True, "result": "ok", "code": "", "system": False, "active": True,
                "command": "", "directory": "", "ours": True}]
        t = next(x for x in core.task_views(mins) if x["id"] == "battement")
        self.assertTrue(t["next"] and t["next"] > time.time(), t["next"])
        lu = server.inventory
        server.inventory = lambda fresh=False: {"timers": mins, "crontab": [], "agents": [], "read_at": time.time()}
        try:
            code, d = self.req("/api/state")
        finally:
            server.inventory = lu
        self.assertEqual(code, 200)
        self.assertFalse([x for x in d["tasks"] if x.get("next") and x["next"] < d["now"]])

    def test_dernier_passage_meme_noye_par_les_autres(self):
        # daily tasks must not read "never run" because busier tasks filled a shared window
        sheet("rare-q", 'nom = "Rare"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "c"\n')
        faux_passage("rare-q", "20261201-040000", "ok", time.time() - 90000)
        for i in range(401):
            faux_passage("bavarde", f"20261223-{i:06d}", "ok", time.time() - 500 + i)
        t = next(x for x in core.task_views([]) if x["id"] == "rare-q")
        self.assertEqual(t["last"]["run"], "20261201-040000")
        shutil.rmtree(core.runs_dir("bavarde"))

    def test_etat_borne_trie_et_compte_tout(self):
        t = time.time()
        old_stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(t - 80000))
        day_stamp = time.strftime("%Y%m%d", time.localtime(t))
        sheet("vieil-echec", 'nom = "Vieil"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "c"\n')
        faux_passage("vieil-echec", old_stamp, "echec", t - 80000)
        for i in range(320):
            faux_passage("bavarde2", f"{day_stamp}-{i:06d}", "ok", t - 400 + i)
        d = self.req("/api/state")[1]
        debuts = [j["started"] for j in d["runs"]]
        self.assertEqual(debuts, sorted(debuts, reverse=True))
        self.assertLess(len(debuts), 320)
        self.assertIn("vieil-echec", [j["task"] for j in d["runs"]])
        # paused after the failure: it no longer waits for an action
        before = d["counters"]["alerts"]
        core.set_paused("vieil-echec", True)
        d = self.req("/api/state")[1]
        self.assertEqual(d["counters"]["alerts"], before - 1)
        self.assertEqual(next(j for j in d["runs"] if j["task"] == "vieil-echec")["settled"], "pause")
        core.set_paused("vieil-echec", False)
        # pause set by the script: a decision is expected, the failure stays open and the reason is given
        core.set_paused("vieil-echec", True, by="script", reason="decide")
        d = self.req("/api/state")[1]
        self.assertEqual(d["counters"]["alerts"], before)
        v = next(x for x in d["tasks"] if x["id"] == "vieil-echec")
        self.assertEqual((v["paused_by"], v["pause_reason"]), ("script", "decide"))
        core.set_paused("vieil-echec", False)
        shutil.rmtree(core.runs_dir("bavarde2"))
        shutil.rmtree(core.runs_dir("vieil-echec"))

    def test_hote_inconnu(self):
        self.assertEqual(self.req("/api/etat", headers={"Host": "evil.example:18410"})[0], 421)

    def test_page_fermee_avant_la_reponse(self):
        # BrokenPipeError when a page closes during /api/etat
        class Coupe:
            def write(self, _):
                raise BrokenPipeError(32, "Broken pipe")
        h = object.__new__(server.Page)
        h.request_version, h.requestline, h.command, h.client_address = "HTTP/1.1", "GET / HTTP/1.1", "GET", ("x", 0)
        h.wfile, h.close_connection = Coupe(), False
        h._json({"ok": True})
        self.assertTrue(h.close_connection)

    def test_creer_refuse_script_commande_dossier(self):
        e = {"X-Routines": "1"}
        for f in ({"name": "S", "when": "daily", "engine": "script", "instructions": "c"},
                  {"name": "C", "when": "daily", "engine": "haiku", "instructions": "c", "command": ["sh", "-c", "id"]},
                  {"name": "D", "when": "daily", "engine": "haiku", "instructions": "c", "directory": "/"}):
            code, d = self.req("/api/creer", {"sheet": f}, e)
            self.assertEqual(code, 400, d)
        self.assertFalse(any(p.stem in ("s", "c", "d") for p in (TMP / "taches").glob("*.toml")))

    def test_csp_et_taille(self):
        r = urllib.request.urlopen("http://127.0.0.1:18410/", timeout=10)
        self.assertIn("script-src 'self'", r.headers.get("Content-Security-Policy", ""))
        r.close()
        code, d = self.req("/api/pause", {"id": "x"}, {"X-Routines": "1", "Content-Length": "-1"})
        self.assertEqual(code, 400)


class ScriptModel(unittest.TestCase):
    def test_script_modele_visibilite(self):
        t = {"id": "demo", "name": "Demo", "engine": "script", "model": "agy-neon",
             "command": ["python3", "x.py"], "when": "daily", "output": "resultat",
             "notify": "echec", "time_limit": 30, "active": True}
        self.assertEqual(core.check_sheet(t), [])
        v = core._task_view(t, {}, {}, {})
        self.assertEqual(v["engine_family"], "agy")
        self.assertTrue(v["engine_text"].startswith("Script · Antigravity"))


class Examples(unittest.TestCase):
    """The sheets shipped in tasks/ are valid, and the draft example runs from end to end without any AI."""

    def test_sheets_are_valid(self):
        sheets = sorted((ROOT_DIR / "tasks").glob("*.toml"))
        self.assertEqual(len(sheets), 3)
        for p in sheets:
            self.assertEqual(core.check_sheet(core.read_sheet(p)), [], p.name)

    def test_only_a_waiting_switched_off_sheet_may_lack_its_engine(self):
        t = core.read_sheet(ROOT_DIR / "tasks" / "daily-summary.toml")
        for change in ({"waiting": ""}, {"active": True}):
            self.assertIn("unknown engine: my-engine", core.check_sheet({**t, **change}), change)

    def test_draft_waits_for_approval(self):
        t = core.read_sheet(ROOT_DIR / "tasks" / "announcement-draft.toml")
        sheet("example-draft", 'nom = "Draft"\nquand = "daily"\nmoteur = "script"\nsortie = "brouillons"\n'
                               f'dossier = "{ROOT_DIR}"\ncommande = {json.dumps(t["command"])}\n')
        self.assertEqual(core.launch("example-draft"), 0)
        run = core.runs("example-draft")[0]
        draft = core.run("example-draft", run["run"])["drafts"][0]
        self.assertEqual(draft["status"], "a_valider")
        with self.assertRaises(core.Refused):
            core.mark_published("example-draft", run["run"], draft["id"])
        core.change_draft("example-draft", run["run"], draft["id"], "valider")
        self.assertEqual(core.mark_published("example-draft", run["run"], draft["id"])["status"], "publie")

    def test_drafts_decided_in_another_page_are_not_counted_here(self):
        script = TMP / "elsewhere.py"
        script.write_text("import json,os\njson.dump([{'title':'A','text':'b'}],open(os.environ['DRAFTS_DIR']+'/drafts.json','w'))\n")
        sheet("elsewhere-draft", f'nom = "Elsewhere"\nquand = "daily"\nmoteur = "script"\nsortie = "brouillons"\ncommande = ["python3", "-I", "{script}"]\n')
        before = server.overview()["counters"]["to_review"]
        self.assertEqual(core.launch("elsewhere-draft"), 0)
        self.assertEqual(server.overview()["counters"]["to_review"], before + 1)
        job = {"task": "elsewhere-draft", "run": "r", "status": "ok", "drafts": 1}
        with mock.patch.object(core, "REVIEW_ELSEWHERE", ["elsewhere-*"]), mock.patch.object(core, "REVIEW_URL", "https://content.example/"):
            view = server.overview()
            self.assertEqual((view["counters"]["to_review"], view["review_elsewhere"]["count"]), (before, 1))
            self.assertIn("https://content.example/", core.message({"name": "x", "notify": "echec"}, job))
        self.assertIn("#to-review", core.message({"name": "x", "notify": "echec"}, job))


if __name__ == "__main__":
    unittest.main()
