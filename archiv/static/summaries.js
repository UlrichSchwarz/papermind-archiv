"use strict";
// Summaries of whole documents, written by the owner's AI, and the instructions for them.
let digestTimer = 0, digestOpen = 0, digestDraft = null;

const digestLabel = state => !state ? tr("Zusammenfassen") : state === "waiting" ? tr("Zusammenfassung läuft") : tr("Zusammenfassung öffnen");
const digestUrl = doc => base(doc) + "/digest";

// Everything is escaped first. Links and pictures of the answer stay plain text.
function markdown(text) {
  const inline = value => esc(value).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/(^|[\s(])\*([^\s*](?:[^*]*[^\s*])?)\*(?=[\s).,:;!?]|$)/g, "$1<em>$2</em>");
  let html = "", open = "";
  const inside = tag => {
    if (open === tag) return;
    html += (open && "</" + open + ">") + (tag && "<" + tag + ">");
    open = tag;
  };
  for (const line of text.split("\n")) {
    let found;
    if (!line.trim()) { if (open === "table") inside(""); }
    else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) inside("");
    else if ((found = /^\s*#{1,6}\s+(.*?)\s*#*$/.exec(line))) { inside(""); html += "<h3>" + inline(found[1]) + "</h3>"; }
    else if ((found = /^(\s*)([-*•+]|\d+[.)])\s+(.*)$/.exec(line))) {
      const numbered = /\d/.test(found[2]), deep = found[1].length > 1 && open;
      if (!deep) inside(numbered ? "ol" : "ul");
      html += (deep ? '<li class="deep">' : numbered ? '<li value="' + parseInt(found[2], 10) + '">' : "<li>") + inline(found[3]) + "</li>";
    } else if (/^\s*\|.*\|\s*$/.test(line)) {
      if (/^[\s|:-]+$/.test(line)) continue;
      const cell = open === "table" ? "td" : "th";
      inside("table");
      html += "<tr>" + line.trim().slice(1, -1).split("|").map(value => "<" + cell + ">" + inline(value.trim()) + "</" + cell + ">").join("") + "</tr>";
    } else { inside(""); html += "<p>" + inline(line.trim()) + "</p>"; }
  }
  inside("");
  return html;
}

function digestProgress(progress, place) {
  if (!progress) return "<p>" + tr("Wartet, bis die KI frei ist.") + "</p>";
  return "<p>" + (place ? tr("Die KI bei {0} liest das Dokument. Das kann einige Minuten dauern.", esc(place)) : tr("Die KI liest das Dokument. Das kann einige Minuten dauern.")) + "</p>" +
    (progress.total > 1 ? '<progress max="' + progress.total + '" value="' + progress.done + '" aria-label="' + tr("Fortschritt der Zusammenfassung") + '"></progress><small>' +
      tr("Langes Dokument, Schritt {0} von {1}", Math.min(progress.done + 1, progress.total), progress.total) + "</small>" : "");
}
const digestNoAI = () => '<div class="helpBox"><strong>' + tr("Es ist keine KI eingeschaltet") + "</strong><p>" +
  tr("Verbinde zuerst deine KI, zum Beispiel Ollama oder LM Studio.") + '</p><p><a class="button" href="/portal#localAI">' + tr("Einstellung öffnen") + "</a></p></div>";
// One place for the errors of all buttons in this window.
function digestOn(id, act, box = document, fail = notice) {
  const button = box.querySelector("#" + id);
  if (button) button.onclick = async () => {
    button.disabled = true;
    try { await act(); } catch (error) { fail(error.message, error.technical); }
    button.disabled = false;
  };
}
function digestLater(act, soon) {
  clearTimeout(digestTimer);
  digestTimer = setTimeout(() => act().catch(() => digestLater(act, soon)), soon ? 2000 : 8000);
}

// One document
async function loadDigest(doc) {
  const d = await api(digestUrl(doc));
  if (digestOpen !== doc || !modal.open || !$("digestOne")) return;
  drawDigest(d);
  if (d.state === "waiting") digestLater(() => loadDigest(doc), true);
}
// The gallery shows the same beside the page, without the ways to other windows.
function drawDigest(d, beside = null) {
  const waiting = d.state === "waiting";
  const html = (d.ready ? "" : digestNoAI()) +
    (waiting && d.ready ? '<div class="digestWait" role="status">' + digestProgress(d.progress, d.place) + "<small>" + (beside ? tr("Du kannst weiterblättern. Die Zusammenfassung wird trotzdem fertig.") : tr("Du kannst das Fenster schließen. Die Zusammenfassung wird trotzdem fertig.")) + "</small></div>" : "") +
    (d.state === "error" ? '<p class="warning">' + esc(said(d.error)) + "</p>" : "") +
    (d.body
      ? (d.old ? '<p class="warning">' + tr("Der Text des Dokuments wurde seitdem neu gelesen. Lass die Zusammenfassung neu schreiben.") + "</p>" : "") +
        (d.doubts.length ? '<p class="warning">' + tr("Nicht im erkannten Text gefunden: {0}. Vergleiche das mit dem Original.", esc(d.doubts.map(v => /^\d{4}-\d\d-\d\d$/.test(v) ? showDay(v) : v).join(", "))) + "</p>" : "") +
        '<article class="digest">' + markdown(d.body) + "</article>" +
        '<p class="muted"><small>' + esc(said(d.origin)) + " · " + esc(lastTime(d.at)) + ". " + tr("Die KI kann sich irren. Prüfe Wichtiges am Original.") + "</small></p>"
      : "") +
    '<div class="inline digestTools">' +
    (waiting ? '<button type="button" id="digestStop">' + tr("Abbrechen") + "</button>"
      : (d.ready ? '<button type="button" id="digestStart"' + (d.body ? "" : ' class="primary"') + ">" + (d.body ? tr("Neu schreiben") : tr("Zusammenfassen")) + "</button>" : "") +
        (d.body ? '<a class="button" download href="' + digestUrl(d.doc) + '.md">' + tr("Als MD-Datei speichern") + '</a><button type="button" id="digestDrop">' + tr("Löschen") + "</button>" : "")) +
    (beside ? "" : '<button type="button" id="digestDoc">' + tr("Dokument öffnen") + '</button><button type="button" class="link" id="digestTemplate">' + tr("Vorlage anpassen") + '</button><button type="button" class="link" id="digestAll">' + tr("Alle Zusammenfassungen") + "</button>") + "</div>";
  const box = beside?.box || $("digestOne");
  const again = beside?.again || (() => loadDigest(d.doc)), gone = beside?.again || openDigests;
  const on = (id, act) => digestOn(id, act, box, beside?.fail);
  // Only a change is drawn, so that focus and selection stay.
  if (box.shown === html) return;
  box.innerHTML = box.shown = html;
  on("digestStart", async () => {
    await api(digestUrl(d.doc), "POST");
    await again();
  });
  on("digestStop", async () => {
    await api(digestUrl(d.doc) + "?stop=true", "DELETE");
    await (d.body ? again : gone)();
  });
  on("digestDrop", async () => {
    if (!await ask(tr("Diese Zusammenfassung löschen?"), tr("Das Dokument selbst bleibt unverändert."), tr("Löschen"), true)) return;
    await api(digestUrl(d.doc), "DELETE");
    await gone();
  });
  on("digestDoc", async () => { if (await mayLeave()) await goToDoc(d.doc); });
  on("digestTemplate", () => openTemplate(d.doc));
  on("digestAll", openDigests);
}
async function openDigest(doc, start = false) {
  let d = await api(digestUrl(doc));
  if (start && d.ready && !d.state) d = await api(digestUrl(doc), "POST");
  digestOpen = doc;
  show(tr("Zusammenfassung"), '<h3 class="digestTitle">' + esc(d.title) + '</h3><div id="digestOne"></div>', true);
  drawDigest(d);
  if (d.state === "waiting") digestLater(() => loadDigest(doc), true);
}

// All of them
async function loadDigests() {
  const r = await api("/api/digests");
  if (!modal.open || !$("digestList")) return;
  const html = r.items.map(d => '<div class="entry row"><span><button type="button" class="link" data-digest="' + d.doc + '">' + esc(d.title) + "</button><small>" +
    esc([d.party, d.day && showDay(d.day)].filter(Boolean).join(" · ")) + "</small></span><small>" +
    (d.state === "waiting" ? d.progress ? tr("Wird geschrieben") : tr("Wartet") : d.state === "error" ? tr("Nicht geklappt") : esc(lastTime(d.at))) + "</small></div>").join("") ||
    '<p class="muted">' + tr("Noch keine Zusammenfassung. Suche oben ein Dokument aus.") + "</p>";
  const box = $("digestList");
  if (box.shown !== html) {
    box.innerHTML = box.shown = html;
    bindDigests(box);
  }
  digestLater(loadDigests, r.items.some(d => d.state === "waiting"));
}
function bindDigests(box) {
  for (const button of box.querySelectorAll("[data-digest]")) button.onclick = () =>
    openDigest(Number(button.dataset.digest), "start" in button.dataset).catch(error => notice(error.message, error.technical));
}
async function openDigests() {
  const r = await api("/api/digests");
  digestOpen = 0;
  show(tr("Zusammenfassungen"), (r.ready ? "" : digestNoAI()) +
    "<p>" + (r.place ? tr("Suche ein Dokument aus. Die KI bei {0} liest seinen Text und schreibt die wichtigsten Punkte auf.", esc(r.place)) : tr("Suche ein Dokument aus. Deine KI liest seinen Text und schreibt die wichtigsten Punkte auf.")) + "</p>" +
    '<label>' + tr("Dokument suchen") + '<input type="search" id="digestSearch" autocomplete="off" maxlength="250" placeholder="' + tr("Titel, Absender oder Text") + '"></label><div id="digestHits" role="status"></div>' +
    '<div class="row digestHead"><h3>' + tr("Vorhandene Zusammenfassungen") + '</h3><button type="button" id="digestTemplate">' + tr("Vorlage anpassen") + '</button></div><div id="digestList"></div>', true);
  let wait, asked = 0;
  $("digestSearch").oninput = event => {
    const q = event.target.value.trim(), now = ++asked;
    clearTimeout(wait);
    if (!q) return $("digestHits").replaceChildren();
    wait = setTimeout(async () => {
      try {
        const found = await api("/api/documents?" + new URLSearchParams({q}));
        if (now !== asked || !$("digestHits")) return;
        const items = found.items.filter(d => d.job === "done").slice(0, 8);
        $("digestHits").innerHTML = items.map(d => '<div class="entry row"><span>' + esc(d.title) + "<small>" + esc([d.party, fmt(d.day)].filter(Boolean).join(" · ")) +
          '</small></span><button type="button" data-start data-digest="' + d.id + '" aria-label="' + tr("{0} zusammenfassen", esc(d.title)) + '">' + tr("Zusammenfassen") + "</button></div>").join("") ||
          '<p class="muted">' + tr("Keine Treffer") + "</p>";
        bindDigests($("digestHits"));
      } catch (error) { notice(error.message, error.technical); }
    }, 250);
  };
  digestOn("digestTemplate", () => openTemplate());
  await loadDigests();
}

// The instructions
async function openTemplate(doc = 0) {
  const t = await api("/api/digests/template");
  digestOpen = 0;
  show(tr("Vorlage für Zusammenfassungen"), "<p>" + tr("Mit diesem Text sagst du der KI, wie eine Zusammenfassung aussehen soll. Ändere Gliederung, Länge oder Sprache, wie du es brauchst. Er gilt für alle neuen Zusammenfassungen.") + "</p>" +
    '<form id="templateForm"><label>' + tr("Vorlage in Markdown") + '<textarea name="text" id="templateText" rows="18" maxlength="4000" spellcheck="false"></textarea></label>' +
    '<p id="templateState" role="status"></p><div class="inline digestTools"><button class="primary">' + tr("Speichern") + '</button><button type="button" id="templateOpen">' + tr("MD-Datei öffnen") + '</button><input type="file" id="templateFile" accept=".md,.txt,text/markdown,text/plain" hidden>' +
    '<a class="button" download href="/api/digests/template.md">' + tr("Als MD-Datei speichern") + '</a><button type="button" id="templateStandard">' + tr("Standard wiederherstellen") + '</button><button type="button" class="link" id="templateBack">' + tr("Zurück") + "</button></div></form>", true);
  const text = $("templateText"), state = $("templateState");
  const change = (value, message = "") => {
    digestDraft = value === t.text ? null : value;
    state.textContent = message || (digestDraft === null ? "" : tr("Noch nicht gespeichert."));
  };
  text.value = digestDraft ?? t.text;
  change(text.value);
  text.oninput = () => change(text.value);
  $("templateOpen").onclick = () => $("templateFile").click();
  $("templateFile").onchange = async event => {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    const read = file.size > 16000 ? "" : (await file.text()).replace(/\r\n?/g, "\n").trim();
    if (!read || read.length > 4000 || read.includes("\0")) { state.textContent = tr("Die Datei ist leer, keine Textdatei oder länger als 4000 Zeichen."); return; }
    text.value = read;
    change(read, tr("Datei geöffnet. Prüfe den Text und speichere ihn."));
  };
  digestOn("templateStandard", () => { text.value = t.standard; change(t.standard, tr("Das ist die Vorlage von Papermind. Speichere, um sie zu verwenden.")); });
  digestOn("templateBack", () => doc ? openDigest(doc) : openDigests());
  $("templateForm").onsubmit = async event => {
    event.preventDefault();
    try {
      const saved = await api("/api/digests/template", "PUT", {text: text.value});
      Object.assign(t, saved);
      if (text.isConnected) text.value = saved.text;
      change(saved.text, tr("Gespeichert. Die Vorlage gilt ab der nächsten Zusammenfassung."));
    } catch (error) { notice(error.message, error.technical); }
  };
}
$("digests").onclick = () => openDigests().catch(error => notice(error.message, error.technical));
