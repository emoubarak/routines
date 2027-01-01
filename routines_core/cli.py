"""The command line. Common verbs adapted from the saddlery template of standalone tools."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

NAME = "routines"
ROOT = Path(__file__).resolve().parent.parent
MARK = "# written by `" + NAME + " install`, sha256="
TEMPLATE = """# routines configuration. Every key is optional; docs/engines.md describes the engine entries.
# tasks = "~/routines-tasks"            # one TOML sheet per task (default: the tasks/ folder of the repository)
# host = "127.0.0.1"
# port = 8410
# telegram_env = "~/.config/routines/telegram.env"
# reading_engine = "my-engine"          # reads the sentence of a new task (needs an answer without tools)
# default_engine = "my-engine"          # engine of a new task whose sentence names none
#
# No engine is configured until you add one:
# [engines.my-engine]
# label = "My agent"
# command = ["my-agent", "run"]         # the instructions go to stdin
"""


def _core():
    from . import core
    return core


def _print_json(value) -> None:
    print(json.dumps(value, ensure_ascii=False))


# ---- common verbs ---------------------------------------------------------------------------------------------------

def unit_folder() -> Path:
    return _core().UNITS_DIR


def server_units() -> dict[str, str]:
    """File name -> text, stamped with its own digest so that an edit by the owner is noticed."""
    text = f"[Unit]\nDescription={NAME}\n\n[Service]\nType=simple\n"
    for variable in ("ROUTINES_HOME", "ROUTINES_CONFIG"):
        if os.environ.get(variable):
            text += f'Environment="{variable}={os.path.abspath(os.environ[variable])}"\n'
    text += f'ExecStart="{ROOT / NAME}" serve\nRestart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n'
    return {f"{NAME}.service": MARK + hashlib.sha256(text.encode()).hexdigest() + "\n" + text}


def untouched(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with open(path, encoding="utf-8") as f:
        first, rest = f.readline(), f.read()
    return first.startswith(MARK) and first.strip()[len(MARK):] == hashlib.sha256(rest.encode()).hexdigest()


def systemctl(*arguments):
    """`systemctl --user`, or None without a systemctl or a user manager."""
    program = _core().SYSTEMCTL
    if not shutil.which(program):
        return None
    done = subprocess.run([program, "--user", *arguments], capture_output=True, text=True, timeout=60)
    return None if "Failed to connect to" in done.stderr else done


def install(enable: bool) -> int:
    from . import config
    path = config.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        print(f"config kept: {path}")
    else:
        try:
            with open(path, "x", encoding="utf-8") as f:
                f.write(TEMPLATE)
            print(f"config written: {path}")
        except FileExistsError:
            print(f"config kept: {path}")
    for name, text in server_units().items():
        target = unit_folder() / name
        if os.path.lexists(target) and not untouched(target):
            print(f"unit kept (edited or not written by {NAME}): {target}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        print(f"unit written: {target}")
    if systemctl("daemon-reload") is None:
        print("No systemd user manager here: nothing was scheduled.")
        return 1 if enable else 0
    if not enable:
        print(f"Not enabled. To start the page: {NAME} install --enable; to schedule the tasks: {NAME} apply")
        return 0
    done = systemctl("enable", "--now", f"{NAME}.service")
    if done is None or done.returncode != 0:
        print(f"enable failed: {done.stderr.strip() if done else 'no answer'}", file=sys.stderr)
        return 1
    for line in _core().apply():
        print(line)
    return 0


def task_units() -> list[Path]:
    core = _core()
    return [p for p in sorted(core.UNITS_DIR.glob(f"{core.PREFIX}*"))
            if p.suffix in (".service", ".timer") and not p.is_symlink() and any(m in p.read_text() for m in core.MARKERS)]


def uninstall(purge: bool) -> int:
    from . import config
    ours = [unit_folder() / n for n in server_units() if untouched(unit_folder() / n)] + task_units()
    stop = [p.name for p in ours if p.suffix == ".timer" or p.name == f"{NAME}.service"]
    if stop:
        systemctl("disable", "--now", *stop)
    for p in ours:
        p.unlink(missing_ok=True)
        print(f"unit removed: {p.name}")
    if ours:
        systemctl("daemon-reload")
    path = config.config_path()
    if purge and path.exists():
        path.unlink()
        print(f"config removed: {path}")
    elif path.exists():
        print(f"config kept: {path} (--purge removes it)")
    return 0


def checks() -> list[tuple[str, str, str]]:
    from . import config, engines, migrate
    core = _core()
    version = sys.version_info
    out = [("ok" if version >= (3, 11) else "failure", "python", f"{version.major}.{version.minor}")]
    out.append(("ok", "config", ", ".join(config.FILES) or "defaults (no file)"))
    out += [("warning", "config link", f"{link} points nowhere") for link in config.DANGLING]
    if migrate.needed(core.DATA):
        out.append(("failure", "data", f"{core.DATA} is in the earlier format: run `{NAME} migrate --apply`"))
    else:
        try:
            core.read_state()
            out.append(("ok", "data", str(core.DATA)))
        except core.Refused as exc:
            out.append(("failure", "data", str(exc)))
    sheets = core.sheets()
    bad = {t["id"]: core.check_sheet(t) for t in sheets}
    bad = {k: v for k, v in bad.items() if v}
    out.append(("warning" if bad or not sheets else "ok", "tasks",
                f"{len(sheets)} sheet(s) in {core.TASKS}" + "".join(f"; {k}: {', '.join(v)}" for k, v in bad.items())))
    if not engines.configured():
        out.append(("warning", "engines", "none configured: only script and browsie tasks run"))
    else:
        missing = sorted({e["command"][0] for e in engines.entries().values()
                          if e.get("command") and not shutil.which(engines._program(e["command"][0]))})
        out.append(("warning" if missing else "ok", "engines",
                    f"not found: {', '.join(missing)}" if missing else ", ".join(engines.entries())))
    out.append(("ok" if shutil.which("systemd-analyze") else "failure", "systemd-analyze",
                shutil.which("systemd-analyze") or "not found"))
    out.append(("ok" if systemctl("show-environment") else "warning", "systemd user manager",
                "answers" if systemctl("show-environment") else "not available: nothing is scheduled"))
    return out


def doctor(as_json: bool) -> int:
    try:
        results = checks()
    except Exception as error:  # a crashing check is a failure, never a traceback
        results = [("failure", "checks", f"{type(error).__name__}: {error}")]
    if as_json:
        _print_json([{"status": s, "name": n, "detail": d} for s, n, d in results])
    else:
        for status, name, detail in results:
            print(f"[{status}] {name}: {detail}")
    return 1 if any(s == "failure" for s, _, _ in results) else 0


def status(as_json: bool) -> int:
    from . import config
    core = _core()
    names = [f"{NAME}.service"] + [p.name for p in task_units() if p.suffix == ".timer"]
    rows = []
    for unit in names:
        active, enabled = systemctl("is-active", unit), systemctl("is-enabled", unit)
        rows.append({"unit": unit, "enabled": enabled.stdout.strip() if enabled else "unknown",
                     "active": active.stdout.strip() if active else "unknown"})
    data = {"tool": NAME, "config": str(config.config_path()), "units": rows, "data": str(core.DATA)}
    if as_json:
        _print_json(data)
    else:
        print(f"config: {data['config']}")
        for row in rows:
            print(f"{row['unit']}: {row['enabled']}, {row['active']}")
    return 0


# ---- the tool itself ------------------------------------------------------------------------------------------------

def list_tasks(as_json: bool) -> None:
    core = _core()
    views = core.task_views()
    if as_json:
        _print_json(views)
        return
    for t in views:
        state = "paused" if t["paused"] else "inactive" if not t["active"] else "asleep" if t.get("asleep") else "active"
        upcoming = datetime.fromtimestamp(t["next"]).strftime("%d/%m %H:%M") if t["next"] else "-"
        print(f"{t['id']:<28} {state:<9} {upcoming:<12} {t['when_text'] or t.get('when') or '-':<34} {t['engine']}"
              + (f"   ! {' ; '.join(t['problems'])}" if t["problems"] else ""))


def drafts_of(task: str | None, statuses: tuple[str, ...]) -> list[dict]:
    return [b for b in _core().all_drafts() if (not task or b["task"] == task) and b["status"] in statuses]


def stopped_refs(task: str) -> list[str]:
    """Refs of the drafts marked "Stop conversation" (threads not to follow any more)."""
    return sorted({b["ref"] for b in _core().all_drafts() if b["task"] == task and b.get("stopped") and b.get("ref")})


STATUS_WORDS = {"approved": ("valide",), "open": ("a_valider", "valide"), "all": ("a_valider", "valide", "rejete", "publie")}
HUB_STATUS = {"a_valider": "pending", "valide": "approved", "rejete": "rejected", "publie": "published"}


def hub_draft(b: dict) -> dict:
    """A draft as the drafts hub contract gives it (README, "Works with")."""
    changed = b.get("changed")
    return {"task": b["task"], "run": b["run"], "id": b["id"], "ref": b.get("ref", ""), "status": HUB_STATUS[b["status"]],
            "title": b.get("title", ""), "context": b.get("context", ""), "text": b.get("text", ""),
            "proposed_text": b.get("proposed", b.get("text", "")), "kind": b.get("kind", ""),
            "platform": b.get("platform", ""), "link": b.get("link", ""),
            "changed_at": datetime.fromtimestamp(changed).astimezone().isoformat(timespec="seconds") if changed else None}


def drafts_verb(a) -> int:
    core = _core()
    if a.what == "list":
        found = [hub_draft(b) for b in drafts_of(a.task, STATUS_WORDS[a.state])]
        if a.json:
            _print_json(found)
        else:
            for b in found:
                print(f"{b['task']}/{b['run']}/{b['id']}  {b['status']:<9} {b['title'] or b['text'][:60]}")
    elif a.what == "stopped":
        _print_json(stopped_refs(a.task))
    else:
        if a.what == "publish":
            core.mark_published(a.task, a.run, a.draft, a.url)
        elif a.what == "reject":
            core.change_draft(a.task, a.run, a.draft, "reject")
        elif a.what == "liked":
            core.mark_liked(a.task, a.run, a.draft)
        _print_json(next(hub_draft(b) for b in core.all_drafts() if (b["task"], b["run"], b["id"]) == (a.task, a.run, a.draft)))
    return 0


APPROVAL_STATUS = {"a_valider": "pending", "valide": "approved", "publie": "approved", "rejete": "rejected"}


def approval_items() -> list[dict]:
    return [{"id": f"{b['task']}/{b['run']}/{b['id']}", "title": b["title"] or b.get("task_name", ""), "body": b["text"],
             "status": APPROVAL_STATUS[b["status"]],
             "created": datetime.fromtimestamp(b["date"]).astimezone().isoformat(timespec="seconds") if b["date"] else None,
             "expires": None} for b in _core().all_drafts()]


def approvals_verb(a) -> int:
    core = _core()
    if a.what == "list":
        items = approval_items()
        if a.json:
            _print_json(items)
        else:
            for x in items:
                print(f"{x['id']}  {x['status']:<9} {x['title']}")
        return 0
    item = next((x for x in approval_items() if x["id"] == a.id), None)
    if not item or item["status"] != "pending":
        print(f"not pending: {a.id}", file=sys.stderr)
        return 1
    core.change_draft(*a.id.split("/"), a.decision)
    print(f"{a.id}: {a.decision}")
    return 0


# the verbs of before, with the JSON of before: scripts written for them keep working
def earlier_verb(cmd: str, args: list[str]) -> int:
    from . import compat
    core = _core()
    if cmd == "liste":
        list_tasks(False)
    elif cmd == "appliquer":
        print("\n".join(core.apply()) or "nothing to change")
    elif cmd == "lancer":
        return core.launch(args[0], args[args.index("--par") + 1] if "--par" in args else "terminal")
    elif cmd == "reprendre":
        core.set_paused(args[0], False)
        print("ok")
    elif cmd in ("valides", "attente"):
        found = drafts_of(args[0], STATUS_WORDS["approved" if cmd == "valides" else "open"])
        _print_json([compat.old_draft(b) for b in found])
    elif cmd == "rejeter":
        _print_json(compat.old_draft(core.change_draft(args[0], args[1], args[2], "reject")))
    elif cmd == "aime":
        _print_json(compat.old_draft(core.mark_liked(args[0], args[1], args[2])))
    elif cmd == "arretes":
        _print_json(stopped_refs(args[0]))
    elif cmd == "publie":
        link = args[args.index("--lien") + 1] if "--lien" in args else ""
        _print_json(compat.old_draft(core.mark_published(args[0], args[1], args[2], link)))
    elif cmd == "rattraper":
        print("\n".join(core.catch_up()) or "nothing to catch up")
    elif cmd == "inventaire":
        print(json.dumps(compat.old_inventory(core.inventory()), ensure_ascii=False, indent=1))
    elif cmd == "quand":
        show_when(" ".join(args))
    return 0


EARLIER = ("liste", "appliquer", "lancer", "reprendre", "valides", "attente", "rejeter", "aime", "arretes", "publie",
           "rattraper", "inventaire", "quand")


def show_when(expression: str) -> None:
    q = _core().when(expression, 3)
    print(q["text"], "|", q["normal"], "|",
          ", ".join(datetime.fromtimestamp(x).strftime("%a %d/%m %H:%M") for x in q["next_runs"]))


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog=NAME, description="Scheduled tasks run by systemd user timers, and the drafts "
                                 "that wait for your approval.")
    sub = ap.add_subparsers(dest="command", required=True, metavar="verb")

    def verb(name, help_, *arguments):
        p = sub.add_parser(name, help=help_)
        for flags, options in arguments:
            p.add_argument(*flags, **options)
        return p

    flag = lambda *f, **o: (f, o)  # noqa: E731
    as_json = flag("--json", action="store_true")
    task = flag("task")
    verb("install", "write the config (never over yours) and the page's systemd user unit",
         flag("--enable", action="store_true", help="also start the page and schedule the tasks"))
    verb("uninstall", "disable and remove the units written by routines",
         flag("--purge", action="store_true", help="also delete the config file"))
    verb("doctor", "check the installation; exit 1 only on a failure", as_json)
    verb("config", "the effective configuration (secret names only)",
         flag("--path", action="store_true", help="print the file's path only"))
    verb("status", "config file and units", as_json)
    verb("serve", "run the web page")
    verb("list", "the task sheets and their state", as_json)
    verb("apply", "bring the timers in line with the sheets and pauses",
         flag("--dry-run", action="store_true", help="print the unit diff, change nothing"))
    verb("run", "run a task now, in this terminal", task, flag("--by", default="terminal"))
    verb("pause", "stop scheduling a task", task)
    verb("resume", "schedule it again", task)
    verb("catch-up", "start interrupted runs again (the page does it at startup)")
    verb("inventory", "everything scheduled on this machine, as JSON (read only)")
    verb("when", "check an OnCalendar expression and say it in English", flag("expression", nargs="+"))
    d = sub.add_parser("drafts", help="the drafts, for your scripts (JSON)")
    what = d.add_subparsers(dest="what", required=True)
    p = what.add_parser("list", help="newest first")
    p.add_argument("--task")
    p.add_argument("--state", choices=tuple(STATUS_WORDS), default="all",
                   help="approved and not published; open: waiting for review or approved; all")
    p.add_argument("--json", action="store_true")
    what.add_parser("stopped", help="refs of conversations you stopped").add_argument("task")
    for name, help_ in (("publish", "mark an approved draft as published"), ("reject", "withdraw a draft"),
                        ("liked", "the like of an approved draft was sent")):
        p = what.add_parser(name, help=help_)
        p.add_argument("task")
        p.add_argument("run")
        p.add_argument("draft", help="draft number in the run")
        if name == "publish":
            p.add_argument("--url", "--link", default="", help="address of what was published")
    t = sub.add_parser("tasks", help="tasks, for your scripts")
    what = t.add_subparsers(dest="what", required=True)
    what.add_parser("paused", help="ids of the tasks you paused").add_argument("--json", action="store_true")
    ap_ = sub.add_parser("approvals", help="pending approvals (the drafts), for an approval inbox")
    what = ap_.add_subparsers(dest="what", required=True)
    what.add_parser("list", help="every item").add_argument("--json", action="store_true")
    p = what.add_parser("decide", help="approve or reject a pending item")
    p.add_argument("id", help="task/run/draft")
    p.add_argument("decision", choices=("approve", "reject"))
    verb("migrate", "rename data and task sheets written in the earlier format (dry run by default)",
         flag("--apply", action="store_true", help="do it, after a backup"),
         flag("--restore", metavar="BACKUP", help="put back the files of a backup"),
         flag("--keep-current", action="store_true",
              help="with --restore: keep the drafts and pauses changed since, written in the earlier format"),
         flag("--sheets-only", action="store_true"), flag("--data-only", action="store_true"))
    verb("ask", "one answer of an engine, no tools; the prompt on stdin", flag("engine"))
    return ap


def main(argv: list[str]) -> int:
    from .config import ConfigError
    try:
        core = _core()
    except ConfigError as exc:
        print(f"{NAME}: {exc}", file=sys.stderr)
        return 2
    try:
        if argv[:1] and argv[0] in EARLIER:
            if len(argv) == 1 and argv[0] in ("lancer", "reprendre", "valides", "attente", "arretes", "quand"):
                print(f"usage: {NAME} {argv[0]} <argument>", file=sys.stderr)
                return 2
            return earlier_verb(argv[0], argv[1:])
        if argv == ["aide"]:
            argv = ["--help"]
        a = parser().parse_args(argv)
        return dispatch(a)
    except core.Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1


def dispatch(a) -> int:
    from . import config
    core = _core()
    c = a.command
    if c == "install":
        return install(a.enable)
    if c == "uninstall":
        return uninstall(a.purge)
    if c == "doctor":
        return doctor(a.json)
    if c == "status":
        return status(a.json)
    if c == "config":
        print(config.config_path() if a.path else json.dumps(config.effective(), indent=2, ensure_ascii=False))
    elif c == "serve":
        from . import server
        server.main()
    elif c == "list":
        list_tasks(a.json)
    elif c == "apply":
        print("\n".join(core.apply(a.dry_run)) or "nothing to change")
    elif c == "run":
        return core.launch(a.task, a.by)
    elif c in ("pause", "resume"):
        core.set_paused(a.task, c == "pause")
        print("ok")
    elif c == "tasks":
        ids = sorted(core.read_state()["pauses"])
        if a.json:
            _print_json(ids)
        else:
            print("\n".join(ids))
    elif c == "catch-up":
        print("\n".join(core.catch_up()) or "nothing to catch up")
    elif c == "inventory":
        print(json.dumps(core.inventory(), ensure_ascii=False, indent=1))
    elif c == "when":
        show_when(" ".join(a.expression))
    elif c == "drafts":
        return drafts_verb(a)
    elif c == "approvals":
        return approvals_verb(a)
    elif c == "migrate":
        from . import migrate
        return migrate.command(a)
    elif c == "ask":
        from . import engines
        try:
            print(engines.answer(a.engine, "", sys.stdin.read(), 3600)[0])
        except engines.EngineError as exc:
            print(f"{NAME}: {exc}", file=sys.stderr)
            return 1
    return 0
