# Questions & assumptions

| Question for the accounts team | Working assumption in this prototype |
| --- | --- |
| Can we see a redacted sample from your busiest suppliers and some invoices clerks rejected? | The supplied fixtures are fictional. English-language, printed invoices are the starting point. Accuracy on council invoices is still unknown. |
| Which fields does the payment system require? Can a due date be blank? | Supplier, invoice number, issue date, due date, currency, line items, subtotal, tax and total are required for approval. A clerk can save an incomplete draft. |
| How do you confirm a date such as 04/06/2026? | Preserve what was printed. A clerk checks the supplier's convention or gets clarification before entering an ISO date. |
| Do invoices include discounts, credits, freight, multiple tax rates or foreign currencies? | The model handles non-negative line amounts and a single tax total. It checks quantity times unit price, line sums, and subtotal plus tax. Supported currencies are GBP, EUR, USD, AUD and CAD. A bare dollar sign requires confirmation. |
| What identifies a duplicate? Can two suppliers share an invoice number? | An identical file reopens its existing record. A later document with the same normalized supplier name and invoice number is held. The built-in example uses a separate duplicate-check scope. |
| Which supplier master and historical payment records can we check? | Duplicate detection covers this local register. Trading names, OCR errors and invoices paid before the prototype was installed can evade a match. |
| Who may correct, approve, reopen or pay an invoice? | One trusted clerk uses the app on one machine. A clerk compares the original and confirms approval. Approved records are locked. Export produces JSON. Payment remains a separate step. |
| Where may files be processed, and when must copies be removed? | OCR runs locally. The original bytes, page previews, extracted text and reviewed values persist in the local SQLite database. The prototype has no automatic retention policy. |
| Do clerks receive handwritten documents, password-protected PDFs, or several invoices in one file? | One printed invoice per PDF, JPEG or PNG. The limit is 10 MB and eight PDF pages. Invoice splitting, handwritten forms and encrypted PDFs are outside this implementation. |
| What peak volume, response time and audit trail must we support? | Extraction runs during the upload request. The record preserves original extraction and final corrections. Named approvers, a complete edit history, access controls and a shared production queue need council requirements. |

## Use of AI

Codex helped write the Python application, browser interface, synthetic invoices and tests. At runtime, Tesseract's English LSTM model reads scanned pages. Digital PDFs use their selectable text. Field extraction uses label and table patterns, and financial checks use decimal arithmetic. The app does not send documents to a hosted model or present a model confidence percentage as evidence.
