#!/usr/bin/env python3
"""Recognise the usage limit of a CLI subscription (Claude Code, Antigravity) in its output and read the reset time.

    usage_limit.py FILE|-  [--code N]      # output of `claude -p` (json, stream-json or text); N = its exit code
    usage_limit.py --bilan FILE --code N   # also write {"limite_claude": ...} to $ROUTINES_PASSAGE/bilan.json

Returns 0 and a JSON line if it is the limit, 1 otherwise.
JSON: {"libelle": "5-hour limit", "message": ..., "reprise": epoch (reset + margin), "reprise_iso": ...,
"heure": "21:55" or "Nov 25, 00:05", "connue": true if the reset time was read}.

Claude Code in `--output-format json` returns one line {"type": "result", "is_error": true, "api_error_status": 429,
"result": "You've hit your 5-hour limit ... resets 9:50pm (Europe/Paris)"} with a non-zero exit code. The exact time
(`resetsAt`, seconds) only exists in the `rate_limit_event` of `stream-json`: used when present, otherwise the text.
Time formats handled: "9:50pm (Europe/Paris)", "10am", "Nov 25", "Nov 25, 6pm (Europe/Paris)".

Rules: a time already more than an hour past means tomorrow; a date alone means midnight that day (time zone of the
message, the machine's otherwise). MARGE seconds are added after the reset. No readable time: retry in DEFAUT seconds.
Against false positives: only an erroneous answer (is_error, non-zero exit, or short text output) that STARTS with
the limit sentence counts; a text that merely quotes it does not.
"""
import json, os, re, sys, time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MARGE = 300          # seconds after the announced reset
DEFAUT = 3600        # seconds when the message gives no time
PASSEE = 900         # seconds when the time read is already past: never a relaunch every minute
LOIN = 8 * 86400     # a weekly limit always lifts within 8 days: beyond that the time read is wrong
COURT = 400          # a longer text output is not a limit message
MOIS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}

DEBUT = re.compile(r"^\s*(?:Error:\s*|claude -p:\s*|agy:\s*)*You(?:'|’)ve hit your ([^·\n\"]{0,40}?limit)\b(.*)$", re.S)
OUT_OF = re.compile(r"^\s*You(?:'|’)re out of (?:usage credits|extra usage)\b(.*)$", re.S)
AGY_QUOTA = re.compile(
    r"(?:RESOURCE_EXHAUSTED|quota\s+(?:exceeded|exhausted|limit|reached)|rate\s+limit\s+(?:exceeded|reached)|"
    r"too\s+many\s+requests|model\s+quota\s+(?:exhausted|reached)|usage\s+limit\s+reached)(.*)$",
    re.I | re.S,
)
RESETS = re.compile(r"resets\s+(?:at\s+|on\s+)?([^·(\n\"]+?)\s*(?:\(([^)\n]{1,40})\))?\s*(?:·|$|\n|\")")
HEURE = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?$", re.I)
JOUR = re.compile(r"^([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:,?\s*(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?)?$", re.I)
DANS = re.compile(r"^in\s+(?:(\d+)\s*h\w*)?\s*(?:(\d+)\s*m\w*)?$", re.I)


def _fuseau(nom):
    """The named time zone, or the machine's own."""
    try:
        if nom:
            return ZoneInfo(nom.strip())
    except (ZoneInfoNotFoundError, ValueError):
        pass
    return datetime.now().astimezone().tzinfo


def _h24(h, ampm):
    h = int(h) % 12
    return h + 12 if ampm.lower() == "p" else h


def lire_quand(quand, tz=None, maintenant=None):
    """(reset epoch, read?) from the text after "resets"; (None, False) if unreadable."""
    z = _fuseau(tz)
    now = datetime.fromtimestamp(maintenant if maintenant is not None else time.time(), z)
    q = (quand or "").strip().rstrip(".,")
    if q.lower().startswith("tomorrow"):
        q, plus = q[8:].strip(" ,").removeprefix("at ").strip(), 1
    else:
        plus = 0
    m = HEURE.match(q)
    if m:
        t = now.replace(hour=_h24(m[1], m[3]), minute=int(m[2] or 0), second=0, microsecond=0) + timedelta(days=plus)
        if not plus and t < now - timedelta(hours=1):
            t += timedelta(days=1)
        return t.timestamp(), True
    m = JOUR.match(q)
    if m and m[1].lower() in MOIS:
        mois, jour = MOIS[m[1].lower()], int(m[2])
        h, mn = (_h24(m[3], m[5]), int(m[4] or 0)) if m[3] else (0, 0)
        dates = []
        for an in (now.year - 1, now.year, now.year + 1):   # the closest to now (end of December, 29 February)
            try:
                dates.append(datetime(an, mois, jour, h, mn, tzinfo=z))
            except ValueError:
                pass
        if not dates:
            return None, False
        return min(dates, key=lambda t: abs((t - now).total_seconds())).timestamp(), True
    m = DANS.match(q)
    if m and (m[1] or m[2]):
        return now.timestamp() + int(m[1] or 0) * 3600 + int(m[2] or 0) * 60, True
    return None, False


def _textes(sortie, code):
    """(candidate text, is it an error?) and the epoch of a rejected rate_limit_event, from a `claude -p` output."""
    out, reset = [], None
    if isinstance(sortie, dict):
        objets, brut = [sortie], ""
    else:
        brut, objets = str(sortie or ""), []
        for l in brut.splitlines():
            l = l.strip()
            if l.startswith("{"):
                try:
                    o = json.loads(l)
                except ValueError:
                    continue
                if isinstance(o, dict):
                    objets.append(o)
    for o in objets:
        if o.get("event") == "result" and isinstance(o.get("result"), dict):
            o = o["result"]
        info = o.get("rate_limit_info") if o.get("type") == "rate_limit_event" else None
        if isinstance(info, dict) and info.get("status") == "rejected" and isinstance(info.get("resetsAt"), (int, float)):
            reset = float(info["resetsAt"])
        if o.get("type") == "result" or "is_error" in o:
            erreur = bool(o.get("is_error")) or bool(code) or o.get("api_error_status") == 429
            out.append((str(o.get("result") or ""), erreur))
            out += [(str(e), True) for e in o.get("errors") or [] if isinstance(e, str)]
        elif "status" in o and ("error" in o or "response" in o):
            erreur = o.get("status") != "SUCCESS" or bool(code)
            if o.get("error"):
                out.append((str(o.get("error")), True))
            if o.get("response") and erreur:
                out.append((str(o.get("response")), True))
    if not objets and brut.strip():
        # text output (--output-format text, a script log): short, or in error
        out.append((brut.strip(), bool(code) or len(brut.strip()) <= COURT))
        out += [(l, bool(code)) for l in brut.strip().splitlines()[-3:] if l.strip() != brut.strip()]
    return out, reset


def detecter(sortie, code=0, maintenant=None):
    """The usage limit in a CLI output (text, json lines or parsed dict); None if it is not one."""
    textes, reset = _textes(sortie, code)
    for texte, erreur in textes:
        if not erreur or len(texte) > COURT:
            continue
        m = DEBUT.match(texte) or OUT_OF.match(texte) or AGY_QUOTA.search(texte)
        if not m:
            continue
        if m.re is DEBUT:
            libelle = m[1].strip()
        elif m.re is OUT_OF:
            libelle = "usage credits"
        else:
            libelle = "Antigravity quota limit"
        suite = m[m.lastindex] if m.lastindex else ""
        connue = reset is not None
        if not connue:
            r = RESETS.search(suite)
            if r:
                reset, connue = lire_quand(r[1], r[2], maintenant)
        now = maintenant if maintenant is not None else time.time()
        if connue and (reset + MARGE < now + 60 or reset > now + LOIN):
            reprise = now + PASSEE   # past or implausible time: the limit still holds, look again in 15 min
        else:
            reprise = (reset + MARGE) if connue else now + DEFAUT
        return {"libelle": libelle, "message": texte.strip().splitlines()[0][:200], "reprise": reprise,
                "reprise_iso": datetime.fromtimestamp(reprise, _fuseau(None)).isoformat(timespec="minutes"),
                "heure": heure(reprise, maintenant), "connue": connue}
    return None


def heure(ts, maintenant=None):
    """"21:55" on the same day (local time), otherwise "Nov 25, 00:05"."""
    z = _fuseau(None)
    t = datetime.fromtimestamp(ts, z)
    now = datetime.fromtimestamp(maintenant if maintenant is not None else time.time(), z)
    if t.date() == now.date():
        return t.strftime("%H:%M")
    return f"{t.strftime('%b')} {t.day}, {t.strftime('%H:%M')}"


def ecrire_bilan(lim, dossier=None):
    """Add {"limite_claude": {...}} to the run's bilan.json ($ROUTINES_PASSAGE): the run is then "waiting for the
    limit" instead of failed, and the task is started again at `reprise`."""
    dossier = dossier or os.environ.get("ROUTINES_PASSAGE")
    if not dossier or not lim:
        return False
    p = os.path.join(dossier, "bilan.json")
    try:
        with open(p) as f:
            d = json.load(f)
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    d["limite_claude"] = {k: lim[k] for k in ("libelle", "message", "reprise", "heure", "connue")}
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, p)
    return True


def main(argv):
    import argparse
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("fichier", nargs="?", default="-", help="output of claude -p ('-': standard input)")
    a.add_argument("--code", type=int, default=0, help="exit code of claude -p")
    a.add_argument("--bilan", action="store_true", help="also write the limit to $ROUTINES_PASSAGE/bilan.json")
    o = a.parse_args(argv)
    try:
        texte = sys.stdin.read() if o.fichier == "-" else open(o.fichier, errors="replace").read()
    except OSError as e:
        print(f"usage_limit: {e}", file=sys.stderr)
        return 2
    lim = detecter(texte[-20000:], o.code)
    if not lim:
        return 1
    if o.bilan:
        ecrire_bilan(lim)
    print(json.dumps(lim, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
