"""The project picker lists real repositories, not links kept for an old path."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from routines_core import core, sentence  # noqa: E402


class ProjectList(unittest.TestCase):
    def test_links_are_not_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "me" / "tool" / ".git").mkdir(parents=True)
            (root / "me" / "old-name").symlink_to(root / "me" / "tool")
            with mock.patch.object(core, "PROJECTS", root):
                self.assertEqual(sentence.project_list(), ["me/tool"])


if __name__ == "__main__":
    unittest.main()
