"use strict";
// A whole folder: the browser reads it, the owner chooses, and only the chosen files are sent.
let folderRunning = false;
let folderLinks = [];
window.addEventListener("beforeunload", e => {
  if (folderRunning) e.preventDefault();
});
const megabytes = bytes => bytes < 1e5 ? Math.ceil(bytes / 1024) + " KB" : decimal(bytes / 1024 ** 2, 1) + " MB";
const folderChoice = () => '<div class="folderChoice" hidden><h3>Ganzen Ordner importieren</h3>' +
  "<p>Papermind liest den Ordner mit allen Unterordnern ein und zeigt dir die Dateien. Du wählst dann aus, welche in den Eingang kommen.</p>" +
  '<button type="button" id="pickFolder">Ordner auswählen</button><input type="file" id="folderInput" webkitdirectory multiple hidden></div>';
function offerFolder() {
  const input = $("folderInput");
  // Some mobile browsers cannot choose folders.
  input.closest(".folderChoice").hidden = !("webkitdirectory" in input);
  $("pickFolder").onclick = () => input.click();
  input.onchange = async () => {
    const files = [...input.files];
    input.value = "";
    if (!files.length) return notice("In diesem Ordner sind keine Dateien.");
    if (!await mayLeave()) return;
    $("pickFolder").disabled = true;
    $("pickFolder").textContent = "Wird eingelesen …";
    try {
      await openFolder(files);
    } finally {
      if ($("pickFolder")) {
        $("pickFolder").disabled = false;
        $("pickFolder").textContent = "Ordner auswählen";
      }
    }
  };
}
async function openFolder(files) {
  folderLinks.forEach(link => URL.revokeObjectURL(link));
  folderLinks = [];
  const path = file => file.webkitRelativePath || file.name;
  const type = file => "." + file.name.split(".").pop().toLowerCase();
  // System files such as .DS_Store and the lock files of Office.
  const seen = files.filter(f => !path(f).split("/").some(part => part.startsWith(".")) && !f.name.startsWith("~$"));
  const other = seen.filter(f => !importTypes.includes(type(f)));
  const rows = seen.filter(f => importTypes.includes(type(f)))
    .sort((a, b) => path(a).localeCompare(path(b), "de", {numeric: true}))
    .map(file => ({file, path: path(file).split("/").slice(1).join("/") || file.name, same: []}));
  const start = $("folderInput");
  for (let i = 0; i < rows.length; i += 1000) {
    const part = rows.slice(i, i + 1000);
    const {matches} = await api("/api/documents/names", "POST", {names: part.map(row => row.file.name)});
    part.forEach((row, n) => { row.same = matches[n]; });
  }
  // The dialog was closed or used for something else meanwhile.
  if (!modal.open || !start.isConnected) return;
  if (!rows.length) return notice("In diesem Ordner ist keine Datei, die Papermind lesen kann.");
  const limit = catalog.file_limit;
  for (const row of rows) {
    const {size} = row.file;
    row.blocked = !size ? "Leere Datei" : size > limit * 1024 ** 2 ? "Größer als " + limit + " MB" : "";
    row.twin = row.same.some(d => d.size === size);
    row.on = !row.blocked && !row.twin;
  }
  const known = rows.filter(row => row.same.length && !row.blocked).length, twins = rows.filter(row => row.twin).length;
  const large = rows.some(row => row.file.size > limit * 1024 ** 2);
  const note = row => row.blocked || (row.twin ? "Name und Größe wie im Archiv" : row.same.length ? "Name schon im Archiv" : "");
  show("Ordner „" + path(files[0]).split("/")[0] + "“ importieren",
    "<p>" + plural(rows.length, "Datei gefunden.", "Dateien gefunden.") + " Wähle aus, was in den Eingang kommen soll. Die Dateien im Ordner bleiben unverändert.</p>" +
    (known ? '<p class="folderNote">' + plural(known, "Dateiname ist", "Dateinamen sind") + " schon im Archiv. " +
      (twins ? "Stimmt auch die Größe überein, ist die Datei abgewählt. " : "") + "Mit „Vergleichen“ siehst du beide.</p>" : "") +
    (large ? "<p>Zu große Dateien kannst du importieren, wenn du das Limit unter " + '<a href="/portal#sizeView" target="_blank" rel="noopener">Einstellungen → Dateigröße</a> erhöhst und den Ordner neu auswählst.</p>' : "") +
    '<div class="folderTools"><div class="inline"><button type="button" data-pick="all">Alle auswählen</button><button type="button" data-pick="none">Alle abwählen</button>' +
    (known ? '<button type="button" data-pick="new">Nur neue Dateinamen</button>' : "") + "</div>" +
    '<span id="folderCount" aria-live="polite"></span></div>' +
    '<ul class="folderFiles">' + rows.map((row, i) => '<li data-row="' + i + '"' + (row.blocked ? ' class="blocked"' : "") + '><label><input type="checkbox"' +
      (row.on ? " checked" : "") + (row.blocked ? " disabled" : "") + "><span>" + esc(row.path) + "</span></label>" +
      '<small class="folderState">' + esc(note(row)) + "</small><small>" + megabytes(row.file.size) + '</small><div class="inline">' +
      (row.same.length ? '<button type="button" data-compare aria-expanded="false" aria-label="' + esc(row.path) + ' vergleichen">Vergleichen</button>'
        : '<button type="button" data-open aria-label="' + esc(row.path) + ' ansehen">Ansehen</button>') + "</div></li>").join("") + "</ul>" +
    (other.length ? "<details><summary>" + plural(other.length, "weitere Datei", "weitere Dateien") + " mit anderem Format</summary><p>Diese Formate kann Papermind nicht lesen.</p><ul>" +
      other.slice(0, 100).map(f => "<li>" + esc(path(f).split("/").slice(1).join("/")) + "</li>").join("") +
      (other.length > 100 ? "<li>und " + (other.length - 100) + " weitere</li>" : "") + "</ul></details>" : "") +
    '<label class="check"><input type="checkbox" id="folderTrusted" checked>Quelle ist bekannt. Jetzt verarbeiten.</label>' +
    "<small>Unbestätigte Dateien bleiben bis zur Freigabe im Eingang. Gleiche Inhalte unter anderem Namen findet Papermind nach der Verarbeitung.</small>" +
    '<div class="folderStart"><button type="button" class="primary" id="folderStart"></button><button type="button" id="folderStop" hidden>Anhalten</button><span id="folderProgress" role="status"></span></div>', true);
  $("modalBody").scrollTop = 0;
  const list = $("modalBody").querySelector(".folderFiles"), items = [...list.children];
  const box = i => items[i].querySelector("input");
  const count = () => {
    const chosen = rows.filter(row => row.on);
    $("folderCount").textContent = chosen.length + " von " + rows.length + " ausgewählt" +
      (chosen.length ? " · " + megabytes(chosen.reduce((sum, row) => sum + row.file.size, 0)) : "");
    $("folderStart").textContent = chosen.length ? plural(chosen.length, "Datei", "Dateien") + " importieren" : "Importieren";
    $("folderStart").disabled = !chosen.length;
  };
  count();
  list.onchange = e => {
    rows[Number(e.target.closest("[data-row]").dataset.row)].on = e.target.checked;
    count();
  };
  for (const button of $("modalBody").querySelectorAll("[data-pick]")) button.onclick = () => {
    rows.forEach((row, i) => {
      if (row.blocked || row.done) return;
      row.on = button.dataset.pick === "all" || (button.dataset.pick === "new" && !row.same.length);
      box(i).checked = row.on;
    });
    count();
  };
  list.onclick = e => {
    const button = e.target.closest("button");
    if (!button) return;
    const item = button.closest("[data-row]"), row = rows[Number(item.dataset.row)];
    if ("open" in button.dataset) return openLocal(row.file);
    const open = item.querySelector(".folderCompare");
    button.setAttribute("aria-expanded", String(!open));
    if (open) return open.remove();
    item.insertAdjacentHTML("beforeend", compareLocal(row));
  };
  $("folderStart").onclick = () => sendFolder(rows, items, count);
}
function openLocal(file) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  folderLinks.push(link.href);
  link.target = "_blank";
  link.rel = "noopener";
  link.click();
}
// The new file opens in a tab of its own. For the archive there is a picture of the first page.
function compareLocal({file, same}) {
  const day = value => new Date(value).toLocaleDateString("de-DE");
  return '<div class="folderCompare"><section><h3>Im Ordner</h3><dl><div><dt>Größe</dt><dd>' + megabytes(file.size) + "</dd></div><div><dt>Geändert</dt><dd>" +
    day(file.lastModified) + '</dd></div></dl><button type="button" data-open>Neue Datei ansehen</button></section>' +
    same.map(d => {
      const base = "/api/documents/" + d.id + "/file/";
      return "<section><h3>Im Archiv: " + esc(d.title) + "</h3><small>D-" + d.id + (d.trash ? " · im Papierkorb" : "") + '</small><dl><div' +
        (d.size !== file.size ? ' class="differs"' : "") + "><dt>Größe</dt><dd>" + megabytes(d.size) + (d.size === file.size ? " (gleich)" : " (anders)") + "</dd></div><div><dt>Importiert</dt><dd>" + day(d.imported) + "</dd></div></dl>" +
        (d.preview ? '<a href="' + base + 'preview-1" target="_blank" rel="noopener" title="Groß öffnen"><img src="' + base + 'preview-1?small=true" alt="Erste Seite von D-' + d.id + '"></a>' : "<p>Keine Vorschau</p>") + "</section>";
    }).join("") + "</div>";
}
async function sendFolder(rows, items, count) {
  const chosen = rows.filter(row => row.on), trusted = $("folderTrusted").checked, body = $("folderStart").closest("#modalBody");
  const progress = $("folderProgress"), stop = $("folderStop"), startButton = $("folderStart");
  const controls = [startButton, $("folderTrusted"), ...body.querySelectorAll("[data-pick], .folderFiles input")].filter(c => !c.disabled);
  let stopped = false, done = 0, failed = 0, doubles = 0;
  controls.forEach(c => { c.disabled = true; });
  stop.hidden = false;
  stop.onclick = () => { stopped = true; stop.disabled = true; };
  folderRunning = true;
  try {
    for (const row of chosen) {
      // Closing the dialog ends the import after the present file.
      if (stopped || !modal.open || !progress.isConnected) break;
      progress.textContent = "Datei " + (done + failed + 1) + " von " + chosen.length + " · " + row.file.name;
      const item = items[rows.indexOf(row)], state = item.querySelector(".folderState");
      try {
        const {id, status} = await importFile(row.file, trusted);
        done++;
        if (status.startsWith("Duplikat")) doubles++;
        row.done = true;
        row.on = false;
        state.textContent = (status.startsWith("Duplikat") ? "Inhalt schon im Archiv" : status === "Gespeichert" ? "Importiert" : status) + " · D-" + id;
        item.classList.add("done");
      } catch (error) {
        failed++;
        state.textContent = "Nicht importiert: " + error.message;
        item.classList.add("failed");
      }
    }
  } finally {
    folderRunning = false;
  }
  const report = plural(done - doubles, "Datei ist", "Dateien sind") + " jetzt im Eingang." +
    (doubles ? " " + plural(doubles, "Datei war", "Dateien waren") + " inhaltlich schon im Archiv." : "") +
    (failed ? " " + plural(failed, "Datei ließ", "Dateien ließen") + " sich nicht importieren." : "") +
    (done + failed < chosen.length ? " Angehalten, " + (chosen.length - done - failed) + " noch nicht importiert." : "");
  const complete = done === chosen.length;
  if (modal.open && progress.isConnected) {
    if (complete) modal.close();
    else {
      controls.forEach(c => { c.disabled = false; });
      rows.forEach((row, i) => { if (row.done) Object.assign(items[i].querySelector("input"), {checked: false, disabled: true}); });
      stop.hidden = true;
      stop.disabled = false;
      progress.textContent = report;
      count();
    }
  }
  if (!done) return;
  if (unsaved) return notice(report);
  if (complete && !modal.open) await reset("inbox");
  else await refresh();
  if (!modal.open) notice(report);
}
