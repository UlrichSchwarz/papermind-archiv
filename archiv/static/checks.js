"use strict";
// Searches through the archive: what to look for, what was found and how to correct it.
const checkKinds = {
  twins: [tr("Dubletten"), tr("Dokumente, die zweimal da sind")],
  damaged: [tr("Fehlerhafte Dokumente"), tr("Beschädigte Originale, Lesefehler, fehlende Vorschau")],
  turned: [tr("Verdrehte Seiten"), tr("Seiten, die seitlich liegen oder auf dem Kopf stehen")],
  blank: [tr("Leere Seiten"), tr("Seiten ohne Text und Bild")],
};
const checkScopes = {all: tr("Im ganzen Archiv"), inbox: tr("Nur im Eingang"), filed: tr("Nur Abgelegtes")};
const checkFix = {turned: tr("Ausgewählte drehen"), blank: tr("Ausgewählte weglassen"), damaged: tr("Ausgewählte neu lesen")};
let checkTimer = 0, checkShown = "", checkChoice = null;
const checkUnticked = new Set();
const findKey = f => [f.doc, f.page, f.kind].join();

async function goToDoc(id, number = 1) {
  if (modal.open) modal.close();
  if (["dashboard", "gallery"].includes(view)) await reset("all");
  await openDoc(id, number, true);
}
const checkState = run => run.state === "running" ? tr("Läuft, {0} von {1}", decimal(run.total - run.left), decimal(run.total))
  : run.state === "stopped" ? tr("Abgebrochen") : run.state === "done" ? tr("Fertig") : tr("Noch kein Suchlauf");
function drawChecks(run) {
  const found = Object.values(run.counts).reduce((n, count) => n + count, 0);
  $("checksOpen").classList.toggle("primary", !!found);
  $("checksOpen").textContent = found ? tr("Korrigieren") : tr("Starten");
  fill("checksBody", '<div class="tileParts"><div>' + tileNumber(decimal(found), found === 1 ? tr("Fund offen") : tr("Funde offen")) +
    tileRow(run.state === "running" ? tr("Suchlauf") : tr("Letzter Lauf"), run.state === "running" || !run.ended ? checkState(run) : lastTime(run.ended)) + '</div><div class="m">' +
    Object.entries(checkKinds).map(([kind, [name]]) => tileRow(name, decimal(run.counts[kind]))).join("") + "</div></div>" +
    '<p class="l"><small>' + tr("Ein Suchlauf ändert nichts. Du wählst aus, was korrigiert wird.") + "</small></p>");
}
function findCard(f) {
  const file = base(f.doc) + "/file/preview-" + f.number, ticked = f.fixable && (f.sure ? !checkUnticked.has(findKey(f)) : checkUnticked.has(findKey(f)));
  return '<li class="find"><label class="check">' + (f.fixable ? '<input type="checkbox" data-find="' + findKey(f) + '"' + (ticked ? " checked" : "") + ' aria-label="' + tr("{0} auswählen", esc(f.title)) + '">' : "") +
    (f.number ? '<span class="findImage"><img loading="lazy" src="' + file + '?small=true" alt="' + tr("Seite {0}", f.number) + '"' + (f.turn ? ' class="turn' + f.turn + '"' : "") + "></span>" : "") + "</label>" +
    '<div><button type="button" class="link" data-doc="' + f.doc + '" data-page="' + (f.number || 1) + '">' + esc(f.title) + "</button><small>D-" + f.doc +
    (f.number ? " · " + tr("Seite {0}", f.number) : "") + " · " + (f.state === "filed" ? tr("Abgelegt") : tr("Im Eingang")) + "</small><p>" + esc(said(f.detail)) + "</p>" +
    (f.kind === "blank" && !f.page ? '<button type="button" data-trash="' + f.doc + '" data-revision="' + f.revision + '">' + tr("In den Papierkorb") + "</button>" : "") +
    '<button type="button" class="link" data-ignore="' + findKey(f) + '">' + tr("Kein Fehler") + "</button></div></li>";
}
function checkResults(r) {
  if (r.state === "never") return "";
  let html = "";
  for (const kind of Object.keys(checkKinds)) {
    const items = r.items.filter(f => f.kind === kind), count = r.counts[kind];
    if (!count) continue;
    html += '<section class="checkGroup" data-kind="' + kind + '"><div class="row"><h3>' + checkKinds[kind][0] + " · " + decimal(count) + "</h3>" +
      (kind === "twins" ? '<button type="button" class="primary" data-compare>' + tr("Vergleichen") + "</button></div>"
        : (items.some(f => f.fixable) ? '<div class="inline"><button type="button" data-all>' + tr("Alle auswählen") + '</button><button type="button" class="primary" data-fix>' + checkFix[kind] + "</button></div>" : "") + "</div>" +
          (kind === "turned" ? "<p>" + tr("Die Bilder zeigen die Seiten schon so, wie sie nach dem Drehen liegen. Danach liest Papermind den Text neu.") + "</p>"
            : kind === "blank" ? "<p>" + tr("Weggelassene Seiten fehlen nur in der Arbeitskopie. Im Original bleiben sie, und du kannst sie unten zurückholen.") + "</p>" : "") +
          "<ul>" + items.map(findCard).join("") + "</ul>" +
          (items.length < count ? "<p>" + tr("Gezeigt werden {0} von {1} Funden. Die übrigen folgen nach der Korrektur.", items.length, decimal(count)) + "</p>" : "")) + "</section>";
  }
  return html || (r.state === "running" ? "<p>" + tr("Bisher nichts gefunden.") + "</p>" : '<p class="checkGood">' + tr("Nichts gefunden. Alles in Ordnung.") + "</p>");
}
function drawCheckDialog(r) {
  const running = r.state === "running";
  $("checkRun").innerHTML = running
    ? "<p><strong>" + checkState(r) + '</strong></p><progress max="' + Math.max(1, r.total) + '" value="' + (r.total - r.left) + '" aria-label="' + tr("Fortschritt des Suchlaufs") + '"></progress>' +
      "<small>" + tr("Du kannst das Fenster schließen. Der Suchlauf geht weiter, neue Dokumente haben Vorrang.") + "</small>"
    : r.ended ? "<small>" + (r.state === "stopped" ? tr("Abgebrochen") + " " : tr("Letzter Suchlauf") + " ") + esc(lastTime(r.ended)) + " · " + r.kinds.map(k => checkKinds[k][0]).join(", ") + " · " + checkScopes[r.scope] + "</small>" : "";
  $("checkStart").hidden = running;
  $("checkStop").hidden = !running;
  const results = checkResults(r) +
    (r.ignored ? '<p><button type="button" class="link" data-unignore>' + tr("{0} als „Kein Fehler“ markiert · wieder zeigen", plural(r.ignored, tr("Fund"), tr("Funde"))) + "</button></p>" : "") +
    (r.hidden.length ? '<details class="checkHidden"><summary>' + tr("Weggelassene Seiten") + " · " + r.hidden.length + "</summary>" + r.hidden.map(h =>
      '<div class="entry row"><span>' + esc(h.title) + "<small>" + tr("D-{0} · Originalseite {1}", h.doc, h.pages.join(", ")) + '</small></span><button type="button" data-restore="' + h.doc + '">' + tr("Zurückholen") + "</button></div>").join("") + "</details>" : "");
  // Drawn only after a change, so that a choice and the position stay.
  if (results === checkShown) return;
  checkShown = results;
  const open = $("checkFound").querySelector("details")?.open;
  $("checkFound").innerHTML = results;
  if (open && $("checkFound").querySelector("details")) $("checkFound").querySelector("details").open = true;
  bindChecks(r);
}
function bindChecks(r) {
  const place = $("checkFound"), on = (name, fn) => {
    for (const button of place.querySelectorAll("[data-" + name + "]")) button.onclick = async () => {
      button.disabled = true;
      try { await fn(button.dataset[name], button); } catch (error) { notice(error.message, error.technical); }
      button.disabled = false;
    };
  };
  const item = key => { const [doc, page, kind] = key.split(","); return {doc: Number(doc), page: Number(page), kind}; };
  const flip = (box, on) => {
    const find = r.items.find(f => findKey(f) === box.dataset.find);
    box.checked = on;
    // Sure finds start with a tick, the others without. Only the difference is remembered.
    checkUnticked[on === !!find.sure ? "delete" : "add"](box.dataset.find);
  };
  for (const box of place.querySelectorAll("[data-find]")) box.onchange = () => flip(box, box.checked);
  on("all", (_, button) => {
    const boxes = [...button.closest("section").querySelectorAll("[data-find]")], all = !boxes.every(b => b.checked);
    for (const box of boxes) flip(box, all);
  });
  on("fix", async (_, button) => {
    const items = [...button.closest("section").querySelectorAll("[data-find]:checked")].map(b => item(b.dataset.find));
    if (!items.length) return notice(tr("Wähle zuerst aus, was korrigiert werden soll."));
    const result = await api("/api/checks/fix", "POST", {items});
    await loadChecks();
    notice(tr("{0} korrigiert und neu gelesen.", plural(result.count, tr("Dokument wird"), tr("Dokumente werden"))) +
      (result.left.length ? " " + tr("Nicht möglich bei {0}.", result.left.map(l => "D-" + l.doc + (l.reason ? " (" + said(l.reason) + ")" : "")).join(", ")) : ""));
  });
  on("ignore", async key => { await api("/api/checks/ignore", "POST", {items: [item(key)]}); await loadChecks(); });
  on("unignore", async () => { await api("/api/checks/ignore", "DELETE"); await loadChecks(); });
  on("restore", async doc => { await api(base(doc) + "/pages/restore", "POST"); await loadChecks(); notice(tr("Die Seiten kommen zurück, sobald der Text neu gelesen ist.")); });
  on("trash", async (doc, button) => {
    if (!await ask(tr("Dieses leere Dokument in den Papierkorb verschieben?"), "", tr("In den Papierkorb"), true)) return;
    await api("/portal/trash/" + doc + "?" + new URLSearchParams({restore: false, revision: button.dataset.revision}), "PUT");
    await loadChecks();
  });
  on("compare", () => openTwins());
  on("doc", (doc, button) => goToDoc(Number(doc), Number(button.dataset.page)));
}
async function loadChecks() {
  clearTimeout(checkTimer);
  if (!modal.open || !$("checkFound")) return;
  const r = await api("/api/checks");
  if (!$("checkFound")) return;
  drawCheckDialog(r);
  // Corrected documents are read again, that changes the list as well.
  checkTimer = setTimeout(() => loadChecks().catch(() => {}), r.state === "running" ? 2000 : 6000);
}
async function openChecks() {
  const r = await api("/api/checks");
  checkChoice ??= {kinds: new Set(r.kinds.length ? r.kinds : Object.keys(checkKinds)), scope: r.scope};
  checkShown = "";
  show(tr("Suchläufe"), "<p>" + tr("Wähle aus, wonach Papermind suchen soll. Ein Suchlauf ändert nichts. Was korrigiert wird, entscheidest du danach.") + "</p>" +
    '<form id="checkForm"><div class="checkChoice">' + Object.entries(checkKinds).map(([kind, [name, text]]) =>
      '<label class="check"><input type="checkbox" value="' + kind + '"' + (checkChoice.kinds.has(kind) ? " checked" : "") + "><span><strong>" + name + "</strong><small>" + text + "</small></span></label>").join("") + "</div>" +
    '<div class="row"><select id="checkScope" aria-label="' + tr("Wo gesucht wird") + '">' + Object.entries(checkScopes).map(([key, name]) =>
      '<option value="' + key + '"' + (key === checkChoice.scope ? " selected" : "") + ">" + name + "</option>").join("") + "</select>" +
    '<button id="checkStart" class="primary">' + tr("Suchlauf starten") + '</button><button type="button" id="checkStop">' + tr("Abbrechen") + "</button></div></form>" +
    '<div id="checkRun" role="status"></div><div id="checkFound"></div>', true);
  $("checkForm").onchange = () => {
    checkChoice = {kinds: new Set([...$("checkForm").querySelectorAll("input:checked")].map(b => b.value)), scope: $("checkScope").value};
  };
  $("checkForm").onsubmit = async event => {
    event.preventDefault();
    if (!checkChoice.kinds.size) return notice(tr("Wähle mindestens eine Art von Fehlern aus."));
    try {
      checkUnticked.clear();
      drawCheckDialog(await api("/api/checks", "POST", {kinds: [...checkChoice.kinds], scope: checkChoice.scope}));
      await loadChecks();
      loadProgress();
    } catch (error) { notice(error.message, error.technical); }
  };
  $("checkStop").onclick = async () => {
    try { drawCheckDialog(await api("/api/checks", "DELETE")); } catch (error) { notice(error.message, error.technical); }
  };
  drawCheckDialog(r);
  checkTimer = setTimeout(() => loadChecks().catch(() => {}), 2000);
}
// From the inbox, where the kind of error is already known.
async function findErrors(kind) {
  checkChoice = {kinds: new Set([kind]), scope: "inbox"};
  checkUnticked.clear();
  await api("/api/checks", "POST", {kinds: [kind], scope: "inbox"});
  await openChecks();
  loadProgress();
}
const startChecks = () => openChecks().catch(error => notice(error.message, error.technical));
$("checks").onclick = $("checksOpen").onclick = startChecks;
