"""Optional: when a task fails for good, open a terminal where a coding agent fixes it.

Off unless ROUTINES_REPAIR_COMMAND is set. The command gets three more arguments (working folder, instructions, title)
and prints the id of the terminal it opened on its last line.

    ROUTINES_REPAIR_COMMAND  command that opens the terminal
    ROUTINES_REPAIR_ENV      KEY=value pairs added to its environment, comma separated
    ROUTINES_REPAIR_ALIVE    command that succeeds while terminal {id} is open (one terminal per task)
    ROUTINES_REPAIR_URL      address of terminal {id}, put in the failure message
    ROUTINES_REPAIR_NAME     name of the agent, default "a coding agent"
    ROUTINES_REPAIR_PROMPT   file with your own instructions ({name} {id} {engine_key} {run_dir} {sheet} {engine}
                             {summary}; the earlier {nom} {moteur} {passage} {fiche} {resume} also work)
"""
from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

from . import config

PROMPT = """The routine "{name}" (`{id}`, engine {engine_key}) failed and has no automatic retry left. Fix it.
Run: {run_dir} (run.json, journal.txt, result.md if any). Task sheet: {sheet}. Engine: {engine}.
Failure summary: {summary}

1. Read the log and find the measured cause, not a guess.
2. Fix it at the source, in the right repository, following its instructions (tests, commit, push).
3. Prove the fix: `{engine}/routines run {id} --by reparation`, then read the run.json of that run.
4. Publish and send nothing. A password, captcha, 2FA, payment or a decision that belongs to the user: stop and say so
   in one line with the exact command.
Short report: cause, fix, proof."""


def is_active() -> bool:
    return bool(os.environ.get("ROUTINES_REPAIR_COMMAND"))


def name() -> str:
    return os.environ.get("ROUTINES_REPAIR_NAME", "a coding agent")


def url(tid: str) -> str:
    return os.environ.get("ROUTINES_REPAIR_URL", "").replace("{id}", tid)


def terminal_open(tid: str) -> bool:
    cmd = os.environ.get("ROUTINES_REPAIR_ALIVE", "")
    if not cmd:
        return False
    try:
        return subprocess.run([x.replace("{id}", tid) for x in shlex.split(cmd)], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def instructions(**fields) -> str:
    model = PROMPT
    custom = os.environ.get("ROUTINES_REPAIR_PROMPT", "")
    if custom and Path(custom).is_file():
        model = Path(custom).read_text()
    earlier = {"name": "nom", "engine_key": "moteur", "run_dir": "passage", "sheet": "fiche", "summary": "resume"}
    for k, v in fields.items():
        for placeholder in (k, earlier.get(k)):
            if placeholder:
                model = model.replace("{%s}" % placeholder, str(v))
    return model


def open_terminal(folder: Path, text: str, title: str) -> tuple[str, str]:
    """(terminal id, error output)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ROUTINES_", "INVOCATION_ID", "JOURNAL_STREAM"))}
    env.update(config.pairs("ROUTINES_REPAIR_ENV"))
    try:
        p = subprocess.run([*shlex.split(os.environ["ROUTINES_REPAIR_COMMAND"]), str(folder), text, title],
                           capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "", str(exc)
    tid = p.stdout.strip().splitlines()[-1] if p.returncode == 0 and p.stdout.strip() else ""
    return tid, (p.stderr or p.stdout).strip()[-200:]
