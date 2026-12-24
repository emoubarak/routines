#!/usr/bin/env python3
"""The entry file that units run and that other programs call or import.

Run: the same command line as `routines`, the earlier verbs included (liste, appliquer, lancer, valides, publie...).
Imported: the functions other programs use, answering in their earlier shape.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from routines_core import cli, compat, core  # noqa: E402


def etat() -> dict:
    """{"pauses": {task: {...}}, ...}; raises when it cannot be read, never "nothing is paused"."""
    return compat.old_state(core.read_state())


def brouillons_tous() -> list[dict]:
    return [compat.old_draft(b) for b in core.all_drafts()]


def fiches() -> list[dict]:
    return [compat.old_keys(compat.SHEET, t) for t in core.sheets()]


def verifier(sheet: dict) -> list[str]:
    return core.check_sheet(compat.keys(compat.SHEET, sheet))


if __name__ == "__main__":
    sys.exit(cli.main(sys.argv[1:]))
