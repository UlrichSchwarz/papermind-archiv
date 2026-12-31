"use strict";
// The dates of a document and what has happened to it. Stays open while the owner moves on.
let docInfoOpen = false;
const infoStamp = new Intl.DateTimeFormat(locale, {dateStyle: "medium", timeStyle: "short"});
// Some files name only a day, others a time without a zone. That one is shown as it stands there.
function stampText(value) {
  if (/^\d{4}-\d\d-\d\d$/.test(value)) return showDay(value);
  const at = new Date(value);
  return Number.isFinite(at.getTime()) ? infoStamp.format(at) : value;
}
const stampDay = value => value ? new Date(value).toLocaleDateString(locale) : "";
const infoFields = {
  ...names, summary: tr("Zusammenfassung"), description: tr("Bildbeschreibung"), state: tr("Status"),
};
function docDates(t) {
  const row = (label, value, hint = "") => value
    ? "<div><dt>" + label + (hint ? "<small>" + hint + "</small>" : "") + "</dt><dd>" + esc(value) + "</dd></div>" : "";
  // A program often writes both dates within the same second.
  const altered = t.altered && t.altered.slice(0, 16) !== t.made.slice(0, 16);
  return "<dl>" +
    row(tr("Dokumentdatum"), t.day ? fmt(t.day) : tr("Nicht erkannt"), tr("steht im Text")) +
    row(tr("Original erstellt"), t.made ? stampText(t.made) : t.read ? tr("Steht nicht in der Datei") : tr("Wird noch gelesen"), tr("laut Originaldatei")) +
    (altered ? row(tr("Original geändert"), stampText(t.altered), tr("laut Originaldatei")) : "") +
    row(tr("Dateidatum"), t.modified ? stampText(t.modified) : tr("Beim Import nicht gespeichert"), tr("zuletzt geändert, vor dem Import")) +
    (t.paperless ? row(tr("In Paperless aufgenommen"), stampText(t.paperless)) : "") +
    row(tr("Importiert"), stampText(t.imported) + (t.way ? " · " + said(t.way) : "")) +
    row(tr("Zuletzt geändert"), t.changed ? stampText(t.changed) + " · " + (t.by_owner ? tr("von Hand") : tr("von Papermind")) : tr("Seit dem Import nicht")) + "</dl>";
}
function docInfo(d) {
  const t = d.dates;
  return '<details id="docInfo" class="docInfo"' + (docInfoOpen ? " open" : "") + "><summary>" + tr("Daten und Verlauf") + "<small>" +
    esc(tr("Importiert am {0}", stampDay(t.imported)) + (t.changed ? " · " + tr("geändert am {0}", stampDay(t.changed)) : "")) +
    "</small></summary>" + docDates(t) + "<h3>" + tr("Verlauf") + '</h3><div id="docEvents" role="status"></div></details>';
}
function changeText({field, old, new: now}) {
  const name = infoFields[field] || field;
  if (old === undefined) return name + ": " + tr("geändert");
  const value = v => !v ? "–" : field === "day" || field === "due" ? fmt(v) : field === "state" ? said(v) : v;
  return name + ": " + value(old) + " → " + value(now);
}
// Too short for said(), which leaves such words alone because they could be part of a name.
function detailText(text) {
  const version = /^Fassung (\d+)$/.exec(text);
  return version ? tr("Fassung {0}", version[1]) : said(text);
}
async function loadEvents(id, list) {
  if (list.childElementCount) return;
  list.textContent = tr("Verlauf wird geladen …");
  let found;
  try {
    found = await api("/api/documents/" + id + "/history");
  } catch (error) {
    list.textContent = error.message;
    return;
  }
  list.innerHTML = found.agents.map(a => "<p>" + tr("Agent {0}: {1}-mal gelesen, zuletzt {2}", esc(a.name), decimal(a.count), esc(stampText(a.at))) + "</p>").join("") +
    "<ol>" + found.events.map(e => "<li><small>" + esc(stampText(e.at)) + " · " + (e.owner ? tr("von Hand") : "Papermind") + "</small><strong>" +
      esc(said(e.action)) + "</strong>" + (e.detail ? "<span>" + esc(detailText(e.detail)) + "</span>" : "") +
      e.changes.map(c => "<span>" + esc(changeText(c)) + "</span>").join("") + "</li>").join("") + "</ol>" +
    (found.more ? "<p>" + tr("Ältere Einträge sind gespeichert, werden hier aber nicht gezeigt.") + "</p>" : "");
}
function bindDocInfo(id) {
  const box = $("docInfo"), load = () => loadEvents(id, $("docEvents"));
  box.ontoggle = () => {
    docInfoOpen = box.open;
    if (box.open) load();
  };
  if (box.open) load();
}
