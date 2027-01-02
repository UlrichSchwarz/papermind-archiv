"use strict";
const $ = (id) => document.getElementById(id);
const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const fmt = (v) => (v ? showDay(v) : tr("Ohne Datum"));
const berlinDate = new Intl.DateTimeFormat(locale, {...dayFormat.resolvedOptions(), timeZone: "Europe/Berlin"});
function resultDate(item) {
  if (!filter.sort.value.startsWith("imported_")) return fmt(item.day);
  const stamp = new Date(item.imported);
  return Number.isFinite(stamp.getTime()) ? tr("Eingang {0}", berlinDate.format(stamp)) : tr("Ohne Eingangsdatum");
}
const opts = (items) =>
  items
    .map((x) => '<option value="' + esc(x) + '">' + esc(x) + "</option>")
    .join("");
const form = $("filters"),
  filter = form.elements,
  modal = $("modal");
const archiveName = $("heading").textContent;
const names = {
  title: tr("Titel"),
  party: tr("Absender"),
  kind: tr("Typ"),
  day: tr("Dokumentdatum"),
  reference: tr("Referenz"),
  amount: tr("Betrag"),
  currency: tr("Währung"),
  due: tr("Fälligkeit"),
  tags: tr("Tags"),
};
const stages = {
  queued: tr("Wartet auf Erkennung"),
  working: tr("Erkennung läuft"),
  quarantine: tr("Verarbeitung gesperrt"),
  error: tr("Prüfung erforderlich"),
};
const linked = () => location.hash.match(/^#doc-(\d+)(?:-page-(\d+))?$/);
const initial = linked();
let view = location.hash === "#galerie" ? "gallery" : location.hash === "#dashboard" ? "dashboard" : location.hash === "#kurzfassungen" ? "summaries" : location.hash === "#fotos" ? "photos" : "all",
  current = Number(initial?.[1]) || 0,
  page = Number(initial?.[2]) || 1,
  offset = 0,
  activeFilter = null,
  cause = "",
  catalog,
  doc,
  result,
  editing = false,
  unsaved = false,
  saved = 0,
  request = 0,
  selection = 0,
  messageTimer,
  debounce;
// Only German writes a noun after a number with a capital letter. Abbreviations like PDF stay as they are.
const inLine = word => LANGUAGE === "de" ? word : word.replace(/^\p{Lu}(?=\p{Ll})/u, first => first.toLowerCase());
const plural = (n, one, many) => n + " " + inLine(n === 1 ? one : many);
async function mayLeave() {
  if (unsaved && !await ask(tr("Ungespeicherte Änderungen verwerfen?"), tr("Was du eingetragen hast, geht dabei verloren."), tr("Verwerfen"), true)) return false;
  unsaved = false;
  return true;
}
window.addEventListener("beforeunload", (e) => {
  if (unsaved) e.preventDefault();
});
function failure(message, technical = "") {
  return Object.assign(Error(message), { technical });
}
function describe(target, message, technical) {
  target.textContent = message;
  if (!technical) return;
  const box = document.createElement("details"), title = document.createElement("summary");
  title.textContent = tr("Technische Details");
  box.className = "technical";
  box.append(title, technical);
  target.append(box);
}
function helpBox({title, what, step}) {
  return '<div class="helpBox"><strong>'+esc(title)+'</strong>'+(what ? '<p>'+esc(what)+'</p>' : "")+
    (step ? "<p>" + tr("<b>Was du tun kannst</b> {0}", esc(step)) + "</p>" : "")+'</div>';
}
// Few plain words first. The explanation is in the details, which stay open across refreshes.
function explainPanel(target, problems, technical, brief = "") {
  // What the tile itself shows as soon as it is larger.
  const tile = {backupDetails: "backupMore", updateDetails: "updateMore"}[target.id];
  if (tile) fill(tile, problems.slice(0, 2).map(({title}) => '<p class="attention">' + esc(title) + "</p>").join("") + brief);
  const open = target.querySelector(":scope > details")?.open;
  target.innerHTML = problems.map(({title, step}) => helpBox({title, step})).join("")+brief+
    "<details" + (open?" open":"") + "><summary>" + tr("Details") + "</summary>"+
    problems.map(({what}) => '<p>'+esc(what)+'</p>').join("") + technical + "</details>";
}
function notice(message, technical) {
  clearTimeout(messageTimer);
  if (modal.open) {
    let err = $("error");
    if (!err) {
      err = document.createElement("p");
      err.id = "error";
      err.className = "warning";
      $("modalBody").prepend(err);
    }
    describe(err, message, technical);
    return;
  }
  const toast = $("toast");
  describe(toast, message, technical);
  toast.hidden = false;
  const hide = () => {
    if (toast.querySelector("details[open]")) messageTimer = setTimeout(hide, 5000);
    else toast.hidden = true;
  };
  messageTimer = setTimeout(hide, technical ? 15000 : 5000);
}
window.addEventListener("unhandledrejection", (e) =>
  notice(
    e.reason?.technical !== undefined
      ? e.reason.message
      : tr("Das hat nicht geklappt. Lade die Seite neu und versuche es noch einmal."),
    e.reason?.technical ?? String(e.reason?.message || e.reason || ""),
  ),
);
async function api(url, method = "GET", body, transport = fetch) {
  const headers = {
    "X-CSRF": document.querySelector("meta[name=csrf]").content,
  };
  if (body && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const r = await transport(url, { headers, method, body }).catch((e) => {
    throw failure(
      tr("Papermind ist gerade nicht erreichbar. Prüfe deine Netzwerkverbindung und versuche es in einigen Minuten noch einmal."),
      method + " " + url.split("?")[0] + " · " + e.message,
    );
  });
  if (r.status === 401) {
    if (unsaved)
      throw failure(tr("Deine Sitzung ist abgelaufen. Kopiere deine Eingaben aus dem Formular, lade die Seite neu und melde dich an."));
    location.href = "/login";
    throw failure(tr("Bitte erneut anmelden."));
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok)
    throw failure(
      r.status >= 500 && !data.detail
        ? tr("In Papermind ist ein Fehler aufgetreten. Versuche es in einigen Minuten noch einmal.")
        : typeof data.detail === "string"
          ? said(data.detail)
          : tr("Eine Eingabe passt nicht. Prüfe deine Angaben und versuche es noch einmal."),
      said(data.technical) || (typeof data.detail === "string" ? "" : "HTTP " + r.status + " · " + method + " " + url.split("?")[0]),
    );
  return data;
}
function show(title, html, wide = false) {
  modal.classList.toggle("wide", wide);
  $("modalTitle").textContent = title;
  $("modalBody").innerHTML = html;
  if (!modal.open) {
    modal.showModal();
    $("modalBody").scrollTop = 0;
    $("close").focus({preventScroll:true});
  }
}
$("close").onclick = () => modal.close();
modal.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !e.isComposing && !e.defaultPrevented) {
    e.preventDefault();
    modal.close();
  }
});
$("logout").onclick = async () => {
  await api("/logout", "POST");
  location.href = "/login";
};
const base = (id) => "/api/documents/" + id;
async function info() {
  catalog = await api("/api/catalog");
  const c = catalog;
  $("problems").hidden = !c.problems.length || view !== "inbox";
  $("problems").innerHTML = c.problems
    .map(p=>"<div><strong>" + esc(p.name) + "</strong><p>" + esc(said(p.help)) + "</p><details><summary>" + tr("Technische Details") + "</summary>" + esc(said(p.reason)) + "</details></div>")
    .join("");
  sheetHint(c);
  inboxWhy(c);
  $("repeatInbox").hidden = view !== "inbox" || !c.repeatable;
  $("askInbox").hidden = view !== "inbox" || !c.ask.count;
  $("fileInbox").hidden = view !== "inbox" || !c.ready;
  $("count").textContent = c.inbox + c.problems.length;
  $("count").hidden = !c.inbox && !c.problems.length;
  $("review").hidden = view === "inbox" || (!c.inbox && !c.problems.length);
  $("summary").innerHTML =
    (c.total === 1 ? tr("1 Dokument") : tr("{0} Dokumente", c.total)) +
    (c.inbox + c.problems.length
      ? ' &nbsp;·&nbsp; <span class="warn">' +
        tr("{0} zur Prüfung", c.inbox + c.problems.length) + "</span>"
      : " · " + tr("Alles abgelegt"));
  if (view === "inbox") inboxSummary(c);
  $("summaries").hidden = !c.summaries;
  $("summaries").setAttribute("aria-pressed", view === "summaries");
  $("photos").hidden = !c.photos;
  $("photos").setAttribute("aria-pressed", view === "photos");
  $("metrics").hidden = view !== "dashboard";
  form.hidden = view === "dashboard";
  document.querySelector(".stage").hidden = form.hidden || view === "gallery";
  $("galleryPanel").hidden = view !== "gallery";
  $("gallery").setAttribute("aria-pressed", view === "gallery");
  $("dashboard").setAttribute("aria-pressed", view === "dashboard");
  $("heading").textContent = view === "gallery" ? tr("Galerie") : view === "dashboard" ? tr("Dashboard") :
    view === "summaries" ? tr("Kurzfassungen") : view === "photos"
      ? tr("Fotos")
      : view === "inbox"
        ? tr("Eingang")
        : archiveName;
  showProgress(c.busy);
  $("search").setAttribute("aria-pressed", view === "all" && !activeFilter);
  renderPresets();
  $("inbox").setAttribute("aria-pressed", view === "inbox");
  for (const [key, id] of [
    ["party", "parties"],
    ["kind", "kinds"],
    ["tag", "tags"],
  ])
    $(id).innerHTML = opts(
      c.labels.filter((v) => v.category === key).map((v) => v.name),
    );
  const year = filter.year.value;
  filter.year.innerHTML =
    '<option value="">' + tr("Alle") + '</option><option value="unknown">' + tr("Datum unbekannt") + "</option>" +
    opts(c.years);
  filter.year.value = year;
  $("favorites").replaceChildren();
  for (const t of c.labels.filter((v) => v.category === "tag" && v.favorite)) {
    let b = document.createElement("button");
    b.innerHTML = '<i class="dot"></i>' + esc(t.name);
    b.setAttribute("aria-pressed", filter.tag.value === t.name);
    b.onclick = () => {
      const name = filter.tag.value === t.name ? "" : t.name;
      reset(searchView(), name);
    };
    $("favorites").append(b);
  }
}
function empty(text, desc) {
  return '<div class="empty"><h2>' + esc(text) + "</h2>" + esc(desc) + "</div>";
}
// A background call names the selection it started from. It must not replace what the user does meanwhile.
async function load(id = 0, focusPage = 0, background = 0) {
  const n = ++request;
  if(view==="dashboard"){
    // While the page opens, both reports are already on their way.
    if(!earlyReport)securityStatus();
    selection++;
    history.replaceState(null,"","#dashboard");
    return dashboard();
  }
  const params = new URLSearchParams(new FormData(form));
  if (activeFilter) {
    params.set("period", activeFilter.period);
    params.set("basis", activeFilter.basis);
    for(const key of ["focus","imported_on"])if(activeFilter[key])params.set(key,activeFilter[key]);
  }
  params.set("view", view);
  if (view === "inbox" && cause) params.set("cause", cause);
  params.set("offset", offset);
  const r = await api("/api/documents?" + params);
  if (n !== request) return;
  result = r;
  if (view === "gallery") {
    if (offset && offset >= r.total) {
      offset = Math.max(0, Math.floor((r.total-1)/50)*50);
      return load();
    }
    return drawGallery(r);
  }
  const filtered = !!activeFilter || [...new FormData(form).values()].some(Boolean);
  $("listTitle").textContent = view === "inbox" && cause ? causeTexts[cause][0] : filtered
    ? tr("Suchergebnisse")
    : view === "inbox"
      ? tr("Zur Prüfung")
      : view === "photos"
        ? tr("Mit Bildbeschreibung")
        : view === "summaries" ? tr("Mit Zusammenfassung") : tr("Zuletzt importiert");
  $("total").textContent = r.total;
  $("paging").hidden = r.total <= 50;
  $("prev").disabled = !offset;
  $("next").disabled = offset + 50 >= r.total;
  const list = $("list");
  list.replaceChildren();
  for (const d of r.items) {
    const b = document.createElement("button");
    b.className = "item";
    b.dataset.id = d.id;
    const label =
      said(d.review_label) || stages[d.job] ||
      (d.state === "held"
        ? tr("Zurückgestellt")
        : d.state === "inbox"
          ? tr("Unbestätigt")
          : "");
    b.innerHTML =
      "<strong>" +
      esc(d.title) +
      "</strong><small>" +
      esc(
        [view === "photos" ? "D-" + d.id : d.party, resultDate(d)]
          .filter(Boolean)
          .join(" · "),
      ) +
      "</small>" +
      (label ? '<small class="warn">' + esc(label) + "</small>" : "") +
      (d.snippet
        ? '<div class="snippet">' +
          (d.page ? tr("S. {0}", d.page) : tr("Alttext")) +
          " · " +
          esc(d.snippet) +
          "</div>"
        : "");
    if (view === "photos" && d.thumbnail) {
      const thumb = document.createElement("img");
      thumb.className = "thumb";
      thumb.alt = "";
      thumb.loading = "lazy";
      thumb.src = pageImage(d.id, 1, true);
      b.prepend(thumb);
    }
    b.onclick = async () => { if (await mayLeave()) openDoc(d.id, d.page || 1, true); };
    list.append(b);
  }
  if (!r.items.length)
    list.innerHTML = empty(
      view === "inbox" && !filtered && !catalog.problems.length
        ? tr("Alles erledigt")
        : tr("Keine Treffer"),
      filtered ? tr("Suchbegriff oder Filter ändern.") : "",
    );
  if (unsaved || (background && (editing || modal.open || background !== selection))) return;
  const target =
    r.items.find((d) => d.id === id) ||
    (id && !filtered && view === "all" ? null : r.items[0]);
  if (target)
    await openDoc(
      target.id,
      focusPage && target.id === id ? focusPage : target.page || 1,
      false,
      background,
    );
  else if (id && !filtered && view === "all")
    await openDoc(id, focusPage || 1, false, background);
  else {
    selection++;
    current = 0;
    doc = null;
    $("detail").classList.remove("checking");
    $("detail").innerHTML = empty(
      catalog.total ? tr("Kein Dokument ausgewählt") : tr("Das Archiv ist leer"),
      catalog.total
        ? tr("Wähle einen Treffer für die Vorschau.")
        : tr("Importiere ein PDF, E-Mail, Office, Text oder Bild, um zu beginnen."),
    );
  }
}
async function refresh(id = current, p = page, background = 0) {
  await info();
  await load(id, p, background);
}
function searchView() { return view === "gallery" ? "gallery" : "all"; }
async function reset(next, tag = "", preset = null) {
  if (!await mayLeave()) return;
  if (next === "gallery" || view === "gallery") {
    selection++;
    current = 0;
    history.replaceState(null,"", next === "gallery" ? "#galerie" : location.pathname);
  }
  clearMarked();
  activeFilter = preset;
  clearTimeout(debounce);
  if(next==="dashboard") { current=0; sample=null; }
  else if(view==="dashboard" && next!=="gallery") history.replaceState(null,"",location.pathname);
  view = next;
  offset = 0;
  editing = false;
  form.reset();
  filter.tag.value = tag;
  if (preset) for (const key of ["q","tag","party","kind","sort"]) filter[key].value = preset[key] ?? "";
  const expand = !!(preset && (preset.tag || preset.party || preset.kind));
  $("filterRow").hidden = !expand;
  $("filterButton").setAttribute("aria-expanded", expand);
  return refresh(0, 1);
}
$("summaries").onclick = () => reset("summaries");
$("photos").onclick = () => reset("photos");
$("inbox").onclick = $("review").onclick = () => reset("inbox");
$("search").onclick = async () => {
  await reset("all");
  filter.q.focus();
};
async function turnPage(step) {
  const before = offset, shown = result;
  offset = Math.max(0, offset + step);
  $("prev").disabled = $("next").disabled = true;
  try {
    await load();
  } catch (error) {
    // The list may have arrived even though opening its first document failed.
    if (result === shown) {
      offset = before;
      $("prev").disabled = !before;
      $("next").disabled = false;
    }
    throw error;
  }
}
$("prev").onclick = () => turnPage(-50);
$("next").onclick = () => turnPage(50);
$("filterButton").onclick = () => {
  $("filterRow").hidden = !$("filterRow").hidden;
  $("filterButton").setAttribute("aria-expanded", !$("filterRow").hidden);
};
form.onsubmit = (e) => {
  e.preventDefault();
  clearTimeout(debounce);
  load();
};
form.oninput = e => {
  if (view === "gallery" && e.target !== filter.sort) clearMarked();
  clearTimeout(debounce);
  offset = 0;
  debounce = setTimeout(() => {
    if (!unsaved) editing = false;
    load();
  }, 180);
};
form.querySelector("[type=reset]").onclick = (e) => {
  e.preventDefault();
  reset(view);
};
function nav() {
  return (
    '<div class="inline pageNav"><button id="backPage" aria-label="' + tr("Vorige Seite") + '" ' +
    (page <= 1 ? "disabled" : "") +
    ">‹</button><small>" +
    tr("Seite {0} von {1}", page, doc.pages.length) + '</small><button id="nextPage" aria-label="' + tr("Nächste Seite") + '" ' +
    (page >= doc.pages.length ? "disabled" : "") +
    ">›</button></div>"
  );
}
function evidence(text) {
  const words = filter.q.value.normalize("NFKC").trim().split(/\s+/).filter(Boolean);
  const lines = text.normalize("NFKC")
    .split(/\n+/)
    .map((v) => v.trim())
    .filter(Boolean);
  let pos = lines.findIndex((line) =>
    words.some((w) => line.toLowerCase().includes(w.toLowerCase())),
  );
  if (pos < 0)
    pos = lines.findIndex((line) => /gesamtbetrag|rechnungsbetrag/i.test(line));
  if (pos < 0) pos = 0;
  const line = lines[pos] || "";
  const word = words.find((w) => line.toLowerCase().includes(w.toLowerCase()));
  const found = word ? line.toLowerCase().indexOf(word.toLowerCase()) : 0;
  const start = Math.max(0, found - 50);
  let match = esc(line.slice(start, start + 170));
  if (word)
    match =
      esc(line.slice(start, found)) +
      "<mark>" +
      esc(line.slice(found, found + word.length)) +
      "</mark>" +
      esc(
        line.slice(
          found + word.length,
          Math.max(found + word.length, start + 170),
        ),
      );
  let before = lines[pos - 1] || "";
  let after = pos === 0 ? lines.slice(1, 3).join(" · ") : "";
  return (
    (before
      ? '<span class="context">' + esc(before.slice(-110)) + "</span>"
      : "") +
    (start ? "… " : "") +
    match +
    (start + 170 < line.length ? " …" : "") +
    (after
      ? '<span class="context">' + esc(after.slice(0, 110)) + "</span>"
      : "")
  );
}
// How each page lies: "saved" comes from the server, "open" is turned here but not saved yet.
const turned = new Map();
function remember(d) {
  const known = turned.get(d.id), same = known?.version === d.version;
  turned.set(d.id, {version: d.version, job: d.job, saved: {...d.turns}, open: same ? known.open : {}, done: same ? known.done : {}});
  return d;
}
const around = angle => (angle % 360 + 360) % 360;
// The address names version and angle. At the same address the browser would show the picture it already has.
function pageImage(id, number, small = false) {
  const known = turned.get(id), query = new URLSearchParams(small ? {small} : {});
  if (known) {
    query.set("version", known.version);
    // Overviews show what is saved, the page itself also what is still being tried out.
    query.set("angle", around((known.saved[number] || 0) + (small ? 0 : known.open[number] || 0)));
  }
  return base(id) + "/file/preview-" + number + (query.size ? "?" + query : "");
}
// The room for saving is always reserved, so the two arrows never move under the pointer.
function turnButtons(id, number) {
  return '<div class="inline turns" role="group" data-sheet="' + id + "-" + number + '" aria-label="' + tr("Seite drehen") + '">' +
    '<span class="turnSlot"><button type="button" class="primary" data-save>' + tr("Ausrichtung speichern") + '</button>' +
    '<span class="turnState" role="status"><span></span> <button type="button" class="link" data-read title="' + tr("Liest den Text aus der gedrehten Seite") + '">' + tr("Text neu lesen") + "</button></span></span>" +
    '<button type="button" data-turn="-90" title="' + tr("90° nach links drehen") + '" aria-label="' + tr("90° nach links drehen") + '">↶</button>' +
    '<button type="button" data-turn="90" title="' + tr("90° nach rechts drehen") + '" aria-label="' + tr("90° nach rechts drehen") + '">↷</button></div>';
}
// The same page can be open in several places, for example in the form and enlarged above it.
function drawTurns(id, number) {
  const known = turned.get(id), file = base(id) + "/file/preview-" + number;
  for (const img of document.images) {
    const [path, query] = (img.getAttribute("src") || "").split("?");
    if (path !== file) continue;
    const src = pageImage(id, number, new URLSearchParams(query).has("small"));
    if (img.getAttribute("src") !== src) img.src = src;
  }
  const open = !!known.open[number], outdated = !!known.saved[number];
  const reading = ["queued", "working"].includes(known.job);
  for (const controls of document.querySelectorAll('.turns[data-sheet="' + id + "-" + number + '"]')) {
    const save = controls.querySelector("[data-save]"), state = controls.querySelector(".turnState");
    const focused = document.activeElement === save || state.contains(document.activeElement);
    save.classList.toggle("away", !open);
    state.classList.toggle("away", open || !(outdated || known.done[number]));
    state.firstElementChild.textContent = state.classList.contains("away") ? "" : reading ? tr("Text wird gelesen") : tr("Gespeichert");
    controls.querySelector("[data-read]").classList.toggle("away", open || !outdated || reading);
    if (focused && document.activeElement.classList.contains("away")) controls.querySelector("[data-turn]").focus({preventScroll: true});
  }
}
async function saveTurn(id, number) {
  const known = turned.get(id), degrees = known?.open[number];
  if (!degrees) return;
  const {angle} = await api(base(id) + "/pages/" + number + "/rotate", "POST",
    {version: known.version, degrees: degrees === 270 ? -90 : degrees});
  known.saved[number] = angle;
  // Another click may have come in the meantime.
  known.open[number] = around((known.open[number] || 0) - degrees);
  known.done[number] = true;
  // A refresh in the background may have replaced what is known.
  const now = turned.get(id);
  if (now !== known && now.version === known.version) Object.assign(now.saved, {[number]: angle});
  drawTurns(id, number);
}
async function saveTurns(id) {
  for (const number of Object.keys(turned.get(id)?.open || {})) await saveTurn(id, Number(number));
}
function bindTurns(container, item, number) {
  const controls = container.querySelector(".turns");
  if (!controls) return;
  const attempt = (button, work) => async () => {
    button.disabled = true;
    try {
      await work();
    } catch (error) {
      if (viewer.open) $("galleryMessage").textContent = error.message;
      else notice(error.message);
    } finally {
      button.disabled = false;
    }
  };
  for (const button of controls.querySelectorAll("[data-turn]")) button.onclick = () => {
    const {open} = turned.get(item.id);
    open[number] = around((open[number] || 0) + Number(button.dataset.turn));
    drawTurns(item.id, number);
    if (container === viewer) enlarge(1);
  };
  const save = controls.querySelector("[data-save]"), read = controls.querySelector("[data-read]");
  save.onclick = attempt(save, () => saveTurn(item.id, number));
  read.onclick = attempt(read, async () => {
    await api(base(item.id) + "/retry", "POST");
    turned.get(item.id).job = "queued";
    drawTurns(item.id, number);
  });
  drawTurns(item.id, number);
}
function retryButton(d, prominent=false){
  if(["queued","working"].includes(d.job))return "";
  const locked=d.job==="quarantine";
  return '<button type="button" id="retry" class="'+(prominent||locked?"primary":"link")+'"'+
    (locked?'':' title="' + tr("Text aus dem Original neu lesen") + '"')+'>'+
    (locked?tr("Vertrauen und erkennen"):tr("Erneut erkennen"))+'</button>';
}
function reviewPanel(d){
  if(!d.review)return "";
  const [main,...others]=d.review.reasons;
  const pages=d.pages.filter(p=>p.warning);
  const target=main.target;
  const action={
    kind:[tr("Zum Dokumenttyp"),"kind"],
    form:[tr("Zu den Angaben"),"fields"],
    integrity:[tr("Original prüfen"),"checkIntegrity"],
    original:[tr("Original laden"),"originalLink"],
    similar:d.similar.length?[tr("Beide vergleichen"),"similar"]:null,
    proof:d.suggestions.length?[tr("Fundstellen vergleichen"),"proof"]:[tr("Zu den Angaben"),"fields"],
    sheets:[tr("Blätter zuordnen"),"sheets"],
    page:d.pages.length?[pages.length?tr("Seiten prüfen ({0})", pages.length):tr("Seiten ansehen"),"page"]:null
  }[target];
  const jump=action?'<button type="button" data-jump="'+action[1]+'"'+
    (["integrity","sheets","similar"].includes(target)?' class="primary"':'')+'>'+action[0]+'</button>':"";
  const other=["sheets","similar"].includes(target);
  const retry=target==="integrity"?"":retryButton(d,!other);
  const details=others.map(r=>'<p><b>'+esc(said(r.title))+'</b> '+esc(said(r.step))+'</p>').join("")+
    (pages.length>1?'<div class="inline">'+pages.map(p=>
      '<button type="button" data-review-page="' + Number(p.number) + '">' + tr("Seite {0}", Number(p.number)) + "</button>").join("")+'</div>':"")+
    [d.warning,d.error].filter(Boolean).map(s=>'<p>'+esc(said(s))+'</p>').join("");
  return '<section class="reviewGuide" aria-label="' + tr("Prüfhinweise") + '">'+
    "<strong>" + esc(said(main.title)) + "</strong>"+
    (d.note?'<p class="reviewNote">'+esc(d.note)+'</p>':"")+
    "<p>" + esc(said(main.step)) + "</p>"+
    (retry||jump?'<div class="inline">'+(other?jump+retry:retry+jump)+'</div>':"")+
    (details?"<details><summary>" + tr("Weitere Hinweise") + "</summary>" + details + "</details>":"") + "</section>";
}
function reveal(target){
  for(let box=target.closest("details");box;box=box.parentElement.closest("details"))box.open=true;
}
function bindReview(panel,d){
  const guide=panel.querySelector(".reviewGuide");
  if(!guide)return;
  guide.onclick=async e=>{
    const b=e.target.closest("[data-jump],[data-review-page]");
    if(!b)return;
    const {jump,reviewPage}=b.dataset;
    if(reviewPage)return viewPage(d.id,Number(reviewPage));
    if(jump==="page")return viewPage(d.id,d.pages.find(p=>p.warning)?.number||1);
    if(jump==="sheets")return openSheets(d.id);
    if(jump==="similar"){if(await mayLeave())openCompare(d.id,d.similar[0]);return;}
    if(jump==="originalLink")return $("originalLink").click();
    let target;
    if(jump==="fields"||jump==="kind")target=$("editForm").elements.namedItem(jump==="kind"?"kind":"title");
    else if(jump==="proof")target=panel.querySelector(".proof");
    else target=$(jump);
    if(target){
      reveal(target);
      target.scrollIntoView({block:"center"});
      target.focus({preventScroll:true});
      if(jump==="checkIntegrity"&&!target.disabled)target.click();
    }
  };
}

async function openDoc(id, num = 1, clicked = false, background = 0) {
  const n = ++selection;
  const d = await api(base(id));
  if (n !== selection || (background && (editing || modal.open))) return;
  if (background && current === id && page === num && JSON.stringify(d) === JSON.stringify(doc)) return;
  if (current !== id || clicked) editing = unsaved = false;
  current = id;
  doc = remember(d);
  page = Math.max(1, Math.min(num, d.pages.length));
  const data = d.pages.length ? await api(base(id) + "/pages/" + page) : null;
  if (n !== selection || (background && (editing || modal.open))) return;
  history.replaceState(null, "", "#doc-" + id + "-page-" + page);
  document
    .querySelectorAll(".item")
    .forEach((b) =>
      b.setAttribute("aria-pressed", Number(b.dataset.id) === id),
    );
  const panel = $("detail");
  const showForm =
    editing ||
    ((d.state !== "filed" || view === "inbox" || d.job==="error") &&
      !["queued", "working", "quarantine"].includes(d.job));
  const preview = d.files.includes("preview-" + page);
  const file = base(id) + "/file/";
  const toVault = (look) =>
    ["queued", "working"].includes(d.job)
      ? ""
      : '<a class="' + look + '" href="/tresor#verschieben=' + id + '">' + tr("In den Tresor") + "</a>";
  panel.classList.toggle("checking", showForm);
  panel.innerHTML =
    '<div class="row"><h2>' +
    (showForm ? tr("Angaben prüfen") : tr("Fundstelle")) +
    "</h2>" +
    (showForm ? '<div class="inline" id="pageTools"></div>' : data ? nav() : "") +
    "</div>" +
    (showForm ? '<div id="checkPage"></div><div class="checkFields">' : "") +
    reviewPanel(d) +
    (d.ai_filed?'<p class="muted">' + tr("Automatisch abgelegt · KI-Vorschlag mit dem Dokumenttext abgeglichen") + "</p>":"") +
    (showForm ? "" : '<div class="paper"><div class="muted">' +
    esc(d.reference || "D-" + id) +
    '</div><h2 class="title">' +
    esc(d.title) +
    '</h2><div class="muted">' +
    esc([d.party, fmt(d.day)].filter(Boolean).join(" · ")) +
    "</div>" +
    (d.summary
      ? '<div class="photoCaption"><small>' +
        (d.summary_source.startsWith("KI-Mac") ? tr("KI-Vorschlag") + " · " : tr("Zusammenfassung") + " · ") +
        esc(said(d.summary_source)) + "</small>" + esc(d.summary) + "</div>"
      : "") +
    (d.description
      ? '<div class="photoCaption"><small>' +
        (d.description_source.startsWith("KI-Mac")
          ? tr("KI-Vorschlag")
          : tr("Bildbeschreibung")) +
        " · " +
        esc(said(d.description_source)) +
        "</small>" +
        esc(d.description) +
        "</div>"
      : "") +
    (data
      ? (d.description && !data.text
          ? ""
          : '<div class="excerpt">' +
            (evidence(data.text) || tr("Keine Textstelle erkannt.")) +
            "</div>") +
        (preview ? turnButtons(id, page) : "") + '<button class="preview' +
        (d.description && preview ? " largePhoto" : "") +
        '" id="preview">' +
        (preview ? '<img alt="" src="' + pageImage(id, page) + '">' : "") +
        "<span>" +
        tr("{0} öffnen", preview ? tr("Seitenvorschau") : tr("Seitentext")) + "<small>" +
        esc(said(data.source)) + " · " + tr("Seite {0}", page) + "</small></span>↗</button>"
      : "") +
    "</div>") +
    (d.review ? "" : [d.note,stages[d.job]]
      .filter(Boolean)
      .map((s) => '<p class="warning">' + esc(s) + "</p>")
      .join("") + (d.warning || d.error
        ? '<div class="warning">' + tr("Beim Lesen dieses Dokuments ist etwas aufgefallen. Das Original ist gespeichert.") + '<details class="technical"><summary>' + tr("Technische Details") + "</summary>" +
          esc([d.warning,d.error].filter(Boolean).map(said).join(" · ")) + "</details></div>"
        : "")) +
    d.similar
      .map(
        (v) =>
          '<button class="link similar" data-ref="' +
          v +
          '">' +
          tr("Mit ähnlichem Dokument D-{0} vergleichen", v) + "</button>",
      )
      .join("") +
    (showForm && d.job === "done" ? '<button type="button" id="digest" class="link">' + digestLabel(d.digest) + "</button>" : "") +
    (showForm ? toVault("link") : "") +
    (showForm
      ? editForm(d)
      : '<div class="tags">' +
        esc(d.kind) +
        d.tags.map((t) => '<span class="tag">' + esc(t) + "</span>").join("") +
        "</div>" +
        (d.due ? '<p class="muted">' + tr("Fälligkeit") + " · " + fmt(d.due) + "</p>" : "")) +
    docInfo(d) +
    (showForm ? '<details class="checkMore"><summary>' + tr("Original, Prüfung und Freigaben") + "</summary>" : "") +
    '<div class="inline controls">' +
    (!showForm && d.job === "done"
      ? '<button id="edit">' + tr("Bearbeiten") + "</button>"
      : "") +
    (!showForm && d.job === "done" ? '<button type="button" id="digest">' + digestLabel(d.digest) + "</button>" : "") +
    '<a id="originalLink" class="button" download href="' +
    file +
    'original">' + tr("Original laden") + '</a><button type="button" id="checkIntegrity">' + tr("Integrität prüfen") + '</button><small id="checkResult" role="status"></small>' +
    (d.has_legacy_text ? '<button id="alttext">' + tr("Alttext lesen") + "</button>" : "") +
    (d.files.includes("ocr")
      ? '<a class="button" download href="' + file + 'ocr">' + tr("OCR-PDF") + "</a>"
      : "") +
    (d.files.includes("pdfa")
      ? '<a class="button" download href="' + file + 'pdfa">' + tr("PDF/A-2b laden") + "</a>"
      : "") +
    (d.files.includes("archive")
      ? '<a class="button" download href="' +
        file +
        'archive">' + tr("Archivfassung") + "</a>"
      : "") +
    (d.review ? "" : retryButton(d)) +
    (showForm ? "" : toVault("button")) +
    "</div>" +
    (showForm ? "<small>" : "<details><summary>" + tr("Details und Freigaben") + "</summary><small>") +
    esc(d.name) +
    " · D-" +
    id +
    "</small>" +
    (d.legacy_id ? "<small>" + tr("Paperless-ID {0}", d.legacy_id) + "</small>" : "") +
    (d.versions.length > 1
      ? "<label>" + tr("Aktive Textfassung") + '<select id="version">' +
        opts(d.versions) +
        "</select></label>"
      : "") +
    (catalog.clients.length
      ? catalog.clients
          .map(
            (c, i) =>
              "<label>MCP · " +
              esc(c) +
              '<select id="grant' +
              i +
              '"><option value="none">' + tr("Gesperrt") + '</option><option value="metadata">' + tr("Metadaten") + '</option><option value="text">' + tr("Metadaten und Text") + "</option></select></label>",
          )
          .join("")
      : "<small>" + tr("Keine MCP-Clients eingerichtet.") + "</small>") +
    "</details>" + (showForm ? "</div>" : "");
  bindDocInfo(id);
  if ($("alttext"))
    $("alttext").onclick = async () => {
      const r = await api(base(id) + "/legacy");
      show(
        tr("Paperless-Text ohne Seitenangabe"),
        '<pre class="fulltext">' + esc(r.text) + "</pre>",
        true,
      );
    };
  if ($("digest"))
    $("digest").onclick = () => openDigest(id, true).catch(error => notice(error.message, error.technical));
  if ($("edit"))
    $("edit").onclick = () => {
      editing = true;
      openDoc(id, page);
    };
  $("checkIntegrity").onclick=async e=>{
    const button=e.currentTarget, result=$("checkResult");
    button.disabled=true;
    result.textContent=tr("Lese Original und Arbeitsfassungen …");
    try {
      const r=await api(base(id)+"/integrity","POST");
      if(r.state==="alarm") securityStatus();
      if(r.help) describe(result,said(r.help.title)+". "+said(r.help.what)+" "+said(r.help.step),
        securityLabels[r.state]+(r.files ? " · " + tr("{0} Dateien · {1} abweichend", decimal(r.files), decimal(r.damaged||0)) : ""));
      else result.textContent=securityLabels[r.state]+(r.files ? " · " + tr("{0} Dateien", decimal(r.files)) : "")+
        (r.state==="ok" && r.dual_verified ? " · " + tr("SHA-256 stimmt überein · Signaturen gültig (Ed25519 und ML-DSA-65)") : "");
    } finally { button.disabled=false; }
  };
  if ($("retry"))
    $("retry").onclick = async e => {
      const button=e.currentTarget;
      if(button.disabled)return;
      if(editing && !await ask(tr("Trotzdem erneut erkennen?"),tr("Ungespeicherte Änderungen gehen verloren."),tr("Erneut erkennen"),true))return;
      button.disabled=true;
      const label=button.textContent;
      button.textContent=tr("Erkennung startet …");
      try{
        // The recognition reads the page the way it is shown.
        await saveTurns(id);
        await api(base(id) + "/retry", "POST");
        if(current!==id||!button.isConnected)return;
        editing=unsaved=false;
        await refresh(id,page);
      }catch(error){
        button.disabled=false;
        button.textContent=label;
        throw error;
      }
    };
  if ($("version")) {
    $("version").value = d.version;
    $("version").onchange = async (e) => {
      try {
        if (!await mayLeave()) throw failure(tr("Speichere zuerst deine Änderungen."));
        await api(base(id) + "/version/" + e.target.value, "POST");
      } catch (error) {
        e.target.value = d.version;
        throw error;
      }
      refresh(id, page);
    };
  }
  panel
    .querySelectorAll(".similar")
    .forEach((b) => (b.onclick = async () => { if (await mayLeave()) openCompare(id, Number(b.dataset.ref)); }));
  catalog.clients.forEach((c, i) => {
    const select = $("grant" + i);
    select.value = Object.hasOwn(d.grants, c)
      ? d.grants[c]
        ? "text"
        : "metadata"
      : "none";
    if(d.managed_agents?.includes(c)){
      select.disabled=true;
      select.after(tr("Über Einstellungen → Agenten geregelt"));
      return;
    }
    let granted = select.value;
    select.onchange = async () => {
      const level = select.value;
      try {
        await api(base(id) + "/grant?" + new URLSearchParams({ client: c, level }), "PUT");
        granted = level;
      } catch (error) {
        // Never show a right as withdrawn while the server still grants it.
        select.value = granted;
        throw error;
      }
      notice(tr("Freigabe gespeichert."));
    };
  });
  if (showForm) drawCheckPage(d, data);
  else if (data) {
    $("backPage").onclick = () => openDoc(id, page - 1);
    $("nextPage").onclick = () => openDoc(id, page + 1);
    if (preview) bindTurns(panel, d, page);
    $("preview").onclick = () => viewPage(id, page);
  }
  if (showForm) bindEditor(d);
  bindReview(panel,d);
  if (clicked && matchMedia("(max-width:759px)").matches)
    panel.scrollIntoView({ behavior: "smooth" });
}
// The page stands beside the form. Turning it must not touch what is already typed there.
function drawCheckPage(d, data) {
  const panel = $("detail"), number = page;
  const preview = d.files.includes("preview-" + number);
  $("pageTools").innerHTML = data ? (preview ? turnButtons(d.id, number) : "") + nav() : "";
  $("checkPage").innerHTML = !data
    ? '<p class="muted">' + tr("Keine Vorschau vorhanden.") + "</p>"
    : preview
      ? '<button type="button" class="preview" id="preview" title="' + tr("Seite vergrößern") + '"><img alt="' +
        tr("Seite {0} vergrößern", number) + '" src="' + pageImage(d.id, number) + '"></button>'
      : '<div class="excerpt">' + (esc(data.text.trim()) || tr("Keine Textstelle erkannt.")) +
        '</div><button type="button" class="link" id="preview">' + tr("Seitentext öffnen") + "</button>";
  if (!data) return;
  const step = async (target) => {
    const n = selection;
    $("backPage").disabled = $("nextPage").disabled = true;
    try {
      const next = await api(base(d.id) + "/pages/" + target);
      if (n !== selection) return;
      page = target;
      history.replaceState(null, "", "#doc-" + d.id + "-page-" + page);
      drawCheckPage(d, next);
    } catch (error) {
      if (n === selection) drawCheckPage(d, data);
      throw error;
    }
  };
  $("backPage").onclick = () => step(number - 1);
  $("nextPage").onclick = () => step(number + 1);
  $("preview").onclick = () => viewPage(d.id, number);
  if (preview) bindTurns(panel, d, number);
}
async function viewPage(id, num, textOnly = false) {
  const data = await api(base(id) + "/pages/" + num);
  const has = doc.files.includes("preview-" + num);
  show(
    doc.title + " · " + num + " / " + doc.pages.length,
    '<div class="row"><button id="earlier" ' +
      (num === 1 ? "disabled" : "") +
      ">" + tr("Zurück") + "</button>" +
      (has && !textOnly ? turnButtons(id, num) : "") +
      (has
        ? '<button id="toggle">' + (textOnly ? tr("Seite") : tr("Text")) + "</button>"
        : "") +
      '<button id="later" ' +
      (num === doc.pages.length ? "disabled" : "") +
      ">" + tr("Weiter") + "</button></div>" +
      (has && !textOnly
        ? '<img class="docpage" alt="' +
          tr("Dokumentseite {0}", num) + '" src="' +
          pageImage(id, num) +
          '">'
        : '<pre class="fulltext">' + esc(data.text) + "</pre>"),
    true,
  );
  if (has && !textOnly) bindTurns(modal, doc, num);
  $("earlier").onclick = () => viewPage(id, num - 1, textOnly);
  $("later").onclick = () => viewPage(id, num + 1, textOnly);
  if (has) $("toggle").onclick = () => viewPage(id, num, !textOnly);
}
function editForm(d) {
  const field = (k, extra = "") =>
    "<label>" +
    names[k] +
    "<input " +
    extra +
    ' name="' +
    k +
    '" value="' +
    esc(d[k]) +
    '"></label>';
  const origin = (source) =>
    source ? " · " + esc(source.startsWith("KI-Mac") ? tr("KI-Vorschlag") : said(source)) : "";
  return (
    '<form id="editForm">' +
    field("title", "required maxlength=400") +
    '<div class="fields">' +
    field("party", "list=parties") +
    field("day", "type=date") +
    '<div id="kindField">' + field("kind", "list=kinds") + "</div>" +
    '<div id="invoice">' + field("amount") + "</div>" +
    "</div>" +
    (d.job === "done" ? kindButton() : "") +
    (d.job === "done" && catalog?.ask.ready ? '<div class="askAI"><button type="button" id="askAI" class="link">' + tr("Leere Felder von der KI ausfüllen lassen") + '</button><small id="askState" role="status"></small></div>' : "") +
    '<details id="moreFields"><summary>' + tr("Weitere Angaben") + '<small id="moreFilled"></small></summary>' +
    (d.summary || !d.description
      ? "<label>" +
        tr("Zusammenfassung") + origin(d.summary_source) + '<textarea name="summary" rows="4" maxlength="1400">' +
        esc(d.summary) + "</textarea></label>"
      : "") +
    (d.description || [".heic", ".jpg", ".png", ".jpeg"].includes(d.ext)
      ? "<label>" +
        tr("Bildbeschreibung") + origin(d.description_source) + '<textarea name="description" rows="4" maxlength="1400">' +
        esc(d.description) +
        "</textarea></label>"
      : "") +
    '<div class="fields">' +
    field("reference") +
    field("currency") +
    field("due", "type=date") +
    "</div>" +
    "<label>" + tr("Tags · optional") + '<input id="tagEntry" list="tags" placeholder="' + tr("Tag wählen oder eingeben") + '"></label><div id="chosen" class="tags"></div>' +
    (d.suggestions.length
      ? "<details><summary>" + tr("Warum diese Vorschläge?") + "</summary>" +
        d.suggestions
          .map(
            (s, i) =>
              '<div class="entry">' +
              esc(names[s.field] + " · " + s.value) +
              "<small>" +
              esc(said(s.rule)) +
              ' · <button type="button" class="link proof" data-index="' +
              i +
              '">' +
              tr("Seite {0}", s.page) + "</button></small><small>" +
              esc(s.evidence) +
              "</small></div>",
          )
          .join("") +
        "</details>"
      : "") +
    '</details><div class="inline checkActions"><button class="primary" value="filed"'+
    (d.review?.reasons.some(r=>r.target==="integrity")?' disabled title="' + tr("Zuerst das Original prüfen") + '"':'') + ">" +
    (d.job === "error"
      ? tr("Trotz Fehler ablegen")
      : d.state === "filed"
        ? tr("Speichern")
        : tr("Bestätigen und ablegen")) +
    '</button><button type="button" id="hold">' + tr("Zurückstellen") + '</button></div><div id="reason" hidden><label>' + tr("Grund") + '<input name="note" value="' +
    esc(d.note) +
    '"></label><button value="held">' + tr("Mit Grund zurückstellen") + "</button></div></form>"
  );
}
function bindEditor(d) {
  const f = $("editForm"),
    entry = $("tagEntry"),
    chosen = new Set(d.tags);
  // Folded fields still show what they hold, so nothing is confirmed unseen.
  const filled = () => {
    const value = (k) => f.elements.namedItem(k)?.value.trim() || "";
    // Safari shows today's date in an empty field. It must not look like a recognized one.
    for (const input of f.querySelectorAll("input[type=date]"))
      input.classList.toggle("unset", !input.value && !input.validity.badInput);
    $("moreFilled").textContent = [
      value("summary") && tr("Zusammenfassung"),
      value("description") && tr("Bildbeschreibung"),
      value("reference") && tr("Referenz {0}", value("reference")),
      value("currency"),
      value("due") && tr("fällig {0}", fmt(value("due"))),
      ...[...chosen].map((t) => "#" + t),
    ].filter(Boolean).join(" · ") || tr("Noch nichts eingetragen");
  };
  const draw = () => {
    $("chosen").replaceChildren();
    for (const t of chosen) {
      const b = document.createElement("button");
      b.className = "tag";
      b.type = "button";
      b.textContent = t + " ×";
      b.onclick = () => {
        editing = unsaved = true;
        chosen.delete(t);
        draw();
      };
      $("chosen").append(b);
    }
    filled();
  };
  function add() {
    if (entry.value.trim()) chosen.add(entry.value.trim());
    entry.value = "";
    draw();
  }
  entry.onchange = add;
  entry.onkeydown = (e) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      add();
    }
  };
  draw();
  f.elements.kind.oninput = () => {
    $("invoice").hidden =
      !/rechnung|mahnung/i.test(f.elements.kind.value) && !d.amount && !d.due;
  };
  f.elements.kind.oninput();
  if (d.job === "done") bindKind(d, f);
  if ($("askAI")) $("askAI").onclick = async () => {
    const button = $("askAI"), state = $("askState");
    button.disabled = true;
    state.textContent = catalog.ask.place
      ? tr("Die KI bei {0} liest das Dokument. Das kann einige Minuten dauern.", catalog.ask.place)
      : tr("Die KI liest das Dokument. Das kann einige Minuten dauern.");
    try {
      const {fields, tags: found} = await api(base(d.id) + "/ask", "POST");
      // Another document may be open by now.
      if (!f.isConnected) return;
      const added = [];
      for (const [name, value] of Object.entries(fields)) {
        const input = f.elements.namedItem(name);
        if (!input || input.value.trim()) continue;
        input.value = value;
        added.push(names[name]);
      }
      if (!chosen.size && found.length) {
        found.forEach(t => chosen.add(t));
        added.push(tr("Tags"));
      }
      f.elements.kind.oninput();
      draw();
      if (added.length) editing = unsaved = true;
      state.textContent = added.length ? tr("Ausgefüllt: {0}. Bitte prüfen und speichern.", added.join(", ")) : tr("Die KI hat nichts gefunden, was noch fehlt und im Text belegt ist.");
      if (fields.title && fields.title !== f.elements.title.value) {
        const take = document.createElement("button");
        take.type = "button";
        take.className = "link";
        take.textContent = tr("Titel übernehmen: {0}", fields.title);
        take.onclick = () => { f.elements.title.value = fields.title; editing = unsaved = true; take.remove(); };
        state.append(" ", take);
      }
    } catch (error) {
      if (f.isConnected) state.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  };
  f.oninput = () => {
    editing = unsaved = true;
    filled();
  };
  // The browser cannot point to a wrong entry inside a folded section.
  f.addEventListener("invalid", (e) => reveal(e.target), true);
  f.elements.note.onkeydown = (e) => {
    if (e.key !== "Enter" || e.isComposing) return;
    // The first button of the form would file the document instead.
    e.preventDefault();
    f.requestSubmit(f.querySelector('[value="held"]'));
  };
  $("hold").onclick = () => {
    editing = true;
    $("reason").hidden = false;
    f.elements.note.focus();
  };
  f.querySelectorAll(".proof").forEach(
    (b) =>
      (b.onclick = () =>
        viewPage(d.id, d.suggestions[Number(b.dataset.index)].page)),
  );
  f.onsubmit = async (e) => {
    e.preventDefault();
    // The next document appears at the same place. A double click must not confirm it unseen.
    if (f.inert || Date.now() - saved < 600) return;
    add();
    const state = e.submitter?.value || "filed";
    if(state==="filed" && f.querySelector('[value="filed"]').disabled){
      notice(tr("Prüfe zuerst die Integrität des Originals."));
      return;
    }
    const values = Object.fromEntries(new FormData(f));
    if (state === "filed") values.note = "";
    f.inert = true;
    try {
      // What is filed stays the way it is shown.
      await saveTurns(d.id);
      await api(base(d.id), "PUT", {
        ...values,
        state,
        tags: [...chosen],
        revision: d.revision,
      });
      editing = unsaved = false;
      await refresh(view === "inbox" ? 0 : d.id, page);
      saved = Date.now();
    } finally {
      f.inert = false;
    }
    notice(state === "held" ? tr("Zurückgestellt.") : tr("Angaben gespeichert."));
  };
}
const importTypes = [".pdf", ".png", ".jpeg", ".jpg", ".tif", ".tiff", ".eml", ".txt", ".heic", ".heif", ".doc", ".docx", ".xls", ".xlsx", ".odt", ".ods"];
function importFile(file, trusted, transport) {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("trusted", trusted);
  // The archive keeps the date of the file. The upload itself does not carry it.
  fd.append("modified", Math.max(0, Math.trunc(file.lastModified) || 0));
  return api("/api/documents", "POST", fd, transport);
}
$("add").onclick = () => {
  show(
    tr("Dokumente importieren"),
    '<form id="upload"><div class="importBox"><label>' + tr("PDF, E-Mail, Office, Text oder Bild · max. {0} MB je Datei", catalog.file_limit) + '<input type="file" id="files" multiple required accept="' + importTypes.join() + '"></label>' + folderChoice() + '</div><label class="check"><input type="checkbox" id="trusted">' + tr("Quelle ist bekannt. Jetzt verarbeiten.") + "</label><small>" + tr("Unbestätigte Dateien bleiben bis zur Freigabe im Eingang.") + '</small><button class="primary">' + tr("Importieren") + "</button>" + importBar() + "</form>",
  );
  offerFolder();
  $("upload").onsubmit = async (e) => {
    e.preventDefault();
    if (!await mayLeave()) return;
    const upload = e.target, button = e.submitter, trusted = $("trusted").checked;
    const files = [...$("files").files];
    const controls = [button, $("files"), $("trusted"), $("pickFolder"), $("folderDeep")];
    controls.forEach(c => { c.disabled = true; });
    const results = [], failed = [];
    const left = await sendFiles(files, trusted, upload, {
      stored: (file, r) => results.push(r),
      refused: (file, error) => failed.push(file.name + ": " + error.message),
    });
    controls.forEach(c => { c.disabled = false; });
    const doubles = results.filter(r => r.status.startsWith("Duplikat")).length;
    // A few documents are named one by one, many are only counted.
    const report = (files.length > 3 ? importReport(results.length, doubles, failed.length, left)
      : results.map((r) => said(r.status) + " · D-" + r.id).concat(left ? [importReport(0, 0, 0, left)] : []).join(", ")) +
      (failed.length ? (results.length || left ? " " : "") + tr("Nicht importiert") + " · " + failed.join(" · ") : "");
    if (!results.length) throw failure(report);
    // The user may have opened something else meanwhile.
    if (!upload.isConnected || unsaved) {
      notice(report);
      return;
    }
    modal.close();
    form.reset();
    clearMarked();
    activeFilter = null;
    view = "all";
    offset = 0;
    editing = false;
    await refresh(results[0].id, 1);
    notice(report);
  };
};
function periodText(key) {
  const [label, start, end] = catalog.periods[key];
  return said(label) + (start ? " · " + fmt(start) + (start === end ? "" : " – " + fmt(end)) : "");
}
// A filter named after its period, like the one of a new archive, follows the language.
const presetName = ({name, period}) => name === catalog.periods[period]?.[0] ? said(name) : name;
function renderPresets() {
  $("savedFilters").hidden = !catalog.filters.length;
  $("savedFilters").innerHTML = "<h3>" + tr("Meine Filter") + "</h3>";
  for (const item of catalog.filters) {
    const button = document.createElement("button");
    button.innerHTML = '<svg viewBox="0 0 24 24"><path d="M3 5H21L14 13V19L10 21V13Z"/></svg>' + esc(presetName(item));
    button.setAttribute("aria-pressed", item.id === activeFilter?.id);
    button.onclick = () => reset(searchView(), "", item);
    $("savedFilters").append(button);
  }
  $("activeFilter").hidden = !activeFilter;
  if (activeFilter) {
    const {period, basis} = activeFilter, name = presetName(activeFilter);
    $("filterDescription").textContent = name + (period === "any" ? "" :
      " · " + (basis === "day" ? tr("Dokumentdatum") : tr("Eingangsdatum")) + " · " +
      periodText(period).split(" · ").slice(name === said(catalog.periods[period][0]) ? 1 : 0).join(" · "));
  }
}
$("clearFilter").onclick = () => reset(searchView());

function setupFilters() {
  $("pinConfig").insertAdjacentHTML("beforebegin", `
    <details class="setting" name="config" id="filterConfig">
      <summary>${tr("Meine Filter")}<small>${tr("Zeiträume und Suchkriterien für die Seitenleiste speichern.")}</small></summary>
      <p>${tr("Die Zeiträume passen sich automatisch an. „Letzte Woche“ umfasst Montag bis Sonntag der Vorwoche. „Letzte 7 Tage“ zählt heute mit.")}</p>
      <div id="presetList"></div>
      <form id="presetForm">
        <h3 id="presetTitle">${tr("Neuer Filter")}</h3>
        <label>${tr("Name")}<input name="name" placeholder="${tr("z. B. Rechnungen der letzten Woche")}" required maxlength="60"></label>
        <div class="fields">
          <label>${tr("Zeitraum")}<select name="period">${Object.entries(catalog.periods).map(([key,[label]]) =>
            '<option value="'+esc(key)+'">'+esc(said(label))+'</option>').join("")}</select></label>
          <label>${tr("Datum")}<select name="basis"><option value="imported">${tr("Eingangsdatum")}</option><option value="day">${tr("Dokumentdatum")}</option></select></label>
        </div>
        <small id="rangePreview" aria-live="polite"></small>
        <label>${tr("Sortierung")}<select name="sort">${$("resultSort").innerHTML}</select></label>
        <div class="fields">
          <label>${tr("Suchbegriff")}<input name="q" maxlength="250" placeholder="${tr("Optional")}"></label>
          <label>${tr("Dokumenttyp")}<input name="kind" list="kinds" maxlength="250" placeholder="${tr("Alle")}"></label>
          <label>${tr("Absender")}<input name="party" list="parties" maxlength="250" placeholder="${tr("Alle")}"></label>
          <label>${tr("Tag")}<input name="tag" list="tags" maxlength="250" placeholder="${tr("Alle")}"></label>
        </div>
        <button class="primary">${tr("Speichern und anzeigen")}</button>
        <button type="button" id="cancelPreset" hidden>${tr("Bearbeitung abbrechen")}</button>
      </form>
    </details>`);
  const editor = $("presetForm"), fields = editor.elements;
  let id;
  function preview() {
    fields.basis.disabled = fields.period.value === "any";
    $("rangePreview").textContent = periodText(fields.period.value);
  }
  function edit(item) {
    id = item?.id ?? "new";
    editor.reset();
    fields.period.value = "lastweek";
    if (item) for (const key of ["name","period","basis","q","kind","party","tag","sort"])
      fields.namedItem(key).value = item[key] ?? "";
    $("presetTitle").textContent = item ? tr("Filter bearbeiten") : tr("Neuer Filter");
    $("cancelPreset").hidden = !item;
    preview();
    if (item) fields.namedItem("name").focus();
  }
  fields.period.onchange = preview;
  $("cancelPreset").onclick = () => edit();
  edit();
  for (const item of catalog.filters) {
    const row = document.createElement("div");
    row.className = "row entry";
    row.innerHTML = "<strong>" + esc(presetName(item)) + "</strong><button>" + tr("Bearbeiten") + "</button><button>" + tr("Löschen") + "</button>";
    row.children[1].onclick = () => edit(item);
    row.children[2].onclick = async () => {
      if (!await ask(tr("Filter „{0}“ löschen?", presetName(item)), tr("Die Dokumente bleiben erhalten."), tr("Löschen"), true)) return;
      await api("/api/filters/"+item.id, "DELETE", {});
      if (activeFilter?.id === item.id) await reset(searchView());
      else await info();
      openSettings();
    };
    $("presetList").append(row);
  }
  editor.onsubmit = async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(editor));
    if (!data.name.trim()) return notice(tr("Bitte einen Namen eingeben."));
    const saved = await api("/api/filters/"+id, "PUT", data);
    modal.close();
    await reset(searchView(),"",saved);
  };
}
$("settings").onclick = () => {
  const menu=$("settingsMenu");
  menu.hidden=!menu.hidden;
  $("settings").setAttribute("aria-expanded",String(!menu.hidden));
  if(!menu.hidden) menu.scrollIntoView({block:"nearest"});
};
for(const link of document.querySelectorAll("[data-config]")){
  link.onclick=e=>{e.preventDefault();openSettings(link.dataset.config)};
}
function openSettings(section) {
  const activeSection = modal.open ? modal.querySelector(".setting[open]")?.id : null;
  show(
    tr("Einstellungen"),
    '<p class="settingsIntro">' + tr("Was möchtest du einrichten?") + '</p><p class="muted">' + tr("Alle Einstellungen sind optional. Du kannst direkt mit der Suche oder dem Import beginnen.") + '</p><details class="setting" name="config" id="pinConfig"><summary>' + tr("Häufige Suchen anheften") + "<small>" + tr("Mit einem Klick alle Belege zu einem Tag öffnen.") + "</small></summary><p>" + tr("Wähle zum Beispiel „Steuer“. Der Tag erscheint links unter Favoriten. Mit × entfernst du nur den Schnellzugriff.") + '</p><div id="favList" class="tags"></div><form id="favoriteForm"><label>' + tr("Tag für die Seitenleiste") + '<input placeholder="' + tr("z. B. Steuer") + '" name="tag" required list="tags"></label><button>' + tr("Hinzufügen") + "</button></form>" +
      '</details><details class="setting" name="config" id="ruleConfig"><summary>' + tr("Neue Dokumente automatisch einordnen") + "<small>" + tr("Wenn im Text „Stromabrechnung“ steht, den Tag „Energie“ vorschlagen.") + "</small></summary><p>" + tr("Gib einen Suchtext ein und wähle, was das Archiv vorschlagen soll. „Regel testen“ zeigt passende Belege. Erst „Regel aktivieren“ schaltet die Regel für neue Dokumente ein. Bestehende Belege bleiben unverändert.") + "</p>"  +
      catalog.rules
        .filter((r) => r.active)
        .map(
          (r) =>
            '<div class="row entry"><div>' +
            esc(r.phrase + " → " + r.value) +
            "<small>" +
            (r.auto ? tr("Automatisch ablegen") : tr("Vorschlagen")) +
            '</small></div><button class="remove" data-id="' +
            r.id +
            '">' + tr("Deaktivieren") + "</button></div>",
        )
        .join("") +
      '<form id="rule"><label>' + tr("Wenn der Text Folgendes enthält") + '<input placeholder="' + tr("z. B. Stromabrechnung") + '" name="phrase" minlength="3" required></label><div class="fields"><label>' + tr("Dann vorschlagen") + '<select name="field"><option value="tags">' + tr("Tag") + '</option><option value="kind">' + tr("Typ") + '</option><option value="party">' + tr("Absender") + "</option></select></label><label>" + tr("Vorschlag") + '<input placeholder="' + tr("z. B. Energie") + '" name="value" required></label></div><label class="check"><input name="auto" type="checkbox">' + tr("Ohne Rückfrage ablegen") + "</label><small>" + tr("Nur bei erkanntem Typ, Absender und Datum und ohne Warnung. Lässt du das Feld frei, prüfst du den Vorschlag selbst.") + "</small><button>" + tr("Regel testen") + '</button><div id="testResult"></div></form></details>',
  );
  $("modalBody").insertAdjacentHTML(
    "beforeend",
    '<details class="setting" name="config" id="aliasConfig"><summary>' + tr("Absender einheitlich benennen") + "<small>" + tr("Verschiedene Schreibweisen unter einem Namen speichern.") + "</small></summary><p>" + tr("Trägst du „SW Musterstadt“ als Variante von „Stadtwerke Musterstadt“ ein, verwendet das Archiv künftig beim Speichern den vollständigen Namen.") + "</p>"  +
      catalog.aliases
        .map(
          (a, i) =>
            '<div class="row entry">' +
            esc(a.alias + " → " + a.name) +
            '<button data-index="' +
            i +
            '" class="aliasRemove">' + tr("Entfernen") + "</button></div>",
        )
        .join("") +
      '<form id="aliases"><div class="fields"><label>' + tr("Andere Schreibweise") + '<input placeholder="' + tr("SW Musterstadt") + '" name="alias" required></label><label>' + tr("Einheitlicher Name") + '<input placeholder="' + tr("Stadtwerke Musterstadt") + '" name="party" list="parties" required></label></div><button>' + tr("Zuordnung speichern") + "</button></form></details>",
  );
  setupFilters();
  if(section || activeSection){
    const target=$(section || activeSection);
    for(const child of $("modalBody").children) child.hidden=child!==target;
    target.open=true;
    target.querySelector("summary").onclick=e=>e.preventDefault();
  }
  const examples={tags:tr("Energie"),kind:tr("Rechnung"),party:tr("Stadtwerke Musterstadt")};
  $("rule").elements.field.onchange = e => $("rule").elements.value.placeholder="z. B. "+examples[e.target.value];
  $("aliases").onsubmit = async (e) => {
    e.preventDefault();
    await api(
      "/api/alias?" + new URLSearchParams(new FormData(e.target)),
      "PUT",
    );
    await info();
    openSettings();
  };
  modal.querySelectorAll(".aliasRemove").forEach(
    (b) =>
      (b.onclick = async () => {
        await api(
          "/api/alias?" +
            new URLSearchParams({
              alias: catalog.aliases[Number(b.dataset.index)].alias,
            }),
          "DELETE",
        );
        await info();
        openSettings();
      }),
  );
  async function favorite(tag, on) {
    await api("/api/favorite?" + new URLSearchParams({ tag, on }), "PUT");
    await info();
    openSettings();
  }
  for (const t of catalog.labels.filter((v) => v.favorite)) {
    const b = document.createElement("button");
    b.textContent = t.name + " ×";
    b.onclick = () => favorite(t.name, false);
    $("favList").append(b);
  }
  $("favoriteForm").onsubmit = (e) => {
    e.preventDefault();
    favorite(e.target.elements.tag.value, true);
  };
  modal.querySelectorAll(".remove").forEach(
    (b) =>
      (b.onclick = async () => {
        await api("/api/rules/" + b.dataset.id, "DELETE");
        await info();
        openSettings();
      }),
  );
  $("rule").oninput = () => $("testResult").replaceChildren();
  $("rule").onsubmit = async (e) => {
    e.preventDefault();
    const rule = {
      ...Object.fromEntries(new FormData(e.target)),
      auto: e.target.elements.auto.checked,
    };
    const r = await api("/api/rules", "POST", rule);
    $("testResult").innerHTML =
      "<p>" +
      r.total +
      (r.total === 1 ? " " + tr("passendes Dokument") : " " + tr("passende Dokumente")) +
      "</p>" +
      r.examples.map((t) => "<small>" + esc(t) + "</small>").join("") +
      '<button type="button" class="primary" id="activate">' + tr("Regel aktivieren") + "</button>";
    $("activate").onclick = async () => {
      await api("/api/rules?apply=true", "POST", rule);
      await info();
      openSettings();
    };
  };
};
async function init() {
  const requestedSetting=location.hash;
  // The numbers of the dashboard need nothing from the catalog, so both are fetched together.
  if(view==="dashboard"){
    earlyReport=dashboardReport();
    earlyReport.catch(()=>{});
  }
  await info();
  try {
    await load(current, page);
  } catch (error) {
    if (!initial) throw error;
    notice(tr("Verlinkte Fundstelle nicht verfügbar."));
    await load();
  }
  // Whoever has already moved on sees fresh numbers later.
  earlyReport=null;
  if(requestedSetting==="#mcpConfig")return location.replace("/portal#agents");
  const selected=Array.from(document.querySelectorAll("[data-config]")).find(a=>a.hash===requestedSetting);
  if(selected){
    $("settings").click();
    selected.click();
    history.replaceState(null,"",location.pathname);
  }
  let previous = JSON.stringify(await api("/api/status"));
  setInterval(async () => {
    if (view==="dashboard" || editing || modal.open || $("viewer").open || document.hidden) return;
    const state = JSON.stringify(await api("/api/status"));
    if (editing || modal.open) return;
    if (catalog.busy || previous !== state) await refresh(current, page, selection);
    previous = state;
  }, 3000);
}
window.onhashchange = async () => {
  const target = linked();
  if (!target) return;
  if (!await mayLeave()) {
    history.replaceState(null, "", "#doc-" + current + "-page-" + page);
    return;
  }
  if (view === "dashboard" || view === "gallery") await reset("all");
  await openDoc(Number(target[1]), Number(target[2]) || 1, true);
};
let sample, logPages = [0], logNext, dashRequest = 0, earlyReport;
const decimal = (n, digits=0) => n.toLocaleString(locale,{maximumFractionDigits:digits});
const sizeGiB = n => decimal(n/1073741824,2) + " GiB";
function gauge(label,value,max,display){
  return '<div class="meter"><div class="row"><span>'+esc(label)+'</span><strong>'+esc(display)+'</strong></div>'+
    (max && value!=null ? '<progress aria-label="'+esc(label)+'" max="'+max+'" value="'+Math.min(max,Math.max(0,value))+'"></progress>' : '')+'</div>';
}
const securityLabels = {
  ok: tr("Prüfung bestanden"), pending: tr("Neue Änderungen werden geprüft"), stale: tr("Sicherheitsprüfung überfällig"),
  alarm: tr("Problem gefunden"), invalid: tr("Prüfergebnis nicht bestätigt"),
  unconfigured: tr("Nicht eingerichtet")
};
const securityTime = t => t ? new Date(t*1000).toLocaleString(locale) : tr("Ausstehend");
function reasonLabel(reason) {
  return ({database:tr("Dateien oder Datenbank"),vault:tr("Originalablage"),mount:tr("TrueNAS-Verbindung"),
    lock:tr("Schreibschutz"),files:tr("Dateiprüfsummen"),docs:tr("Originale"),chain:tr("Ereigniskette"),
    inventory:tr("Signierter Bestand"),ok:tr("Bestanden")})[reason] || tr("Prüfdienst");
}
const monitors = [...document.querySelectorAll("#grid .monitor")];
for(const trigger of monitors) {
  const panel=$(trigger.getAttribute("aria-controls"));
  const close=document.createElement("button");
  close.type="button";
  close.className="reportClose";
  close.textContent=tr("Schließen");
  close.onclick=()=>{trigger.click();trigger.focus()};
  panel.append(close);
  trigger.onclick=()=>{
    const expand=trigger.getAttribute("aria-expanded")!=="true";
    for(const button of monitors){
      const on=button===trigger && expand;
      button.setAttribute("aria-expanded",String(on));
      $(button.getAttribute("aria-controls")).hidden=!on;
    }
  };
}
document.addEventListener("keydown",event=>{
  if(event.key!=="Escape" || view!=="dashboard" || document.querySelector("dialog[open]"))return;
  const trigger=monitors.find(b=>b.getAttribute("aria-expanded")==="true");
  if(trigger){trigger.click();trigger.focus()}
});
const updateLabels={
  queued:tr("Wartet auf Installation"), "waiting-idle":tr("Wartet auf freie Verarbeitung"),
  preflight:tr("Vorprüfung läuft"), backup:tr("Sicherung läuft"), "backup-verified":tr("Sicherung geprüft"),
  installing:tr("Installation läuft"), installed:tr("Installiert"), "rolled-back":tr("Zurück zur vorherigen Version"),
  "install-failed":tr("Installation fehlgeschlagen"), failed:tr("Installation fehlgeschlagen"),
  stopped:tr("Nicht installiert"), rejected:tr("Paket abgelehnt"), "preflight-rejected":tr("Vorprüfung fehlgeschlagen")
};
const updateReasons={
  preflight:tr("Papermind lädt Programmpakete aus dem Internet und baut die neue Version. Das dauert meist einige Minuten, bei langsamer Verbindung oder langsamem Server auch länger. Du kannst so lange weiterarbeiten."),
  "waiting-idle":tr("Papermind beginnt keine neuen Dokumente mehr und wartet, bis das laufende fertig ist. Bei vielen Seiten kann das einige Minuten dauern. Alle übrigen bleiben in der Warteschlange und kommen nach dem Update dran. Dauert es länger als 15 Minuten, bricht das Update ab, nichts wird geändert und die Verarbeitung läuft weiter.")
};
const releaseNotes={
  "0.60.0":"Im Sicherheitsbericht kannst du die tägliche Nachprüfung der Systemupdates für LXC, Raspberry Pi oder Docker einrichten. Wähle Uhrzeit und Zeitzone. Papermind wertet lokale Berichte aus und zeigt fehlende Nachweise und offene Updates je System. Die Nachprüfung installiert keine Updates.",
  "0.59.0":"Unter „Blätter zuordnen“ kannst du Dokumente jetzt mit „Einzeln behalten“ lösen, der Vorschlag kommt dann nicht wieder. „Herausnehmen“ lässt ein Blatt im Archiv, „Papierkorb“ entfernt es. Ganze Dokumente ziehst du einfach aufeinander.",
  "0.58.0":"In der Checkliste für Betreiber steht jetzt zu jedem der neun Punkte ein fertiger Prompt. Du kopierst ihn mit einem Klick und gibst ihn dem Agenten, der deinen Server betreut. Er prüft zuerst nur lesend, belegt seine Ergebnisse und schlägt Korrekturen vor, die du freigibst.",
  "0.57.0":"Dashboard und Galerie bauen sich wieder schneller auf. Die Farbdesigns zeichnen ihre Flächen mit viel weniger Aufwand und sehen dabei fast gleich aus. Beim Öffnen des Dashboards fragt Papermind außerdem nichts mehr doppelt ab, und der Vergleich loser Blätter läuft nur noch, wenn sich im Eingang etwas geändert hat.",
  "0.56.0":"Papermind ist wieder deutlich schneller. Die Arbeit im Hintergrund hat den Server bisher dauerhaft ausgelastet, sobald viele Dokumente im Eingang lagen, auch wenn es nichts zu tun gab. Der Eingang öffnet sich schneller, die Suche nach häufigen Wörtern braucht viel weniger Zeit, und dein Browser lädt die Oberfläche nicht mehr bei jedem Aufruf neu.",
  "0.55.0":"Unter Dashboard → Sicherheit findest du jetzt einen Sicherheitsbericht mit elf lokalen Prüfungen und neun Aufgaben für Betreiber. Du kannst offene Punkte filtern, Maßnahmen nachlesen und den Bericht als PDF drucken. Deine Bestätigungen gelten 30 Tage.",
  "0.54.0":"Beim Importieren siehst du jetzt den Fortschritt: einen Balken, die wievielte Datei gerade übertragen wird und den Hinweis, wenn eine Datei erst aus der Cloud geladen wird. Mit „Anhalten“ brichst du ab, was schon übertragen ist, bleibt im Archiv. Dateien und Ordner wählst du jetzt im selben Kasten und entscheidest, ob Unterordner mit durchsucht werden.",
  "0.53.0":"Gedrehte Seiten springen nicht mehr zurück. Nach dem Drehen erscheint neben den Pfeilen „Ausrichtung speichern“, danach liegt die Seite in jeder Vorschau richtig. Beim Ablegen wird die gezeigte Ausrichtung mitgespeichert. Die Pfeile bleiben beim Drehen an ihrem Platz. Auch unter „Blätter zuordnen“ lassen sich Blätter wieder drehen.",
  "0.52.0":"Im Tresor gibt es jetzt Vorschauen für fast alle Dateien, die auch das Archiv anzeigt. Die Seiten einer PDF siehst du direkt im geöffneten Eintrag. Textdateien, Mails und neuere Office-Dateien erscheinen vereinfacht als Text. Fehlende Vorschauen vorhandener Dateien entstehen beim Öffnen des Tresors.",
  "0.51.0":"PDFs im Tresor zeigen jetzt ein Vorschaubild der ersten Seite. Dein Browser zeichnet es selbst und legt es verschlüsselt ab, der Server sieht es nicht. Für vorhandene PDFs entstehen die Vorschaubilder, sobald du den Tresor öffnest.",
  "0.50.0":"Im Tresor ordnest du Einträge jetzt mit Tags, zum Beispiel für verschiedene Personen. Kreuze mehrere Einträge an und gib ihnen mit einem Klick denselben Tag. Alle Tags stehen links in der Seitenleiste und filtern die Übersicht. Auch sie sind verschlüsselt, der Server kennt sie nicht.",
  "0.49.1":"Beim Ablegen im Tresor siehst du jetzt sofort, welche Datei gerade gelesen oder übertragen wird. Liegt sie noch in der Cloud, steht das dabei. Das Fenster lässt sich jederzeit schließen und der Vorgang abbrechen. Was schon im Tresor liegt, bleibt dort.",
  "0.49.0":"Du legst jetzt fest, welche Geräte Papermind im eigenen Netzwerk öffnen dürfen: schon bei der Einrichtung oder später unter „Einstellungen → Zugriff“. Zur Wahl stehen nur der SSH-Tunnel, bestimmte Geräte oder alle Geräte im eigenen Netzwerk. Die Verbindung läuft verschlüsselt. Abgewiesene Geräte sehen eine Erklärung statt einer leeren Seite, und du kannst sie mit einem Klick in die Liste aufnehmen. Ohne deine Auswahl ändert sich nichts.",
  "0.48.0":"Neu ist der „Tresor“ für Ausweise, Testament und andere wichtige Unterlagen. Dein Browser verschlüsselt alles mit einem eigenen Passwort, auch der Server kann es nicht lesen. Du nimmst Fotos direkt auf oder verschiebst vorhandene Dokumente und Fotos aus dem Archiv und der Galerie. Im Archiv werden sie dabei endgültig gelöscht. Bewahre den Wiederherstellungsschlüssel gut auf, ohne ihn und ohne Passwort ist der Inhalt verloren.",
  "0.47.0":"Die Kachel „Hintergrunddienst“ zeigt jetzt zwei Balken: den aktuellen Lauf und den Gesamtstand über alle Dokumente. Lange Dokumenttitel verdrängen die Balken nicht mehr.",
  "0.46.0":"In der Galerie stehen rechts neben dem Dokument jetzt vier Registerkarten: Metadaten, Zusammenfassung, Text und Verlauf. Die gewählte Karte bleibt beim Blättern offen. Zusammenfassungen lässt du dort direkt schreiben.",
  "0.45.0":"Der Hintergrunddienst hat eine eigene Kachel auf dem Dashboard. Sie zeigt, was er gerade macht, wie weit er ist, wie viele Dokumente er zuletzt bearbeitet hat, welches KI-Modell er nutzt und wie viel Rechenzeit er bekommt. Fehlt ihm etwas, steht der Grund dabei.",
  "0.44.0":"Mit dem neuen „Komplettscan“ liest Papermind alle vorhandenen Dokumente noch einmal, zum Beispiel nach einem Wechsel der KI. Du wählst Zusammenfassung, Metadaten und Texterkennung einzeln aus und nimmst alle Dokumente oder nur die, bei denen etwas fehlt. Unter „Einstellungen → Hintergrunddienst“ erledigt Papermind das auf Wunsch laufend von selbst, mit einem Regler für die Rechenzeit. Jedes Dokument bekommt einen Eintrag im Verlauf mit Datum, KI-Modell und dem, was neu gemacht wurde. Was du selbst eingetragen hast, bleibt.",
  "0.43.0":"Jedes Dokument hat jetzt das Feld „Daten und Verlauf“. Dort stehen das Datum im Text, das Erstelldatum aus der Originaldatei, das Dateidatum, der Import und die letzte Änderung. Darunter siehst du, was mit dem Dokument passiert ist und wer welche Angabe geändert hat. Das Erstelldatum liest Papermind nach dem Update auch aus vorhandenen Dokumenten nach. Das Dateidatum und die alten und neuen Werte merkt es sich ab jetzt.",
  "0.42.0":"Deine KI fasst jetzt ganze Dokumente zusammen, mit Titel, Datum, wichtigsten Punkten, Beträgen, Fristen und dem, was zu erledigen ist. Öffne dazu den neuen Menüpunkt „Zusammenfassungen“ oder klicke bei einem Dokument auf „Zusammenfassen“. Lange Dokumente liest sie abschnittsweise. Wie eine Zusammenfassung aussieht, bestimmst du mit einer Vorlage in Markdown, die du auch als MD-Datei speichern und öffnen kannst.",
  "0.41.0":"Papermind erkennt Absender jetzt auch in der kleinen Zeile über der Anschrift, im Briefkopf neben einem Logo und unter dem Gruß. Dazu kommen ein Briefdatum ohne Ort, wie „19. Februar 2016“, und der Gesamt-Beitrag von Versicherungen. Ein leeres Datumsfeld zeigt in Safari nicht mehr das heutige Datum. Bei vorhandenen Dokumenten hilft „Erneut erkennen“.",
  "0.40.0":"Papermind erkennt beim Dokumentdatum jetzt auch kurze Jahreszahlen wie 02.04.13 und in Verträgen und Kaufbelegen die Angaben Kaufdatum und Vertragsdatum. Fristen wie „bis 02.04.13“ gelten nicht mehr als Dokumentdatum. Bei vorhandenen Dokumenten hilft „Erneut erkennen“.",
  "0.39.1":"In Safari zeigt der Hintergrund jetzt die Farbverläufe statt einer hellen Fläche. Im Eingang bleiben Liste und Angaben innerhalb der Seite, auch wenn darüber viele Hinweise stehen.",
  "0.39.0":"Der Hintergrund zeigt jetzt fließende Farbverläufe mit einem hellen Lichtbogen, immer in der Farbe deines Themes. Unter Einstellungen → Aussehen wählst du, wie dunkel er ist: Leuchtend, Gedämpft, Dunkel, Sehr dunkel oder Einfarbig.",
  "0.38.0":"Es gibt zwölf neue Themes in Pastelltönen: Rosé, Pfirsich, Vanille, Minze, Himmel und Lavendel, jeweils dunkel und hell. Du findest sie unter Einstellungen → Aussehen. Dein jetziges Aussehen bleibt, bis du etwas anderes wählst.",
  "0.37.0":"Papermind gibt es jetzt in fünf Sprachen. Unter Einstellungen → Sprache wählst du Englisch, Deutsch, Französisch, Spanisch oder Italienisch, für alle Benutzer und die Anmeldeseite. Neue Installationen starten auf Englisch, deine bleibt bei Deutsch, bis du etwas anderes wählst. Deine Dokumente, ihre Typen und Tags ändern sich nicht.",
  "0.36.0":"Papermind hat ein neues Aussehen mit Glasflächen und leuchtendem Hintergrund. Unter Einstellungen → Aussehen wählst du aus sieben Themes, darunter ein helles und das bisherige, dazu Akzentfarbe und Hintergrund. Auf dem Dashboard zeigt eine neue Leiste, aus welchen Dokumenttypen dein Archiv besteht. Ein Klick auf ein Feld öffnet die Dokumente.",
  "0.35.1":"Rückfragen, zum Beispiel vor einem Update oder vor dem Löschen, erscheinen jetzt in einem eigenen Fenster im Papermind-Design. Der Knopf sagt, was danach passiert.",
  "0.35.0":"Du kannst jetzt ganze Ordner importieren: Papermind zeigt dir vorher alle Dateien, du wählst aus und vergleichst gleichnamige mit dem Archiv. Wie groß eine Datei sein darf, legst du unter Einstellungen → Dateigröße fest, bis 500 MB. Bei abgelehnten Scans steht jetzt, ob die Datei leer oder zu groß ist. Klare Fälle legt Papermind jetzt schon ab, während andere Dokumente noch auf die Texterkennung warten. Im Eingang siehst du die übrigen Dokumente nach Grund, mit Anzahl und passender Korrektur.",
  "0.34.0":"Das Dashboard gehört jetzt dir: Mit „Anpassen“ verschiebst, entfernst und vergrößerst du Kacheln, größere zeigen mehr. Unter „Suchläufe“ findest und korrigierst du Dubletten, fehlerhafte Dokumente, verdrehte und leere Seiten. Drehungen bleiben dauerhaft gespeichert. Die KI sucht jetzt auch Absender, Datum, Nummer und Beträge, wenn sie fehlen. Alle Einstellungen und Ansichten kannst du sichern und wiederherstellen.",
  "0.33.0":"In den KI-Einstellungen kannst du erlauben, dass Papermind auch Dokumente ablegt, bei denen nur der Typ nicht im Text steht. Sie bekommen das Tag „Typ ungeprüft“, damit du sie später leicht findest. Dokumente mit einer Seite ohne lesbaren Text enden bei erneuter Erkennung nicht mehr mit einem Fehler.",
  "0.32.0":"Im Eingang kannst du die KI noch einmal fragen, wenn der bisherige Vorschlag von einer anderen KI stammt und nicht zum Text passte. Klare Fälle legt Papermind danach selbst ab. Außerdem zählen zusammengesetzte Wörter wie Mietvertrag jetzt als Beleg für den Dokumenttyp.",
  "0.31.2":"Die Updatesuche sagt jetzt auch Bescheid, wenn eine Version auf GitHub eingetragen ist, aber noch den alten Stand enthält. Dauert die Suche bei viel Arbeit länger, wartet „Updates“ auf das Ergebnis. Neue Versionen erscheinen auf GitHub von selbst, sobald alle Tests bestanden sind.",
  "0.31.1":"Das Dashboard zeigt jetzt live, was KI und Agenten tun: ob gerade eine Anfrage läuft, wie viele Tokens die KI heute und in 30 Tagen gebraucht hat und wie oft deine Agenten gefragt haben. Gezählt wird ab diesem Update. Unter Einstellungen → Agenten steht, was ein Agent anders macht als die KI.",
  "0.30.3":"Papermind lehnt selbst erstellte Zertifikate einer KI im eigenen Netzwerk nicht mehr ab, nur weil ihnen eine Formangabe fehlt. Aussteller, Name und Ablaufdatum prüft es weiterhin.",
  "0.30.2":"Läuft deine KI im eigenen Netzwerk mit einem selbst ausgestellten Zertifikat, kannst du es jetzt unter Einstellungen → KI eintragen. Am Server musst du dafür nichts ändern. KI-Modelle, die vor der Antwort länger nachdenken, haben jetzt mehr Platz.",
  "0.30.1":"Gibt es eine neue Version, die sich noch nicht installieren lässt, nennt „Updates“ jetzt den Grund, zum Beispiel laufende Tests. Bisher stand dort nur „Papermind ist aktuell“.",
  "0.30.0":"Unter Einstellungen → KI kannst du jetzt auch einen Online-Anbieter einrichten, zum Beispiel Hetzner. Das ist ausgeschaltet, bis du ausdrücklich zustimmst, denn dabei verlassen die Texte deiner Dokumente das eigene Netzwerk. Eine KI im eigenen Netzwerk arbeitet unverändert weiter.",
  "0.29.0":"Du kannst jetzt deine eigene KI direkt verbinden, zum Beispiel Ollama, LM Studio oder llama.cpp. Trage unter Einstellungen → Lokale KI Adresse und Modell ein. Papermind bringt alle Anweisungen selbst mit und prüft jeden Vorschlag am Text. Ein bereits eingerichteter KI-Dienst arbeitet unverändert weiter.",
  "0.28.2":"Papermind erkennt mehr Dokumenttypen selbst an der Überschrift, zum Beispiel Lieferschein, Befund oder Bescheinigung. Rät die KI einen Typ, der im Text nirgends vorkommt, berichtigt Papermind ihn, wenn der Text einen anderen klar belegt. Das gilt für jede KI, an ihr musst du nichts ändern.",
  "0.28.1":"Papermind bewertet wartende Dokumente neu, nach dem Update und nach jeder erneuten Erkennung. Klare Fälle legt es selbst ab. Lohnabrechnungen erkennt es jetzt am Text, und Tags der KI bleiben beim erneuten Erkennen erhalten.",
  "0.28.0":"Bei einem Update zeigt ein Balken jeden Schritt bis zum Neustart und erklärt, warum er länger dauern kann. Wartende Dokumente halten das Update nicht mehr auf: Papermind macht das laufende fertig und die übrigen nach dem Update.",
  "0.27.0":"Papermind zeigt jetzt, was es im Hintergrund tut: wie viele Dokumente fertig sind, welches gerade an der Reihe ist, welcher Schritt läuft und wie lange es ungefähr noch dauert.",
  "0.26.1":"Rückseiten, auf denen nur Flecken, Falten oder Lochung zu sehen sind, verlangen keine Prüfung mehr. Die Seiten bleiben im Dokument. Auch Briefe und Titel mit Kürzeln oder Rechnungsnummern melden sich seltener. Papermind erkennt jetzt Briefdaten und Referenznummern.",
  "0.26.0":"Der Eingang erklärt jetzt, warum Dokumente dort liegen, welche Gründe es gerade gibt und was Papermind selbst ablegt.",
  "0.25.1":"Dauert die Texterkennung zu lange, zeigt Papermind die Seiten trotzdem an. Du kannst das Dokument ansehen und ablegen, auch wenn der Text fehlt.",
  "0.25.0":"„Angaben prüfen“ passt am Computer auf einen Bildschirm: links die Seite, rechts die wichtigsten Felder. Alles Weitere ist eingeklappt.",
  "0.24.0":"Einen korrigierten Typ übernimmst du jetzt für alle ähnlichen Dokumente auf einmal. Der Knopf dafür steht beim Bearbeiten unter „Typ“. Im Eingang lässt sich die Erkennung für alle Dokumente wiederholen, und mit „Alle ohne Prüfung übernehmen“ legst du alles auf einmal ab.",
  "0.23.0":"Beim Zuordnen führst du jeden Vorschlag direkt zu einem Dokument zusammen. Blätter lassen sich dabei auch drehen.",
  "0.22.1":"„Einstellungen → Scannereingang“ erklärt jetzt, dass Freigaben und Ordner vorher angelegt werden müssen, und wie das geht.",
  "0.22.0":"Papermind holt Scans jetzt selbst aus einem Ordner ab. Unter „Einstellungen → Scannereingang“ nimmst du den Standardordner oder gibst einen eigenen Pfad an.",
  "0.21.0":"Mit Docker zeigt „Updates“ jetzt, ob es eine neue Version gibt, samt den Befehlen zum Kopieren.",
  "0.20.1":"Dubletten werden strenger geprüft: Papermind vergleicht jetzt auch das Bild jeder Seite. Rechnungen mit anderer Nummer gelten nicht mehr als doppelt.",
  "0.20.0":"Papermind sucht im ganzen Archiv nach Dubletten, auch wenn ein Dokument später noch einmal gescannt wird.",
  "0.19.10":"Doppelte Dokumente stehen zum Vergleich nebeneinander. Eins davon lässt sich direkt löschen.",
  "0.19.9":"Neue Anleitungen für automatische Prüfung, Notfallpaket und Langzeitformat unter „Sicherheit“.",
  "0.19.8":"„Sicherheit“ erklärt in einfachen Worten, wie du deine Dokumente selbst prüfst.",
  "0.19.7":"Unter „Sicherungen“ gibt es jetzt eigene Anleitungen für Proxmox, Raspberry Pi und Docker.",
  "0.19.6":"Unter „Sicherungen“ steht jetzt Schritt für Schritt, wie du eine Sicherung einrichtest.",
  "0.19.5":"Die Kachel „Aufgaben“ zeigt, was zu tun ist. Ein Klick führt zur richtigen Stelle.",
  "0.19.4":"Der Info-Knopf sitzt bei jeder Kachel oben rechts.",
  "0.19.3":"Das Dashboard zeigt, was zu erledigen ist. Berichte sind kürzer, Genaues steht in den Details. Das kleine i erklärt jede Kachel.",
  "0.19.2":"Beim Zuordnen zeigt jedes Blatt einen kurzen Text aus dem Inhalt.",
  "0.19.1":"Beim Zuordnen erkennt Papermind leere Blätter. Einzelne Blätter lassen sich löschen.",
  "0.19.0":"Papermind erkennt, welche lose eingescannten Blätter zusammengehören. Im Eingang prüfst du den Vorschlag unter „Blätter zuordnen“ und machst daraus einzelne Dokumente.",
  "0.18.1":"Das Dashboard zeigt die letzte Bestätigung der Schlüsselkopien auch nach einem späteren Fehler an. Ein angebundener Prüfdienst kann die Bestätigung über Neustarts hinweg speichern.",
  "0.18.0":"Unter „Einstellungen → Name“ lässt sich ein eigener Name für dieses Papermind festlegen, zum Beispiel um mehrere Installationen zu unterscheiden.",
  "0.17.0":"Im LXC lässt sich eine neue Version mit einem Befehl oder über das Dashboard installieren. Vorher werden Programm und Datenbank gesichert. Startet die neue Version nicht, kommt die vorherige zurück.",
  "0.16.7":"Sicherheitsupdate. Präparierte Dokumente, viele gleichzeitige Anmeldungen und viele offene Verbindungen können den Dienst nicht mehr lahmlegen. Beim Ändern des Passworts ist die Zahl der Versuche begrenzt.",
  "0.16.6":"Eingaben gehen nicht mehr verloren, und ein Doppelklick bestätigt kein zweites Dokument. Eigene Titel und Tags bleiben bei erneuter Erkennung erhalten. Signierte PDFs, transparente Bilder und Mails mit beschädigten Anhängen werden verarbeitet. Sicherung und Paperless-Import melden, was fehlt.",
  "0.16.5":"Die Installation mit Docker Compose funktioniert, mit HEIC, Office-Dateien und verschlüsselter Sicherung.",
  "0.16.4":"Die Suche findet Wörter mit verbundenen Buchstaben im PDF-Text. Weitergeleitete Mails, mehrseitige TIFFs und sehr große Fotos werden verarbeitet.",
  "0.16.3":"Hinweis bei Seiten, die vermutlich gedreht liegen. Der Installer erklärt, warum er ein Passwort ablehnt.",
  "0.16.2":"Korrektur aus Issue #2.",
  "0.16.1":"Mehr Schutz vor Überlastung und beim Anmelden. Tags, die den Zugriff eines Agenten regeln, vergibt nur noch der Administrator.",
  "0.16.0":"Der Eingang zeigt Scans, die nicht übernommen werden konnten, mit Grund und nächstem Schritt.",
  "0.15.0":"Kleinere Vorschaubilder für eine schnellere Galerie, Schonfrist für nicht lesbare Mails und eine Anmeldesperre je Gerät.",
  "0.14.1":"Papermind lässt sich mit einem passenden HTTPS-Zertifikat auch über eine freigegebene lokale IPv4-Adresse öffnen.",
  "0.14.0":"Unter Einstellungen → Agenten kannst du Leserechte wählen und mit einem kopierbaren Prompt die Verbindung testen. Lokale MCP-Agenten können Papermind direkt erreichen.",
  "0.13.1":"Unter Agenten zeigt eine Grafik laufende MCP-Anfragen, den letzten Kontakt und die Aktivität der letzten 24 Stunden.",
  "0.13.0":"Unter Einstellungen → Agenten verwaltest du lokale MCP-Zugänge und Leserechte nach Typ, Datum, Absender oder Tag.",
  "0.12.1":"Im Eingang siehst du den Grund und den nächsten Schritt direkt über dem Dokument. „Erneut erkennen“ startet die Texterkennung dort mit einem Klick.",
  "0.12.0":"Die Texterkennung erhält bei mehr Seiten automatisch mehr Zeit. Unter Lokale KI kannst du ein Zeitlimit einstellen oder nach Modellgröße und Seitenzahl berechnen lassen.",
  "0.11.0":"Fehler werden in einfacher Sprache erklärt. Die technischen Angaben stehen aufklappbar darunter.",
  "0.10.1":"Erneut importierte Dokumente kommen aus dem Papierkorb in den Eingang zurück.",
  "0.10.0":"Scannereingang in den Einstellungen prüfen und wechseln, wenn der lokale Verteiler verbunden ist.",
  "0.9.2":"Zentrierter Dokumentzoom und Vollbild im Papermind-Fenster ohne Browserwechsel.",
  "0.9.1":"Das Symbol für Dokumentrechte ist jetzt genauso groß wie die übrigen Symbole der Seitenleiste.",
  "0.9.0":"E-Mail-Importregeln je Postfach ansehen, bearbeiten, pausieren und hinzufügen.",
  "0.8.0":"Direkte Einstellungen in der Seitenleiste, übersichtliche Benutzerliste und konfigurierbare IMAP-Konten.",
  "0.7.0":"Automatische Ablage bei eindeutiger KI-Einordnung und konkrete Prüfgründe bei Unsicherheit.",
  "0.6.1":"Prüfgrund und nächste Schritte direkt im Eingang.",
  "0.6.0":"Arbeitslisten, Eingangsverlauf und direkte Filter im Dashboard.",
  "0.5.0":"LXC-Installation mit Ersteinrichtung und lokaler Entschlüsselung im Browser.",
  "0.4.1":"Wöchentliche Wiederanlaufprobe auf dem Server mit einmaligem Prüfschlüssel.",
  "0.4.0":"Einrichtung auf einem neuen Gerät, verschlüsseltes Notfallpaket und geprüfte Wiederherstellung.",
  "0.3.1":"Wöchentliche Wiederanlaufprobe mit Prüfbericht und Warnung bei fehlgeschlagenen oder verspäteten Läufen.",
  "0.3.0":"Sicherheit, Sicherungen und Updates im Dashboard. Details und Verlauf lassen sich einzeln öffnen.",
  "0.2.3":"Automatische Installation mit Sicherung und Wiederherstellung bei Fehlern.",
  "0.2.2":"Automatische Versionierung und Veröffentlichung.",
  "0.2.1":"Versionsanzeige in Anmeldung und Verwaltung."
};
function renderOperations(result){
  const pdf=result?.pdfa, host=result?.host;
  const stamp=t=>t?new Date(t*1000).toLocaleString(locale,{day:"2-digit",month:"2-digit",
    year:"numeric",hour:"2-digit",minute:"2-digit",timeZone:"Europe/Berlin"}):tr("Kein Nachweis");
  const line=(key,value,alert=false)=>'<div class="row'+(alert?' attention':'')+'"><span>'+esc(key)+'</span><span>'+esc(value)+'</span></div>';
  const backup=$("backupBox"),update=$("updateBox");
  const current=$("updateTitle").textContent.trim().slice(1);
  const known=host && !host.stale;
  const absent=host?tr("Bericht veraltet"):tr("Keine Meldung");
  const notes=releaseNotes[current] && tr(releaseNotes[current]);
  const version=line(tr("Installierte Version"),"v"+current)+(notes?'<p>'+esc(notes)+'</p>':"");
  const kit=host?.keykit;
  $("kitStatus").innerHTML=(kit && known ?
    line(tr("Schlüsseldateien bei Prüfung"),decimal(kit.count))+
    line(tr("Paket geöffnet"),stamp(kit.checked))+
    line(tr("Archiv aus Paket wiederhergestellt"),stamp(kit.tested),!kit.tested):
    line(tr("Prüfnachweis"),known?tr("Ausstehend"):absent,true))+
    "<small>" + tr("Offline-Kopie nicht bestätigt. Paket und Passwort getrennt aufbewahren. Erstellung und Prüfung im lokalen Einrichtungsassistenten. Hier werden keine Schlüssel hochgeladen.") + "</small>";
  const kitText=kit && known?(kit.tested?tr("Getestet"):tr("Noch nicht getestet")):tr("Keine Meldung");
  $("kitShort").hidden=$("kitStatus").hidden=!(kit && known);
  $("kitShort").innerHTML=line(tr("Notfallpaket"),kitText,!!(kit && known && !kit.tested));
  $("pdfShort").hidden=$("pdfStatus").hidden=!(pdf?.passed || pdf?.failed);
  $("pdfShort").innerHTML=pdf?line(tr("Langzeitformat PDF/A"),pdf.failed?tr("{0} fehlgeschlagen", decimal(pdf.failed)):tr("{0} von {1} geprüft", decimal(pdf.passed), decimal(pdf.total)),!!pdf.failed):"";
  $("pdfStatus").innerHTML=pdf?
    line(tr("Geprüfte Fassungen"),tr("{0} von {1}", decimal(pdf.passed), decimal(pdf.total)))+
    line(tr("Passwortgeschützt"),decimal(pdf.protected))+
    line(tr("Ohne PDF-Fassung"),decimal(pdf.missing))+
    line(tr("Noch ungeprüft"),decimal(pdf.unknown),!!pdf.unknown)+
    line(tr("Prüfung fehlgeschlagen"),decimal(pdf.failed),!!pdf.failed)+
    (pdf.retry?line(tr("Erneute Erstellung vorgemerkt"),decimal(pdf.retry),true):"")+
    "<small>" + tr("Pro Dokument zählt die bevorzugte Archivfassung. Die PDF/A-Prüfung ist unabhängig von der Signaturprüfung.") + "</small>":
    tr("Prüfdaten nicht verfügbar");
  const noReport={title:tr("Kein aktueller Bericht vom Server"),
    what:tr("Papermind weiß gerade nicht, ob Sicherungen und Updates zuletzt geklappt haben. Das heißt nicht, dass etwas kaputt ist."),
    step:tr("Warte einige Minuten. Prüfe dann, ob der Server läuft.")};
  const manual={title:tr("Neue Versionen installierst du selbst"),
    what:tr("Auf diesem Gerät ist kein Dienst eingerichtet, der nach neuen Versionen sucht oder sie installiert. Das ist kein Fehler."),
    step:tr("Sichere zuerst dein Archiv. Hol dann den neuen Stand von GitHub und wiederhole die Installation wie in der README.")};
  const own=result?.updates;
  if(own?.docker)dockerUpdates(own,current,version,stamp,line);
  else if(own)renderUpdates(own,current,version,stamp,line);
  const care=[];
  if(known && !kit?.tested)care.push({title:tr("Notfallpaket testen"),action:"security"});
  if(pdf?.failed)care.push({title:tr("{0} fehlgeschlagen", plural(pdf.failed,tr("PDF/A-Prüfung"),tr("PDF/A-Prüfungen"))),action:"security",alarm:true});
  setTodos("care",result?care:null);
  if(!host){
    setTodos("backup",result?[backupSetup]:null);
    if(!own)setTodos("updates",result?[]:null);
    if(!own)update.dataset.state="stale";
    backup.dataset.state="stale";
    $("backupTitle").textContent=absent;
    $("backupNote").textContent=result?tr("Sicherung einrichten"):tr("Server nicht erreichbar");
    if(result)backupGuide(backup);
    if(result&&!own)moreRows("updateMore",[[tr("Installation"),tr("Von Hand")],[tr("Neu in dieser Version"),tr(releaseNotes[current]||"–"),"l long"]]);
    else explainPanel($("backupDetails"),[noReport],"");
    if(own)return;
    $("updateNote").textContent=result?tr("Von Hand aktualisieren"):absent;
    explainPanel($("updateDetails"),[result?manual:noReport],version);
    return;
  }
  const daily=host.daily, safety=host.safety, now=Date.now()/1000;
  const overdue=!daily || now-daily.at>36*3600 || daily.at>now+60;
  const keyChecked=host.keycheck && host.keycheck<=now+60 ? host.keycheck : 0;
  const keyLate=!keyChecked || now-keyChecked>36*3600;
  const drill=host.drill;
  const drillFailed=host.drill_error || ["failed","interrupted","invalid"].includes(drill?.state);
  const testing=drill?.state==="running";
  const lastGood=drill?.last || host.restore;
  const drillLate=!testing && (!lastGood || now-lastGood>8*86400);
  const drillPhases={prepare:tr("Vorbereitung"),restore:tr("Entschlüsselung und Dateiprüfung"),boot:tr("Kaltstart"),
    web:tr("Anwendungstest"),cleanup:tr("Bereinigung"),complete:tr("Abgeschlossen")};
  const drillLabel={ok:tr("Bestanden"),running:tr("Läuft"),failed:tr("Fehlgeschlagen"),interrupted:tr("Unterbrochen"),
    invalid:tr("Ungültiger Bericht")}[drill?.state] || tr("Noch kein automatischer Lauf");
  const drillDuration=drill?.end && drill.start?Math.max(0,drill.end-drill.start):null;
  const backupFail=host.storage_error||host.daily_error||host.safety_error||host.keys_error;
  const disabled=!host.daily_timer||!host.keys_timer||!host.drill_timer;
  const history=host.history||[], last=history[0];
  const failed=host.update_error || ["rolled-back","install-failed","failed","rejected","preflight-rejected"].includes(last?.state);
  const label=updateLabels[last?.state];
  const asOf="<small>" + tr("Berichtsstand {0} Uhr · Ortszeit Berlin", esc(stamp(host.at))) + "</small>";
  const on=v=>v?tr("Aktiv"):tr("Inaktiv");
  const detail=(item,empty)=>item?stamp(item.at)+" · "+sizeGiB(item.size):empty;
  backup.dataset.state=!known?"stale":backupFail||drillFailed?"alarm":disabled||overdue||keyLate||drillLate?"stale":testing?"pending":"ok";
  $("backupTitle").textContent=!known?absent:backupFail?tr("Sicherung prüfen"):drillFailed?tr("Probelauf fehlgeschlagen"):disabled?tr("Automatik ausgeschaltet"):
    !daily?tr("Keine Sicherung"):overdue?tr("Sicherung überfällig"):keyLate?tr("Schlüssel prüfen"):drillLate?tr("Probelauf überfällig"):testing?tr("Probelauf läuft"):tr("Sicherung geprüft");
  $("backupNote").textContent=daily?detail(daily,""):tr("Tägliche Datensicherung");
  const lastCopy=daily?tr("Die letzte bestätigte Sicherung ist vom {0} Uhr.", stamp(daily.at)):tr("Es gibt noch keine bestätigte Sicherung.");
  const reachable=tr("Prüfe, ob der Server und TrueNAS laufen und genug Speicherplatz frei ist.");
  const issues=[];
  const issue=(when,title,what,step)=>{if(when)issues.push({title,what,step})};
  if(!known)issues.push(noReport);
  else {
    issue(host.storage_error,tr("Speicher für Sicherungen nicht erreichbar"),tr("Papermind kann gerade keine neue Sicherung speichern. {0}", lastCopy),tr("Prüfe, ob TrueNAS eingeschaltet und im Netzwerk erreichbar ist."));
    issue(host.daily_error&&!host.storage_error,tr("Letzte Sicherung hat nicht geklappt"),tr("{0} Deine Dokumente im Archiv sind davon nicht betroffen.", lastCopy),reachable);
    issue(!host.daily_error&&!host.storage_error&&overdue,daily?tr("Sicherung ist überfällig"):tr("Noch keine Sicherung"),lastCopy,reachable);
    issue(host.safety_error,tr("Sicherung vor einem Update hat nicht geklappt"),tr("Vor jedem Update legt Papermind eine eigene Sicherung an. Die letzte davon wurde nicht bestätigt."),reachable);
    issue(host.keys_error||keyLate,tr("Sicherung der Schlüssel prüfen"),
      host.keys_error?tr("Die letzte Prüfung der Schlüsselkopien meldet einen Fehler."):
      keyChecked?tr("Die letzte Bestätigung der Schlüsselkopien ist älter als 36 Stunden."):
      tr("Für die Schlüsselkopien fehlt eine gültige Bestätigung."),
      tr("Prüfe den Dienst für die Schlüsselkopien und seinen Statusbericht."));
    issue(drillFailed,tr("Probelauf der Wiederherstellung hat nicht geklappt"),tr("Papermind testet jede Woche, ob sich das Archiv aus einer Sicherung wiederherstellen lässt. Der letzte Test ist nicht durchgelaufen. Dein Archiv läuft normal weiter."),tr("Lösche keine Sicherungen. Lass die Ursache klären, bevor du dich auf die Sicherung verlässt."));
    issue(!drillFailed&&drillLate,tr("Probelauf der Wiederherstellung ist überfällig"),tr("Seit mehr als acht Tagen wurde nicht bestätigt, dass sich das Archiv aus einer Sicherung wiederherstellen lässt."),tr("Prüfe, ob der Server am Sonntagmorgen läuft. Verpasste Tests holt er nach."));
    issue(disabled,tr("Automatik ist ausgeschaltet"),tr("Mindestens eine automatische Sicherung oder Prüfung läuft nicht mehr von selbst."),tr("Welche es ist, steht in den technischen Details. Sie muss auf dem Server wieder eingeschaltet werden."));
  }
  backupTodos(issues);
  explainPanel($("backupDetails"),issues,(!known?'<p class="attention">' + tr("Veralteter Bericht. Angaben beziehen sich auf den letzten Stand.") + "</p>":"")+
    (host.storage_error?'<p class="attention">' + tr("Sicherungsziel nicht erreichbar.") + "</p>":"")+
    line(tr("Tägliche Sicherung · 02:15 Uhr"),on(host.daily_timer),!host.daily_timer)+
    line(tr("Letzte tägliche Kopie"),detail(daily,tr("Keine bestätigte Kopie")),overdue)+
    line(tr("SHA-256 nach Rücklesen"),host.daily_error?tr("Prüfung oder Sicherung fehlgeschlagen"):daily?tr("Bestanden") + " · " + stamp(daily.checked):tr("Nicht bestätigt"),host.daily_error)+
    line(tr("Letzte Kopie vor einem Update"),host.safety_error?tr("Prüfung fehlgeschlagen"):detail(safety,tr("Keine bestätigte Kopie")),host.safety_error)+
    line(tr("Vorhandene Kopien"),tr("{0} täglich · {1} vor Updates", daily?.count??"–", safety?.count??"–"))+
    line(tr("Verschlüsselung"),daily||safety?tr("Hybrid · ML-KEM-768 + X25519"):tr("Nicht bestätigt"))+
    line(tr("Schlüsselkopien · zuletzt bestätigt"),stamp(keyChecked),keyLate)+
    (host.keys_error?line(tr("Letzte Schlüsselprüfung"),tr("Fehlgeschlagen"),true):"")+
    (!host.keys_timer?line(tr("Schlüsselprüfung"),tr("Zeitplan inaktiv"),true):"")+
    "<h3>" + tr("Wiederanlaufprobe") + "</h3>"+
    line(tr("Serverzeitplan · Sonntag 06:00 Uhr"),on(host.drill_timer),!host.drill_timer)+
    line(tr("Letzter Lauf"),drillLabel,drillFailed)+
    (host.drill_error?'<p class="attention">' + tr("Der Prüfdienst meldet einen Fehler.") + "</p>":"")+
    (drill?.automatic?line(tr("Prüfverfahren"),tr("Wochensicherung · Einmalschlüssel")):"")+
    (drill?.phase && drill.state!=="ok"?line(tr("Prüfschritt"),drillPhases[drill.phase],drillFailed):"")+
    (drill?.start?line(tr("Beginn"),stamp(drill.start)):"")+
    (drill?.backup?line(tr("Getestete Sicherung"),stamp(drill.backup)):"")+
    (drill?.version?line(tr("Getestete Version"),"v"+drill.version):"")+
    (drillDuration!==null?line(tr("Dauer"),tr("{0} Min. {1} Sek.", Math.floor(drillDuration/60), drillDuration%60)):"")+
    (drill?.documents?line(tr("Geprüfter Bestand"),tr("{0} Dokumente · {1} Dateien", decimal(drill.documents), decimal(drill.files))):"")+
    line(tr("Letzte erfolgreiche Probe"),lastGood?stamp(lastGood):tr("Kein Nachweis"),drillLate)+
    (drillLate?'<p class="attention">' + tr("Wiederanlaufprobe überfällig. Bitte den Prüfdienst und das Sicherungsziel kontrollieren.") + "</p>":"")+
    (drill?.state==="ok"?"<small>" + tr("Prüfsummen, Datenbank, Kaltstart, Anmeldung, Suche, Vorschau, MCP und Abmeldung geprüft. Testdaten entfernt und Testsystem ausgeschaltet.") + "</small>":"")+
    "<small>" + tr("Der Server holt verpasste Termine nach. Der automatische Test verwendet keinen privaten Notfallschlüssel. Das Notfallpaket separat prüfen.") + "</small>" + asOf,
    line(tr("Letzte Sicherung"),daily?stamp(daily.at):tr("Keine"),overdue)+(daily?'<div class="l onlyTile">'+line(tr("Größe"),sizeGiB(daily.size))+line(tr("Kopien"),decimal(daily.count))+'</div>':"")+
    line(tr("Wiederherstellung getestet"),lastGood?stamp(lastGood):tr("Noch nie"),drillLate));
  if(own)return;
  update.dataset.state=!known?"stale":failed?"alarm":!host.update_timer?"stale":host.queued?"pending":"ok";
  $("updateNote").textContent=!known?absent:failed?(last && last.state!=="installed"?label:tr("Updatefehler")):
    !host.update_timer?tr("Automatik ausgeschaltet"):host.queued?tr("{0} wartet auf Installation", host.queued):tr("Automatik aktiv");
  const updateIssues=[];
  if(!known)updateIssues.push(noReport);
  else {
    if(failed)updateIssues.push({title:tr("Letztes Update hat nicht geklappt"),
      what:last?.state==="rolled-back"?tr("Papermind hat den Fehler bemerkt und die vorherige Version wiederhergestellt. Du kannst normal weiterarbeiten."):
        ["rejected","preflight-rejected"].includes(last?.state)?tr("Das Update wurde vor der Installation gestoppt. An deinem Archiv wurde nichts geändert."):
        tr("Das Update konnte nicht abgeschlossen werden. Angezeigt wird weiterhin Version {0}.", current),
      step:tr("Du musst nichts sofort tun. Gib die technischen Details weiter, wenn du nach der Ursache suchen lässt.")});
    if(!host.update_timer)updateIssues.push({title:tr("Automatische Updates sind ausgeschaltet"),
      what:tr("Neue Versionen werden nicht mehr von selbst installiert. Papermind läuft normal weiter."),
      step:tr("Die Automatik muss auf dem Server wieder eingeschaltet werden.")});
  }
  updateTodos(known?updateIssues:[]);
  explainPanel($("updateDetails"),updateIssues,version+
    (!known?'<p class="attention">' + tr("Der letzte Bericht ist veraltet.") + "</p>":"")+
    line(tr("Automatische Installation"),on(host.update_timer),!host.update_timer)+
    line(tr("Warteschlange"),host.queued??"–")+
    (host.update_error?'<p class="attention">' + tr("Letzter Updateversuch fehlgeschlagen. Lokalen Prüfbericht kontrollieren.") + "</p>":"")+
    "<h3>" + tr("Installationsverlauf") + "</h3>"+
    (history.map(r=>line("v"+r.version+" · "+stamp(r.at),updateLabels[r.state],
      ["rolled-back","install-failed","failed","rejected","preflight-rejected"].includes(r.state))).join("")||"<small>" + tr("Noch keine automatischen Installationen.") + "</small>")+
    "<small>" + tr("Vor jedem Wechsel wird das Archiv gesichert. Schlägt die Prüfung nach der Installation fehl, wird die vorherige Version wiederhergestellt.") + "</small>" + asOf,
    line(tr("Automatische Updates"),on(host.update_timer),!host.update_timer)+(notes?'<p class="l">'+esc(notes)+'</p>':""));
}
// Installations made with install.sh. A click only leaves a request, the server does the rest.
let updateWish=null, updateSeen=null, updateLost=null;
const updateSteps={
  request:[1,tr("Neue Version wird geladen")], preflight:[2,tr("Neue Version wird vorbereitet")],
  "waiting-idle":[3,tr("Laufendes Dokument wird beendet")], backup:[4,tr("Papermind wird gesichert")],
  installing:[5,tr("Neue Version startet")], restart:[5,tr("Papermind startet neu")]
};
function drawUpdate(name,at){
  const bar=$("updateBar");
  bar.hidden=!name;
  if(!name)return;
  const [step,label]=updateSteps[name], minutes=at?Math.floor((Date.now()/1000-at)/60):0;
  // The step that is running counts half. How long it takes depends on network and server.
  bar.value=step-.5;
  $("updateNote").textContent=tr("Schritt {0} von 5", step) + " · " + label + (minutes>0?" · " + tr("seit {0} Min.", minutes):"");
}
function newer(a,b){
  const x=a.split(".").map(Number),y=b.split(".").map(Number);
  for(let i=0;i<3;i++)if(x[i]!==y[i])return x[i]>y[i];
  return false;
}
function renderUpdates(u,current,version,stamp,line){
  const last=u.history[0], running=["preflight","waiting-idle","backup","installing"].includes(last?.state);
  // The page still belongs to the former version when the new one is already running.
  if((updateWish||updateSeen) && u.installed && u.installed!==current && !running){location.reload();return}
  updateLost=null;updateSeen=running?last.state:null;
  if(updateWish && !u.requested && !running && Date.now()-updateWish>8000)updateWish=null;
  const busy=running||u.requested||!!updateWish;
  const available=u.latest && newer(u.latest,current);
  const failed=["rolled-back","install-failed"].includes(last?.state);
  const box=$("updateBox");
  box.dataset.state=busy||available||u.pending&&!u.error&&!failed?"pending":failed?"alarm":u.checked&&!u.error?"ok":"stale";
  $("updateNote").textContent=running?updateLabels[last.state]:busy?tr("Anfrage läuft"):
    available?tr("v{0} ist verfügbar", u.latest):failed?updateLabels[last.state]:u.error?tr("Suche prüfen"):
    u.pending?tr("Neue Version noch nicht bereit"):u.checked?tr("Aktuell"):tr("Noch nicht gesucht");
  const installing=running || updateWish && updateAction==="install";
  drawUpdate(installing?(running?last.state:"request"):null,running?last.at:0);
  const problems=[];
  if(!busy && failed)problems.push({title:tr("Letztes Update hat nicht geklappt"),
    what:last.state==="rolled-back"?tr("Version {0} ist nicht sauber gestartet. Papermind hat die vorherige Version samt Datenbank wiederhergestellt.", last.version):
      tr("Die Aktualisierung auf Version {0} ist fehlgeschlagen.", last.version),
    step:last.state==="rolled-back"?tr("Du kannst normal weiterarbeiten. Prüfe die zuletzt hochgeladenen Dokumente im Eingang."):tr("Prüfe den Dienst auf dem Server.")});
  else if(!busy && u.error)problems.push({title:tr("Aktualisierung angehalten"),what:said(u.error),
    step:tr("Versuche es später erneut. Papermind läuft in der bisherigen Version weiter.")});
  updateTodos(problems,!busy && available?u.latest:"");
  explainPanel($("updateDetails"),problems,version+
    line(tr("Letzte Suche"),u.checked?stamp(u.checked):tr("Noch nicht gesucht"))+
    (u.kept.length?line(tr("Von Hand angepasst, nicht ersetzt"),u.kept.join(", "),true):"")+
    "<h3>" + tr("Installationsverlauf") + "</h3>"+
    (u.history.map(r=>line("v"+r.version+" · "+stamp(r.at),updateLabels[r.state]||tr("Unbekannt"),
      ["rolled-back","install-failed","stopped"].includes(r.state))).join("")||"<small>" + tr("Noch keine Aktualisierungen.") + "</small>")+
    "<small>" + tr("Papermind fragt einmal täglich bei GitHub nach einer neuen Version. Vor der Installation sichert es Programm und Datenbank. Startet die neue Version nicht, kommt die vorherige zurück.") + "</small>");
  moreRows("updateMore",[[tr("Letzte Suche"),u.checked?stamp(u.checked):tr("Noch nie")],[tr("Letztes Update"),last?"v"+last.version:"–"],[tr("Neu in dieser Version"),tr(releaseNotes[current]||"–"),"l long"]]);
  const offer=document.createElement("div");
  offer.className="updateOffer";
  const text=document.createElement("p");
  text.textContent=running?(updateReasons[last.state]?
    (last.state==="preflight"?tr("Version {0} wird vorbereitet.", last.version):tr("Version {0} ist vorbereitet.", last.version))+" "+updateReasons[last.state]:
    tr("{0}. Papermind ist gleich kurz nicht erreichbar.", updateLabels[last.state])):
    busy?tr("Der Server bearbeitet die Anfrage."):
    available?tr("Version {0} ist verfügbar.", u.latest):u.pending?tr("{0} Suche später noch einmal.", said(u.pending)):u.checked?tr("Papermind ist aktuell."):tr("Noch nicht nach einer neuen Version gesucht.");
  offer.append(text);
  const button=(label,action,primary)=>{
    const b=document.createElement("button");
    b.type="button";b.textContent=label;b.disabled=busy;
    if(primary)b.className="primary";
    b.onclick=()=>askForUpdate(action,u.latest);
    offer.append(b);
  };
  if(available)button(tr("Version {0} installieren", u.latest),"install",true);
  button(tr("Jetzt suchen"),"check");
  $("updateDetails").prepend(offer);
  clearTimeout(updateTimer);
  if(busy)updateTimer=setTimeout(operationsStatus,3000);
}
let updateTimer, updateAction="";
async function askForUpdate(action,latest){
  if(action==="install" && !await ask(tr("Version {0} jetzt installieren?", latest),tr("Die Vorbereitung dauert einige Minuten. Danach ist Papermind kurz nicht erreichbar und du musst dich neu anmelden."),tr("Installieren")))return;
  try {
    await api("/api/update/"+action,"POST");
    updateWish=Date.now();updateAction=action;
  } catch(e) {notice(e.message,e.technical)}
  operationsStatus();
}
let opsRequest=0;
async function operationsStatus(){
  const requestId=++opsRequest;
  let result;
  try {result=await api("/api/operations");} catch {
    // The server restarts during an update. Keep the last report and ask again.
    if(updateWish||updateSeen){
      updateLost??=Date.now()/1000;
      if(Date.now()/1000-updateLost>600){
        drawUpdate(null);
        $("updateNote").textContent=tr("Papermind antwortet nicht. Prüfe den Server.");
      } else if(updateSeen)drawUpdate("restart",updateLost);
      clearTimeout(updateTimer);updateTimer=setTimeout(operationsStatus,3000);return;
    }
    result=null;
  }
  if(requestId===opsRequest)renderOperations(result);
}

async function securityStatus() {
  if(view==="dashboard")operationsStatus();
  let s;
  try {s=await api("/api/integrity");} catch {s={state:"invalid",help:{title:tr("Prüfergebnis nicht abrufbar"),
    what:tr("Papermind konnte das Ergebnis der Sicherheitsprüfung gerade nicht laden."),
    step:tr("Prüfe deine Netzwerkverbindung und lade die Seite in einigen Minuten neu.")}};}
  setTodos("security",s.help?[{title:said(s.help.title),action:"security",alarm:true}]:[]);
  const warn=$("integrityAlert");
  warn.hidden=["ok","pending","unconfigured"].includes(s.state);
  const title=said(s.help?.title) || securityLabels[s.state];
  const none=s.state==="unconfigured";
  $("securityGuide").hidden=!none;
  $("integrityShort").hidden=$("checkReport").hidden=$("checkHistory").hidden=none;
  warn.textContent=title + " · " + tr("Erklärung im Dashboard unter Sicherheit");
  $("integrityHelp").hidden=!s.help;
  $("integrityHelp").innerHTML=s.help ? helpBox({title:said(s.help.title),step:said(s.help.step)}) : "";
  $("integrityWhy").textContent=said(s.help?.what) || "";
  const brief=(key,value)=>'<div class="row"><span>'+key+'</span><span>'+esc(value)+'</span></div>';
  $("integrityShort").innerHTML=(s.help ? "" : brief(tr("Dokumente"),{ok:tr("Unverändert"),pending:tr("Werden geprüft")}[s.state] || tr("Prüfung nicht eingerichtet")))+
    (s.end ? brief(tr("Zuletzt geprüft"),securityTime(s.end)) : "");
  const box=$("integrityBox");
  box.hidden=false;
  $("integrityTitle").textContent=title;
  box.dataset.state=s.state;
  const full=s.last_full;
  $("integrityTime").textContent=tr("Vollprüfung · {0} · täglich 01:15 Uhr", securityTime(full?.end));
  const metric=(label,n)=>'<div><small>'+label+'</small><strong>'+ (Number.isInteger(n)?decimal(n):"–")+'</strong></div>';
  $("integrityTotals").innerHTML=metric(tr("Dokumente"),s.total)+metric(tr("Dateien im Prüflauf"),s.files)+
    metric(tr("Originale geschützt"),s.locked)+metric(tr("Verkettete Ereignisse"),s.events);
  $("dualStatus").textContent=s.help ? tr("Ansehen") : {ok:tr("Dokumente unverändert"),pending:tr("Einen Moment")}[s.state] || tr("Freiwillige Prüfung");
  if(none)securityGuide();
  moreRows("securityMore",none?[[tr("Automatische Prüfung"),tr("Keine")],[tr("Eigene Prüfung"),todoHidden.has("check")?tr("Eingerichtet"):tr("Nicht bestätigt")],[tr("Anleitung"),tr("Kachel anklicken"),"l"]]:
    [[tr("Dokumente"),s.help?tr("Bitte ansehen"):s.state==="ok"?tr("Unverändert"):tr("Werden geprüft")],[tr("Zuletzt geprüft"),s.end?lastTime(s.end):tr("Ausstehend")],
      ...[[tr("Geprüfte Dokumente"),s.total],[tr("Geprüfte Dateien"),s.files],[tr("Originale geschützt"),s.locked],[tr("Verkettete Ereignisse"),s.events]]
        .map(([name,n])=>[name,Number.isInteger(n)?decimal(n):"–","l"])]);
  $("integrityDetail").textContent=s.end ? tr("Stand {0}", securityTime(s.end)) + " · "+
    (s.anchored?tr("TrueNAS-Snapshot geschützt"):s.ok?tr("TrueNAS-Bestätigung ausstehend"):reasonLabel(s.reason)) : tr("Keine bestätigten Daten");
  if(s.end)$("integrityDetail").append(s.dual_verified ? " · " + tr("Ed25519 und ML-DSA-65 gültig") : " · " + tr("Bestätigung durch beide Signaturen (Ed25519 und ML-DSA-65) fehlt"));
  $("integrityReports").innerHTML=(s.reports||[]).map(r=>'<div class="row"><span>' + esc(securityTime(r.end))+
    " · " + (r.full?tr("Vollprüfung"):tr("Kurzprüfung")) + "</span><span>" + esc(reasonLabel(r.reason))+(r.hybrid?" · Ed25519 + ML-DSA-65":" · Ed25519")+" · "+tr("{0} Dateien", decimal(r.files)) + "</span></div>").join("") || tr("Noch kein Prüfbericht");
}
securityStatus();
setInterval(()=>{if(!document.hidden)securityStatus()},60000);

let paused = false, trendData = [], lastStats = "", previousTrend = "";
const workButtons = [...document.querySelectorAll("#workList button")];
function openList(name, options={}, destination="all") {
  return reset(destination, "", {name, period:"any", basis:"imported", sort:"imported_desc", ...options});
}
for(const button of workButtons){
  button.disabled = true;
  const name = button.firstChild.textContent.trim();
  const focus = button.dataset.work;
  button.onclick = () => openList(name, {focus}, focus==="untagged" ? "gallery" : "all");
}
function drawTrend(){
  const span = Number($("trendPeriod").value);
  if(!trendData.length)return;
  const key = span+JSON.stringify(trendData);
  if(key===previousTrend)return;
  previousTrend=key;
  const days = trendData.slice(-span);
  const sum = data => data.reduce((n,d)=>n+d.count,0);
  const total = sum(days), change = total-sum(trendData.slice(-2*span,-span));
  const top = Math.max(1,...days.map(d=>d.count));
  const label = n => decimal(n)+(n===1?" " + tr("Dokument"):" " + tr("Dokumente"));
  const button = $("trendTotal");
  button.textContent = label(total)+(total?" ›":"");
  button.disabled = !total;
  button.onclick = () => openList(tr("Letzte {0} Tage", span),{period:span===7?"seven":"thirty"});
  $("trendCompare").textContent = tr("{0} ggü. den {1} Tagen davor", (change>0?"+":"")+decimal(change), span);
  $("trendFrom").textContent = trendStart.format(new Date(days[0].day));
  const bars = $("trendBars");
  const picker = $("trendDay");
  picker.hidden = !total || span!==30;
  picker.replaceChildren(new Option(tr("Tag auswählen"),""));
  for (const {day,count} of days.slice().reverse()) {
    if(count)picker.add(new Option(fmt(day)+" · "+label(count),day));
  }
  const focused = document.activeElement?.dataset.day;
  bars.replaceChildren();
  const hint = $("trendHint");
  const clear = () => {hint.textContent=total?tr("Tag auswählen"):tr("Keine Eingänge")};
  clear();
  for(const {day,count} of days){
    const b = document.createElement("button");
    const text=fmt(day)+" · "+label(count);
    b.title=text;
    b.dataset.day=day;
    b.setAttribute("aria-label",text);
    b.disabled=!count;
    const h=count?Math.max(7,Math.round(100*count/top)):3;
    b.innerHTML='<svg viewBox="0 0 20 100" preserveAspectRatio="none" aria-hidden="true"><rect y="'+(100-h)+'" width="20" height="'+h+'" rx="2"/></svg>';
    b.onmouseenter=b.onfocus=()=>{hint.textContent=text};
    b.onmouseleave=b.onblur=clear;
    b.onclick=()=>openList(tr("Eingang am {0}", fmt(day)),{imported_on:day});
    bars.append(b);
    if(day===focused)b.focus({preventScroll:true});
  }
}
$("trendPeriod").onchange=drawTrend;
$("trendDay").onchange=()=>{
  const day=$("trendDay").value;
  $("trendDay").value="";
  if(day)openList(tr("Eingang am {0}", fmt(day)),{imported_on:day});
};
function updateClock(){
  $("dashTime").textContent=lastStats+(paused?" · " + tr("Pausiert"):" · " + tr("Alle 5 Sekunden"));
}
$("dashPause").onclick=()=>{
  paused=!paused;
  ++dashRequest;
  $("dashPause").setAttribute("aria-pressed",paused);
  $("dashPause").textContent=paused?tr("Fortsetzen"):tr("Pause");
  updateClock();
  if(!paused)dashboard();
};
$("dashReload").onclick=()=>{securityStatus();dashboard()};
const dashboardReport=()=>api("/api/dashboard?"+new URLSearchParams({category:$("logFilter").value,before:logPages.at(-1)}));
async function dashboard(){
  const n=++dashRequest;
  const early=earlyReport;
  earlyReport=null;
  let r;
  try{
    r=await (early || dashboardReport());
  }catch{
    if(n===dashRequest && view==="dashboard"){
      $("dashTime").classList.add("warn");
      $("dashTime").textContent=tr("Keine Verbindung") + " · " + (lastStats||tr("Noch keine Daten"));
    }
    return;
  }
  if(n!==dashRequest || view!=="dashboard")return;
  const {stats:s,load:m}=r;
  documentTodos(s,m);
  drawTwins(s);
  drawSent(r.ai);
  drawReceived(r.agents);
  drawChecks(r.checks);
  drawService(r.service);
  trendData=s.arrivals;
  drawTrend();
  for(const button of workButtons){
    const count=s[button.dataset.work];
    button.querySelector("strong").textContent=decimal(count);
    button.disabled=!count;
  }
  $("summary").textContent=tr("{0} Dokumente · {1} abgelegt", decimal(s.total), decimal(s.filed));
  const waiting=s.total-s.filed+s.import_errors;
  $("count").textContent=decimal(waiting);
  $("count").hidden=$("review").hidden=!waiting;
  showProgress(s.busy);
  let cpu=null;
  if(sample && sample.cpu!=null && m.cpu!=null && m.clock>sample.clock && m.cpu>=sample.cpu)
    cpu=Math.min(100,100*(m.cpu-sample.cpu)/((m.clock-sample.clock)*m.cores));
  sample=m;
  drawNumbers(r,cpu);
  fill("events",r.events.map((e,i)=>'<div class="logLine '+(i<4?"":"l")+'"><time>'+esc(new Date(e.at.replace(" ","T")+"Z").toLocaleString(locale,{dateStyle:"short",timeStyle:"short"}))+'</time><strong>'+esc(said(e.action))+'</strong><span class="w">'+esc(said(e.actor))+'</span>'+(e.doc?'<button type="button" class="link" data-event="'+e.doc+'" data-keep="'+e.id+'">D-'+e.doc+'</button>':'<span></span>')+'</div>').join("")||'<p class="muted">' + tr("Keine passenden Ereignisse") + "</p>");
  logNext=r.events.at(-1)?.id;
  $("newer").disabled=logPages.length===1;
  $("older").disabled=!r.more;
  lastStats=tr("Statistik und Protokoll") + " · " + new Date().toLocaleTimeString(locale);
  $("dashTime").classList.remove("warn");
  updateClock();
}
$("logFilter").onchange=()=>{logPages=[0];dashboard()};
$("older").onclick=()=>{if(logNext){logPages.push(logNext);dashboard()}};
$("newer").onclick=()=>{if(logPages.length>1){logPages.pop();dashboard()}};
$("dashboard").onclick=()=>reset("dashboard");
setInterval(()=>{if(view==="dashboard"&&!paused&&!document.hidden&&!modal.open)dashboard()},5000);

window.addEventListener("DOMContentLoaded", init);
