# Invoice verification log

Tested on 6 December 2026 with Python 3.12.2, PyMuPDF 1.28.2 and Tesseract 5.5.1. The fixtures contain fictional suppliers. All went through the same upload endpoint a clerk uses.

| Invoice | Expected from the source | Observed result |
| --- | --- | --- |
| northline-0418.pdf | NS-2026-0418, issued 04/06/2026, total GBP 756.00 | Preserved the printed date and blocked approval. After entering a confirmed ISO date in the test, the check cleared and the original value remained in the export. |
| elm-office.pdf | ELM-118, issued 4 June, due 4 July 2026. Three line amounts of 288.00, 132.00 and 210.00. Subtotal 630.00, VAT 126.00, total GBP 756.00. | All eight fields and all twelve line-item values matched the expected data. Approval required source confirmation. |
| elm-reprint.pdf | A different PDF containing the same supplier and invoice number as the Elm invoice | Retained both sources and blocked approval of the reprint. Uploading the original bytes under a different filename reopened the original record. |
| incorrect-total.pdf | Cedar Repairs printed 765.00, although 630.00 + 126.00 equals 756.00 | Extracted the printed 765.00, flagged the discrepancy and rejected approval. A supplier discrepancy should stay on hold until clarified. |
| missing-due-date.pdf | Mere Goods omitted its due date | Left the due date blank and flagged it. |
| westbrook-scan.jpg | Slightly skewed, low-contrast JPEG. WP-231, three line items, GBP 756.00. | OCR matched the expected fields and every line value on this fixture. It misread decorative letterhead text and the page counter. The source text tab retains those errors. |
| westbrook-image-only.pdf | An image-only PDF of the Westbrook scan | Detected the scanned page, ran OCR, and recovered the same fields and rows. When uploaded after the JPEG, it triggered a duplicate hold. |
| harbour-receipt.pdf | Narrow US receipt with a wrapped item description, two units at 57.50, zero tax, USD 115.00 | Found the header fields and totals but missed the line item. Approval stayed blocked. Entering the source row cleared the flag. Changing its quantity to one brought the arithmetic flag back. |

## How to repeat the checks

Install the packages in requirements.txt and Tesseract with the English language model. From the project directory run:

```sh
python -m unittest discover -s tests -v
```

The seven test methods use temporary SQLite databases. Expected values are written independently of the extraction functions. The assertions cover original values, corrections, duplicate handling, stale writes, locked approvals, invalid files, the upload limit and access to a second PDF page. The fixtures are committed, so regenerating them is optional. Their generation script additionally uses ReportLab.

The first extraction pass missed both dates in the side-by-side address and date columns. Inspecting the source text showed the address at the start of each affected line. The parser now recognizes the date label within those lines. The wrapped receipt row remains a known extraction miss.

A desktop Chromium run exercised upload, field evidence, line items, approval, reprint detection and reopening the register. A separate 390-pixel-wide browser check saved a field correction and confirmed that approval checks reran. The [README](README.md#demo-watch-the-walkthrough-on-google-drive) links to the walkthrough.

These examples check specific behaviours. They do not establish an accuracy rate across council suppliers.

## Browser regression checks

The repeatable browser suite passed on desktop (1366 × 900) and at a mobile viewport (390 × 844) in Chromium. Each run starts a local Flask server on an unused port with a temporary register.

- Approved the clean Elm invoice after confirming the source. Downloaded and parsed its JSON, checking the approved state, GBP 756.00 total and three line items. The approved fields were read-only.
- Uploaded identical bytes again and reopened the original record. A separately generated reprint triggered a duplicate hold.
- Checked keyboard cancellation and saved an inline date correction at mobile width. A stale second tab received a conflict and showed the first clerk’s correction after reloading.
- Entered the wrapped Harbour receipt row by hand. Saving returned to the line-items tab, displayed the new row, and enabled approval.
- Uploaded a corrupt PDF, then recovered within the same dialog by choosing a valid scan. The JPEG and image-only PDF went through OCR and the second copy was held as a duplicate.

With the Python environment active, Node.js installed and the app dependencies available, run the following from the repository root.

```sh
npm install --no-save --package-lock=false playwright@1.62.1
npx playwright install chromium
node tests/browser.cjs
```

The suite uses python3 by default. Set PYTHON to choose another interpreter or CHROMIUM_PATH to use an existing Chrome executable.

## Gemini comparison

Run the following commands from the project root. Each uses a fresh database with the same eight committed source files, in the same order. The Gemini run sends those files to Google. It requires a server key configured as described in the [README setup instructions](README.md#what-i-built-and-how-to-run-it).

```sh
python tests/compare_invoices.py local
python tests/compare_invoices.py gemini
```

The comparison checks each header field, each item in source order, and the set of review flags. Equivalent decimal representations count as a match. Dates with ambiguous order must retain their printed form. The local baseline matched seven of eight invoices. Its miss was the single wrapped row on the Harbour receipt.

Offline integration tests check the Gemini-first upload path, local-only mode, and automatic local extraction after a missing key, timeout, quota error or malformed response. They cover PDF text, OCR for both scan formats, duplicate detection and reopening corrected or approved records. These tests do not measure the model's extraction accuracy.

### Live API run, 6 December 2026

SmartDocs uploaded all eight fictional source files through its normal upload handler to the Gemini Developer API using `gemini-3.1-flash-lite`. The test read each resulting JSON export and compared it with the expected values and review flags. **Gemini matched 8 of 8 invoices. Local extraction matched 7 of 8** on a separate run with the same files.

| Source | Result with Gemini |
| --- | --- |
| northline-0418.pdf | Kept 04/06/2026 as printed. The date-order flag remained open. |
| elm-office.pdf | Matched all three rows and the GBP 756.00 total. |
| elm-reprint.pdf | Matched the original supplier and invoice number. SmartDocs flagged the reprint as a duplicate. |
| incorrect-total.pdf | Returned the printed 765.00. SmartDocs flagged the difference from 630.00 + 126.00. |
| missing-due-date.pdf | Returned an empty due date, which SmartDocs flagged. |
| westbrook-scan.jpg | Read WP-231, all three rows and GBP 756.00 from the low-contrast JPEG. |
| westbrook-image-only.pdf | Read the same invoice from the image-only PDF. SmartDocs flagged its match with the earlier JPEG. |
| harbour-receipt.pdf | Joined the wrapped description to its row and extracted two units at USD 57.50 each, totalling USD 115.00. Local extraction missed this row. |

The score covers the eight header values, every line item's description and numbers, and the set of review flags for each invoice. Evidence excerpts were outside the scoring criteria. This was one live run on synthetic examples, including repeat copies of two invoices.

### Default extraction and fallback

An upload of the Harbour receipt with no extractor field used the live Gemini API and returned one line item totalling USD 115.00. The exported extractor was `gemini-3.1-flash-lite` and `local_fallback` was false.

Separate tests simulated a missing key, HTTP 429, a timeout and an incomplete response. Each valid upload completed locally. Both Westbrook scans recovered WP-231 through OCR, and the second copy triggered the duplicate check. The desktop and mobile browser suite used an unavailable Gemini key to exercise the same fallback through the upload form.

### Clerk choice and simultaneous approvals

This check supersedes the earlier first-upload rule. Uploaded elm-office.pdf and elm-reprint.pdf into a temporary register and approved the later copy. The earlier copy then showed the approved record and its approval request returned HTTP 409. Reuploading identical bytes still reopened the existing record.

Repeated the simultaneous approval test 30 times with separate Flask clients and database connections. Both clients waited at a barrier before posting approvals for different copies. Each run returned one HTTP 200 and one HTTP 409. Reading both records back confirmed exactly one saved approval. Browser checks also covered a blocked Elm reprint and a Westbrook PDF that was eligible for approval alongside its unapproved JPEG copy.
