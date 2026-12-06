# Questions & assumptions

| Question for the accounts team | Working assumption in this prototype |
| --- | --- |
| Can we see a redacted sample from your busiest suppliers and some invoices clerks rejected? | The supplied fixtures are fictional. English-language, printed invoices are the starting point. Accuracy on council invoices is still unknown. |
| Which fields does the payment system require? Can a due date be blank? | Supplier, invoice number, issue date, due date, currency, line items, subtotal, tax and total are required for approval. A clerk can save an incomplete draft. |
| How do you confirm a date such as 04/06/2026? | Preserve what was printed. A clerk checks the supplier's convention or gets clarification before entering an ISO date. |
| Do invoices include discounts, credits, freight, multiple tax rates or foreign currencies? | The model handles non-negative line amounts and a single tax total. It checks quantity times unit price, line sums, and subtotal less any printed invoice discount plus tax and clerk-entered charges or credits. Gemini identifies the payable currency from printed evidence. The review sheet labels recognized currency codes by name. Amount checks assume two decimal places. A bare dollar sign or “Rs.” requires confirmation. |
| What identifies a duplicate? Can two suppliers share an invoice number? | An identical file reopens its existing record. Clerks can choose any matching copy until one is approved. SQLite then prevents a second approval for the same normalized supplier name and invoice number. The built-in example uses a separate duplicate-check scope. |
| Which supplier master and historical payment records can we check? | Duplicate detection covers this local register. Trading names, OCR errors and invoices paid before the prototype was installed can evade a match. |
| Who may correct, approve, reopen or pay an invoice? | One trusted clerk uses the app on one machine. A clerk compares the original and confirms approval. Approved records are locked. Export produces JSON. Payment remains a separate step. |
| Where may files be processed, and when must copies be removed? | New uploads go to Google Gemini by default. The clerk can select local-only extraction before uploading. The original bytes, page previews, extracted text and reviewed values persist in the local SQLite database. The prototype has no automatic retention policy. |
| Do clerks receive handwritten documents, password-protected PDFs, or several invoices in one file? | One printed invoice per PDF, JPEG or PNG. The limit is 10 MB and eight PDF pages. Invoice splitting, handwritten forms and encrypted PDFs are outside this implementation. |
| What peak volume, response time and audit trail must we support? | Extraction runs during the upload request. The record preserves original extraction and final corrections. Named approvers, a complete edit history, access controls and a shared production queue need council requirements. |

## Use of AI

Codex helped write the Python application, browser interface, synthetic invoices and tests. Local extraction uses Tesseract for scans and label and table patterns for fields. By default, SmartDocs sends the original PDF or image to the Gemini Developer API and requests structured JSON. The review sheet and exported JSON identify the model. Model-supplied excerpts are labelled as Gemini transcriptions. Both paths use the same decimal arithmetic and duplicate checks.

## Gemini setup

Use a Google AI Studio project on the free tier. Configure GEMINI_API_KEY on the server, or put the key alone in instance/gemini.key, which Git ignores. New uploads try Gemini first. A missing key, timeout, quota error or unusable API response triggers local extraction automatically, including OCR for scans. Every locally extracted invoice is marked **Needs human review** until a clerk checks the original and approves it. The review sheet identifies a fallback, and the JSON export records the actual extractor and a local_fallback flag. Select **Use local extraction only** to keep a file on the machine. Reuploading an identical file with the default setting opens its saved review.

Google lists free-tier access for Gemini 3.1 Flash-Lite and may use free-tier submissions to improve its products. Use the fictional fixtures for evaluation. Confirm the council's terms and data-handling requirements before sending real invoices. [Google pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.1-flash-lite) and [PDF support](https://ai.google.dev/gemini-api/docs/document-processing).
