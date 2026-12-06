"""Regenerate the fictional invoices. Requires reportlab in addition to the app."""
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image, ImageEnhance
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

OUT = Path(__file__).resolve().parents[1] / "samples"
OUT.mkdir(exist_ok=True)
INK = "#243C35"
MUTED = "#617169"
PAPER = "#FFFFFF"
GREEN = "#336B52"
ROWS = [("Recycled copier paper, A4", 12, 24, 288),
        ("Archive storage boxes", 8, 16.5, 132),
        ("Desktop stationery kits", 6, 35, 210)]


def invoice(name, vendor="Northline Supply Co.", ref="NS-2026-0418", issued="04/06/2026",
            due="2026-07-04", total=756, rows=ROWS, subtotal=630, tax=126, note=""):
    buf = BytesIO()
    c = Canvas(buf, pagesize=(560, 700), invariant=1)
    c.setTitle(name)

    def txt(x, y, value, size=11, font="Helvetica", color=INK, right=False):
        c.setFillColor(HexColor(color))
        c.setFont(font, size)
        (c.drawRightString if right else c.drawString)(x, 700-y, value)

    def rule(y):
        c.setStrokeColor(HexColor("#D5DDD8"))
        c.line(40, 700-y, 520, 700-y)

    # A letterhead printed on the actual fixture, also visible in the preview.
    for i, height in enumerate((16, 26, 36)):
        x, y = 41+i*10, 638
        p = c.beginPath()
        p.moveTo(x, y)
        p.lineTo(x+8, y+4)
        p.lineTo(x+8, y+height+4)
        p.lineTo(x, y+height)
        p.close()
        c.setFillColor(HexColor(GREEN))
        c.drawPath(p, stroke=0, fill=1)
    txt(83, 50, vendor.split()[0].upper(), 23, "Helvetica-Bold", GREEN)
    txt(84, 65, "SUPPLY COMPANY" if vendor.startswith("Northline") else "COUNCIL SUPPLIER", 8, color=GREEN)
    rule(87)
    txt(40, 135, "Invoice", 38, "Times-Bold")
    txt(40, 161, f"Invoice number: {ref}", 12)
    txt(40, 205, "BILL TO", 9, "Helvetica-Bold", MUTED)
    txt(40, 226, "Civic Accounts Office", 13, "Helvetica-Bold")
    txt(40, 244, "Municipal Services Building", 11, color=MUTED)
    txt(40, 261, "14 Market Street", 11, color=MUTED)
    txt(295, 205, "INVOICE DETAILS", 9, "Helvetica-Bold", MUTED)
    txt(295, 226, f"Invoice date: {issued}")
    if due:
        txt(295, 244, f"Due date: {due}")
    txt(295, 261, "Currency: GBP")
    c.setFillColor(HexColor("#E8F0E9"))
    c.rect(40, 382, 480, 27, stroke=0, fill=1)
    for x, label, right in ((49,"Description",False),(323,"Qty",True),(415,"Unit price",True),(511,"Amount",True)):
        txt(x, 309, label, 10, "Helvetica-Bold", GREEN, right)
    for i, (desc, qty, rate, amount) in enumerate(rows):
        y = 341+i*33
        txt(49, y, desc)
        for x, value in ((323,str(qty)),(415,f"{rate:.2f}"),(511,f"{amount:.2f}")):
            txt(x,y,value,right=True)
        rule(y+11)
    for i, (label, amount) in enumerate((("Subtotal",subtotal),("VAT (20%)",tax),("Total due",total))):
        y = 463+i*26
        if i==2:
            rule(y-18)
        txt(310,y,label,13 if i==2 else 11,"Helvetica-Bold" if i==2 else "Helvetica")
        txt(511,y,f"£{amount:,.2f}",13 if i==2 else 11,"Helvetica-Bold" if i==2 else "Helvetica",right=True)
    txt(40, 595, "Supplier: " + vendor, 10)
    if note:
        txt(40,616,note,10)
    rule(641)
    txt(40, 665, "Fictional invoice for demonstration", 9, color=MUTED)
    txt(520, 665, "1 / 1", 9, color=MUTED, right=True)
    c.save()
    return buf.getvalue()


def main():
    (OUT/"northline-0418.pdf").write_bytes(invoice("Sample invoice"))
    clean = invoice("Office supplies", vendor="Elm Office Supplies", ref="ELM-118",
                    issued="2026-06-04", due="2026-07-04")
    (OUT/"elm-office.pdf").write_bytes(clean)
    (OUT/"elm-reprint.pdf").write_bytes(invoice("Reprint",vendor="Elm Office Supplies",ref="ELM-118",
                    issued="2026-06-04",note="Reissued copy of ELM-118"))
    (OUT/"incorrect-total.pdf").write_bytes(invoice("Repair invoice",vendor="Cedar Repairs Ltd",
                    ref="CR-905",issued="2026-06-04",total=765))
    (OUT/"missing-due-date.pdf").write_bytes(invoice("Goods invoice",vendor="Mere Goods Ltd",
                    ref="MG-77",issued="2026-06-04",due=""))
    # A different supplier uses a narrow receipt layout and wraps its only item.
    receipt = Canvas(str(OUT/"harbour-receipt.pdf"), pagesize=(320, 520), invariant=1)
    block = receipt.beginText(20, 480)
    block.setFont("Courier", 10)
    for line in ("HARBOUR WORKS", "Vendor: Harbour Works LLC", "Invoice #: HW-19",
                 "Date: March 3, 2026", "Payment due: March 18, 2026", "Currency: USD",
                 "", "Equipment hire (two days)", "  2   57.50   115.00", "",
                 "Subtotal: $115.00", "Sales tax: $0.00", "Amount due: $115.00"):
        block.textLine(line)
    receipt.drawText(block)
    receipt.save()
    scanned = invoice("Scan",vendor="Westbrook Paper Ltd",ref="WP-231",issued="2026-06-04")
    with pymupdf.open(stream=scanned,filetype="pdf") as doc:
        pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(2.5,2.5))
        img = Image.frombytes("RGB",(pix.width,pix.height),pix.samples).convert("L")
        img = ImageEnhance.Contrast(img).enhance(0.60).rotate(0.65,fillcolor=235)
        img.save(OUT/"westbrook-scan.jpg", quality=73)
        img.save(OUT/"westbrook-image-only.pdf", "PDF", resolution=180)


if __name__ == "__main__":
    main()
