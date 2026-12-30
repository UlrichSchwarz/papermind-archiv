"use strict";
// Why documents wait in the inbox, and what Papermind files without asking.
function inboxSummary(c) {
  const open = c.inbox + c.problems.length;
  $("summary").innerHTML = (open ? '<span class="warn">' + open + " zur Prüfung</span>" : "Nichts zu prüfen") +
    " &nbsp;·&nbsp; " + plural(c.total, "Dokument", "Dokumente") + " im ganzen Archiv";
}

// The inbox by cause: a short name, what to do, and the button that corrects all of them.
const readAgain = async why => {
  const {count} = await api("/api/inbox/retry?" + new URLSearchParams({cause: why}), "POST");
  editing = false;
  await refresh();
  notice(plural(count, "Dokument wird", "Dokumente werden") + " neu gelesen.");
};
const causeTexts = {
  failed: ["Fehler beim Lesen", "Papermind konnte diese Dokumente nicht vollständig verarbeiten.", "Erneut lesen", () => readAgain("failed")],
  unread: ["Seite ohne lesbaren Text", "Oft ist es eine leere Rückseite, ein Foto oder Handschrift. Leere Seiten kannst du weglassen.", "Leere Seiten suchen", () => findErrors("blank")],
  conflict: ["Widersprüchliche Angaben", "Im Text stehen mehrere mögliche Werte. Öffne ein Dokument, vergleiche die Fundstellen und bestätige den richtigen Wert."],
  turned: ["Seite vermutlich gedreht", "Papermind sucht die richtige Lage. Du wählst aus, was gedreht wird. Danach liest es den Text neu.", "Verdrehte Seiten suchen", () => findErrors("turned")],
  several: ["Mehrere Dokumente im Scan", "Teile die Scans auf. Gehören die Blätter doch zusammen, bestätige die Ablage.", "Blätter zuordnen", () => openSheets()],
  doubt: ["Vorschlag passt nicht sicher", "Titel, Zusammenfassung oder Tags sind im Text nicht ausreichend belegt. Prüfe sie oder hole einen neuen Vorschlag.", "KI noch einmal fragen", askCause],
  long: ["Zu lang für die KI", "Die KI hat nur einen Teil gelesen. Prüfe, ob Titel und Typ auch zu den übrigen Seiten passen."],
  kind: ["Dokumenttyp unklar", "Der Typ steht nicht eindeutig im Text. Prüfe ihn oder erlaube die Ablage mit dem Tag „Typ ungeprüft“.", "Einstellung öffnen", () => { location.href = "/portal#localAI"; }],
  late: ["Lesen dauerte zu lange", "Auf mindestens einer Seite fehlt der Text, weil das Zeitlimit erreicht war.", "Erneut lesen", () => readAgain("late")],
  twins: ["Vielleicht doppelt", "Ein sehr ähnliches Dokument ist schon da.", "Vergleichen", () => openTwins()],
  number: ["Rechnungsnummer schon da", "Ein anderes Dokument dieses Absenders hat dieselbe Nummer. Es kann eine korrigierte Rechnung sein."],
  held: ["Zurückgestellt", "Diese Dokumente hast du selbst zurückgestellt."],
  other: ["Noch nicht bestätigt", "Hier gibt es keinen besonderen Hinweis. Prüfe die Angaben und bestätige die Ablage."],
};
function askCause(button, count) { return askAgain(button, count, "doubt"); }
async function chooseCause(key) {
  if (!await mayLeave()) return;
  editing = false;
  cause = key;
  offset = 0;
  await refresh();
}
function drawCauses({causes, busy, strict}) {
  const box = $("causes"), help = $("causeHelp"), now = causes.find(item => item.key === cause);
  const html = causes.map(({key, count}) => '<button type="button" data-cause="' + key + '" aria-pressed="' + (key === cause) + '">' +
    esc(causeTexts[key][0]) + " <b>" + count + "</b></button>").join("") +
    (busy ? "<small>" + plural(busy, "Dokument wird", "Dokumente werden") + " noch bearbeitet und danach zugeordnet.</small>" : "");
  // Unchanged buttons stay, so that they keep the focus.
  if (box.dataset.shown !== html) {
    const focus = box.contains(document.activeElement) && document.activeElement.dataset.cause;
    box.innerHTML = box.dataset.shown = html;
    for (const button of box.querySelectorAll("button"))
      button.onclick = () => chooseCause(button.dataset.cause === cause ? "" : button.dataset.cause);
    if (focus) box.querySelector('[data-cause="' + focus + '"]')?.focus();
  }
  box.hidden = !causes.length;
  $("whyText").hidden = !!causes.length;
  $("whyOpen").textContent = causes.length ? "Warum?" : "Warum liegen diese Dokumente hier?";
  // The buttons for the whole inbox would be mistaken for those of the chosen cause.
  $("inboxTools").hidden = !!now;
  help.hidden = !now;
  if (!now) return;
  const [, text, label, act] = causeTexts[cause];
  const offered = label && !(cause === "kind" && !strict) && !(cause === "doubt" && !catalog.ask.ready);
  help.innerHTML = "<p>" + esc(text) + '</p><div class="inline">' + (offered ? '<button type="button" class="primary" id="causeAct">' + esc(label) + "</button>" : "") +
    (["failed", "held", "late"].includes(cause) ? "" : '<button type="button" id="causeFile">Ohne Prüfung ablegen</button>') +
    '<button type="button" class="link" id="causeAll">Alle Gründe zeigen</button></div>';
  if (offered) $("causeAct").onclick = async event => {
    const button = event.currentTarget;
    if (!await mayLeave()) return;
    button.disabled = true;
    try { await act(button, now.count); } catch (error) { notice(error.message, error.technical); }
    button.disabled = false;
  };
  if ($("causeFile")) $("causeFile").onclick = () => fileAll(cause).catch(error => notice(error.message, error.technical));
  $("causeAll").onclick = () => chooseCause("");
}

async function inboxWhy(c) {
  if (view !== "inbox") {
    $("inboxWhy").hidden = true;
    cause = "";
    $("inboxTools").hidden = false;
    return;
  }
  const found = await api("/api/inbox/reasons"), {reasons, ai, ai_recent, rules, strict} = found;
  if (view !== "inbox") return;
  // The last one of its kind is done.
  if (cause && !found.causes.some(item => item.key === cause)) {
    cause = "";
    offset = 0;
    load();
  }
  drawCauses(found);
  if (c.problems.length) reasons.push({
    title: "Scan nicht übernommen", count: c.problems.length,
    why: "Papermind konnte die Datei nicht ins Archiv holen.", step: "Der Grund steht im Kasten darunter.",
  });
  $("whyText").textContent = ai || rules
    ? "Hier liegt nur, was noch nicht abgelegt ist. Was Papermind sicher einordnen kann, legt es selbst ab. Den Rest prüfst du kurz und bestätigst ihn."
    : "Hier liegt alles, was noch nicht abgelegt ist. Jedes neue Dokument wartet, bis du es kurz geprüft und bestätigt hast.";
  $("whyOpen").onclick = () => {
    show("Warum liegen diese Dokumente hier?", '<div class="whyDetails">' +
    (reasons.length
      ? "<h3>Gründe im Moment</h3><ul>" + reasons.map(r => '<li><strong class="whyCount">' + r.count + "</strong><div><strong>" +
        esc(r.title) + "</strong><small>" + esc(r.why + " " + r.step) + "</small></div></li>").join("") + "</ul>" +
        '<p class="muted">Hat ein Dokument mehrere Gründe, zählt der erste.</p>'
      : "<p>Im Moment wartet nichts.</p>") +
    (strict ? '<div class="rulePreview"><p>Bei ' + plural(strict, "Dokument", "Dokumenten") + " steht der Typ nicht eindeutig im Text. " +
      "Du kannst erlauben, dass Papermind solche Dokumente trotzdem ablegt, wenn alles andere passt. Sie bekommen das Tag „Typ ungeprüft“.</p>" +
      '<button type="button" id="whyKind">Einstellung öffnen</button></div>' : "") +
    "<h3>Was Papermind selbst ablegt</h3>" +
    "<p><strong>KI:</strong> " + (ai
      ? "Sie legt ein Dokument ab, wenn ihr Vorschlag zum erkannten Text passt und es keine Warnung gibt. In den letzten 30 Tagen waren das " +
        plural(ai_recent, "Dokument", "Dokumente") + "."
      : "Sie hat hier noch nichts abgelegt. Du verbindest sie in den Einstellungen unter „KI“.") + "</p>" +
    "<p><strong>Ablageregeln:</strong> " + (rules
      ? plural(rules, "Regel legt", "Regeln legen") + " ohne Rückfrage ab"
      : "Bisher legt keine Regel ohne Rückfrage ab. Das geht") +
    ", wenn Absender, Typ und Datum erkannt sind und es keine Warnung gibt.</p>" +
    '<button type="button" id="whyRules">Ablageregeln öffnen</button></div>');
    if (strict) $("whyKind").onclick = async () => { if (await mayLeave()) location.href = "/portal#localAI"; };
    $("whyRules").onclick = async () => { if (await mayLeave()) openSettings("ruleConfig"); };
  };
  $("inboxWhy").hidden = false;
}
