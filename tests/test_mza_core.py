import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import mza_core, master_orchestrator

class MZACoreTests(unittest.TestCase):
    def test_existing_graph(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.sqlite"
            master_orchestrator.start(path, "r1", "sulama")
            plan = mza_core.plan_next(path, "r1")
            self.assertIn("coverage", plan["next_steps"])
            self.assertFalse(plan["publish_enabled"])
            self.assertEqual(master_orchestrator.report(path, "r1")["states"]["coverage"], "pending")

    def test_human_gate(self):
        with patch("app.mza_core.orchestration.report", return_value={
            "ready": ["approval", "publication", "live_verification"],
            "blocked": [], "complete": False}):
            plan = mza_core.plan_next("unused", "r1")
            self.assertEqual(plan["next_steps"], [])
            self.assertEqual(len(plan["human_gate"]), 3)

    def test_unknown_run(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                mza_core.plan_next(Path(directory) / "tasks.sqlite", "unknown")
