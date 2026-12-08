import json
import tempfile
import unittest
from pathlib import Path

from app.document_search import build, search


class DocumentSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.obs = self.folder / "obs.json"
        self.obs.write_text(json.dumps({"observations": [
            {"source": "https://example.org/data", "subject": "wheat", "method": "buğday verimi",
             "metric": "yield", "period": "2023", "region": "TR", "unit": "kg/da",
             "value": "322", "source_record": "tablo 2"}]}))

    def test_verified_values_and_rollback(self):
        build(self.folder, self.obs)
        row, = search(self.folder, "buğday", True)
        self.assertEqual((row["locator"], row["fields"]["value"]), ("tablo 2", "322"))
        self.obs.write_text("{")
        with self.assertRaises(ValueError):
            build(self.folder, self.obs)
        self.assertEqual(search(self.folder, "buğday", True)[0]["id"], row["id"])

    def test_discovery_is_not_verification(self):
        paper = {"url": "https://doi.org/10.1/example", "doi": "10.1/example", "title": "Dairy study"}
        (self.folder / "science-report.json").write_text(json.dumps({"results": {"a": [paper], "b": [paper]}}))
        build(self.folder, self.obs)
        self.assertEqual([r["state"] for r in search(self.folder, "dairy")], ["metadata"])
        self.assertEqual(search(self.folder, "dairy", True), [])

    def test_failed_web_fetch_and_conflicting_table(self):
        (self.folder / "content-report.json").write_text(json.dumps({"records": [
            {"url": "https://example.org/news", "status": "failed", "title": "Tarla", "preview": "ignored"}]}))
        (self.folder / "pdf-tables.json").write_text(json.dumps({"results": [
            {"source": "https://example.org/data", "status": "uyuşmuyor", "method": "arpa",
             "source_record": "sayfa 3", "value": "17"}]}))
        build(self.folder, self.obs)
        self.assertEqual(search(self.folder, "tarla")[0]["excerpt"], "")
        self.assertEqual(search(self.folder, "arpa", True), [])
        self.assertEqual(search(self.folder, "!?"), [])
