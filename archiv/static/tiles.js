"use strict";
// The tiles of the dashboard. Like widgets, a larger tile shows more. The owner arranges them.
const grid = $("grid");
let layout = JSON.parse($("metrics").dataset.layout);
const tileOf = key => grid.querySelector('.tile[data-key="' + key + '"]');
const tileName = key => layout.available.find(t => t.key === key).name;

// Only a change is drawn, so that focus and selection stay during the refresh.
const drawn = {};
function fill(id, html) {
  if (drawn[id] === html) return;
  drawn[id] = html;
  const target = $(id), kept = target.contains(document.activeElement) ? document.activeElement.dataset.keep : undefined;
  target.innerHTML = html;
  if (kept !== undefined) [...target.querySelectorAll("[data-keep]")].find(b => b.dataset.keep === kept)?.focus({preventScroll: true});
}
// "size" names the smallest tile that shows the row: m, l or w.
const tileRow = (label, value, size = "") => '<div class="tileRow ' + size + '"><span>' + esc(label) + "</span><strong>" + esc(value) + "</strong></div>";
function moreRows(id, rows) {
  fill(id, rows.filter(Boolean).map(row => tileRow(...row)).join(""));
}
const tileNumber = (value, label) => '<strong class="tileNumber">' + esc(value) + "</strong><small>" + esc(label) + "</small>";
function lastTime(seconds) {
  const at = new Date(seconds * 1000), time = at.toLocaleTimeString("de-DE", {hour: "2-digit", minute: "2-digit"});
  return at.toDateString() === new Date().toDateString() ? "heute, " + time
    : at.toLocaleDateString("de-DE", {day: "2-digit", month: "2-digit", year: "2-digit"}) + ", " + time;
}
const tileState = (state, text) => '<p class="aiState" data-state="' + state + '">' + esc(text) + "</p>";

// Papermind asks the AI.
function drawSent(ai) {
  const known = t => t.requests > t.silent;
  const tokens = t => known(t) || !t.requests ? decimal(t.prompt + t.completion) : "Nicht gemeldet";
  const requests = n => plural(n, "Anfrage", "Anfragen");
  const names = [...new Set(ai.models.map(m => m.model))];
  if (!names.length && ai.model) names.push(ai.model);
  const last = ai.last ? lastTime(ai.last) : ai.month.requests ? "Vor dem Update" : "Noch nie";
  const [state, text, note] = ai.current ? ["running", "Anfrage läuft", "D-" + ai.current.doc + " · seit " + ai.current.seconds + " Sek."]
    : !ai.active ? ["off", "Nicht eingeschaltet", "Einrichten unter Einstellungen → KI"]
    : ai.paused ? ["off", "Pausiert für Update", ""]
    : ai.error ? ["error", "Es gibt ein Problem", ai.error]
    : ["ok", "Bereit", ""];
  const main = tileNumber(tokens(ai.month), "Tokens in 30 Tagen") +
    tileRow(names.length > 1 ? "Modelle" : "Modell", names.join(", ") || "Keines") + tileRow("Zuletzt", last);
  const silent = ai.month.silent ? tileRow("Ohne Angabe zu Tokens", requests(ai.month.silent), "l") : "";
  fill("sentBody", '<div class="tileParts"><div>' + main + '</div><div class="m">' + tileState(state, text) +
    (note ? "<small>" + esc(note) + "</small>" : "") +
    tileRow("Tokens heute", tokens(ai.today)) + tileRow("Anfragen in 30 Tagen", decimal(ai.month.requests)) + "</div></div>" +
    '<div class="l tileParts"><div>' + tileRow("Gesendet", decimal(ai.month.prompt) + " Tokens", "l") +
    tileRow("Empfangen", decimal(ai.month.completion) + " Tokens", "l") + silent + "</div><div>" +
    ai.models.map(m => '<div class="tileLine"><span>' + esc(m.model) + "<small>" +
      esc([m.place && "online bei " + m.place, requests(m.requests), m.last && "zuletzt " + lastTime(m.last)].filter(Boolean).join(" · ")) +
      "</small></span><strong>" + esc(tokens(m)) + "</strong></div>").join("") + "</div></div>");
}
// Agents ask Papermind. They count with an AI of their own and report neither its name nor tokens.
function drawReceived(agents) {
  const items = agents.items, calls = items.reduce((n, a) => n + a.calls, 0);
  const running = items.reduce((n, a) => n + a.running, 0), last = Math.max(0, ...items.map(a => a.last || 0));
  const used = items.filter(a => a.last).sort((a, b) => b.last - a.last);
  const recent = used.some(a => !a.paused && agents.now - a.last <= 300);
  const [state, text] = !items.length ? ["off", "Kein Agent angebunden"] : running ? ["running", "Anfrage läuft"]
    : recent ? ["ok", "Kürzlich aktiv"] : ["off", "Gerade keine Anfrage"];
  const names = (used.length ? used : items).map(a => a.name);
  const main = tileNumber(decimal(calls), calls === 1 ? "Anfrage in 24 Stunden" : "Anfragen in 24 Stunden") +
    tileRow(names.length > 1 ? "Agenten" : "Agent", names.join(", ") || "Keiner") +
    tileRow("Tokens", "Unbekannt") + tileRow("Zuletzt", last ? lastTime(last) : "Noch nie");
  const line = a => '<div class="tileLine"><span>' + esc(a.name) + "<small>" +
    esc(a.paused ? "Pausiert" : a.running ? "Fragt gerade" : a.last ? "Zuletzt " + lastTime(a.last) : "Noch kein Kontakt") +
    "</small></span><strong>" + plural(a.calls, "Anfrage", "Anfragen") + "</strong></div>";
  fill("receivedBody", '<div class="tileParts"><div>' + main + '</div><div class="m">' + tileState(state, text) +
    '<small class="onlyMedium">' + (items.length ? "Modell und Tokens kennt nur die KI des Agenten." : "Einrichten unter Einstellungen → Agenten") + "</small></div></div>" +
    '<div class="l">' + used.concat(items.filter(a => !a.last)).map(line).join("") +
    "<small>" + (items.length ? "Agenten rechnen mit ihrer eigenen KI. Modell und Tokens übermitteln sie nicht an Papermind." : "Einrichten unter Einstellungen → Agenten") + "</small></div>");
}
const share = (part, whole) => whole ? Math.round(100 * part / whole) + " %" : "–";
const MIX = 5;
function drawMix(s) {
  const parts = s.types.slice(0, s.types.length > MIX + 1 ? MIX : MIX + 1);
  const rest = s.total - parts.reduce((n, [, count]) => n + count, 0);
  const label = (name, count) => "<b>" + esc(share(count, s.total) + " " + name) + "</b><i></i><strong>" + decimal(count) + "</strong><small>" + esc(name) + "</small>";
  fill("mixBody", !s.total ? "Noch keine Dokumente" :
    '<p class="mixTitle">' + plural(s.total, "Dokument", "Dokumente") + " · " + plural(s.kinds, "Typ", "Typen") + '</p><div class="mixStrip">' +
    parts.map(([name, count], i) => '<button type="button" class="mixPart' + (i ? "" : " top") + '" data-kind="' + esc(name) + '" data-keep="' + esc(name) + '">' +
      label(name || "Ohne Typ", count) + "</button>").join("") +
    (rest > 0 ? '<div class="mixPart rest" title="' + esc(share(rest, s.total)) + '">' + label("Weitere", rest) + "</div>" : "") + "</div>");
  // The page allows no style attributes.
  const counts = [...parts.map(p => p[1]), rest];
  [...$("mixBody").querySelectorAll(".mixPart")].forEach((part, i) => part.style.flexGrow = counts[i]);
}
function drawNumbers({stats: s, load: m, batch}, cpu) {
  const b = batch?.applied ? null : batch;
  drawMix(s);
  const kinds = s.types.slice(0, 8);
  const cpuText = cpu == null ? (m.cpu == null ? "Nicht verfügbar" : "Messung läuft") : decimal(cpu, 1) + " %";
  fill("loadBody", '<div class="s">' + tileRow("CPU", cpu == null ? "–" : decimal(cpu) + " %") + tileRow("Arbeitsspeicher", m.memory ? share(m.used, m.memory) : "–") +
    tileRow("Speicherplatz", share(m.disk - m.free, m.disk)) + tileRow("Frei", sizeGiB(m.free)) + '</div><div class="m">' +
    gauge("CPU" + (m.cores ? " · " + m.cores + " Kerne" : ""), cpu, 100, cpuText) +
    gauge("Arbeitsspeicher", m.used, m.memory, m.memory ? sizeGiB(m.used) + " von " + sizeGiB(m.memory) : "Nicht verfügbar") +
    gauge("Speicherplatz", m.disk - m.free, m.disk, sizeGiB(m.disk - m.free) + " von " + sizeGiB(m.disk)) + "</div>");
  const title = s.errors ? "Fehler prüfen" : s.busy ? "In Arbeit" : b ? (b.done === b.total ? "Analyse fertig" : b.age > 180 ? "Analyse wartet" : "In Analyse") : "Bereit";
  fill("processingBody", '<strong class="batchTitle' + (s.errors ? " needsReview" : "") + '">' + title + "</strong>" +
    tileRow("In Bearbeitung", decimal(s.busy)) + tileRow("Fehler", decimal(s.errors)) +
    (b ? '<div class="m">' + gauge("Lokale Analyse", b.done, b.total, decimal(b.done) + " von " + decimal(b.total)) + "</div>"
      : tileRow("Fertig gelesen", decimal(s.total - s.busy - s.errors) + " von " + decimal(s.total), "m")));
  const month = s.arrivals.slice(-30).reduce((n, d) => n + d.count, 0);
  fill("documentsBody", tileNumber(decimal(s.total), sizeGiB(s.bytes) + " Originale") +
    '<div class="m">' + tileRow("Neu in 30 Tagen", decimal(month)) + tileRow("Im Schnitt je Dokument", s.total ? decimal(s.bytes / s.total / 1048576, 1) + " MiB" : "–") + "</div>");
  fill("filedBody", tileNumber(decimal(s.filed), decimal(s.total - s.filed) + " zur Prüfung") +
    '<div class="m">' + gauge("Anteil am Archiv", s.filed, s.total, share(s.filed, s.total)) + "</div>");
  fill("summariesBody", tileNumber(decimal(s.summaries), decimal(s.photos) + " Bildbeschreibungen") +
    '<div class="m">' + gauge("Anteil am Archiv", s.summaries, s.total, share(s.summaries, s.total)) + "</div>");
  const button = (kind, name, count, size) => '<button type="button" class="tileLine ' + size + '" data-' + kind + '="' + esc(name) + '" data-keep="' + esc(name) + '"><span>' +
    esc(name || "Ohne Typ") + "</span><strong>" + decimal(count) + "</strong></button>";
  fill("tagsBody", tileNumber(decimal(s.tags), decimal(s.assignments) + " Zuordnungen") +
    '<div class="m">' + s.top_tags.map(([name, count], i) => button("tag", name, count, i < 2 ? "" : "l")).join("") + "</div>");
  fill("typesBody", kinds.map(([name, count], i) => '<button type="button" class="kindLink ' + (i < 3 ? "" : "l") + '" data-kind="' + esc(name) + '" data-keep="' + esc(name) + '">' +
    gauge(name || "Ohne Typ", count, kinds[0][1], decimal(count)) + "</button>").join("") || "Noch keine Dokumente");
  fill("twinList", s.twin_pairs.map(([a, b, first, second]) => '<button type="button" class="tileLine" data-pair="' + a + "," + b + '" data-keep="' + a + "," + b + '"><span>' +
    esc(first) + "<small>D-" + a + " und D-" + b + (second !== first ? " · " + esc(second) : "") + "</small></span><strong>›</strong></button>").join(""));
}
grid.addEventListener("click", event => {
  const button = event.target.closest("[data-kind],[data-tag],[data-pair],[data-event]");
  if (!button || !grid.contains(button)) return;
  const {kind, tag, pair, event: doc} = button.dataset;
  if (doc) return void goToDoc(Number(doc));
  if (pair) return void openCompare(...pair.split(",").map(Number));
  if (tag) openList("Tag", {tag});
  else if (kind) openList("Dokumenttyp", {kind});
  else openList("Ohne Dokumenttyp", {focus: "untyped"});
});

// Arranging
let arranging = false, saving = Promise.resolve();
const hiddenTiles = () => layout.available.filter(t => !layout.tiles.some(shown => shown.key === t.key));
function placeTiles() {
  const order = [...layout.tiles.map(t => t.key), ...hiddenTiles().map(t => t.key)];
  const parts = order.flatMap(key => {
    const tile = tileOf(key), panel = tile.querySelector("[aria-controls]")?.getAttribute("aria-controls");
    return panel ? [tile, $(panel)] : [tile];
  });
  // Moving an element loses its focus and its scroll position.
  if (parts.some((part, i) => grid.children[i] !== part)) grid.append(...parts);
  for (const key of order) {
    const chosen = layout.tiles.find(t => t.key === key), tile = tileOf(key);
    tile.hidden = !chosen;
    tile.dataset.size = chosen?.size || "small";
  }
  $("noTiles").hidden = !!layout.tiles.length;
}
function saveTiles(text) {
  if (text) $("editState").textContent = text;
  // One after the other, so that the last change wins.
  const tiles = layout.tiles.map(t => ({...t}));
  saving = saving.then(() => api("/api/layout", "PUT", {tiles})).catch(error => notice(error.message, error.technical));
}
function moveTile(key, to, text = "") {
  const from = layout.tiles.findIndex(t => t.key === key);
  to = Math.max(0, Math.min(layout.tiles.length - 1, to));
  if (from === to) return false;
  layout.tiles.splice(to, 0, ...layout.tiles.splice(from, 1));
  placeTiles();
  if (text) saveTiles(tileName(key) + " an Platz " + (to + 1) + " von " + layout.tiles.length);
  return true;
}
function editTile(key) {
  const tile = tileOf(key), cover = document.createElement("div");
  const {sizes, name} = layout.available.find(t => t.key === key);
  cover.className = "tileEdit";
  cover.innerHTML = '<button type="button" class="tileRemove" aria-label="' + esc(name) + ' entfernen" title="Entfernen">−</button>' +
    '<button type="button" class="tileMove" aria-label="' + esc(name) + ' verschieben. Mit Pfeiltasten oder ziehen" title="Ziehen">⠿</button>' +
    '<div class="tileSizes" role="group" aria-label="Größe von ' + esc(name) + '">' + sizes.map(size =>
      '<button type="button" data-size="' + size + '" title="' + layout.sizes[size] + '" aria-label="' + layout.sizes[size] + '"><i></i></button>').join("") + "</div>";
  const mark = () => {
    for (const button of cover.querySelectorAll("[data-size]")) button.setAttribute("aria-pressed", button.dataset.size === tile.dataset.size);
  };
  mark();
  cover.onclick = event => {
    const size = event.target.closest("[data-size]")?.dataset.size;
    if (!size) return;
    layout.tiles.find(t => t.key === key).size = size;
    placeTiles();
    mark();
    saveTiles(name + ": " + layout.sizes[size]);
  };
  cover.querySelector(".tileRemove").onclick = event => {
    event.stopPropagation();
    layout.tiles = layout.tiles.filter(t => t.key !== key);
    cover.remove();
    placeTiles();
    saveTiles(name + " entfernt");
    (grid.querySelector(".tileRemove") || $("tileAdd")).focus({preventScroll: true});
  };
  cover.querySelector(".tileMove").onkeydown = event => {
    const step = {ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1}[event.key];
    if (!step) return;
    event.preventDefault();
    if (moveTile(key, layout.tiles.findIndex(t => t.key === key) + step, "keys")) cover.querySelector(".tileMove").focus();
    tile.scrollIntoView({block: "nearest"});
  };
  cover.onpointerdown = event => dragTile(event, tile, cover);
  tile.append(cover);
}
function dragTile(event, tile, cover) {
  // On a touch screen, only the handle drags. Anywhere else, the finger scrolls the page.
  const handle = event.target.closest(".tileMove");
  if (event.button || !handle && (event.pointerType !== "mouse" || event.target.closest("button"))) return;
  event.preventDefault();
  handle?.focus({preventScroll: true});
  const key = tile.dataset.key, before = JSON.stringify(layout.tiles), start = tile.getBoundingClientRect();
  const grab = {x: event.clientX - start.left, y: event.clientY - start.top};
  let x = event.clientX, y = event.clientY, frame = 0, settled = 0;
  const follow = () => {
    tile.style.transform = "";
    const now = tile.getBoundingClientRect();
    tile.style.transform = "translate(" + (x - grab.x - now.left) + "px," + (y - grab.y - now.top) + "px)";
  };
  const step = () => {
    const edge = 70, speed = y < edge ? y - edge : y > innerHeight - edge ? y - innerHeight + edge : 0;
    if (speed) scrollBy(0, speed / 4);
    follow();
    const under = document.elementsFromPoint(x, y).map(e => e.closest?.(".tile")).find(t => t && t !== tile && grid.contains(t));
    // After a move, the tiles need a moment. Otherwise two of them would swap back and forth.
    if (under && Date.now() - settled > 180) {
      if (moveTile(key, layout.tiles.findIndex(t => t.key === under.dataset.key))) {
        settled = Date.now();
        follow();
      }
    }
    frame = requestAnimationFrame(step);
  };
  const move = e => { if (e.pointerId === event.pointerId) { x = e.clientX; y = e.clientY; } };
  const end = e => {
    if (e.pointerId !== event.pointerId) return;
    cancelAnimationFrame(frame);
    for (const [name, fn] of [["pointermove", move], ["pointerup", end], ["pointercancel", end]]) document.removeEventListener(name, fn);
    tile.style.transform = "";
    tile.classList.remove("dragged");
    handle?.focus({preventScroll: true});
    if (JSON.stringify(layout.tiles) !== before) saveTiles(tileName(key) + " verschoben");
  };
  tile.classList.add("dragged");
  document.addEventListener("pointermove", move);
  document.addEventListener("pointerup", end);
  document.addEventListener("pointercancel", end);
  frame = requestAnimationFrame(step);
}
function arrange(on) {
  arranging = on;
  for (const cover of grid.querySelectorAll(".tileEdit")) cover.remove();
  if (on) {
    monitors.find(b => b.getAttribute("aria-expanded") === "true")?.click();
    for (const {key} of layout.tiles) editTile(key);
  }
  grid.classList.toggle("editing", on);
  $("editBar").hidden = !on;
  $("dashEdit").hidden = on;
  $(on ? "editDone" : "dashEdit").focus({preventScroll: true});
}
$("dashEdit").onclick = () => arrange(true);
$("editDone").onclick = () => arrange(false);
$("tileReset").onclick = async () => {
  if (!await ask("Alle Kacheln wie am Anfang anordnen?", "Deine eigene Anordnung geht dabei verloren.", "Zurücksetzen", true)) return;
  layout.tiles = layout.standard.map(t => ({...t}));
  placeTiles();
  arrange(true);
  saveTiles("Standard wiederhergestellt");
};
$("tileAdd").onclick = () => {
  const left = hiddenTiles();
  show("Kachel hinzufügen", left.map(({key, name}) =>
    '<div class="entry row"><span><strong>' + esc(name) + "</strong><small>" + esc(tileInfo[key][1]) + '</small></span><button type="button" data-add="' + key + '" aria-label="' + esc(name) + ' hinzufügen">Hinzufügen</button></div>').join("") ||
    "<p>Alle Kacheln sind schon auf dem Dashboard.</p>");
  for (const button of $("modalBody").querySelectorAll("[data-add]")) button.onclick = () => {
    const {key, size} = layout.available.find(t => t.key === button.dataset.add);
    layout.tiles.push({key, size});
    placeTiles();
    editTile(key);
    saveTiles(tileName(key) + " hinzugefügt");
    button.disabled = true;
    button.textContent = "Hinzugefügt";
  };
};
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && arranging && !document.querySelector("dialog[open]")) arrange(false);
});
placeTiles();
