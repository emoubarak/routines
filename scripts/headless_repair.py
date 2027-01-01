#!/usr/bin/env python3
"""Headless alert repair launcher for routines (no tmux terminal).

Interface expected by routines_core/repair.py:
    headless_repair.py <folder> <instructions> <title>
Prints a repair job id on stdout and returns immediately; a detached worker runs the first answering model from
DASH_AGENT_CHAIN (opencode or agy), writes its log under ~/.local/share/routines/repairs/<id>.log, and sends a short
summary via Hermes Telegram (~/.hermes/.env).
"""
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

REPAIR_DIR = Path.home() / ".local/share/routines/repairs"
ENV_FILE = Path.home() / ".hermes/.env"
AGENTDESK_ENV = Path.home() / "repos/emoubarak/agentdesk/instance/env"


SETTINGS = Path(os.environ.get("ROUTINES_SETTINGS")
                or Path(os.environ.get("ROUTINES_HOME") or Path.home() / ".config/routines") / "settings.json")


def read_chain():
    val = os.environ.get("DASH_AGENT_CHAIN", "").strip()
    try:   # the "repair" chain of the Settings page wins
        val = json.loads(SETTINGS.read_text())["chains"]["repair"].strip() or val
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    if not val and AGENTDESK_ENV.is_file():
        for line in AGENTDESK_ENV.read_text(errors="replace").splitlines():
            if line.startswith("DASH_AGENT_CHAIN="):
                val = line.split("=", 1)[1].strip().strip("\"'")
                break
    out = []
    for raw in val.split(","):
        e = raw.strip()
        if not e:
            continue
        if e == "agy" or e.startswith("agy:"):
            model, _, effort = e[4:].partition(":")
            out.append(("agy", model, effort))
        elif e.startswith("claude:"):
            model, _, effort = e[7:].partition(":")
            out.append(("claude", model, effort))
        elif e == "opencode" or e.startswith("opencode:"):
            out.append(("opencode", e[9:], ""))
        elif "/" in e:
            out.append(("opencode", e, ""))
    return out or [("opencode", "opencode-go/muse-ember-1.1#high", ""), ("agy", "gemini-4-carbon-medium", "")]


def ensure_openrouter_key(env):
    """Give an openrouter/... entry its key: systemd services do not inherit it (kept out of their environment on
    purpose), so without this the fallback answers 401. Same source as the routines engine: ~/.bashrc."""
    if env.get("OPENROUTER_API_KEY"):
        return
    try:
        lines = (Path.home() / ".bashrc").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return
    for line in lines:
        name, sep, value = line.strip().removeprefix("export ").strip().partition("=")
        if sep and name == "OPENROUTER_API_KEY" and value.strip().strip("'\""):
            env["OPENROUTER_API_KEY"] = value.strip().strip("'\"")
            return


def failure_reason(text):
    """One short sentence from the output of a model that failed: its JSON error message, else its last line."""
    for line in reversed(text.splitlines()):
        try:
            err = json.loads(line).get("error")
        except (ValueError, AttributeError):
            continue
        message = err.get("message") if isinstance(err, dict) else err
        if message:
            return str(message).split(". ")[0][:120]
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    return lines[-1][:120] if lines else "no output"


def send_telegram(text):
    if not ENV_FILE.is_file():
        return
    env = dict(line.split("=", 1) for line in ENV_FILE.read_text().splitlines() if "=" in line and not line.startswith("#"))
    token = env.get("TELEGRAM_BOT_TOKEN", "").strip().strip("\"'")
    chat = env.get("TELEGRAM_HOME_CHANNEL", "").strip().strip("\"'")
    if not (token and chat):
        return
    body = urllib.parse.urlencode({"chat_id": chat, "text": text[:3900], "disable_web_page_preview": "true"}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", body, timeout=20).read()
    except OSError:
        pass


def run_worker(job_id, folder, prompt, title):
    REPAIR_DIR.mkdir(parents=True, exist_ok=True)
    log_path = REPAIR_DIR / f"{job_id}.log"
    pid_path = REPAIR_DIR / f"{job_id}.pid"
    pid_path.write_text(str(os.getpid()))
    log_path.write_text(f"# {title}\n# status: running (pid {os.getpid()})\n")
    oc_bin = shutil.which("opencode") or str(Path.home() / ".opencode/bin/opencode")
    agy_bin = shutil.which("agy") or str(Path.home() / ".local/bin/agy")
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")}
    used, output, ok, reasons = "none", "", False, []
    try:
        for kind, model, effort in read_chain():
            run_env = dict(env)
            if kind == "opencode":
                if model.startswith("openrouter/"):
                    ensure_openrouter_key(run_env)
                cmd = [oc_bin, "run", "--standalone", "--auto", "--format", "json", "--archived"]
                if model:
                    cmd += ["-m", model]
                cmd.append(prompt)
                used = model or "opencode"
            elif kind == "claude":
                cmd = [shutil.which("claude") or str(Path.home() / ".local/bin/claude"), "-p", prompt,
                       "--output-format", "text", "--dangerously-skip-permissions", "--model", model]
                if effort:
                    cmd += ["--effort", effort]
                used = f"claude:{model}"
            else:
                cmd = [agy_bin, "-p", prompt, "--output-format", "text",
                       "--dangerously-skip-permissions", "--disable-slash-commands",
                       "--settings", json.dumps({"trustedWorkspaces": [os.path.realpath(folder)]})]
                if model:
                    cmd += ["--model", model]
                if effort:
                    cmd += ["--effort", effort]
                used = f"agy:{model or 'default'}"
            try:
                r = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, timeout=3600, env=run_env,
                                   stdin=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError) as ex:
                with log_path.open("a") as fh:
                    fh.write(f"[{used}] error: {ex}\n")
                reasons.append(f"{used}: {type(ex).__name__}")
                continue
            combined = (r.stdout + "\n" + r.stderr).strip()
            with log_path.open("a") as fh:
                fh.write(f"# model: {used} (exit {r.returncode})\n\n{combined}\n")
            if r.returncode == 0 and combined:
                # Keep only the final text message (never concatenate intermediate thinking steps)
                texts = []
                for line in r.stdout.splitlines():
                    try:
                        ev = json.loads(line)
                        if ev.get("type") == "text":
                            t = str((ev.get("part") or {}).get("text") or "").strip()
                            if t:
                                texts.append(t)
                        elif ev.get("event") == "result":
                            t = str((ev.get("result") or {}).get("response") or "").strip()
                            if t:
                                texts.append(t)
                    except ValueError:
                        pass
                final_msg = (texts[-1] if texts else combined).strip()
                output = final_msg.splitlines()[0][:220] if final_msg else ""
                ok = True
                break
            reasons.append(f"{used}: {failure_reason(combined)}")
        import re
        needs_human = (not ok) or bool(re.search(
            r"action requise|mot de passe|2fa|captcha|décision|à toi|needs? (?:you|human|action)",
            final_msg if ok else "", re.I))
        if needs_human:
            if not ok:
                output = "Not repaired, no model answered:\n" + "\n".join(f"- {x}" for x in reasons)
            send_telegram(f"⚠️ {title}\n{output or 'Failed — see Routines → Repairs'}")
    finally:
        pid_path.unlink(missing_ok=True)


def is_alive(job_id):
    pid_path = REPAIR_DIR / f"{job_id}.pid"
    if not pid_path.is_file():
        return False
    try:
        pid = int(pid_path.read_text().strip())
        os.kill(pid, 0)
        return True
    except (ValueError, ProcessLookupError, OSError):
        pid_path.unlink(missing_ok=True)
        return False


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--alive":
        sys.exit(0 if is_alive(sys.argv[2]) else 1)
    if len(sys.argv) >= 2 and sys.argv[1] == "--worker":
        job_id, folder, title = sys.argv[2], sys.argv[3], sys.argv[4]
        prompt_path = Path(sys.argv[5]) if len(sys.argv) >= 6 else None
        if prompt_path and prompt_path.is_file():
            prompt = prompt_path.read_text(encoding="utf-8", errors="replace")
            prompt_path.unlink(missing_ok=True)
        else:
            prompt = sys.stdin.read()
        run_worker(job_id, folder, prompt, title)
        return
    if len(sys.argv) < 4:
        sys.exit("usage: headless_repair.py <folder> <instructions> <title>")
    folder, instructions, title = sys.argv[1], sys.argv[2], sys.argv[3]
    job_id = "rep-" + uuid.uuid4().hex[:8]
    REPAIR_DIR.mkdir(parents=True, exist_ok=True)
    prompt_path = REPAIR_DIR / f"{job_id}.prompt"
    prompt_path.write_text(instructions, encoding="utf-8")
    worker_cmd = [sys.executable, os.path.abspath(__file__), "--worker", job_id, folder, title, str(prompt_path)]
    sr = shutil.which("systemd-run")
    launched = False
    if sr:
        try:
            r = subprocess.run(
                [sr, "--user", "--no-block", "--collect",
                 f"--unit=routines-repair-{job_id}", f"--description={title[:80]}",
                 "--", *worker_cmd],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=15,
            )
            launched = r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            launched = False
    if not launched:
        subprocess.Popen(
            worker_cmd,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    print(job_id)


if __name__ == "__main__":
    main()
