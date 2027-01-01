"""`needed`: a task whose command says there is nothing to do sleeps (no run, no line in the history) and wakes up by
itself when the answer changes. A command that breaks never puts it to sleep."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_routines import TMP, core, sheet  # same sandbox as the suite (systemd faked)


class Needed(unittest.TestCase):
    def setUp(self):
        self.answer = TMP / "needed-answer.py"
        sheet("inbox", 'name = "Inbox"\nwhen = "daily"\nengine = "script"\ncommand = ["true"]\nretries = 0\n'
                       f'needed = ["python3", "-I", {json.dumps(str(self.answer))}]\n')
        self.addCleanup((TMP / "taches" / "inbox.toml").unlink)
        self.addCleanup(core._ASLEEP.clear)
        core._ASLEEP.clear()
        self.before = self.count()

    def count(self):
        return len(core.runs("inbox", 50))

    def says(self, code):
        self.answer.write_text(code)
        core._ASLEEP.clear()

    def view(self):
        return next(t for t in core.task_views([{"unit": f"{core.PREFIX}inbox.timer", "next": 4e9}]) if t["id"] == "inbox")

    def test_sleeps_then_wakes_up_by_itself(self):
        self.says("print('comments switched off'); raise SystemExit(3)")
        for by in core.BY_ITSELF:
            self.assertEqual(core.launch("inbox", by), 0)
        self.assertEqual(self.count(), self.before)
        v = self.view()
        self.assertEqual((v["asleep"], v["next"], v["paused"]), ("comments switched off", None, False))
        self.says("")
        self.assertEqual(core.launch("inbox", "minuteur"), 0)
        self.assertEqual(self.count(), self.before + 1)
        v = self.view()
        self.assertEqual((v["asleep"], v["next"]), ("", 4e9))

    def test_the_schedule_never_trusts_an_old_answer(self):
        self.says("raise SystemExit(3)")
        self.assertEqual(self.view()["asleep"], "nothing to do")
        self.answer.write_text("")   # the page still remembers the first answer
        self.assertEqual(self.view()["asleep"], "nothing to do")
        core.launch("inbox", "minuteur")
        self.assertEqual(self.count(), self.before + 1)
        self.assertEqual(self.view()["asleep"], "")

    def test_run_now_never_asks(self):
        self.says("raise SystemExit(3)")
        core.launch("inbox", "page")
        self.assertEqual(self.count(), self.before + 1)

    def test_a_broken_command_runs_the_task(self):
        for code in ("raise SystemExit(1)", "raise SystemExit(2)", "syntax error ("):
            self.says(code)
            self.assertEqual(self.view()["asleep"], "")
        self.answer.unlink()
        core._ASLEEP.clear()
        self.assertEqual(core.asleep(core.sheet("inbox")), "")
        self.assertEqual(core.asleep({**core.sheet("inbox"), "id": "gone", "needed": ["/no/such/program"]}), "")

    def test_a_paused_task_stays_paused(self):
        self.says("raise SystemExit(3)")
        core.set_paused("inbox", True)
        self.addCleanup(core.set_paused, "inbox", False)
        v = self.view()
        self.assertEqual((v["paused"], v["asleep"]), (True, ""))

    def test_sheet(self):
        t = core.sheet("inbox")
        self.assertEqual(core.check_sheet(t), [])
        self.assertTrue(core.check_sheet({**t, "needed": []}))
        self.assertTrue(core.check_sheet({**t, "needed": "python3 x.py"}))


if __name__ == "__main__":
    unittest.main()
