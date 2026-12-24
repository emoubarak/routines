"""Optional GPU arbiter: lets something else (a game, a render) reserve the GPU that local models use.

ROUTINES_GPU_ARBITER is the path of a Python script exposing any of: available() -> (bool, reason),
wait_available(seconds, say) -> (bool, reason), rundir() (folder holding usage.lock) and mark_busy(). The earlier names
of these functions (local_dispo, attendre_dispo, dossier, marquer_occupe) are still accepted. Unset or missing: local
tasks run without it.
"""
from __future__ import annotations

import contextlib
import fcntl
import importlib.machinery
import importlib.util
import os
from pathlib import Path


def _module():
    path = os.environ.get("ROUTINES_GPU_ARBITER", "")
    if not path or not Path(path).exists():
        return None
    try:
        ld = importlib.machinery.SourceFileLoader("gpu_arbiter", path)
        m = importlib.util.module_from_spec(importlib.util.spec_from_loader("gpu_arbiter", ld))
        ld.exec_module(m)
        return m
    except Exception:  # noqa: BLE001
        return None


def _call(m, name: str, earlier: str):
    f = getattr(m, name, None) or getattr(m, earlier, None)
    if f is None:
        raise AttributeError(name)
    return f


def local_available() -> tuple[bool, str]:
    """False while the GPU is reserved, or while a reservation waits for its turn (it goes first)."""
    m = _module()
    try:
        return _call(m, "available", "local_dispo")() if m else (True, "")
    except Exception:  # noqa: BLE001
        return True, ""


def wait_local(wait_for: float, say=None) -> tuple[bool, str]:
    """Wait at most `wait_for` seconds for the GPU to be given back to local tasks."""
    m = _module()
    try:
        return _call(m, "wait_available", "attendre_dispo")(wait_for, say) if m else (True, "")
    except Exception:  # noqa: BLE001
        return local_available()


@contextlib.contextmanager
def local_use():
    """Shared lock held during a local task, so that the arbiter does not empty the GPU between two turns."""
    m, fd = _module(), None
    if m:
        try:
            fd = os.open(os.path.join(_call(m, "rundir", "dossier")(), "usage.lock"), os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(fd, fcntl.LOCK_SH)
            _call(m, "mark_busy", "marquer_occupe")()
        except Exception:  # noqa: BLE001
            fd = None
    try:
        yield
    finally:
        if fd is not None:
            try:
                _call(m, "mark_busy", "marquer_occupe")()
            except Exception:  # noqa: BLE001
                pass
            os.close(fd)
