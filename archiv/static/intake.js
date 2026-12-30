"use strict";
// Shortcuts for the whole inbox: read everything again, ask the AI again, or file it as it is.
$("repeatInbox").onclick = async e => {
  const button = e.currentTarget;
  if (!await mayLeave()) return;
  if (!await ask("Erkennung für " + plural(catalog.repeatable, "Dokument", "Dokumente") +
    " im Eingang wiederholen?", "Papermind liest dabei nur den Text neu. Der Vorschlag der KI bleibt. " +
    "Das hilft bei schlecht erkanntem Text, aber selten bei einem unklaren Dokumenttyp.\n\n" +
    "Das kann mehrere Stunden dauern. Was du selbst eingetragen hast, bleibt erhalten.", "Wiederholen")) return;
  button.disabled = true;
  try {
    const {count} = await api("/api/inbox/retry", "POST");
    editing = false;
    await refresh();
    notice(plural(count, "Dokument wird", "Dokumente werden") + " neu gelesen.");
  } finally {
    button.disabled = false;
  }
};

async function askAgain(button, count, why = "") {
  const {model, place, origin} = catalog.ask;
  if (!await mayLeave()) return;
  if (!await ask(plural(count, "Dokument", "Dokumente") + " noch einmal von der KI „" + model + "“ einordnen lassen?",
    (place ? "Achtung: Die erkannten Texte verlassen dein Netzwerk und gehen an " + place + ". Das kann dort Geld kosten.\n\n" :
      "Die Texte bleiben in deinem Netzwerk.\n\n") +
    "Titel, Typ, Zusammenfassung und Tags der bisherigen KI werden ersetzt. Klare Fälle legt Papermind danach selbst ab. " +
    "Dokumente, die du selbst bearbeitet hast, bleiben unverändert.", "KI fragen")) return;
  button.disabled = true;
  try {
    const result = await api("/api/inbox/ask", "POST", {origin, cause: why});
    editing = false;
    await refresh();
    notice(plural(result.count, "Dokument wartet", "Dokumente warten") + " auf die KI. Das läuft im Hintergrund weiter.");
  } finally {
    button.disabled = false;
  }
}
$("askInbox").onclick = e => askAgain(e.currentTarget, catalog.ask.count);

async function fileAll(why = "") {
  if (!await mayLeave()) return;
  editing = false;
  const {items, left} = await api("/api/inbox/ready?" + new URLSearchParams({cause: why}));
  if (!items.length) return notice("Im Eingang ist gerade nichts, das sich ablegen lässt.");
  const noted = items.filter(item => item.noted).length, plain = items.length - noted;
  show("Alle ohne Prüfung übernehmen",
    "<p>" + plural(items.length, "Dokument wird mit den erkannten Angaben abgelegt.", "Dokumente werden mit den erkannten Angaben abgelegt.") +
    " Fehler darin fallen dann nicht mehr im Eingang auf. Jedes Dokument lässt sich später weiter bearbeiten.</p>" +
    (noted ? "<p>" + plural(noted, "Dokument hat", "Dokumente haben") + " einen Hinweis, zum Beispiel wegen einer möglichen Dublette oder schlecht lesbarem Text.</p>" : "") +
    (left ? '<p class="muted">' + plural(left, "weiteres Dokument bleibt", "weitere Dokumente bleiben") + " im Eingang, weil es zurückgestellt, gesperrt, fehlerhaft oder noch in Arbeit ist.</p>" : "") +
    (catalog.clients.length ? '<p class="muted">Agenten, die alle Ablagen lesen dürfen, sehen die Dokumente danach auch.</p>' : "") +
    '<div class="inline fileChoice"><button type="button" class="primary" data-file="all">' + (items.length === 1 ? "Ablegen" : "Alle " + items.length + " ablegen") + "</button>" +
    (noted && plain ? '<button type="button" data-file="plain">Nur ' + plain + " ohne Hinweis ablegen</button>" : "") + "</div>");
  const buttons = $("modalBody").querySelectorAll("[data-file]");
  for (const button of buttons) button.onclick = async () => {
    const chosen = items.filter(item => button.dataset.file === "all" || !item.noted);
    buttons.forEach(b => b.disabled = true);
    try {
      const {count} = await api("/api/inbox/file", "POST", {revisions: Object.fromEntries(chosen.map(item => [item.id, item.revision]))});
      modal.close();
      offset = 0;
      await refresh(0, 1);
      notice(plural(count, "Dokument", "Dokumente") + " abgelegt." +
        (count < chosen.length ? " Der Rest wurde inzwischen geändert und bleibt im Eingang." : ""));
    } finally {
      buttons.forEach(b => b.disabled = false);
    }
  };
}
$("fileInbox").onclick = () => fileAll();
