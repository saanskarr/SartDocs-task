"""Local invoice reading and checks for a single English-language invoice."""
import io
import re
import subprocess
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import pymupdf
from babel.numbers import list_currencies
from PIL import Image, ImageOps, UnidentifiedImageError

KNOWN_CURRENCIES = list_currencies() - {"XXX", "XTS"}
MAX_PAGES = 8
MAX_PIXELS = 24_000_000
FIELDS = ("vendor", "number", "issued", "due", "currency", "subtotal", "tax", "total")
ITEM_FIELDS = ("description", "quantity", "rate", "amount")
AMOUNT = r"(?:[£$€₹]\s*)?\d[\d,]*\.\d{2}"
CENT = Decimal("0.01")


class DocumentError(ValueError):
    pass


def read_image(data):
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in ("JPEG", "PNG"):
            raise DocumentError("Choose a PDF, JPG or PNG file.")
        if image.width * image.height > MAX_PIXELS:
            raise DocumentError("Image exceeds 24 megapixels. Export a smaller scan.")
        return ImageOps.exif_transpose(image).convert("RGB")


def ocr(image):
    image.thumbnail((3000, 3000))
    buffer = io.BytesIO()
    ImageOps.autocontrast(image.convert("L")).save(buffer, "PNG")
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng", "--oem", "1", "--psm", "6"],
            input=buffer.getvalue(), capture_output=True, timeout=35, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise DocumentError("OCR could not read the page. Check the English Tesseract installation or try a clearer file.") from exc
    return result.stdout.decode("utf-8", errors="replace")


def preview(image):
    image.thumbnail((1500, 1900))
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=88)
    return out.getvalue()


def read_document(data, use_ocr=True):
    pages, images, scanned = [], [], []
    try:
        if data.startswith(b"%PDF-"):
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass or not 1 <= len(doc) <= MAX_PAGES:
                    raise DocumentError("Choose an unlocked PDF with 1 to 8 pages.")
                for page in doc:
                    scale = min(2.5, 2400 / max(page.rect.width, page.rect.height, 1))
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False)
                    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    text = page.get_text("text", sort=True)
                    # A scan sometimes has a short selectable footer or page number.
                    if len(re.sub(r"\s", "", text)) < 55 or (
                        page.get_images() and not re.search(r"\d[.,]\d{2}\b", text)
                    ):
                        if use_ocr:
                            text = ocr(image)
                        scanned.append(page.number + 1)
                    pages.append(text)
                    images.append(preview(image))
        else:
            image = read_image(data)
            pages.append(ocr(image) if use_ocr else "")
            images.append(preview(image))
            scanned.append(1)
    except DocumentError:
        raise
    except (RuntimeError, ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise DocumentError("The file could not be opened. Upload an intact PDF, JPG or PNG.") from exc
    return "\n".join(pages), images, scanned


def numeric(value):
    if not re.fullmatch(r"\d{1,12}(?:\.\d{1,4})?", str(value)):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def clean_money(text):
    return re.sub(r"[£$€₹,\s]", "", text)


def parse_date(raw):
    raw = raw.strip()
    for fmt in ("%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    match = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", raw)
    if match:
        a, b, year = map(int, match.groups())
        if a > 12 or b > 12 or a == b:
            try:
                return date(year, b, a).isoformat() if b <= 12 else date(year, a, b).isoformat()
            except ValueError:
                pass
    return raw


def extract(text, raw=None, scanned=()):
    # Some PDFs draw labels and values as separate blocks, then interleave columns
    # when sorted for display. Keep the original block order for header fields.
    headers = []
    if raw and raw.startswith(b"%PDF-"):
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            for page in doc:
                if page.number + 1 in scanned:
                    continue
                parts = [line.strip() for line in page.get_text("text").splitlines() if line.strip()]
                for i, line in enumerate(parts):
                    if re.match(r"^invoice (?:no\.|number)\s*:", line, re.I):
                        headers.append(line)
                    if i + 1 == len(parts):
                        continue
                    value = parts[i + 1]
                    label = line.casefold()
                    if label == "remit to" and re.search(r"\b(?:Ltd\.?|LLC|Inc\.?|Limited)$", value, re.I):
                        headers.append("Supplier: " + value)
                    elif label in ("invoice date", "payment due") and re.search(r"\d", value):
                        headers.append(line + ": " + value)
                    elif label in ("services subtotal", "amount due") and re.fullmatch(AMOUNT, value):
                        headers.append(("Subtotal" if "subtotal" in label else "Amount due") + ": " + value)
                    elif "discount" in label and re.fullmatch("-?" + AMOUNT, value):
                        headers.append("Discount: " + value.lstrip("-"))
                    elif label.startswith("tax ("):
                        for amount in parts[i+1:i+3]:
                            if re.fullmatch(AMOUNT, amount):
                                headers.append("Tax: " + amount)
                                break
    text = "\n".join(headers + [text])
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    # PDF text layers and OCR can join a billing address to the date column.
    lines = [re.sub(r"^.+?\s+(?=(?:invoice date|due date|date of issue)\s*:)", "", line, flags=re.I)
             for line in lines]
    data = dict.fromkeys(FIELDS, "")
    evidence = {}
    labels = {
        "vendor": r"(?:supplier|vendor|from)",
        "number": r"invoice\s*(?:number|no\.?|#|id)",
        "issued": r"(?:invoice date|issued(?: on)?|date of issue|issue date|date)",
        "due": r"(?:due date|payment due|due(?: on)?)",
        "subtotal": r"(?:sub\s*-?\s*total|net total)",
        "discount": r"(?:discount|invoice discount)",
        "tax": r"(?:VAT|tax|sales tax)(?:\s*\(?\d+(?:\.\d+)?%\)?)?",
        "total": r"(?:grand total|invoice total|total due|amount due|total(?: amount)?)",
    }
    for key, label in labels.items():
        pattern = re.compile(r"^" + label + r"\s*(?:[:#|]\s*|\s+)(.+)$", re.I)
        for line in lines:
            match = pattern.match(line)
            if not match:
                continue
            value = match.group(1).strip()
            if key == "discount":
                value = value.lstrip("-")
            if key in ("subtotal", "tax", "total", "discount"):
                if not re.fullmatch(AMOUNT, value):
                    continue
                value = clean_money(value)
            if key in ("due", "issued"):
                value = parse_date(value)
            if key == "number" and not re.fullmatch(r"[\w./-]{1,80}", value):
                continue
            data[key], evidence[key] = value, line
            break
    if not data["vendor"]:
        for line in lines[:8]:
            # The PDF reader can place the invoice title alongside the supplier.
            name = re.sub(r"\s{2,}(?:tax\s+)?invoice$", "", line, flags=re.I)
            if re.fullmatch(r"[\w '&.,-]+(?:Ltd\.?|Limited|LLC|Inc\.?|Supplies|Services|Co\.)", name, re.I):
                data["vendor"], evidence["vendor"] = name, line
                break
    currency_lines = {}
    for line in lines:
        if line == evidence.get("number"):
            continue
        for code in re.findall(r"\b(?:GBP|USD|EUR|AUD|CAD|INR|NZD|SGD|HKD|TWD|MXN|BBD|BMD|BSD|BZD|FJD|GYD|JMD|KYD|LRD|NAD|SBD|SRD|TTD|XCD)\b", line, re.I):
            currency_lines.setdefault(code.upper(), line)
        for pattern, code in ((r"₹|\bIndian rupees?\b", "INR"), (r"€|\beuros?\b", "EUR"), ("£", "GBP")):
            if re.search(pattern, line, re.I):
                currency_lines.setdefault(code, line)
    if len(currency_lines) == 1:
        data["currency"], evidence["currency"] = next(iter(currency_lines.items()))
    elif not currency_lines and (dollars := re.search(r"\$\s*\d[\d,.]*", text)):
        # A bare dollar sign is ambiguous. Require US addresses for both parties.
        parties = re.split(r"(?im)^\s*bill to\s*:?\s*$", text, maxsplit=1)
        us_address = r",\s*(?:AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\s+\d{5}\b"
        if len(parties) == 2 and all(re.search(us_address, block) for block in parties):
            data["currency"] = "USD"
            evidence["currency"] = " / ".join([dollars[0],
                                               *(re.search(us_address, block)[0].lstrip(", ") for block in parties)])
    items = []
    for line in lines:
        row = re.fullmatch(r"(.+?)\s+(\d+(?:\.\d+)?)(?:\s+(?:hrs?|hours?))?\s+("
                           + AMOUNT + r")(?:/(?:hr|hour))?\s+(" + AMOUNT + ")", line, re.I)
        if row:
            desc, qty, rate, amount = row.groups()
            items.append(dict(description=desc, quantity=qty, rate=clean_money(rate), amount=clean_money(amount)))
    data["items"] = items
    return data, evidence


def issues(data):
    errors = {}
    names = dict(vendor="supplier", number="invoice number", issued="invoice date", due="due date",
                 currency="currency", subtotal="subtotal", tax="tax", total="total")
    for key, label in names.items():
        if not data[key].strip():
            errors[key] = f"Enter the {label} from the source."
    for key in ("issued", "due"):
        if data[key]:
            try:
                if date.fromisoformat(data[key]).isoformat() != data[key]:
                    raise ValueError
            except ValueError:
                errors[key] = "Confirm the date order and enter YYYY-MM-DD."
    if not ({"issued", "due"} & errors.keys()) and data["due"] < data["issued"]:
        errors["due"] = "Due date is earlier than the invoice date."
    if data["currency"] and data["currency"] not in KNOWN_CURRENCIES:
        errors["currency"] = "Confirm a supported currency code."
    amounts = {}
    for key in ("subtotal", "tax", "total"):
        amounts[key] = numeric(data[key])
        if amounts[key] is None or amounts[key].as_tuple().exponent < -2:
            errors[key] = f"Enter a non-negative {key} with up to two decimal places."
    adjustments = sum((Decimal(row["amount"]) for row in data.get("adjustments", [])), Decimal(0))
    discount = numeric(data.get("discount") or "0")
    if discount is None or discount.as_tuple().exponent < -2:
        errors["discount"] = "Enter the printed discount as a positive amount."
    elif all(v is not None for v in amounts.values()) and amounts["subtotal"] - discount + amounts["tax"] + adjustments != amounts["total"]:
        errors["total"] = "Amounts do not reconcile. Check the discount and any additional charges or credits printed on the invoice."
    if not data["items"]:
        errors["items"] = "No line items found. Add the rows shown on the source."
    line_sum = Decimal(0)
    for pos, item in enumerate(data["items"], 1):
        qty, rate, amount = (numeric(item[k]) for k in ("quantity", "rate", "amount"))
        if not item["description"].strip() or None in (qty, rate, amount) or qty <= 0:
            errors["items"] = f"Check the description and numbers on row {pos}."
            break
        if (qty * rate).quantize(CENT, rounding=ROUND_HALF_UP) != amount:
            errors["items"] = f"Quantity times unit price differs from the amount on row {pos}."
            break
        line_sum += amount
    if "items" not in errors and line_sum != amounts["subtotal"]:
        errors["items"] = "The line amounts do not add up to the subtotal."
    return errors
