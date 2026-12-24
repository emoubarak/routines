"""Optional account registry, to filter drafts by project and account.

ROUTINES_ACCOUNTS_FILE is a path relative to the folder of a task (absolute also works): a TSV with the columns id,
projet, nom, plateforme, identifiant. A draft belongs to the account whose id starts its `ref` (before the first "|").
"""
from __future__ import annotations

import csv
import os
from pathlib import Path

_CACHE: dict[str, tuple[float, dict]] = {}


def _registre(dossier: Path) -> dict:
    nom = os.environ.get("ROUTINES_ACCOUNTS_FILE", "")
    if not nom:
        return {}
    f = dossier / nom
    try:
        m = f.stat().st_mtime
    except OSError:
        return {}
    if _CACHE.get(str(f), (None,))[0] != m:
        out = {}
        try:
            with f.open(encoding="utf-8") as h:
                for r in csv.DictReader(h, delimiter="\t"):
                    if r.get("id"):
                        out[r["id"]] = tuple((r.get(k) or "").strip() for k in ("projet", "nom", "plateforme", "identifiant"))
        except (OSError, csv.Error):
            pass
        _CACHE[str(f)] = (m, out)
    return _CACHE[str(f)][1]


def projet_et_compte(brouillon: dict, dossier: Path, defaut: str) -> tuple[str, str]:
    reg = _registre(dossier)
    projet, nom, plateforme, handle = reg.get((brouillon.get("ref") or "").split("|")[0], ("", "", "", ""))
    if not nom:
        return projet or defaut, ""
    # two accounts with the same name on the same platform are told apart by their handle
    double = sum(1 for v in reg.values() if v[1] == nom and v[2] == plateforme) > 1
    pf = (brouillon.get("plateforme") or plateforme).split(" ")[0]
    return projet or defaut, f"{nom} ({pf}{' ' + handle if double and handle else ''})"
