import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from app import ROOT, create_app
import gemini
from extraction import DocumentError, FIELDS, extract, read_document


class GeminiIntegrationTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.client = create_app(Path(folder.name) / "db").test_client()
        self.raw = (ROOT / "samples" / "northline-0418.pdf").read_bytes()
        text, _, _ = read_document(self.raw)
        data, evidence = extract(text)
        self.prediction = dict(data, evidence={k: evidence.get(k, "") for k in FIELDS})
        key = patch("gemini.api_key", return_value="unit-test-placeholder")
        key.start()
        self.addCleanup(key.stop)

    def upload(self, provider=None):
        form = {"invoice": (io.BytesIO(self.raw), "invoice.pdf")}
        if provider is not None:
            form["extractor"] = provider
        return self.client.post("/upload", data=form)

    def exported(self, response):
        self.assertEqual(response.status_code, 200)
        return self.client.get(response.json["url"] + "/export").json

    def reply(self, req, timeout):
        self.assertEqual(req.full_url, gemini.URL)
        self.assertNotIn("unit-test-placeholder", req.full_url)
        body = json.loads(req.data)
        inline = body["contents"][0]["parts"][0]["inlineData"]
        self.assertEqual(base64.b64decode(inline["data"]), self.raw)
        self.assertEqual(inline["mimeType"], "application/pdf")
        result = {"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(self.prediction)}]}}]}
        return io.BytesIO(json.dumps(result).encode())

    def test_default_reads_new_pdf_with_gemini_once(self):
        with patch("gemini.urlopen", side_effect=self.reply) as api:
            record = self.exported(self.upload())
            self.assertEqual(record["extractor"], gemini.MODEL)
            self.assertFalse(record["local_fallback"])
            self.assertEqual(record["data"]["issued"], "04/06/2026")
            self.assertIn("issued", record["issues"])
            self.assertTrue(self.upload().json["existing"])
            api.assert_called_once()

    def test_explicit_local_and_gemini_modes(self):
        with patch("gemini.urlopen", side_effect=self.reply) as api:
            with patch("app.extract", wraps=extract) as local_read:
                data, evidence = extract(read_document(self.raw)[0])
                local_read.return_value = (dict(data, due=""), evidence)
                local = self.exported(self.upload("local"))
            self.assertEqual(local["data"]["due"], "")
            self.assertFalse(local["local_fallback"])
            api.assert_not_called()
            record = self.exported(self.upload())
            self.assertEqual(record["data"]["due"], "2026-07-04")
            self.assertEqual(record["id"], local["id"])
            self.assertEqual(record["extractor"], gemini.MODEL)
            api.assert_called_once()

    def test_rate_limit_falls_back_to_pdf_text(self):
        with patch("gemini.urlopen", side_effect=HTTPError(gemini.URL, 429, "quota", {}, None)) as api:
            record = self.exported(self.upload())
            self.assertEqual(record["extractor"], "local")
            self.assertTrue(record["local_fallback"])
            self.assertEqual(record["data"]["vendor"], "Northline Supply Co.")
            self.assertIn("issued", record["issues"])
            self.assertTrue(self.upload().json["existing"])
            self.assertEqual(api.call_count, 2)

    def test_unavailable_primary_records_the_responding_model(self):
        result = {"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(self.prediction)}]}}]}
        unavailable = HTTPError(gemini.URL, 503, "unavailable", {}, None)
        with patch("gemini.urlopen", side_effect=[unavailable, io.BytesIO(json.dumps(result).encode())]) as api:
            record = self.exported(self.upload("gemini"))
        self.assertIn(gemini.FALLBACK_MODEL, api.call_args.args[0].full_url)
        self.assertEqual(record["extractor"], gemini.FALLBACK_MODEL)
        self.assertFalse(record["local_fallback"])

    def test_explicit_gemini_reports_an_outage(self):
        with patch("gemini.urlopen", side_effect=HTTPError(gemini.URL, 503, "unavailable", {}, None)):
            self.assertEqual(self.upload("gemini").status_code, 503)

    def test_missing_key_and_timeout_fall_back_to_local(self):
        with patch("gemini.api_key", return_value=""), patch("gemini.urlopen") as api:
            self.assertTrue(self.exported(self.upload())["local_fallback"])
            api.assert_not_called()
        self.raw = (ROOT / "samples" / "incorrect-total.pdf").read_bytes()
        with patch("gemini.urlopen", side_effect=TimeoutError):
            record = self.exported(self.upload())
            self.assertTrue(record["local_fallback"])
            self.assertIn("total", record["issues"])

    def test_saved_corrections_and_approvals_take_precedence(self):
        url = self.upload("local").json["url"]
        record = self.client.get(url + "/export").json
        record["data"]["issued"] = "2026-06-04"
        self.client.post(url + "/save", json={"version":1, "data":record["data"]})
        with patch("gemini.urlopen", side_effect=self.reply) as api:
            refreshed = self.exported(self.upload())
            self.assertEqual(refreshed["extractor"], gemini.MODEL)
            self.assertEqual(self.exported(self.upload())["data"]["issued"], "2026-06-04")
            self.client.post(url + "/approve", json={"version":refreshed["version"], "checked_source":True})
            self.assertTrue(self.exported(self.upload())["approved"])
            api.assert_called_once()

    def test_invalid_api_response_falls_back_to_ocr(self):
        for name in ("westbrook-scan.jpg", "westbrook-image-only.pdf"):
            with self.subTest(name=name):
                self.raw = (ROOT / "samples" / name).read_bytes()
                with patch("gemini.urlopen", return_value=io.BytesIO(b'{"candidates":[]}')):
                    record = self.exported(self.upload())
                self.assertTrue(record["local_fallback"])
                self.assertEqual(record["scanned"], [1])
                self.assertEqual(record["data"]["number"], "WP-231")
                self.assertIn("Westbrook Paper Ltd", record["text"])
                self.assertFalse(record["matches"])

    def test_both_extractors_fail_without_saving_a_partial_record(self):
        self.raw = (ROOT / "samples" / "westbrook-scan.jpg").read_bytes()
        with patch("gemini.urlopen", side_effect=TimeoutError), patch("extraction.ocr", side_effect=DocumentError("OCR failed")):
            self.assertEqual(self.upload().status_code, 422)
        with patch("gemini.api_key", return_value=""):
            self.assertFalse(self.upload().json["existing"])
