"use strict";
// One plain explanation for each tile of the dashboard.
const tileInfo = {
  mix: [tr("Dokumenttypen"), tr("Die Leiste zeigt, woraus dein Archiv besteht. Je breiter ein Feld, desto mehr Dokumente dieses Typs hast du."), tr("Klicke auf ein Feld, um die Dokumente zu sehen. Seltene Typen stehen zusammen unter „Weitere“.")],
  todo: [tr("Aufgaben"), tr("Hier steht, was auf dich wartet."), tr("Klicke auf eine Aufgabe. Papermind bringt dich an die richtige Stelle. Gelb ist wichtiger als violett.")],
  security: [tr("Sicherheit"), tr("Papermind prüft, ob deine Dokumente unverändert sind."), tr("Grün heißt: alles in Ordnung. Grau heißt: Es gibt keine automatische Prüfung. Das ist kein Fehler.")],
  backup: [tr("Sicherungen"), tr("Eine Sicherung ist eine zweite Kopie deines Archivs auf einem anderen Gerät."), tr("Geht der Server kaputt, kannst du damit alles wiederherstellen.")],
  updates: [tr("Updates"), tr("Hier siehst du, welche Version läuft und ob es eine neue gibt."), tr("Mit dem Update-Knopf sichert Papermind vorher den alten Stand. Mit Docker sicherst und installierst du selbst, die Befehle stehen hier.")],
  twins: [tr("Dubletten"), tr("Papermind sucht im ganzen Archiv nach Dokumenten, die zweimal da sind."), tr("Verglichen werden Text, Zahlen und das Bild jeder Seite. Schon eine andere Ziffer reicht, dann ist es keine Dublette. Gelöscht wird nichts von selbst, du entscheidest.")],
  sent: [tr("Anfragen gesendet"), tr("Papermind fragt eine KI, zum Beispiel nach Titel, Absender und Zusammenfassung."), tr("Tokens sind kleine Textstücke, nach denen eine KI rechnet. Gezählt wird, was die unter Einstellungen → KI verbundene KI selbst meldet. Abgebrochene Anfragen fehlen, deshalb kann die Abrechnung eines Online-Anbieters etwas höher sein."), tr("Ein getrennt eingerichteter KI-Dienst zählt nicht mit.")],
  received: [tr("Anfragen erhalten"), tr("Agenten fragen Papermind, zum Beispiel ein Chatprogramm, das in deinem Archiv sucht."), tr("Agenten rechnen mit ihrer eigenen KI. Deren Modell und Tokens übermitteln sie nicht. Deshalb siehst du hier, welcher Agent wann und wie oft gefragt hat.")],
  checks: [tr("Suchläufe"), tr("Papermind durchsucht das Archiv nach Dubletten, fehlerhaften Dokumenten, verdrehten und leeren Seiten."), tr("Ein Suchlauf ändert nichts. Du siehst alle Funde und wählst aus, was korrigiert wird. Das Original bleibt immer, wie es ist.")],
  service: [tr("Hintergrunddienst"), tr("Der Hintergrunddienst hält vorhandene Dokumente von selbst aktuell. Er ergänzt Zusammenfassungen, Metadaten und Text, wo etwas fehlt."), tr("Die Rechenzeit stellst du mit „Einstellen“ ein. Bei weniger als 100 % macht der Dienst zwischen den Dokumenten Pausen."), tr("„Lauf“ zählt nur die Dokumente, bei denen zu Beginn des Laufs etwas fehlte. „Gesamt“ zählt alle Dokumente, bei denen der Dienst nichts mehr zu tun hat. Nach einer Änderung an den Aufgaben beginnt ein neuer Lauf, schon Erledigtes bleibt erledigt."), tr("Gezählt wird nur, was der Dienst selbst erledigt hat. Dein eigener Komplettscan zählt nicht mit.")],
  work: [tr("Arbeitslisten"), tr("Dokumente, bei denen noch etwas fehlt."), tr("Klicke auf eine Zeile, um sie zu sehen. Ein Dokument kann in mehreren Listen stehen.")],
  arrivals: [tr("Eingänge"), tr("So viele Dokumente kamen an jedem Tag dazu."), tr("Klicke auf einen Balken, um die Dokumente dieses Tages zu sehen.")],
  load: [tr("Auslastung"), tr("So stark ist der Server gerade beschäftigt."), tr("Kurze Spitzen sind normal, zum Beispiel beim Lesen neuer Scans. Der Speicherplatz sollte nie ganz voll sein.")],
  processing: [tr("Verarbeitung"), tr("Papermind liest den Text neuer Dokumente."), tr("Hier siehst du, wie viele noch in Arbeit sind und ob es Fehler gab.")],
  documents: [tr("Dokumente"), tr("Alle Dokumente im Archiv."), tr("Der Papierkorb zählt nicht mit. Darunter steht, wie viel Platz die Originale brauchen.")],
  filed: [tr("Abgelegt"), tr("Diese Dokumente sind fertig geprüft und einsortiert."), tr("Die übrigen warten im Eingang.")],
  summaries: [tr("Kurzfassungen"), tr("So viele Dokumente haben eine kurze Zusammenfassung."), tr("Sie kommt von der KI. Ohne KI bleibt die Zahl bei 0.")],
  tags: [tr("Verwendete Tags"), tr("Tags sind Stichwörter wie „Steuer“ oder „Auto“."), tr("Ein Dokument kann mehrere haben. Damit findest du es schneller.")],
  types: [tr("Häufigste Dokumenttypen"), tr("Welche Arten von Dokumenten du am meisten hast."), tr("Klicke auf einen Typ, um die Dokumente zu sehen.")],
  log: [tr("Ereignisprotokoll"), tr("Was zuletzt im Archiv passiert ist."), tr("Zum Beispiel ein neuer Import oder eine Änderung. Mit dem Filter siehst du nur bestimmte Einträge.")],
};
const infoButton = key => '<button type="button" class="infoButton" data-info="' + key + '" aria-label="' + tr("{0} erklären", esc(tileInfo[key][0])) + '" title="' + tr("Was ist das?") + '">i</button>';
document.addEventListener("click", event => {
  const button = event.target.closest?.("[data-info]");
  if (!button) return;
  const [title, ...text] = tileInfo[button.dataset.info];
  show(title, text.map(part => "<p>" + esc(part) + "</p>").join(""));
});
document.addEventListener("DOMContentLoaded", () => {
  for (const tile of document.querySelectorAll("#grid .tile")) tile.insertAdjacentHTML("beforeend", infoButton(tile.dataset.key));
});
