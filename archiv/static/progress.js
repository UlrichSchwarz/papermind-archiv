"use strict";
// What Papermind does in the background, how far it is and what comes next.
const work = {
  read: {title: tr("Dokumente werden gelesen"), short: tr("Liest Dokumente"), later: n => tr("{0} lesen", plural(n, tr("Dokument"), tr("Dokumente")))},
  stains: {title: tr("Seiten ohne Text werden nachgeprüft"), short: tr("Prüft Seiten nach"), later: n => tr("{0} mit Seiten ohne Text nachprüfen", plural(n, tr("Dokument"), tr("Dokumente")))},
  twins: {title: tr("Dubletten werden gesucht"), short: tr("Sucht Dubletten"), later: n => tr("{0} auf Dubletten prüfen", plural(n, tr("Dokument"), tr("Dokumente")))},
  checks: {title: tr("Suchlauf durch das Archiv"), short: tr("Suchlauf läuft"), later: n => tr("Suchlauf durch {0}", plural(n, tr("Dokument"), tr("Dokumente")))},
  scan: {title: tr("Komplettscan"), short: tr("Komplettscan läuft"), later: n => tr("Komplettscan durch {0}", plural(n, tr("Dokument"), tr("Dokumente")))},
  service: {title: tr("Hintergrunddienst"), short: tr("Hintergrunddienst"), later: () => ""},
};
const steps = {
  prepare: tr("Datei wird vorbereitet"),
  text: tr("Text wird erkannt"),
  pictures: tr("Vorschaubilder entstehen"),
  blank: tr("KI prüft auf leere Seiten"),
  stains: tr("Seiten ohne Text werden angesehen"),
  compare: tr("Vergleich mit dem Archiv"),
  check: tr("Seiten und Dateien werden geprüft"),
  ocr: tr("Text wird erkannt"),
  metadata: tr("KI liest die Metadaten"),
  summary: tr("KI schreibt die Zusammenfassung"),
  save: tr("Ergebnis wird gespeichert"),
};
let progressTimer, progressRequest = 0, progressState = null;

function duration(seconds) {
  if (seconds < 90) return tr("gleich fertig");
  const minutes = Math.round(seconds / 60);
  if (minutes < 90) return tr("noch etwa {0} Min.", minutes);
  const hours = Math.round(minutes / 30) / 2;
  return tr("noch etwa {0} Std.", hours.toLocaleString(locale));
}

function drawProgress() {
  const p = progressState, busy = !!p?.kind;
  $("progress").hidden = !busy || p.kind === "service" || !["inbox", "dashboard"].includes(view);
  $("statusBar").hidden = !busy;
  $("status").closest(".status").classList.toggle("busy", busy);
  $("status").textContent = busy ? (p.paused && !p.current ? tr("Pausiert für Update") : work[p.kind].short) : tr("Papermind bereit");
  $("statusInfo").textContent = busy ? tr("{0} von {1} fertig", p.done, p.total) : tr("Lokale Ablage");
  if (!busy) return;
  for (const bar of [$("statusBar"), $("progressBar")]) {
    bar.max = p.total;
    bar.value = p.done;
  }
  $("progressTitle").textContent = work[p.kind].title;
  $("progressCount").textContent = tr("{0} von {1} fertig", p.done, p.total) +
    (p.remaining === null ? "" : " · " + duration(p.remaining));
  const c = p.current;
  $("progressNow").textContent = c
    ? tr("Gerade: D-{0} {1} · {2}{3}", c.doc, c.title, steps[c.step], c.page ? tr(", Seite {0} von {1}", c.page, c.pages) : "") +
      (c.seconds >= 10 ? " · " + tr("seit {0}", c.seconds < 120 ? tr("{0} Sek.", c.seconds) : tr("{0} Min.", Math.round(c.seconds / 60))) : "")
    : p.paused ? tr("Pausiert für das Update. Danach geht es automatisch weiter.") : tr("Das nächste Dokument beginnt gleich.");
  $("progressNow").title = $("progressNow").textContent;
  const later = Object.entries(p.later).map(([kind, n]) => work[kind].later(n));
  $("progressLater").textContent = later.length ? tr("Danach: {0}", later.join(", ")) : "";
}

async function loadProgress() {
  clearTimeout(progressTimer);
  const n = ++progressRequest;
  try {
    if (!document.hidden) {
      const state = await api("/api/progress");
      if (n !== progressRequest) return;
      progressState = state;
      drawProgress();
    }
  } catch {
    // The next attempt follows. Until then, an old state must not look like current work.
    if (n !== progressRequest) return;
    progressState = null;
    drawProgress();
  }
  progressTimer = setTimeout(loadProgress, progressState?.kind ? 2000 : 10000);
}

// Lists and dashboard know first that new work has arrived.
function showProgress(busy) {
  drawProgress();
  if (!progressTimer || (busy && !progressState?.kind)) loadProgress();
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && progressTimer) loadProgress(); });
