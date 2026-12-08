import tempfile
import unittest
from pathlib import Path
import duckdb
from app import mza_snapshot
from tests.fixture_schema import KNOWLEDGE_DDL as DDL
from tests.fixture_schema import LEDGER_DDL

class SnapshotTests(unittest.TestCase):
    def test_publish_and_preserve_previous_on_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "closed.duckdb"
            dst = Path(folder) / "snapshot.duckdb"
            db = duckdb.connect(str(src))
            db.execute(DDL)
            db.execute(LEDGER_DDL)
            db.close()
            mza_snapshot.refresh(src, dst)
            original = dst.read_bytes()
            self.assertTrue(original)
            bad = Path(folder) / "bad.duckdb"
            bad.write_bytes(b"invalid")
            with self.assertRaises((duckdb.Error, ValueError)):
                mza_snapshot.refresh(bad, dst)
            self.assertEqual(original, dst.read_bytes())
            self.assertFalse(list(Path(folder).glob(".mza-*")))
            with self.assertRaises(ValueError):
                mza_snapshot.refresh(src, src)

    def test_pending_wal_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "source.duckdb"
            src.touch()
            Path(str(src) + ".wal").touch()
            with self.assertRaises(ValueError):
                mza_snapshot.refresh(src, Path(folder) / "snapshot.duckdb")
