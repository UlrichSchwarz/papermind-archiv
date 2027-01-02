"use strict";
// Loose sheets from a continuous scan. The server proposes, the owner decides.
const sheetLevels = {
  sure: tr("Passt sehr wahrscheinlich"), likely: tr("Passt wahrscheinlich"), unsure: tr("Bitte prüfen"),
  changed: tr("Von dir geändert"), kept: tr("Bleibt, wie es ist"), single: ""
};
let sheetStand = "", sheetPlan = null, sheetOptions = {}, sheetTurn = 0;

function sheetChanges(plan) {
  const complete = group => {
    const [doc] = group.pages[0];
    return group.pages.length === plan.documents[doc].pages &&
      group.pages.every(([d, n], i) => d === doc && n === i + 1);
  };
  const groups = plan.groups.filter(group => !complete(group));
  return {groups, docs: [...new Set([...groups.flatMap(group => group.pages), ...plan.removed].map(([doc]) => doc))]};
}
// Words from the text. A complete document is known by its own title, if it has one.
const sheetText = ([doc, number]) => sheetPlan.documents[doc].labels[number - 1];
function groupText(group) {
  const [doc] = group.pages[0], {name, pages} = sheetPlan.documents[doc];
  const complete = group.pages.length === pages && group.pages.every(([d]) => d === doc);
  return (complete && name) || sheetText(group.pages[0]);
}
// What the comparison found, in words. Without a title there is nothing to arrange.
function sheetFindings(plan) {
  const blank = plan.removed.length;
  const amount = plan.groups.reduce((n, group) => n + group.pages.length, blank);
  // A document that only loses its blank sheets is neither joined nor divided.
  const groups = sheetChanges(plan).groups.filter(group => {
    const [doc] = group.pages[0];
    return group.pages.some(([d, n], i) => d !== doc || (i && n < group.pages[i - 1][1])) ||
      group.pages.length + plan.removed.filter(([d]) => d === doc).length !== plan.documents[doc].pages;
  });
  const joined = groups.filter(group => group.pages.length > 1).length;
  const title = joined ? tr("{0} für zusammengehörige Blätter", plural(joined, tr("Vorschlag"), tr("Vorschläge")))
    : groups.length ? tr("Ein Scan enthält vermutlich mehrere Dokumente")
    : blank ? plural(blank, tr("vermutlich leeres Blatt"), tr("vermutlich leere Blätter")) : "";
  return {amount, title, blank: groups.length ? blank : 0};
}
async function sheetHint(c) {
  const stand = [view, c.total, c.inbox, c.busy].join();
  if (view !== "inbox" || c.busy) {
    sheetStand = "";
    $("sheetHint").hidden = true;
    return;
  }
  if (stand === sheetStand) return;
  sheetStand = stand;
  const plan = await api("/api/sheets");
  if (sheetStand !== stand) return;
  const {amount, title, blank} = sheetFindings(plan);
  $("sheetHint").hidden = amount < 2 && !title;
  $("sheetTitle").textContent = title || tr("Keine losen Blätter erkannt");
  $("sheetInfo").textContent = tr("{0} im Eingang verglichen{1}", plural(amount, tr("gescanntes Blatt"), tr("gescannte Blätter")), blank ? tr(", {0} vermutlich leer", blank) : "");
  $("sheetOpen").classList.toggle("primary", !!title);
}
$("sheetOpen").onclick = async () => { if (await mayLeave()) openSheets(); };

async function openSheets(first = 0, options = {}) {
  const turn = ++sheetTurn;
  sheetOptions = {first, duplex: "auto", filed: false, ...options};
  show(tr("Blätter zuordnen"), "<p>" + tr("Die Blätter werden verglichen …") + "</p>", true);
  const waiting = $("modalBody").firstElementChild;
  const plan = await api("/api/sheets?" + new URLSearchParams(sheetOptions));
  if (turn !== sheetTurn || !modal.open || !waiting.isConnected) return;
  sheetPlan = plan;
  sheetPlan.touched = false;
  sheetPlan.turns = {};
  sheetPlan.opened = Date.now();
  sheetPlan.blank = new Set(plan.removed.map(sheet => sheet.join("-")));
  drawSheets();
}
// A whole document dropped on another one, page after page.
function moveGroup(from, to) {
  const groups = sheetPlan.groups, source = groups[from], target = groups[to];
  target.pages.push(...source.pages);
  Object.assign(target, {level: "changed", reasons: [], missing: []});
  groups.splice(from, 1);
  sheetPlan.touched = true;
  drawSheets();
  showGroup(target);
}
const showGroup = group => $("modalBody").querySelector('.sheetGroup[data-group="' + sheetPlan.groups.indexOf(group) + '"]')?.scrollIntoView({block: "nearest"});
// Nothing in the archive changes. The server only remembers that this proposal was wrong.
async function keepSheets(button, group) {
  const plan = sheetPlan, docs = [...new Set(group.pages.map(([doc]) => doc))];
  button.disabled = true;
  try {
    await api("/api/sheets/keep", "POST", {documents: docs});
  } finally {
    button.disabled = false;
  }
  const other = ([doc]) => !docs.includes(doc);
  for (const rest of plan.groups) {
    const pages = rest.pages.filter(other);
    if (pages.length && pages.length < rest.pages.length)
      Object.assign(rest, {level: pages.length > 1 ? "changed" : "single", reasons: [], missing: []});
    rest.pages = pages;
  }
  plan.groups = plan.groups.filter(rest => rest.pages.length);
  plan.removed = plan.removed.filter(other);
  for (const doc of docs) {
    const pages = Array.from({length: plan.documents[doc].pages}, (_, i) => [doc, i + 1]);
    plan.groups.push({pages, level: pages.length > 1 ? "kept" : "single", reasons: [], missing: []});
  }
  sheetStand = "";
  if (sheetPlan === plan && modal.open && button.isConnected) drawSheets();
  await refresh(0, 1);
  notice(tr("Alles bleibt, wie es ist. Der Vorschlag kommt nicht wieder."));
}
// The sheet leaves the proposal and stays in the archive.
async function takeOut(button, g, index) {
  const plan = sheetPlan, group = plan.groups[g], sheet = group.pages[index];
  const rest = [...new Set(group.pages.map(([doc]) => doc))].filter(doc => doc !== sheet[0]);
  button.disabled = true;
  try {
    if (rest.length) await api("/api/sheets/keep", "POST", {documents: rest, out: sheet[0]});
  } finally {
    button.disabled = false;
  }
  if (sheetPlan !== plan || !button.isConnected) return;
  moveSheet(g, index, "new");
}
function moveSheet(from, index, to, place = Infinity) {
  const groups = sheetPlan.groups, bin = {pages: sheetPlan.removed};
  const source = from === "bin" ? bin : groups[from];
  const target = to === "new" ? {pages: []} : to === "bin" ? from === "bin" ? source : bin : groups[to];
  const [sheet] = source.pages.splice(index, 1);
  if (target === source && place > index) place--;
  target.pages.splice(place, 0, sheet);
  for (const group of [source, target]) if (group !== bin)
    Object.assign(group, {level: group.pages.length > 1 ? "changed" : "single", reasons: [], missing: []});
  if (to === "new") groups.push(target);
  sheetPlan.groups = groups.filter(group => group.pages.length);
  sheetPlan.touched = true;
  drawSheets();
  const moved = $("modalBody").querySelector('[data-sheet="' + sheet.join("-") + '"] ' + (to === "bin" ? "[data-back]" : "select"));
  moved?.focus({preventScroll: true});
  if (from !== to && target !== bin) showGroup(target);
}
// At an address it already knows, the browser would show the page as it lay before.
const sheetFresh = (doc, number) => "?opened=" + sheetPlan.opened + "&turn=" + (sheetPlan.turns[doc + "-" + number] ?? "");
function sheetTile(group, g, index, names) {
  const [doc, number] = group.pages[index], bin = g === "bin", many = !bin && group.pages.length > 1;
  const name = "D-" + doc + (sheetPlan.documents[doc].pages > 1 ? " · " + tr("Seite {0}", number) : "");
  const targets = names.map((label, i) => label && i !== g ? '<option value="' + i + '">' + esc([label, groupText(sheetPlan.groups[i])].filter(Boolean).join(" · ")) + "</option>" : "").join("");
  return '<div class="sheet" draggable="true" data-group="' + g + '" data-index="' + index + '" data-sheet="' + doc + "-" + number + '">' +
    '<button type="button" class="sheetImage" aria-label="' + tr("{0} vergrößern", esc(name)) + '"><img alt="" loading="lazy" draggable="false" src="' +
    base(doc) + "/file/preview-" + number + sheetFresh(doc, number) + '&small=true"></button><small title="' + esc(sheetPlan.documents[doc].title) + '">' + esc(name) + "</small>" +
    (sheetText([doc, number]) ? '<span class="sheetText" title="' + esc(sheetText([doc, number])) + '">' + esc(sheetText([doc, number])) + "</span>" : "") +
    (bin && sheetPlan.blank.has(doc + "-" + number) ? '<small class="sheetBlank">' + tr("Vermutlich leer") + "</small>" : "") +
    '<div class="inline">' + (bin ? "" :
      '<button type="button" data-turn="-90" title="' + tr("Nach links drehen") + '" aria-label="' + tr("{0} nach links drehen", esc(name)) + '">↶</button>' +
      '<button type="button" data-turn="90" title="' + tr("Nach rechts drehen") + '" aria-label="' + tr("{0} nach rechts drehen", esc(name)) + '">↷</button>') + (many
      ? '<button type="button" data-step="-1" aria-label="' + tr("{0} nach vorn", esc(name)) + '" title="' + tr("Weiter nach vorn") + '"' + (index ? "" : " disabled") + ">←</button>" +
        '<button type="button" data-step="1" aria-label="' + tr("{0} nach hinten", esc(name)) + '" title="' + tr("Weiter nach hinten") + '"' + (index < group.pages.length - 1 ? "" : " disabled") + ">→</button>" : "") +
    '<select aria-label="' + tr("{0} verschieben", esc(name)) + '"><option value="">' + tr("Verschieben") + "</option>" + targets +
    (bin ? '<option value="new">' + tr("Eigenes Dokument") + "</option>" : "") + "</select>" +
    (bin ? '<button type="button" data-back aria-label="' + tr("{0} zurückholen", esc(name)) + '">' + tr("Zurückholen") + "</button>"
      : (many ? '<button type="button" data-out title="' + tr("Gehört nicht dazu. Das Blatt bleibt im Archiv.") + '" aria-label="' + tr("{0} herausnehmen", esc(name)) + '">' + tr("Herausnehmen") + "</button>" : "") +
        '<button type="button" class="danger" data-remove title="' + tr("Das Blatt verlässt das Archiv und liegt danach im Papierkorb.") + '" aria-label="' + tr("{0} in den Papierkorb", esc(name)) + '">' + tr("Papierkorb") + "</button>") + "</div></div>";
}
function drawSheets() {
  const {documents, removed, skipped} = sheetPlan, body = $("modalBody"), top = body.scrollTop;
  const {groups: changed, docs} = sheetChanges(sheetPlan);
  // Open proposals first. What already is a document of its own needs no decision.
  const rank = group => group.pages.length < 2 ? 1 : changed.includes(group) ? 0 : 2;
  const groups = sheetPlan.groups.sort((a, b) => rank(a) - rank(b));
  let count = 0;
  // Single sheets can be a target too and are named after their scan.
  const names = groups.map(group => group.pages.length > 1 ? tr("Dokument {0}", ++count)
    : tr("Blatt D-{0}", group.pages[0][0]) + (documents[group.pages[0][0]].pages > 1 ? " · " + tr("Seite {0}", group.pages[0][1]) : ""));
  const tiles = (group, g) => group.pages.map((_, i) => sheetTile(group, g, i, names)).join("");
  const choice = (group, g) => {
    const own = [...new Set(group.pages.map(([doc]) => doc))];
    return '<div class="sheetJoin"><small><b>' + tr("Speichern:") + "</b> " + tr("Die {0} Blätter werden ein Dokument. Die alten Scans kommen in den Papierkorb.", group.pages.length) +
      "<br><b>" + (own.length > 1 ? tr("Einzeln behalten:") : tr("Nicht aufteilen:")) + "</b> " + tr("Alles bleibt, wie es ist. Der Vorschlag kommt nicht wieder.") +
      "<br><b>" + tr("Herausnehmen") + ":</b> " + tr("Gehört nicht dazu. Das Blatt bleibt im Archiv.") +
      "<br><b>" + tr("Papierkorb") + ":</b> " + tr("Das Blatt verlässt das Archiv und liegt danach im Papierkorb.") +
      '</small><button type="button" data-keep="' + g + '">' + (own.length > 1 ? tr("Einzeln behalten") : tr("Scan nicht aufteilen")) +
      '</button><button type="button" class="primary" data-join="' + g + '">' + tr("Als ein Dokument speichern") + "</button></div>";
  };
  const cards = wanted => groups.map((group, g) => rank(group) !== wanted ? "" :
    '<section class="sheetGroup" data-group="' + g + '" aria-label="' + names[g] + '"><div class="row sheetHandle" draggable="true" title="' + tr("Auf ein anderes Dokument ziehen") + '"><h3>' +
    names[g] + " · " + tr("{0} Blätter", group.pages.length) + '</h3><span class="sheetLevel" data-level="' + group.level + '">' + sheetLevels[group.level] + "</span></div>" +
    (groupText(group) ? '<strong class="sheetName">' + esc(groupText(group)) + "</strong>" : "") +
    (group.reasons.length ? '<details class="sheetWhy"><summary>' + tr("Warum?") + "</summary><small>" + esc(tr("Erkannt an: {0}", group.reasons.map(said).join(", "))) + "</small></details>" : "") +
    (group.missing.length ? '<small class="warn">' + esc(tr("Seite {0} fehlt vermutlich", group.missing.join(", "))) + "</small>" : "") +
    '<div class="sheetRow">' + tiles(group, g) + "</div>" + (wanted ? "" : choice(group, g)) + "</section>").join("");
  const single = groups.map((group, g) => group.pages.length < 2 ? tiles(group, g) : "").join("");
  const gone = removed.map((_, i) => sheetTile({pages: removed}, "bin", i, names)).join("");
  const parts = [];
  if (changed.length) parts.push(plural(changed.length, tr("neues Dokument"), tr("neue Dokumente")));
  if (removed.length) parts.push(tr("{0} in den Papierkorb", plural(removed.length, tr("Blatt"), tr("Blätter"))));
  if (docs.length) parts.push(docs.length === 1 ? tr("alter Scan im Papierkorb") : tr("alte Scans im Papierkorb"));
  body.innerHTML =
    "<p>" + tr("Gehören die Blätter zusammen? Dann speichere sie als ein Dokument. Sonst behalte sie einzeln. Fehlt ein Vorschlag, ziehe ein Blatt auf das andere.") + "</p>" +
    '<div class="inline sheetOptions"><label class="check"><input type="checkbox" id="sheetDuplex"' + (sheetPlan.duplex ? " checked" : "") +
    ">" + tr("Beidseitig gescannt") + '</label><label class="check"><input type="checkbox" id="sheetFiled"' + (sheetOptions.filed ? " checked" : "") +
    ">" + tr("Auch automatisch Abgelegtes (7 Tage)") + "</label></div>" +
    (skipped ? '<p class="warning">' + tr("{0} nicht in diesen Durchgang. Es werden höchstens 200 verglichen.", plural(skipped, tr("weiteres Blatt passt"), tr("weitere Blätter passen"))) + "</p>" : "") +
    (groups.length || removed.length ? "" : empty(tr("Keine gescannten Blätter im Eingang"), tr("Neue Scans erscheinen hier nach der Texterkennung."))) +
    cards(0) + (single ? "<section><h3>" + tr("Einzelne Blätter") + '</h3><div class="sheetRow">' + single + "</div></section>" : "") + cards(2) +
    (gone ? '<section class="sheetGroup sheetBin" data-group="bin" aria-label="' + tr("Kommen in den Papierkorb") + '"><div class="row"><h3>' +
      tr("Kommen in den Papierkorb") + " · " + plural(removed.length, tr("Blatt"), tr("Blätter")) + "</h3></div><small>" + tr("Diese Blätter verlassen das Archiv. Im Papierkorb bleibt der alte Scan erhalten, dort kannst du ihn wiederherstellen.") + "</small>" +
      '<div class="sheetRow">' + gone + '</div><div class="sheetJoin"><button type="button" class="danger" id="binSheets">' + tr("Jetzt in den Papierkorb") + "</button></div></section>" : "") +
    '<div class="row sheetFooter"><small aria-live="polite">' + (parts.join(" · ") || tr("Keine Änderung")) + '</small><button type="button" class="primary" id="applySheets"' + (docs.length ? "" : " disabled") + ">" + tr("Alle übernehmen") + "</button></div>";
  body.scrollTop = top;
  bindSheets(body, changed, docs);
}
function bindSheets(body, changed, docs) {
  const {groups, documents, removed} = sheetPlan;
  const place = value => value === "bin" ? value : Number(value);
  const pages = value => value === "bin" ? removed : groups[value]?.pages;
  const again = async () => {
    if (sheetPlan.touched && !await ask(tr("Trotzdem neu vergleichen?"), tr("Deine Änderungen an der Zuordnung gehen verloren."), tr("Neu vergleichen"), true)) return drawSheets();
    openSheets(sheetOptions.first, {filed: $("sheetFiled").checked, duplex: $("sheetDuplex").checked ? "yes" : "no"});
  };
  $("sheetDuplex").onchange = $("sheetFiled").onchange = again;
  for (const tile of body.querySelectorAll(".sheet")) {
    const g = place(tile.dataset.group), index = Number(tile.dataset.index), [doc, number] = pages(g)[index];
    tile.querySelector("select").onchange = e => moveSheet(g, index, e.target.value === "new" ? "new" : Number(e.target.value));
    for (const button of tile.querySelectorAll("[data-step]"))
      button.onclick = () => moveSheet(g, index, g, button.dataset.step < 0 ? index - 1 : index + 2);
    tile.querySelector("[data-remove]")?.addEventListener("click", () => moveSheet(g, index, "bin"));
    tile.querySelector("[data-out]")?.addEventListener("click", e => takeOut(e.currentTarget, g, index));
    tile.querySelector("[data-back]")?.addEventListener("click", () => moveSheet(g, index, "new"));
    tile.querySelector(".sheetImage").onclick = e => zoomSheet(e.currentTarget, doc, number);
    tile.ondragstart = e => {
      e.dataTransfer.setData("text/plain", g + "-" + index);
      e.dataTransfer.effectAllowed = "move";
    };
  }
  for (const handle of body.querySelectorAll(".sheetHandle")) handle.ondragstart = e => {
    e.dataTransfer.setData("text/plain", handle.parentElement.dataset.group + "-all");
    e.dataTransfer.effectAllowed = "move";
  };
  for (const area of body.querySelectorAll(".sheetGroup, .sheet")) {
    area.ondragover = e => { e.preventDefault(); area.classList.add("over"); };
    area.ondragleave = () => area.classList.remove("over");
    area.ondrop = e => {
      e.preventDefault();
      e.stopPropagation();
      area.classList.remove("over");
      const whole = /^(\d+)-all$/.exec(e.dataTransfer.getData("text/plain"));
      if (whole) {
        if (area.dataset.group !== "bin" && area.dataset.group !== whole[1] && groups[whole[1]]) moveGroup(Number(whole[1]), Number(area.dataset.group));
        return;
      }
      const match = /^(\d+|bin)-(\d+)$/.exec(e.dataTransfer.getData("text/plain"));
      if (!match) return;
      const from = place(match[1]), index = Number(match[2]), to = place(area.dataset.group);
      if (!pages(from)?.[index] || (from === "bin" && to === "bin") || (from === to && index === Number(area.dataset.index))) return;
      // A sheet dropped on a single one follows it. Inside a document it takes that place.
      moveSheet(from, index, to, area.dataset.index === undefined || pages(to).length < 2 ? Infinity : Number(area.dataset.index));
    };
  }
  $("applySheets").onclick = e => applySheets(e.currentTarget, changed, removed, docs);
  for (const button of body.querySelectorAll("[data-join]"))
    button.onclick = () => joinSheets(button, groups[Number(button.dataset.join)]);
  for (const button of body.querySelectorAll("[data-keep]"))
    button.onclick = () => keepSheets(button, groups[Number(button.dataset.keep)]);
  if ($("binSheets")) $("binSheets").onclick = e => joinSheets(e.currentTarget, {pages: removed});
  for (const button of body.querySelectorAll("[data-turn]")) button.onclick = () => turnLoose(button);
}
// A scan is divided completely or not at all. So everything that shares a scan is done together.
function sheetFamily(plan, group) {
  const docs = new Set(group.pages.map(([doc]) => doc));
  let family = [group];
  for (let size = 0; size !== docs.size;) {
    size = docs.size;
    family = plan.groups.filter(other => other.pages.some(([doc]) => docs.has(doc)));
    for (const other of family) for (const [doc] of other.pages) docs.add(doc);
  }
  return {groups: family, docs: [...docs], removed: plan.removed.filter(([doc]) => docs.has(doc))};
}
async function joinSheets(button, group) {
  const {groups, docs, removed} = sheetFamily(sheetPlan, group);
  if (groups.length > 1 && !await ask(tr("Alle {0} Dokumente übernehmen?", groups.length),
    tr("In diesem Scan stecken noch andere Dokumente. Es entstehen {0} Dokumente auf einmal, so wie sie hier stehen.", groups.length), tr("Übernehmen"))) return;
  return applySheets(button, groups, removed, docs, true);
}
// The turned preview is stored at once. The new document takes it over.
async function turnLoose(button) {
  const [doc, number] = button.closest(".sheet").dataset.sheet.split("-"), file = base(doc) + "/file/preview-" + number;
  button.disabled = true;
  try {
    const {angle} = await api(base(doc) + "/pages/" + number + "/rotate", "POST",
      {version: sheetPlan.documents[doc].version, degrees: Number(button.dataset.turn)});
    sheetPlan.turns[doc + "-" + number] = angle;
    const known = turned.get(Number(doc));
    if (known) Object.assign(known, {saved: {...known.saved, [number]: angle}, open: {...known.open, [number]: 0}});
    for (const image of document.images)
      if (image.getAttribute("src")?.split("?")[0] === file) image.src = file + sheetFresh(doc, number) + "&small=true";
  } finally {
    button.disabled = false;
  }
}
async function applySheets(button, groups, removed, docs, stay = false) {
  const body = $("modalBody"), plan = sheetPlan, label = button.textContent;
  button.disabled = true;
  button.textContent = groups.length ? tr("Wird gespeichert …") : tr("Wird gelöscht …");
  body.inert = true;
  try {
    const result = await api("/api/sheets", "POST", {
      revisions: Object.fromEntries(docs.map(doc => [doc, plan.documents[doc].revision])),
      groups: groups.map(group => group.pages), removed,
    });
    plan.groups = plan.groups.filter(group => !group.pages.some(([doc]) => docs.includes(doc)));
    plan.removed = plan.removed.filter(([doc]) => !docs.includes(doc));
    if (modal.open && button.isConnected) {
      if (stay && plan.groups.length) drawSheets();
      else modal.close();
    }
    sheetStand = "";
    await refresh(0, 1);
    notice(result.created.length
      ? tr("{0} im Eingang. Die Texterkennung läuft.", plural(result.created.length, tr("neues Dokument"), tr("neue Dokumente")))
      : tr("Gelöscht. {0} im Papierkorb.", docs.length === 1 ? tr("Der bisherige Scan liegt") : tr("Die bisherigen Scans liegen")));
  } finally {
    body.inert = false;
    if (button.isConnected) {
      button.disabled = false;
      button.textContent = label;
    }
  }
}
function zoomSheet(origin, doc, number) {
  const zoom = document.createElement("button");
  zoom.type = "button";
  zoom.className = "sheetZoom";
  zoom.setAttribute("aria-label", tr("Vergrößerung schließen"));
  zoom.innerHTML = '<img alt="' + tr("D-{0} Seite {1}", doc, number) + '" src="' + base(doc) + "/file/preview-" + number + sheetFresh(doc, number) + '">';
  const close = () => { zoom.remove(); origin.focus({preventScroll: true}); };
  zoom.onclick = close;
  zoom.onkeydown = e => {
    if (e.key !== "Escape") return;
    e.preventDefault();
    close();
  };
  modal.append(zoom);
  zoom.focus();
}
