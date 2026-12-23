"""The subscription usage limit and a run cut by a reboot: a fake `claude` returns each real message, an unknown one and
a success. Same sandbox as test_routines (systemd faked).
python3 -I -m unittest discover -s tests"""
import io, json, os, sys, time, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_routines import TMP, fiche, ia, phrase, routines  # noqa: E402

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
        self.p = [mock.patch.object(ia, "_bin", lambda n: str(FAUX)),
                  mock.patch.object(routines, "_telegram", lambda: ("jeton", "chat")),
                  mock.patch.object(routines, "_api_telegram", lambda j, m, c: self.envois.append(c["text"]) or {})]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()


class LimiteDansUnPassage(Base):
    def test_trois_messages(self):
        for cle, m in MESSAGES.items():
            with self.subTest(cle):
                MSG.write_text(m)
                (TMP / "appels-run").unlink(missing_ok=True)
                self.envois.clear()
                ident = f"lim-{cle}"
                fiche(ident, f'nom = "Lim {cle}"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
                self.assertEqual(routines.lancer(ident), 0)               # not a failed systemd unit
                j = routines.passages(ident)[0]
                self.assertEqual(j["statut"], "limite")
                self.assertIn("waiting, resumes at", j["resume"])
                self.assertGreater(j["reprise"], time.time())
                self.assertTrue(j["reprise_programmee"])
                self.assertEqual(self.envois, [])                       # no "failed" alert
                a = appels()
                self.assertIn("--on-calendar=", a)
                self.assertIn(f"lancer {ident} --par limite", a)
                self.assertIn(f"--unit=routine-limite-{ident}-{j['passage']}", a)
                self.assertNotIn("--par reessai", a)
                self.assertFalse((routines.dossier_passages(ident) / j["passage"] / "resultat.md").exists())
                self.assertNotIn(j, [x for x in routines.regler_alertes(routines.passages(ident)) if x.get("statut") in routines.ECHECS])

    def test_relance_qui_retombe_sur_la_limite(self):
        """The relaunch runs in routine-limite-<id>-<run 1> (timer still active): it sets its own unit."""
        MSG.write_text(MESSAGES["cinq"])
        fiche("lim-2", 'nom = "Lim 2"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        routines.lancer("lim-2")
        p1 = routines.passages("lim-2")[0]["passage"]
        time.sleep(1.1)
        (TMP / "appels-run").unlink()
        actif = mock.patch.object(routines, "_systemctl", lambda *a, **k: mock.Mock(
            stdout="active" if a[:2] == ("is-active", f"routine-limite-lim-2-{p1}.timer") else "", returncode=0))
        with actif:
            routines.lancer("lim-2", "limite")
        p2 = routines.passages("lim-2")[0]["passage"]
        self.assertNotEqual(p1, p2)
        self.assertIn(f"--unit=routine-limite-lim-2-{p2}", appels())
        self.assertTrue(routines.passages("lim-2")[0]["reprise_programmee"])

    def test_run_qui_reussit_annule_la_relance(self):
        MSG.write_text(MESSAGES["session"])
        fiche("lim-a", 'nom = "Lim a"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        routines.lancer("lim-a")
        unite = routines.passages("lim-a")[0]["reprise_unite"]
        time.sleep(1.1)
        MSG.write_text("OK")
        (TMP / "appels").unlink(missing_ok=True)
        routines.lancer("lim-a", "page")
        self.assertIn(f"stop {unite}.timer", (TMP / "appels").read_text())

    def test_sorties_partielles_mises_de_cote(self):
        """Drafts written before the limit are set aside; the relaunch redoes everything without duplicates."""
        faux = TMP / "faux-claude-partiel"
        faux.write_text(FAUX.read_text().replace("sys.stdin.read()\n", "e = sys.stdin.read()\nimport re\n"
                        "d = re.search(r'file (\\S+)/resultat.md', e).group(1)\n"
                        "open(d + '/brouillons.json', 'w').write('[{\"texte\": \"a\"}]')\n", 1))
        faux.chmod(0o755)
        MSG.write_text(MESSAGES["cinq"])
        fiche("lim-p", 'nom = "Lim p"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\nsortie = "brouillons"\n')
        with mock.patch.object(ia, "_bin", lambda n: str(faux)):
            routines.lancer("lim-p")
        j = routines.passages("lim-p")[0]
        d = routines.dossier_passages("lim-p") / j["passage"]
        self.assertEqual((j["statut"], j["brouillons"]), ("limite", 0))
        self.assertTrue((d / "brouillons-avant-limite.json").exists())

    def test_heure_lue(self):
        MSG.write_text(MESSAGES["semaine"])
        fiche("lim-h", 'nom = "Lim h"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        routines.lancer("lim-h")
        j = routines.passages("lim-h")[0]
        lim = ia.limite(json.dumps({"is_error": True, "result": MESSAGES["semaine"]}), 1)
        self.assertEqual(j["reprise"], lim["reprise"])
        cal = [l for l in appels().splitlines() if "lim-h" in l][0]
        jour = time.strftime("%Y-%m-%d", time.localtime(lim["reprise"]))
        self.assertIn(f"--on-calendar={jour} 00:0", cal)               # midnight + 5 min margin + 0 to 3 min offset

    def test_inconnu_et_succes(self):
        MSG.write_text("API Error: 500 upstream connect error")
        fiche("lim-x", 'nom = "Lim x"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        self.assertEqual(routines.lancer("lim-x"), 1)
        j = routines.passages("lim-x")[0]
        self.assertEqual(j["statut"], "echec")
        self.assertIn("--par reessai", appels())
        self.assertEqual(len(self.envois), 0)   # silent while an automatic retry is planned
        self.assertEqual(routines.lancer("lim-x", "reessai"), 1)
        self.assertEqual(len(self.envois), 1)
        self.assertIn("failed", self.envois[0])
        MSG.write_text("OK")
        self.assertEqual(routines.lancer("lim-x"), 0)
        self.assertEqual(routines.passages("lim-x")[0]["statut"], "ok")

    def test_local_fallback_of_the_auto_engine(self):
        MSG.write_text(MESSAGES["cinq"])
        fiche("lim-auto", 'nom = "Lim auto"\nquand = "daily"\nmoteur = "auto"\nconsigne = "do it"\n')
        with mock.patch.object(ia, "resoudre", lambda c: "sonnet"), mock.patch.object(ia, "local_charge", lambda: "local:some-model"), \
                mock.patch.object(routines, "_ram_disponible_go", lambda: 999.0):
            self.assertEqual(routines.lancer("lim-auto"), 0)
        j = routines.passage("lim-auto", routines.passages("lim-auto")[0]["passage"])
        self.assertEqual(j["statut"], "ok")
        self.assertEqual(j["repli"], "local:some-model")
        self.assertIn("run by the local model instead", j["resume"])
        self.assertIn("switching to the loaded local model now", j["journal"])
        self.assertIn("local answer", j["resultat"])
        self.assertNotIn("--par limite", appels())

    def test_no_fallback_without_a_loaded_model(self):
        MSG.write_text(MESSAGES["session"])
        fiche("lim-auto2", 'nom = "Lim auto2"\nquand = "daily"\nmoteur = "auto"\nconsigne = "do it"\n')
        with mock.patch.object(ia, "resoudre", lambda c: "sonnet"), mock.patch.object(ia, "local_charge", lambda: ""):
            routines.lancer("lim-auto2")
        self.assertEqual(routines.passages("lim-auto2")[0]["statut"], "limite")

    def test_script_qui_dit_la_limite(self):
        script = TMP / "script-limite.py"
        script.write_text("import json,os,sys,time\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump({'limite_claude':{'libelle':'weekly limit','reprise':time.time()+7200,'heure':'x'}},open(d+'/bilan.json','w'))\n"
                          "sys.exit(4)\n")
        fiche("lim-scr", f'nom = "Lim scr"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\n')
        routines.lancer("lim-scr")
        j = routines.passages("lim-scr")[0]
        self.assertEqual(j["statut"], "limite")
        self.assertIn("weekly limit reached", j["resume"])
        self.assertIn("--par limite", appels())
        self.assertEqual(self.envois, [])

    def test_limite_apres_des_brouillons(self):
        """Drafts made before the limit are reported, without "failed"."""
        script = TMP / "script-limite-b.py"
        script.write_text("import json,os,sys,time\nd=os.environ['ROUTINES_PASSAGE']\n"
                          "json.dump([{'titre':'R','texte':'merci'}],open(d+'/brouillons.json','w'))\n"
                          "json.dump({'limite_claude':{'libelle':'5-hour limit','reprise':time.time()+7200}},open(d+'/bilan.json','w'))\n"
                          "sys.exit(4)\n")
        fiche("lim-b", f'nom = "Lim b"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nsortie = "brouillons"\n')
        routines.lancer("lim-b")
        j = routines.passages("lim-b")[0]
        self.assertEqual((j["statut"], j["brouillons"]), ("limite", 1))
        self.assertEqual(len(self.envois), 1)
        self.assertIn("draft to review", self.envois[0])
        self.assertNotIn("failed", self.envois[0])

    def test_rattraper_repose_la_reprise(self):
        MSG.write_text(MESSAGES["cinq"])
        fiche("lim-r", 'nom = "Lim r"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        routines.lancer("lim-r")
        (TMP / "appels-run").unlink()
        self.assertIn("lim-r", routines.rattraper())                    # timer lost on reboot: set again
        self.assertIn("lancer lim-r --par limite", appels())
        self.assertIn("--on-calendar=", appels())
        d = routines.dossier_passages("lim-r") / routines.passages("lim-r")[0]["passage"] / "passage.json"
        j = json.loads(d.read_text())
        j["reprise"] = time.time() - 600                                 # the time passed while the machine was off
        d.write_text(json.dumps(j))
        (TMP / "appels-run").unlink()
        routines.rattraper()
        self.assertIn("--on-active=60s", appels())

    def test_relance_apres_la_limite_le_dit(self):
        MSG.write_text(MESSAGES["cinq"])
        fiche("lim-j", 'nom = "Lim j"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        routines.lancer("lim-j")
        time.sleep(1.1)
        MSG.write_text("OK")
        self.assertEqual(routines.lancer("lim-j", "limite"), 0)
        j = routines.passage("lim-j", routines.passages("lim-j")[0]["passage"])
        self.assertIn("started again after the Claude usage limit", j["journal"])

    def test_tache_amont_en_limite(self):
        MSG.write_text(MESSAGES["cinq"])
        fiche("lim-amont", 'nom = "Lim amont"\nquand = "daily"\nmoteur = "sonnet"\nconsigne = "do it"\n')
        routines.lancer("lim-amont")
        attend, texte = routines._amont_etat("lim-amont")
        self.assertFalse(attend)
        self.assertIn("waiting for the Claude usage limit", texte)


class UneReponse(Base):
    def test_limite_dans_la_page(self):
        for m in MESSAGES.values():
            MSG.write_text(m)
            with mock.patch.object(ia, "local_charge", lambda: ""):
                with self.assertRaises(ia.LimiteClaude) as e:
                    ia.une_reponse("haiku", "sys", "texte")
                self.assertIn("resets around", str(e.exception))
                with self.assertRaises(routines.Refus) as e2:            # the page: a clear message, not a 500
                    phrase.comprendre("every day at 8, summarise my mail", "haiku")
                self.assertIn("Claude usage limit reached", str(e2.exception))

    def test_repli_sur_un_modele_deja_charge(self):
        MSG.write_text(MESSAGES["cinq"])

        class Rep(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        corps = json.dumps({"choices": [{"message": {"content": "local"}, "finish_reason": "stop"}]}).encode()
        with mock.patch.object(ia, "local_charge", lambda: "local:some-model"), mock.patch.object(ia.urllib.request, "urlopen", lambda *a, **k: Rep(corps)):
            texte, meta = ia.une_reponse("haiku", "sys", "texte")
        self.assertEqual((texte, meta["moteur"]), ("local", "local:some-model"))
        self.assertIn("answered by the local model", meta["repli"])

    def test_inconnu_et_succes(self):
        MSG.write_text("API Error: 500 boom")
        with self.assertRaises(RuntimeError) as e:
            ia.une_reponse("haiku", "sys", "texte")
        self.assertNotIsInstance(e.exception, ia.LimiteClaude)
        MSG.write_text("OK")
        self.assertEqual(ia.une_reponse("haiku", "sys", "texte")[0], '{"nom": "x"}')


class RedemarrageDuPC(Base):
    def _coupe(self, ident, arret, reessais=1):
        script = TMP / f"script-{ident}.py"
        script.write_text("import os,signal,time\nos.kill(os.getppid(), signal.SIGTERM)\ntime.sleep(5)\n")
        fiche(ident, f'nom = "{ident}"\nquand = "daily"\nmoteur = "script"\ncommande = ["python3", "-I", "{script}"]\nreessais = {reessais}\n')
        with mock.patch.object(routines, "arret_du_pc", lambda: arret), self.assertRaises(SystemExit):
            routines.lancer(ident)
        signal_defaut()
        return routines.passages(ident)[0]

    def test_redemarrage_sans_alerte_puis_relance(self):
        j = self._coupe("boot", True)
        self.assertEqual((j["statut"], j.get("arret_pc")), ("interrompu", True))
        self.assertEqual(self.envois, [])                              # no "was interrupted"
        self.assertNotIn("--par reessai", appels())                    # nor a new attempt (the timer would die with the machine)
        self.assertIn("boot", routines.rattraper())
        self.assertIn("lancer boot --par rattrapage", appels())
        time.sleep(1.1)
        (TMP / "script-boot.py").write_text("import sys\nsys.exit(3)\n")   # the relaunch fails: then the alert goes out
        self.assertEqual(routines.lancer("boot", "rattrapage"), 1)
        relance = routines.passage("boot", routines.passages("boot")[0]["passage"])
        self.assertIn("was cut by the PC shutdown or restart", relance["journal"])
        self.assertEqual(len(self.envois), 1)
        self.assertIn("failed", self.envois[0])
        regles = {x["passage"]: x.get("regle") for x in routines.regler_alertes(routines.passages("boot"))}
        self.assertEqual(regles[j["passage"]], "relance")               # the cut does not stay in Needs you
        self.assertIsNone(regles[relance["passage"]])

    def test_delai_depasse_alerte_toujours(self):
        j = self._coupe("sigterm", False, reessais=0)
        self.assertEqual(j["statut"], "interrompu")
        self.assertFalse(j.get("arret_pc"))
        self.assertEqual(len(self.envois), 1)
        self.assertIn("was interrupted", self.envois[0])

    def test_tue_net_avec_un_autre_boot(self):
        """Killed without `finally` (SIGKILL at the end of a shutdown): different boot id, seen as cut by the reboot."""
        d = routines.dossier_passages("kill") / "20261124-100000"
        d.mkdir(parents=True)
        (d / "passage.json").write_text(json.dumps({"tache": "kill", "passage": "20261124-100000", "nom": "kill", "statut": "en_cours",
                                                    "debut": time.time() - 600, "boot": "un-autre-boot", "pid": 1}))
        j = routines.passages("kill")[0]
        self.assertEqual((j["statut"], j.get("arret_pc")), ("interrompu", True))


def signal_defaut():
    import signal
    signal.signal(signal.SIGTERM, signal.SIG_DFL)


if __name__ == "__main__":
    unittest.main()
