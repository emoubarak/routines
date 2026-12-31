"""Settings of one installation (the "instance"), kept outside the engine.

Where: ~/.config/routines/config.toml. ROUTINES_HOME moves the folder (config.toml, secrets.env and whatever else
belongs to the instance); ROUTINES_CONFIG names one config file and wins (/dev/null: none). The older format, KEY=value
lines (instance.env), is still read: ROUTINES_CONFIG may name such a file, and instance.env next to config.toml or in
~/.config/routines supplies the settings config.toml does not have.

Every top level key of config.toml is the environment variable ROUTINES_<KEY> (host, port: HOST, PORT), so that the
processes a task starts see the same settings. A variable already set in the environment wins. ~, $HOME and ${HOME} are
expanded. The tables [engines.<name>] and [favorites] are read by the engine module, [chains] and [chain_models] by chains.py.
"""
from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path

from . import compat

SECRET_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD")


class ConfigError(Exception):
    """The configuration cannot be read."""


def xdg_config() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def home() -> Path:
    v = os.environ.get("ROUTINES_HOME")
    return Path(os.path.expanduser(v)) if v else xdg_config() / "routines"


def config_path() -> Path:
    v = os.environ.get("ROUTINES_CONFIG")
    return Path(os.path.expanduser(v)) if v else home() / "config.toml"


def expand(v: str) -> str:
    v = v.replace("${HOME}", str(Path.home())).replace("$HOME", str(Path.home()))
    return os.path.expanduser(v) if v.startswith("~") else v


def _env_name(key: str) -> str:
    if key in ("host", "port"):
        return key.upper()
    name = "ROUTINES_" + key.upper()
    return compat.ENV.get(name, name)


def _as_text(v) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, list):
        return ",".join(expand(str(x)) for x in v)
    if isinstance(v, dict):
        return ",".join(f"{k}={expand(str(x))}" for k, x in v.items())
    return expand(str(v))


def env_lines(text: str) -> dict[str, str]:
    """KEY=value lines (`export`, quotes and comments allowed)."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.removeprefix("export ").split("=", 1)
        v = v.strip()
        if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        out[k.strip()] = expand(v)
    return out


def _new_names() -> None:
    """A variable set under its earlier name also counts under the new one."""
    for old, new in compat.ENV.items():
        if old in os.environ:
            os.environ.setdefault(new, os.environ[old])


def _apply(pairs: dict[str, str]) -> None:
    for k, v in pairs.items():
        os.environ.setdefault(compat.ENV.get(k, k), v)


FILES: list[str] = []      # the files read, in order of priority
TABLES: dict = {}          # [engines] and [favorites] of config.toml
DANGLING: list[str] = []   # configuration links whose target is missing
ERROR = ""


def load() -> None:
    FILES.clear()
    TABLES.clear()
    DANGLING.clear()
    _new_names()
    named = os.environ.get("ROUTINES_CONFIG")
    main = config_path()
    candidates = [main]
    if not named:
        candidates += [home() / "instance.env", xdg_config() / "routines" / "instance.env"]
    elif not main.exists():
        raise ConfigError(f"ROUTINES_CONFIG names a missing file: {main}")
    for f in dict.fromkeys(candidates):
        if f.is_symlink() and not f.exists():
            DANGLING.append(str(f))
            continue
        if not f.is_file():
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError(f"cannot read {f}: {exc}") from exc
        FILES.append(str(f))
        if f.suffix != ".toml":
            _apply(env_lines(text))
            continue
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"cannot read {f}: {exc}") from exc
        for k, v in data.items():
            if k in ("engines", "favorites", "chains", "chain_models"):
                if not isinstance(v, dict):
                    raise ConfigError(f"{f}: [{k}] must be a table")
                TABLES[k] = v
            else:
                os.environ.setdefault(_env_name(k), _as_text(v))
    secrets = (main.parent if named else home()) / "secrets.env"
    if secrets.is_file():
        try:
            _apply(env_lines(secrets.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError(f"cannot read {secrets}: {exc}") from exc


def effective() -> dict:
    """What is in force; the names of secrets only, never their values."""
    settings = {k: ("(set, hidden)" if any(h in k for h in SECRET_HINTS) and not k.endswith(("_ENV", "_GLOB")) else v)
                for k, v in sorted(os.environ.items()) if k.startswith("ROUTINES_") or k in ("HOST", "PORT")}
    return {"config": str(config_path()), "files": list(FILES), "settings": settings,
            "engines": sorted(TABLES.get("engines", {}))}


def items_list(name: str) -> list[str]:
    """A comma separated setting."""
    return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]


def pairs(name: str) -> dict[str, str]:
    """A comma separated "key=value" setting."""
    return dict(x.split("=", 1) for x in items_list(name) if "=" in x)


def json_file(name: str) -> dict:
    """The JSON object in the file named by a setting; empty if unset, missing or unreadable."""
    try:
        d = json.loads(Path(os.environ[name]).read_text())
        return d if isinstance(d, dict) else {}
    except (KeyError, OSError, ValueError):
        return {}


load()
