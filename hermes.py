"""Optional: the cron jobs of a Hermes agent, listed in Schedule with pause and resume.

Off unless ROUTINES_HERMES_HOME points to a Hermes home (usually ~/.hermes).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

import ia


def _home() -> Path | None:
    v = os.environ.get("ROUTINES_HERMES_HOME", "")
    return Path(v) if v else None


def _cli() -> Path:
    return Path(os.environ.get("ROUTINES_HERMES") or _home() / "hermes-agent/.hermes/bin/hermes")


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(_cli()), *args], capture_output=True, text=True, timeout=30,
                          env={**os.environ, "HERMES_HOME": str(_home())})


def _modele_defaut() -> str:
    try:
        txt = (_home() / "config.yaml").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r"(?m)^\s*default:\s*[\"']?([\w.\-/:]+)[\"']?", txt)
    return m.group(1) if m else ""


def _cle(modele: str | None, no_agent: bool) -> str:
    m = "" if no_agent else (modele or _modele_defaut()).strip()
    if not m:
        return "none"
    if ":" not in m and "/" not in m and m not in ia.AGY and m not in ia.CLAUDE and m not in ia.AUTO:
        return f"local:{m}"
    return m


def _epoch(val: str | None) -> float | None:
    try:
        return datetime.fromisoformat(val).timestamp() if val else None
    except ValueError:
        return None


def _famille(cle: str) -> str:
    return ("none" if cle == "none" else "local" if ia.est_local(cle) else "openrouter" if cle.startswith("openrouter/")
            else "agy" if cle in ia.AGY else "other")


def _depuis_jobs() -> list[dict] | None:
    try:
        jobs = json.loads((_home() / "cron/jobs.json").read_text(encoding="utf-8")).get("jobs")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(jobs, list):
        return None
    out = []
    for j in jobs:
        if not isinstance(j, dict) or not j.get("id"):
            continue
        sched = j.get("schedule") if isinstance(j.get("schedule"), dict) else {}
        no_agent = bool(j.get("no_agent"))
        cle = _cle(j.get("model"), no_agent)
        pause = j.get("enabled") is False or str(j.get("state", "")).lower() == "paused"
        st = str(j.get("last_status") or "").lower()
        dern = "ok" if st == "ok" else "echec" if st in ("error", "failed", "echec") else ""
        out.append({"id": str(j["id"]), "nom": str(j.get("name") or j["id"])[:200],
                    "quand": str(j.get("schedule_display") or sched.get("display") or sched.get("expr") or ""),
                    "commande": str(j.get("script") or ", ".join(j.get("skills") or [])), "pause": pause,
                    "moteur": cle, "moteur_texte": "Script (no AI)" if no_agent else ia.libelle(cle),
                    "ia_famille": _famille(cle), "prochain": None if pause else _epoch(j.get("next_run_at")),
                    "dernier": {"statut": dern, "debut": _epoch(j.get("last_run_at"))} if dern and j.get("last_run_at") else None})
    return out


def _blocs(sortie: str) -> list[dict]:
    """One job per block "<id> [state]" followed by "Key: value" lines."""
    jobs, cur = [], None
    for l in sortie.splitlines():
        m = re.match(r"^\s{1,4}([0-9a-f]{6,}) \[([^\]]*)\]\s*$", l)
        if m:
            cur = {"id": m.group(1), "pause": m.group(2).lower() in ("paused", "pause")}
            jobs.append(cur)
            continue
        k = re.match(r"^\s+(Name|Schedule|Script|Skills):\s*(.*)$", l)
        if cur is not None and k:
            cur[k.group(1)] = k.group(2).strip()
    return [{"id": j["id"], "nom": (j.get("Name") or j["id"])[:200], "quand": j.get("Schedule", ""),
             "commande": j.get("Script") or j.get("Skills", ""), "pause": j["pause"]} for j in jobs]


def planifiees() -> list[dict]:
    if not _home():
        return []
    jobs = _depuis_jobs()
    if jobs is not None:
        return jobs
    if not _cli().exists():
        return []
    try:
        p = _run("cron", "list")
    except (OSError, subprocess.TimeoutExpired):
        return [{"nom": "Hermes is not responding", "erreur": True}]
    return [] if "No scheduled jobs" in p.stdout else _blocs(p.stdout)


def pause(job_id: str, oui: bool) -> str:
    """Pause or resume a job; returns the reason of a refusal, empty when done."""
    if not _home() or not re.fullmatch(r"[0-9a-f]{6,32}", job_id or ""):
        return "unknown Hermes job"
    if not _cli().exists():
        return "Hermes CLI not found"
    action = "pause" if oui else "resume"
    try:
        p = _run("cron", action, job_id)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"Hermes did not respond: {exc}"
    return "" if p.returncode == 0 else (p.stderr or p.stdout or "").strip()[:200] or f"Hermes {action} failed"
