"""The engines of examples/engines.toml run exactly what they ran when they were written in code (golden_engines.json),
and an engine that is not configured, or has no call without tools, is refused."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402

ROOT = _env.ROOT
sys.path.insert(0, str(ROOT))
if "ROUTINES_SYSTEMCTL" not in os.environ:
    _env.set_up()
from routines_core import config, engines  # noqa: E402


class SameAsBefore(unittest.TestCase):
    maxDiff = None

    def test_every_call_is_identical(self):
        with tempfile.TemporaryDirectory(prefix="probe-") as home:
            env = {"PATH": os.environ["PATH"], "HOME": home, "ROUTINES_CONFIG": str(ROOT / "examples" / "engines.toml"),
                   "ROUTINES_SETTINGS": f"{home}/settings.json", "PYTHONUTF8": "1"}
            done = subprocess.run([sys.executable, str(ROOT / "tests" / "engine_probe.py")], env=env, capture_output=True,
                                  text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertEqual(json.loads(done.stdout), json.loads((ROOT / "tests" / "golden_engines.json").read_text()))


class NoDefault(unittest.TestCase):
    def test_without_configuration_nothing_is_an_engine(self):
        with mock.patch.dict(config.TABLES, {}, clear=True):
            self.assertFalse(engines.configured())
            self.assertTrue(engines.unknown_engine("sonnet"))
            with self.assertRaises(engines.EngineError):
                engines.answer("sonnet", "s", "t")
            with self.assertRaises(engines.EngineError):
                engines.agent_command("sonnet", "p", Path("/x"), {}, Path("/y"))
            self.assertEqual(engines.engine_choices(), [])

    def test_no_answer_command_is_refused_never_the_agent_command(self):
        entry = {"mine": {"command": ["false-agent", "--with-tools"]}}
        with mock.patch.dict(config.TABLES, {"engines": entry}, clear=True), \
                mock.patch.object(engines.subprocess, "Popen", side_effect=AssertionError("the agent command ran")):
            with self.assertRaisesRegex(engines.EngineError, "answer_command"):
                engines.answer("mine", "s", "t")


if __name__ == "__main__":
    unittest.main()
