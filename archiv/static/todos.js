"use strict";
// What waits for the owner. Each source reports its own open points, null means not known yet.
const todoSources = {documents: null, sheets: null, updates: null, backup: null, security: null, care: null};
// Up to 0.33, only this browser knew what the owner had marked as settled.
const todoHidden = new Set(JSON.parse(document.getElementById("metrics").dataset.layout).done.concat((() => {
  try { return JSON.parse(localStorage.getItem("papermind-todos-hidden")) || []; } catch { return []; }
})()));
let todoShown = "", todoSheets = "";

function setTodos(source, list) {
  todoSources[source] = list;
  drawTodos();
}
function hideTodo(id, hide) {
  todoHidden[hide ? "add" : "delete"](id);
  api("/api/layout/done", "PUT", {done: [...todoHidden]}).then(() => {
    try { localStorage.removeItem("papermind-todos-hidden"); } catch { /* It was never used here. */ }
  }).catch(error => notice(error.message, error.technical));
  drawTodos();
  operationsStatus();
}
function openMonitor(id) {
  const box = $(id);
  if (box.getAttribute("aria-expanded") !== "true") box.click();
  $(box.getAttribute("aria-controls")).scrollIntoView({block: "nearest"});
}
function drawTodos() {
  const all = Object.values(todoSources).flatMap(list => list || []);
  all.sort((a, b) => !!b.alarm - !!a.alarm);
  const open = all.filter(todo => !(todo.hide && todoHidden.has(todo.hide)));
  const hidden = all.filter(todo => !open.includes(todo));
  const waiting = Object.values(todoSources).includes(null);
  const stand = JSON.stringify([open, hidden, waiting]);
  // The dashboard refreshes every few seconds. Without a change, focus and selection stay.
  if (stand === todoShown) return;
  todoShown = stand;
  $("todoBox").dataset.state = open.length ? open[0].alarm ? "stale" : "open" : waiting ? "" : "ok";
  $("todoTitle").textContent = open.length ? tr("{0} offen", open.length) : waiting ? tr("Wird geprüft") : tr("Alles erledigt");
  $("todoNote").textContent = open.length ? open[0].title : waiting ? tr("Einen Moment") : tr("Nichts zu tun");
  $("todoList").innerHTML = open.map((todo, i) =>
    '<li' + (todo.alarm ? ' class="alarm"' : "") + '><button type="button" class="todo" data-todo="' + i + '"><strong>' + esc(todo.title) + "</strong><small>" +
    esc(todoPlaces[todo.action]) + "</small></button>" +
    (todo.hide ? '<button type="button" data-hide="' + i + '" aria-label="' + tr("{0} als erledigt markieren", esc(todo.title)) + '">' + tr("Erledigt") + "</button>" : "") + "</li>").join("");
  fill("todoMini", open.slice(0, 8).map((todo, i) => '<button type="button" class="tileLine ' + (i < 2 ? "" : i < 5 ? "l" : "w") + '" data-todo="' + i + '" data-keep="' + esc(todo.title) + '"><span>' +
    esc(todo.title) + "</span><strong>›</strong></button>").join(""));
  $("todoEmpty").hidden = !!open.length;
  $("todoEmpty").textContent = waiting ? tr("Wird geprüft …") : tr("Alles erledigt. Nichts zu tun.");
  $("todoHidden").hidden = !hidden.length;
  $("todoHidden").textContent = tr("{0} erledigt · wieder anzeigen", hidden.length);
  $("todoHidden").onclick = () => hidden.forEach(todo => hideTodo(todo.hide, false));
  for (const button of document.querySelectorAll(":is(#todoList,#todoMini) [data-todo]"))
    button.onclick = () => todoActions[open[button.dataset.todo].action]();
  for (const button of $("todoList").querySelectorAll("[data-hide]"))
    button.onclick = () => hideTodo(open[button.dataset.hide].hide, true);
}
// Where a click leads.
const todoPlaces = {
  inbox: tr("Im Eingang"), errors: tr("In der Fehlerliste"), sheets: tr("Im Eingang"), twins: tr("Bei Dubletten"), disk: tr("Bei Auslastung"),
  updates: tr("Bei Updates"), backup: tr("Bei Sicherungen"), security: tr("Bei Sicherheit"),
};
const todoActions = {
  inbox: () => reset("inbox"),
  errors: () => openList(tr("Verarbeitungsfehler"), {focus: "errors"}),
  sheets: async () => { await reset("inbox"); if (view === "inbox") await openSheets(); },
  updates: () => openMonitor("updateBox"),
  backup: () => openMonitor("backupBox"),
  security: () => openMonitor("integrityBox"),
  twins: () => openTwins(),
};
function documentTodos(s, load) {
  const list = [], add = (when, title, action, alarm) => { if (when) list.push({title, action, alarm}); };
  const review = Math.max(0, s.total - s.filed - s.busy - s.errors);
  add(s.errors, tr("{0} mit Fehler", plural(s.errors, tr("Dokument"), tr("Dokumente"))), "errors", true);
  add(s.import_errors, tr("{0} nicht übernommen", plural(s.import_errors, tr("Datei"), tr("Dateien"))), "inbox", true);
  add(load.disk && load.free < load.disk * 0.1, tr("Speicherplatz wird knapp"), "disk", true);
  add(review, tr("{0} prüfen", plural(review, tr("Dokument"), tr("Dokumente"))), "inbox");
  add(s.twins, tr("{0} vergleichen", plural(s.twins, tr("Dublette"), tr("Dubletten"))), "twins");
  setTodos("documents", list);
  sheetTodos(s);
}
todoActions.disk = () => {
  if (!tileOf("load").hidden) tileOf("load").scrollIntoView({block: "center"});
  else notice(tr("Auf dem Server ist weniger als ein Zehntel des Speicherplatzes frei. Mehr zeigt die Kachel „Auslastung“."));
};
async function sheetTodos(s) {
  const stand = [s.total, s.filed, s.errors].join();
  // Comparing takes a moment, so it runs once for each change and not during the text recognition.
  if (s.busy || stand === todoSheets) return;
  todoSheets = stand;
  if (s.total === s.filed) return setTodos("sheets", []);
  let found;
  try { found = sheetFindings(await api("/api/sheets")); } catch { todoSheets = ""; return; }
  if (todoSheets !== stand) return;
  setTodos("sheets", found.title ? [{title: tr("Blätter zuordnen"), action: "sheets"}] : []);
}
function updateTodos(problems, latest) {
  setTodos("updates", (latest ? [{title: tr("Update auf {0} installieren", latest), action: "updates"}] : [])
    .concat(problems.map(({title}) => ({title, action: "updates", alarm: true}))));
}
function backupTodos(issues) {
  setTodos("backup", issues.map(({title}) => ({title, action: "backup", alarm: true})));
}
const backupSetup = {title: tr("Sicherung einrichten"), action: "backup", hide: "backup"};

const guideLink = (url, text) => '<p><a href="' + url + '" target="_blank" rel="noopener noreferrer">' + text + "</a></p>";
const backupHosts = {
  proxmox: [tr("Proxmox"),
    "<ol><li>" + tr("Öffne Proxmox. Klicke links auf <b>Datacenter</b> (Rechenzentrum), dann auf <b>Backup</b>.") + "</li>" +
    "<li>" + tr("Klicke auf <b>Add</b> (Hinzufügen).") + "</li>" +
    "<li>" + tr("Wähle bei <b>Storage</b> einen Speicher auf einem anderen Gerät, zum Beispiel dein NAS.") + "</li>" +
    "<li>" + tr("Kreuze den Container mit Papermind an und wähle eine Uhrzeit.") + "</li>" +
    "<li>" + tr("Klicke auf <b>Create</b> (Erstellen).") + "</li></ol>" +
    guideLink("https://pve.proxmox.com/pve-docs/chapter-vzdump.html", tr("Ausführliche Anleitung von Proxmox (englisch)")),
    "<p>" + tr("<b>NAS fehlt in der Liste?</b> Füge es unter Datacenter → Storage → Add als NFS oder SMB/CIFS hinzu. Wähle dort bei „Content“ auch „Backup“.") + "</p>" +
    "<p>" + tr("<b>Gleich testen:</b> Klicke links auf den Container, dann auf Backup und „Backup now“. Am Ende muss „TASK OK“ stehen.") + "</p>" +
    "<p>" + tr("<b>Zusätzliche Laufwerke:</b> Proxmox sichert normalerweise nur die Hauptplatte des Containers. Liegen Dokumente auf einem eigenen Laufwerk, sichere es extra.") + "</p>"],
  pi: [tr("Raspberry Pi"),
    "<ol><li>" + tr("Stecke eine leere SD-Karte oder SSD per USB an. <b>Alles darauf wird gelöscht.</b>") + "</li>" +
    "<li>" + tr("Halte Papermind an. Mit Docker im Ordner <code>Papermind</code>:") + "<pre>docker compose stop</pre></li>" +
    "<li>" + tr("Öffne auf dem Pi im Menü <b>Zubehör → SD Card Copier</b>.") + "</li>" +
    "<li>" + tr("Wähle oben die Karte des Pi, unten das neue Laufwerk. Kreuze <b>New Partition UUIDs</b> an und klicke auf <b>Start</b>.") + "</li>" +
    "<li>" + tr("Starte Papermind wieder und ziehe die Kopie ab:") + "<pre>docker compose start</pre></li></ol>" +
    guideLink("https://raspberry.tips/raspberrypi-tutorials/raspberry-pi-datensicherung-erstellen", tr("Ausführliche Anleitung für den Raspberry Pi")),
    "<p>" + tr("<b>Regelmäßig wiederholen:</b> Die Kopie enthält nur, was bis dahin im Archiv war.") + "</p>" +
    "<p>" + tr("<b>Ohne Bildschirmoberfläche:</b> Der SD Card Copier braucht den Desktop. Sonst nimm die Anleitung für Docker.") + "</p>" +
    "<p>" + tr("<b>Dokumente auf eigener Platte?</b> Kopiert wird nur das gewählte Laufwerk. Sichere die Platte extra.") + "</p>"],
  docker: [tr("Docker"),
    "<ol><li>" + tr("Schließe ein anderes Laufwerk an, zum Beispiel dein NAS.") + "</li>" +
    "<li>" + tr("Öffne auf dem Host ein Terminal im Ordner <code>Papermind</code>.") + "</li>" +
    "<li>" +
    tr("Gib das ein. Ersetze <code>/pfad/zum/laufwerk</code> durch dein Laufwerk:") + '<pre>docker compose stop\n(umask 077; docker compose run --rm -T papermind tar -C /data -cf - . > "/pfad/zum/laufwerk/papermind-$(date +%F).tar")\ndocker compose start</pre></li>' +
    "<li>" +
    tr("Prüfe die Kopie. Es muss <code>./archiv.sqlite</code> erscheinen:") + '<pre>tar -tf "/pfad/zum/laufwerk/papermind-$(date +%F).tar" ./archiv.sqlite</pre></li></ol>' +
    guideLink("https://github.com/UlrichSchwarz/papermind-archiv/blob/main/Aktualisieren.md#docker", tr("Ausführliche Anleitung für Docker, auch zum Zurückspielen")),
    "<p>" + tr("<b>Regelmäßig wiederholen:</b> Jede Kopie bekommt das Datum im Namen. Alte Kopien löschst du selbst.") + "</p>" +
    "<p>" + tr("<b>Kurze Pause:</b> Während der Kopie ist Papermind nicht erreichbar.") + "</p>"],
};
const hostButtons = (hosts, chosen) => "<h3>" + tr("Wo läuft Papermind?") + '</h3><div class="hosts">' + Object.entries(hosts).map(([key, [label]]) =>
  '<button type="button" data-host="' + key + '" aria-pressed="' + (key === chosen) + '">' + label + "</button>").join("") + "</div>";
function chooseHost(target, choose) {
  for (const button of target.querySelectorAll("[data-host]")) button.onclick = () => {
    choose(button.dataset.host);
    target.querySelector('[data-host="' + button.dataset.host + '"]').focus();
  };
}
let backupHost = "";
// Without a report from the server, the owner alone knows whether a backup exists.
function backupGuide(box) {
  const done = todoHidden.has(backupSetup.hide), target = $("backupDetails");
  if (done) {
    box.dataset.state = "";
    $("backupTitle").textContent = tr("Selbst eingerichtet");
    $("backupNote").textContent = tr("Von Papermind nicht geprüft");
  }
  const stand = done ? "done" : "guide" + backupHost;
  moreRows("backupMore", [[tr("Meldung vom Server"), tr("Keine")], [tr("Sicherung"), done ? tr("Von dir bestätigt") : tr("Nicht bestätigt")], [tr("Anleitungen"), tr("Proxmox, Raspberry Pi, Docker"), "l"]]);
  // Drawn once, so that opened details stay open.
  if (target.firstElementChild?.dataset.guide === stand) return;
  const [name, steps, more] = backupHosts[backupHost] || [];
  target.innerHTML = '<div class="guide" data-guide="' + stand + '">' + (done
    ? "<p>" + tr("Du kümmerst dich selbst um die Sicherung. Schau ab und zu auf deinem Host nach, ob sie läuft.") + '</p><button type="button" data-done>' + tr("Anleitung zeigen") + "</button>"
    : "<p><strong>" + tr("Für diese Papermind-Instanz ist noch keine Sicherung bestätigt.") + "</strong></p>" +
      "<p>" + tr("Richte sie auf deinem Host ein, also auf dem Gerät, auf dem Papermind läuft. Geht es kaputt, sind sonst alle Dokumente weg.") + "</p>" +
      hostButtons(backupHosts, backupHost) +
      (name ? "<h3>" + tr("So geht es mit {0}", name) + "</h3>" + steps +
        "<details><summary>" + tr("Details") + "</summary>" + more +
        "<p>" + tr("<b>Schutz:</b> Die Kopie enthält alle Dokumente und ist meist nicht verschlüsselt. Nur wenige sollten Zugriff haben.") + "</p>" +
        "<p>" + tr("<b>Anzeige:</b> Papermind kann Sicherungen auf dem Host nicht sehen. Bestätige sie deshalb selbst.") + "</p></details>" : "") +
      '<button type="button" class="primary" data-done>' + tr("Sicherung ist eingerichtet") + "</button>") + "</div>";
  target.querySelector("[data-done]").onclick = () => hideTodo(backupSetup.hide, !done);
  chooseHost(target, host => { backupHost = host === backupHost ? "" : host; backupGuide(box); });
}

const checkResult = "<li>" + tr("Steht dort zum Beispiel <b>14 Dokumente geprüft</b>, ist alles in Ordnung. Der Papierkorb zählt mit.") + "</li>" +
  "<li>" + tr("Steht dort etwas anderes, lösche nichts. Vergleiche das Archiv mit deiner letzten Sicherung.") + "</li></ol>";
const dockerCheck = "<pre>docker compose exec papermind .venv/bin/python -m archiv verify</pre></li>" + checkResult;
const checkHosts = {
  proxmox: [tr("Proxmox"),
    "<ol><li>" + tr("Öffne Proxmox. Klicke links auf den Container mit Papermind, dann auf <b>Console</b> (Konsole).") + "</li>" +
    "<li>" +
    tr("Melde dich als <b>root</b> an und gib das ein:") + "<pre>cd /opt/papermind-lxc && runuser -u papermind-app -- env ARCHIV_HOME=/var/lib/papermind-lxc/data .venv/bin/python -B -m archiv verify</pre></li>" + checkResult],
  pi: [tr("Raspberry Pi"),
    "<ol><li>" + tr("Öffne auf dem Pi ein Terminal im Ordner <code>Papermind</code>.") + "</li><li>" + tr("Gib das ein:") + dockerCheck],
  docker: [tr("Docker"),
    "<ol><li>" + tr("Öffne auf dem Host ein Terminal im Ordner <code>Papermind</code>.") + "</li><li>" + tr("Gib das ein:") + dockerCheck],
};
let checkHost = "";
// Shown while no separate service checks the archive.
function securityGuide() {
  const target = $("securityGuide"), done = todoHidden.has("check");
  if (done) {
    $("integrityTitle").textContent = tr("Selbst eingerichtet");
    $("dualStatus").textContent = tr("Von Papermind nicht geprüft");
  }
  const stand = done ? "done" : "check" + checkHost;
  if (target.firstElementChild?.dataset.guide === stand) return;
  const [name, steps] = checkHosts[checkHost] || [];
  target.innerHTML = '<div class="guide" data-guide="' + stand + '">' + (done
    ? "<p>" + tr("Du kümmerst dich selbst um die Prüfung. Sieh dir das Ergebnis ab und zu an.") + '</p><button type="button" data-done>' + tr("Hinweis wieder zeigen") + "</button>"
    : "<p><strong>" + tr("Für diese Papermind-Instanz ist keine automatische Prüfung bestätigt.") + "</strong></p>" +
    "<p>" + tr("Das ist kein Fehler. Papermind funktioniert auch ohne.") + ' <a href="/anleitung/pruefung" target="_blank" rel="noopener">' + tr("So richtest du sie ein") + "</a>.</p>" +
    "<p>" + tr("Oder sieh jetzt einmal selbst nach, ob alle Dokumente unverändert sind.") + "</p>" +
    hostButtons(checkHosts, checkHost) +
    (name ? "<h3>" + tr("So prüfst du mit {0}", name) + "</h3>" + steps : "") +
    '<button type="button" class="primary" data-done>' + tr("Prüfung ist eingerichtet") + "</button>") + "</div>";
  target.querySelector("[data-done]").onclick = () => { hideTodo("check", !done); securityStatus(); };
  chooseHost(target, host => { checkHost = host === checkHost ? "" : host; securityGuide(); });
}

const dockerSteps = (current, latest) => [
  [tr("Sichere das Archiv. Papermind hält dafür an."),
    "docker compose stop &&\n" +
    "(umask 077; docker compose run --rm -T papermind tar -C /data -cf - . > ../papermind-sicherung-" + current + ".tar) &&\n" +
    "tar -tf ../papermind-sicherung-" + current + ".tar ./archiv.sqlite",
    tr("Mach nur weiter, wenn am Ende <code>./archiv.sqlite</code> erscheint.")],
  [tr("Installiere die neue Version. Das dauert einige Minuten."),
    "git pull --ff-only origin v" + latest + " &&\ndocker compose build --pull &&\ndocker compose up -d",
    tr("Lade danach diese Seite neu. Oben muss <b>v{0}</b> stehen.", latest)],
];
// A container cannot replace itself. It shows what the owner enters on the host.
function dockerUpdates(u, current, version, stamp, line) {
  updateWish = null;
  const available = u.latest && newer(u.latest, current) ? u.latest : "", busy = u.requested;
  $("updateBox").dataset.state = available ? "pending" : u.error || !u.checked ? "stale" : u.pending ? "pending" : "ok";
  $("updateNote").textContent = available ? tr("v{0} ist verfügbar", available) : busy ? tr("Suche läuft") :
    u.error ? tr("Suche prüfen") : u.pending ? tr("Neue Version noch nicht bereit") : u.checked ? tr("Aktuell") : tr("Noch nicht gesucht");
  updateTodos([], available);
  moreRows("updateMore", [[tr("Letzte Suche"), u.checked ? stamp(u.checked) : tr("Noch nie")], available ? [tr("Bereit"), "v" + available] : null, [tr("Installation"), tr("Mit Docker von Hand"), "l"], [tr("Neu in dieser Version"), tr(releaseNotes[current] || "–"), "l long"]]);
  clearTimeout(updateTimer);
  if (busy) updateTimer = setTimeout(operationsStatus, 3000);
  const target = $("updateDetails"), stand = JSON.stringify([available, busy, u.checked, u.error, u.pending]);
  // Drawn only after a change, so that a selection and opened details stay.
  if (target.firstElementChild?.dataset.guide === stand) return;
  const open = target.querySelector("details")?.open, steps = available ? dockerSteps(current, available) : [];
  const failed = !busy && u.error;
  target.innerHTML = '<div class="guide">' +
    (failed ? helpBox({title: tr("Suche nach neuer Version hat nicht geklappt"), what: said(u.error),
      step: tr("Prüfe die Internetverbindung und such später noch einmal. Papermind läuft normal weiter.")}) : "") +
    "<p><strong>" + (available ? tr("Version {0} ist verfügbar.", available) : busy ? tr("Papermind sucht nach einer neuen Version.") :
      u.pending ? tr("{0} Suche später noch einmal.", esc(said(u.pending))) : u.checked ? tr("Papermind ist aktuell.") : tr("Noch nicht nach einer neuen Version gesucht.")) + "</strong></p>" +
    (available ? "<p>" + tr("Mit Docker installierst du sie selbst.") + "</p>" +
      "<ol><li>" + tr("Öffne auf dem Host ein Terminal im Ordner <code>Papermind</code>. Dort liegt die Datei <code>compose.yaml</code>.") + "</li>" +
      steps.map(([title, command, after], i) => "<li>" + title + "<pre>" + esc(command) + "</pre>" +
        '<button type="button" data-copy="' + i + '">' + tr("Kopieren") + "</button><p>" + after + "</p></li>").join("") + "</ol>"
      : "<p>" + tr("Gibt es eine neue Version, stehen hier die Befehle zum Installieren.") + "</p>") +
    '<button type="button" data-search' + (busy ? " disabled" : "") + ">" + tr("Jetzt suchen") + "</button>" +
    "<details" + (open ? " open" : "") + "><summary>" + tr("Details") + "</summary>" + version +
      line(tr("Letzte Suche"), u.checked ? stamp(u.checked) : tr("Noch nicht gesucht")) +
      (available ? "<p>" + tr("<b>Etwas bricht ab?</b> So startet die bisherige Version wieder:") + "</p><pre>docker compose up -d --no-build</pre>" +
        "<p>" + tr("<b>Schutz:</b> Die Sicherung enthält alle Dokumente unverschlüsselt. Lösche sie, wenn du sie nicht mehr brauchst.") + "</p>" : "") +
      "<p>" + tr("<b>Kein Knopf zum Installieren:</b> Dafür bräuchte Papermind Zugriff auf den ganzen Rechner.") + "</p>" +
      guideLink("https://github.com/UlrichSchwarz/papermind-archiv/blob/main/Aktualisieren.md#docker", tr("Ausführliche Anleitung für Docker, auch für den Weg zurück")) +
    "</details></div>";
  target.firstElementChild.dataset.guide = stand;
  target.querySelector("[data-search]").onclick = () => askForUpdate("check");
  for (const button of target.querySelectorAll("[data-copy]")) button.onclick = async () => {
    try {
      await navigator.clipboard.writeText(steps[button.dataset.copy][1]);
      button.textContent = tr("Kopiert");
    } catch {
      getSelection().selectAllChildren(button.previousElementSibling);
      button.textContent = tr("Markiert. Drücke ⌘C oder Strg+C.");
    }
  };
}
