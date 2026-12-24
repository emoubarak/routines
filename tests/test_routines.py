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
import urllib.error
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
os.environ["ROUTINES_CONFIG"] = os.devnull
TMP = Path(tempfile.mkdtemp(prefix="routines-tests-"))
for k, sous in (("ROUTINES_TACHES", "taches"), ("ROUTINES_DONNEES", "donnees"), ("ROUTINES_UNITES", "unites"),
                ("ROUTINES_REGLAGES", "reglages.json")):
    os.environ[k] = str(TMP / sous)
(TMP / "taches").mkdir()
FAUX = TMP / "systemctl"
FAUX.write_text(f"#!/bin/sh\necho \"$@\" >> {TMP}/appels\ncase \"$*\" in *is-enabled*) echo disabled;; *list-timers*) echo '[]';; esac\nexit 0\n")
FAUX.chmod(0o755)
os.environ["ROUTINES_SYSTEMCTL"] = str(FAUX)
FAUX_RUN = TMP / "systemd-run"
FAUX_RUN.write_text(f"#!/bin/sh\necho \"$@\" >> {TMP}/appels-run\nexit 0\n")
FAUX_RUN.chmod(0o755)
os.environ["ROUTINES_SYSTEMD_RUN"] = str(FAUX_RUN)
os.environ["ROUTINES_BROWSER_AGENTS"] = str(TMP / "no-agents")
os.environ["ROUTINES_PROJECTS"] = str(TMP / "projects")
os.environ["ROUTINES_TELEGRAM_ENV"] = str(TMP / "no-telegram.env")
sys.path.insert(0, str(ROOT_DIR))
import ia  # noqa: E402
import phrase  # noqa: E402
import routines  # noqa: E402
import serveur  # noqa: E402


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def fiche(ident, texte):
    (TMP / "taches" / f"{ident}.toml").write_text(texte)


class Quand(unittest.TestCase):
    def test_anglais(self):
        self.assertEqual(routines.quand("mon 10:30")["texte"], "every Monday at 10:30")
        self.assertEqual(routines.quand("Mon..Fri 9:00")["texte"], "Monday to Friday at 09:00")
        self.assertEqual(routines.quand("*-*-01 07:00")["texte"], "on the 1st of each month at 07:00")
        self.assertEqual(routines.quand("*-*-22 07:00")["texte"], "on the 22nd of each month at 07:00")
        self.assertEqual(routines.quand("hourly")["texte"], "every hour on the hour")
        self.assertEqual(routines.quand("Mon,Thu 12:00")["texte"], "every Monday and Thursday at 12:00")
        self.assertEqual(routines.quand("Sat,Sun 09:00")["texte"], "every Saturday and Sunday at 09:00")
        self.assertEqual(routines.quand("*-*-* 00/3:20")["texte"], "every 3 h, at minute 20")
        self.assertEqual(routines.quand("*:00/15")["texte"], "every 15 min")
        self.assertEqual(routines.quand("*-03-14 07:00")["texte"], "every year on 14 March at 07:00")
        self.assertEqual(routines.en_anglais("*-*-* 00/1:00:00"), "every hour")
        self.assertEqual(routines.en_anglais("*-*-* *:00/1:00"), "every minute")
        self.assertEqual(len(routines.quand("daily", 3)["prochains"]), 3)

    def test_refus(self):
        with self.assertRaises(routines.Refus):
            routines.quand("n'importe quoi")
        for piege in ("--version", "--help", "daily\nOnCalendar=hourly", ["daily"]):
            with self.assertRaises(routines.Refus):
                routines.quand(piege)

    def test_listes_d_heures_sans_erreur(self):
        self.assertEqual(routines.quand("*-*-* 09,18:00")["texte"], "every day at 09:00 and 18:00")
        self.assertIsInstance(routines.quand("*:00,30")["texte"], str)   # rare form: returned as is, never an error
        self.assertEqual(routines.en_anglais("*-*-* 09,xx:00"), "*-*-* 09,xx:00")


class Fiches(unittest.TestCase):
    def test_verifier(self):
        fiche("bonne", 'nom = "Good"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "do it"\n')
        self.assertEqual(routines.verifier(routines.fiche("bonne")), [])
        fiche("bad", 'nom = "M"\nquand = "never-ish"\nmoteur = "gpt-99"\n')
        pb = " ".join(routines.verifier(routines.fiche("bad")))
        self.assertIn("unknown engine", pb)
        self.assertIn("not readable by systemd", pb)

    def test_types_et_dossiers(self):
        fiche("types", 'nom = "T"\nquand = ["daily"]\nmoteur = 5\nsortie = ["x"]\ndelai_max = true\n')
        pb = " ".join(routines.verifier(routines.fiche("types")))
        for champ in ("quand", "moteur", "sortie", "delai_max"):
            self.assertIn(champ, pb)
        fiche("sans-projet", 'nom = "P"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "c"\nprojet = "nobody/nothing"\n')
        self.assertIn("project not found", " ".join(routines.verifier(routines.fiche("sans-projet"))))
        routines.appliquer()   # broken sheets do not stop apply
        self.assertTrue(any(t["id"] == "types" and t["problemes"] for t in routines.vue_taches([])))

    def test_ecrire_refuse_l_injection(self):
        for nom in ("ligne\nmoteur = \"script\"", "a\x00b"):
            with self.assertRaises(routines.Refus):
                routines.ecrire_fiche("injection", {"nom": nom, "quand": "daily", "moteur": "haiku", "consigne": "c"})
        self.assertFalse((TMP / "taches" / "injection.toml").exists())

    def test_ecrire_relire(self):
        p = routines.ecrire_fiche("ecrite", {"nom": "Written “here”", "quand": "Mon *-*-* 10:30", "moteur": "local:qwen3.8-flash-next",
                                             "consigne": "ligne 1\nligne \"2\"", "sortie": "brouillons", "delai_max": 12})
        t = routines.lire_fiche(p)
        self.assertEqual(t["consigne"], 'ligne 1\nligne "2"')
        self.assertEqual(t["nom"], "Written “here”")
        self.assertEqual(t["delai_max"], 12)
        with self.assertRaises(routines.Refus):
            routines.ecrire_fiche("ecrite", {"nom": "x"})
        with self.assertRaises(routines.Refus):
            routines.ecrire_fiche("../evasion", {"nom": "x"})
        with self.assertRaises(routines.Refus):
            routines.ecrire_fiche("sans-heure", {"nom": "x", "moteur": "haiku", "consigne": "c"})

    def test_appliquer_ne_touche_que_les_siennes(self):
        u = TMP / "unites"
        u.mkdir(exist_ok=True)
        (u / "autre.timer").write_text("[Timer]\n")
        (u / "routine-orpheline.timer").write_text("# Generated by routines\n")
        (u / "routine-a-la-main.timer").write_text("# written by someone\n")
        fiche("planifiee", 'nom = "P"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "c"\n')
        routines.appliquer()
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
        fiche("scr", f'nom = "Script"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(routines.lancer("scr"), 0)
        j = routines.passages("scr")[0]
        self.assertEqual(j["statut"], "ok")
        self.assertEqual(j["brouillons"], 1)
        p = routines.passage("scr", j["passage"])
        self.assertIn("bonjour", p["resultat"])
        b = p["brouillons"][0]
        self.assertEqual(b["lien"], "")   # only an http(s) link passes
        routines.changer_brouillon("scr", j["passage"], b["id"], "valider", "merci beaucoup")
        b2 = routines.passage("scr", j["passage"])["brouillons"][0]
        self.assertEqual((b2["statut"], b2["texte"], b2["propose"]), ("valide", "merci beaucoup", "merci"))
        with self.assertRaises(routines.Refus):
            routines.changer_brouillon("scr", j["passage"], b["id"], "valider", "   ")

    def test_medias_du_post(self):
        script = TMP / "script-medias.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\nos.mkdir(d+'/medias')\nopen(d+'/medias/a.jpg','w').write('img')\n"
                          "os.symlink('/etc/hostname',d+'/medias/lien.jpg')\n"
                          "json.dump([{'texte':'x','medias':['a.jpg','../passage.json','lien.jpg',3,'x.html']}],open(d+'/brouillons.json','w'))\n")
        fiche("med", f'nom = "Med"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(routines.lancer("med"), 0)
        p = routines.passages("med")[0]["passage"]
        self.assertEqual(routines.passage("med", p)["brouillons"][0]["medias"], ["a.jpg", "lien.jpg"])
        self.assertEqual(routines.fichier_media("med", p, "a.jpg").read_text(), "img")
        for n in ("lien.jpg", "../passage.json", "absent.jpg", "x.html"):
            with self.assertRaises(routines.Refus):
                routines.fichier_media("med", p, n)
        self.assertEqual(routines.changer_brouillon("med", p, "1", "valider", "y")["medias"], ["a.jpg", "lien.jpg"])

    def test_limite_refuse_la_validation(self):
        script = TMP / "script-limite.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump([{'texte':'x'*12,'limite':10},{'texte':'ok','limite':True}],open(d+'/brouillons.json','w'))\n")
        fiche("lim", f'nom = "Lim"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(routines.lancer("lim"), 0)
        j = routines.passages("lim")[0]
        b1, b2 = routines.passage("lim", j["passage"])["brouillons"]
        self.assertEqual((b1.get("limite"), "limite" in b2), (10, False))   # a boolean is not a limit
        with self.assertRaises(routines.Refus):
            routines.changer_brouillon("lim", j["passage"], "1", "valider")
        with self.assertRaises(routines.Refus):   # edited text still too long: nothing is saved
            routines.changer_brouillon("lim", j["passage"], "1", "valider", "y  " * 6)
        self.assertEqual(routines.passage("lim", j["passage"])["brouillons"][0]["statut"], "a_valider")
        self.assertEqual(routines.changer_brouillon("lim", j["passage"], "1", "valider", "assez  \n co")["statut"], "valide")

    def test_arreter_la_conversation(self):
        script = TMP / "script-arret.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump([{'texte':'merci','ref':'c|ttc|abc'},{'texte':'non','ref':'c|ttc|def'}],open(d+'/brouillons.json','w'))\n")
        fiche("arr", f'nom = "Arr"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(routines.lancer("arr"), 0)
        j = routines.passages("arr")[0]
        b = routines.changer_brouillon("arr", j["passage"], "1", "arreter")
        self.assertEqual((b["statut"], b.get("arrete")), ("rejete", True))
        arretes = lambda: sorted(x["ref"] for x in routines.brouillons_tous() if x["tache"] == "arr" and x.get("arrete"))  # noqa: E731
        self.assertEqual(arretes(), ["c|ttc|abc"])
        routines.changer_brouillon("arr", j["passage"], "1", "remettre")
        self.assertEqual(arretes(), [])
        self.assertEqual(routines.passage("arr", j["passage"])["brouillons"][0]["statut"], "a_valider")

    def test_publier_seulement_un_valide(self):
        script = TMP / "script2.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump([{'texte':'merci','ref':'yt:abc'},{'texte':'non'}],open(d+'/brouillons.json','w'))\n")
        fiche("pub", f'nom = "Pub"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(routines.lancer("pub"), 0)
        j = routines.passages("pub")[0]
        b1, b2 = routines.passage("pub", j["passage"])["brouillons"]
        self.assertEqual(b1["ref"], "yt:abc")
        with self.assertRaises(routines.Refus):   # to review: refused
            routines.marquer_publie("pub", j["passage"], b1["id"])
        routines.changer_brouillon("pub", j["passage"], b1["id"], "valider")
        routines.marquer_publie("pub", j["passage"], b1["id"], "https://x.example/c")
        b = routines.passage("pub", j["passage"])["brouillons"][0]
        self.assertEqual((b["statut"], b["lien"], b["ref"]), ("publie", "https://x.example/c", "yt:abc"))
        with self.assertRaises(routines.Refus):   # published: no longer editable
            routines.changer_brouillon("pub", j["passage"], b1["id"], "rejeter")

    def test_attente_et_rejeter_en_ligne_de_commande(self):
        import contextlib
        import io
        script = TMP / "script3.py"
        script.write_text("import json,os\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump([{'texte':'a','ref':'r1'},{'texte':'b','ref':'r2'},{'texte':'c','ref':'r3'}],open(d+'/brouillons.json','w'))\n")
        fiche("att", f'nom = "Att"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        self.assertEqual(routines.lancer("att"), 0)
        p = routines.passages("att")[0]["passage"]
        routines.changer_brouillon("att", p, "2", "valider")
        routines.changer_brouillon("att", p, "3", "rejeter")

        def cli(*a):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = routines.main(list(a))
            return code, out.getvalue()
        code, out = cli("attente", "att")
        self.assertEqual(code, 0)
        self.assertEqual(sorted((b["ref"], b["statut"]) for b in json.loads(out)), [("r1", "a_valider"), ("r2", "valide")])
        code, out = cli("rejeter", "att", p, "2")   # an approved one: rejected, it will not go out
        self.assertEqual((code, json.loads(out)["statut"]), (0, "rejete"))
        self.assertEqual([b["ref"] for b in json.loads(cli("attente", "att")[1])], ["r1"])
        self.assertEqual(json.loads(cli("valides", "att")[1]), [])
        routines.changer_brouillon("att", p, "1", "valider")
        routines.marquer_publie("att", p, "1")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli("rejeter", "att", p, "1")[0], 1)   # published: refused, nothing changes
        self.assertEqual(routines.passage("att", p)["brouillons"][0]["statut"], "publie")

    def test_reessai_apres_echec(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        fiche("rate", 'nom = "Failing"\nquand = "daily"\nmoteur = "script"\ncommande = ["false"]\nreessais = 1\nreessai_min = 7\n')
        self.assertEqual(routines.lancer("rate"), 1)
        appels = (TMP / "appels-run").read_text()
        self.assertIn("--on-active=7m", appels)
        self.assertIn("lancer rate --par reessai", appels)
        self.assertEqual(routines.passages("rate")[0]["reessai_min"], 7)
        (TMP / "appels-run").unlink()
        self.assertEqual(routines.lancer("rate", "reessai"), 1)   # the new attempt fails too: no other (reessais = 1)
        self.assertFalse((TMP / "appels-run").exists())
        self.assertIsNone(routines.passages("rate")[0].get("reessai_min"))
        self.assertIn("No more automatic retries", routines.message(routines.fiche("rate"), routines.passages("rate")[0]))

    def test_pas_de_reessai_si_zero_ou_ok(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        fiche("zero", 'nom = "Zero"\nquand = "daily"\nmoteur = "script"\ncommande = ["false"]\nreessais = 0\n')
        fiche("bon", 'nom = "Bon"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        routines.lancer("zero")
        routines.lancer("bon")
        self.assertFalse((TMP / "appels-run").exists())

    def test_rattraper_les_interrompus(self):
        (TMP / "appels-run").unlink(missing_ok=True)
        fiche("coupee", 'nom = "Cut"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        d = routines.dossier_passages("coupee") / "20990101-000000"
        d.mkdir(parents=True)
        (d / "passage.json").write_text(json.dumps({"tache": "coupee", "passage": d.name, "statut": "interrompu",
                                                     "debut": time.time() - 600, "nom": "Cut"}))
        self.assertIn("coupee", routines.rattraper())
        self.assertIn("lancer coupee --par rattrapage", (TMP / "appels-run").read_text())

    def test_auto_engine(self):
        self.assertFalse(ia.moteur_inconnu("auto"))
        before = ia.modeles_locaux
        try:
            ia.modeles_locaux = lambda: [{"id": "some-model", "nom": "x", "charge": True}]
            self.assertEqual(ia.resoudre("auto"), "local:some-model")
            ia.modeles_locaux = lambda: [{"id": "some-model", "nom": "x", "charge": False}]
            self.assertEqual(ia.resoudre("auto"), "agy-carbon")   # not loaded: never loaded on demand
            self.assertEqual(ia.resoudre("haiku"), "haiku")
        finally:
            ia.modeles_locaux = before

    def test_brouillons_bruts_ne_cassent_rien(self):
        d = routines.dossier_passages("brut") / "20260102-030405"
        d.mkdir(parents=True)
        (d / "passage.json").write_text(json.dumps({"tache": "brut", "passage": "20260102-030405", "nom": "B", "debut": 5,
                                                    "statut": "interrompu"}))
        (d / "brouillons.json").write_text(json.dumps([{"texte": "a", "statut": "valide"}, {"id": "1/x", "texte": "b"},
                                                       "not an object", {"texte": "c", "statut": "publie", "id": "1"}]))
        lot = [b for b in routines.brouillons_tous() if b["tache"] == "brut"]
        self.assertEqual(sorted(b["id"] for b in lot), ["1", "2", "4"])          # numbers = rank, never duplicated
        self.assertTrue(all(b["statut"] == "a_valider" for b in lot))            # the agent approves nothing itself
        routines.changer_brouillon("brut", "20260102-030405", "4", "valider")   # killed run: cleaned at the first action
        self.assertTrue(json.loads((d / "passage.json").read_text())["brouillons_normalises"])
        self.assertEqual([b["statut"] for b in routines.passage("brut", "20260102-030405")["brouillons"]], ["a_valider", "a_valider", "valide"])
        routines.changer_brouillon("brut", "20260102-030405", "1", "rejeter", "")   # rejecting an emptied text is allowed

    def test_brouillons_d_un_passage_en_cours_caches(self):
        d = routines.dossier_passages("encours") / "20260102-030405"
        d.mkdir(parents=True)
        (d / "passage.json").write_text(json.dumps({"tache": "encours", "passage": "20260102-030405", "nom": "E", "debut": 5,
                                                    "statut": "en_cours", "pid": os.getpid(), "boot": routines._boot_id(),
                                                    "pid_debut": routines._debut_processus(os.getpid())}))
        (d / "brouillons.json").write_text('[{"texte": "x"}]')
        self.assertFalse([b for b in routines.brouillons_tous() if b["tache"] == "encours"])
        with self.assertRaises(routines.Refus):
            routines.changer_brouillon("encours", "20260102-030405", "1", "valider")

    def test_numero_repris_apres_reboot(self):
        j = {"statut": "en_cours", "pid": os.getpid(), "boot": "un-autre-demarrage", "pid_debut": routines._debut_processus(os.getpid())}
        self.assertEqual(routines._vivant(j)["statut"], "interrompu")
        j = {"statut": "en_cours", "pid": os.getpid(), "boot": routines._boot_id(), "pid_debut": "1"}
        self.assertEqual(routines._vivant(j)["statut"], "interrompu")
        j = {"statut": "en_cours", "pid": os.getpid(), "boot": routines._boot_id(), "pid_debut": routines._debut_processus(os.getpid())}
        self.assertEqual(routines._vivant(j)["statut"], "en_cours")

    def test_notifier_jamais_garde_les_brouillons(self):
        envoyes = []
        avant = routines._telegram
        routines._telegram = lambda: ("jeton", "chat")
        vrai = routines.urllib.request.urlopen
        class R:
            status = 200
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return b'{"result": {"message_id": 7}}'
        routines.urllib.request.urlopen = lambda url, corps, timeout: envoyes.append(corps) or R()
        avant_msgs, routines.MESSAGES = routines.MESSAGES, Path(tempfile.mkdtemp()) / "telegram.json"
        avant_don, routines.DONNEES = routines.DONNEES, routines.MESSAGES.parent
        try:
            t = {"nom": "N", "notifier": "jamais"}
            self.assertFalse(routines.notifier(t, {"statut": "echec", "tache": "n", "passage": "p", "resume": ""}))
            self.assertTrue(routines.notifier(t, {"statut": "ok", "brouillons": 2, "tache": "n", "passage": "p"}))
            self.assertEqual(len(envoyes), 1)
        finally:
            routines._telegram, routines.urllib.request.urlopen = avant, vrai
            routines.MESSAGES, routines.DONNEES = avant_msgs, avant_don

    def test_message_traite_quitte_le_chat(self):
        import json as _j
        rac = Path(tempfile.mkdtemp())
        avant = (routines.DONNEES, routines.MESSAGES, routines._jeton_bot, routines._api_telegram)
        routines.DONNEES, routines.MESSAGES = rac, rac / "telegram.json"
        appels = []
        routines._jeton_bot = lambda: "jeton"
        routines._api_telegram = lambda jeton, methode, corps: appels.append((methode, corps["message_id"])) or {}
        try:
            d = rac / "passages" / "n" / "20261124-100000"
            d.mkdir(parents=True)
            (d / "passage.json").write_text(_j.dumps({"statut": "ok", "tache": "n", "passage": "20261124-100000", "brouillons_normalises": True}))
            (d / "brouillons.json").write_text(_j.dumps([{"id": "1", "texte": "a", "statut": "a_valider"}]))
            routines._retenir_message({"tache": "n", "passage": "20261124-100000", "genre": "brouillons", "chat": "c", "mid": 1, "at": time.time()})
            routines._retenir_message({"tache": "n", "passage": "20261124-100000", "genre": "brouillons", "chat": "c", "mid": 2, "at": time.time()})
            self.assertEqual(appels, [("deleteMessage", 1)])   # the newer one replaces the older
            self.assertEqual(routines.balayer_telegram(), 0)   # one draft is still waiting
            (d / "brouillons.json").write_text(_j.dumps([{"id": "1", "texte": "a", "statut": "valide"}]))
            self.assertEqual(routines.balayer_telegram(), 1)
            self.assertEqual(appels[-1], ("deleteMessage", 2))
            self.assertEqual(routines.balayer_telegram(), 0)
        finally:
            routines.DONNEES, routines.MESSAGES, routines._jeton_bot, routines._api_telegram = avant

    def test_no_alert_before_the_retry(self):
        sent = []
        before = (routines._telegram, routines._api_telegram, routines.MESSAGES, routines.DONNEES)
        root = Path(tempfile.mkdtemp())
        routines.DONNEES, routines.MESSAGES = root, root / "telegram.json"
        routines._telegram = lambda: ("token", "chat")
        routines._api_telegram = lambda j, m, c: sent.append(c["text"]) or {"result": {"message_id": 9}}
        try:
            t = {"nom": "N", "notifier": "echec"}
            self.assertFalse(routines.notifier(t, {"statut": "echec", "tache": "n", "passage": "p1", "resume": "boom", "reessai_min": 20}))
            self.assertEqual(sent, [])
            self.assertTrue(routines.notifier(t, {"statut": "echec", "tache": "n", "passage": "p2", "resume": "boom"}))
            self.assertEqual(len(sent), 1)
        finally:
            routines._telegram, routines._api_telegram, routines.MESSAGES, routines.DONNEES = before

    def test_echec_et_delai(self):
        fiche("rate", 'nom = "Failing"\nquand = "daily"\nmoteur = "script"\ncommande = ["sh", "-c", "echo oops >&2; exit 3"]\n')
        self.assertEqual(routines.lancer("rate"), 1)
        j = routines.passages("rate")[0]
        self.assertEqual(j["statut"], "echec")
        self.assertIn("code 3", j["resume"])
        self.assertIn("oops", routines.passage("rate", j["passage"])["journal"])

    def test_en_cours_mort_dit_interrompu(self):
        d = routines.dossier_passages("fantome") / "20260101-000000"
        d.mkdir(parents=True)
        (d / "passage.json").write_text(json.dumps({"tache": "fantome", "passage": "20260101-000000", "nom": "F", "debut": 1,
                                                    "statut": "en_cours", "pid": 999999}))
        self.assertEqual(routines.passages("fantome")[0]["statut"], "interrompu")

    def test_passage_refuse_les_chemins(self):
        for t, p in (("../x", "20260101-000000"), ("scr", "../../etc")):
            with self.assertRaises(routines.Refus):
                routines.passage(t, p)


def faux_passage(ident, horodatage, statut, debut, **plus):
    d = routines.dossier_passages(ident) / horodatage
    d.mkdir(parents=True, exist_ok=True)
    (d / "passage.json").write_text(json.dumps({"tache": ident, "passage": horodatage, "nom": ident, "statut": statut,
                                                "debut": debut, **plus}))


class Alertes(unittest.TestCase):
    def test_echec_suivi_d_un_succes_est_resolu(self):
        t = time.time()
        faux_passage("alt-a", "20261118-184500", "echec", t - 3000)
        faux_passage("alt-a", "20261118-184837", "echec", t - 2800)
        faux_passage("alt-a", "20261118-190000", "ok", t - 2000)
        faux_passage("alt-b", "20261118-190000", "ok", t - 2000)
        faux_passage("alt-b", "20261118-191500", "delai", t - 1000)   # failure after the last success: stays open
        r = {(j["tache"], j["passage"]): j.get("regle") for j in routines.regler_alertes(routines.passages())}
        self.assertEqual(r[("alt-a", "20261118-184500")], "resolu")
        self.assertEqual(r[("alt-a", "20261118-184837")], "resolu")
        self.assertIsNone(r[("alt-b", "20261118-191500")])
        self.assertIsNone(r[("alt-b", "20261118-190000")])

    def test_echec_resolu_dit_quel_passage_l_a_regle(self):
        t = time.time()
        faux_passage("alt-f", "20261205-100000", "echec", t - 3000)
        faux_passage("alt-f", "20261205-100318", "ok", t - 2800, par="page", a_verifier=1)
        faux_passage("alt-f", "20261205-101500", "ok", t - 2000, par="minuteur")
        j = routines.passage("alt-f", "20261205-100000")   # the run page knows it too
        self.assertEqual(j["regle"], "resolu")
        self.assertEqual(j["regle_par"], {"passage": "20261205-101500", "debut": t - 2000, "par": "minuteur"})
        self.assertNotIn("regle", routines.passage("alt-f", "20261205-101500"))

    def test_succes_qui_laisse_a_verifier_ne_regle_rien(self):
        t = time.time()
        faux_passage("alt-v", "20261119-100000", "echec", t - 3000)
        faux_passage("alt-v", "20261119-101500", "ok", t - 2000, a_verifier=1)
        regle = lambda: next(j for j in routines.regler_alertes(routines.passages("alt-v"))  # noqa: E731
                             if j["statut"] == "echec").get("regle")
        self.assertIsNone(regle())
        faux_passage("alt-v", "20261119-103000", "ok", t - 1000, a_verifier=0)
        self.assertEqual(regle(), "resolu")

    def test_bilan_du_script(self):
        script = TMP / "bilan.py"
        script.write_text("import json,os\njson.dump({'a_verifier': 2}, open(os.environ['ROUTINES_PASSAGE']+'/bilan.json','w'))\n")
        fiche("bil", f'nom = "Report"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\n')
        self.assertEqual(routines.lancer("bil"), 0)
        self.assertEqual(routines.passages("bil")[0]["a_verifier"], 2)

    def test_masquer_et_remettre(self):
        faux_passage("alt-c", "20261119-080000", "echec", time.time())
        regle = lambda: next(j for j in routines.regler_alertes(routines.passages("alt-c"))).get("regle")  # noqa: E731
        self.assertIsNone(regle())
        routines.masquer_alerte("alt-c", "20261119-080000")
        self.assertEqual(regle(), "masque")
        self.assertEqual(routines.passages("alt-c")[0]["statut"], "echec")   # still in the history
        routines.masquer_alerte("alt-c", "20261119-080000", oui=False)
        self.assertIsNone(regle())
        for ident, h in (("alt-c", "20261119-090000"), ("../x", "20261119-080000"), ("alt-c", "../../etat")):
            with self.assertRaises(routines.Refus):
                routines.masquer_alerte(ident, h)


class EnAnglais(unittest.TestCase):
    """The page and its messages are in English; stored values are shown in English."""

    def test_messages_telegram(self):
        t = {"nom": "Report", "notifier": "toujours"}
        m = routines.message(t, {"statut": "echec", "tache": "bilan", "passage": "p", "resume": "boom", "reessai_min": 5})
        self.assertIn("failed", m)
        self.assertIn("Retrying in 5 min.", m)
        self.assertTrue(m.endswith("/#run/bilan/p"))
        self.assertIn("1 draft to review", routines.message(t, {"statut": "ok", "tache": "bilan", "passage": "p", "brouillons": 1}))
        deux = routines.message(t, {"statut": "ok", "tache": "bilan", "passage": "p", "brouillons": 2})
        self.assertIn("2 drafts to review", deux)
        self.assertTrue(deux.endswith("/#to-review"))
        self.assertIn("Done.", routines.message(t, {"statut": "ok", "tache": "bilan", "passage": "p"}))

    def test_le_moteur_demande_de_l_anglais_sauf_pour_les_brouillons(self):
        c = routines._consigne({"consigne": "Answer briefly, in another language", "sortie": "brouillons"}, Path("/x"))
        self.assertIn("in English, in the file /x/resultat.md", c)
        self.assertIn("even if the instructions above ask for another language", c)
        self.assertIn("never translate it to English", c)
        self.assertNotIn("brouillons.json", routines._consigne({"consigne": "c", "sortie": "resultat"}, Path("/x")))

    def test_libelles_des_moteurs(self):
        self.assertEqual(ia.libelle("haiku"), "Claude Haiku 5.5 (subscription)")
        self.assertEqual(ia.libelle("local:qwen3.8-flash-next"), "qwen3.8-flash-next (local)")
        self.assertEqual(routines.SORTIES["resultat"], "A result to read")

    def test_la_page_est_en_anglais(self):
        html = (ROOT_DIR / "web" / "index.html").read_text()
        self.assertIn('<html lang="en">', html)
        self.assertEqual(json.loads((ROOT_DIR / "web" / "manifest.webmanifest").read_text())["lang"], "en")
        for fichier in ("index.html", "manifest.webmanifest", "sw.js"):   # no accented text in what the page shows
            texte = re.sub(r"<!--.*?-->|^//.*$", "", (ROOT_DIR / "web" / fichier).read_text(), flags=re.S | re.M)
            self.assertFalse(re.search(r"[éèêàçùûôîœ]", texte), fichier)


class Phrase(unittest.TestCase):
    """"New task": the sentence is read by a model (here replaced by a canned answer); the code then checks every field."""

    def setUp(self):
        self.vus = []
        self.avant = (ia.une_reponse, ia.modeles_locaux, phrase.projets, phrase.profils_agents)
        ia.modeles_locaux = lambda: []
        phrase.projets, phrase.profils_agents = (lambda: ["acme/blog"]), (lambda: ["main-profile"])

    def tearDown(self):
        ia.une_reponse, ia.modeles_locaux, phrase.projets, phrase.profils_agents = self.avant

    def lire(self, texte, reponse):
        def faux(cle, systeme, contexte, delai=90):
            self.vus.append((systeme, contexte))
            return json.dumps(reponse), {"ms": 12, "cout": 0.0, "moteur": cle}
        ia.une_reponse = faux
        return phrase.comprendre(texte)

    def test_phrase_anglaise(self):
        r = self.lire("every Monday at 11, summarise the channel stats and notify me",
                      {"nom": "Weekly channel stats summary", "quand": "Mon *-*-* 11:00", "moteur": "", "consigne": "summarise the channel stats",
                       "projet": "", "profil": "", "sites": [], "sortie": "resultat", "notifier": "toujours", "note": ""})
        f = r["fiche"]
        self.assertEqual((f["nom"], f["notifier"], f["sortie"], f["moteur"]), ("Weekly channel stats summary", "toujours", "resultat", "agy-carbon"))
        self.assertEqual(f["quand"], "Mon *-*-* 11:00:00")
        self.assertEqual(f["quand_texte"], "every Monday at 11:00")
        self.assertEqual(f["id"], "weekly-channel-stats-summary")
        self.assertEqual(r["avertissements"], [])
        systeme, contexte = self.vus[0]
        self.assertIn("Request:\nevery Monday at 11, summarise the channel stats and notify me", contexte)
        self.assertIn("Today: ", contexte)
        self.assertIn("any language", systeme)
        self.assertIn("every Monday at 10:30", systeme)
        self.assertIn("notify me", systeme)

    def test_le_modele_repond_en_anglais_aux_valeurs_des_fiches(self):
        r = self.lire("notify me about drafts", {"nom": "N", "quand": "daily", "moteur": "", "consigne": "c", "projet": "", "profil": "",
                                                  "sites": [], "sortie": "drafts", "notifier": "always", "note": ""})
        self.assertEqual((r["fiche"]["sortie"], r["fiche"]["notifier"]), ("brouillons", "toujours"))
        r = self.lire("x", {"nom": "N", "quand": "daily", "moteur": "", "consigne": "c", "sortie": "bof", "notifier": "bof"})
        self.assertEqual((r["fiche"]["sortie"], r["fiche"]["notifier"]), ("resultat", "echec"))

    def test_avertissements_en_anglais(self):
        r = self.lire("summarise the stats with gpt-99", {"nom": "Stats", "quand": "", "moteur": "gpt-99", "consigne": "summarise the stats",
                                                          "projet": "nulle/part", "profil": "", "sites": [], "sortie": "resultat",
                                                          "notifier": "echec", "note": ""})
        self.assertEqual(r["fiche"]["quand"], "")
        av = " | ".join(r["avertissements"])
        self.assertIn("no time found in the sentence: please choose one", av)
        self.assertIn("unknown engine ('gpt-99')", av)
        self.assertIn("project 'nulle/part' not found in the projects folder: left empty", av)
        with self.assertRaises(routines.Refus) as e:
            phrase.comprendre("   ")
        self.assertEqual(str(e.exception), "the sentence is empty")


class EnvEtAmont(unittest.TestCase):
    """A task's environment file, upstream tasks to wait for, Telegram token file."""

    def test_env_fichier_arrive_au_script_sans_fuir(self):
        f = TMP / "jeton.env"
        f.write_text("# comment\nexport JETON_ESSAI='secret-abc123'\nVIDE=\nno equals sign\n")
        self.assertEqual(routines.lire_env(str(f)), {"JETON_ESSAI": "secret-abc123"})
        self.assertEqual(routines.lire_env(str(TMP / "absent.env")), {})
        fiche("avecenv", f'nom = "Env"\nquand = "daily"\nmoteur = "script"\n'
                         f'commande = ["sh", "-c", "test -n \\"$JETON_ESSAI\\" && echo recu"]\nenv_fichier = "{f}"\n')
        self.assertEqual(routines.lancer("avecenv"), 0)
        p = routines.passage("avecenv", routines.passages("avecenv")[0]["passage"])
        self.assertIn("recu", p["resultat"])
        self.assertNotIn("abc123", p["journal"] + p["resultat"])

    def test_telegram_env_file(self):
        before = routines.TELEGRAM_ENV
        try:
            routines.TELEGRAM_ENV = TMP / "telegram.env"
            routines.TELEGRAM_ENV.write_text("# bot\nTELEGRAM_BOT_TOKEN=tok\nTELEGRAM_CHAT_ID='42'\n")
            self.assertEqual(routines._telegram(), ("tok", "42"))
            routines.TELEGRAM_ENV.write_text("TELEGRAM_BOT_TOKEN=tok\nTELEGRAM_CHAT_ID=\n")
            self.assertIsNone(routines._telegram())
            routines.TELEGRAM_ENV.unlink()
            self.assertIsNone(routines._telegram())
        finally:
            routines.TELEGRAM_ENV = before

    def test_apres_inconnue_refusee_et_delai_du_minuteur(self):
        fiche("amont0", 'nom = "Upstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        fiche("aval0", 'nom = "Downstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n'
                       'apres = ["amont0"]\napres_max = 40\ndelai_max = 10\n')
        self.assertEqual(routines.verifier(routines.fiche("aval0")), [])
        self.assertIn("TimeoutStartSec=53min", routines.unites_de(routines.fiche("aval0"))[0])   # 10 + 40 of waiting + 3
        fiche("aval1", 'nom = "Downstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\napres = ["nexiste-pas"]\n')
        self.assertEqual(routines.verifier(routines.fiche("aval1")), [])   # a renamed upstream task must not drop this timer
        self.assertIn("task not found", routines._amont_etat("nexiste-pas")[1])
        fiche("aval1b", 'nom = "Downstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\napres = ["aval1b", "Not An Id"]\n')
        self.assertEqual(len(routines.verifier(routines.fiche("aval1b"))), 2)

    def test_amont_fini_echoue_ou_absent_est_dit(self):
        import io
        fiche("amont-ok", 'nom = "Fetch OK"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        fiche("amont-ko", 'nom = "Fetch KO"\nquand = "daily"\nmoteur = "script"\ncommande = ["false"]\nreessais = 0\n')
        fiche("amont-rien", 'nom = "Fetch never run"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        routines.lancer("amont-ok")
        routines.lancer("amont-ko")
        fiche("aval2", 'nom = "Downstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n'
                       'apres = ["amont-ok", "amont-ko", "amont-rien"]\n')
        j = io.StringIO()
        texte = routines._attendre_amont(routines.fiche("aval2"), j)   # nothing to wait for: returns at once
        self.assertIn("Fetch OK: finished OK", texte)
        self.assertIn("Fetch KO: FAILED", texte)
        self.assertIn("Fetch never run: no run in the last 6 h", texte)
        self.assertIn("Never present old figures", texte)
        self.assertNotIn("waiting for", j.getvalue())
        self.assertIn("Fetch KO: FAILED", routines._consigne({**routines.fiche("aval2"), "consigne": "Write the report.", "_amont": texte}, TMP))

    def test_amont_en_cours_est_attendu_puis_lu(self):
        import io
        fiche("amont-long", 'nom = "Fetch slow"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\n')
        d = routines.dossier_passages("amont-long") / "20991231-235959"
        d.mkdir(parents=True)
        base = {"tache": "amont-long", "passage": d.name, "nom": "Fetch slow", "debut": time.time() - 60, "pid": os.getpid(),
                "boot": routines._boot_id(), "pid_debut": routines._debut_processus(os.getpid())}
        (d / "passage.json").write_text(json.dumps({**base, "statut": "en_cours"}))
        self.assertTrue(routines._amont_etat("amont-long")[0])
        fiche("aval3", 'nom = "Downstream"\nquand = "daily"\nmoteur = "script"\ncommande = ["true"]\napres = ["amont-long"]\n')

        def dormir(_):   # the upstream task finishes while we wait
            (d / "passage.json").write_text(json.dumps({**base, "statut": "ok", "duree": 120}))
        vrai, routines.time.sleep = routines.time.sleep, dormir
        try:
            j = io.StringIO()
            texte = routines._attendre_amont(routines.fiche("aval3"), j)
        finally:
            routines.time.sleep = vrai
            shutil.rmtree(d.parent, ignore_errors=True)
        self.assertIn("waiting for the tasks this one summarises", j.getvalue())
        self.assertIn("Fetch slow: finished OK", texte)


class Serveur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["HOST"], os.environ["PORT"] = "127.0.0.1", "18410"
        cls.srv = serveur.ThreadingHTTPServer(("127.0.0.1", 18410), serveur.Page)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        time.sleep(.2)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def req(self, chemin, corps=None, entetes=None):
        r = urllib.request.Request(f"http://127.0.0.1:18410{chemin}", json.dumps(corps).encode() if corps is not None else None,
                                   {"Content-Type": "application/json", **(entetes or {})})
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
        self.assertEqual(self.req("/api/pause", {"id": "../x", "pause": True}, {"X-Routines": "1"})[0], 400)

    def test_masquer_une_alerte(self):
        faux_passage("alt-s", "20261119-080000", "echec", time.time())
        ouvertes = lambda: self.req("/api/etat")[1]["compteurs"]["alertes"]  # noqa: E731
        avant = ouvertes()
        self.assertEqual(self.req("/api/alerte", {"tache": "alt-s", "passage": "20261119-080000"})[0], 403)
        self.assertEqual(self.req("/api/alerte", {"tache": "alt-s", "passage": "20261119-080000"}, {"X-Routines": "1"})[0], 200)
        self.assertEqual(ouvertes(), avant - 1)
        self.assertEqual(self.req("/api/alerte", {"tache": "alt-s", "passage": "20261119-080000", "masquer": False},
                                  {"X-Routines": "1"})[0], 200)
        self.assertEqual(ouvertes(), avant)
        self.assertEqual(self.req("/api/alerte", {"tache": "alt-s", "passage": "x"}, {"X-Routines": "1"})[0], 400)

    def test_prochain_ne_se_dit_plus_il_y_a(self):
        # while the timer's service runs, systemd keeps the time of the run that just left (it re-arms only at the
        # end): a "next run" in the past must never be shown
        fiche("battement", 'nom = "Battement"\nquand = "*:00/15"\nmoteur = "haiku"\nconsigne = "c"\n')
        mins = [{"unite": "routine-battement.timer", "service": "routine-battement.service", "nom": "Battement",
                "quand": "every 15 min", "prochain": time.time() - 30, "dernier": time.time() - 30,
                "en_cours": True, "resultat": "ok", "code": "", "systeme": False, "active": True,
                "commande": "", "dossier": "", "notre": True}]
        t = next(x for x in routines.vue_taches(mins) if x["id"] == "battement")
        self.assertTrue(t["prochain"] and t["prochain"] > time.time(), t["prochain"])
        lu = serveur.inventaire
        serveur.inventaire = lambda frais=False: {"minuteurs": mins, "crontab": [], "agents": [], "lu": time.time()}
        try:
            code, d = self.req("/api/etat")
        finally:
            serveur.inventaire = lu
        self.assertEqual(code, 200)
        self.assertFalse([x for x in d["taches"] if x.get("prochain") and x["prochain"] < d["maintenant"]])

    def test_dernier_passage_meme_noye_par_les_autres(self):
        # daily tasks must not read "never run" because busier tasks filled a shared window
        fiche("rare-q", 'nom = "Rare"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "c"\n')
        faux_passage("rare-q", "20261201-040000", "ok", time.time() - 90000)
        for i in range(401):
            faux_passage("bavarde", f"20261223-{i:06d}", "ok", time.time() - 500 + i)
        t = next(x for x in routines.vue_taches([]) if x["id"] == "rare-q")
        self.assertEqual(t["dernier"]["passage"], "20261201-040000")
        shutil.rmtree(routines.dossier_passages("bavarde"))

    def test_etat_borne_trie_et_compte_tout(self):
        t = time.time()
        fiche("vieil-echec", 'nom = "Vieil"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "c"\n')
        faux_passage("vieil-echec", "20261220-000000", "echec", t - 80000)
        for i in range(320):
            faux_passage("bavarde2", f"20261223-{i:06d}", "ok", t - 400 + i)
        d = self.req("/api/etat")[1]
        debuts = [j["debut"] for j in d["passages"]]
        self.assertEqual(debuts, sorted(debuts, reverse=True))
        self.assertLess(len(debuts), 320)
        self.assertIn("vieil-echec", [j["tache"] for j in d["passages"]])
        # paused after the failure: it no longer waits for an action
        avant = d["compteurs"]["alertes"]
        routines.mettre_en_pause("vieil-echec", True)
        d = self.req("/api/etat")[1]
        self.assertEqual(d["compteurs"]["alertes"], avant - 1)
        self.assertEqual(next(j for j in d["passages"] if j["tache"] == "vieil-echec")["regle"], "pause")
        routines.mettre_en_pause("vieil-echec", False)
        # pause set by the script: a decision is expected, the failure stays open and the reason is given
        routines.mettre_en_pause("vieil-echec", True, par="script", raison="decide")
        d = self.req("/api/etat")[1]
        self.assertEqual(d["compteurs"]["alertes"], avant)
        v = next(x for x in d["taches"] if x["id"] == "vieil-echec")
        self.assertEqual((v["pause_par"], v["pause_raison"]), ("script", "decide"))
        routines.mettre_en_pause("vieil-echec", False)
        shutil.rmtree(routines.dossier_passages("bavarde2"))
        shutil.rmtree(routines.dossier_passages("vieil-echec"))

    def test_hote_inconnu(self):
        self.assertEqual(self.req("/api/etat", entetes={"Host": "evil.example:18410"})[0], 421)

    def test_page_fermee_avant_la_reponse(self):
        # BrokenPipeError when a page closes during /api/etat
        class Coupe:
            def write(self, _):
                raise BrokenPipeError(32, "Broken pipe")
        h = object.__new__(serveur.Page)
        h.request_version, h.requestline, h.command, h.client_address = "HTTP/1.1", "GET / HTTP/1.1", "GET", ("x", 0)
        h.wfile, h.close_connection = Coupe(), False
        h._json({"ok": True})
        self.assertTrue(h.close_connection)

    def test_creer_refuse_script_commande_dossier(self):
        e = {"X-Routines": "1"}
        for f in ({"nom": "S", "quand": "daily", "moteur": "script", "consigne": "c"},
                  {"nom": "C", "quand": "daily", "moteur": "haiku", "consigne": "c", "commande": ["sh", "-c", "id"]},
                  {"nom": "D", "quand": "daily", "moteur": "haiku", "consigne": "c", "dossier": "/"}):
            code, d = self.req("/api/creer", {"fiche": f}, e)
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
        t = {"id": "demo", "nom": "Demo", "moteur": "script", "modele": "agy-neon",
             "commande": ["python3", "x.py"], "quand": "daily", "sortie": "resultat",
             "notifier": "echec", "delai_max": 30, "actif": True}
        self.assertEqual(routines.verifier(t), [])
        v = routines._vue_tache(t, {}, {}, {})
        self.assertEqual(v["ia_famille"], "agy")
        self.assertTrue(v["moteur_texte"].startswith("Script · Antigravity"))


class Examples(unittest.TestCase):
    """The sheets shipped in tasks/ are valid, and the draft example runs from end to end without any AI."""

    def test_sheets_are_valid(self):
        sheets = sorted((ROOT_DIR / "tasks").glob("*.toml"))
        self.assertEqual(len(sheets), 3)
        for p in sheets:
            self.assertEqual(routines.verifier(routines.lire_fiche(p)), [], p.name)

    def test_draft_waits_for_approval(self):
        t = routines.lire_fiche(ROOT_DIR / "tasks" / "announcement-draft.toml")
        fiche("example-draft", 'nom = "Draft"\nquand = "daily"\nmoteur = "script"\nsortie = "brouillons"\n'
                               f'dossier = "{ROOT_DIR}"\ncommande = {json.dumps(t["commande"])}\n')
        self.assertEqual(routines.lancer("example-draft"), 0)
        run = routines.passages("example-draft")[0]
        draft = routines.passage("example-draft", run["passage"])["brouillons"][0]
        self.assertEqual(draft["statut"], "a_valider")
        with self.assertRaises(routines.Refus):
            routines.marquer_publie("example-draft", run["passage"], draft["id"])
        routines.changer_brouillon("example-draft", run["passage"], draft["id"], "valider")
        self.assertEqual(routines.marquer_publie("example-draft", run["passage"], draft["id"])["statut"], "publie")


if __name__ == "__main__":
    unittest.main()
