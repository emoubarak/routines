#!/usr/bin/env python3
"""Recognise the usage limit of a CLI subscription (Claude Code, Antigravity) in its output and read the reset time.

    usage_limit.py FILE|-  [--code N]      # output of `claude -p` (json, stream-json or text); N = its exit code
    usage_limit.py --report FILE --code N  # also write {"claude_limit": ...} to $ROUTINES_RUN/report.json

Returns 0 and a JSON line if it is the limit, 1 otherwise.
JSON: {"label": "5-hour limit", "message": ..., "resume_at": epoch (reset + margin), "resume_iso": ...,
"time": "21:55" or "Nov 25, 00:05", "known": true if the reset time was read}.

Claude Code in `--output-format json` returns one line {"type": "result", "is_error": true, "api_error_status": 429,
"result": "You've hit your 5-hour limit ... resets 9:50pm (Europe/Paris)"} with a non-zero exit code. The exact time
(`resetsAt`, seconds) only exists in the `rate_limit_event` of `stream-json`: used when present, otherwise the text.
Time formats handled: "9:50pm (Europe/Paris)", "10am", "Nov 25", "Nov 25, 6pm (Europe/Paris)".

Rules: a time already more than an hour past means tomorrow; a date alone means midnight that day (time zone of the
message, the machine's otherwise). MARGE seconds are added after the reset. No readable time: retry in DEFAUT seconds.
Against false positives: only an erroneous answer (is_error, non-zero exit, or short text output) that STARTS with
the limit sentence counts; a text that merely quotes it does not.
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MARGIN = 300          # seconds after the announced reset
DEFAULT_WAIT = 3600        # seconds when the message gives no time
PAST = 900         # seconds when the time read is already past: never a relaunch every minute
FAR = 8 * 86400     # a weekly limit always lifts within 8 days: beyond that the time read is wrong
SHORT = 400          # a longer text output is not a limit message
MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}

HIT_RX = re.compile(r"^\s*(?:Error:\s*|claude -p:\s*|agy:\s*)*You(?:'|’)ve hit your ([^·\n\"]{0,40}?limit)\b(.*)$", re.S)
OUT_OF = re.compile(r"^\s*You(?:'|’)re out of (?:usage credits|extra usage)\b(.*)$", re.S)
AGY_QUOTA = re.compile(
    r"(?:RESOURCE_EXHAUSTED|quota\s+(?:exceeded|exhausted|limit|reached)|rate\s+limit\s+(?:exceeded|reached)|"
    r"too\s+many\s+requests|model\s+quota\s+(?:exhausted|reached)|usage\s+limit\s+reached)(.*)$",
    re.I | re.S,
)
RESETS = re.compile(r"resets\s+(?:at\s+|on\s+)?([^·(\n\"]+?)\s*(?:\(([^)\n]{1,40})\))?\s*(?:·|$|\n|\")")
TIME_RX = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?$", re.I)
DAY_RX = re.compile(r"^([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:,?\s*(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?)?$", re.I)
IN_RX = re.compile(r"^in\s+(?:(\d+)\s*h\w*)?\s*(?:(\d+)\s*m\w*)?$", re.I)


def _fuseau(name):
    """The named time zone, or the machine's own."""
    try:
        if name:
            return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError):
        pass
    return datetime.now().astimezone().tzinfo


def _h24(h, ampm):
    h = int(h) % 12
    return h + 12 if ampm.lower() == "p" else h


def read_when(when, tz=None, now_ts=None):
    """(reset epoch, read?) from the text after "resets"; (None, False) if unreadable."""
    z = _fuseau(tz)
    now = datetime.fromtimestamp(now_ts if now_ts is not None else time.time(), z)
    q = (when or "").strip().rstrip(".,")
    if q.lower().startswith("tomorrow"):
        q, extra_day = q[8:].strip(" ,").removeprefix("at ").strip(), 1
    else:
        extra_day = 0
    m = TIME_RX.match(q)
    if m:
        t = now.replace(hour=_h24(m[1], m[3]), minute=int(m[2] or 0), second=0, microsecond=0) + timedelta(days=extra_day)
        if not extra_day and t < now - timedelta(hours=1):
            t += timedelta(days=1)
        return t.timestamp(), True
    m = DAY_RX.match(q)
    if m and m[1].lower() in MONTHS:
        month, day = MONTHS[m[1].lower()], int(m[2])
        h, mn = (_h24(m[3], m[5]), int(m[4] or 0)) if m[3] else (0, 0)
        dates = []
        for year in (now.year - 1, now.year, now.year + 1):   # the closest to now (end of December, 29 February)
            try:
                dates.append(datetime(year, month, day, h, mn, tzinfo=z))
            except ValueError:
                pass
        if not dates:
            return None, False
        return min(dates, key=lambda t: abs((t - now).total_seconds())).timestamp(), True
    m = IN_RX.match(q)
    if m and (m[1] or m[2]):
        return now.timestamp() + int(m[1] or 0) * 3600 + int(m[2] or 0) * 60, True
    return None, False


def _textes(output, code):
    """(candidate text, is it an error?) and the epoch of a rejected rate_limit_event, from a `claude -p` output."""
    out, reset = [], None
    if isinstance(output, dict):
        objects, raw = [output], ""
    else:
        raw, objects = str(output or ""), []
        for l in raw.splitlines():
            l = l.strip()
            if l.startswith("{"):
                try:
                    o = json.loads(l)
                except ValueError:
                    continue
                if isinstance(o, dict):
                    objects.append(o)
    for o in objects:
        if o.get("event") == "result" and isinstance(o.get("result"), dict):
            o = o["result"]
        info = o.get("rate_limit_info") if o.get("type") == "rate_limit_event" else None
        if isinstance(info, dict) and info.get("status") == "rejected" and isinstance(info.get("resetsAt"), (int, float)):
            reset = float(info["resetsAt"])
        if o.get("type") == "result" or "is_error" in o:
            error = bool(o.get("is_error")) or bool(code) or o.get("api_error_status") == 429
            out.append((str(o.get("result") or ""), error))
            out += [(str(e), True) for e in o.get("errors") or [] if isinstance(e, str)]
        elif "status" in o and ("error" in o or "response" in o):
            error = o.get("status") != "SUCCESS" or bool(code)
            if o.get("error"):
                out.append((str(o.get("error")), True))
            if o.get("response") and error:
                out.append((str(o.get("response")), True))
    if not objects and raw.strip():
        # text output (--output-format text, a script log): short, or in error
        out.append((raw.strip(), bool(code) or len(raw.strip()) <= SHORT))
        out += [(l, bool(code)) for l in raw.strip().splitlines()[-3:] if l.strip() != raw.strip()]
    return out, reset


def detect(output, code=0, now_ts=None):
    """The usage limit in a CLI output (text, json lines or parsed dict); None if it is not one."""
    texts, reset = _textes(output, code)
    for text, error in texts:
        if not error or len(text) > SHORT:
            continue
        m = HIT_RX.match(text) or OUT_OF.match(text) or AGY_QUOTA.search(text)
        if not m:
            continue
        if m.re is HIT_RX:
            label = m[1].strip()
        elif m.re is OUT_OF:
            label = "usage credits"
        else:
            label = "Antigravity quota limit"
        rest_text = m[m.lastindex] if m.lastindex else ""
        known = reset is not None
        if not known:
            r = RESETS.search(rest_text)
            if r:
                reset, known = read_when(r[1], r[2], now_ts)
        now = now_ts if now_ts is not None else time.time()
        if known and (reset + MARGIN < now + 60 or reset > now + FAR):
            resume_ts = now + PAST   # past or implausible time: the limit still holds, look again in 15 min
        else:
            resume_ts = (reset + MARGIN) if known else now + DEFAULT_WAIT
        return {"label": label, "message": text.strip().splitlines()[0][:200], "resume_at": resume_ts,
                "resume_iso": datetime.fromtimestamp(resume_ts, _fuseau(None)).isoformat(timespec="minutes"),
                "time": time_text(resume_ts, now_ts), "known": known}
    return None


def time_text(ts, now_ts=None):
    """"21:55" on the same day (local time), otherwise "Nov 25, 00:05"."""
    z = _fuseau(None)
    t = datetime.fromtimestamp(ts, z)
    now = datetime.fromtimestamp(now_ts if now_ts is not None else time.time(), z)
    if t.date() == now.date():
        return t.strftime("%H:%M")
    return f"{t.strftime('%b')} {t.day}, {t.strftime('%H:%M')}"


def write_report(lim, folder=None):
    """Add {"claude_limit": {...}} to the run's report.json ($ROUTINES_RUN): the run is then "waiting for the
    limit" instead of failed, and the task is started again at `resume_at`."""
    folder = folder or os.environ.get("ROUTINES_RUN") or os.environ.get("ROUTINES_PASSAGE")
    if not folder or not lim:
        return False
    p = os.path.join(folder, "report.json")
    try:
        with open(p) as f:
            d = json.load(f)
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    d["claude_limit"] = {k: lim[k] for k in ("label", "message", "resume_at", "time", "known")}
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, p)
    return True


def main(argv):
    import argparse
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("file", nargs="?", default="-", help="output of claude -p ('-': standard input)")
    a.add_argument("--code", type=int, default=0, help="exit code of claude -p")
    a.add_argument("--report", "--bilan", action="store_true", help="also write the limit to $ROUTINES_RUN/report.json")
    o = a.parse_args(argv)
    try:
        text = sys.stdin.read() if o.file == "-" else open(o.file, errors="replace").read()
    except OSError as e:
        print(f"usage_limit: {e}", file=sys.stderr)
        return 2
    lim = detect(text[-20000:], o.code)
    if not lim:
        return 1
    if o.report:
        write_report(lim)
    print(json.dumps(lim, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
