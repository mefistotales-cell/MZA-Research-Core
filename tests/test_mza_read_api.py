import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import duckdb
from app import mza_read_api
from tests.fixture_schema import KNOWLEDGE_DDL as DDL
from fastapi import HTTPException

class ReadBridgeTests(unittest.TestCase):
    def test_real_archive_query(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "snapshot.duckdb")
            db = duckdb.connect(path)
            db.execute(DDL)
            db.execute("INSERT INTO knowledge_entries VALUES (?, ?, ?, ?, ?, ?, current_date)",
                       ["technology", "irrigation", "v1", '{"title":"damla sulama"}',
                        '["https://example.org/test"]', "test"])
            db.close()
            with patch.dict(os.environ, {"MZA_ARCHIVE_SNAPSHOT": path}):
                result = mza_read_api.knowledge("sulama", 5)
                self.assertEqual(result["results"][0]["sources"], ["https://example.org/test"])
                self.assertEqual(mza_read_api.status()["knowledge_versions"], 1)
                self.assertEqual(mza_read_api.knowledge("' OR 1=1 --", 5)["results"], [])

    def test_missing_archive(self):
        with patch.dict(os.environ, {"MZA_ARCHIVE_SNAPSHOT": ""}):
            with self.assertRaises(HTTPException) as error:
                mza_read_api.status()
            self.assertEqual(error.exception.status_code, 503)

    def test_auth(self):
        with patch.dict(os.environ, {"MZA_READ_TOKEN": "a" * 40}):
            mza_read_api.auth("a" * 40)
            with self.assertRaises(HTTPException):
                mza_read_api.auth("bad")
