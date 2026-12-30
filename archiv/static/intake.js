"use strict";
// Shortcuts for the whole inbox: read everything again, ask the AI again, or file it as it is.
$("repeatInbox").onclick = async e => {
  const button = e.currentTarget;
  if (!await mayLeave()) return;
  if (!await ask(tr("Erkennung für {0} im Eingang wiederholen?", plural(catalog.repeatable, tr("Dokument"), tr("Dokumente"))),
    tr("Papermind liest dabei nur den Text neu. Der Vorschlag der KI bleibt. Das hilft bei schlecht erkanntem Text, aber selten bei einem unklaren Dokumenttyp.") + "\n\n" +
    tr("Das kann mehrere Stunden dauern. Was du selbst eingetragen hast, bleibt erhalten."), tr("Wiederholen"))) return;
  button.disabled = true;
  try {
    const {count} = await api("/api/inbox/retry", "POST");
    editing = false;
    await refresh();
    notice(tr("{0} neu gelesen.", plural(count, tr("Dokument wird"), tr("Dokumente werden"))));
  } finally {
    button.disabled = false;
  }
};

async function askAgain(button, count, why = "") {
  const {model, place, origin} = catalog.ask;
  if (!await mayLeave()) return;
  if (!await ask(tr("{0} noch einmal von der KI „{1}“ einordnen lassen?", plural(count, tr("Dokument"), tr("Dokumente")), model),
    (place ? tr("Achtung: Die erkannten Texte verlassen dein Netzwerk und gehen an {0}. Das kann dort Geld kosten.", place) :
      tr("Die Texte bleiben in deinem Netzwerk.")) + "\n\n" +
    tr("Titel, Typ, Zusammenfassung und Tags der bisherigen KI werden ersetzt. Klare Fälle legt Papermind danach selbst ab. Dokumente, die du selbst bearbeitet hast, bleiben unverändert."),
    tr("KI fragen"))) return;
  button.disabled = true;
  try {
    const result = await api("/api/inbox/ask", "POST", {origin, cause: why});
    editing = false;
    await refresh();
    notice(tr("{0} auf die KI. Das läuft im Hintergrund weiter.", plural(result.count, tr("Dokument wartet"), tr("Dokumente warten"))));
  } finally {
    button.disabled = false;
  }
}
$("askInbox").onclick = e => askAgain(e.currentTarget, catalog.ask.count);

async function fileAll(why = "") {
  if (!await mayLeave()) return;
  editing = false;
  const {items, left} = await api("/api/inbox/ready?" + new URLSearchParams({cause: why}));
  if (!items.length) return notice(tr("Im Eingang ist gerade nichts, das sich ablegen lässt."));
  const noted = items.filter(item => item.noted).length, plain = items.length - noted;
  show(tr("Alle ohne Prüfung übernehmen"),
    "<p>" +
    tr("{0} Fehler darin fallen dann nicht mehr im Eingang auf. Jedes Dokument lässt sich später weiter bearbeiten.", plural(items.length, tr("Dokument wird mit den erkannten Angaben abgelegt."), tr("Dokumente werden mit den erkannten Angaben abgelegt."))) + "</p>" +
    (noted ? "<p>" + tr("{0} einen Hinweis, zum Beispiel wegen einer möglichen Dublette oder schlecht lesbarem Text.", plural(noted, tr("Dokument hat"), tr("Dokumente haben"))) + "</p>" : "") +
    (left ? '<p class="muted">' + tr("{0} im Eingang, weil es zurückgestellt, gesperrt, fehlerhaft oder noch in Arbeit ist.", plural(left, tr("weiteres Dokument bleibt"), tr("weitere Dokumente bleiben"))) + "</p>" : "") +
    (catalog.clients.length ? '<p class="muted">' + tr("Agenten, die alle Ablagen lesen dürfen, sehen die Dokumente danach auch.") + "</p>" : "") +
    '<div class="inline fileChoice"><button type="button" class="primary" data-file="all">' + (items.length === 1 ? tr("Ablegen") : tr("Alle {0} ablegen", items.length)) + "</button>" +
    (noted && plain ? '<button type="button" data-file="plain">' + tr("Nur {0} ohne Hinweis ablegen", plain) + "</button>" : "") + "</div>");
  const buttons = $("modalBody").querySelectorAll("[data-file]");
  for (const button of buttons) button.onclick = async () => {
    const chosen = items.filter(item => button.dataset.file === "all" || !item.noted);
    buttons.forEach(b => b.disabled = true);
    try {
      const {count} = await api("/api/inbox/file", "POST", {revisions: Object.fromEntries(chosen.map(item => [item.id, item.revision]))});
      modal.close();
      offset = 0;
      await refresh(0, 1);
      notice(tr("{0} abgelegt.", plural(count, tr("Dokument"), tr("Dokumente"))) +
        (count < chosen.length ? " " + tr("Der Rest wurde inzwischen geändert und bleibt im Eingang.") : ""));
    } finally {
      buttons.forEach(b => b.disabled = false);
    }
  };
}
$("fileInbox").onclick = () => fileAll();
