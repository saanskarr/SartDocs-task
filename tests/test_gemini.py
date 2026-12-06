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
from extraction import FIELDS, extract, read_document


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

    def upload(self, provider="gemini"):
        return self.client.post("/upload", data={"invoice": (io.BytesIO(self.raw), "invoice.pdf"),
                                                  "extractor": provider})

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

    def test_raw_pdf_opt_in_reuses_local_record_and_preserves_date_flag(self):
        with patch("gemini.urlopen", side_effect=self.reply) as api:
            local = self.upload("local").json
            api.assert_not_called()
            cloud = self.upload().json
            self.assertEqual(cloud["url"], local["url"])
            record = self.client.get(cloud["url"] + "/export").json
            self.assertEqual(record["extractor"], gemini.MODEL)
            self.assertEqual(record["data"]["issued"], "04/06/2026")
            self.assertIn("issued", record["issues"])
            self.assertTrue(self.upload().json["existing"])
            api.assert_called_once()

    def test_error_does_not_replace_local_extraction(self):
        url = self.upload("local").json["url"]
        with patch("gemini.urlopen", side_effect=HTTPError(gemini.URL, 429, "quota", {}, None)):
            self.assertEqual(self.upload().status_code, 429)
        self.assertEqual(self.client.get(url + "/export").json["extractor"], "local")
        self.prediction["items"] = ["invalid"]
        with patch("gemini.urlopen", side_effect=self.reply):
            self.assertEqual(self.upload().status_code, 502)
        self.assertEqual(self.client.get(url + "/export").json["version"], 1)

    def test_saved_corrections_take_precedence(self):
        url = self.upload("local").json["url"]
        record = self.client.get(url + "/export").json
        record["data"]["issued"] = "2026-06-04"
        self.client.post(url + "/save", json={"version":1, "data":record["data"]})
        with patch("gemini.urlopen") as api:
            self.assertEqual(self.upload().status_code, 422)
            api.assert_not_called()

    def test_scan_goes_to_gemini_without_tesseract(self):
        self.raw = (ROOT / "samples" / "westbrook-scan.jpg").read_bytes()
        def reply(req, timeout):
            image = json.loads(req.data)["contents"][0]["parts"][0]["inlineData"]
            self.assertEqual(image["mimeType"], "image/jpeg")
            self.assertEqual(base64.b64decode(image["data"]), self.raw)
            return io.BytesIO(b'{"candidates":[]}')
        with patch("extraction.ocr", side_effect=AssertionError("unexpected local OCR")), patch("gemini.urlopen", side_effect=reply):
            self.assertEqual(self.upload().status_code, 502)
        with patch("gemini.api_key", return_value=""), patch("gemini.urlopen") as api:
            self.assertEqual(self.upload().status_code, 503)
            api.assert_not_called()
