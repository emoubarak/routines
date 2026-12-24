"""Optional GPU arbiter: lets something else (a game, a render) reserve the GPU that local models use.

ROUTINES_GPU_ARBITER is the path of a Python script exposing any of: local_dispo() -> (bool, reason),
attendre_dispo(seconds, say) -> (bool, reason), dossier() (folder holding usage.lock) and marquer_occupe().
Unset or missing: local tasks run without it.
"""
from __future__ import annotations

import contextlib
import fcntl
import importlib.machinery
import importlib.util
import os
from pathlib import Path


def _module():
    chemin = os.environ.get("ROUTINES_GPU_ARBITER", "")
    if not chemin or not Path(chemin).exists():
        return None
    try:
        ld = importlib.machinery.SourceFileLoader("gpu_arbiter", chemin)
        m = importlib.util.module_from_spec(importlib.util.spec_from_loader("gpu_arbiter", ld))
        ld.exec_module(m)
        return m
    except Exception:  # noqa: BLE001
        return None


def local_dispo() -> tuple[bool, str]:
    """False while the GPU is reserved, or while a reservation waits for its turn (it goes first)."""
    m = _module()
    try:
        return m.local_dispo() if m else (True, "")
    except Exception:  # noqa: BLE001
        return True, ""


def attendre_local(attendre: float, dire=None) -> tuple[bool, str]:
    """Wait at most `attendre` seconds for the GPU to be given back to local tasks."""
    m = _module()
    try:
        return m.attendre_dispo(attendre, dire) if m else (True, "")
    except Exception:  # noqa: BLE001
        return local_dispo()


@contextlib.contextmanager
def usage_local():
    """Shared lock held during a local task, so that the arbiter does not empty the GPU between two turns."""
    m, fd = _module(), None
    if m:
        try:
            fd = os.open(os.path.join(m.dossier(), "usage.lock"), os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(fd, fcntl.LOCK_SH)
            m.marquer_occupe()
        except Exception:  # noqa: BLE001
            fd = None
    try:
        yield
    finally:
        if fd is not None:
            try:
                m.marquer_occupe()
            except Exception:  # noqa: BLE001
                pass
            os.close(fd)
