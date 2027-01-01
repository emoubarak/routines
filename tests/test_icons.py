import tempfile
import unittest
from pathlib import Path

import _env  # noqa: F401

from routines_core import core, icons


class Icons(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.previous, core.PROJECTS = core.PROJECTS, Path(self.tmp.name)
        (core.PROJECTS / "me/app/public").mkdir(parents=True)
        (core.PROJECTS / "me/app/public/favicon.svg").write_text("<svg/>")
        (core.PROJECTS / "me/app-side").mkdir()

    def tearDown(self):
        core.PROJECTS = self.previous
        self.tmp.cleanup()

    def test_own_and_borrowed_icon(self):
        self.assertEqual(icons.find("me/app").name, "favicon.svg")
        self.assertEqual(icons.find("me/app-side"), icons.find("me/app"))

    def test_outside_the_projects_folder(self):
        for bad in ("", "..", "../..", "me/..", "/etc/passwd", "me/app/public"):
            self.assertIsNone(icons.find(bad), bad)

    def test_project_of_a_command(self):
        self.assertEqual(icons.project_of(f"python3 {core.PROJECTS}/me/app/run.py"), "me/app")
        self.assertEqual(icons.project_of("/usr/bin/true"), "")


if __name__ == "__main__":
    unittest.main()
