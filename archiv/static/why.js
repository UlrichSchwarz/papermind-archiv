"use strict";
// Why documents wait in the inbox, and what Papermind files without asking.
function inboxSummary(c) {
  const open = c.inbox + c.problems.length;
  $("summary").innerHTML = tr("{0} &nbsp;·&nbsp; {1} im ganzen Archiv", open ? '<span class="warn">' + tr("{0} zur Prüfung", open) + "</span>" : tr("Nichts zu prüfen"), plural(c.total, tr("Dokument"), tr("Dokumente")));
}

// The inbox by cause: a short name, what to do, and the button that corrects all of them.
const readAgain = async why => {
  const {count} = await api("/api/inbox/retry?" + new URLSearchParams({cause: why}), "POST");
  editing = false;
  await refresh();
  notice(tr("{0} neu gelesen.", plural(count, tr("Dokument wird"), tr("Dokumente werden"))));
};
const causeTexts = {
  failed: [tr("Fehler beim Lesen"), tr("Papermind konnte diese Dokumente nicht vollständig verarbeiten."), tr("Erneut lesen"), () => readAgain("failed")],
  unread: [tr("Seite ohne lesbaren Text"), tr("Oft ist es eine leere Rückseite, ein Foto oder Handschrift. Leere Seiten kannst du weglassen."), tr("Leere Seiten suchen"), () => findErrors("blank")],
  conflict: [tr("Widersprüchliche Angaben"), tr("Im Text stehen mehrere mögliche Werte. Öffne ein Dokument, vergleiche die Fundstellen und bestätige den richtigen Wert.")],
  turned: [tr("Seite vermutlich gedreht"), tr("Papermind sucht die richtige Lage. Du wählst aus, was gedreht wird. Danach liest es den Text neu."), tr("Verdrehte Seiten suchen"), () => findErrors("turned")],
  several: [tr("Mehrere Dokumente im Scan"), tr("Teile die Scans auf. Gehören die Blätter doch zusammen, bestätige die Ablage."), tr("Blätter zuordnen"), () => openSheets()],
  doubt: [tr("Vorschlag passt nicht sicher"), tr("Titel, Zusammenfassung oder Tags sind im Text nicht ausreichend belegt. Prüfe sie oder hole einen neuen Vorschlag."), tr("KI noch einmal fragen"), askCause],
  long: [tr("Zu lang für die KI"), tr("Die KI hat nur einen Teil gelesen. Prüfe, ob Titel und Typ auch zu den übrigen Seiten passen.")],
  kind: [tr("Dokumenttyp unklar"), tr("Der Typ steht nicht eindeutig im Text. Prüfe ihn oder erlaube die Ablage mit dem Tag „Typ ungeprüft“."), tr("Einstellung öffnen"), () => { location.href = "/portal#localAI"; }],
  late: [tr("Lesen dauerte zu lange"), tr("Auf mindestens einer Seite fehlt der Text, weil das Zeitlimit erreicht war."), tr("Erneut lesen"), () => readAgain("late")],
  twins: [tr("Vielleicht doppelt"), tr("Ein sehr ähnliches Dokument ist schon da."), tr("Vergleichen"), () => openTwins()],
  number: [tr("Rechnungsnummer schon da"), tr("Ein anderes Dokument dieses Absenders hat dieselbe Nummer. Es kann eine korrigierte Rechnung sein.")],
  held: [tr("Zurückgestellt"), tr("Diese Dokumente hast du selbst zurückgestellt.")],
  other: [tr("Noch nicht bestätigt"), tr("Hier gibt es keinen besonderen Hinweis. Prüfe die Angaben und bestätige die Ablage.")],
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
    (busy ? "<small>" + tr("{0} noch bearbeitet und danach zugeordnet.", plural(busy, tr("Dokument wird"), tr("Dokumente werden"))) + "</small>" : "");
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
  $("whyOpen").textContent = causes.length ? tr("Warum?") : tr("Warum liegen diese Dokumente hier?");
  // The buttons for the whole inbox would be mistaken for those of the chosen cause.
  $("inboxTools").hidden = !!now;
  help.hidden = !now;
  if (!now) return;
  const [, text, label, act] = causeTexts[cause];
  const offered = label && !(cause === "kind" && !strict) && !(cause === "doubt" && !catalog.ask.ready);
  help.innerHTML = "<p>" + esc(text) + '</p><div class="inline">' + (offered ? '<button type="button" class="primary" id="causeAct">' + esc(label) + "</button>" : "") +
    (["failed", "held", "late"].includes(cause) ? "" : '<button type="button" id="causeFile">' + tr("Ohne Prüfung ablegen") + "</button>") +
    '<button type="button" class="link" id="causeAll">' + tr("Alle Gründe zeigen") + "</button></div>";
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
    title: tr("Scan nicht übernommen"), count: c.problems.length,
    why: tr("Papermind konnte die Datei nicht ins Archiv holen."), step: tr("Der Grund steht im Kasten darunter."),
  });
  $("whyText").textContent = ai || rules
    ? tr("Hier liegt nur, was noch nicht abgelegt ist. Was Papermind sicher einordnen kann, legt es selbst ab. Den Rest prüfst du kurz und bestätigst ihn.")
    : tr("Hier liegt alles, was noch nicht abgelegt ist. Jedes neue Dokument wartet, bis du es kurz geprüft und bestätigt hast.");
  $("whyOpen").onclick = () => {
    show(tr("Warum liegen diese Dokumente hier?"), '<div class="whyDetails">' +
    (reasons.length
      ? "<h3>" + tr("Gründe im Moment") + "</h3><ul>" + reasons.map(r => '<li><strong class="whyCount">' + r.count + "</strong><div><strong>" +
        esc(said(r.title)) + "</strong><small>" + esc(said(r.why) + " " + said(r.step)) + "</small></div></li>").join("") + "</ul>" +
        '<p class="muted">' + tr("Hat ein Dokument mehrere Gründe, zählt der erste.") + "</p>"
      : "<p>" + tr("Im Moment wartet nichts.") + "</p>") +
    (strict ? '<div class="rulePreview"><p>' +
      tr("Bei {0} steht der Typ nicht eindeutig im Text. Du kannst erlauben, dass Papermind solche Dokumente trotzdem ablegt, wenn alles andere passt. Sie bekommen das Tag „Typ ungeprüft“.", plural(strict, tr("Dokument"), tr("Dokumenten"))) + "</p>" +
      '<button type="button" id="whyKind">' + tr("Einstellung öffnen") + "</button></div>" : "") +
    "<h3>" + tr("Was Papermind selbst ablegt") + "</h3>" +
    "<p><strong>" + tr("KI:") + "</strong> " + (ai
      ? tr("Sie legt ein Dokument ab, wenn ihr Vorschlag zum erkannten Text passt und es keine Warnung gibt. In den letzten 30 Tagen waren das {0}.", plural(ai_recent, tr("Dokument"), tr("Dokumente")))
      : tr("Sie hat hier noch nichts abgelegt. Du verbindest sie in den Einstellungen unter „KI“.")) + "</p>" +
    "<p><strong>" + tr("Ablageregeln:") + "</strong>" +
    " " + tr("{0}, wenn Absender, Typ und Datum erkannt sind und es keine Warnung gibt.", rules
      ? tr("{0} ohne Rückfrage ab", plural(rules, tr("Regel legt"), tr("Regeln legen")))
      : tr("Bisher legt keine Regel ohne Rückfrage ab. Das geht")) + "</p>" +
    '<button type="button" id="whyRules">' + tr("Ablageregeln öffnen") + "</button></div>");
    if (strict) $("whyKind").onclick = async () => { if (await mayLeave()) location.href = "/portal#localAI"; };
    $("whyRules").onclick = async () => { if (await mayLeave()) openSettings("ruleConfig"); };
  };
  $("inboxWhy").hidden = false;
}
