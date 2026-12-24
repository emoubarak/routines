"""The language model engines of the routines: entries [engines.<name>] of the config. There is no default.

An entry is a command line agent (`command`: does a task, tools included) or an OpenAI compatible endpoint
(`type = "openai"`). A second, separate, call gives one answer without tools (`answer_command` or `answer_url`), used
to read the sentence of a new task: an engine without one is refused there, never replaced by its agent command.
`type = "fallback"` picks the first available engine of a list. The keys are described in docs/engines.md.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from . import config, gpu, usage_limit

ROOT = Path(__file__).resolve().parent.parent


class EngineError(RuntimeError):
    """An engine that cannot do what is asked, with the reason."""


class UsageLimit(EngineError):
    """The subscription usage limit, with the time it resumes (`lim["resume_at"]`)."""

    def __init__(self, lim: dict, who: str = "Subscription"):
        self.lim = lim
        super().__init__(f"{who} usage limit reached ({lim['label']}), resets around {lim['time']}: "
                         "try again then, or choose another engine in Settings")


# ---- the entries ----------------------------------------------------------------------------------------------------

def entries() -> dict[str, dict]:
    return {k: v for k, v in config.TABLES.get("engines", {}).items() if isinstance(v, dict)}


def configured() -> bool:
    return bool(entries())


def find(key: str) -> tuple[str, dict, str] | None:
    """(entry name, entry, model) of an engine key: the entry of that name, else one whose `match` covers the key."""
    all_ = entries()
    if key in all_ and not all_[key].get("match"):
        return key, all_[key], str(all_[key].get("model") or "")
    for name, e in all_.items():
        if e.get("match"):
            try:
                m = re.match(e["match"], key or "")
            except re.error:
                continue
            if m:
                return name, e, m.groupdict().get("model") or ""
    return None


def _entry(key: str) -> tuple[str, dict, str]:
    found = find(key)
    if not found:
        raise EngineError(f"no engine \u201c{key}\u201d: add [engines.<name>] to {config.config_path()}")
    return found


def unknown_engine(key: str) -> bool:
    return find(key) is None


def is_auto(key: str) -> bool:
    found = find(key)
    return bool(found) and found[1].get("type") == "fallback"


def is_local(key: str) -> bool:
    found = find(key)
    return bool(found and found[1].get("local"))


def family(key: str) -> str:
    found = find(key)
    if not found:
        return "other"
    if found[1].get("type") == "fallback":
        return str(found[1].get("family", "local"))
    return str(found[1].get("family", "local" if found[1].get("local") else "other"))


def is_subscription(key: str) -> bool:
    found = find(key)
    return bool(found and found[1].get("subscription"))


def favorites() -> dict[str, str]:
    return {k: str(v) for k, v in config.TABLES.get("favorites", {}).items()}


# ---- settings (also changed from the page) --------------------------------------------------------------------------

def _settings_file() -> Path:
    return Path(os.environ.get("ROUTINES_SETTINGS") or config.home() / "settings.json")


def load_settings() -> dict:
    d = {"reading_engine": os.environ.get("ROUTINES_READING_ENGINE", ""),
         "default_engine": os.environ.get("ROUTINES_DEFAULT_ENGINE", ""),
         "local_url": os.environ.get("ROUTINES_LOCAL_URL") or "http://127.0.0.1:8080",
         "local_default": os.environ.get("ROUTINES_LOCAL_DEFAULT", "")}
    f = _settings_file()
    if not f.exists() and not os.environ.get("ROUTINES_SETTINGS"):
        f = f.with_name("reglages.json")   # the earlier name
    try:
        from . import compat
        d.update(compat.keys(compat.SETTINGS, json.loads(f.read_text())))
    except (OSError, ValueError):
        pass
    return d


def write_settings(changes: dict) -> dict:
    d = load_settings()
    d.update(changes)
    f = _settings_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    tmp.replace(f)
    return d


# ---- local models (llama-swap) --------------------------------------------------------------------------------------

def _local_url() -> str:
    return load_settings()["local_url"].rstrip("/")


def local_models() -> list[dict]:
    """llama-swap models: the loaded ones first (/running is the reliable source), then the default one."""
    url = _local_url()
    loaded, available = {}, []
    try:
        with urllib.request.urlopen(f"{url}/running", timeout=4) as r:
            for m in json.load(r).get("running") or []:
                mid, cmd = m.get("model"), m.get("cmd") or ""
                if (mid and "--embedding" not in cmd and m.get("state", "ready") == "ready"
                        and mid not in config.items_list("ROUTINES_LOCAL_SKIP")):
                    loaded[mid] = m.get("name") or mid
    except (OSError, ValueError):
        return []
    try:
        with urllib.request.urlopen(f"{url}/v1/models", timeout=4) as r:
            available = [m["id"] for m in json.load(r).get("data", []) if m.get("id")]
    except (OSError, ValueError):
        pass
    # what is loaded, plus the default local model of the settings (llama-swap loads it on demand); not the whole list,
    # which would push to load anything
    out = [{"id": mid, "name": name, "loaded": True} for mid, name in loaded.items()]
    default = load_settings().get("local_default", "")
    if default and default not in loaded and (not available or default in available):
        out.append({"id": default, "name": default, "loaded": False})
    return out


def _local_prefix() -> str:
    return next((str(e.get("prefix", "")) for e in entries().values() if e.get("local") and e.get("match")), "")


def local_loaded() -> str:
    """Engine key of the model already loaded in llama-swap, empty if none, if no local engine is configured or if the
    GPU is reserved. ROUTINES_AUTO_MODELS limits which loaded models count; ROUTINES_LOCAL_SELECTOR, a llama-swap alias
    that always answers with the loaded one, is then used instead of its name."""
    prefix = _local_prefix()
    if not prefix or not gpu.local_available()[0]:
        return ""
    allowed = config.items_list("ROUTINES_AUTO_MODELS")
    mid = next((m["id"] for m in local_models() if m["loaded"] and (not allowed or m["id"] in allowed)), "")
    selector = os.environ.get("ROUTINES_LOCAL_SELECTOR", "")
    return f"{prefix}{selector or mid}" if mid else ""


def _pick(order: list) -> str:
    """The first available engine of a list. "@local-loaded": the model already loaded (never loads one);
    "@local-selector": the llama-swap alias, loaded on demand, when the GPU is free."""
    for item in order:
        if item == "@local-loaded":
            key = local_loaded()
        elif item == "@local-selector":
            selector, prefix = os.environ.get("ROUTINES_LOCAL_SELECTOR", ""), _local_prefix()
            key = f"{prefix}{selector}" if selector and prefix and gpu.local_available()[0] else ""
        else:
            key = item if find(item) else ""
        if key:
            return key
    return ""


def _fallback_entry() -> dict:
    return next((e for e in entries().values() if e.get("type") == "fallback"), {})


def local_fallback() -> str:
    """The engine that takes over an "auto" task when the usage limit is hit (`on_limit`); empty if none."""
    return _pick(list(_fallback_entry().get("on_limit") or []))


def _answer_fallback() -> str:
    """The same for a single answer (`answer_on_limit`): by default only a model already loaded."""
    return _pick(list(_fallback_entry().get("answer_on_limit") or []))


def resolve(key: str) -> str:
    """A fallback engine becomes the first available engine of its `order`; any other key is returned unchanged."""
    if not is_auto(key):
        return key
    picked = _pick(list(_entry(key)[1].get("order") or []))
    if not picked:
        raise EngineError(f"no engine of \u201c{key}\u201d is available")
    return picked


def engine_choices() -> list[dict]:
    """The choices offered by the page (task sheet and settings), by family."""
    all_ = entries()
    out = [{"key": k, "label": e.get("label", k), "family": "auto"} for k, e in all_.items() if e.get("type") == "fallback"]
    out += [{"key": k, "label": e.get("label", k), "family": e.get("family", "other")}
            for k, e in all_.items() if e.get("listed") and e.get("type") != "fallback"]
    prefix = _local_prefix()
    if prefix:
        out += [{"key": f"{prefix}{m['id']}", "label": f"{m['name']} (local)", "family": "local", "loaded": m["loaded"]}
                for m in local_models()]
    out += [{"key": k, "label": v, "family": family(k)} for k, v in favorites().items() if find(k)]
    return out


def label(key: str) -> str:
    fav = favorites()
    found = find(key or "")
    if not found:
        return fav.get(key, key or "")
    name, e, model = found
    if not e.get("match"):
        return str(e.get("label", name))
    if e.get("local"):
        if model and model == os.environ.get("ROUTINES_LOCAL_SELECTOR"):   # the name of the model that will really answer
            loaded = next((m["name"] for m in local_models() if m["loaded"]), "")
            return f"Local model ({loaded})" if loaded else "Local model (default when nothing is loaded)"
        return f"{model} (local)"
    if key in fav:
        return fav[key]
    return str(e.get("label", "{model}")).replace("{model}", model)


# ---- output parsers -------------------------------------------------------------------------------------------------

class Parser:
    """Reads the output of a command. `limits`: recognises a subscription usage limit (usage_limit.py)."""
    limits = False
    name = who = "The engine"

    def __init__(self, program: str, free: bool = False):
        self.program, self.free = program, free

    def result(self, out: str):
        return out.strip() or None

    def failed(self, res, code: int) -> bool:
        return bool(code)

    def text(self, res) -> str:
        return res

    def cost(self, res):
        return 0.0 if self.free else None

    def message(self, res) -> str:
        return ""

    def agent(self, code: int, out: str) -> tuple[str, float | None, str]:
        """(text, cost in $, error) of a task."""
        text = out.strip()
        return text, self.cost(text), "" if code == 0 and text else f"{self.program} failed (code {code})"


class ClaudeJson(Parser):
    limits, name, who = True, "Claude Code", "Claude"

    def result(self, out):
        try:
            return json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return None

    def failed(self, res, code):
        return bool(res.get("is_error")) or bool(code)

    def text(self, res):
        return res.get("result") or ""

    def cost(self, res):
        return res.get("total_cost_usd")

    def message(self, res):
        return str(res.get("result") or "")

    def agent(self, code, out):
        res = self.result(out)
        if not res:
            return "", None, f"{self.name} returned no readable answer (code {code})"
        err = (res.get("result") or f"{self.name} failed")[-300:] if self.failed(res, code) else ""
        if err and limit_of(res, code):   # usage limit: not a result (core._execute_ai handles it)
            return "", self.cost(res), err
        return self.text(res), self.cost(res), err


class AgyStream(Parser):
    limits, name, who = True, "Antigravity", "Antigravity"

    def result(self, out):
        """Last `result` object of an agy stream-json or json output."""
        res = None
        for line in (out or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict):
                if o.get("event") == "result" and isinstance(o.get("result"), dict):
                    res = o["result"]
                elif "status" in o:
                    res = o
        return res

    def failed(self, res, code):
        return res.get("status") != "SUCCESS" or bool(code)

    def text(self, res):
        return str(res.get("response") or "")

    def cost(self, res):
        return None

    def message(self, res):
        return str(res.get("error") or res.get("response") or "")

    def agent(self, code, out):
        res = self.result(out)
        if not res:
            return "", None, f"{self.name} returned no readable answer (code {code})"
        err = str(res.get("error") or res.get("response") or f"{self.name} failed")[-300:] if self.failed(res, code) else ""
        if err and limit_of(res, code):
            return "", None, err
        return self.text(res), None, err


class OpencodeJson(Parser):
    name = "opencode"

    def agent(self, code, out):
        texts, cost = [], 0.0
        for line in out.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            part = event.get("part") or {}
            if event.get("type") == "text" and part.get("text"):
                texts.append(part["text"])
            if isinstance(part.get("cost"), (int, float)):
                cost += part["cost"]
        return "\n".join(texts), cost or None, "" if code == 0 and texts else f"{self.program} failed (code {code})"

    def result(self, out):
        return self.agent(0, out)[0] or None


PARSERS = {"claude-json": ClaudeJson, "agy-stream": AgyStream, "opencode-json": OpencodeJson, "text": Parser}


def _parser(e: dict, program: str) -> Parser:
    name = e.get("parser", "text")
    if name not in PARSERS:
        raise EngineError(f"unknown parser \u201c{name}\u201d (one of {', '.join(PARSERS)})")
    return PARSERS[name](program, bool(e.get("free")))


def limit_of(out, code: int = 0) -> dict | None:
    """{label, message, resume_at (epoch, margin included), time, known} if the CLI hit its usage limit."""
    try:
        return usage_limit.detect(out, code)
    except Exception:  # noqa: BLE001
        return None


def limit(key: str, out, code: int = 0) -> dict | None:
    """The usage limit in the output of this engine; None for an engine whose parser knows none."""
    found = find(key)
    if not found or not PARSERS.get(found[1].get("parser", "text"), Parser).limits:
        return None
    return limit_of(out, code)


def limit_time(ts: float) -> str:
    return usage_limit.time_text(ts)


# ---- commands -------------------------------------------------------------------------------------------------------

def _program(name: str) -> str:
    name = os.path.expanduser(name)
    if os.sep not in name:
        for p in (Path.home() / ".local/bin" / name, Path.home() / ".opencode/bin" / name):
            if p.exists():
                return str(p)
    return name


def _fill(command: list, values: dict) -> list[str]:
    if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
        raise EngineError("an engine command is a list of texts")
    rx = re.compile("{(" + "|".join(values) + ")}")
    out = [rx.sub(lambda m: values[m.group(1)], part) for part in command]
    return [_program(out[0]), *out[1:]]


def _stdin(kind: str, text: str) -> str:
    if kind == "agy-stream":
        return json.dumps({"event": "user", "message": {"content": text}}, ensure_ascii=False) + "\n"
    return text


def api_key(e: dict, folder: Path) -> str:
    """The key of the task's project when `api_key_glob` names its file (searched from the task folder upwards, e.g.
    "*-secrets/openrouter.env"), else the variable `api_key_env`."""
    variable = e.get("api_key_env", "")
    pattern = e.get("api_key_glob", "")
    for d in [folder, *folder.parents] if pattern else []:
        for f in sorted(d.glob(pattern)):
            for line in f.read_text().splitlines():
                if line.startswith(f"{variable}="):
                    return line.split("=", 1)[1].strip().strip('"')
    return os.environ.get(variable, "")


def agent_command(key: str, prompt: str, run_dir: Path, env: dict, task_dir: Path):
    """(command, stdin, parse(code, output) -> (text, cost in $, error)). `env` receives the engine's variables."""
    name, e, model = _entry(key)
    if e.get("type") == "openai":   # an endpoint has no tools: one answer, through `routines ask`
        cmd = [sys.executable, "-I", str(ROOT / "routines"), "ask", key]
        return cmd, prompt, Parser(f"engine {name}", bool(e.get("free"))).agent
    if not e.get("command"):
        raise EngineError(f"engine \u201c{name}\u201d has no command: it cannot run a task")
    values = {"run_dir": str(run_dir), "task_dir": str(task_dir), "run_dir_json": json.dumps(str(run_dir)),
              "task_dir_json": json.dumps(str(task_dir)), "model": model, "key": key}
    cmd = _fill(e["command"], values)
    env.update({k: str(v) for k, v in (e.get("env") or {}).items()})
    if e.get("api_key_env"):
        env[e["api_key_env"]] = api_key(e, task_dir)
    parser = _parser(e, os.path.basename(cmd[0]))
    return cmd, _stdin(e.get("stdin", "text"), prompt), parser.agent


# ---- a single answer without tools (reading a sentence) -------------------------------------------------------------

def answer(key: str, system: str, text: str, timeout: float = 90) -> tuple[str, dict]:
    """One answer, no tools. Returns (text, {ms, cost, engine}). EngineError with the reason."""
    name, e, model = _entry(key)
    if e.get("answer_url") or e.get("type") == "openai":
        return _answer_endpoint(key, name, e, model, system, text, timeout)
    if not e.get("answer_command"):
        raise EngineError(f"engine \u201c{name}\u201d has no answer_command (an answer without tools): choose another one")
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="routines-engine-") as empty:
        for rel, content in (e.get("answer_files") or {}).items():
            f = Path(empty) / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(content)
        values = {"system": system, "empty_dir": empty, "empty_dir_json": json.dumps(empty), "model": model, "key": key}
        inline = any("{system}" in part for part in e["answer_command"])
        cmd = _fill(e["answer_command"], values)
        cwd = empty if e.get("answer_cwd") == "empty" else tempfile.gettempdir()
        env = {**os.environ, **{k: str(v) for k, v in (e.get("answer_env") or {}).items()}}
        prompt = text if inline or not system else f"{system}\n\n---\n\n{text}"
        parser = _parser(e, os.path.basename(cmd[0]))
        program = parser.name if parser.limits else parser.program
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 cwd=cwd, env=env, start_new_session=True)
        except OSError as exc:
            raise EngineError(f"{program}: {exc}")
        try:
            out, err = p.communicate(_stdin(e.get("answer_stdin", "text"), prompt), timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            raise EngineError(f"{program} did not answer within {timeout:g} s")
    res = parser.result(out)
    if not res:
        raise EngineError(f"{program}: {(err or out)[-300:].strip() or 'no answer'}")
    if parser.failed(res, p.returncode):
        lim = limit_of(res, p.returncode) if parser.limits else None
        if lim:
            # usage limit: the local model if already loaded (never loaded just for a sentence), otherwise an error
            # that gives the reset time (the page shows it)
            other = _answer_fallback()
            if other:
                other_text, meta = answer(other, system, text, timeout)
                return other_text, {**meta, "fallback": f"{parser.who} {lim['label']} reached (resets around {lim['time']}): answered by the local model"}
            raise UsageLimit(lim, parser.who)
        raise EngineError(f"{program}: {(parser.message(res) or err)[-300:].strip()}")
    return parser.text(res), {"ms": round((time.monotonic() - started) * 1000), "cost": parser.cost(res), "engine": key}


def _answer_endpoint(key, name, e, model, system, text, timeout) -> tuple[str, dict]:
    started = time.monotonic()
    base = str(e.get("answer_url") or e.get("base_url") or "").replace("{local_url}", _local_url())
    if not base or not model:
        raise EngineError(f"engine \u201c{name}\u201d needs base_url (or answer_url) and model")
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": text}]
    body = {"model": model, "messages": messages, **(e.get("answer_body") or {})}
    headers = {"Content-Type": "application/json"}
    if e.get("api_key_env"):
        secret = api_key(e, ROOT)
        if not secret:
            raise EngineError(f"no API key ({e['api_key_env']}): choose another engine in Settings")
        headers["Authorization"] = f"Bearer {secret}"
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", json.dumps(body).encode(), headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.load(r)
    except (OSError, ValueError) as exc:
        raise EngineError(f"{name} unreachable: {exc}")
    choice = (d.get("choices") or [{}])[0]
    if choice.get("finish_reason") == "length":
        raise EngineError("answer cut off (too long): rejected")
    cost = 0.0 if e.get("free") else (d.get("usage") or {}).get("cost")
    return ((choice.get("message") or {}).get("content") or "",
            {"ms": round((time.monotonic() - started) * 1000), "cost": cost, "engine": key})
