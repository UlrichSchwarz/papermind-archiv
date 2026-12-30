"use strict";
// One plain explanation for each tile of the dashboard.
const tileInfo = {
  mix: ["Dokumenttypen", "Die Leiste zeigt, woraus dein Archiv besteht. Je breiter ein Feld, desto mehr Dokumente dieses Typs hast du.", "Klicke auf ein Feld, um die Dokumente zu sehen. Seltene Typen stehen zusammen unter „Weitere“."],
  todo: ["Aufgaben", "Hier steht, was auf dich wartet.", "Klicke auf eine Aufgabe. Papermind bringt dich an die richtige Stelle. Gelb ist wichtiger als violett."],
  security: ["Sicherheit", "Papermind prüft, ob deine Dokumente unverändert sind.", "Grün heißt: alles in Ordnung. Grau heißt: Es gibt keine automatische Prüfung. Das ist kein Fehler."],
  backup: ["Sicherungen", "Eine Sicherung ist eine zweite Kopie deines Archivs auf einem anderen Gerät.", "Geht der Server kaputt, kannst du damit alles wiederherstellen."],
  updates: ["Updates", "Hier siehst du, welche Version läuft und ob es eine neue gibt.", "Mit dem Update-Knopf sichert Papermind vorher den alten Stand. Mit Docker sicherst und installierst du selbst, die Befehle stehen hier."],
  twins: ["Dubletten", "Papermind sucht im ganzen Archiv nach Dokumenten, die zweimal da sind.", "Verglichen werden Text, Zahlen und das Bild jeder Seite. Schon eine andere Ziffer reicht, dann ist es keine Dublette. Gelöscht wird nichts von selbst, du entscheidest."],
  sent: ["Anfragen gesendet", "Papermind fragt eine KI, zum Beispiel nach Titel, Absender und Zusammenfassung.", "Tokens sind kleine Textstücke, nach denen eine KI rechnet. Gezählt wird, was die unter Einstellungen → KI verbundene KI selbst meldet. Abgebrochene Anfragen fehlen, deshalb kann die Abrechnung eines Online-Anbieters etwas höher sein.", "Ein getrennt eingerichteter KI-Dienst zählt nicht mit."],
  received: ["Anfragen erhalten", "Agenten fragen Papermind, zum Beispiel ein Chatprogramm, das in deinem Archiv sucht.", "Agenten rechnen mit ihrer eigenen KI. Deren Modell und Tokens übermitteln sie nicht. Deshalb siehst du hier, welcher Agent wann und wie oft gefragt hat."],
  checks: ["Suchläufe", "Papermind durchsucht das Archiv nach Dubletten, fehlerhaften Dokumenten, verdrehten und leeren Seiten.", "Ein Suchlauf ändert nichts. Du siehst alle Funde und wählst aus, was korrigiert wird. Das Original bleibt immer, wie es ist."],
  work: ["Arbeitslisten", "Dokumente, bei denen noch etwas fehlt.", "Klicke auf eine Zeile, um sie zu sehen. Ein Dokument kann in mehreren Listen stehen."],
  arrivals: ["Eingänge", "So viele Dokumente kamen an jedem Tag dazu.", "Klicke auf einen Balken, um die Dokumente dieses Tages zu sehen."],
  load: ["Auslastung", "So stark ist der Server gerade beschäftigt.", "Kurze Spitzen sind normal, zum Beispiel beim Lesen neuer Scans. Der Speicherplatz sollte nie ganz voll sein."],
  processing: ["Verarbeitung", "Papermind liest den Text neuer Dokumente.", "Hier siehst du, wie viele noch in Arbeit sind und ob es Fehler gab."],
  documents: ["Dokumente", "Alle Dokumente im Archiv.", "Der Papierkorb zählt nicht mit. Darunter steht, wie viel Platz die Originale brauchen."],
  filed: ["Abgelegt", "Diese Dokumente sind fertig geprüft und einsortiert.", "Die übrigen warten im Eingang."],
  summaries: ["Kurzfassungen", "So viele Dokumente haben eine kurze Zusammenfassung.", "Sie kommt von der KI. Ohne KI bleibt die Zahl bei 0."],
  tags: ["Verwendete Tags", "Tags sind Stichwörter wie „Steuer“ oder „Auto“.", "Ein Dokument kann mehrere haben. Damit findest du es schneller."],
  types: ["Häufigste Dokumenttypen", "Welche Arten von Dokumenten du am meisten hast.", "Klicke auf einen Typ, um die Dokumente zu sehen."],
  log: ["Ereignisprotokoll", "Was zuletzt im Archiv passiert ist.", "Zum Beispiel ein neuer Import oder eine Änderung. Mit dem Filter siehst du nur bestimmte Einträge."],
};
const infoButton = key => '<button type="button" class="infoButton" data-info="' + key + '" aria-label="' + esc(tileInfo[key][0]) + ' erklären" title="Was ist das?">i</button>';
document.addEventListener("click", event => {
  const button = event.target.closest?.("[data-info]");
  if (!button) return;
  const [title, ...text] = tileInfo[button.dataset.info];
  show(title, text.map(part => "<p>" + esc(part) + "</p>").join(""));
});
document.addEventListener("DOMContentLoaded", () => {
  for (const tile of document.querySelectorAll("#grid .tile")) tile.insertAdjacentHTML("beforeend", infoButton(tile.dataset.key));
});
