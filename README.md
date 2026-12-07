# SmartDocs Invoice Review: Sanskar

## The problem, in my words

The council already has the information it needs to pay a supplier. The trouble is that it arrives in a PDF or a scan, and someone has to type it all out again. With hundreds of invoices a week, it’s easy to miss a digit or enter a reprint as a new bill. Last month the council paid one twice.

I wanted a clerk to be able to open an invoice, see what the software read, and check it against the page in front of them. If a date could mean two things or the total looks wrong, the clerk should be able to see exactly what needs a second look.

## Questions I asked (and the answers), and questions I'd still ask

I sent the team two questions on 6 December. I’m still waiting for their answers.

1. Do you want the details of approved invoices? I’d like to know which fields the accounts team needs once a clerk has finished the review.
2. If an invoice contains bank details, are you comfortable sending the document to an AI service, or should I read it locally using Python?

Before connecting this to a payment system, I’d also ask:

- Could you walk me through the invoice that was paid twice? Knowing whether it was a reprint, a second upload, or an invoice already in the finance system would tell me where the duplicate check belongs.
- After a clerk approves an invoice, who picks it up? Does a second person have to release the payment, and does that depend on the amount?
- If a supplier prints new bank details on an invoice, who verifies them and updates the supplier record?
- If a payment is submitted and the bank takes a while to respond, how does the team check whether it went through before trying again? Who matches the eventual payment reference to the invoice?

I'd also ask for a few redacted invoices that gave clerks trouble. How do they confirm an ambiguous date or a missing due date? Do handwritten bills or batches of invoices arrive in a single file? For a council rollout, I'd want to know how many invoices arrive on a busy day, who can reopen a review, and how long the council needs to keep the original and its edit history.

## Assumptions I made

I treated approval as the clerk saying, “I’ve checked this invoice.” Paying the supplier is a separate step. Bank details are optional and entered by hand. Gemini still receives the whole document when you use AI extraction, so I’d use fictional invoices in the public demo and agree on data handling with the council before processing real ones.

I assumed one printed, English-language invoice per upload and amounts with up to two decimal places. For duplicates, I used the supplier name and invoice number together. Two suppliers can both issue invoice 118. Two copies of invoice 118 from the same supplier can sit in the register, but only one can be approved. The check only knows about records saved in SmartDocs.

A clerk can save an incomplete draft. Before approval, I expect them to confirm the supplier, reference, dates, currency, items and amounts against the original. The prototype accepts files up to 10 MB and PDFs up to eight pages. It assumes one tax total per invoice. I built it for a trusted clerk using a shared register. It stores the source and reviewed values in SQLite, locks approved records, and has no automatic deletion schedule.

## What I built and how to run it

SmartDocs is a small Python app built with Flask and SQLite. Upload a PDF, JPG, or PNG and the original appears beside the supplier, invoice number, dates, currency, line items, and totals. Gemini reads new uploads by default. If the API fails, the app falls back to a local reader using PyMuPDF and Tesseract and flags the result for human review. You can also choose local extraction yourself.

A clerk can correct a field, enter a printed charge or credit, and export the review as a PDF. To try the duplicate check, upload the Elm invoice and its reprint from the samples folder, approve either copy, then open the other. The public demo has a shared register that can reset when the free host restarts. [Open the live app](https://invoice-review-5s13.onrender.com/) · [Sample invoices](samples/)

To run it locally, install Python 3.12 and Tesseract with English language data. On macOS you can install Tesseract with `brew install tesseract`. Then run:

```sh
git clone https://github.com/saanskarr/SartDocs-task.git
cd SartDocs-task
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Open [SmartDocs on localhost](http://127.0.0.1:5050/). For Gemini extraction, set `GEMINI_API_KEY` in your environment before starting the app. You can try the local reader without a key.

## How I checked it works

I compared the extracted values against eight fictional invoices, including a low-contrast scan, an image-only PDF, and a receipt with a description split across lines. Three cases explain why I kept the original page beside the fields:

| Invoice | What I checked |
| --- | --- |
| Harbour Works receipt | The local reader missed the wrapped line item. Gemini recovered two units at $57.50 each. Entering the missing row by hand also cleared the local review flag. |
| Cedar Repairs invoice | The supplier printed 765.00, but 630.00 plus 126.00 comes to 756.00. The app kept the printed figure and flagged the difference. |
| Elm invoice and reprint | I tested two clerks approving different copies at the same time. Across 30 trials, exactly one approval was saved each time. |

I also checked a Northstar invoice where a $526 discount explained the difference between the subtotal and the amount due. That case caught a limitation in my original arithmetic check. The automated suite passes with `python -m unittest discover -s tests -v`. The log records the expected values, extraction misses, and which checks used the live Gemini API. [Verification log](VERIFICATION.md)

## How I used AI tools

I used Codex for suggestions while building the app and to help write and revise code, including snippets for reading invoices, checking totals, and testing duplicate approvals. It also helped me build the test fixtures and debug cases like the Northstar discount. I checked the results against the source invoices. Gemini has a separate role in the finished app: it reads the uploaded document and returns structured fields for the clerk to review.

## What I'd do next with more time

I’d improve the local extractor first. The Harbour receipt is a good place to start because I know exactly which row it lost. I’d ask the council for redacted examples of its common supplier layouts and use those to test wrapped descriptions and tables that continue onto a second page.

After that, I’d like to automate the payment step. I’d explore Razorpay or PayPal in a sandbox once I know which payment methods the council actually uses and who can release funds. My first test would be a payment request that times out: the clerk should be able to find out what happened without accidentally paying the supplier twice.

## Demo: [Watch the walkthrough on Google Drive](https://drive.google.com/file/d/19QuF5RyRY7H0jDnBccl8L84-3eNUfegQ/view?usp=drive_link)
