import hashlib
import io
import json
import os
import re
import sqlite3
from pathlib import Path

from flask import Flask, abort, g, jsonify, render_template, request, send_file, url_for
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

import gemini
from extraction import DocumentError, FIELDS, ITEM_FIELDS, extract, issues, read_document

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "samples" / "northline-0418.pdf"


def identity(data):
    return tuple(re.sub(r"[^\w]", "", data[k].casefold()) for k in ("vendor", "number"))


def review_status(row, checks):
    if row["approved"]:
        return "Approved"
    if row["extractor"] == "local":
        return "Needs human review"
    if checks:
        return f"{len(checks)} open check" + ("s" if len(checks) != 1 else "")
    return "Checks passed"


def create_app(database=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024 + 65536
    # Existing installations keep their register when they update.
    legacy_db = ROOT / "instance" / "folio.sqlite3"
    default_db = legacy_db if legacy_db.is_file() else ROOT / "instance" / "smartdocs.sqlite3"
    dbpath = Path(database or os.getenv("SMARTDOCS_DATABASE") or os.getenv("FOLIO_DATABASE") or default_db)
    dbpath.parent.mkdir(parents=True, exist_ok=True)

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(dbpath, timeout=12)
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close(_):
        if "db" in g:
            g.db.close()

    with app.app_context():
        db().executescript("""
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, digest TEXT NOT NULL,
                sample INTEGER NOT NULL DEFAULT 0, original BLOB NOT NULL, text TEXT NOT NULL,
                extracted TEXT NOT NULL, data TEXT NOT NULL, evidence TEXT NOT NULL, scans TEXT NOT NULL,
                vendor_key TEXT NOT NULL, number_key TEXT NOT NULL, approved INTEGER NOT NULL DEFAULT 0,
                version INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(sample,digest)
            );
            CREATE TABLE IF NOT EXISTS pages (invoice INTEGER, page INTEGER, image BLOB, PRIMARY KEY(invoice,page));
            CREATE INDEX IF NOT EXISTS supplier_reference ON invoices(sample,vendor_key,number_key);
        """)

        conn = db()
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            columns = {column["name"] for column in conn.execute("PRAGMA table_info(invoices)")}
            if "extractor" not in columns:
                conn.execute("ALTER TABLE invoices ADD COLUMN extractor TEXT NOT NULL DEFAULT 'local'")

            if "local_fallback" not in columns:
                conn.execute("ALTER TABLE invoices ADD COLUMN local_fallback INTEGER NOT NULL DEFAULT 0")

    def insert(raw, name, sample=False, provider="auto"):
        digest = hashlib.sha256(raw).hexdigest()
        def existing():
            return db().execute("SELECT id,extractor,approved,version FROM invoices WHERE digest=? AND sample=?", (digest, sample)).fetchone()
        found = existing()
        if found and (provider != "gemini" or found["extractor"] != "local"):
            return found["id"], True
        if found and (found["approved"] or found["version"] != 1):
            raise DocumentError("This file already has a saved review. Open it from the register.")
        text, pages, scans = read_document(raw, use_ocr=provider == "local")
        extractor = "local"
        fallback = False
        if provider != "local":
            try:
                data, evidence = gemini.extract_invoice(raw)
                extractor = gemini.MODEL
            except gemini.GeminiError:
                fallback = True
                if scans:
                    text, pages, scans = read_document(raw, use_ocr=True)
        if extractor == "local":
            data, evidence = extract(text)
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            found = existing()
            values = json.dumps(data)
            if found:
                if provider != "gemini" or fallback or found["extractor"] != "local":
                    return found["id"], True
                if found["approved"] or found["version"] != 1:
                    raise DocumentError("This record changed. Reopen it from the register.")
                conn.execute("""UPDATE invoices SET extracted=?,data=?,evidence=?,extractor=?,local_fallback=0,vendor_key=?,
                             number_key=?,version=version+1 WHERE id=?""",
                             (values, values, json.dumps(evidence), extractor, *identity(data), found["id"]))
                return found["id"], False
            cursor = conn.execute("""INSERT INTO invoices(name,digest,sample,original,text,extracted,data,
                evidence,scans,vendor_key,number_key,extractor,local_fallback) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (name, digest, sample, raw, text, values, values, json.dumps(evidence),
                 json.dumps(scans), *identity(data), extractor, fallback))
            invoice_id = cursor.lastrowid
            conn.executemany("INSERT INTO pages VALUES(?,?,?)",
                             [(invoice_id, i, image) for i, image in enumerate(pages, 1)])
        return invoice_id, False

    def get_row(invoice_id):
        row = db().execute("""SELECT id,name,sample,text,extracted,data,evidence,scans,vendor_key,number_key,
                            approved,version,created,extractor,local_fallback FROM invoices WHERE id=?""", (invoice_id,)).fetchone()
        if row is None:
            abort(404)
        return row

    def review(row, data):
        errors = issues(data)
        vendor, number = identity(data)
        if vendor and number:
            duplicate = db().execute("""SELECT id FROM invoices WHERE vendor_key=? AND number_key=?
                AND sample=? AND id!=? AND (id<? OR approved=1) ORDER BY approved DESC,id LIMIT 1""",
                (vendor, number, row["sample"], row["id"], row["id"])).fetchone()
            if duplicate:
                errors["duplicate"] = f"Supplier and invoice number match record #{duplicate['id']}. Check the register before proceeding."
        return errors

    def detail(invoice_id):
        row = get_row(invoice_id)
        data = json.loads(row["data"])
        pages = db().execute("SELECT COUNT(*) FROM pages WHERE invoice=?", (invoice_id,)).fetchone()[0]
        checks = review(row, data)
        return dict(id=invoice_id, name=row["name"], data=data, original=json.loads(row["extracted"]),
                    evidence=json.loads(row["evidence"]), scanned=json.loads(row["scans"]),
                    pages=pages, text=row["text"], sample=bool(row["sample"]), approved=bool(row["approved"]),
                    issues=checks, review_status=review_status(row, checks), version=row["version"], extractor=row["extractor"],
                    local_fallback=bool(row["local_fallback"]))

    @app.context_processor
    def latest_invoices():
        rows = db().execute("SELECT id, name, data FROM invoices ORDER BY id DESC LIMIT 5")
        recent = []
        for row in rows:
            data = json.loads(row["data"])
            recent.append({"id": row["id"], "vendor": data["vendor"] or row["name"],
                           "number": data["number"] or f"Record #{row['id']}"})
        return {"latest": recent}

    @app.after_request
    def response_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.before_request
    def same_origin():
        if request.method == "POST" and request.headers.get("Origin") not in (None, request.host_url.rstrip("/")):
            abort(403)

    @app.get("/")
    def home():
        row = db().execute("SELECT id FROM invoices ORDER BY sample ASC,id DESC LIMIT 1").fetchone()
        invoice_id = row["id"] if row else insert(SAMPLE.read_bytes(), SAMPLE.name, sample=True, provider="local")[0]
        return render_template("desk.html", invoice=detail(invoice_id), section="desk")

    @app.get("/invoice/<int:invoice_id>")
    def desk(invoice_id):
        return render_template("desk.html", invoice=detail(invoice_id), section="desk")

    @app.get("/register")
    def register():
        records = []
        for row in db().execute("SELECT id,name,sample,data,created,approved,extractor FROM invoices ORDER BY sample,id DESC"):
            data = json.loads(row["data"])
            records.append(dict(row, fields=data, review_status=review_status(row, review(row, data))))
        return render_template("register.html", records=records, section="register")

    @app.post("/upload")
    def upload():
        file = request.files.get("invoice")
        if not file or not file.filename:
            return jsonify(error="Choose an invoice first."), 400
        raw = file.read(10 * 1024 * 1024 + 1)
        if len(raw) > 10 * 1024 * 1024:
            raise RequestEntityTooLarge()
        provider = request.form.get("extractor", "auto")
        if provider not in ("auto", "local", "gemini"):
            return jsonify(error="Choose automatic, local or Gemini extraction."), 400
        try:
            invoice_id, exists = insert(raw, secure_filename(file.filename)[:160] or "invoice", provider=provider)
        except DocumentError as exc:
            return jsonify(error=str(exc)), 422
        return jsonify(url=url_for("desk", invoice_id=invoice_id), existing=exists)

    @app.errorhandler(413)
    def too_large(_):
        return jsonify(error="The upload limit is 10 MB per invoice."), 413

    @app.get("/invoice/<int:invoice_id>/page/<int:page>")
    def page_image(invoice_id, page):
        row = db().execute("SELECT image FROM pages WHERE invoice=? AND page=?", (invoice_id, page)).fetchone()
        if row is None:
            abort(404)
        return send_file(io.BytesIO(row["image"]), mimetype="image/jpeg")

    @app.get("/invoice/<int:invoice_id>/export")
    def export(invoice_id):
        result = detail(invoice_id)
        return send_file(io.BytesIO(json.dumps(result, indent=2, ensure_ascii=False).encode()),
                         as_attachment=True, download_name=f"invoice-{invoice_id}.json", mimetype="application/json")

    @app.post("/invoice/<int:invoice_id>/<action>")
    def update(invoice_id, action):
        if action not in ("save", "approve"):
            abort(404)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="Invalid review data."), 400
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = get_row(invoice_id)
            if row["approved"] or row["version"] != payload.get("version"):
                return jsonify(error="This record has changed. Reload the page to see the saved review."), 409
            data = json.loads(row["data"])
            if action == "save":
                data = payload.get("data")
                def valid(entry, keys):
                    return isinstance(entry, dict) and all(isinstance(entry.get(k), str) and len(entry[k]) <= 500 for k in keys)
                if (not valid(data, FIELDS) or not isinstance(data.get("items"), list) or len(data["items"]) > 300
                        or not all(valid(item, ITEM_FIELDS) for item in data["items"])):
                    return jsonify(error="Check the fields and line items before saving."), 400
                data = {**{k: data[k].strip() for k in FIELDS},
                        "items": [{k: r[k].strip() for k in ITEM_FIELDS} for r in data["items"]]}
                conn.execute("UPDATE invoices SET data=?,vendor_key=?,number_key=?,version=version+1 WHERE id=?",
                             (json.dumps(data), *identity(data), invoice_id))
            else:
                if review(row, data) or payload.get("checked_source") is not True:
                    return jsonify(error="Resolve the flags and confirm the source before approving."), 422
                conn.execute("UPDATE invoices SET approved=1,version=version+1 WHERE id=?", (invoice_id,))
        return jsonify(url=url_for("desk", invoice_id=invoice_id))

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=int(os.environ.get("PORT", "5050")))
