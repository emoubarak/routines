"""A throwaway environment for the tests: its own HOME, data, units, a fake systemctl and systemd-run, the engine
entries of examples/engines.toml, and no local model server. Nothing of the machine is read or touched."""
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="routines-tests-"))


def set_up() -> Path:
    for key in [k for k in os.environ if k.startswith(("ROUTINES_", "XDG_CONFIG"))]:
        del os.environ[key]
    os.environ.pop("HOST", None)
    os.environ.pop("PORT", None)
    (TMP / "home").mkdir(exist_ok=True)
    os.environ["HOME"] = str(TMP / "home")
    os.environ["ROUTINES_CONFIG"] = str(ROOT / "examples" / "engines.toml")
    for key, sub in (("ROUTINES_TASKS", "taches"), ("ROUTINES_DATA", "donnees"), ("ROUTINES_UNITS", "unites"),
                     ("ROUTINES_SETTINGS", "settings.json")):
        os.environ[key] = str(TMP / sub)
    (TMP / "taches").mkdir(exist_ok=True)
    systemctl = TMP / "systemctl"
    systemctl.write_text(f"#!/bin/sh\necho \"$@\" >> {TMP}/appels\ncase \"$*\" in *is-enabled*) echo disabled;; "
                         "*list-timers*) echo '[]';; esac\nexit 0\n")
    run = TMP / "systemd-run"
    run.write_text(f"#!/bin/sh\necho \"$@\" >> {TMP}/appels-run\nexit 0\n")
    for f in (systemctl, run):
        f.chmod(0o755)
    os.environ["ROUTINES_SYSTEMCTL"] = str(systemctl)
    os.environ["ROUTINES_SYSTEMD_RUN"] = str(run)
    os.environ["ROUTINES_BROWSER_AGENTS"] = str(TMP / "no-agents")
    os.environ["ROUTINES_PROJECTS"] = str(TMP / "projects")
    os.environ["ROUTINES_TELEGRAM_ENV"] = str(TMP / "no-telegram.env")
    os.environ["ROUTINES_LOCAL_URL"] = "http://127.0.0.1:9"
    return TMP


def clean_up():
    shutil.rmtree(TMP, ignore_errors=True)
