"""What each engine of examples/engines.toml really executes, recorded in a throwaway HOME: argv, stdin, added
environment, working folder and its files for the command line agents; address, headers and body for the endpoints;
and what each output parser reads. `golden_engines.json` holds the recording made with the engines as they were written
in code (before they became config entries): the test compares the two, call for call.

Run as a program: prints the recording as JSON. It needs ROUTINES_CONFIG=examples/engines.toml and a throwaway HOME.
"""
import io
import json
import os
import sys
import tempfile
from pathlib import Path

KEYS = ["haiku", "sonnet", "opus", "agy-hydrogen", "agy-carbon", "agy-neon", "local:local-model",
        "local:qwen3.8-flash-next", "openrouter/deepseek/deepseek-v4.1-flash", "openrouter/acme/model:free"]
PROMPT = 'Do the task.\nSecond line with "quotes", é and {braces}.'
SYSTEM = "You read {one} sentence."

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
stdin = sys.stdin.read()
files = {}
if os.path.basename(os.getcwd()).startswith("routines-"):   # the empty folder of an answer
    for root, _, names in os.walk("."):
        for n in names:
            files[os.path.join(root, n)] = open(os.path.join(root, n)).read()
with open(os.environ["PROBE_LOG"], "a") as f:
    f.write(json.dumps({"argv": [os.path.basename(sys.argv[0]), *sys.argv[1:]], "stdin": stdin, "cwd": os.getcwd(),
                        "files": files, "AGY_BRIDGE": os.environ.get("AGY_BRIDGE")}) + "\n")
name = os.path.basename(sys.argv[0])
if name == "agy":
    print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "agy answer"}}))
elif name == "claude":
    print(json.dumps({"is_error": False, "result": "claude answer", "total_cost_usd": 0.02}))
elif name == "opencode":
    print(json.dumps({"type": "text", "part": {"text": "oc answer"}}))
else:
    print("pi answer")
'''

AGY_OK = json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "done"}})
AGY_KO = json.dumps({"status": "ERROR", "error": "broken"})
CLAUDE_OK = json.dumps({"is_error": False, "result": "done", "total_cost_usd": 0.5})
CLAUDE_KO = json.dumps({"is_error": True, "result": "broken", "total_cost_usd": 0.1})
CLAUDE_LIMIT = json.dumps({"is_error": True, "api_error_status": 429, "total_cost_usd": 0,
                           "result": "You've hit your 5-hour limit · resets 9:50pm (Europe/Paris)"})
OC = json.dumps({"type": "text", "part": {"text": "a", "cost": 0.25}}) + "\n" + json.dumps({"type": "text", "part": {"text": "b"}})
SAMPLES = [(0, AGY_OK), (1, AGY_KO), (0, CLAUDE_OK), (1, CLAUDE_KO), (1, CLAUDE_LIMIT), (0, OC), (0, "plain text\n"),
           (0, ""), (2, "junk")]


class Adapter:
    """The calls of the engine module, under one set of names."""

    def __init__(self):
        from routines_core import engines
        self.e = engines
        self.agent_command = engines.agent_command
        self.label = engines.label
        self.resolve = engines.resolve
        self.fallback = engines.local_fallback

    def answer(self, key):
        text, meta = self.e.answer(key, SYSTEM, PROMPT, timeout=30)
        return text, meta.get("cost")

    def choices(self):
        return [[c["key"], c["label"], c["family"], c.get("loaded")] for c in self.e.engine_choices()]


def install_fakes(home: Path) -> None:
    for folder, names in ((".local/bin", ("agy", "claude", "pi")), (".opencode/bin", ("opencode",))):
        d = home / folder
        d.mkdir(parents=True, exist_ok=True)
        for name in names:
            (d / name).write_text(FAKE)
            (d / name).chmod(0o755)


def record(adapter) -> dict:
    import urllib.request

    home = Path(os.environ["HOME"])
    install_fakes(home)
    run_dir, task_dir = home / "data/runs/t/1", home / "projects/a b/task"
    for d in (run_dir, task_dir):
        d.mkdir(parents=True, exist_ok=True)
    log = home / "probe.log"
    os.environ.update(PROBE_LOG=str(log), PROBE_TMP=tempfile.gettempdir(), OPENROUTER_API_KEY="sk-test",
                      ROUTINES_LOCAL_URL="http://127.0.0.1:9")
    http: list = []
    loaded = {"on": False}

    def fake_urlopen(req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        if url.endswith("/running"):
            return io.BytesIO(json.dumps({"running": [{"model": "m1", "name": "Model One", "state": "ready", "cmd": "x"}]
                                          if loaded["on"] else []}).encode())
        if url.endswith("/v1/models"):
            return io.BytesIO(json.dumps({"data": [{"id": "m1"}]}).encode())
        http.append({"url": url, "headers": dict(sorted(req.header_items())), "body": json.loads(req.data)})
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": "api answer"}}], "usage": {"cost": 0.001}}).encode())

    urllib.request.urlopen = fake_urlopen

    def clean(value):
        if isinstance(value, str):
            value = value.replace(str(home), "{HOME}")
            if value == tempfile.gettempdir():
                return "{TMP}"
            prefix = tempfile.gettempdir() + os.sep + "routines-"
            if prefix in value:   # the empty folder of an answer has a random name
                import re
                value = re.sub(re.escape(tempfile.gettempdir()) + r"/routines-[\w-]+", "{EMPTY}", value)
            return value
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(v) for v in value]
        return value

    out: dict = {"agent": {}, "answer": {}, "parse": {}, "labels": {}}
    for key in KEYS:
        env: dict = {}
        cmd, stdin, parse = adapter.agent_command(key, PROMPT, run_dir, env, task_dir)
        out["agent"][key] = clean({"argv": [os.path.relpath(cmd[0], home), *cmd[1:]], "stdin": stdin, "env": env})
        out["parse"][key] = [list(parse(code, text)) for code, text in SAMPLES]
        log.write_text("")
        http.clear()
        text, cost = adapter.answer(key)
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        out["answer"][key] = clean({"calls": calls, "http": list(http), "text": text, "cost": cost})
        out["labels"][key] = adapter.label(key)
    for state in ("nothing loaded", "one loaded"):
        loaded["on"] = state == "one loaded"
        out[state] = {"auto": adapter.resolve("auto"), "fallback": adapter.fallback(), "choices": adapter.choices()}
        os.environ["ROUTINES_LOCAL_SELECTOR"] = "local-model"
        out[state + ", with a selector"] = {"auto": adapter.resolve("auto"), "fallback": adapter.fallback(),
                                            "label": adapter.label("local:local-model")}
        del os.environ["ROUTINES_LOCAL_SELECTOR"]
    return out


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    print(json.dumps(record(Adapter()), indent=1, ensure_ascii=False, sort_keys=True))
