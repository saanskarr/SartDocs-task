# SmartDocs Invoice Review: Sanskar

## The problem, in my words

The council already has the information it needs to pay a supplier. The trouble is that it arrives in a PDF or a scan, and someone has to type it all out again. With hundreds of invoices a week, it’s easy to miss a digit or enter a reprint as a new bill. Last month the council paid one twice.

I wanted a clerk to be able to open an invoice, see what the software read, and check it against the page in front of them. If a date could mean two things or the total looks wrong, the clerk should be able to see exactly what needs a second look.

## Questions I asked (and the answers), and questions I'd still ask

I asked the team two questions on 6 December. I’m still waiting for a reply.

1. Do you need the approved invoice details?
2. If an invoice includes bank details, can I use AI to read it, or should I use Python to extract the details locally?

One thing I’d ask next: once the clerk approves an invoice, who releases the payment?

## Assumptions I made

I treated approval as the clerk saying, “I’ve checked this invoice.” Paying the supplier is a separate step. Bank details are optional and entered by hand. Gemini still receives the whole document when you use AI extraction, so I’d use fictional invoices in the public demo and agree on data handling with the council before processing real ones.

I assumed one printed, English-language invoice per upload and amounts with up to two decimal places. For duplicates, I used the supplier name and invoice number together. Two suppliers can both issue invoice 118. Two copies of invoice 118 from the same supplier can sit in the register, but only one can be approved. The check only knows about records saved in SmartDocs.

A clerk can save an incomplete draft. Before approval, I expect them to confirm the supplier, reference, dates, currency, items and amounts against the original. The prototype accepts files up to 10 MB and PDFs up to eight pages. It assumes one tax total per invoice. I built it for a trusted clerk using a shared register. It stores the source and reviewed values in SQLite, locks approved records, and has no automatic deletion schedule.

## What I built and how to run it

SmartDocs is a small Python app built with Flask and SQLite. Upload a PDF, JPG, or PNG and the original appears beside the supplier, invoice number, dates, currency, line items, and totals. Gemini reads new uploads by default. If the API fails, the app falls back to a local reader using PyMuPDF and Tesseract and flags the result for human review. You can also choose local extraction yourself.

A clerk can correct a field, enter a printed charge or credit, and export the review as a PDF. To try the duplicate check, upload an invoice and its reprint from the samples folder, approve either copy, then open the other. The public demo has a shared register that can reset when the free host restarts. [Open the live app](https://invoice-review-5s13.onrender.com/) · [Sample invoices](samples/)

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

While testing, I compared the extracted fields with the originals on eight sample invoices, including scans and image-only PDFs. The local reader missed a line item when its description wrapped onto a second line. I entered the row by hand and checked that the warning cleared. I also found that my first total check missed printed discounts, so I updated the calculation to account for them.

I tested what happens when two clerks approve different copies of the same invoice at the same time. Across 30 attempts, only one approval went through each time. You can run the automated checks with `python -m unittest discover -s tests -v`. [Verification log](VERIFICATION.md)

## How I used AI tools

I used Codex for suggestions while building the app and to help write and revise code, including snippets for reading invoices, checking totals, and testing duplicate approvals. It also helped me create sample invoices for testing. I checked the results against the source invoices. Gemini has a separate role in the finished app: it reads the uploaded document and returns structured fields for the clerk to review.

## What I'd do next with more time

I’d improve the local extractor first. I’d start with descriptions that wrap onto a second line, since I saw the reader skip a whole item that way. I’d ask the council for redacted examples of its common supplier layouts and use those to test wrapped descriptions and tables that continue onto a second page.

After that, I’d like to automate the payment step. I’d explore Razorpay or PayPal in a sandbox once I know which payment methods the council actually uses and who can release funds. My first test would be a payment request that times out: the clerk should be able to find out what happened without accidentally paying the supplier twice.

## Demo: [Watch the walkthrough on Google Drive](https://drive.google.com/file/d/19QuF5RyRY7H0jDnBccl8L84-3eNUfegQ/view?usp=drive_link)
