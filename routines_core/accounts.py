"""Optional account registry, to filter drafts by project and account.

ROUTINES_ACCOUNTS_FILE is a path relative to the folder of a task (absolute also works): a TSV with the columns id,
project, name, platform, handle (the earlier headers projet, nom, plateforme, identifiant also work). A draft belongs to the account whose id starts its `ref` (before the first "|").
"""
from __future__ import annotations

import csv
import os
from pathlib import Path

from . import compat

_CACHE: dict[str, tuple[float, dict]] = {}


def _registry(folder: Path) -> dict:
    name = os.environ.get("ROUTINES_ACCOUNTS_FILE", "")
    if not name:
        return {}
    f = folder / name
    try:
        m = f.stat().st_mtime
    except OSError:
        return {}
    if _CACHE.get(str(f), (None,))[0] != m:
        out = {}
        try:
            with f.open(encoding="utf-8") as h:
                for r in csv.DictReader(h, delimiter="\t"):
                    r = compat.keys(compat.ACCOUNT_COLUMNS, r)
                    if r.get("id"):
                        out[r["id"]] = tuple((r.get(k) or "").strip() for k in ("project", "name", "platform", "handle"))
        except (OSError, csv.Error):
            pass
        _CACHE[str(f)] = (m, out)
    return _CACHE[str(f)][1]


def project_and_account(draft: dict, folder: Path, default: str) -> tuple[str, str]:
    registry = _registry(folder)
    project, name, platform, handle = registry.get((draft.get("ref") or "").split("|")[0], ("", "", "", ""))
    if not name:
        return project or default, ""
    # two accounts with the same name on the same platform are told apart by their handle
    double = sum(1 for v in registry.values() if v[1] == name and v[2] == platform) > 1
    short_platform = (draft.get("platform") or platform).split(" ")[0]
    return project or default, f"{name} ({short_platform}{' ' + handle if double and handle else ''})"
