from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import io
import tempfile
import unittest
from pathlib import Path

import pymupdf

from app import ROOT, create_app

SAMPLES = ROOT / "samples"
ITEMS = [
    dict(description="Recycled copier paper, A4", quantity="12", rate="24.00", amount="288.00"),
    dict(description="Archive storage boxes", quantity="8", rate="16.50", amount="132.00"),
    dict(description="Desktop stationery kits", quantity="6", rate="35.00", amount="210.00"),
]


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = create_app(Path(tmp.name) / "test.sqlite")
        self.app.testing = True
        self.client = self.app.test_client()

    def send(self, name, raw=None):
        content = (SAMPLES / name).read_bytes() if raw is None else raw
        response = self.client.post("/upload", data={"invoice": (io.BytesIO(content), name), "extractor": "local"})
        response.request.input_stream.close()
        return response

    def upload(self, name, raw=None):
        result = self.send(name, raw)
        self.assertEqual(result.status_code, 200, result.data)
        return self.client.get(result.json["url"] + "/export").json

    def change(self, invoice, action, **values):
        return self.client.post(f"/invoice/{invoice['id']}/{action}", json={"version": invoice["version"], **values})

    def test_printed_values_and_approval(self):
        row = self.upload("elm-office.pdf")
        page = self.client.get(f"/invoice/{row['id']}").get_data(as_text=True)
        self.assertNotIn("built-in method", page)
        self.assertEqual(row["issues"], {})
        self.assertEqual(row["data"], dict(vendor="Elm Office Supplies", number="ELM-118", issued="2026-06-04",
                         due="2026-07-04", currency="GBP", subtotal="630.00", tax="126.00", total="756.00", items=ITEMS))
        self.assertEqual(row["review_status"], "Needs human review")
        self.assertIn("Needs human review", self.client.get("/register").get_data(as_text=True))
        self.assertEqual(self.change(row, "approve", checked_source=False).status_code, 422)
        self.assertEqual(self.change(row, "approve", checked_source=True).status_code, 200)
        self.assertEqual(self.change(row, "save", data=row["data"]).status_code, 409)
        self.assertEqual(self.upload("elm-office.pdf")["review_status"], "Approved")
        self.assertNotIn("Needs human review", self.client.get("/register").get_data(as_text=True))

    def test_supplier_beside_invoice_title_precedes_tagline(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 60), "Saffron & Sage Catering LLC")
            page.insert_text((400, 60), "INVOICE")
            page.insert_text((50, 80), "COMMERCIAL CATERING & EVENT SERVICES")
            row = self.upload("catering.pdf", doc.tobytes())
        self.assertEqual(row["data"]["vendor"], "Saffron & Sage Catering LLC")

    def test_hourly_service_and_dollar_currency(self):
        from extraction import extract
        text = "Seattle, WA 98101\nBILL TO\nSeattle, WA 98104\nService staff  8 hrs  $45.00/hr  $360.00"
        data, _ = extract(text)
        self.assertEqual(data["items"], [dict(description="Service staff", quantity="8", rate="45.00", amount="360.00")])
        self.assertEqual(data["currency"], "USD")
        self.assertEqual(extract(text.replace("Seattle, WA 98104", ""))[0]["currency"], "")
        self.assertEqual(extract(text + "\nTotal in CAD")[0]["currency"], "CAD")

    def test_latest_invoices_only_lists_approved_records(self):
        elm = self.upload("elm-office.pdf")
        self.assertNotIn("Latest invoices", self.client.get("/register").get_data(as_text=True))
        self.assertEqual(self.change(elm, "approve", checked_source=True).status_code, 200)
        self.upload("northline-0418.pdf")
        for path in ("/", "/register"):
            page = self.client.get(path).get_data(as_text=True)
            sidebar = page.split('<section class="recent">', 1)[1].split("</section>", 1)[0]
            self.assertIn("ELM-118", sidebar)
            self.assertNotIn("NS-2026-0418", sidebar)

    def test_ambiguous_date_and_two_clerks(self):
        row = self.upload("northline-0418.pdf")
        self.assertEqual(set(row["issues"]), {"issued"})
        self.assertEqual(row["data"]["issued"], "04/06/2026")
        self.assertEqual(self.change(row, "approve", checked_source=True).status_code, 422)
        data = dict(row["data"], issued="2026-06-04")
        self.assertEqual(self.change(row, "save", data=data).status_code, 200)
        self.assertEqual(self.change(row, "save", data=data).status_code, 409)
        saved = self.upload("northline-0418.pdf")
        self.assertEqual(saved["data"]["issued"], "2026-06-04")
        self.assertEqual(saved["original"]["issued"], "04/06/2026")
        self.assertFalse(saved["issues"])

    def test_supplier_arithmetic_and_incomplete_date(self):
        wrong = self.upload("incorrect-total.pdf")
        self.assertEqual(set(wrong["issues"]), {"total"})
        self.assertEqual(wrong["data"]["total"], "765.00")
        self.assertEqual(self.change(wrong, "approve", checked_source=True).status_code, 422)
        missing = self.upload("missing-due-date.pdf")
        self.assertEqual(set(missing["issues"]), {"due"})
        self.assertEqual(missing["data"]["due"], "")

    def test_optional_manual_bank_details(self):
        row = self.upload("elm-office.pdf")
        url = f"/invoice/{row['id']}"
        bank = {"account": "00001234"}
        self.assertEqual(self.change(row, "bank-details", bank=bank).status_code, 200)
        self.assertIn('value="00001234"', self.client.get(url).get_data(as_text=True))
        self.assertNotIn("00001234", self.client.get(url + "/export").get_data(as_text=True))
        self.assertEqual(self.change(row, "bank-details", bank={}).status_code, 409)
        saved = self.client.get(url + "/export").json
        self.assertEqual(self.change(saved, "approve", checked_source=True).status_code, 200)
        locked = self.client.get(url + "/export").json
        self.assertEqual(self.change(locked, "bank-details", bank={}).status_code, 409)

    def test_saved_total_reconciles_after_printed_discount(self):
        row = self.upload("elm-office.pdf")
        data = dict(row["data"], total="£706.00", issued="Jun 4, 2026")
        result = self.change(row, "save", data=data)
        self.assertIn("total", result.json["issues"])
        saved = self.upload("elm-office.pdf")
        self.assertEqual(saved["data"]["issued"], "2026-06-04")
        data["discount"] = "-£50.00"
        self.assertEqual(self.change(saved, "save", data=data).json["issues"], {})
        self.assertEqual(self.upload("elm-office.pdf")["data"]["discount"], "50.00")

    def test_printed_delivery_fee_and_credit(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 60), "\n".join([
                "Supplier: Test Supplies Ltd", "Invoice number: AC-81",
                "Invoice date: 2026-06-04", "Due date: 2026-07-04", "Currency: GBP",
                "Stationery kits  2  30.00  60.00", "Subtotal: 60.00", "Tax: 12.00",
                "Delivery charge: 5.00", "Returned packaging credit: -2.00", "Total due: 75.00",
            ]))
            row = self.upload("delivery-and-credit.pdf", doc.tobytes())
        self.assertEqual(set(row["issues"]), {"total"})
        entries = [dict(label="Delivery charge", amount="5.00"),
                   dict(label="Returned packaging credit", amount="-2.00")]
        self.assertEqual(self.change(row, "adjustments", entries=entries).status_code, 200)
        url = f"/invoice/{row['id']}"
        saved = self.client.get(url + "/export").json
        self.assertEqual(saved["issues"], {})
        self.assertEqual(self.change(saved, "adjustments", entries=[dict(label="", amount="3")]).status_code, 400)
        self.assertEqual(self.change(saved, "approve", checked_source=True).status_code, 200)
        with pymupdf.open(stream=self.client.get(url + "/review.pdf").data, filetype="pdf") as pdf:
            self.assertIn("Delivery charge", "".join(page.get_text() for page in pdf))

    def test_reprints_and_retries(self):
        first = self.upload("elm-office.pdf")
        retry = self.send("renamed.pdf", (SAMPLES/"elm-office.pdf").read_bytes()).json
        self.assertTrue(retry["existing"])
        self.assertEqual(retry["url"], f"/invoice/{first['id']}")
        second = self.upload("elm-reprint.pdf")
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(second["matches"], [])
        self.assertEqual(self.change(second, "approve", checked_source=True).status_code, 200)
        self.assertEqual(self.change(first, "approve", checked_source=True).status_code, 409)
        self.assertIn("duplicate", self.upload("elm-office.pdf")["issues"])

    def test_simultaneous_duplicate_approvals(self):
        copies = [self.upload(name) for name in ("elm-office.pdf", "elm-reprint.pdf")]
        ready = Barrier(2)

        def approve(copy):
            client = self.app.test_client()
            ready.wait(timeout=5)
            return client.post(f"/invoice/{copy['id']}/approve",
                               json={"version": copy["version"], "checked_source": True})

        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(approve, copies))
        self.assertCountEqual([r.status_code for r in responses], [200, 409])
        for copy, response in zip(copies, responses):
            saved = self.client.get(f"/invoice/{copy['id']}/export").json
            self.assertEqual(saved["approved"], response.status_code == 200)
            if response.status_code == 409:
                self.assertIn("already approved", response.json["error"])
                self.assertIn("duplicate", saved["issues"])

    def test_ocr_photo_and_image_only_pdf(self):
        for name in ("westbrook-scan.jpg", "westbrook-image-only.pdf"):
            with self.subTest(name=name):
                row = self.upload(name)
                self.assertEqual(row["scanned"], [1])
                self.assertEqual(row["data"], dict(vendor="Westbrook Paper Ltd", number="WP-231",
                    issued="2026-06-04", due="2026-07-04", currency="GBP",
                    subtotal="630.00", tax="126.00", total="756.00", items=ITEMS))
                self.assertFalse(row["issues"])
                self.assertFalse(row["matches"])

    def test_wrapped_item_requires_manual_entry(self):
        row = self.upload("harbour-receipt.pdf")
        page = self.client.get(f"/invoice/{row['id']}").get_data(as_text=True)
        self.assertIn(row["issues"]["items"], page)
        self.assertEqual(set(row["issues"]), {"items"})
        self.assertEqual(row["data"], dict(vendor="Harbour Works LLC", number="HW-19", issued="2026-03-03",
                          due="2026-03-18", currency="USD", subtotal="115.00", tax="0.00", total="115.00", items=[]))
        data = dict(row["data"], items=[dict(description="Equipment hire (two days)", quantity="2",
                                             rate="57.50", amount="115.00")])
        self.assertEqual(self.change(row, "save", data=data).status_code, 200)
        self.assertFalse(self.upload("harbour-receipt.pdf")["issues"])
        data["items"][0]["quantity"] = "1"
        self.change(self.upload("harbour-receipt.pdf"), "save", data=data)
        self.assertIn("items", self.upload("harbour-receipt.pdf")["issues"])

    def test_mixed_pdf_and_unreadable_uploads(self):
        with pymupdf.open(SAMPLES/"elm-office.pdf") as doc, pymupdf.open() as extra:
            extra.new_page().insert_text((50,50), "Delivery note attached. Please retain this supporting document for council records.")
            doc.insert_pdf(extra, start_at=0)
            row = self.upload("two-pages.pdf", doc.tobytes())
        self.assertEqual(row["pages"], 2)
        self.assertEqual(self.client.get(f"/invoice/{row['id']}/page/2").mimetype, "image/jpeg")
        self.assertEqual(self.send("broken.pdf", b"%PDF- garbage").status_code, 422)
        self.assertEqual(self.send("notes.txt", b"plain text").status_code, 422)
        self.assertEqual(self.send("big.png", b"x" * (10*1024*1024+1)).status_code, 413)


if __name__ == "__main__":
    unittest.main()
