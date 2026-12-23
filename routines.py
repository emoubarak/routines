#!/usr/bin/env python3
"""Routines: scheduled AI tasks, one TOML sheet per task, run by systemd user timers.

    python3 -I routines.py liste                  # the task sheets and their state
    python3 -I routines.py appliquer              # sheets -> systemd timers routine-<id> (only those)
    python3 -I routines.py lancer <id> [--par terminal|page|minuteur]
    python3 -I routines.py rattraper              # restart interrupted runs (the server does it at startup)
    python3 -I routines.py valides <id>           # approved drafts not published yet (JSON), for a sending script
    python3 -I routines.py publie <id> <run> <draft number> [--lien URL]   # mark as published (approved only)
    python3 -I routines.py attente <id>           # drafts to review or approved, not published yet (JSON)
    python3 -I routines.py rejeter <id> <run> <draft number>   # reject a draft (nothing left to send)
    python3 -I routines.py arretes <id>           # refs of drafts marked "Stop conversation" (JSON)
    python3 -I routines.py pause <id> | reprendre <id>
    python3 -I routines.py inventaire             # everything scheduled on this machine (read only)
    python3 -I routines.py quand "<expression>"   # check an OnCalendar expression and say it in English

A sheet (tasks/<id>.toml) says when, which engine, which instructions and where the output goes. This file holds the
schedule, the launcher, the runs and the drafts to approve. Standard library only.
"""
from __future__ import annotations

import copy
import csv
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import threading
import tomllib
import zlib
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
import ia  # noqa: E402

TACHES = Path(os.environ.get("ROUTINES_TACHES") or ICI / "tasks")
DONNEES = Path(os.environ.get("ROUTINES_DONNEES") or Path.home() / ".local/share/routines")
UNITES = Path(os.environ.get("ROUTINES_UNITES") or Path.home() / ".config/systemd/user")
PREFIXE = "routine-"
ADRESSE = os.environ.get("ROUTINES_ADRESSE", "http://127.0.0.1:8410")
PROJETS = Path(os.environ.get("ROUTINES_PROJECTS") or Path.home() / "repos")
AGENTS = Path(os.environ.get("ROUTINES_BROWSER_AGENTS") or PROJETS / "browser-agents")
AGENTS_URL = os.environ.get("ROUTINES_BROWSER_AGENTS_URL", "http://127.0.0.1:8444")
TELEGRAM_ENV = Path(os.environ.get("ROUTINES_TELEGRAM_ENV") or Path.home() / ".config/routines/telegram.env")
SYSTEMCTL = os.environ.get("ROUTINES_SYSTEMCTL", "systemctl")
SYSTEMD_RUN = os.environ.get("ROUTINES_SYSTEMD_RUN", "systemd-run")
ID_RX = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")
MOTEURS_SANS_IA = {"script": "Script (no AI)", "browser-agents": "browser-agents (logged-in browser)"}
SORTIES = {"resultat": "A result to read", "brouillons": "Drafts to review before publishing"}
NOTIFIER = {"echec": "Only on failure", "toujours": "Every run", "jamais": "Never"}
JOURS = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday"}
# stored values ("par" = started by, "statut" = status) as said in the log; the files keep the stored values
PAR_EN = {"minuteur": "the schedule", "page": "the page", "terminal": "the terminal", "reessai": "a retry", "rattrapage": "a catch-up",
          "limite": "the end of the Claude usage limit"}
STATUT_EN = {"ok": "succeeded", "echec": "failed", "delai": "timed out", "interrompu": "interrupted", "en_cours": "running",
             "limite": "waiting for the Claude usage limit"}
RAM_LOCALE_GO = 8   # memory required to be free before a local engine


class Refus(Exception):
    """A refused request, with the reason (shown in the page)."""


class Indisponible(Refus):
    """systemd-analyze did not answer: the expression is judged neither good nor bad."""


TYPES = {"nom": str, "description": str, "projet": str, "groupe": str, "dossier": str, "quand": str, "rattraper": bool, "moteur": str,
         "modele": str, "consigne": str, "commande": list, "profil": str, "sites": list, "sortie": str, "notifier": str,
         "delai_max": int, "actif": bool, "attente": str, "reessais": int, "reessai_min": int,
         "env_fichier": str, "apres": list, "apres_max": int}
NOMS_TYPES = {str: "text", bool: "true or false", list: "a list", int: "a whole number"}
STATUTS_B = ("a_valider", "valide", "rejete", "publie")


# ---- fiches --------------------------------------------------------------------------------------------------------

def lire_fiche(chemin: Path) -> dict:
    with open(chemin, "rb") as f:
        d = tomllib.load(f)
    d["id"] = chemin.stem
    d.setdefault("nom", chemin.stem)
    d.setdefault("description", "")
    d.setdefault("projet", "")
    d.setdefault("actif", True)
    d.setdefault("rattraper", True)
    d.setdefault("sortie", "resultat")
    d.setdefault("notifier", "echec")
    d.setdefault("delai_max", 30)
    d.setdefault("attente", "")
    d.setdefault("reessais", 1)       # a new attempt after a failure, a timeout or an interruption
    d.setdefault("reessai_min", 20)   # minutes before that attempt
    d.setdefault("apres_max", 90)     # minutes to wait for the tasks listed in `apres`
    d["fichier"] = str(chemin)
    return d


def fiches() -> list[dict]:
    out = []
    for p in sorted(TACHES.glob("*.toml")):
        try:
            out.append(lire_fiche(p))
        except (tomllib.TOMLDecodeError, OSError) as exc:
            out.append({"id": p.stem, "nom": p.stem, "erreur": f"unreadable task file: {exc}", "actif": False, "fichier": str(p)})
    return out


def fiche(ident: str) -> dict:
    if not ID_RX.match(ident or ""):
        raise Refus(f"invalid task id: {ident!r}")
    p = TACHES / f"{ident}.toml"
    if not p.exists():
        raise Refus(f"no task \u201c{ident}\u201d (tasks/{ident}.toml)")
    return lire_fiche(p)


def dossier_de(t: dict) -> Path:
    """The folder the task runs in; verifier() refuses a missing project or folder (the agent would run here instead)."""
    if t.get("dossier"):
        return Path(os.path.expanduser(t["dossier"]))
    if t.get("projet"):
        return PROJETS / t["projet"].lower()
    return ICI


def verifier(t: dict) -> list[str]:
    """The problems of a task sheet; empty means it is valid."""
    pb = []
    if t.get("erreur"):
        return [t["erreur"]]
    for k, ty in TYPES.items():   # a field of the wrong type must not crash anything further down
        v = t.get(k)
        if v is not None and (not isinstance(v, ty) or (ty is int and isinstance(v, bool))):
            pb.append(f"\u201c{k}\u201d: {NOMS_TYPES[ty]} expected")
        elif ty is list and v is not None and not all(isinstance(x, str) for x in v):
            pb.append(f"\u201c{k}\u201d: a list of texts expected")
    if pb:
        return pb
    if not ID_RX.match(t["id"]):
        pb.append("file name: lowercase letters, digits and hyphens only")
    m = t.get("moteur", "")
    if not m:
        pb.append("\u201cmoteur\u201d (engine) missing: script, browser-agents, auto, sonnet, opus, haiku, agy-hydrogen, agy-carbon, agy-neon, local:<model>, openrouter/<model>")
    elif m == "script":
        if not isinstance(t.get("commande"), list) or not t["commande"]:
            pb.append("script engine: \u201ccommande\u201d (command) must be a list, e.g. [\"python3\", \"-I\", \"releve.py\"]")
    elif m == "browser-agents":
        if not t.get("profil"):
            pb.append("browser-agents engine: \u201cprofil\u201d (profile) missing (a browser-agents profile)")
        if not t.get("consigne"):
            pb.append("browser-agents engine: \u201cconsigne\u201d (instructions) missing")
    else:
        if ia.moteur_inconnu(m):
            pb.append(f"unknown engine: {m}")
        if not t.get("consigne"):
            pb.append("\u201cconsigne\u201d (instructions) missing")
    if t.get("actif", True):
        if not t.get("quand"):
            pb.append("\u201cquand\u201d (when) missing: an OnCalendar expression, e.g. \"Mon *-*-* 10:30\"")
        else:
            try:
                quand(t["quand"])
            except Indisponible:
                pass   # tool momentarily silent: systemd will judge the expression, the task is not dropped for that
            except Refus as exc:
                pb.append(str(exc))
    if t.get("projet") and not (PROJETS / t["projet"].lower()).is_dir():
        pb.append(f"project not found in ~/repos: {t['projet']}")
    if t.get("dossier") and not Path(os.path.expanduser(t["dossier"])).is_dir():
        pb.append(f"folder not found: {t['dossier']}")
    if t.get("sortie") not in SORTIES:
        pb.append(f"unknown output: {t.get('sortie')}")
    if t.get("notifier") not in NOTIFIER:
        pb.append(f"unknown notification setting: {t.get('notifier')}")
    if not isinstance(t.get("delai_max"), int) or not 1 <= t["delai_max"] <= 600:
        pb.append("delai_max: a number of minutes between 1 and 600")
    if not 0 <= int(t.get("reessais", 1)) <= 5:
        pb.append("reessais: between 0 and 5")
    if not 1 <= int(t.get("reessai_min", 20)) <= 1440:
        pb.append("reessai_min: a number of minutes between 1 and 1440")
    if not 1 <= int(t.get("apres_max", 90)) <= 600:
        pb.append("apres_max: a number of minutes between 1 and 600")
    for a in t.get("apres") or []:
        # an upstream task that no longer exists is not a reason to drop this one's timer: the run says "task not found" (_amont_etat)
        if not ID_RX.match(a) or a == t["id"]:
            pb.append(f"apres: \u201c{a}\u201d is not a task id this one can wait for")
    return pb


def _toml(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml(x) for x in v) + "]"
    s = str(v)
    if "\n" in s:
        return '"""\n' + s.replace("\\", "\\\\").replace('"""', '\\"""') + '"""'
    return json.dumps(s, ensure_ascii=False)


ORDRE = ["nom", "description", "projet", "groupe", "dossier", "quand", "rattraper", "moteur", "consigne", "commande", "profil",
         "sites", "sortie", "notifier", "delai_max", "actif", "attente"]


def ecrire_fiche(ident: str, champs: dict, ecraser: bool = False) -> Path:
    """Write a new task sheet (created from the page). Checked before it is written."""
    if not ID_RX.match(ident or ""):
        raise Refus("id: lowercase letters, digits and hyphens, 2 to 49 characters")
    p = TACHES / f"{ident}.toml"
    if p.exists() and not ecraser:
        raise Refus(f"a task \u201c{ident}\u201d already exists")
    t = {k: v for k, v in champs.items() if k in ORDRE and v not in (None, "", [])}
    for k, v in t.items():   # control characters: only instructions and description keep newlines and tabs
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, str) and any(ord(c) < 32 and not (k in ("consigne", "description") and c in "\n\t") for c in x):
                raise Refus(f"\u201c{k}\u201d contains a control character (line break\u2026)")
    essai = {"id": ident, "actif": True, "rattraper": True, "sortie": "resultat", "notifier": "echec", "delai_max": 30, **t}
    pb = verifier(essai)
    if pb:
        raise Refus(" ; ".join(pb))
    lignes = [f"# Task created from the page on {datetime.now():%Y-%m-%d}. Format: README.md, \"Task sheet\"."]
    lignes += [f"{k} = {_toml(t[k])}" for k in ORDRE if k in t]
    TACHES.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".toml.tmp")
    tmp.write_text("\n".join(lignes) + "\n")
    try:   # the written sheet must read back exactly like the checked one
        with open(tmp, "rb") as f:
            relu = tomllib.load(f)
        if any(relu.get(k) != v for k, v in t.items()) or set(relu) - set(t):
            raise Refus("the written task file does not read back as expected: nothing is created")
    except tomllib.TOMLDecodeError as exc:
        tmp.unlink(missing_ok=True)
        raise Refus(f"task file unreadable once written ({exc}): nothing is created")
    except Refus:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(p)
    return p


# ---- quand (when): OnCalendar, checked by systemd itself ------------------------------------------------------------

_QUAND = {}   # (expr, n) -> (answer, valid until): the home page asked systemd-analyze 86 times (0.2 s) per read


def quand(expr: str, n: int = 1) -> dict:
    """{"normal": normalised form, "prochains": [next epochs], "texte": in English}. Refus if systemd cannot read it.
    An answer stays right until the first announced run (1 h at most): it is cached until then."""
    cle = (expr, n) if isinstance(expr, str) else None
    deja = _QUAND.get(cle)
    if deja and time.time() < deja[1]:
        return copy.deepcopy(deja[0])
    r = _quand(expr, n)
    if cle is not None:
        if len(_QUAND) > 500:   # previews typed one by one in /api/quand: the cache must not grow forever
            _QUAND.clear()
        _QUAND[cle] = (copy.deepcopy(r), min([time.time() + 3600, *r["prochains"][:1]]))
    return r


def _quand(expr: str, n: int = 1) -> dict:
    expr = (expr or "").strip() if isinstance(expr, str) else ""
    if not expr or any(ord(c) < 32 for c in expr):
        raise Refus("\u201cquand\u201d (when) is empty or spans several lines")
    if expr.startswith("-"):
        raise Refus(f"\u201cquand\u201d (when) not readable by systemd: {expr!r}")
    try:
        p = subprocess.run(["systemd-analyze", "calendar", f"--iterations={n}", "--", expr], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Indisponible(f"systemd-analyze unavailable: {exc}")
    if p.returncode:
        raise Refus(f"\u201cquand\u201d (when) not readable by systemd: {expr!r} (e.g. \"Mon *-*-* 10:30\", \"*-*-* 08:00\", \"Mon..Fri 09:00\")")
    normal, prochains = expr, []
    for l in p.stdout.splitlines():
        l = l.strip()
        if l.startswith("Normalized form:"):
            normal = l.split(":", 1)[1].strip()
        m = re.search(r"(?:Next elapse|Iteration #\d+):\s+\w+ (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", l)
        if m:
            prochains.append(datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp())
    return {"normal": normal, "prochains": prochains, "texte": en_anglais(normal)}


def _heure(h: str) -> str:
    hh, mm = h.split(":")[:2]
    return f"{int(hh):02d}:{mm}"


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def en_anglais(normal: str) -> str:
    """"Mon *-*-* 10:30:00" -> "every Monday at 10:30". Rare forms stay as they are, never an error."""
    try:
        return _en_anglais(normal)
    except (ValueError, IndexError, TypeError):
        return normal


def _en_anglais(normal: str) -> str:
    pas = re.fullmatch(r"\*-\*-\* (\d\d)/(\d+):(\d\d):00", normal)   # "00/3:20:00": every 3 h
    if pas:
        mn = int(pas.group(3))
        n = int(pas.group(2))
        return ("every hour" if n == 1 else f"every {n} h") + (f", at minute {mn}" if mn else "") + (
            f", starting at {int(pas.group(1)):02d}:00" if int(pas.group(1)) else "")
    pas = re.fullmatch(r"\*-\*-\* \*:(\d\d)/(\d+):00", normal)   # "*:00/15:00": every 15 min
    if pas:
        n = int(pas.group(2))
        return ("every minute" if n == 1 else f"every {n} min") + (f" starting at minute {int(pas.group(1))}" if int(pas.group(1)) else "")
    m = re.fullmatch(r"(?:(\S+) )?\*-\*-\* ([\d:,*]+)", normal)
    if not m:
        m3 = re.fullmatch(r"\*-(\d\d)-(\d\d) (\d\d:\d\d:\d\d)", normal)
        if m3:
            mois = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
            return f"every year on {int(m3.group(2))} {mois[int(m3.group(1)) - 1]} at {_heure(m3.group(3))}"
        m2 = re.fullmatch(r"(?:(\S+) )?\*-\*-(\d\d) ([\d:]+)", normal)
        if m2 and not m2.group(1):
            return f"on the {_ordinal(int(m2.group(2)))} of each month at {_heure(m2.group(3))}"
        return normal
    jours, heures = m.group(1), m.group(2)
    if re.fullmatch(r"\*:\d\d:\d\d", heures):
        mn = int(heures.split(":")[1])
        base = "every hour" + (f" at minute {mn}" if mn else " on the hour")
    elif re.fullmatch(r"\d\d(,\d\d)+:\d\d:\d\d", heures):   # "09,18:00:00": several hours, same minutes
        hs, mn = heures.split(":")[0].split(","), heures.split(":")[1]
        liste = [_heure(f"{h}:{mn}") for h in hs]
        base = "at " + ", ".join(liste[:-1]) + " and " + liste[-1]
    else:
        if not re.fullmatch(r"\d\d:\d\d:\d\d", heures):
            return normal
        base = f"at {_heure(heures)}"
    if not jours:
        return base if base.startswith("every") else f"every day {base}"
    if jours == "Mon..Fri":
        qui = "Monday to Friday"
    elif jours in ("Sat,Sun", "Sat..Sun"):
        qui = "every Saturday and Sunday"
    else:
        noms = [JOURS.get(j) for j in jours.split(",")]
        if not all(noms):
            return normal
        qui = "every " + (noms[0] if len(noms) == 1 else ", ".join(noms[:-1]) + " and " + noms[-1])
    return f"{qui}, {base}" if base.startswith("every") else f"{qui} {base}"


# ---- local state: pauses --------------------------------------------------------------------------------------------

def _lire_json(p: Path, defaut):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return defaut


def _ecrire_json(p: Path, d) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    tmp.replace(p)


def etat() -> dict:
    return _lire_json(DONNEES / "etat.json", {"pauses": {}})


def mettre_en_pause(ident: str, oui: bool, par: str = "terminal", raison: str = "") -> None:
    fiche(ident)
    with _verrou_fichier(DONNEES / "etat.lock"):
        e = etat()
        pauses = e.setdefault("pauses", {})
        if oui:
            pauses[ident] = {"depuis": time.time(), "par": par, **({"raison": raison} if raison else {})}
        else:
            pauses.pop(ident, None)
        _ecrire_json(DONNEES / "etat.json", e)
    appliquer()


ECHECS = ("echec", "delai", "interrompu")
GARDE_MASQUEES = 30 * 86400   # an older hidden alert has left the page anyway (7 days)


def masquer_alerte(ident: str, horodatage: str, oui: bool = True) -> None:
    """Hide the failure of a run from "Needs you" (oui=False brings it back); the run stays in the history."""
    if not ID_RX.match(ident or "") or not re.fullmatch(r"\d{8}-\d{6}", horodatage or "") \
            or not (dossier_passages(ident) / horodatage / "passage.json").exists():
        raise Refus("unknown run")
    with _verrou_fichier(DONNEES / "etat.lock"):
        e = etat()
        m = {k: v for k, v in e.get("alertes_masquees", {}).items() if v > time.time() - GARDE_MASQUEES}
        if oui:
            m[f"{ident}/{horodatage}"] = time.time()
        else:
            m.pop(f"{ident}/{horodatage}", None)
        e["alertes_masquees"] = m
        _ecrire_json(DONNEES / "etat.json", e)
    balayer_telegram_en_fond()


def _a_verifier(d: Path) -> int:
    """What a script leaves to be checked by hand (a send with no confirmation...): `{"a_verifier": n}` in the run's
    `bilan.json`. A successful run that leaves some does not settle earlier failures."""
    try:
        return max(0, int(_lire_json(d / "bilan.json", {}).get("a_verifier") or 0))
    except (AttributeError, TypeError, ValueError):
        return 0


def _pause_demandee(d: Path) -> str:
    """A stop wanted by a script (a safeguard tripped, a human decision is needed): `{"pause": "reason"}` in
    `bilan.json`. Not a failure: the task pauses itself, one message, no new attempt."""
    try:
        return str(_lire_json(d / "bilan.json", {}).get("pause") or "").strip()[:500]
    except (AttributeError, TypeError, ValueError):
        return ""


def regler_alertes(pas: list[dict]) -> list[dict]:
    """Mark each failure already settled: "resolu" if a later run of the same task succeeded with nothing left to check,
    "masque" if it was hidden by hand. The others stay in "Needs you"."""
    masques = etat().get("alertes_masquees", {})
    dernier_ok: dict[str, float] = {}
    dernier: dict[str, float] = {}
    oks: dict[str, list[dict]] = {}
    for j in pas:
        dernier[j.get("tache", "")] = max(dernier.get(j.get("tache", ""), 0), j.get("debut", 0))
        if j.get("statut") == "ok":
            oks.setdefault(j.get("tache", ""), []).append(j)
            if not j.get("a_verifier"):
                dernier_ok[j.get("tache", "")] = max(dernier_ok.get(j.get("tache", ""), 0), j.get("debut", 0))
    for j in pas:
        if j.get("statut") in ECHECS:
            if f"{j.get('tache')}/{j.get('passage')}" in masques:
                j["regle"] = "masque"
            elif dernier_ok.get(j.get("tache", ""), 0) > j.get("debut", 0):
                j["regle"] = "resolu"
                # which run settled it, for "Fixed" on the page: the first clean success
                apres = sorted((o for o in oks[j.get("tache", "")] if o.get("debut", 0) > j.get("debut", 0)),
                               key=lambda o: o.get("debut", 0))
                net = next(o for o in apres if not o.get("a_verifier"))
                ok = net
                j["regle_par"] = {"passage": ok.get("passage"), "debut": ok.get("debut"), "par": ok.get("par")}
            elif j.get("arret_pc") and dernier.get(j.get("tache", ""), 0) > j.get("debut", 0):
                # cut by a reboot and restarted by rattraper(): only the restarted run may raise an alert
                j["regle"] = "relance"
    return pas


class _verrou_fichier:
    def __init__(self, p: Path, bloquant: bool = True):
        self.p, self.bloquant, self.f = p, bloquant, None

    def __enter__(self):
        self.p.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(self.p, "a+")
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | (0 if self.bloquant else fcntl.LOCK_NB))
        except BlockingIOError:
            self.f.close()
            raise
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


# ---- systemd: task sheets -> routine-<id>.service / .timer ---------------------------------------------------------------------

def _systemctl(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run([SYSTEMCTL, "--user", *args], capture_output=True, text=True, timeout=60, check=check)


def unites_de(t: dict) -> tuple[str, str]:
    entete = f"# Generated by routines from tasks/{t['id']}.toml : do not edit here.\n"
    service = (entete + "[Unit]\n"
               f"Description=Routine: {t['nom']}\n\n"
               "[Service]\nType=oneshot\n"
               f"ExecStart=/usr/bin/python3 -I {ICI / 'routines.py'} lancer {t['id']} --par minuteur\n"
               f"TimeoutStartSec={int(t['delai_max']) + (int(t.get('apres_max', 90)) if t.get('apres') else 0) + 3}min\nNice=10\n")
    timer = (entete + "[Unit]\n"
             f"Description=Routine: {t['nom']} (schedule)\n\n"
             f"[Timer]\nOnCalendar={t['quand']}\nPersistent={'true' if t['rattraper'] else 'false'}\n\n"
             "[Install]\nWantedBy=timers.target\n")
    return service, timer


def appliquer() -> list[str]:
    """Bring the routine-* timers in line with the task sheets and the pauses. Touches no other unit."""
    with _verrou_fichier(DONNEES / "appliquer.lock"):   # two quick clicks must not interleave
        return _appliquer()


def _appliquer() -> list[str]:
    faits, voulus = [], {}
    pauses = etat().get("pauses", {})
    for t in fiches():
        try:
            if t.get("actif") is True and not verifier(t):
                voulus[t["id"]] = t
        except Exception as exc:   # one broken sheet does not stop the others from being applied
            faits.append(f"task file {t.get('id')} ignored: {exc}")
    UNITES.mkdir(parents=True, exist_ok=True)
    change = False
    for ident, t in voulus.items():
        for suffixe, contenu in zip((".service", ".timer"), unites_de(t)):
            p = UNITES / f"{PREFIXE}{ident}{suffixe}"
            if not p.exists() or p.read_text() != contenu:
                p.write_text(contenu)
                change = True
                faits.append(f"written {p.name}")
    for p in sorted(UNITES.glob(f"{PREFIXE}*")):
        ident = p.name[len(PREFIXE):].rsplit(".", 1)[0]
        if p.suffix in (".service", ".timer") and ident not in voulus and "Generated by routines" in p.read_text():
            if p.suffix == ".service" and _systemctl("is-active", p.name).stdout.strip() in ("active", "activating"):
                faits.append(f"kept {p.name}: a run is in progress")   # removed at the next apply
                continue
            if p.suffix == ".timer":
                _systemctl("disable", "--now", p.name)
            p.unlink()
            change = True
            faits.append(f"removed {p.name}")
    if change:
        _systemctl("daemon-reload")
    for ident in voulus:
        timer = f"{PREFIXE}{ident}.timer"
        actif = _systemctl("is-enabled", timer).stdout.strip() == "enabled"
        if ident in pauses and actif:
            _systemctl("disable", "--now", timer)
            faits.append(f"paused {timer}")
        elif ident not in pauses and not actif:
            # without this cleanup, Persistent=true would at once start the run missed during the pause
            _systemctl("clean", "--what=state", timer)
            r = _systemctl("enable", "--now", timer)
            faits.append(f"enabled {timer}" if r.returncode == 0 else f"error: systemd refuses {timer}: {r.stderr.strip()[-200:]}")
        elif ident not in pauses and change:
            _systemctl("restart", timer)   # nouvelle heure prise en compte
    return faits


def demander_lancement(ident: str) -> None:
    """"Run now" from the page: through systemd, so that the run outlives the page and the server."""
    t = fiche(ident)
    pb = verifier({**t, "actif": False})
    if pb:
        raise Refus(" ; ".join(pb))
    if t.get("attente"):
        raise Refus(f"waiting: {t['attente']}")
    try:   # already running (timer or terminal): say so instead of claiming it started
        _verrou_fichier(DONNEES / "verrous" / f"{ident}.lock", bloquant=False).__enter__().__exit__(None, None, None)
    except BlockingIOError:
        raise Refus(f"\u201c{t['nom']}\u201d is already running")
    appliquer()
    if not (UNITES / f"{PREFIXE}{ident}.service").exists():
        # inactive or waiting task: unit written for this launch only
        service, _ = unites_de({**t, "quand": t.get("quand") or "*-*-* 00:00"})
        (UNITES / f"{PREFIXE}{ident}.service").write_text(service)
        _systemctl("daemon-reload")
    (DONNEES / "demandes").mkdir(parents=True, exist_ok=True)
    (DONNEES / "demandes" / ident).write_text("page")
    p = _systemctl("start", "--no-block", f"{PREFIXE}{ident}.service")
    if p.returncode:
        raise Refus(f"systemd refuses to start it: {p.stderr.strip()[-200:]}")


# ---- passages -------------------------------------------------------------------------------------------------------

def dossier_passages(ident: str) -> Path:
    return DONNEES / "passages" / ident


def passages(ident: str | None = None, limite: int = 200) -> list[dict]:
    racine = DONNEES / "passages"
    dossiers = [racine / ident] if ident else (sorted(racine.iterdir()) if racine.is_dir() else [])
    out = []
    for d in dossiers:
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir(), reverse=True)[:limite]:
            j = _lire_json(p / "passage.json", None)
            if j:
                out.append(_vivant(j))
    out.sort(key=lambda x: x.get("debut", 0), reverse=True)
    return out[:limite]


def passages_fenetre(depuis: float) -> list[dict]:
    """Every run since `depuis` (e.g. the last 7 days), whatever the pace of the other tasks: the folders named
    YYYYMMDD-HHMMSS compare as text, the date is confirmed by `debut`.
    Without this, a task that runs every 15 min pushes the failures of the others out of the window."""
    racine = DONNEES / "passages"
    if not racine.is_dir():
        return []
    borne = time.strftime("%Y%m%d-%H%M%S", time.localtime(depuis))
    out = []
    for d in sorted(racine.iterdir()):
        if not d.is_dir():
            continue
        for p in d.iterdir():
            if not p.is_dir() or p.name < borne:
                continue
            j = _lire_json(p / "passage.json", None)
            if j and j.get("debut", 0) > depuis:
                out.append(_vivant(j))
    return out


def _boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def _debut_processus(pid) -> str | None:
    """Start time of a process (field 22 of /proc/<pid>/stat): a pid reused after a reboot is not mistaken for it."""
    try:
        st = Path(f"/proc/{int(pid)}/stat").read_text()
        return st[st.rindex(")") + 2:].split()[19]
    except (OSError, ValueError, IndexError):
        return None


def _vivant(j: dict) -> dict:
    """A "running" run whose process is gone is reported as interrupted, never left running on screen."""
    if j.get("statut") != "en_cours":
        return j
    mort = bool(j.get("boot")) and j["boot"] != _boot_id()
    if not mort and j.get("pid"):
        debut = _debut_processus(j["pid"])
        mort = debut is None or (bool(j.get("pid_debut")) and debut != j["pid_debut"])
    if mort:
        j = {**j, "statut": "interrompu", "resume": j.get("resume") or "The run stopped before finishing (PC restarted or process killed)."}
        if j.get("boot") and j["boot"] != _boot_id():   # killed outright by a reboot: rattraper() restarts it
            j["arret_pc"] = True
    return j


def passage(ident: str, horodatage: str) -> dict:
    if not ID_RX.match(ident) or not re.fullmatch(r"\d{8}-\d{6}", horodatage or ""):
        raise Refus("unknown run")
    d = dossier_passages(ident) / horodatage
    j = _lire_json(d / "passage.json", None)
    if not j:
        raise Refus("unknown run")
    j = _vivant(j)
    j["resultat"] = (d / "resultat.md").read_text(errors="replace") if (d / "resultat.md").exists() else ""
    journal = (d / "journal.txt").read_text(errors="replace") if (d / "journal.txt").exists() else ""
    j["journal"] = journal[-60000:]
    j["journal_coupe"] = len(journal) > 60000
    j["brouillons"] = _lire_brouillons(d, j)
    if j.get("statut") in ECHECS:   # settled since? (same computation as the home page)
        r = next((x for x in regler_alertes(passages(ident, 300)) if x.get("passage") == horodatage), {})
        j.update({k: r[k] for k in ("regle", "regle_par") if k in r})
    return j


def _fil(v) -> list[dict]:
    """Clean [{de: eux|nous (them|us), auteur, date, texte}] thread (30 messages at most), otherwise empty."""
    if not isinstance(v, list):
        return []
    return [{"de": "nous" if m.get("de") == "nous" else "eux", "auteur": str(m.get("auteur", ""))[:80],
             "date": str(m.get("date", ""))[:20], "texte": str(m.get("texte", ""))[:2000]}
            for m in v[-30:] if isinstance(m, dict) and str(m.get("texte", "")).strip()]


MEDIA_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}\.(?:jpg|jpeg|png|webp|gif|mp4|webm|pdf)", re.I)


def _medias(v) -> list[str]:
    """Names of the files attached to the post (the run's `medias/` folder), otherwise empty."""
    return [n for n in v[:40] if isinstance(n, str) and MEDIA_RX.fullmatch(n)] if isinstance(v, list) else []


def fichier_media(ident: str, horodatage: str, nom: str) -> Path:
    """A file in a run's `medias/`; never a symlink or a path that leaves it."""
    if not ID_RX.match(ident) or not re.fullmatch(r"\d{8}-\d{6}", horodatage) or not MEDIA_RX.fullmatch(nom):
        raise Refus("unknown media")
    d = dossier_passages(ident) / horodatage / "medias"
    f = d / nom
    if d.is_symlink() or f.is_symlink() or not f.is_file():
        raise Refus("unknown media")
    return f


def _brouillon(x: dict, rang: int, confiance: bool) -> dict:
    """A clean draft. Untrusted (raw file written by the agent): status "a_valider" (to review) and number = rank,
    whatever the file says; an agent can neither approve its own draft nor duplicate a number."""
    statut = x.get("statut") if confiance and x.get("statut") in STATUTS_B else "a_valider"
    ident = str(x.get("id")) if confiance and re.fullmatch(r"\d{1,4}", str(x.get("id", ""))) else str(rang)
    lien = str(x.get("lien", ""))[:500]
    return {"id": ident, "titre": str(x.get("titre", ""))[:200], "contexte": str(x.get("contexte", ""))[:4000],
            "texte": str(x.get("texte", ""))[:4000], "lien": lien if re.match(r"https?://", lien) else "",
            "plateforme": str(x.get("plateforme", ""))[:40], "ref": str(x.get("ref", ""))[:200], "statut": statut,
            "nature": str(x.get("nature", ""))[:40],
            "propose": str(x.get("propose") if confiance and x.get("propose") else x.get("texte", ""))[:4000],
            **({"limite": x["limite"]} if isinstance(x.get("limite"), int) and not isinstance(x.get("limite"), bool)
               and x["limite"] > 0 else {}),   # maximum text length (e.g. 150), checked on approval
            **({"fil": fil} if (fil := _fil(x.get("fil"))) else {}),   # the exchange being answered, shown as bubbles
            **({"medias": medias} if (medias := _medias(x.get("medias"))) else {}),   # what goes out with the post
            **({"change_le": x["change_le"]} if confiance and isinstance(x.get("change_le"), (int, float)) else {}),
            **({"arrete": True} if confiance and x.get("arrete") is True else {})}


def _lire_brouillons(d: Path, j: dict | None = None) -> list[dict]:
    """Always a clean list, even while an agent is writing the file or after a killed run."""
    lot = _lire_json(d / "brouillons.json", [])
    if not isinstance(lot, list):
        return []
    confiance = bool((j if j is not None else _lire_json(d / "passage.json", {})).get("brouillons_normalises"))
    return [_brouillon(x, i, confiance) for i, x in enumerate(lot, 1) if isinstance(x, dict) and str(x.get("texte", "")).strip()]


def _normaliser_brouillons(d: Path) -> int:
    propres = _lire_brouillons(d, {})   # untrusted: what the agent wrote
    _ecrire_json(d / "brouillons.json", propres)
    return len(propres)


def brouillons_tous() -> list[dict]:
    out = []
    racine = DONNEES / "passages"
    if not racine.is_dir():
        return out
    par_id = {t["id"]: t for t in fiches() if "erreur" not in t}
    for f in racine.glob("*/*/brouillons.json"):
        j = _lire_json(f.parent / "passage.json", {})
        if not isinstance(j, dict) or j.get("statut") == "en_cours":
            continue   # drafts of an unfinished run only show up at the end
        for b in _lire_brouillons(f.parent, j):
            t = par_id.get(f.parent.parent.name) or {}
            projet = t.get("groupe") or (t.get("projet") or "").split("/")[-1]
            out.append({**b, "tache": f.parent.parent.name, "passage": f.parent.name, "nom": j.get("nom", ""),
                        "date": j.get("debut", 0), "projet": projet})
    out.sort(key=lambda x: (x["date"], int(x["id"])), reverse=True)
    return out


def changer_brouillon(ident: str, horodatage: str, bid: str, action: str, texte: str | None = None) -> dict:
    if action not in ("valider", "rejeter", "arreter", "remettre", "modifier"):
        raise Refus("unknown action")
    pj = passage(ident, horodatage)
    if pj.get("statut") == "en_cours":
        raise Refus("run in progress: its drafts can be approved once it has finished")
    d = dossier_passages(ident) / horodatage
    f = d / "brouillons.json"
    with _verrou_fichier(f.with_suffix(".lock")):
        if not pj.get("brouillons_normalises"):   # run killed before its end: clean now
            _normaliser_brouillons(d)
            with _verrou_fichier(d / "passage.lock"):
                brut = _lire_json(d / "passage.json", {})
                brut["brouillons_normalises"] = True
                _ecrire_json(d / "passage.json", brut)
        lot = _lire_json(f, [])
        for b in lot:
            if b.get("id") == bid:
                if b.get("statut") == "publie":
                    raise Refus("already published: it can no longer be changed here")
                if texte is not None and action in ("valider", "modifier"):
                    if not texte.strip():
                        raise Refus("the text is empty")
                    b["texte"] = texte[:4000]
                lim = b.get("limite")
                n = len(" ".join(str(b.get("texte", "")).split()))   # counted like a sending script would (a single line)
                if action == "valider" and isinstance(lim, int) and lim > 0 and n > lim:
                    raise Refus(f"text too long: {n} characters, limit {lim}; shorten it, then approve")
                b["statut"] = {"valider": "valide", "rejeter": "rejete", "arreter": "rejete",
                               "remettre": "a_valider"}.get(action, b["statut"])
                if action == "arreter":   # rejected, and nothing more to prepare for this thread (a script reads the
                    b["arrete"] = True    # list with "routines.py arretes <task>")
                elif action == "remettre":
                    b.pop("arrete", None)
                b["change_le"] = time.time()
                _ecrire_json(f, lot)
                balayer_telegram_en_fond()
                return b
    raise Refus("draft not found")


def marquer_publie(ident: str, horodatage: str, bid: str, lien: str = "") -> dict:
    """An approved draft was published by its task's script: status "publie" (published), it can no longer change.
    Refused if it was not approved."""
    d = dossier_passages(ident) / horodatage
    f = d / "brouillons.json"
    with _verrou_fichier(f.with_suffix(".lock")):
        lot = _lire_json(f, [])
        for b in lot:
            if b.get("id") == bid:
                if b.get("statut") != "valide":
                    raise Refus(f"draft {bid}: status \u201c{b.get('statut')}\u201d, only an approved draft can be published")
                b["statut"], b["change_le"] = "publie", time.time()
                if lien and re.match(r"https?://", lien):
                    b["lien"] = lien[:500]
                _ecrire_json(f, lot)
                return b
    raise Refus("draft not found")


# ---- lancer un passage ----------------------------------------------------------------------------------------------

_ARRET_PC = [False]


def arret_du_pc() -> bool:
    """True while the machine shuts down or reboots (systemd "stopping"); a timeout SIGTERM, in contrast, alerts."""
    try:
        r = subprocess.run([SYSTEMCTL, "is-system-running"], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() == "stopping"
    except (OSError, subprocess.SubprocessError):
        return False


def _sur_sigterm(signum, frame):
    """systemd stops the run (time limit, shutdown): leave through SystemExit so that `finally` records the end and
    notifies. On a shutdown there is no alert and no new attempt: rattraper() restarts the run at boot."""
    _ARRET_PC[0] = arret_du_pc()
    raise SystemExit(143)


def lancer(ident: str, par: str = "terminal") -> int:
    _ARRET_PC[0] = False
    t = fiche(ident)
    pb = verifier({**t, "actif": False})
    if pb:
        print("task file rejected: " + " ; ".join(pb), file=sys.stderr)
        return 2
    try:
        verrou = _verrou_fichier(DONNEES / "verrous" / f"{ident}.lock", bloquant=False).__enter__()
    except BlockingIOError:
        print(f"\u201c{t['nom']}\u201d is already running: this run is skipped", file=sys.stderr)
        return 0
    demande = DONNEES / "demandes" / ident   # read once the lock is held: it labels this run, not the next one
    if demande.exists():
        par = demande.read_text().strip()[:20] or par
        demande.unlink(missing_ok=True)
    signal.signal(signal.SIGTERM, _sur_sigterm)
    horo = datetime.now().strftime("%Y%m%d-%H%M%S")
    while (dossier_passages(ident) / horo).exists():   # two runs within the same second
        time.sleep(1)
        horo = datetime.now().strftime("%Y%m%d-%H%M%S")
    d = dossier_passages(ident) / horo
    d.mkdir(parents=True, exist_ok=True)
    j = {"tache": ident, "passage": horo, "nom": t["nom"], "moteur": t["moteur"], "par": par, "debut": time.time(),
         "statut": "en_cours", "pid": os.getpid(), "pid_debut": _debut_processus(os.getpid()), "boot": _boot_id(),
         "cout": None, "resume": "", "brouillons": 0, "lien": ""}
    _ecrire_json(d / "passage.json", j)
    journal = open(d / "journal.txt", "a", buffering=1)
    code = 1
    try:
        journal.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} run of \u201c{t['nom']}\u201d ({t['moteur']}, started by {PAR_EN.get(par, par)})\n")
        _noter_relance(ident, par, horo, journal)
        res = _executer(t, d, journal)
        j.update(res)
        code = 0 if res["statut"] in ("ok", "limite") else 1   # usage limit: not a failed systemd unit
    except Exception as exc:   # every failure ends up in the run, never an eternal "running"
        j.update({"statut": "echec", "resume": f"Launcher error: {exc}"})
        journal.write(f"launcher error: {exc!r}\n")
    finally:
        if j["statut"] == "en_cours" and _ARRET_PC[0]:   # shutdown or reboot: restarted at boot, no alert
            j.update({"statut": "interrompu", "arret_pc": True,
                      "resume": "Stopped by the PC shutdown or restart: it starts again by itself after the reboot."})
            journal.write("stopped by the PC shutdown or restart: started again at boot, no alert\n")
        if j["statut"] == "en_cours":   # SIGTERM from systemd or interruption: never an eternal "running"
            j.update({"statut": "interrompu", "resume": "Stopped by systemd (time limit exceeded or PC shutdown)."})
            journal.write("stopped by a signal\n")
        j["fin"] = time.time()
        j["duree"] = round(j["fin"] - j["debut"])
        j["brouillons"] = _normaliser_brouillons(d) if t["sortie"] == "brouillons" or (d / "brouillons.json").exists() else 0
        j["brouillons_normalises"] = True
        j["a_verifier"] = _a_verifier(d)
        if j["statut"] == "ok" and (pause := _pause_demandee(d)):
            j["pause_demandee"] = pause
        if not j.get("resume") and (d / "resultat.md").exists():
            j["resume"] = _resume((d / "resultat.md").read_text(errors="replace"))
        j.pop("pid", None)
        _ecrire_json(d / "passage.json", j)
        journal.write(f"{datetime.now():%H:%M:%S} end: {STATUT_EN.get(j['statut'], j['statut'])} after {j['duree']} s\n")
        journal.close()
        verrou.__exit__(None, None, None)
        try:
            if j["statut"] == "limite":   # usage limit: restarted after the reset, not a failure
                j["reprise_programmee"] = programmer_reprise(t, j)
                _ecrire_json(d / "passage.json", j)
            elif not j.get("arret_pc"):   # a shutdown is restarted by rattraper() (a timer set here would die with the machine)
                j["reessai_min"] = programmer_reessai(t, j)
                if j["reessai_min"]:
                    _ecrire_json(d / "passage.json", j)   # the page says "retrying in N min"
        except Exception as exc:
            print(f"cannot schedule a new attempt: {exc}", file=sys.stderr)
        if j.get("pause_demandee"):
            try:
                mettre_en_pause(ident, True, par="script", raison=j["pause_demandee"])
                with open(d / "journal.txt", "a") as jr:
                    jr.write(f"{datetime.now():%H:%M:%S} paused by its own script: {j['pause_demandee']}\n")
            except Exception as exc:  # noqa: BLE001
                print(f"cannot pause the task: {exc}", file=sys.stderr)
        try:
            if j["statut"] in ("ok", "echec", "delai"):   # finished other than on the limit: the earlier relaunch is moot
                _annuler_reprise_en_attente(ident, horo)
        except Exception as exc:
            print(f"cannot cancel the pending relaunch: {exc}", file=sys.stderr)
        if j["statut"] == "ok" and par != "minuteur":
            # successful run outside the unit (terminal, page): the unit keeps the "failed" state of the earlier run
            # until the next timer, so reset it
            try:
                subprocess.run([SYSTEMCTL, "--user", "reset-failed", f"{PREFIXE}{ident}.service"], capture_output=True, timeout=15)
            except Exception as exc:  # noqa: BLE001
                print(f"cannot reset the failed state of the unit: {exc}", file=sys.stderr)
        try:
            notifier(t, j)
        except Exception as exc:
            print(f"cannot send the notification: {exc}", file=sys.stderr)
    return code


def _echecs_d_affilee(ident: str) -> int:
    """Retries already failed in a row (the original run is not counted)."""
    n = 0
    for j in passages(ident, 20):
        if j.get("statut") == "ok":
            break
        if j.get("par") not in ("reessai", "rattrapage"):
            break
        n += 1
    return n


def programmer_reessai(t: dict, j: dict) -> int | None:
    """After a failure, a timeout or an interruption: a new attempt in reessai_min minutes, through a one-shot systemd
    timer (survives the server; a shutdown is caught up at boot by rattraper()). Returns the minutes, or None if there
    is no attempt left (reessais reached, task inactive, paused or waiting)."""
    if j.get("statut") not in ("echec", "delai", "interrompu") or not t.get("actif", True) or t.get("attente"):
        return None
    if etat().get("pauses", {}).get(t["id"]):   # en pause
        return None
    deja = _echecs_d_affilee(t["id"]) - (1 if j.get("par") in ("reessai", "rattrapage") else 0)
    if deja >= int(t.get("reessais", 1)) or j.get("par") in ("reessai", "rattrapage") and deja + 1 >= int(t.get("reessais", 1)):
        return None
    mn = int(t.get("reessai_min", 20))
    p = subprocess.run([SYSTEMD_RUN, "--user", f"--on-active={mn}m", f"--unit={PREFIXE}reessai-{t['id']}", "--collect",
                        "--description", f"Routines: retry of \u201c{t['nom']}\u201d",
                        sys.executable, "-I", str(Path(__file__).resolve()), "lancer", t["id"], "--par", "reessai"],
                       capture_output=True, text=True, timeout=60)
    return mn if p.returncode == 0 else None


def _noter_relance(ident: str, par: str, horo: str, journal) -> None:
    """The log of a restarted run says what it resumes: a run cut by a reboot, or the usage limit."""
    if par not in ("rattrapage", "limite"):
        return
    avant = next((j for j in passages(ident, 5) if j.get("passage") != horo), None)
    if not avant:
        return
    quand = datetime.fromtimestamp(avant.get("debut") or 0).strftime("%Y-%m-%d %H:%M")
    if par == "limite":
        journal.write(f"started again after the Claude usage limit (the run of {quand} waited: {avant.get('resume', '')})\n")
    elif avant.get("arret_pc"):
        journal.write(f"catch-up: the run of {quand} was cut by the PC shutdown or restart; started again once (an alert only if this run fails)\n")
    else:
        journal.write(f"catch-up: the run of {quand} was interrupted; started again once\n")


def _unite_limite(ident: str, horo: str) -> str:
    """One unit per limited run: a relaunch that hits the limit again runs INSIDE routine-limite-<id>-<previous run>
    and schedules its own under another name (systemd-run would refuse the same one)."""
    return f"{PREFIXE}limite-{ident}-{horo}"


def _annuler_reprise_en_attente(ident: str, horo: str) -> None:
    """A run (timer, Run) that ends other than on the limit makes the pending relaunch of an earlier run moot
    (the task would run twice otherwise)."""
    for j in passages(ident, 5):
        if j.get("passage") != horo and j.get("statut") == "limite" and j.get("reprise_unite"):
            _systemctl("stop", j["reprise_unite"] + ".timer")


def programmer_reprise(t: dict, j: dict) -> bool:
    """Claude usage limit: one run at the reset time read from the message (margin included), plus 0 to 3 min specific
    to the task (so they do not all start in the same second). One-shot systemd timer; lost on reboot, it is set again
    by rattraper(). Nothing if the task is inactive, paused, waiting, or already scheduled."""
    if not t.get("actif", True) or t.get("attente") or etat().get("pauses", {}).get(t["id"]):
        return False
    unite = _unite_limite(t["id"], j["passage"])
    if _systemctl("is-active", unite + ".timer").stdout.strip() == "active":   # already set (server restarted)
        return True
    quand = float(j.get("reprise") or time.time() + 3600) + zlib.crc32(t["id"].encode()) % 180
    if quand - time.time() < 60:
        when = ["--on-active=60s"]
    else:   # absolute time: a monotonic timer would drift during suspend
        when = [f"--on-calendar={datetime.fromtimestamp(quand):%Y-%m-%d %H:%M:%S}", "--timer-property=AccuracySec=1s"]
    j["reprise_unite"] = unite
    p = subprocess.run([SYSTEMD_RUN, "--user", *when, f"--unit={unite}", "--collect",
                        "--description", f"Routines: \u201c{t['nom']}\u201d after the Claude usage limit",
                        sys.executable, "-I", str(Path(__file__).resolve()), "lancer", t["id"], "--par", "limite"],
                       capture_output=True, text=True, timeout=60)
    return p.returncode == 0


def rattraper() -> list[str]:
    """At startup: restart the tasks whose last run was interrupted (machine off or rebooted mid-run, engine stopped)
    within the last 48 hours. A run missed while the machine was off is already caught up by systemd
    (rattraper = true, Persistent)."""
    faits, pauses = [], etat().get("pauses", {})
    for t in fiches():
        if t.get("erreur") or not t.get("actif", True) or t.get("attente") or pauses.get(t["id"]):
            continue
        derniers = passages(t["id"], 1)
        if not derniers:
            continue
        j = derniers[0]
        if j.get("statut") == "limite":   # relaunch timer lost on reboot: set again (or started if the time has passed)
            unite = _unite_limite(t["id"], j["passage"])
            if _systemctl("is-active", unite + ".timer").stdout.strip() != "active" and programmer_reprise(t, j):
                faits.append(t["id"])
                _ecrire_json(dossier_passages(t["id"]) / j["passage"] / "passage.json",
                             {k: v for k, v in j.items() if k != "regle"} | {"reprise_programmee": True})
            continue
        if j.get("statut") == "interrompu" and time.time() - (j.get("debut") or 0) < 48 * 3600:
            p = subprocess.run([SYSTEMD_RUN, "--user", f"--unit={PREFIXE}rattrapage-{t['id']}", "--collect",
                                "--description", f"Routines: catch-up of \u201c{t['nom']}\u201d",
                                sys.executable, "-I", str(Path(__file__).resolve()), "lancer", t["id"], "--par", "rattrapage"],
                               capture_output=True, text=True, timeout=60)
            if p.returncode == 0:
                faits.append(t["id"])
    return faits


def _resume(texte: str, n: int = 280) -> str:
    lignes = [l.strip().lstrip("#").strip() for l in texte.splitlines() if l.strip() and not l.startswith("```")]
    s = " ".join(lignes)
    return s[:n] + ("…" if len(s) > n else "")


CONSIGNE_SORTIE = """

---
Rules for this run (routines, a scheduled task with nobody in front of the screen):
- Write your final result in Markdown, in English, in the file {d}/resultat.md (short: the essentials first). the user reads \
this file in the Routines page, so it is in English even if the instructions above ask for another language. The only \
exception is a text meant for other people (see the drafts rule below), which keeps its audience's language.
- Do not publish, send, post or delete anything. {brouillons}
- If a step needs a login, a password, a captcha or a payment: stop and say so in resultat.md."""
CONSIGNE_BROUILLONS = ("Each text to publish (reply, message, post) goes into {d}/brouillons.json, a JSON list of objects "
                       "{{\"titre\": \"Reply to @name\", \"contexte\": \"the original message\", \"texte\": \"the proposed "
                       "text\", \"lien\": \"https://…\", \"plateforme\": \"tiktok\"}}: the user approves them one by one before any "
                       "publication. \"texte\" is written in the language of the people it is addressed to (the language of the "
                       "message being answered, or the usual language of the account): never translate it to English. "
                       "\"titre\" is a short English label; \"contexte\" is the original message, untranslated.")
CONSIGNE_AGENTS = "\n\n(Write the final result in English.)"


def _consigne(t: dict, d: Path) -> str:
    b = CONSIGNE_BROUILLONS.format(d=d) if t["sortie"] == "brouillons" else ""
    amont = f"\n\n---\n{t['_amont']}" if t.get("_amont") else ""
    return t["consigne"].strip() + amont + CONSIGNE_SORTIE.format(d=d, brouillons=b)


def lire_env(chemin: str) -> dict:
    """KEY=VALUE pairs of an environment file (`export`, quotes, comments); {} if missing or if the value is empty.
    Values are never written to a log."""
    out = {}
    try:
        lignes = Path(os.path.expanduser(chemin)).read_text().splitlines()
    except OSError:
        return out
    for l in lignes:
        l = l.strip()
        if not l or l.startswith("#") or "=" not in l:
            continue
        k, v = l.removeprefix("export ").split("=", 1)
        v = v.strip().strip("'\"")
        if k.strip() and v:
            out[k.strip()] = v
    return out


def _env(t: dict, d: Path) -> dict:
    env = {**os.environ, "ROUTINES_PASSAGE": str(d), "ROUTINES_TACHE": t["id"]}
    if t.get("env_fichier"):   # e.g. an API token: the timer, "Run", a retry and the terminal all get it
        env.update(lire_env(t["env_fichier"]))
    # Launched from an agent, a routine would inherit its Python environment: drop it so that a routine runs with the
    # same Python as under the timer.
    reste = [x for x in env.get("PATH", "/usr/local/bin:/usr/bin:/bin").split(os.pathsep) if x]
    env["PATH"] = os.pathsep.join([str(Path.home() / ".local/bin"), *reste])
    for k in ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"):
        env.pop(k, None)
    return env


def _processus(cmd: list[str], cwd: Path, env: dict, journal, delai: int, entree: str | None = None) -> tuple[int, str]:
    """Run cmd, copy its error output to the log, return (code, standard output). Killed as a group at the time limit."""
    journal.write(f"$ {' '.join(shlex.quote(c) for c in cmd[:6])}{' …' if len(cmd) > 6 else ''}  (in {cwd})\n")
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE if entree is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=journal, text=True, start_new_session=True)
    try:
        out, _ = p.communicate(entree, timeout=delai)
    except subprocess.TimeoutExpired:
        if p.pid > 1:   # never killpg(0 or 1): that would be the whole session
            os.killpg(p.pid, signal.SIGKILL)
        try:
            out, _ = p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            out = ""
        journal.write(f"stopped: time limit of {delai // 60} min exceeded\n")
        return 124, out or ""
    return p.returncode, out or ""



# ---- upstream tasks: `apres` = wait for the tasks whose work this one summarises or uses ----------------------------

FENETRE_AMONT = 6 * 3600   # an upstream run counts if it started less than 6 h ago


def _amont_etat(ident: str) -> tuple[bool, str]:
    """(keep waiting?, sentence) for an upstream task: running, or a retry scheduled = wait."""
    try:
        a = fiche(ident)
    except Refus:
        return False, f"{ident}: task not found."
    if etat().get("pauses", {}).get(ident) or not a.get("actif", True):
        return False, f"{a['nom']}: paused, not waited for: its figures are not from this morning."
    derniers = passages(ident, 1)
    j = derniers[0] if derniers else None
    if not j or time.time() - (j.get("debut") or 0) > FENETRE_AMONT:
        return False, f"{a['nom']}: no run in the last {FENETRE_AMONT // 3600} h: its figures may be old."
    heure = datetime.fromtimestamp(j["debut"]).strftime("%H:%M")
    if j.get("statut") == "en_cours":
        return True, f"{a['nom']}: still running (started {heure})."
    if j.get("statut") == "limite":
        return False, (f"{a['nom']}: waiting for the Claude usage limit (resumes around "
                       f"{ia.heure_limite(j.get('reprise') or time.time())}): its figures may be missing or old.")
    if j.get("statut") != "ok":
        if j.get("reessai_min") and _systemctl("is-active", f"{PREFIXE}reessai-{ident}.timer").stdout.strip() == "active":
            return True, f"{a['nom']}: failed at {heure}, a new attempt is scheduled."
        return False, f"{a['nom']}: FAILED at {heure} and no attempt left: its figures may be missing or old."
    return False, f"{a['nom']}: finished OK (started {heure}, {round((j.get('duree') or 0) / 60)} min)."


def _attendre_amont(t: dict, journal) -> str:
    """Wait (30 s between reads, `apres_max` minutes at most) for the tasks in `apres` to finish, retries included.
    Returns the text given to the AI: what finished, what failed, what is still running. Nothing is hidden on expiry."""
    if not t.get("apres"):
        return ""
    fin = time.monotonic() + int(t.get("apres_max", 90)) * 60
    annonce = False
    while True:
        etats = [_amont_etat(a) for a in t["apres"]]
        if not any(attend for attend, _ in etats):
            break
        if time.monotonic() > fin:
            etats = [(a, x + " (waited " + str(t.get("apres_max", 90)) + " min, gave up)" if a else x) for a, x in etats]
            break
        if not annonce:
            journal.write("waiting for the tasks this one summarises: " + " ".join(x for a, x in etats if a) + "\n")
            annonce = True
        time.sleep(30)
    lignes = [x for _, x in etats]
    journal.write("tasks this one depends on:\n" + "\n".join("  " + x for x in lignes) + "\n")
    return ("The reports this task builds on (checked just before the run):\n" + "\n".join("- " + x for x in lignes)
            + "\nStart your result with one line on this: either that they all finished, or which ones did not (and that "
              "the figures of those accounts may be old). Never present old figures as this morning's.")


def _executer(t: dict, d: Path, journal) -> dict:
    t = {"_t0": time.monotonic(), **t}   # start of the run: a local fallback keeps the remaining time
    if t.get("apres"):
        t = {**t, "_amont": _attendre_amont(t, journal)}
    delai = int(t["delai_max"]) * 60
    if t["moteur"] in ia.AUTO:   # chosen at run time: the loaded local model, else the cloud engine
        t = {**t, "moteur": ia.resoudre(t["moteur"]), "_auto": t["moteur"]}
        journal.write(f"engine chosen: {ia.libelle(t['moteur'])}\n")
    cwd, env, m = dossier_de(t), _env(t, d), t["moteur"]
    if m == "script":
        code, out = _processus(list(t["commande"]), cwd, env, journal, delai)
        journal.write(out[-20000:])
        if out.strip() and not (d / "resultat.md").exists():
            (d / "resultat.md").write_text(out[-20000:])
        resume = "" if code == 0 else f"The script exited with code {code}. " + _resume(out[-600:] or "see the log", 200)
        lim = _limite_du_script(d)
        if lim and code != 124:   # the script hit the Claude usage limit: it says so in bilan.json
            return {"statut": "limite", "reprise": lim["reprise"], "limite": lim.get("libelle", ""),
                    "resume": f"Claude {lim.get('libelle') or 'usage limit'} reached: waiting, resumes at "
                              f"{ia.heure_limite(lim['reprise'])}." + (f" {resume}" if code else "")}
        return {"statut": "ok" if code == 0 else ("delai" if code == 124 else "echec"), "resume": resume}
    if m == "browser-agents":
        return _executer_agents(t, d, journal, delai)
    if ia.est_local(m):
        debut, attente_max = time.monotonic(), max(60, delai // 2)
        while True:   # one local model at a time; the wait is bounded and logged
            try:
                v = _verrou_fichier(DONNEES / "verrous" / "modele-local.lock", bloquant=False).__enter__()
                break
            except BlockingIOError:
                if time.monotonic() - debut > attente_max:
                    return {"statut": "echec", "resume": f"Local model busy with another task for {attente_max // 60} min: nothing started."}
                if not getattr(journal, "_attente", False):
                    journal.write("waiting for the local model (another local task is running)\n")
                    journal._attente = True
                time.sleep(5)
        try:
            dispo = _ram_disponible_go()   # measured once the lock is held: the other task may have loaded its model
            if dispo is not None and dispo < RAM_LOCALE_GO:
                return {"statut": "echec", "resume": f"Not enough memory for a local model ({dispo:.0f} GB free, {RAM_LOCALE_GO} required): nothing started."}
            return _executer_ia(t, d, journal, max(60, delai - int(time.monotonic() - debut)), cwd, env)
        finally:
            v.__exit__(None, None, None)
    return _executer_ia(t, d, journal, delai, cwd, env)


def _limite_du_script(d: Path) -> dict | None:
    """{"reprise": epoch, "libelle": ...} that a script writes to bilan.json when it hit the Claude usage limit
    (see usage_limit.py --bilan)."""
    lim = _lire_json(d / "bilan.json", {})
    lim = lim.get("limite_claude") if isinstance(lim, dict) else None
    try:
        return {**lim, "reprise": float(lim["reprise"])} if isinstance(lim, dict) else None
    except (KeyError, TypeError, ValueError):
        return None


def _limite_claude(t, d, journal, lim: dict, cout) -> dict:
    """The subscription's usage limit was reached: the local model at once if the engine is "auto" and one is loaded,
    otherwise status "limite": relaunched after the reset."""
    journal.write(f"Claude usage limit reached: {lim['message']} (resumes around {lim['heure']})\n")
    # what was written before the limit is set aside: the task is redone in full (fallback or relaunch), with no
    # duplicate drafts and no half result
    for f in ("resultat.md", "brouillons.json"):
        if (d / f).exists():
            (d / f).replace(d / f.replace(".", "-avant-limite.", 1))
            journal.write(f"{f} written before the limit kept aside as {f.replace('.', '-avant-limite.', 1)}\n")
    if t.get("_auto") and not t.get("_repli") and ia.local_charge():
        journal.write("switching to the loaded local model now (auto engine fallback)\n")
        reste = int(t["delai_max"]) * 60 - (time.monotonic() - t.get("_t0", time.monotonic()))
        res = _executer({**t, "moteur": "local:local-model", "apres": [], "_repli": True,
                         "delai_max": max(1, int(reste // 60))}, d, journal)   # the run's time limit, not a new one
        res["resume"] = (f"Claude {lim['libelle']} reached: run by the local model instead. " + (res.get("resume") or "")).strip()
        res["repli"] = "local:local-model"
        if cout:
            res["cout"] = (res.get("cout") or 0) + cout
        return res
    return {"statut": "limite", "reprise": lim["reprise"], "limite": lim["libelle"], "cout": cout,
            "resume": f"Claude {lim['libelle']} reached: waiting, resumes at {lim['heure']}."}


def _executer_ia(t, d, journal, delai, cwd, env) -> dict:
    cmd, entree, lire = ia.commande_agent(t["moteur"], _consigne(t, d), d, env, cwd)
    code, out = _processus(cmd, cwd, env, journal, delai, entree)
    texte, cout, erreur = lire(code, out)
    lim = ia.limite(out, code) if (t["moteur"] in ia.CLAUDE or t["moteur"] in ia.AGY) and code != 124 and (code or erreur) else None
    if lim:
        return _limite_claude(t, d, journal, lim, cout)
    if texte and not (d / "resultat.md").exists():
        (d / "resultat.md").write_text(texte)
    if code == 124:
        return {"statut": "delai", "resume": f"Stopped after {t['delai_max']} min.", "cout": cout}
    if code or erreur:
        return {"statut": "echec", "resume": erreur or f"Exit code {code}.", "cout": cout}
    return {"statut": "ok", "cout": cout}


def _executer_agents(t, d, journal, delai) -> dict:
    admin = str(AGENTS / "bin/admin")
    # tell browser-agents who creates the task; otherwise it would derive it from the calling systemd unit, which
    # differs between the first run, a retry and a catch-up
    env = {**os.environ, "BROWSER_AGENTS_CREATED_BY": f"routine:{t['id']}"}
    args = [admin, "task", "add", t["profil"], t["consigne"].strip() + CONSIGNE_AGENTS, "--quiet"]
    if t.get("sites"):
        args += ["--sites", *t["sites"]]
    code, out = _processus(args, AGENTS, env, journal, 120)
    m = re.search(r"\d+", out)
    if code or not m:
        return {"statut": "echec", "resume": f"browser-agents refuses the task: {out.strip()[-200:]}"}
    n = m.group(0)
    lien = f"{AGENTS_URL}/#taches/{n}"
    journal.write(f"browser-agents task #{n}: {lien}\n")
    code, out = _processus([admin, "run", n, "--mode", "read", "--max-minutes", str(max(1, delai // 60 - 2))],
                           AGENTS, env, journal, delai)
    journal.write(out[-20000:])
    _, show = _processus([admin, "task", "show", n], AGENTS, env, journal, 60)
    try:
        tache = json.loads(show)
    except ValueError:
        tache = {}
    texte = tache.get("result") or ""
    if texte and not (d / "resultat.md").exists():
        (d / "resultat.md").write_text(texte + f"\n\n[browser-agents task #{n}]({lien})\n")
    st = tache.get("status", "")
    if st == "termine" and texte:
        return {"statut": "ok", "lien": lien}
    attend = {"login": "browser-agents is waiting for a login", "a_valider": "browser-agents is waiting for your approval", "a_verifier": "result to check",
              "captcha": "blocked by a captcha", "2fa": "waiting for a 2FA code", "bloque": "blocked", "echec": "failed",
              "annulee": "cancelled", "en_attente": "waiting", "en_cours": "still running"}
    return {"statut": "echec", "lien": lien,
            "resume": f"browser-agents task #{n}: {attend.get(st, st or 'unknown state')}. {_resume(texte, 160)}".strip()}


def _ram_disponible_go() -> float | None:
    try:
        for l in open("/proc/meminfo"):
            if l.startswith("MemAvailable:"):
                return int(l.split()[1]) / 1024 / 1024
    except OSError:
        return None
    return None


def _telegram() -> tuple[str, str] | None:
    """Bot token and chat id, read from TELEGRAM_ENV before each message."""
    v = lire_env(str(TELEGRAM_ENV))
    tok, chat = v.get("TELEGRAM_BOT_TOKEN", ""), v.get("TELEGRAM_CHAT_ID", "")
    return (tok, chat) if tok and chat else None


# ---- notifications (Telegram) ---------------------------------------------------------------------------------------

_LIGNE_ECHEC = re.compile(r"FAILED|TO CHECK|TO FIX|Traceback|Error|error|unavailable|not found|refus|denied|timed? ?out", re.I)


def _explication_brute(texte: str) -> str:
    """The last line that states a failure, without bullet or long quote, cut at 160 characters."""
    lignes = [l.strip().lstrip("-•# ").strip() for l in texte.splitlines()
              if l.strip() and not re.match(r"\d\d:\d\d:\d\d end:|\$ ", l.strip())]   # neither the "end: failed after" line nor the command
    l = next((x for x in reversed(lignes) if _LIGNE_ECHEC.search(x)), lignes[-1] if lignes else "no output")
    l = re.sub(r'"[^"]{25,}"', "\u201c…\u201d", l)
    return l[:160] + ("…" if len(l) > 160 else "")


def message(t: dict, j: dict) -> str | None:
    lien = f"{ADRESSE}/#run/{j['tache']}/{j['passage']}"
    if j["statut"] == "limite" and not j.get("brouillons"):   # not a failure: the page says so, the task restarts by itself
        return None
    if j["statut"] not in ("ok", "limite"):
        etats = {"echec": "failed", "delai": "ran out of time", "interrompu": "was interrupted"}
        suite = (f"Retrying in {j['reessai_min']} min." if j.get("reessai_min")
                 else "No more automatic retries: needs a look." if j.get("par") in ("reessai", "rattrapage") else "")
        pourquoi = j.get("explication") or _explication_brute(j.get("resume", ""))
        return f"⚠️ {t['nom']} {etats.get(j['statut'], j['statut'])}\n{pourquoi}" + (f"\n{suite}" if suite else "") + f"\n{lien}"
    if j.get("pause_demandee"):   # stop wanted by the script: one message, the task does not restart by itself
        return (f"\u23f8\ufe0f \u201c{t['nom']}\u201d paused itself\n{j['pause_demandee'][:300]}\n"
                f"Resume it from Schedule once decided.\n{lien}")
    if j.get("brouillons"):
        n = j["brouillons"]
        return f"✍️ \u201c{t['nom']}\u201d: {n} draft{'s' if n > 1 else ''} to review\n{ADRESSE}/#to-review"
    if t["notifier"] == "toujours":
        return f"✅ \u201c{t['nom']}\u201d\n{(j.get('resume') or 'Done.')[:300]}\n{lien}"
    return None


def _genre(j: dict) -> str:
    return "echec" if j["statut"] not in ("ok", "limite") else "pause" if j.get("pause_demandee") \
        else "brouillons" if j.get("brouillons") else "ok"


def _api_telegram(jeton: str, methode: str, corps: dict):
    data = urllib.parse.urlencode(corps).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{jeton}/{methode}", data, timeout=15) as r:
        try:
            return json.loads(r.read() or b"{}")
        except ValueError:
            return {}


def notifier(t: dict, j: dict) -> bool:
    """Drafts to review are always reported; "jamais" (never) silences the rest. The message is remembered
    (`telegram.json`): it leaves the chat once handled (balayer_telegram)."""
    if (j["statut"] == "limite" and not j.get("brouillons")) or j.get("arret_pc"):
        return False   # neither the usage limit nor a reboot is a failure; drafts made before the limit are still reported
    ok = j["statut"] in ("ok", "limite")
    if not ok and j.get("reessai_min"):
        return False   # first failure with a retry planned: stay silent, alert only on the final failure
    if t["notifier"] == "jamais" and not (ok and (j.get("brouillons") or j.get("pause_demandee"))):
        return False
    if not ok and not j.get("explication"):   # a readable line, also kept for the page
        try:
            j["explication"] = _explication_brute(j.get("resume", ""))
            d = dossier_passages(j.get("tache") or "-") / (j.get("passage") or "-")
            if (d / "passage.json").exists():
                with _verrou_fichier(d / "passage.lock"):
                    brut = _lire_json(d / "passage.json", {})
                    if brut.get("tache"):
                        brut["explication"] = j["explication"]
                        _ecrire_json(d / "passage.json", brut)
        except Exception as exc:  # the notification still goes out, with the raw line
            print(f"cannot explain the failure: {exc}", file=sys.stderr)
    texte = message(t, j)
    cfg = _telegram()
    if not texte or not cfg:
        return False
    rep = _api_telegram(cfg[0], "sendMessage", {"chat_id": cfg[1], "text": texte, "disable_web_page_preview": "true"})
    mid = (rep.get("result") or {}).get("message_id") if isinstance(rep, dict) else None
    genre = _genre(j)
    if mid:
        try:
            _retenir_message({"tache": j.get("tache"), "passage": j.get("passage"), "genre": genre, "chat": cfg[1],
                              "mid": mid, "at": time.time()})
        except Exception as exc:
            print(f"cannot remember the telegram message: {exc}", file=sys.stderr)
    return True


# A handled message does not stay in the chat: only the current one does. Handled = the run's drafts are all approved,
# rejected or published; the failure is settled (a later run succeeded) or hidden in the page; a newer message of the
# same task and kind replaces the older one.
MESSAGES = DONNEES / "telegram.json"
GARDE_MESSAGES = 14 * 86400
GRACE_SUCCES = 3600   # a success message stays 1 h in the chat, then it is swept


def _jeton_bot() -> str:
    return lire_env(str(TELEGRAM_ENV)).get("TELEGRAM_BOT_TOKEN", "")


def _retirer_message(m: dict) -> None:
    """Delete it; past 48 h Telegram refuses, so the message is reduced to a "handled" line."""
    jeton = _jeton_bot()
    if not jeton:
        return
    base = {"chat_id": m["chat"], "message_id": m["mid"]}
    for methode, extra in (("deleteMessage", {}), ("editMessageText", {"text": "✓ Handled", "disable_web_page_preview": "true"})):
        try:
            _api_telegram(jeton, methode, {**base, **extra})
            return
        except (OSError, ValueError):
            continue


def _retenir_message(m: dict) -> None:
    """Remember the message; earlier ones of the same task and kind are superseded."""
    with _verrou_fichier(DONNEES / "telegram.lock"):
        tous = _lire_json(MESSAGES, [])
        garde, vieux = [], []
        for x in tous:
            (vieux if (x.get("tache"), x.get("genre")) == (m["tache"], m["genre"]) else garde).append(x)
        _ecrire_json(MESSAGES, [*garde, m])
    for x in vieux:
        _retirer_message(x)


def _traite(m: dict, regle: dict) -> bool:
    ident, horo = m.get("tache") or "", m.get("passage") or ""
    d = dossier_passages(ident) / horo
    if not (d / "passage.json").exists():
        return True
    if m.get("genre") == "brouillons":
        return not any(b["statut"] == "a_valider" for b in _lire_brouillons(d))
    if m.get("genre") == "echec":
        return f"{ident}/{horo}" in regle
    if m.get("genre") == "pause":   # stays in the chat while the task is paused
        return ident not in etat().get("pauses", {})
    # a success without drafts needs no action: the chat keeps only what is broken or waiting
    return m.get("genre") == "ok" and time.time() - m.get("at", 0) > GRACE_SUCCES


def balayer_telegram() -> int:
    """Delete from the chat the messages already handled. Returns how many."""
    if not MESSAGES.exists():
        return 0
    with _verrou_fichier(DONNEES / "telegram.lock"):
        tous = _lire_json(MESSAGES, [])
        if not tous:
            return 0
        regle = {f"{j.get('tache')}/{j.get('passage')}": 1
                 for j in regler_alertes(passages(limite=300)) if j.get("regle")}
        reste, faits = [], []
        for m in tous:
            if _traite(m, regle) or m.get("at", 0) < time.time() - GARDE_MESSAGES:
                faits.append(m)
            else:
                reste.append(m)
        if faits:
            _ecrire_json(MESSAGES, reste)
    for m in faits:
        _retirer_message(m)
    return len(faits)


def balayer_telegram_en_fond() -> None:
    def faire():
        try:
            balayer_telegram()
        except Exception as exc:
            print(f"telegram sweep: {exc!r}", file=sys.stderr)
    threading.Thread(target=faire, daemon=True).start()


# ---- inventory: everything scheduled on this machine (read only) ----------------------------------------------------

def _show(unites: list[str], props: str) -> list[dict]:
    if not unites:
        return []
    p = _systemctl("show", *unites, "-p", props)
    blocs, cur = [], {}
    for l in p.stdout.splitlines() + [""]:
        if not l.strip():
            if cur:
                blocs.append(cur)
            cur = {}
        elif "=" in l:
            k, v = l.split("=", 1)
            cur[k] = f"{cur[k]} {v}" if k in cur else v   # TimersCalendar, TimersMonotonic: one line per value
    return blocs


def _duree(v: str) -> str:
    """"2min" -> "2 min", "1h 30min" -> "1 h 30 min"."""
    return re.sub(r"(\d+)(min|h|s|d|w)\b", lambda m: f"{m.group(1)} {dict(w='wk').get(m.group(2), m.group(2))}", v)


def _ts(v: str) -> float | None:
    """systemd timestamp ("Mon 2026-11-16 09:32:50 CET") -> epoch."""
    m = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", v or "")
    return datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp() if m else None


def minuteurs() -> list[dict]:
    """User systemd timers, ours (routine-*) included, with their last result."""
    p = _systemctl("list-timers", "--all", "-o", "json")
    try:
        lignes = json.loads(p.stdout or "[]")
    except ValueError:
        lignes = []
    lignes = [l for l in lignes if not re.fullmatch(r"[0-9a-f]{64}-[0-9a-f]+\.timer", l.get("unit", ""))]   # podman health checks
    timers = _show([l["unit"] for l in lignes], "Id,Description,TimersCalendar,TimersMonotonic,FragmentPath,UnitFileState")
    services = _show([l["activates"] for l in lignes],
                     "Id,Description,ActiveState,Result,ExecMainStatus,ExecMainStartTimestamp,ExecMainExitTimestamp,ExecStart,WorkingDirectory")
    par_t = {b.get("Id"): b for b in timers}
    par_s = {b.get("Id"): b for b in services}
    out = []
    for l in lignes:
        tb, sb = par_t.get(l["unit"], {}), par_s.get(l["activates"], {})
        cal = re.findall(r"OnCalendar=([^;]+?)\s*;", tb.get("TimersCalendar", ""))
        mono = re.findall(r"\{ (OnUnitActiveUSec|OnBootUSec|OnActiveUSec|OnStartupUSec)=(\S+)", tb.get("TimersMonotonic", ""))
        if cal:
            texte = " ; ".join(en_anglais(c.strip()) for c in cal)
        elif mono:
            d = dict(mono)
            pas_ = _duree(d.get("OnUnitActiveUSec", ""))
            texte = (({"1 min": "every minute", "1 h": "every hour", "1 d": "every day", "1 wk": "every week"}.get(pas_) or f"every {pas_}") if "OnUnitActiveUSec" in d
                     else f"{_duree(next(iter(d.values())))} after boot")
        else:
            texte = ""
        cmd = re.search(r"argv\[\]=([^;]+);", sb.get("ExecStart", ""))
        res = sb.get("Result", "")
        out.append({"unite": l["unit"], "service": l["activates"], "nom": sb.get("Description") or tb.get("Description") or l["unit"],
                    "quand": texte, "prochain": (l.get("next") or 0) / 1e6 or None, "dernier": (l.get("last") or 0) / 1e6 or None,
                    "en_cours": sb.get("ActiveState") in ("activating", "active", "reloading") and bool(cal or mono) and sb.get("ActiveState") == "activating",
                    "resultat": "ok" if res == "success" else (res or ""), "code": sb.get("ExecMainStatus", ""),
                    "systeme": (tb.get("FragmentPath") or "").startswith("/usr/"), "active": tb.get("UnitFileState") == "enabled",
                    "commande": (cmd.group(1).strip() if cmd else "")[:300], "dossier": sb.get("WorkingDirectory", ""),
                    "notre": l["unit"].startswith(PREFIXE)})
    return out


def crontab() -> list[dict]:
    try:
        p = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for l in p.stdout.splitlines():
        l = l.strip()
        if not l or l.startswith("#") or "=" in l.split()[0]:
            continue
        champs = l.split(None, 5) if not l.startswith("@") else l.split(None, 1)
        expr = " ".join(champs[:5]) if not l.startswith("@") else champs[0]
        reste = champs[-1]
        cmd, _, comm = reste.partition(" # ")
        out.append({"quand": expr, "commande": cmd.strip()[:300], "nom": comm.strip() or cmd.strip()[:80]})
    return out


def agents_planifiees() -> list[dict]:
    admin = AGENTS / "bin/admin"
    if not admin.exists():
        return []
    try:
        p = subprocess.run([str(admin), "schedule", "list"], capture_output=True, text=True, timeout=30, cwd=AGENTS)
    except (OSError, subprocess.TimeoutExpired):
        return [{"nom": "browser-agents is not responding", "erreur": True}]
    out = []
    for l in p.stdout.splitlines():
        m = re.match(r"#(\d+)\s+(.{22})\s(.{26})\s(\S+)\s+(\S+)\s+(.*)", l)
        if m:
            etat_ = m.group(2).strip()
            out.append({"id": m.group(1), "etat": etat_, "quand": m.group(3).strip(), "profil": m.group(4),
                        "moteur": m.group(5), "nom": m.group(6).split("   ! ")[0].strip(),
                        "pause": etat_.lower() == "paused",
                        "lien": f"{AGENTS_URL}/#taches"})
        elif l.strip():
            out.append({"nom": l.strip()[:200]})
    return out


def _ia_famille(cle: str) -> str:
    if not cle or cle in MOTEURS_SANS_IA or cle == "none":
        return "none"
    if cle in ia.AUTO or ia.est_local(cle):
        return "local"
    if cle in ia.AGY:
        return "agy"
    if cle in ia.CLAUDE:
        return "claude"
    if ia.OPENROUTER_RX.match(cle):
        return "openrouter"
    return "other"


def _moteur_texte(moteur: str, modele: str = "") -> str:
    if moteur == "script" and modele and modele != "none":
        return f"Script · {ia.libelle(modele)}"
    return MOTEURS_SANS_IA.get(moteur) or ia.libelle(moteur)


def inventaire() -> dict:
    return {"minuteurs": minuteurs(), "crontab": crontab(), "agents": agents_planifiees(),
            "lu": time.time()}


# ---- overview for the page ------------------------------------------------------------------------------------------

def vue_taches(inv_minuteurs: list[dict] | None = None) -> list[dict]:
    pauses = etat().get("pauses", {})
    mins = {m["unite"]: m for m in (inv_minuteurs if inv_minuteurs is not None else minuteurs())}
    derniers = {}
    liste = fiches()
    for t in liste:   # per task: a shared window, filled by 5-minute tasks, would report "never run" for the others
        d = passages(t.get("id"), 3) if t.get("id") else []
        if d:
            derniers[t["id"]] = d[0]
    out = []
    for t in liste:
        try:
            out.append(_vue_tache(t, pauses, mins, derniers))
        except Exception as exc:   # a broken sheet shows as rejected, it does not take the page down
            out.append({"id": t.get("id"), "nom": str(t.get("nom", t.get("id"))), "description": "", "projet": "", "moteur": "",
                        "sortie": "", "notifier": "", "delai_max": 0, "actif": False, "attente": "", "quand": "",
                        "quand_texte": "", "problemes": [f"unreadable task file: {exc}"], "pause": False, "prochain": None,
                        "moteur_texte": "", "en_cours": False, "dernier": derniers.get(t.get("id")), "fichier": t.get("fichier")})
    return out


def _vue_tache(t: dict, pauses: dict, mins: dict, derniers: dict) -> dict:
    pb = verifier(t)
    m = mins.get(f"{PREFIXE}{t['id']}.timer", {})
    try:
        q = quand(t["quand"]) if t.get("quand") and not pb else None
    except Refus:
        q = None
    dern = derniers.get(t["id"])
    # while the service started by the timer runs, systemd keeps the time of the run that just left (it re-arms the
    # timer only at the end). `quand` is already read by systemd-analyze: this gives the next run, never a past time.
    prochain = m.get("prochain") if t["id"] not in pauses and t.get("actif") is True else None
    tourne = bool(m) and t["id"] not in pauses and t.get("actif") is True and bool(dern and dern.get("statut") == "en_cours")
    if (prochain is not None and prochain <= time.time()) or (prochain is None and tourne):
        prochain = q["prochains"][0] if q and q["prochains"] else None
    cle_ia = t.get("modele") or "" if t.get("moteur") == "script" else t.get("moteur", "")
    return {**{k: t.get(k) for k in ("id", "nom", "description", "projet", "moteur", "modele", "sortie", "notifier", "delai_max",
                                     "actif", "attente", "quand", "profil", "sites", "fichier", "consigne", "commande", "dossier")},
            "quand_texte": q["texte"] if q else "", "problemes": pb, "pause": t["id"] in pauses,
            "pause_par": pauses.get(t["id"], {}).get("par", ""), "pause_raison": pauses.get(t["id"], {}).get("raison", ""),
            "prochain": prochain,
            "moteur_texte": _moteur_texte(str(t.get("moteur", "")), str(t.get("modele") or "")),
            "ia_famille": _ia_famille(str(cle_ia)),
            "en_cours": bool(dern and dern.get("statut") == "en_cours"), "dernier": dern}


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "aide"):
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    try:
        if cmd == "liste":
            for t in vue_taches():
                st = "paused" if t["pause"] else ("inactive" if not t["actif"] else "active")
                prochain = datetime.fromtimestamp(t["prochain"]).strftime("%d/%m %H:%M") if t["prochain"] else "-"
                print(f"{t['id']:<28} {st:<9} {prochain:<12} {t['quand_texte'] or t.get('quand') or '-':<34} {t['moteur']}"
                      + (f"   ! {' ; '.join(t['problemes'])}" if t["problemes"] else ""))
        elif cmd == "appliquer":
            for f in appliquer() or ["nothing to change"]:
                print(f)
        elif cmd == "lancer":
            par = args[args.index("--par") + 1] if "--par" in args else "terminal"
            return lancer(args[0], par)
        elif cmd in ("pause", "reprendre"):
            mettre_en_pause(args[0], cmd == "pause")
            print("ok")
        elif cmd == "valides":   # approved drafts of a task, not published yet (for its sending script)
            print(json.dumps([b for b in brouillons_tous() if b["tache"] == args[0] and b["statut"] == "valide"],
                             ensure_ascii=False))
        elif cmd == "attente":   # drafts of a task still waiting (to review or approved), for its script
            print(json.dumps([b for b in brouillons_tous() if b["tache"] == args[0] and b["statut"] in ("a_valider", "valide")],
                             ensure_ascii=False))
        elif cmd == "rejeter":   # a script withdraws a draft that no longer has a purpose
            print(json.dumps(changer_brouillon(args[0], args[1], args[2], "rejeter"), ensure_ascii=False))
        elif cmd == "arretes":   # refs of the drafts marked "Stop conversation" (threads not to follow any more)
            print(json.dumps(sorted({b["ref"] for b in brouillons_tous() if b["tache"] == args[0] and b.get("arrete")
                                     and b.get("ref")}), ensure_ascii=False))
        elif cmd == "publie":
            lien = args[args.index("--lien") + 1] if "--lien" in args else ""
            print(json.dumps(marquer_publie(args[0], args[1], args[2], lien), ensure_ascii=False))
        elif cmd == "rattraper":
            print("\n".join(rattraper()) or "nothing to catch up")
        elif cmd == "inventaire":
            print(json.dumps(inventaire(), ensure_ascii=False, indent=1))
        elif cmd == "quand":
            q = quand(" ".join(args), 3)
            print(q["texte"], "|", q["normal"], "|", ", ".join(datetime.fromtimestamp(x).strftime("%a %d/%m %H:%M") for x in q["prochains"]))
        else:
            print(f"unknown command: {cmd}\n{__doc__}", file=sys.stderr)
            return 2
    except Refus as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
