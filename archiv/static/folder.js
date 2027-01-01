"use strict";
// A whole folder: the browser reads it, the owner chooses, and only the chosen files are sent.
let importsRunning = 0;
let folderLinks = [];
// Whether a folder is read with everything below it. Kept until the page is left.
let folderDeep = true;
window.addEventListener("beforeunload", e => {
  if (importsRunning) e.preventDefault();
});
const megabytes = bytes => bytes < 1e5 ? Math.ceil(bytes / 1024) + " KB" : decimal(bytes / 1024 ** 2, 1) + " MB";
// Shared by the import of single files and of a whole folder.
const importBar = () => '<div class="importWork" hidden><div class="importLine"><strong data-import="count" role="status"></strong><span data-import="share"></span></div>' +
  '<progress max="1" value="0" aria-label="' + tr("Fortschritt des Imports") + '"></progress>' +
  '<div class="importLine"><small data-import="name"></small><button type="button" data-import="stop">' + tr("Anhalten") + "</button></div></div>";
const importReport = (done, doubles, failed, left) => [
  done > doubles || !doubles && !failed && !left ? tr("{0} jetzt im Eingang.", plural(done - doubles, tr("Datei ist"), tr("Dateien sind"))) : "",
  doubles ? tr("{0} inhaltlich schon im Archiv.", plural(doubles, tr("Datei war"), tr("Dateien waren"))) : "",
  failed ? tr("{0} sich nicht importieren.", plural(failed, tr("Datei ließ"), tr("Dateien ließen"))) : "",
  left ? tr("Angehalten, {0} noch nicht importiert.", left) : "",
].filter(Boolean).join(" ");
// Unlike fetch, this says how much of the file has left the device.
const uploading = (moved, begun) => (url, {headers, method, body}) => new Promise((done, fail) => {
  const request = new XMLHttpRequest();
  request.open(method, url);
  for (const [name, value] of Object.entries(headers)) request.setRequestHeader(name, value);
  request.upload.onprogress = e => e.lengthComputable && moved(e.loaded / e.total);
  request.upload.onload = () => moved(1);
  request.onload = () => done(new Response(request.response, {status: request.status}));
  request.onerror = request.onabort = () => fail(Error("XMLHttpRequest"));
  request.send(body);
  begun(request);
});
// Sends one file after the other and returns how many are left after a stop.
async function sendFiles(files, trusted, place, {stored, refused, next = () => true}) {
  const part = name => place.querySelector('[data-import="' + name + '"]');
  const work = place.querySelector(".importWork"), bar = work.querySelector("progress"), stop = part("stop");
  // Small files take time as well, not only their bytes.
  const weight = file => file.size + 50_000;
  const total = files.reduce((sum, file) => sum + weight(file), 0);
  let before = 0, finished = 0, stopped = false, request = null, share = 0;
  const draw = () => {
    const value = total ? (before + share * weight(files[finished])) / total : 0;
    bar.value = value;
    part("share").textContent = Math.floor(value * 100) + " %";
  };
  work.hidden = false;
  work.scrollIntoView({block: "nearest"});
  stop.disabled = false;
  stop.onclick = () => {
    stopped = stop.disabled = true;
    // A file that has arrived completely is stored in any case. Its answer is still worth waiting for.
    if (share < 1) request?.abort();
  };
  importsRunning++;
  try {
    for (const file of files) {
      if (stopped || !next()) break;
      share = 0;
      part("count").textContent = tr("Datei {0} von {1}", finished + 1, files.length);
      part("name").textContent = part("name").title = file.name;
      draw();
      // The browser does not say that it waits for a cloud, and it may wait without end.
      const hint = setTimeout(() => {
        if (!share) part("name").textContent = file.name + " · " + tr("Liegt sie noch in der Cloud, lädt dein Gerät sie zuerst herunter.");
      }, 4000);
      const moved = now => {
        if (!share && now) part("name").textContent = file.name;
        share = now;
        draw();
      };
      try {
        stored(file, await importFile(file, trusted, uploading(moved, r => { request = r; })));
      } catch (error) {
        if (stopped && share < 1) break;
        refused(file, error);
      } finally {
        clearTimeout(hint);
        request = null;
      }
      before += weight(file);
      finished++;
    }
  } finally {
    importsRunning--;
    work.hidden = true;
  }
  return files.length - finished;
}
const deepSwitch = () => '<label class="check"><input type="checkbox" id="folderDeep"' + (folderDeep ? " checked" : "") + ">" + tr("Unterordner mit durchsuchen") + "</label>";
const folderChoice = () => '<div class="folderChoice" hidden><div class="folderPick"><button type="button" id="pickFolder">' + tr("Ordner auswählen") + "</button>" + deepSwitch() + "</div>" +
  "<small>" + tr("Bei einem Ordner siehst du zuerst alle Dateien und wählst aus, welche in den Eingang kommen.") + "</small>" +
  '<input type="file" id="folderInput" webkitdirectory multiple hidden></div>';
function offerFolder() {
  const input = $("folderInput");
  // Some mobile browsers cannot choose folders.
  input.closest(".folderChoice").hidden = !("webkitdirectory" in input);
  $("pickFolder").onclick = () => input.click();
  $("folderDeep").onchange = e => { folderDeep = e.target.checked; };
  input.onchange = async () => {
    const files = [...input.files];
    input.value = "";
    if (!files.length) return notice(tr("In diesem Ordner sind keine Dateien."));
    if (!await mayLeave()) return;
    $("pickFolder").disabled = true;
    $("pickFolder").textContent = tr("Wird eingelesen …");
    try {
      await openFolder(files);
    } finally {
      if ($("pickFolder")) {
        $("pickFolder").disabled = false;
        $("pickFolder").textContent = tr("Ordner auswählen");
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
  const below = files.some(f => path(f).split("/").length > 2);
  const seen = files.filter(f => (folderDeep || path(f).split("/").length < 3) && !path(f).split("/").some(part => part.startsWith(".")) && !f.name.startsWith("~$"));
  const other = seen.filter(f => !importTypes.includes(type(f)));
  const rows = seen.filter(f => importTypes.includes(type(f)))
    .sort((a, b) => path(a).localeCompare(path(b),locale, {numeric: true}))
    .map(file => ({file, path: path(file).split("/").slice(1).join("/") || file.name, same: []}));
  const start = $("modalBody").firstElementChild;
  for (let i = 0; i < rows.length; i += 1000) {
    const part = rows.slice(i, i + 1000);
    const {matches} = await api("/api/documents/names", "POST", {names: part.map(row => row.file.name)});
    part.forEach((row, n) => { row.same = matches[n]; });
  }
  // The dialog was closed or used for something else meanwhile.
  if (!modal.open || !start.isConnected) return;
  if (!rows.length && below && !folderDeep) return notice(tr("Direkt in diesem Ordner ist keine Datei, die Papermind lesen kann. Schalte „Unterordner mit durchsuchen“ ein."));
  if (!rows.length) return notice(tr("In diesem Ordner ist keine Datei, die Papermind lesen kann."));
  const limit = catalog.file_limit;
  for (const row of rows) {
    const {size} = row.file;
    row.blocked = !size ? tr("Leere Datei") : size > limit * 1024 ** 2 ? tr("Größer als {0} MB", limit) : "";
    row.twin = row.same.some(d => d.size === size);
    row.on = !row.blocked && !row.twin;
  }
  const known = rows.filter(row => row.same.length && !row.blocked).length, twins = rows.filter(row => row.twin).length;
  const large = rows.some(row => row.file.size > limit * 1024 ** 2);
  const note = row => row.blocked || (row.twin ? tr("Name und Größe wie im Archiv") : row.same.length ? tr("Name schon im Archiv") : "");
  show(tr("Ordner „{0}“ importieren", path(files[0]).split("/")[0]),
    "<p>" + tr("{0} Wähle aus, was in den Eingang kommen soll. Die Dateien im Ordner bleiben unverändert.", plural(rows.length, tr("Datei gefunden."), tr("Dateien gefunden."))) + "</p>" +
    (known ? '<p class="folderNote">' + tr("{0} schon im Archiv. {1}Mit „Vergleichen“ siehst du beide.", plural(known, tr("Dateiname ist"), tr("Dateinamen sind")), twins ? tr("Stimmt auch die Größe überein, ist die Datei abgewählt.") + " " : "") + "</p>" : "") +
    (large ? "<p>" + tr("Zu große Dateien kannst du importieren, wenn du das Limit unter") + ' <a href="/portal#sizeView" target="_blank" rel="noopener">' + tr("Einstellungen → Dateigröße") + "</a> " + tr("erhöhst und den Ordner neu auswählst.") + "</p>" : "") +
    (below ? deepSwitch() : "") +
    '<div class="folderTools"><div class="inline"><button type="button" data-pick="all">' + tr("Alle auswählen") + '</button><button type="button" data-pick="none">' + tr("Alle abwählen") + "</button>" +
    (known ? '<button type="button" data-pick="new">' + tr("Nur neue Dateinamen") + "</button>" : "") + "</div>" +
    '<span id="folderCount" aria-live="polite"></span></div>' +
    '<ul class="folderFiles">' + rows.map((row, i) => '<li data-row="' + i + '"' + (row.blocked ? ' class="blocked"' : "") + '><label><input type="checkbox"' +
      (row.on ? " checked" : "") + (row.blocked ? " disabled" : "") + "><span>" + esc(row.path) + "</span></label>" +
      '<small class="folderState">' + esc(note(row)) + "</small><small>" + megabytes(row.file.size) + '</small><div class="inline">' +
      (row.same.length ? '<button type="button" data-compare aria-expanded="false" aria-label="' + tr("{0} vergleichen", esc(row.path)) + '">' + tr("Vergleichen") + "</button>"
        : '<button type="button" data-open aria-label="' + tr("{0} ansehen", esc(row.path)) + '">' + tr("Ansehen") + "</button>") + "</div></li>").join("") + "</ul>" +
    (other.length ? "<details><summary>" + tr("{0} mit anderem Format", plural(other.length, tr("weitere Datei"), tr("weitere Dateien"))) + "</summary><p>" + tr("Diese Formate kann Papermind nicht lesen.") + "</p><ul>" +
      other.slice(0, 100).map(f => "<li>" + esc(path(f).split("/").slice(1).join("/")) + "</li>").join("") +
      (other.length > 100 ? "<li>" + tr("und {0} weitere", other.length - 100) + "</li>" : "") + "</ul></details>" : "") +
    '<label class="check"><input type="checkbox" id="folderTrusted" checked>' + tr("Quelle ist bekannt. Jetzt verarbeiten.") + "</label>" +
    "<small>" + tr("Unbestätigte Dateien bleiben bis zur Freigabe im Eingang. Gleiche Inhalte unter anderem Namen findet Papermind nach der Verarbeitung.") + "</small>" +
    '<div class="folderStart"><button type="button" class="primary" id="folderStart"></button><span id="folderProgress" role="status"></span></div>' + importBar(), true);
  $("modalBody").scrollTop = 0;
  if (below) $("folderDeep").onchange = async e => {
    const before = folderDeep;
    folderDeep = e.target.checked;
    e.target.disabled = true;
    try {
      await openFolder(files);
    } finally {
      // Without any file at the top, the former list stays.
      if (e.target.isConnected) {
        folderDeep = before;
        Object.assign(e.target, {checked: before, disabled: false});
      }
    }
  };
  const list = $("modalBody").querySelector(".folderFiles"), items = [...list.children];
  const box = i => items[i].querySelector("input");
  const count = () => {
    const chosen = rows.filter(row => row.on);
    $("folderCount").textContent = tr("{0} von {1} ausgewählt", chosen.length, rows.length) +
      (chosen.length ? " · " + megabytes(chosen.reduce((sum, row) => sum + row.file.size, 0)) : "");
    $("folderStart").textContent = chosen.length ? tr("{0} importieren", plural(chosen.length, tr("Datei"), tr("Dateien"))) : tr("Importieren");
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
  const day = value => new Date(value).toLocaleDateString(locale);
  return '<div class="folderCompare"><section><h3>' + tr("Im Ordner") + "</h3><dl><div><dt>" + tr("Größe") + "</dt><dd>" + megabytes(file.size) + "</dd></div><div><dt>" + tr("Geändert") + "</dt><dd>" +
    day(file.lastModified) + '</dd></div></dl><button type="button" data-open>' + tr("Neue Datei ansehen") + "</button></section>" +
    same.map(d => {
      const base = "/api/documents/" + d.id + "/file/";
      return "<section><h3>" + tr("Im Archiv: {0}", esc(d.title)) + "</h3><small>D-" + d.id + (d.trash ? " · " + tr("im Papierkorb") : "") + "</small><dl><div" +
        (d.size !== file.size ? ' class="differs"' : "") + "><dt>" + tr("Größe") + "</dt><dd>" + megabytes(d.size) + (d.size === file.size ? " " + tr("(gleich)") : " " + tr("(anders)")) + "</dd></div><div><dt>" + tr("Importiert") + "</dt><dd>" + day(d.imported) + "</dd></div></dl>" +
        (d.preview ? '<a href="' + base + 'preview-1" target="_blank" rel="noopener" title="' + tr("Groß öffnen") + '"><img src="' + base + 'preview-1?small=true" alt="' + tr("Erste Seite von D-{0}", d.id) + '"></a>' : "<p>" + tr("Keine Vorschau") + "</p>") + "</section>";
    }).join("") + "</div>";
}
async function sendFolder(rows, items, count) {
  const chosen = rows.filter(row => row.on), trusted = $("folderTrusted").checked, body = $("folderStart").closest("#modalBody");
  const progress = $("folderProgress"), startButton = $("folderStart");
  const controls = [startButton, $("folderTrusted"), ...body.querySelectorAll("#folderDeep"), ...body.querySelectorAll("[data-pick], .folderFiles input")].filter(c => !c.disabled);
  let done = 0, failed = 0, doubles = 0;
  controls.forEach(c => { c.disabled = true; });
  progress.textContent = "";
  const rowOf = new Map(chosen.map(row => [row.file, row]));
  const mark = (file, name, text) => {
    const item = items[rows.indexOf(rowOf.get(file))];
    item.querySelector(".folderState").textContent = text;
    item.classList.remove("failed");
    item.classList.add(name);
  };
  const left = await sendFiles(chosen.map(row => row.file), trusted, body, {
    // Closing the dialog ends the import after the present file.
    next: () => modal.open && progress.isConnected,
    stored(file, {id, status}) {
      done++;
      const double = status.startsWith("Duplikat");
      if (double) doubles++;
      Object.assign(rowOf.get(file), {done: true, on: false});
      mark(file, "done", (double ? tr("Inhalt schon im Archiv") : status === "Gespeichert" ? tr("Importiert") : said(status)) + " · D-" + id);
    },
    refused(file, error) {
      failed++;
      mark(file, "failed", tr("Nicht importiert: {0}", error.message));
    },
  });
  const report = importReport(done, doubles, failed, left);
  const complete = done === chosen.length;
  if (modal.open && progress.isConnected) {
    if (complete) modal.close();
    else {
      controls.forEach(c => { c.disabled = false; });
      rows.forEach((row, i) => { if (row.done) Object.assign(items[i].querySelector("input"), {checked: false, disabled: true}); });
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
