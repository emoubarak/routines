"""The earlier format (names of files and keys): readable as it is, migrated and restored byte for byte, and a pause
state that cannot be read never means "nothing is paused". The French words below ARE the earlier format."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402

sys.path.insert(0, str(_env.ROOT))
if "ROUTINES_SYSTEMCTL" not in os.environ:
    _env.set_up()
from routines_core import compat, core, migrate  # noqa: E402

SHEET = '''# nom = "a comment stays"
nom = "Replies"
quand = "daily"   # moteur: kept in comments
moteur = "script"
commande = [
  "true",
]
consigne = """
nom = "not a key, part of the text"
"""
sortie = "brouillons"
'''
DRAFT = {"id": "1", "titre": "T", "texte": "hello", "statut": "valide", "lien": "", "contexte": "", "ref": "a|b",
         "fil": [{"de": "eux", "auteur": "x", "texte": "hi", "date": ""}]}


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1))


def snapshot(*folders: Path) -> dict:
    return {str(p): p.read_bytes() if p.is_file() else None for folder in folders for p in sorted(folder.rglob("*"))}


class Earlier(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="routines-migrate-"))
        self.data, self.tasks, self.units = self.root / "data", self.root / "tasks", self.root / "units"
        self.units.mkdir()
        self.run_dir = self.data / "passages" / "replies" / "20260101-000000"
        write(self.tasks / "replies.toml", SHEET)
        write(self.data / "etat.json", {"pauses": {"replies": {"depuis": 1, "par": "page"}}})
        write(self.run_dir / "passage.json", {"tache": "replies", "passage": "20260101-000000", "statut": "ok",
                                              "debut": 5, "brouillons": 1, "brouillons_normalises": True})
        write(self.run_dir / "brouillons.json", [DRAFT])
        write(self.run_dir / "resultat.md", "done\n")
        write(self.run_dir / "bilan.json", "not json {")
        (self.data / "demandes").mkdir()
        for name, value in (("DATA", self.data), ("TASKS", self.tasks), ("UNITS_DIR", self.units)):
            patch = mock.patch.object(core, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(shutil.rmtree, self.root, True)

    def migrate(self) -> Path:
        backup = self.root / "backup"
        migrate.apply(self.data, self.tasks, backup)
        return backup

    def test_every_table_is_idempotent(self):
        for name in dir(compat):
            table = getattr(compat, name)
            if name.isupper() and isinstance(table, dict):
                clash = {new for old, new in table.items() if new != old and new in table}
                self.assertFalse(clash, f"{name}: a new name is also an earlier one")

    def test_the_earlier_state_is_refused_never_read_as_nothing_paused(self):
        with self.assertRaises(core.Refused):
            core.read_state()
        for act in (core.apply, core.catch_up, lambda: core.set_paused("replies", False)):
            with self.assertRaises(core.Refused):
                act()
        self.assertEqual(core.launch("replies", "timer"), 1)
        self.assertEqual(list(self.units.iterdir()), [])

    def test_a_damaged_state_is_refused(self):
        self.migrate()
        (self.data / "state.json").write_text("{half")
        with self.assertRaises(core.Refused):
            core.read_state()
        self.assertEqual(core.launch("replies", "timer"), 1)

    def test_earlier_drafts_and_sheets_read_without_migrating(self):
        (self.data / "etat.json").unlink()
        self.assertEqual(core.sheet("replies")["name"], "Replies")
        [b] = core.all_drafts()
        self.assertEqual((b["text"], b["status"], b["thread"][0]["author"]), ("hello", "valide", "x"))

    def test_migrate_keeps_meaning_then_restore_gives_the_same_bytes(self):
        before = snapshot(self.data, self.tasks)
        backup = self.migrate()
        self.assertEqual(list(core.read_state()["pauses"]), ["replies"])
        new_run = self.data / "runs" / "replies" / "20260101-000000"
        self.assertEqual(json.loads((new_run / "run.json").read_text())["status"], "ok")
        self.assertEqual(json.loads((new_run / "drafts.json").read_text())[0]["text"], "hello")
        self.assertEqual((new_run / "report.json").exists(), False)
        self.assertEqual((new_run / "bilan.json").read_text(), "not json {")   # unreadable: left as it is
        sheet = (self.tasks / "replies.toml").read_text()
        self.assertIn('# nom = "a comment stays"', sheet)
        self.assertIn('nom = "not a key, part of the text"', sheet)
        self.assertEqual(tomllib.loads(sheet), compat.keys(compat.SHEET, tomllib.loads(SHEET)))
        self.assertEqual(migrate.plan_data(self.data)["moves"], [])
        self.assertFalse(migrate.needed(self.data))
        migrate.restore(backup)
        self.assertEqual(snapshot(self.data, self.tasks), before)

    def test_restore_refuses_after_a_draft_changed(self):
        backup = self.migrate()
        drafts = self.data / "runs" / "replies" / "20260101-000000" / "drafts.json"
        drafts.write_text(drafts.read_text().replace('"valide"', '"publie"'))
        after = snapshot(self.data, self.tasks)
        with self.assertRaisesRegex(RuntimeError, "nothing restored"):
            migrate.restore(backup)
        self.assertEqual(snapshot(self.data, self.tasks), after)

    def test_restore_refuses_after_a_pause_changed(self):
        backup = self.migrate()
        write(self.data / "state.json", {"pauses": {}})
        with self.assertRaisesRegex(RuntimeError, "state.json"):
            migrate.restore(backup)

    def test_keep_current_rolls_back_an_installation_used_since(self):
        backup = self.migrate()
        drafts = self.data / "runs" / "replies" / "20260101-000000" / "drafts.json"
        drafts.write_text(drafts.read_text().replace('"valide"', '"publie"'))
        write(self.data / "state.json", {"pauses": {}})
        migrate.restore(backup, keep_current=True)
        old = self.data / "passages" / "replies" / "20260101-000000"
        b = json.loads((old / "brouillons.json").read_text())[0]
        self.assertEqual((b["texte"], b["statut"]), ("hello", "publie"))
        self.assertEqual(json.loads((self.data / "etat.json").read_text())["pauses"], {})
        self.assertFalse((self.data / "state.json").exists())
        self.assertFalse((self.data / "runs" / "replies" / "20260101-000000" / "drafts.json").exists())

    def test_a_run_made_since_goes_back_under_the_earlier_names(self):
        backup = self.migrate()
        since = self.data / "runs" / "replies" / "20260102-000000"
        write(since / "run.json", {"task": "replies", "run": "20260102-000000", "status": "ok"})
        write(since / "result.md", "new\n")
        migrate.restore(backup)
        old = self.data / "passages" / "replies" / "20260102-000000"
        self.assertEqual(json.loads((old / "passage.json").read_text())["statut"], "ok")
        self.assertEqual((old / "resultat.md").read_text(), "new\n")

    def test_refuses_while_a_run_holds_its_lock(self):
        import fcntl
        lock = self.data / "verrous" / "replies.lock"
        write(lock, "")
        with open(lock) as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            with self.assertRaisesRegex(RuntimeError, "running now"):
                self.migrate()
        self.assertTrue((self.run_dir / "passage.json").exists())

    def test_earlier_verbs_print_the_earlier_keys(self):
        from routines_core import cli
        self.migrate()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["valides", "replies"]), 0)
            self.assertEqual(cli.main(["drafts", "list", "--task", "replies", "--state", "approved", "--json"]), 0)
        old, new = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual((old[0]["texte"], old[0]["statut"], old[0]["tache"]), ("hello", "valide", "replies"))
        self.assertEqual((new[0]["text"], new[0]["status"], new[0]["task"]), ("hello", "approved", "replies"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("routines_entry", _env.ROOT / "routines.py")
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        self.assertEqual(entry.brouillons_tous()[0]["tache"], "replies")
        self.assertEqual(entry.etat()["pauses"]["replies"]["par"], "page")

    def test_only_an_approved_draft_is_published_and_approvals(self):
        from routines_core import cli
        self.migrate()
        items = cli.approval_items()
        self.assertEqual([(x["id"], x["status"]) for x in items], [("replies/20260101-000000/1", "approved")])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["approvals", "decide", items[0]["id"], "reject"]), 1)   # not pending


if __name__ == "__main__":
    unittest.main()
