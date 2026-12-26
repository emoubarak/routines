"""A script's stdout must reach the run log as it arrives, not only when the script ends.

Regression test for routines#2: `_process` used to capture stdout in a pipe and write it to the log after the
process ended, so a launcher SIGTERMed mid-run (deliberate restart, stop, timeout) lost hours of output.
Run with: python3 -I -m unittest discover -s tests
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402

_env.set_up()
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from routines_core import core  # noqa: E402


def wait_for(predicate, proc=None, timeout=6.0):
    """Poll until predicate() is true, the process/thread ends, or the deadline passes. Returns the last value."""
    deadline = time.monotonic() + timeout

    def alive():
        if proc is None:
            return True
        return proc.is_alive() if hasattr(proc, "is_alive") else proc.poll() is None

    while time.monotonic() < deadline:
        if predicate():
            return True
        if not alive():
            break
        time.sleep(0.05)
    return predicate()


class ProcessStreaming(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="process-streaming-"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _script(self, body):
        script = self.d / "child.py"
        script.write_text(body)
        return script

    def test_stdout_reaches_log_while_child_is_still_running(self):
        script = self._script("import time\nprint('early-output', flush=True)\ntime.sleep(2)\nprint('late-output', flush=True)\n")
        log_path = self.d / "journal.txt"
        result = {}
        with open(log_path, "a", buffering=1) as log:
            def run():
                result["value"] = core._process([sys.executable, "-I", "-u", str(script)], self.d, dict(os.environ), log, 30)
            thread = threading.Thread(target=run)
            thread.start()
            seen_while_running = wait_for(
                lambda: thread.is_alive() and "early-output" in log_path.read_text(errors="replace"), thread)
            thread.join(timeout=10)
        self.assertTrue(seen_while_running, "stdout reached the log only after the child ended, not as it arrived")
        code, out = result["value"]
        self.assertEqual(code, 0)
        self.assertIn("early-output", out)
        self.assertIn("late-output", out)
        self.assertIn("late-output", log_path.read_text(errors="replace"))

    def test_stdout_survives_sigterm_of_the_launcher(self):
        child = "import time\nprint('early-output', flush=True)\ntime.sleep(60)\n"
        helper = self.d / "launcher.py"
        helper.write_text(
            "import os, subprocess, sys\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from routines_core import core\n"
            "log_path, work, pid_path = sys.argv[1], sys.argv[2], sys.argv[3]\n"
            "start = subprocess.Popen\n"
            "def record(*args, **kwargs):\n"
            "    p = start(*args, **kwargs)\n"
            "    with open(pid_path, 'w') as f:\n"
            "        f.write(str(p.pid))\n"
            "    return p\n"
            "subprocess.Popen = record\n"
            "with open(log_path, 'a', buffering=1) as log:\n"
            f"    core._process([sys.executable, '-I', '-u', '-c', {child!r}], work, dict(os.environ), log, 3600)\n")
        log_path = self.d / "journal.txt"
        pid_path = self.d / "child.pid"
        proc = subprocess.Popen([sys.executable, "-I", str(helper), str(log_path), str(self.d), str(pid_path)],
                                env=dict(os.environ))
        try:
            seen = wait_for(lambda: log_path.exists() and "early-output" in log_path.read_text(errors="replace"),
                            proc, timeout=8.0)
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
            try:
                os.killpg(int(pid_path.read_text()), signal.SIGKILL)
            except (FileNotFoundError, ProcessLookupError, ValueError):
                pass
        self.assertTrue(seen, "stdout was still only in the pipe when the launcher was SIGTERMed")
        self.assertIn("early-output", log_path.read_text(errors="replace"))

    def test_stdin_still_reaches_the_child_and_output_is_returned(self):
        script = self._script("import sys\nsys.stdout.write(sys.stdin.read().upper())\n")
        log_path = self.d / "journal.txt"
        with open(log_path, "a", buffering=1) as log:
            code, out = core._process([sys.executable, "-I", "-u", str(script)], self.d, dict(os.environ), log, 30,
                                      stdin_text="hello-stdin\n")
        self.assertEqual(code, 0)
        self.assertIn("HELLO-STDIN", out)
        self.assertIn("HELLO-STDIN", log_path.read_text(errors="replace"))   # streamed, not captured then dropped

    def test_background_descendant_holding_stdout_still_hits_the_time_limit(self):
        script = self._script(
            "import subprocess, sys\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'])\n"
            "print('parent-output', flush=True)\n"
        )
        log_path = self.d / "journal.txt"
        started = time.monotonic()
        with open(log_path, "a", buffering=1) as log:
            code, out = core._process([sys.executable, "-I", "-u", str(script)], self.d, dict(os.environ), log, 1)
        elapsed = time.monotonic() - started
        self.assertEqual(code, 124)
        self.assertLess(elapsed, 5, "the time limit waited for a background descendant instead of killing its group")
        self.assertIn("parent-output", out)
        self.assertIn("time limit", log_path.read_text(errors="replace"))

    def test_timeout_still_returns_124_with_the_output_so_far(self):
        script = self._script("import time\nprint('before-timeout', flush=True)\ntime.sleep(30)\n")
        log_path = self.d / "journal.txt"
        with open(log_path, "a", buffering=1) as log:
            code, out = core._process([sys.executable, "-I", "-u", str(script)], self.d, dict(os.environ), log, 1)
        self.assertEqual(code, 124)
        self.assertIn("before-timeout", out)
        text = log_path.read_text(errors="replace")
        self.assertIn("before-timeout", text)
        self.assertIn("time limit", text)


if __name__ == "__main__":
    unittest.main()
