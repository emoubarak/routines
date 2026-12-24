"""The AI engines of the routines: Antigravity and Claude Code CLIs, a local model (llama-swap, through pi), or
OpenRouter (through opencode).

Engine keys: "haiku", "sonnet", "opus", "agy-hydrogen", "agy-carbon", "agy-neon", "local:<llama-swap model>",
"openrouter/<publisher>/<model>", and "auto" (the local model already loaded if there is one, else Antigravity Carbon:
a model is never loaded just for this).
Two uses: an agent that does a task, tools included (commande_agent), and a single answer without tools (une_reponse:
reading the sentence of a new task).
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import config
import gpu
import usage_limit

OPENROUTER_FAVORIS = {"openrouter/deepseek/deepseek-v4.1-flash": "DeepSeek V4.1 Flash (OpenRouter)"}

REGLAGES = Path(os.environ.get("ROUTINES_REGLAGES") or Path.home() / ".config/routines/reglages.json")
AGY = {
    "agy-hydrogen": ("Antigravity · Gemini 4 Hydrogen", ["--model", "gemini-4-hydrogen-low"]),
    "agy-carbon": ("Antigravity · Gemini 4 Carbon", ["--model", "gemini-4-carbon-medium"]),
    "agy-neon": ("Antigravity · Gemini 4 Neon", ["--model", "gemini-4-neon-high"]),
}
AGY_DENY_ALL = ["command(*)", "write_file(*)", "read_file(*)", "mcp(*)", "read_url(*)", "execute_url(*)", "download_url(*)"]
CLAUDE = {"haiku": ("Claude Haiku 5.5 (subscription)", ["--model", "claude-haiku-5-5", "--effort", "low"]),
          "sonnet": ("Claude Sonnet 5.5 (subscription)", ["--model", "claude-sonnet-5-5"]),
          "opus": ("Claude Opus 5.5 (subscription)", ["--model", "claude-opus-5-5"])}
OPENROUTER_RX = re.compile(r"^openrouter/[\w.\-]+/[\w.\-:~]+$")
LOCAL_RX = re.compile(r"^local:[\w.\-]+$")
AUTO = {
    "auto": "Local model if loaded, otherwise Antigravity Carbon",
}


def reglages() -> dict:
    d = {"lecture": "agy-hydrogen", "moteur_defaut": "agy-carbon",
         "local_url": os.environ.get("ROUTINES_LOCAL_URL") or "http://127.0.0.1:8080",
         "local_defaut": os.environ.get("ROUTINES_LOCAL_DEFAULT", "")}
    try:
        d.update(json.loads(REGLAGES.read_text()))
    except (OSError, ValueError):
        pass
    return d


def ecrire_reglages(changes: dict) -> dict:
    d = reglages()
    d.update(changes)
    REGLAGES.parent.mkdir(parents=True, exist_ok=True)
    tmp = REGLAGES.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    tmp.replace(REGLAGES)
    return d


def _local_url() -> str:
    return reglages()["local_url"].rstrip("/")


def modeles_locaux() -> list[dict]:
    """llama-swap models: the loaded ones first (/running is the reliable source), then the default one."""
    url = _local_url()
    charges, dispo = {}, []
    try:
        with urllib.request.urlopen(f"{url}/running", timeout=4) as r:
            for m in json.load(r).get("running") or []:
                mid, cmd = m.get("model"), m.get("cmd") or ""
                if (mid and "--embedding" not in cmd and m.get("state", "ready") == "ready"
                        and mid not in config.liste("ROUTINES_LOCAL_SKIP")):
                    charges[mid] = m.get("name") or mid
    except (OSError, ValueError):
        return []
    try:
        with urllib.request.urlopen(f"{url}/v1/models", timeout=4) as r:
            dispo = [m["id"] for m in json.load(r).get("data", []) if m.get("id")]
    except (OSError, ValueError):
        pass
    # what is loaded, plus the default local model of the settings (llama-swap loads it on demand); not the whole list,
    # which would push to load anything
    out = [{"id": mid, "nom": nom, "charge": True} for mid, nom in charges.items()]
    defaut = reglages().get("local_defaut", "")
    if defaut and defaut not in charges and (not dispo or defaut in dispo):
        out.append({"id": defaut, "nom": defaut, "charge": False})
    return out


def limite(sortie, code: int = 0) -> dict | None:
    """{libelle, message, reprise (epoch, margin included), heure, connue} if the CLI hit its usage limit."""
    try:
        return usage_limit.detecter(sortie, code)
    except Exception:  # noqa: BLE001
        return None


def heure_limite(ts: float) -> str:
    return usage_limit.heure(ts)


class LimiteClaude(RuntimeError):
    """The subscription usage limit, with the time it resumes (`lim["reprise"]`)."""

    def __init__(self, lim: dict):
        self.lim = lim
        super().__init__(f"Claude usage limit reached ({lim['libelle']}), resets around {lim['heure']}: "
                         "try again then, or choose the local model in Settings")


def local_charge() -> str:
    """Engine key of the model already loaded in llama-swap ("local:<id>"), empty if none or if the GPU is reserved.
    ROUTINES_AUTO_MODELS limits which loaded models count; ROUTINES_LOCAL_SELECTOR, a llama-swap alias that always
    answers with the loaded one, is then used instead of its name."""
    if not gpu.local_dispo()[0]:
        return ""
    permis = config.liste("ROUTINES_AUTO_MODELS")
    mid = next((m["id"] for m in modeles_locaux() if m["charge"] and (not permis or m["id"] in permis)), "")
    selecteur = os.environ.get("ROUTINES_LOCAL_SELECTOR", "")
    return f"local:{selecteur or mid}" if mid else ""


def local_repli() -> str:
    """Local engine that takes over a task when the subscription limit is hit: the loaded model, else the selector
    alias (ROUTINES_LOCAL_SELECTOR, llama-swap loads it on demand) when the GPU is free; empty otherwise."""
    selecteur = os.environ.get("ROUTINES_LOCAL_SELECTOR", "")
    return local_charge() or (f"local:{selecteur}" if selecteur and gpu.local_dispo()[0] else "")


def resoudre(cle: str) -> str:
    """"auto" becomes "local:<loaded model>" when llama-swap has one ready (never loads one), else "agy-carbon".
    Any other key is returned unchanged."""
    if cle not in AUTO:
        return cle
    return local_charge() or "agy-carbon"


def moteurs() -> list[dict]:
    """The choices offered by the page (task sheet and settings), by family."""
    out = [{"cle": "auto", "libelle": AUTO["auto"], "famille": "auto"}]
    out += [{"cle": k, "libelle": v[0], "famille": "agy"} for k, v in AGY.items()]
    for m in modeles_locaux():
        out.append({"cle": f"local:{m['id']}", "libelle": f"{m['nom']} (local)",
                    "famille": "local", "charge": m["charge"]})
    out += [{"cle": k, "libelle": v, "famille": "openrouter"} for k, v in OPENROUTER_FAVORIS.items()]
    return out


def libelle(cle: str) -> str:
    if cle in AUTO:
        return AUTO[cle]
    if cle in AGY:
        return AGY[cle][0]
    if cle in CLAUDE:
        return CLAUDE[cle][0]
    if LOCAL_RX.match(cle or ""):
        mid = cle.split(":", 1)[1]
        if mid and mid == os.environ.get("ROUTINES_LOCAL_SELECTOR"):   # the name of the model that will really answer
            charge = next((m["nom"] for m in modeles_locaux() if m["charge"]), "")
            return f"Local model ({charge})" if charge else "Local model (default when nothing is loaded)"
        return f"{mid} (local)"
    if cle in OPENROUTER_FAVORIS:
        return OPENROUTER_FAVORIS[cle]
    if OPENROUTER_RX.match(cle or ""):
        return f"{cle.removeprefix('openrouter/')} (OpenRouter)"
    return cle or ""


def moteur_inconnu(cle: str) -> bool:
    return not (cle in AGY or cle in CLAUDE or cle in AUTO or LOCAL_RX.match(cle or "") or OPENROUTER_RX.match(cle or ""))


def est_local(cle: str) -> bool:
    return bool(LOCAL_RX.match(cle or ""))


def _bin(nom: str) -> str:
    for p in (Path.home() / ".local/bin" / nom, Path.home() / ".opencode/bin" / nom):
        if p.exists():
            return str(p)
    return nom


def _lire_sortie_agy(out: str) -> dict | None:
    """Last `result` object of an agy stream-json or json output."""
    res = None
    for l in (out or "").splitlines():
        l = l.strip()
        if not l.startswith("{"):
            continue
        try:
            o = json.loads(l)
        except ValueError:
            continue
        if isinstance(o, dict):
            if o.get("event") == "result" and isinstance(o.get("result"), dict):
                res = o["result"]
            elif "status" in o:
                res = o
    return res


# ---- an agent that does the task --------------------------------------------------------------------------------------

def cle_openrouter(dossier: Path) -> str:
    """The key of the task's project when ROUTINES_OPENROUTER_KEY_GLOB names its file (searched from the task folder
    upwards, e.g. "*-secrets/openrouter.env"), else OPENROUTER_API_KEY."""
    motif = os.environ.get("ROUTINES_OPENROUTER_KEY_GLOB", "")
    for d in [dossier, *dossier.parents] if motif else []:
        for f in sorted(d.glob(motif)):
            for l in f.read_text().splitlines():
                if l.startswith("OPENROUTER_API_KEY="):
                    return l.split("=", 1)[1].strip().strip('"')
    return os.environ.get("OPENROUTER_API_KEY", "")


def commande_agent(cle: str, consigne: str, dossier_passage: Path, env: dict, dossier_tache: Path):
    """(command, stdin, read(code, output) -> (text, cost in $, error))."""
    if cle in AGY:
        settings = json.dumps({"trustedWorkspaces": [str(dossier_tache), str(dossier_passage)]})
        cmd = [_bin("agy"), "--input-format", "stream-json", "--output-format", "stream-json",
               "--dangerously-skip-permissions", "--add-dir", str(dossier_passage),
               "--settings", settings, *AGY[cle][1]]
        entree = json.dumps({"event": "user", "message": {"content": consigne}}, ensure_ascii=False) + "\n"

        def lire(code, out):
            res = _lire_sortie_agy(out)
            if not res:
                return "", None, f"Antigravity returned no readable answer (code {code})"
            est_err = res.get("status") != "SUCCESS" or bool(code)
            err = str(res.get("error") or res.get("response") or "Antigravity failed")[-300:] if est_err else ""
            if err and limite(res, code):
                return "", None, err
            return str(res.get("response") or ""), None, err
        return cmd, entree, lire
    if cle in CLAUDE:
        # nobody is at the screen: permission prompts are skipped (see "Controls and limits" in the README)
        cmd = [_bin("claude"), "-p", "--output-format", "json", "--dangerously-skip-permissions",
               "--add-dir", str(dossier_passage), *CLAUDE[cle][1]]

        def lire(code, out):
            try:
                res = json.loads(out.strip().splitlines()[-1])
            except (ValueError, IndexError):
                return "", None, f"Claude Code returned no readable answer (code {code})"
            err = (res.get("result") or "Claude Code failed")[-300:] if res.get("is_error") or code else ""
            if err and limite(res, code):   # usage limit: not a result (routines._executer_ia handles it)
                return "", res.get("total_cost_usd"), err
            return res.get("result") or "", res.get("total_cost_usd"), err
        return cmd, consigne, lire
    if est_local(cle):
        mid = cle.split(":", 1)[1]
        cmd = [_bin("pi"), "--mode", "text", "-p", "--no-session", "--model", f"llama-swap/{mid}"]

        def lire(code, out):
            return out.strip(), 0.0, "" if code == 0 and out.strip() else f"pi failed (code {code})"
        return cmd, consigne, lire
    if OPENROUTER_RX.match(cle):
        cmd = [_bin("opencode"), "run", "--standalone", "--format", "json", "-m", cle]

        env["OPENROUTER_API_KEY"] = cle_openrouter(dossier_tache)

        def lire(code, out):
            textes, cout = [], 0.0
            for l in out.splitlines():
                try:
                    ev = json.loads(l)
                except ValueError:
                    continue
                part = ev.get("part") or {}
                if ev.get("type") == "text" and part.get("text"):
                    textes.append(part["text"])
                if isinstance(part.get("cost"), (int, float)):
                    cout += part["cost"]
            return "\n".join(textes), cout or None, "" if code == 0 and textes else f"opencode failed (code {code})"
        return cmd, consigne, lire
    raise ValueError(f"unknown engine: {cle}")


# ---- a single answer without tools (reading a sentence) -------------------------------------------------------------

def une_reponse(cle: str, systeme: str, texte: str, delai: float = 90) -> tuple[str, dict]:
    """One answer, no tools. Returns (text, {ms, cout, moteur}). RuntimeError with the reason."""
    t0 = time.monotonic()
    if cle in AGY:
        with tempfile.TemporaryDirectory(prefix="routines-agy-") as vide:
            hooks_dir = Path(vide) / ".agents"
            hooks_dir.mkdir(exist_ok=True)
            (hooks_dir / "hooks.json").write_text(json.dumps({"deny-all": {"PreToolUse": [{"matcher": ".*", "hooks": [
                {"type": "command", "command": "printf '{\"decision\":\"deny\",\"reason\":\"text-only: tools disabled\"}\\n'"}]}]}}))
            settings = json.dumps({"trustedWorkspaces": [vide], "permissions": {"deny": AGY_DENY_ALL}})
            cmd = [_bin("agy"), "--input-format", "stream-json", "--output-format", "stream-json",
                   "--disable-slash-commands", "--settings", settings, *AGY[cle][1]]
            env = {**os.environ, "AGY_BRIDGE": "0"}
            prompt = f"{systeme}\n\n---\n\n{texte}" if systeme else texte
            entree = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 cwd=vide, env=env, start_new_session=True)
            try:
                out, err = p.communicate(entree, timeout=delai)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
                raise RuntimeError(f"Antigravity did not answer within {delai:g} s")
        res = _lire_sortie_agy(out)
        if not res:
            raise RuntimeError(f"Antigravity: {(err or out)[-300:].strip() or 'no answer'}")
        if p.returncode or res.get("status") != "SUCCESS":
            lim = limite(res, p.returncode)
            if lim:
                local = local_charge()
                if local:
                    texte_l, meta = une_reponse(local, systeme, texte, delai)
                    return texte_l, {**meta, "repli": f"Antigravity {lim['libelle']} reached (resets around {lim['heure']}): answered by the local model"}
                raise LimiteClaude(lim)
            raise RuntimeError(f"Antigravity: {str(res.get('error') or res.get('response') or err)[-300:].strip()}")
        return str(res.get("response") or ""), {"ms": round((time.monotonic() - t0) * 1000), "cout": None, "moteur": cle}
    if cle in CLAUDE:
        cmd = [_bin("claude"), "-p", "--output-format", "json", "--tools", "", "--setting-sources", "", "--strict-mcp-config",
               "--no-session-persistence", "--system-prompt", systeme, *CLAUDE[cle][1]]
        # an empty-context folder: Claude Code would otherwise read the CLAUDE.md of the folder and its parents
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             cwd=tempfile.gettempdir(), start_new_session=True)
        try:
            out, err = p.communicate(texte, timeout=delai)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            raise RuntimeError(f"Claude did not answer within {delai:g} s")
        try:
            res = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise RuntimeError(f"Claude Code: {(err or out)[-300:].strip() or 'no answer'}")
        if p.returncode or res.get("is_error"):
            lim = limite(res, p.returncode)
            if lim:
                # usage limit: the local model if already loaded (never loaded just for a sentence), otherwise an error
                # that gives the reset time (the page shows it)
                local = local_charge()
                if local:
                    texte_l, meta = une_reponse(local, systeme, texte, delai)
                    return texte_l, {**meta, "repli": f"Claude {lim['libelle']} reached (resets around {lim['heure']}): answered by the local model"}
                raise LimiteClaude(lim)
            raise RuntimeError(f"Claude Code: {(res.get('result') or err)[-300:].strip()}")
        return res.get("result") or "", {"ms": round((time.monotonic() - t0) * 1000), "cout": res.get("total_cost_usd"), "moteur": cle}
    if est_local(cle) or OPENROUTER_RX.match(cle):
        local = est_local(cle)
        url = f"{_local_url()}/v1/chat/completions" if local else "https://openrouter.ai/api/v1/chat/completions"
        modele = cle.split(":", 1)[1] if local else cle.removeprefix("openrouter/")
        corps = {"model": modele, "temperature": 0, "max_tokens": 3000,
                 "messages": [{"role": "system", "content": systeme}, {"role": "user", "content": texte}]}
        entetes = {"Content-Type": "application/json"}
        if local:
            corps["chat_template_kwargs"] = {"enable_thinking": False}
            corps["reasoning_effort"] = "none"
        else:
            cle_api = cle_openrouter(Path(__file__).resolve().parent)
            if not cle_api:
                raise RuntimeError("no OpenRouter key (OPENROUTER_API_KEY): choose Claude or the local model in Settings")
            entetes["Authorization"] = f"Bearer {cle_api}"
            corps["reasoning"] = {"enabled": False}
        req = urllib.request.Request(url, json.dumps(corps).encode(), entetes)
        try:
            with urllib.request.urlopen(req, timeout=delai) as r:
                d = json.load(r)
        except OSError as exc:
            raise RuntimeError(f"{'local model' if local else 'OpenRouter'} unreachable: {exc}")
        ch = (d.get("choices") or [{}])[0]
        if ch.get("finish_reason") == "length":
            raise RuntimeError("answer cut off (too long): rejected")
        cout = (d.get("usage") or {}).get("cost") if not local else 0.0
        return (ch.get("message") or {}).get("content") or "", {"ms": round((time.monotonic() - t0) * 1000), "cout": cout, "moteur": cle}
    raise RuntimeError(f"unknown engine: {cle}")
