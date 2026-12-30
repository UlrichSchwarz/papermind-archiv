"use strict";
// Why documents wait in the inbox, and what Papermind files without asking.
function inboxSummary(c) {
  const open = c.inbox + c.problems.length;
  $("summary").innerHTML = (open ? '<span class="warn">' + open + " zur Prüfung</span>" : "Nichts zu prüfen") +
    " &nbsp;·&nbsp; " + plural(c.total, "Dokument", "Dokumente") + " im ganzen Archiv";
}

async function inboxWhy(c) {
  if (view !== "inbox") {
    $("inboxWhy").hidden = true;
    return;
  }
  const {reasons, ai, ai_recent, rules, strict} = await api("/api/inbox/reasons");
  if (view !== "inbox") return;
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
    if (strict) $("whyKind").onclick = () => { if (mayLeave()) location.href = "/portal#localAI"; };
    $("whyRules").onclick = () => { if (mayLeave()) openSettings("ruleConfig"); };
  };
  $("inboxWhy").hidden = false;
}
