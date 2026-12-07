const $ = selector => document.querySelector(selector);
const byId = id => document.getElementById(id);
document.querySelectorAll("[data-dialog]").forEach(button => {
  button.addEventListener("click", () => byId(button.dataset.dialog).showModal());
});
document.querySelectorAll(".close").forEach(button => {
  button.addEventListener("click", () => button.closest("dialog").close());
});

function notify(message) {
  const notice = $("#notice");
  notice.textContent = message;
  notice.hidden = false;
  setTimeout(() => { notice.hidden = true; }, 8000);
}
if (sessionStorage.getItem("smartdocs-message")) {
  notify(sessionStorage.getItem("smartdocs-message"));
  sessionStorage.removeItem("smartdocs-message");
}

const fileInput = $("#upload-file");
function showFile() {
  $("#file-label").textContent = fileInput.files[0]?.name || "Choose a file or drop it here";
  $("#upload-message").textContent = "";
}
fileInput.addEventListener("change", showFile);
const drop = $("#drop");
drop.addEventListener("dragover", event => { event.preventDefault(); drop.classList.add("drag"); });
drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
drop.addEventListener("drop", event => {
  event.preventDefault();
  drop.classList.remove("drag");
  fileInput.files = event.dataTransfer.files;
  showFile();
});
$("#upload-form").addEventListener("submit", async event => {
  event.preventDefault();
  const message = $("#upload-message");
  if (fileInput.files.length !== 1 || fileInput.files[0].size > 10 * 1024 * 1024) {
    message.textContent = "Choose one invoice, up to 10 MB.";
    return;
  }
  const button = $("#read-file");
  button.disabled = true;
  message.textContent = "Reading invoice… Scans may take a moment.";
  try {
    const response = await fetch("/upload", {method:"POST", body:new FormData(event.target)});
    const result = await response.json();
    if (!response.ok) throw Error(result.error);
    if (result.existing && result.approved) sessionStorage.setItem("smartdocs-message", "This invoice is already approved. Opened the approved record.");
    else if (result.fallback_reason) sessionStorage.setItem("smartdocs-message", result.fallback_reason);
    location.assign(result.url);
  } catch (error) {
    message.textContent = error.message || "Upload failed. Please try again.";
  } finally { button.disabled = false; }
});

if ($("#invoice-data")) setupDesk(JSON.parse($("#invoice-data").textContent));

function setupDesk(invoice) {
  const removeButton = $("#remove-invoice");
  if (removeButton) {
    async function removeDraft() {
      removeButton.disabled = true;
      try {
        const response = await fetch("/invoice/" + invoice.id + "/remove", {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({version: invoice.version})
        });
        if (response.status === 404) return location.replace("/register");
        const result = await response.json();
        if (!response.ok) throw Error(result.error);
        sessionStorage.setItem("smartdocs-message", "Draft invoice removed.");
        location.replace(result.url);
      } catch (error) {
        notify(error.message || "Could not remove the draft.");
        removeButton.disabled = false;
      }
    }
    removeButton.onclick = removeDraft;
    const previous = history.state?.draft;
    history.replaceState({draft: {id: invoice.id, version: invoice.version}}, "");
    // A save clears this marker before its internal reload. A stale tab
    // displays the newer review instead of discarding another clerk's edits.
    if (performance.getEntriesByType("navigation")[0]?.type === "reload" &&
        previous?.id === invoice.id && previous.version === invoice.version) {
      removeDraft();
    }
  }
  const labels = JSON.parse($("#field-labels").textContent);
  const tabs = [...document.querySelectorAll("[data-pane]")];
  function openTab(name) {
    tabs.forEach(tab => {
      const selected = tab.dataset.pane === name;
      tab.classList.toggle("active", selected);
      tab.setAttribute("aria-pressed", String(selected));
      byId("pane-" + tab.dataset.pane).hidden = !selected;
    });
  }
  tabs.forEach(tab => tab.addEventListener("click", () => openTab(tab.dataset.pane)));
  openTab(location.hash === "#items" ? "items" : "fields");

  let zoom = 100, page = 1;
  function updateViewer() {
    $("#source-page").style.width = zoom + "%";
    $("#zoom").textContent = zoom + "%";
    $("#zoom-in").disabled = zoom >= 200;
    $("#zoom-out").disabled = zoom <= 75;
    $("#page-count").textContent = "Page " + page + " of " + invoice.pages;
    if ($("#prev")) {
      $("#prev").disabled = page === 1;
      $("#next").disabled = page === invoice.pages;
    }
  }
  $("#zoom-in").onclick = () => { zoom += 25; updateViewer(); };
  $("#zoom-out").onclick = () => { zoom -= 25; updateViewer(); };
  function stepPage(delta) {
    page += delta;
    $("#source-page").src = "/invoice/" + invoice.id + "/page/" + page;
    $("#source-page").alt = "Original invoice, page " + page;
    $("#canvas").scrollTo(0, 0);
    updateViewer();
  }
  if ($("#next")) {
    $("#prev").onclick = () => stepPage(-1);
    $("#next").onclick = () => stepPage(1);
  }
  updateViewer();
  $("#expand").onclick = () => {
    $("#large-page").src = $("#source-page").src;
    $("#image-dialog").showModal();
  };

  async function submit(action, payload, form, hash = "") {
    const submitButton = form.querySelector(".primary");
    submitButton.disabled = true;
    let feedback = form.querySelector(".save-error");
    if (!feedback) {
      feedback = document.createElement("p");
      feedback.className = "message save-error";
      feedback.setAttribute("role", "alert");
      form.append(feedback);
    }
    try {
      const response = await fetch("/invoice/" + invoice.id + "/" + action, {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({...payload, version:invoice.version})
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.error || "Could not save this review.");
      let message = action === "approve" ? "Invoice approved." : "Changes saved.";
      if (action === "save") {
        const remaining = form.id === "field-form" ? result.issues[field] : result.issues.items;
        if (remaining) message = "Saved. " + remaining;
      }
      sessionStorage.setItem("smartdocs-message", message);
      if (location.pathname === result.url) {
        history.replaceState(null, "", result.url + hash);
        location.reload();
      } else {
        location.assign(result.url + hash);
      }
    } catch (error) {
      feedback.textContent = error.message;
      submitButton.disabled = false;
    }
  }
  let field;
  const editor = $("#field-editor");
  function closeEditor(restoreFocus = false) {
    if (editor.hidden) return;
    const button = editor.previousElementSibling.querySelector(".field");
    editor.hidden = true;
    button.setAttribute("aria-expanded", "false");
    if (restoreFocus) button.focus();
  }
  $("#cancel-field").onclick = () => closeEditor(true);
  editor.addEventListener("keydown", event => {
    if (event.key === "Escape") closeEditor(true);
  });
  tabs.forEach(tab => tab.addEventListener("click", () => closeEditor()));
  document.querySelectorAll("[data-field]").forEach(button => {
    button.onclick = () => {
      const wasOpen = button.getAttribute("aria-expanded") === "true";
      closeEditor();
      if (wasOpen) return;
      field = button.dataset.field;
      $("#field-title").textContent = labels[field];
      $("#field-value").value = invoice.data[field] || "";
      $("#field-source").textContent = invoice.evidence[field] || "No matching text found. Check the source page.";
      button.closest(".field-row").after(editor);
      button.setAttribute("aria-expanded", "true");
      editor.hidden = false;
      $("#field-value").focus();
    };
  });
  $("#field-form").onsubmit = event => {
    event.preventDefault();
    if (!invoice.approved) submit("save", {data:{...invoice.data, [field]:$("#field-value").value}}, event.target);
  };
  const adjustmentForm = $("#adjustment-form");
  if (adjustmentForm) {
    const rows = $("#adjustment-rows");
    $("#add-adjustment").onclick = () => {
      rows.append($("#adjustment-template").content.cloneNode(true));
      rows.lastElementChild.querySelector("input").focus();
    };
    rows.onclick = event => {
      if (event.target.matches(".remove-adjustment")) event.target.closest(".adjustment-row").remove();
    };
    adjustmentForm.onsubmit = event => {
      event.preventDefault();
      const entries = [...rows.children].map(row => ({
        label:row.querySelector("[name=label]").value, amount:row.querySelector("[name=amount]").value.trim()
      }));
      submit("adjustments", {entries}, adjustmentForm);
    };
  }
  const bankForm = $("#bank-form");
  if (bankForm && !invoice.approved) {
    bankForm.onsubmit = event => {
      event.preventDefault();
      submit("bank-details", {bank:Object.fromEntries(new FormData(bankForm))}, bankForm);
    };
  }
  $("#approve-form").onsubmit = event => {
    event.preventDefault();
    submit("approve", {checked_source:event.target.querySelector("input").checked}, event.target);
  };
  function addRow(item = {}) {
    const row = document.createElement("div");
    row.className = "item-row";
    for (const [key, title] of Object.entries({description:"Description",quantity:"Quantity",rate:"Unit price",amount:"Amount"})) {
      const label = document.createElement("label");
      label.className = "input-label";
      label.append(title);
      const input = document.createElement("input");
      input.name = key;
      input.value = item[key] || "";
      input.maxLength = 500;
      label.append(input);
      row.append(label);
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "icon-button";
    remove.setAttribute("aria-label", "Remove row");
    remove.textContent = "×";
    remove.onclick = () => row.remove();
    row.append(remove);
    $("#item-inputs").append(row);
  }
  if ($("#edit-items")) $("#edit-items").onclick = () => {
    $("#item-inputs").replaceChildren();
    invoice.data.items.forEach(addRow);
    if (!invoice.data.items.length) addRow();
    $("#item-dialog").showModal();
  };
  $("#add-item").onclick = () => addRow();
  $("#item-form").onsubmit = event => {
    event.preventDefault();
    const items = [...document.querySelectorAll(".item-row")].map(row =>
      Object.fromEntries([...row.querySelectorAll("input")].map(input => [input.name,input.value])));
    submit("save", {data:{...invoice.data, items}}, event.target, "#items");
  };
}
