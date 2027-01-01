"""The headless repair worker: the OpenRouter fallback gets its key, and a repair nobody did says why."""
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/headless_repair.py"
spec = importlib.util.spec_from_file_location("headless_repair", SCRIPT)
hr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hr)

QUOTA = json.dumps({"type": "error", "error": {"message": "Weekly usage limit reached. Switch to a free model."}})
ANSWER = json.dumps({"type": "text", "part": {"text": "Fixed."}})


class HeadlessRepair(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        (self.home / ".bashrc").write_text("# x\n  export OPENROUTER_API_KEY='test-key'\n")
        env = {k: v for k, v in os.environ.items() if k != "OPENROUTER_API_KEY"}
        for p in (mock.patch.object(hr.Path, "home", return_value=self.home),
                  mock.patch.object(hr, "REPAIR_DIR", self.home / "repairs"),
                  mock.patch.object(hr, "read_chain", return_value=[("opencode", "go/a", ""),
                                                                    ("opencode", "openrouter/b", "")]),
                  mock.patch.dict(os.environ, env, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        sent = mock.patch.object(hr, "send_telegram")
        self.sent = sent.start()
        self.addCleanup(sent.stop)

    def work(self, *answers):
        runs = [subprocess.CompletedProcess([], code, out, "") for code, out in answers]
        with mock.patch.object(hr.subprocess, "run", side_effect=runs) as run:
            hr.run_worker("rep-test", str(self.home), "fix it", "Repair: x")
        return [c.kwargs["env"].get("OPENROUTER_API_KEY") for c in run.call_args_list]

    def test_only_the_openrouter_entry_gets_the_key(self):
        self.assertEqual(self.work((1, QUOTA), (0, ANSWER)), [None, "test-key"])
        self.sent.assert_not_called()

    def test_a_repair_nobody_did_says_why(self):
        self.work((1, QUOTA), (1, ""))
        text = self.sent.call_args.args[0]
        self.assertIn("Not repaired", text)
        self.assertIn("go/a: Weekly usage limit reached", text)
        self.assertIn("openrouter/b: no output", text)


if __name__ == "__main__":
    unittest.main()
