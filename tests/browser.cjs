const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs/promises");
const path = require("node:path");
const readline = require("node:readline");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "..");
// Bind an unused port and keep the test register separate from the clerk's database.
const startServer = `
import logging
import signal
import tempfile
from unittest.mock import patch
from pathlib import Path
from app import create_app
from werkzeug.serving import make_server

def stop(*_):
    raise SystemExit

logging.getLogger("werkzeug").setLevel(logging.ERROR)
signal.signal(signal.SIGTERM, stop)
with patch("gemini.api_key", return_value=""), tempfile.TemporaryDirectory() as tmp:
    with make_server("127.0.0.1", 0, create_app(Path(tmp) / "test.sqlite3")) as server:
        print(server.server_port, flush=True)
        server.serve_forever()
`;

async function upload(page, filename) {
  await page.getByRole("button", {name: "Upload invoice", exact: true}).click();
  await page.locator("#upload-file").setInputFiles(path.join(root, "samples", filename));
  await Promise.all([page.waitForEvent("load"), page.locator("#read-file").click()]);
  assert.equal(await page.locator(".filebar strong").innerText(), filename);
}

async function save(page, button) {
  await Promise.all([page.waitForEvent("load"), button.click()]);
}

async function desktop(page, base) {
  await page.goto(base);
  const approve = page.locator("[data-dialog=approve-dialog]");
  assert.ok(await approve.isDisabled());
  await page.locator("#zoom-in").click();
  assert.equal(await page.locator("#zoom").innerText(), "125%");
  await page.locator("#expand").click();
  await page.locator("#image-dialog[open] img").waitFor();
  await page.keyboard.press("Escape");

  await upload(page, "elm-office.pdf");
  assert.match(await page.locator(".ocr").innerText(), /Gemini was unavailable. Read locally/);
  assert.equal((await page.locator(".review-head .status").innerText()).trim(), "Needs human review");
  assert.match(await page.locator(".ocr").innerText(), /Check each field, line item and total against the original/);
  const originalUrl = page.url();
  await page.locator("[data-pane=items]").click();
  assert.equal(await page.locator("#pane-items tbody tr").count(), 3);
  await approve.click();
  await page.locator("#approve-form .primary").click();
  assert.ok(await page.locator("#approve-dialog[open]").isVisible());
  assert.equal(await page.locator("#approve-form input").evaluate(el => el.validity.valueMissing), true);
  await page.locator("#approve-form input").check();
  await save(page, page.locator("#approve-form .primary"));
  assert.equal((await page.locator(".review-head .status").innerText()).trim(), "Approved");
  await page.locator("[data-field=total]").click();
  assert.equal(await page.locator("#field-value").isEditable(), false);

  const [download] = await Promise.all([
    page.waitForEvent("download"), page.getByRole("link", {name:"Export PDF"}).click()
  ]);
  assert.match(download.suggestedFilename(), /review\.pdf$/);
  const pdf = await fs.readFile(await download.path());
  assert.equal(pdf.subarray(0, 5).toString(), "%PDF-");
  await upload(page, "elm-office.pdf");
  assert.equal(page.url(), originalUrl);
  assert.match(await page.locator("#notice").innerText(), /already approved/);
  await upload(page, "elm-reprint.pdf");
  assert.ok(await approve.isDisabled());
  assert.match(await page.locator(".exception").innerText(), /already approved/);
  await page.locator("nav").getByRole("link", {name:"Invoice register"}).click();
  assert.equal(await page.locator(".ledger tbody tr").count(), 3);
  const approved = page.locator(".ledger tr").filter({has:page.getByText("Approved", {exact:true})});
  await approved.getByRole("link", {name:"Open"}).click();
  assert.equal(page.url(), originalUrl);
  await page.reload();
  assert.equal(await page.locator("#remove-invoice").count(), 0);
  assert.equal((await page.request.post(originalUrl + "/remove", {data: {version: 2}})).status(), 409);
  for (const mode of ["button", "refresh"]) {
    await upload(page, "missing-due-date.pdf");
    const draft = page.url();
    if (mode === "button") await page.getByRole("button", {name: "Remove draft invoice"}).click();
    else await page.reload();
    await page.waitForURL(base + "/register");
    assert.equal((await page.request.get(draft + "/export")).status(), 404);
    assert.equal((await page.request.get(draft + "/page/1")).status(), 404);
  }
  console.log("PASS draft removal by button and refresh, approved record retained");
  console.log("PASS desktop review, source confirmation, locked approval, PDF download, duplicate handling and register");
}

async function mobile(page, base) {
  await page.setViewportSize({width:390, height:844});
  await page.goto(base + "/invoice/1");
  const stale = await page.context().newPage();
  await stale.goto(page.url());
  const date = page.locator("[data-field=issued]");
  await date.click();
  assert.match(await page.locator("#field-source").innerText(), /04\/06\/2026/);
  await page.keyboard.press("Escape");
  assert.equal(await date.getAttribute("aria-expanded"), "false");
  assert.ok(await date.evaluate(el => el === document.activeElement));
  await date.click();
  await page.locator("#field-value").fill("2026-06-04");
  await save(page, page.getByRole("button", {name:"Save field"}));
  assert.ok(await page.locator("[data-dialog=approve-dialog]").isEnabled());
  await stale.locator("[data-field=issued]").click();
  await stale.locator("#field-value").fill("2026-04-06");
  await stale.getByRole("button", {name:"Save field"}).click();
  await stale.getByRole("alert").filter({hasText:"record has changed"}).waitFor();
  await stale.reload();
  assert.match(await stale.locator("[data-field=issued]").innerText(), /2026-06-04/);
  await stale.close();

  await upload(page, "harbour-receipt.pdf");
  await page.locator("[data-pane=items]").click();
  assert.ok(await page.locator("[data-dialog=approve-dialog]").isDisabled());
  await page.locator("#edit-items").click();
  const row = page.locator(".item-row").first();
  await row.getByLabel("Description").fill("Equipment hire (two days)");
  await row.getByLabel("Quantity").fill("2");
  await row.getByLabel("Unit price").fill("57.50");
  await row.getByLabel("Amount").fill("115.00");
  await save(page, page.getByRole("button", {name:"Save items"}));
  assert.ok(await page.locator("#pane-items").isVisible());
  assert.match(await page.locator("#pane-items tbody").innerText(), /Equipment hire/);
  assert.ok(await page.locator("[data-dialog=approve-dialog]").isEnabled());
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  console.log("PASS mobile inline edit, keyboard cancellation, stale edit protection and wrapped-row correction");
}

async function scans(page) {
  await page.getByRole("button", {name:"Upload invoice", exact:true}).click();
  await page.locator("#upload-file").setInputFiles({
    name:"broken.pdf", mimeType:"application/pdf", buffer:Buffer.from("%PDF- garbage")
  });
  await page.locator("#read-file").click();
  await page.locator("#upload-message").filter({hasText:/could not be opened/}).waitFor();
  await page.locator("#upload-file").setInputFiles(path.join(root, "samples/westbrook-scan.jpg"));
  await save(page, page.locator("#read-file"));
  assert.equal(await page.locator("h1").innerText(), "Westbrook Paper Ltd");
  assert.match(await page.locator(".ocr").innerText(), /page 1/);
  assert.match(await page.locator("[data-field=total]").innerText(), /756\.00/);
  await upload(page, "westbrook-image-only.pdf");
  assert.equal(await page.locator(".exception").count(), 0);
  assert.ok(await page.locator("[data-dialog=approve-dialog]").isEnabled());
  console.log("PASS corrupt-file recovery, JPEG and scanned PDF OCR, cross-format copy choice");
}

async function run() {
  const server = spawn(process.env.PYTHON || "python3", ["-c", startServer], {
    cwd: root, stdio: ["ignore", "pipe", "inherit"]
  });
  let browser;
  try {
    const lines = readline.createInterface({input:server.stdout});
    const firstLine = await lines[Symbol.asyncIterator]().next();
    lines.close();
    assert.match(firstLine.value || "", /^\d+$/, "Flask test server did not start");
    const base = "http://127.0.0.1:" + firstLine.value;
    browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
    const context = await browser.newContext({viewport:{width:1366, height:900}});
    const errors = [];
    context.on("page", tab => tab.on("pageerror", error => errors.push(error.message)));
    const page = await context.newPage();
    page.setDefaultTimeout(8000);
    await desktop(page, base);
    await mobile(page, base);
    await scans(page);
    await page.getByText("Other charges and credits", {exact:true}).click();
    await page.getByRole("button", {name:"Add adjustment"}).click();
    await page.getByLabel("Printed description").fill("Delivery charge");
    await page.getByLabel("Amount (GBP)", {exact:true}).fill("4.50");
    await save(page, page.getByRole("button", {name:"Save adjustments"}));
    assert.ok(await page.locator("[data-dialog=approve-dialog]").isDisabled());
    await page.getByRole("button", {name:"Remove", exact:true}).click();
    await save(page, page.getByRole("button", {name:"Save adjustments"}));
    assert.ok(await page.locator("[data-dialog=approve-dialog]").isEnabled());
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.deepEqual(errors, []);
  } finally {
    await browser?.close();
    if (server.exitCode === null && server.signalCode === null) {
      const exited = once(server, "exit");
      server.kill();
      await exited;
    }
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
