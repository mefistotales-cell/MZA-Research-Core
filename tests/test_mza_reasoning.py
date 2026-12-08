import json
import unittest
from unittest.mock import patch
from app.mza_reasoning import synthesize

RECORD = {"kind":"research","origin":"test","payload":{"title":"Sulama"},"sources":["https://example.org/paper"]}

class ReasoningTests(unittest.TestCase):
    @patch("app.mza_reasoning.model_router.order", return_value=["groq"])
    def test_sources_bound_to_answer(self, _order):
        def route(payload, **kwargs):
            self.assertEqual(kwargs["_names"], ["groq"])
            self.assertTrue(kwargs["_retrying"])
            raw = json.dumps({"answer":"Sulama kaydı bulundu.","evidence_ids":[1],"limitations":"Künye."})
            self.assertTrue(kwargs["validate"](raw))
            return raw
        result = synthesize("sulama", [RECORD], route)
        self.assertEqual(result["mode"], "unverified_model_synthesis")
        self.assertEqual(result["evidence"][0]["sources"], RECORD["sources"])
        self.assertFalse(result["publish_enabled"])

    def test_no_evidence_no_model(self):
        def fail(*args, **kwargs):
            self.fail("Model must not be called")
        self.assertEqual(synthesize("sulama", [], fail)["mode"], "evidence_only")

    @patch("app.mza_reasoning.model_router.order", return_value=["groq"])
    def test_invalid_citation_falls_back(self, _order):
        result = synthesize("sulama", [RECORD], lambda *a, **k: '{"answer":"x","evidence_ids":[99],"limitations":""}')
        self.assertEqual(result["mode"], "evidence_only")

    @patch("app.mza_reasoning.model_router.order", return_value=[])
    def test_no_provider(self, _order):
        self.assertEqual(synthesize("sulama", [RECORD])["mode"], "evidence_only")
