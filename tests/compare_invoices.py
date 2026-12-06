"""Compare local extraction or live Gemini with the printed fields in the eight fixtures."""
import argparse
import io
import sys
import tempfile
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gemini
from app import ROOT, create_app
from test_review import ITEMS

BASE = dict(issued="2026-06-04", due="2026-07-04", currency="GBP",
            subtotal="630.00", tax="126.00", total="756.00", items=ITEMS)
CASES = [
    ("northline-0418.pdf", "Northline Supply Co.", "NS-2026-0418", {"issued":"04/06/2026"}, {"issued"}),
    ("elm-office.pdf", "Elm Office Supplies", "ELM-118", {}, set()),
    ("elm-reprint.pdf", "Elm Office Supplies", "ELM-118", {}, {"duplicate"}),
    ("incorrect-total.pdf", "Cedar Repairs Ltd", "CR-905", {"total":"765.00"}, {"total"}),
    ("missing-due-date.pdf", "Mere Goods Ltd", "MG-77", {"due":""}, {"due"}),
    ("westbrook-scan.jpg", "Westbrook Paper Ltd", "WP-231", {}, set()),
    ("westbrook-image-only.pdf", "Westbrook Paper Ltd", "WP-231", {}, {"duplicate"}),
    ("harbour-receipt.pdf", "Harbour Works LLC", "HW-19",
     dict(issued="2026-03-03", due="2026-03-18", currency="USD", subtotal="115.00", tax="0.00",
          total="115.00", items=[dict(description="Equipment hire (two days)", quantity="2", rate="57.50", amount="115.00")]), set()),
]


def compare(want, got, path=""):
    if isinstance(want, dict):
        return [diff for key, value in want.items() for diff in compare(value, got[key], path + "." + key)]
    if isinstance(want, list):
        diffs = [] if len(want) == len(got) else [f"item count {len(got)}, expected {len(want)}"]
        for i, (a, b) in enumerate(zip(want, got), 1):
            diffs.extend(compare(a, b, f"row {i}"))
        return diffs
    if path.split(".")[-1] in {"subtotal", "tax", "total", "quantity", "rate", "amount"}:
        try:
            if Decimal(want) == Decimal(got):
                return []
        except InvalidOperation:
            pass
    return [] if got == want else [f"{path.lstrip('.')}: {got!r}, expected {want!r}"]


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("provider", choices=["local", "gemini"])
    provider = args.parse_args().provider
    if provider == "gemini" and not gemini.api_key():
        sys.exit("Live test needs GEMINI_API_KEY or instance/gemini.key.")
    print("Extractor:", gemini.MODEL if provider == "gemini" else "local", flush=True)
    matches = 0
    with tempfile.TemporaryDirectory() as tmp:
        client = create_app(Path(tmp) / "evaluation.sqlite").test_client()
        for index, (filename, vendor, number, changes, expected_flags) in enumerate(CASES):
            if index and provider == "gemini":
                time.sleep(13)
            raw = (ROOT / "samples" / filename).read_bytes()
            response = client.post("/upload", data={"invoice":(io.BytesIO(raw), filename), "extractor":provider})
            if response.status_code != 200:
                print(f"{filename}: HTTP {response.status_code}, {response.json['error']}", flush=True)
                if response.status_code in (429, 502, 503):
                    sys.exit("Stopped after provider error. Remaining fixtures were not scored.")
                continue
            record = client.get(response.json["url"] + "/export").json
            if record["local_fallback"]:
                sys.exit(f"{filename}: Gemini failed; local fallback succeeded. This invoice was not scored for Gemini.")
            assert record["extractor"] == (gemini.MODEL if provider == "gemini" else "local")
            expected = dict(BASE, vendor=vendor, number=number)
            expected.update(changes)
            diffs = compare(expected, record["data"])
            if set(record["issues"]) != expected_flags:
                diffs.append(f"flags {sorted(record['issues'])}, expected {sorted(expected_flags)}")
            matches += not diffs
            print(f"{filename}: " + ("; ".join(diffs) if diffs else "all values and flags matched"), flush=True)
    print(f"{matches}/{len(CASES)} invoices matched all expected fields, items and flags.")


if __name__ == "__main__":
    main()
