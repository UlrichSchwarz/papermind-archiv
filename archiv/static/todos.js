"use strict";
// What waits for the owner. Each source reports its own open points, null means not known yet.
const todoSources = {documents: null, sheets: null, updates: null, backup: null, security: null, care: null};
const todoHidden = new Set((() => {
  try { return JSON.parse(localStorage.getItem("papermind-todos-hidden")) || []; } catch { return []; }
})());
let todoShown = "", todoSheets = "";

function setTodos(source, list) {
  todoSources[source] = list;
  drawTodos();
}
function hideTodo(id, hide) {
  todoHidden[hide ? "add" : "delete"](id);
  try { localStorage.setItem("papermind-todos-hidden", JSON.stringify([...todoHidden])); } catch { /* Only for this visit. */ }
  drawTodos();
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
  $("todoTitle").textContent = open.length ? open.length + " offen" : waiting ? "Wird geprüft" : "Alles erledigt";
  $("todoNote").textContent = open.length ? open[0].title : waiting ? "Einen Moment" : "Nichts zu tun";
  $("todoList").innerHTML = open.map((todo, i) =>
    '<li' + (todo.alarm ? ' class="alarm"' : "") + '><button type="button" class="todo" data-todo="' + i + '"><strong>' + esc(todo.title) + "</strong><small>" +
    esc(todoPlaces[todo.action]) + "</small></button>" +
    (todo.hide ? '<button type="button" data-hide="' + i + '" aria-label="' + esc(todo.title) + ' ausblenden">Ausblenden</button>' : "") + "</li>").join("");
  $("todoEmpty").hidden = !!open.length;
  $("todoEmpty").textContent = waiting ? "Wird geprüft …" : "Alles erledigt. Nichts zu tun.";
  $("todoHidden").hidden = !hidden.length;
  $("todoHidden").textContent = hidden.length + " ausgeblendet · anzeigen";
  $("todoHidden").onclick = () => hidden.forEach(todo => hideTodo(todo.hide, false));
  for (const button of $("todoList").querySelectorAll("[data-todo]"))
    button.onclick = () => todoActions[open[button.dataset.todo].action]();
  for (const button of $("todoList").querySelectorAll("[data-hide]"))
    button.onclick = () => hideTodo(open[button.dataset.hide].hide, true);
}
// Where a click leads.
const todoPlaces = {
  inbox: "Im Eingang", errors: "In der Fehlerliste", sheets: "Im Eingang", disk: "Bei Auslastung",
  updates: "Bei Updates", backup: "Bei Sicherungen", security: "Bei Sicherheit",
};
const todoActions = {
  inbox: () => reset("inbox"),
  errors: () => openList("Verarbeitungsfehler", {focus: "errors"}),
  sheets: async () => { await reset("inbox"); if (view === "inbox") await openSheets(); },
  updates: () => openMonitor("updateBox"),
  backup: () => openMonitor("backupBox"),
  security: () => openMonitor("integrityBox"),
};
function documentTodos(s, load) {
  const list = [], add = (when, title, action, alarm) => { if (when) list.push({title, action, alarm}); };
  const review = Math.max(0, s.total - s.filed - s.busy - s.errors);
  add(s.errors, plural(s.errors, "Dokument", "Dokumente") + " mit Fehler", "errors", true);
  add(s.import_errors, plural(s.import_errors, "Datei", "Dateien") + " nicht übernommen", "inbox", true);
  add(load.disk && load.free < load.disk * 0.1, "Speicherplatz wird knapp", "disk", true);
  add(review, plural(review, "Dokument", "Dokumente") + " prüfen", "inbox");
  setTodos("documents", list);
  sheetTodos(s);
}
todoActions.disk = () => $("numbers").scrollIntoView({block: "start"});
async function sheetTodos(s) {
  const stand = [s.total, s.filed, s.errors].join();
  // Comparing takes a moment, so it runs once for each change and not during the text recognition.
  if (s.busy || stand === todoSheets) return;
  todoSheets = stand;
  if (s.total === s.filed) return setTodos("sheets", []);
  let found;
  try { found = sheetFindings(await api("/api/sheets")); } catch { todoSheets = ""; return; }
  if (todoSheets !== stand) return;
  setTodos("sheets", found.title ? [{title: "Blätter zuordnen", action: "sheets"}] : []);
}
function updateTodos(problems, latest) {
  setTodos("updates", (latest ? [{title: "Update auf " + latest + " installieren", action: "updates"}] : [])
    .concat(problems.map(({title}) => ({title, action: "updates", alarm: true}))));
}
function backupTodos(issues) {
  setTodos("backup", issues.map(({title}) => ({title, action: "backup", alarm: true})));
}
const backupSetup = {title: "Sicherung einrichten", action: "backup", hide: "backup"};
