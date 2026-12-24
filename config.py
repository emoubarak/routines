"""Settings of one installation (the "instance"), kept outside the engine.

The file is ~/.config/routines/instance.env (another path: ROUTINES_CONFIG; /dev/null: none). It holds KEY=value lines,
usually the ROUTINES_* variables listed in the README. A variable already set in the environment wins. A value that
starts with ~ is expanded, as are $HOME and ${HOME}. Because the file is read by the code itself, timers, the server,
the command line and other programs that import routines.py all see the same settings.
"""
from __future__ import annotations

import os
from pathlib import Path


def charger() -> None:
    f = Path(os.environ.get("ROUTINES_CONFIG") or Path.home() / ".config/routines/instance.env")
    try:
        lignes = f.read_text().splitlines() if f.is_file() else []
    except OSError:
        return
    for l in lignes:
        l = l.strip()
        if not l or l.startswith("#") or "=" not in l:
            continue
        k, v = l.removeprefix("export ").split("=", 1)
        v = v.strip()
        if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        v = v.replace("${HOME}", str(Path.home())).replace("$HOME", str(Path.home()))
        os.environ.setdefault(k.strip(), os.path.expanduser(v) if v.startswith("~") else v)


def liste(nom: str) -> list[str]:
    """A comma separated setting."""
    return [x.strip() for x in os.environ.get(nom, "").split(",") if x.strip()]


def paires(nom: str) -> dict[str, str]:
    """A comma separated "key=value" setting."""
    return dict(x.split("=", 1) for x in liste(nom) if "=" in x)


def json_fichier(nom: str) -> dict:
    """The JSON object in the file named by a setting; empty if unset, missing or unreadable."""
    import json
    try:
        d = json.loads(Path(os.environ[nom]).read_text())
        return d if isinstance(d, dict) else {}
    except (KeyError, OSError, ValueError):
        return {}


charger()
