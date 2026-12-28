"""An enabled timer that is inactive is started by apply, and dry-run says so.
python3 -I -m unittest discover -s tests"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_routines import core  # noqa: E402


class TimerInactive(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="routines-inactive-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.tasks = self.root / "tasks"
        self.units = self.root / "units"
        self.data = self.root / "data"
        self.tasks.mkdir()
        self.units.mkdir()
        self.calls = self.root / "calls"
        fake = self.root / "systemctl"
        fake.write_text(f"#!/bin/sh\necho \"$@\" >> {self.calls}\n"
                        "for a in \"$@\"; do\n"
                        "  case \"$a\" in\n"
                        "    is-enabled) echo enabled; exit 0;;\n"
                        "    is-active) echo inactive; exit 0;;\n"
                        "  esac\n"
                        "done\nexit 0\n")
        fake.chmod(0o755)
        (self.tasks / "idle.toml").write_text(
            'nom = "Idle"\nquand = "daily"\nmoteur = "haiku"\nconsigne = "do it"\nactive = true\n')
        for name, value in (("TASKS", self.tasks), ("DATA", self.data), ("UNITS_DIR", self.units),
                            ("SYSTEMCTL", str(fake))):
            p = mock.patch.object(core, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_dry_run_and_apply_start_enabled_inactive_timer(self):
        preview = core.apply(dry_run=True)
        self.assertIn("would start routine-idle.timer", preview)
        done = core.apply()
        self.assertIn("started routine-idle.timer", done)
        log = self.calls.read_text()
        self.assertIn("start routine-idle.timer", log)
        self.assertNotIn("restart routine-idle.timer", log)


if __name__ == "__main__":
    unittest.main()
