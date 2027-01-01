"use strict";
// Read all documents once more: what to do, for which documents, and how far it is.
const scanKinds = {
  summary: [tr("Zusammenfassungen"), tr("Die KI schreibt die wichtigsten Punkte auf")],
  metadata: [tr("Metadaten"), tr("Die KI liest Titel, Typ, Tags, Absender, Datum und Betrag")],
  ocr: [tr("Texterkennung (OCR)"), tr("Papermind erkennt den Text der Seiten neu, ohne KI")],
};
const scanWhich = {missing: tr("Nur wo etwas fehlt"), all: tr("Alle Dokumente, auch wenn nichts fehlt")};
let scanTimer = 0, scanChoice = null, scanCounted = null, scanAsked = 0, scanAI = null;

const scanWish = () => ({kinds: [...scanChoice.kinds], scope: scanChoice.scope, which: scanChoice.which,
  origin: [...scanChoice.kinds].some(k => k !== "ocr") ? scanAI.origin : ""});
// Before anything goes to someone else, the owner sees how much and to whom.
async function scanAgreed(count) {
  return !scanAI.place || !count || ask(tr("Texte an {0} schicken?", scanAI.place),
    tr("Die Texte von {0} verlassen dein Netzwerk. Darin können Namen, Kontonummern oder Gesundheitsangaben stehen. Jede Anfrage kann beim Anbieter Geld kosten.",
      plural(count, tr("Dokument"), tr("Dokumenten"))), tr("Schicken und starten"));
}
async function countScan() {
  const now = ++scanAsked, place = $("scanCount");
  scanCounted = null;
  $("scanStart").disabled = true;
  if (!scanChoice.kinds.size) { place.textContent = tr("Wähle mindestens eine Aufgabe aus."); return; }
  if (!scanAI.ready && scanWish().origin) { place.textContent = tr("Für Zusammenfassungen und Metadaten brauchst du eine eingeschaltete KI."); return; }
  const found = await api("/api/scan/count", "POST", scanWish());
  if (now !== scanAsked || !$("scanCount")) return;
  scanCounted = found;
  $("scanStart").disabled = !found.documents;
  place.textContent = found.documents
    ? tr("Betrifft {0}.", plural(found.documents, tr("Dokument"), tr("Dokumente")))
    : scanChoice.which === "missing" ? tr("Hier fehlt nichts. Wähle „Alle Dokumente“, um trotzdem neu zu beginnen.") : tr("Dafür gibt es gerade kein passendes Dokument.");
}
function scanResult(r) {
  if (r.state === "never" || !r.kinds) return "";
  const active = ["running", "paused"].includes(r.state), done = r.total - r.left;
  const state = {running: r.auto ? tr("Der Hintergrunddienst arbeitet") : tr("Komplettscan läuft"), paused: tr("Angehalten"), stopped: tr("Beendet"), done: tr("Fertig")}[r.state];
  let html = "<p><strong>" + state + (r.total ? " · " + tr("{0} von {1} Dokumenten", decimal(done), decimal(r.total)) : "") + "</strong></p>";
  if (active) html += '<progress max="' + Math.max(1, r.total) + '" value="' + done + '" aria-label="' + tr("Fortschritt des Komplettscans") + '"></progress>';
  if (r.state === "running") {
    html += "<small>" + (r.waiting ? esc(said(r.waiting)) + " " + tr("Papermind versucht es in einigen Minuten noch einmal.")
      : r.now ? tr("Gerade: D-{0} {1} · {2}", r.now.doc, esc(r.now.title), steps[r.now.step])
      : r.auto && r.service.resting ? tr("Der Dienst macht gerade Pause. Er nutzt {0} % der Rechenzeit.", r.service.share) : tr("Das nächste Dokument beginnt gleich.")) + "</small>" +
      "<small>" + (r.auto ? tr("Ein eigener Komplettscan ersetzt diesen Lauf.") : tr("Du kannst das Fenster schließen. Neue Dokumente haben Vorrang.")) + "</small>";
  }
  if (r.error) html += '<p class="warning">' + esc(said(r.error)) + "</p>";
  if (r.ended) html += "<small>" + esc(lastTime(r.ended)) + "</small>";
  html += '<div class="scanCounts">' + Object.keys(scanKinds).filter(k => r.kinds.includes(k)).map(k => "<span>" + scanKinds[k][0] + " <strong>" + decimal(r.counts[k]) + "</strong></span>").join("") + "</div>";
  if (r.failures) html += '<details class="checkHidden"><summary>' + tr("Nicht geklappt") + " · " + decimal(r.failures) + "</summary>" + r.failed.map(f =>
    '<div class="entry"><button type="button" class="link" data-doc="' + f.doc + '">' + esc(f.title) + "</button><small>" + scanKinds[f.step][0] + " · " + esc(said(f.reason)) + "</small></div>").join("") + "</details>";
  return html;
}
function drawScan(r) {
  const own = !r.auto && ["running", "paused"].includes(r.state), box = $("scanRun"), html = scanResult(r);
  // A run of the owner is finished before the next one is chosen.
  $("scanForm").hidden = own;
  $("scanPause").hidden = r.state !== "running" || r.auto;
  $("scanResume").hidden = r.state !== "paused";
  $("scanStop").hidden = !own;
  scanAI = r.ai;
  $("scanAI").textContent = r.ai.ready ? tr("KI-Modell: {0}", r.ai.model) + (r.ai.place ? " · " + tr("online bei {0}", r.ai.place) : "") : tr("Es ist keine KI eingeschaltet");
  if (box.shown === html) return;
  const open = box.querySelector("details")?.open;
  box.innerHTML = box.shown = html;
  if (open && box.querySelector("details")) box.querySelector("details").open = true;
  for (const button of box.querySelectorAll("[data-doc]")) button.onclick = () => goToDoc(Number(button.dataset.doc)).catch(error => notice(error.message, error.technical));
}
function scanLater() {
  clearTimeout(scanTimer);
  scanTimer = setTimeout(async () => {
    if (!modal.open || !$("scanRun")) return;
    try {
      const r = await api("/api/scan");
      if (!$("scanRun")) return;
      const before = $("scanForm").hidden;
      drawScan(r);
      if (before && !$("scanForm").hidden) await countScan();
    } catch {}
    scanLater();
  }, 2000);
}
async function openScan() {
  const r = await api("/api/scan");
  scanChoice ??= {kinds: new Set(r.ai.ready ? ["summary", "metadata"] : ["ocr"]), scope: "all", which: "missing"};
  const options = (list, chosen) => Object.entries(list).map(([key, name]) => '<option value="' + key + '"' + (key === chosen ? " selected" : "") + ">" + name + "</option>").join("");
  show(tr("Komplettscan"), "<p>" + tr("Papermind geht vorhandene Dokumente noch einmal durch, zum Beispiel mit einer neuen KI. Was du selbst eingetragen hast, bleibt, und Abgelegtes bleibt abgelegt.") + "</p>" +
    '<form id="scanForm"><div class="checkChoice">' + Object.entries(scanKinds).map(([kind, [name, text]]) =>
      '<label class="check"><input type="checkbox" value="' + kind + '"' + (scanChoice.kinds.has(kind) ? " checked" : "") + "><span><strong>" + name + "</strong><small>" + text + "</small></span></label>").join("") + "</div>" +
    '<div class="scanWhere"><select id="scanWhich" aria-label="' + tr("Welche Dokumente") + '">' + options(scanWhich, scanChoice.which) + '</select><select id="scanScope" aria-label="' + tr("Wo gesucht wird") + '">' + options(checkScopes, scanChoice.scope) + "</select></div>" +
    '<p id="scanOcrNote" class="muted"><small>' + tr("Die neue Texterkennung legt zu jedem Dokument eine weitere Fassung an. Das braucht Speicherplatz.") + "</small></p>" +
    '<p><span id="scanCount" role="status"></span></p><button id="scanStart" class="primary" disabled>' + tr("Komplettscan starten") + "</button></form>" +
    '<div id="scanRun" role="status"></div><div class="inline digestTools"><button type="button" id="scanPause">' + tr("Anhalten") + '</button><button type="button" id="scanResume" class="primary">' + tr("Fortsetzen") + '</button><button type="button" id="scanStop">' + tr("Beenden") + "</button></div>" +
    '<p class="muted"><small><span id="scanAI"></span> · <a href="/portal#serviceView">' + tr("Hintergrunddienst einstellen") + "</a></small></p>", true);
  const changed = () => {
    scanChoice = {kinds: new Set([...$("scanForm").querySelectorAll("input:checked")].map(b => b.value)), scope: $("scanScope").value, which: $("scanWhich").value};
    $("scanOcrNote").hidden = !scanChoice.kinds.has("ocr");
    return countScan();
  };
  $("scanForm").onchange = () => changed().catch(error => notice(error.message, error.technical));
  $("scanForm").onsubmit = event => event.preventDefault();
  digestOn("scanStart", async () => {
    if (!scanCounted || !await scanAgreed(scanCounted.texts)) return;
    drawScan(await api("/api/scan", "POST", scanWish()));
    loadProgress();
  });
  digestOn("scanPause", async () => drawScan(await api("/api/scan/pause", "POST", {})));
  digestOn("scanResume", async () => {
    const run = await api("/api/scan");
    // With the AI of the start, the owner has already agreed.
    if (run.origin && run.origin !== run.ai.origin && !await scanAgreed(run.left)) return;
    drawScan(await api("/api/scan/resume", "POST", {origin: run.ai.origin}));
    loadProgress();
  });
  digestOn("scanStop", async () => {
    if (!await ask(tr("Komplettscan beenden?"), tr("Was schon erledigt ist, bleibt. Die übrigen Dokumente bleiben unverändert."), tr("Beenden"))) return;
    drawScan(await api("/api/scan", "DELETE"));
    await countScan();
  });
  drawScan(r);
  await changed();
  scanLater();
}
$("fullscan").onclick = () => openScan().catch(error => notice(error.message, error.technical));
// The link in the settings of the AI leads here.
if (location.hash === "#komplettscan") {
  history.replaceState(null, "", location.pathname);
  window.addEventListener("load", () => $("fullscan").click());
}

// The service on the dashboard
function drawService(s) {
  const minutes = plural(Math.max(1, Math.round(s.rest / 60)), tr("Minute"), tr("Minuten"));
  const [state, text, note] = {
    off: () => ["off", tr("Ausgeschaltet"), tr("Er ergänzt von selbst, was bei Dokumenten fehlt.")],
    scan: () => ["off", tr("Wartet"), tr("Der Dienst wartet, bis dein Komplettscan beendet ist.")],
    agree: () => ["error", tr("Zustimmung fehlt"), tr("Die Online-KI wurde geändert. Stimme noch einmal zu, damit der Dienst sie verwendet.")],
    no_ai: () => ["error", tr("Keine KI eingeschaltet"), tr("Zusammenfassungen und Metadaten sind so nicht möglich.")],
    waiting: () => ["error", tr("Es gibt ein Problem"), said(s.waiting)],
    later: () => ["error", tr("Die KI lehnt Anfragen ab"), tr("Nächster Versuch in etwa {0}", minutes)],
    resting: () => ["ok", tr("Macht Pause"), s.rest < 45 ? tr("Geht gleich weiter") : tr("Weiter in etwa {0}", minutes)],
    working: () => ["running", tr("Arbeitet"), s.now ? tr("Gerade: D-{0} {1} · {2}", s.now.doc, s.now.title, steps[s.now.step]) : tr("Das nächste Dokument beginnt gleich.")],
    idle: () => ["ok", tr("Alles erledigt"), tr("Neue Lücken bemerkt er innerhalb einer Minute.")],
    looking: () => ["ok", tr("Eingeschaltet"), tr("Er sieht gleich nach, was zu tun ist.")],
  }[s.state]();
  const off = s.state === "off", bad = state === "error", bar = (label, done, total) => total ? gauge(label, done, total, decimal(done) + " / " + decimal(total)) : "";
  const bars = (s.running ? bar(tr("Lauf"), s.total - s.left, s.total) : "") + bar(tr("Gesamt"), s.done, s.documents);
  const model = !s.model ? tr("Keines") : s.place ? s.model + " · " + s.place : s.model;
  // Small tiles have room for the button or for the bars. Where something is wrong, the button matters more.
  const open = '<a class="button serviceOpen ' + (off ? "primary" : bad ? "" : bars ? "l" : "m") + '" data-keep="open" href="/portal#serviceView">' + (off ? tr("Einschalten") : tr("Einstellen")) + "</a>";
  fill("serviceBody", '<div class="tileParts"><div>' + tileState(state, text) + (note ? '<small class="serviceNote' + (s.running && !bad ? " short" : "") + '" title="' + esc(note) + '">' + esc(note) + "</small>" : "") +
    (bars && '<div class="serviceBars' + (bad ? " l" : "") + '">' + bars + "</div>") + open +
    '</div><div class="m">' + tileRow(tr("Erledigt in 24 Std."), decimal(s.day)) + tileRow(tr("In 30 Tagen"), decimal(s.month)) +
    tileRow(tr("Zuletzt"), s.last ? lastTime(s.last) : tr("Noch nie")) + tileRow(tr("Rechenzeit"), s.share + " %") + tileRow(tr("Modell"), model) + "</div></div>" +
    '<div class="l">' + tileRow(tr("Nicht geklappt"), decimal(s.failures)) +
    Object.keys(scanKinds).map(k => tileRow(scanKinds[k][0], s.kinds.includes(k) ? tr("Ja") : tr("Nein"))).join("") + "</div>");
}
