import tempfile
import unittest
from pathlib import Path
from app import mza_tasks, master_orchestrator

class MzaTaskTests(unittest.TestCase):
    def test_persistent_idempotent_proposal(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tasks.sqlite"
            first = mza_tasks.propose(path, "  mısır   sulama ")
            second = mza_tasks.propose(path, "mısır sulama")
            self.assertEqual(first["id"], second["id"])
            self.assertFalse(first["executed"])
            self.assertFalse(first["publish_enabled"])
            self.assertEqual(mza_tasks.inspect(path, first["id"])["next_steps"], first["next_steps"])
            with master_orchestrator.db(path) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM orchestration_runs").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT count(*) FROM orchestration_audit").fetchone()[0], 0)

    def test_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tasks.sqlite"
            for topic in ("", "a", "x"*241, None, "abc\x00def"):
                with self.assertRaises(ValueError):
                    mza_tasks.propose(path, topic)
            with self.assertRaises(ValueError):
                mza_tasks.inspect(path, "../foreign-run")
