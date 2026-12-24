"""The drafts hub contract: a writer deposits in $DRAFTS_DIR, the hub lists, publishes and rejects by command."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEYS = {"task", "run", "id", "ref", "status", "title", "context", "text", "proposed_text", "kind", "platform", "link",
        "changed_at"}
WRITER = """import json, os
d = os.environ['DRAFTS_DIR']
os.mkdir(d + '/media')
open(d + '/media/a.jpg', 'w').write('img')
open(d + '/result.md', 'w').write('two drafts')
json.dump([{'text': 'hello', 'ref': 'a/1', 'kind': 'post', 'status': 'approved', 'id': '9', 'max_chars': 8,
            'media': ['a.jpg']}, {'text': 'second'}], open(d + '/drafts.json', 'w'))
"""


class Hub(unittest.TestCase):
    def test_contract(self):
        with tempfile.TemporaryDirectory(prefix="routines-hub-") as tmp:
            home = Path(tmp)
            (home / "tasks").mkdir()
            (home / "writer.py").write_text(WRITER)
            (home / "tasks" / "wr.toml").write_text(
                f'name = "W"\nwhen = "daily"\nengine = "script"\noutput = "brouillons"\n'
                f'command = [{json.dumps(sys.executable)}, "-I", {json.dumps(str(home / "writer.py"))}]\n')
            fake = home / "fake"
            fake.write_text("#!/bin/sh\nexit 0\n")
            fake.chmod(0o755)
            env = {"PATH": os.environ["PATH"], "HOME": tmp, "ROUTINES_CONFIG": os.devnull,
                   "ROUTINES_TASKS": str(home / "tasks"), "ROUTINES_DATA": str(home / "data"),
                   "ROUTINES_UNITS": str(home / "units"), "ROUTINES_SYSTEMCTL": str(fake), "ROUTINES_SYSTEMD_RUN": str(fake)}

            def cli(*args, code=0):
                p = subprocess.run([sys.executable, "-I", str(ROOT / "routines"), *args], env=env, capture_output=True,
                                   text=True, timeout=60)
                self.assertEqual(p.returncode, code, p.stdout + p.stderr)
                return p

            def listed(*args):
                return json.loads(cli("drafts", "list", *args, "--json").stdout)

            cli("run", "wr")
            first, second = sorted(listed(), key=lambda d: d["id"])
            self.assertEqual(set(first), KEYS)
            self.assertEqual((first["status"], first["id"], first["text"], first["proposed_text"], first["ref"]),
                             ("pending", "1", "hello", "hello", "a/1"))   # a writer never approves its own draft
            self.assertEqual(listed("--state", "approved"), [])
            run = first["run"]
            self.assertIn("approved", cli("drafts", "publish", "wr", run, "1", code=1).stderr)
            cli("approvals", "decide", f"wr/{run}/1", "approve")
            self.assertEqual([d["id"] for d in listed("--task", "wr", "--state", "approved")], ["1"])
            self.assertEqual(len(listed("--state", "open")), 2)
            done = json.loads(cli("drafts", "publish", "wr", run, "1", "--url", "https://example.org/x").stdout)
            self.assertEqual((done["status"], done["link"]), ("published", "https://example.org/x"))
            self.assertTrue(done["changed_at"])
            self.assertEqual(json.loads(cli("drafts", "reject", "wr", run, "2").stdout)["status"], "rejected")
            self.assertEqual(listed("--state", "open"), [])
            cli("drafts", "publish", "wr", run, code=2)
            cli("pause", "wr")
            self.assertEqual(json.loads(cli("tasks", "paused", "--json").stdout), ["wr"])


if __name__ == "__main__":
    unittest.main()
