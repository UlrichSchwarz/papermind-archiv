"use strict";
// What Papermind does in the background, how far it is and what comes next.
const work = {
  read: {title: "Dokumente werden gelesen", short: "Liest Dokumente", later: n => plural(n, "Dokument", "Dokumente") + " lesen"},
  stains: {title: "Seiten ohne Text werden nachgeprüft", short: "Prüft Seiten nach", later: n => plural(n, "Dokument", "Dokumente") + " mit Seiten ohne Text nachprüfen"},
  twins: {title: "Dubletten werden gesucht", short: "Sucht Dubletten", later: n => plural(n, "Dokument", "Dokumente") + " auf Dubletten prüfen"},
  checks: {title: "Suchlauf durch das Archiv", short: "Suchlauf läuft", later: n => "Suchlauf durch " + plural(n, "Dokument", "Dokumente")},
};
const steps = {
  prepare: "Datei wird vorbereitet",
  text: "Text wird erkannt",
  pictures: "Vorschaubilder entstehen",
  blank: "KI prüft auf leere Seiten",
  stains: "Seiten ohne Text werden angesehen",
  compare: "Vergleich mit dem Archiv",
  check: "Seiten und Dateien werden geprüft",
  save: "Ergebnis wird gespeichert",
};
let progressTimer, progressRequest = 0, progressState = null;

function duration(seconds) {
  if (seconds < 90) return "gleich fertig";
  const minutes = Math.round(seconds / 60);
  if (minutes < 90) return "noch etwa " + minutes + " Min.";
  const hours = Math.round(minutes / 30) / 2;
  return "noch etwa " + hours.toLocaleString("de-DE") + " Std.";
}

function drawProgress() {
  const p = progressState, busy = !!p?.kind;
  $("progress").hidden = !busy || !["inbox", "dashboard"].includes(view);
  $("statusBar").hidden = !busy;
  $("status").closest(".status").classList.toggle("busy", busy);
  $("status").textContent = busy ? (p.paused && !p.current ? "Pausiert für Update" : work[p.kind].short) : "Papermind bereit";
  $("statusInfo").textContent = busy ? p.done + " von " + p.total + " fertig" : "Lokale Ablage";
  if (!busy) return;
  for (const bar of [$("statusBar"), $("progressBar")]) {
    bar.max = p.total;
    bar.value = p.done;
  }
  $("progressTitle").textContent = work[p.kind].title;
  $("progressCount").textContent = p.done + " von " + p.total + " fertig" +
    (p.remaining === null ? "" : " · " + duration(p.remaining));
  const c = p.current;
  $("progressNow").textContent = c
    ? "Gerade: D-" + c.doc + " " + c.title + " · " + steps[c.step] + (c.page ? ", Seite " + c.page + " von " + c.pages : "") +
      (c.seconds >= 10 ? " · seit " + (c.seconds < 120 ? c.seconds + " Sek." : Math.round(c.seconds / 60) + " Min.") : "")
    : p.paused ? "Pausiert für das Update. Danach geht es automatisch weiter." : "Das nächste Dokument beginnt gleich.";
  $("progressNow").title = $("progressNow").textContent;
  const later = Object.entries(p.later).map(([kind, n]) => work[kind].later(n));
  $("progressLater").textContent = later.length ? "Danach: " + later.join(", ") : "";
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
