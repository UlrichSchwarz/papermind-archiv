"use strict";
$("gallery").onclick = async () => {
  if (view !== "all" && view !== "gallery") return reset("gallery");
  if (!await mayLeave()) return;
  clearTimeout(debounce);
  selection++;
  current = offset = 0;
  editing = false;
  view = "gallery";
  history.replaceState(null,"","#galerie");
  return refresh();
};

const marked = new Set();
function updateSelection() {
  const boxes = [...$("cards").querySelectorAll(".pick input")];
  for (const box of boxes) box.checked = marked.has(Number(box.value));
  const count = boxes.filter(b=>b.checked).length;
  $("markPage").disabled = !boxes.length;
  $("markPage").checked = count > 0 && count === boxes.length;
  $("markPage").indeterminate = count > 0 && count < boxes.length;
  $("markedCount").textContent = tr("{0} markiert", marked.size);
  $("clearMarked").hidden = !marked.size;
  $("groupTags").disabled = $("groupVault").disabled = !marked.size;
}
function clearMarked() {
  marked.clear();
  updateSelection();
}
$("clearMarked").onclick = clearMarked;
$("markPage").onchange = e => {
  for (const box of $("cards").querySelectorAll(".pick input")) {
    if (e.target.checked) marked.add(Number(box.value));
    else marked.delete(Number(box.value));
  }
  updateSelection();
};
function attachCard(card,item) {
  const tile = document.createElement("div");
  tile.className = "galleryTile";
  const label = document.createElement("label");
  label.className = "pick";
  const box = document.createElement("input");
  box.type = "checkbox";
  box.value = item.id;
  box.setAttribute("aria-label",tr("{0} markieren", item.title));
  box.onchange = () => {
    if (box.checked) marked.add(item.id);
    else marked.delete(item.id);
    updateSelection();
  };
  label.append(box);
  tile.append(label,card);
  $("cards").append(tile);
}

$("groupVault").onclick = () => {
  if (marked.size > 100) return notice(tr("Verschiebe höchstens 100 Dokumente auf einmal."));
  location.href = "/tresor#verschieben=" + [...marked].join(",");
};
$("vault").onclick = () => { location.href = "/tresor"; };
$("groupTags").onclick = async () => {
  const ids = [...marked];
  if (!ids.length) return;
  show(tr("Tags bearbeiten"), "<p>" + tr("Tags werden geladen …") + "</p>");
  const loading = $("modalBody").firstElementChild;
  const {items} = await api("/api/gallery/selection","POST",{ids});
  if (!modal.open || !loading.isConnected) return;
  const revisions = Object.fromEntries(items.map(item=>[item.id,item.revision]));
  const counts = new Map();
  for (const item of items) for (const tag of item.tags)
    counts.set(tag,(counts.get(tag) || 0)+1);
  show(tr("Tags bearbeiten"), `<form id="groupForm">
    <strong>${tr("{0} {1} markiert", items.length, items.length===1?tr("Dokument"):tr("Dokumente"))}</strong>
    <small>${tr("Hinzufügen ergänzt den Tag überall, wo er fehlt. Entfernen löscht nur die Zuordnung bei den markierten Dokumenten.")}</small>
    <div class="groupInput"><label>${tr("Bestehenden oder neuen Tag hinzufügen")}
      <input id="groupTagInput" list="tags" maxlength="250" placeholder="${tr("Tag wählen oder eingeben")}"></label>
      <button id="queueTag" type="button">${tr("+ Hinzufügen")}</button></div>
    <div id="groupRows"></div>
    <div class="row groupFooter"><small id="groupSummary" aria-live="polite"></small>
      <button class="primary" id="applyGroup" disabled>${tr("Änderungen speichern")}</button></div>
    </form>`);
  const actions = new Map(), input = $("groupTagInput");
  function collect(action) {
    return [...actions].filter(([,s])=>s.value===action).map(([tag])=>tag);
  }
  function summarize() {
    const add = collect("add").length, remove = collect("remove").length;
    $("groupSummary").textContent = tr("{0} hinzufügen · {1} entfernen", add, remove);
    $("applyGroup").disabled = !add && !remove && !input.value.trim();
  }
  function makeRow(tag) {
    const row = document.createElement("div");
    row.className = "groupRow";
    const n = counts.get(tag) || 0;
    row.innerHTML = `<div><strong>${esc(tag)}</strong><small>${tr("{0} von {1}", n, items.length)}</small></div>
      <select aria-label="${tr("Aktion für {0}", esc(tag))}"><option value="">${tr("Unverändert")}</option>
      ${n<items.length?'<option value="add">' + tr("Hinzufügen") + "</option>":""}
      ${n?'<option value="remove">' + tr("Entfernen") + "</option>":""}</select>`;
    const select = row.querySelector("select");
    select.onchange = () => { row.dataset.action = select.value; summarize(); };
    actions.set(tag,select);
    $("groupRows").append(row);
    return select;
  }
  for (const tag of [...counts.keys()].sort((a,b)=>a.localeCompare(b,locale))) makeRow(tag);
  function queueTag() {
    const name = input.value.trim();
    if (!name) return;
    const tag = [...actions.keys()].find(t=>t.toLowerCase()===name.toLowerCase()) ?? name;
    const select = actions.get(tag) || makeRow(tag);
    $("groupRows").prepend(select.parentElement);
    input.value = "";
    select.value = counts.get(tag)===items.length ? "" : "add";
    select.onchange();
    input.focus();
  }
  input.oninput = summarize;
  input.onkeydown = e => {
    if (e.key==="Enter") { e.preventDefault(); queueTag(); }
  };
  $("queueTag").onclick = queueTag;
  $("groupForm").onsubmit = async e => {
    e.preventDefault();
    queueTag();
    const add = collect("add"), remove = collect("remove");
    if (!add.length && !remove.length) return;
    const group = e.currentTarget;
    group.inert = true;
    try {
      const response = await api("/api/gallery/tags","POST",{revisions,add,remove});
      if (group.isConnected) modal.close();
      clearMarked();
      await refresh();
      notice(response.changed===1 ? tr("1 Dokument geändert.") : tr("{0} Dokumente geändert.", response.changed));
    } finally {
      group.inert = false;
    }
  };
  input.focus();
};

function drawGallery(r) {
  const cards = $("cards");
  cards.replaceChildren();
  $("galleryCount").textContent = r.total
    ? tr("{0} – {1} von {2} Dokumenten", offset+1, offset+r.items.length, decimal(r.total))
    : tr("Keine Treffer");
  $("galleryPrev").disabled = !offset;
  $("galleryNext").disabled = offset+50 >= r.total;
  if (!r.total) cards.innerHTML = empty(tr("Keine Dokumente gefunden"),tr("Suchbegriff oder Filter ändern."));
  r.items.forEach((item,i) => {
    const card = document.createElement("button");
    card.className = "galleryCard";
    card.title = item.title + " · " + tr("Großansicht öffnen");
    card.innerHTML = `<span class="cover"><span>${tr("Keine Vorschau")}</span></span>
      <small>${esc([resultDate(item),item.kind].filter(Boolean).join(" · "))}</small>
      <strong>${esc(item.title)}</strong>
      <span class="tags">${item.tags.slice(0,2).map(t=>'<span class="tag">'+esc(t)+'</span>').join("")}
        ${item.tags.length>2 ? '<small>+'+(item.tags.length-2)+'</small>' : ""}</span>`;
    if (item.thumbnail) {
      const img = new Image();
      img.loading = "lazy";
      img.alt = "";
      img.onerror = () => img.replaceWith(tr("Keine Vorschau"));
      img.src = pageImage(item.id, 1, true);
      card.firstElementChild.replaceChildren(img);
    }
    card.onclick = () => inspectCard(i);
    attachCard(card,item);
  });
  updateSelection();
}
async function galleryBatch(delta) {
  offset += delta*50;
  await load();
  $("galleryPanel").scrollIntoView({block:"start"});
}
$("galleryPrev").onclick = () => galleryBatch(-1);
$("galleryNext").onclick = () => galleryBatch(1);

const viewer = $("viewer"), side = $("gallerySide"), editor = $("galleryEdit"), picture = $("largePreview");
let entry, indexInGrid, sheet, assigned, pending = false, dirty = false, changed = false;
const viewport = $("canvas");
let zoom = 1, pageWidth = false;
function layoutImage(anchor, top = false) {
  const w = viewport.clientWidth, h = viewport.clientHeight;
  const iw = picture.naturalWidth, ih = picture.naturalHeight;
  if (!viewer.open || !iw || !ih || !w || !h || picture.hidden) return;
  const fit = Math.min(w/iw,h/ih);
  if (pageWidth) zoom = Math.min(5,w/iw/fit);
  // Size the actual page, so the scroll range excludes the empty margins.
  picture.style.width = Math.floor(iw*fit*zoom)+"px";
  picture.style.height = Math.floor(ih*fit*zoom)+"px";
  picture.style.cursor = zoom > 1 ? "zoom-out" : "zoom-in";
  viewport.scrollLeft = picture.offsetLeft + anchor.x*picture.offsetWidth - viewport.clientWidth/2;
  viewport.scrollTop = top ? 0 : picture.offsetTop + anchor.y*picture.offsetHeight - viewport.clientHeight/2;
  $("less").disabled = zoom <= 1;
  $("more").disabled = zoom >= 5;
  $("fit").textContent = zoom === 1 ? tr("Einpassen") : tr("{0} % · Einpassen", Math.round(zoom*100));
}
function pagePoint(event) {
  const area = viewport.getBoundingClientRect(), image = picture.getBoundingClientRect();
  if (!image.width || !image.height) return {x:.5,y:.5};
  // Keep rounding of WebKit scroll offsets from accumulating across zoom steps.
  const fraction = (distance, length) => Math.abs(distance-length/2)<1.5 ? .5 : distance/length;
  return {
    x: fraction((event?.clientX ?? area.left+viewport.clientWidth/2)-image.left,image.width),
    y: fraction((event?.clientY ?? area.top+viewport.clientHeight/2)-image.top,image.height)
  };
}
function enlarge(value,event) {
  pageWidth = false;
  zoom = Math.min(5,Math.max(1,value));
  layoutImage(pagePoint(event));
}
$("more").onclick = () => enlarge(zoom+.5);
$("less").onclick = () => enlarge(zoom-.5);
$("fit").onclick = () => enlarge(1);
picture.onclick = e => enlarge(zoom === 1 ? 2 : 1,e);
picture.onload = () => layoutImage({x:.5,y:.5},true);
new ResizeObserver(()=>layoutImage(pagePoint())).observe(viewport);
function showSheet(number) {
  const count = Math.max(entry.pages.length,1);
  sheet = Math.min(count, Math.max(number,1));
  $("galleryBackPage").disabled = sheet === 1;
  $("forwardPage").disabled = sheet === count;
  $("pageNumber").textContent = tr("Seite {0} / {1}", sheet, count);
  const role = "preview-"+sheet;
  picture.hidden = !entry.files.includes(role);
  $("noImage").hidden = !picture.hidden;
  $("galleryTurns").innerHTML = picture.hidden ? "" : turnButtons(entry.id,sheet);
  bindTurns(viewer,entry,sheet);
  picture.removeAttribute("src");
  if (!picture.hidden) picture.src = pageImage(entry.id, sheet);
  zoom = 1;
  pageWidth = viewer.classList.contains("focused");
  $("fit").textContent = tr("Einpassen");
  $("less").disabled = true;
  $("more").disabled = picture.hidden;
}
picture.onerror = () => { picture.hidden = true; $("noImage").hidden = false; };
function turnSheet(step) {
  showSheet(sheet+step);
  if (tab === "text") drawTab();
}
$("galleryBackPage").onclick = () => turnSheet(-1);
$("forwardPage").onclick = () => turnSheet(1);

// The tab stays chosen from one document to the next.
let tab = "meta", tabDraw = 0;
const more = $("galleryMore");
function drawTab() {
  const n = ++tabDraw, id = entry.id;
  // An answer that comes late must not appear beside another document.
  const stale = () => n !== tabDraw || !viewer.open || entry.id !== id;
  for (const button of $("galleryTabs").children) button.setAttribute("aria-pressed", button.dataset.tab === tab);
  editor.hidden = tab !== "meta";
  more.hidden = tab === "meta";
  more.classList.toggle("docInfo", tab === "history");
  more.replaceChildren();
  side.scrollTop = 0;
  if (tab === "history") {
    more.innerHTML = docDates(entry.dates) + "<h3>" + tr("Verlauf") + '</h3><div role="status"></div>';
    loadEvents(id, more.lastElementChild);
  }
  if (tab === "text") drawText(id, stale);
  if (tab === "digest") drawSummary(id, stale);
}
async function drawText(id, stale) {
  let text = "", failed = "";
  if (entry.pages.length) {
    try { text = (await api(base(id)+"/pages/"+sheet)).text.trim(); } catch (error) { failed = error.message; }
  }
  if (stale()) return;
  const title = document.createElement("h3"), body = document.createElement(text ? "pre" : "p");
  title.textContent = tr("Seite {0}", sheet);
  body.className = text ? "fulltext" : "muted";
  body.textContent = text || failed || tr("Keine Textstelle erkannt.");
  more.append(title, body);
}
function drawSummary(id, stale) {
  if (entry.summary) more.innerHTML = '<div class="photoCaption"><small>' + tr("Kurzfassung") + " · " + esc(said(entry.summary_source)) + "</small>" + esc(entry.summary) + "</div>";
  const box = document.createElement("div"), message = document.createElement("small");
  message.setAttribute("role","status");
  more.append(box, message);
  const fail = (text, technical) => describe(message, text, technical);
  const again = async () => {
    const d = await api(digestUrl(id));
    if (stale()) return;
    message.textContent = "";
    drawDigest(d, {box, again, fail});
    // The pressed button is gone now. The arrow keys need a focus inside this window.
    if (document.activeElement === document.body) $("galleryTabs").querySelector("[aria-pressed=true]").focus({preventScroll:true});
    if (d.state === "waiting") digestLater(async () => { if (!stale()) await again(); }, true);
  };
  again().catch(error => { if (!stale()) fail(error.message, error.technical); });
}
for (const button of $("galleryTabs").children) button.onclick = () => {
  tab = button.dataset.tab;
  drawTab();
};
function drawFacts() {
  const row = (label, value) => value ? "<div><dt>" + label + "</dt><dd>" + esc(value) + "</dd></div>" : "";
  $("galleryFacts").innerHTML =
    row(names.party, entry.party || tr("Nicht erkannt")) +
    row(names.kind, entry.kind || tr("Nicht erkannt")) +
    row(names.day, entry.day ? fmt(entry.day) : tr("Nicht erkannt")) +
    row(names.reference, entry.reference) +
    row(names.amount, [entry.amount, entry.amount && entry.currency].filter(Boolean).join(" ")) +
    row(names.due, entry.due && fmt(entry.due)) +
    row(tr("Status"), entry.state === "filed" ? tr("Abgelegt") : tr("Im Eingang")) +
    row(tr("Datei"), entry.name);
}
$("galleryAll").onclick = async () => {
  if (!await canLeave()) return;
  const id = entry.id, number = sheet;
  // The list is loaded again anyway.
  changed = false;
  viewer.close();
  await goToDoc(id, number);
  if (doc?.id !== id || doc.job !== "done") return;
  editing = true;
  await openDoc(id, number);
};
function markDirty() {
  dirty = true;
  $("galleryMessage").textContent = "";
}
editor.oninput = markDirty;
function renderTags() {
  $("galleryTags").replaceChildren();
  for (const tag of assigned) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "tag";
    button.textContent = tag+" ×";
    button.setAttribute("aria-label",tr("{0} entfernen", tag));
    button.onclick = () => { assigned.delete(tag); markDirty(); renderTags(); };
    $("galleryTags").append(button);
  }
}
function addGalleryTag() {
  const value = $("galleryTag").value.trim();
  if (!value) return;
  assigned.add(value);
  $("galleryTag").value = "";
  markDirty();
  renderTags();
}
$("addTag").onclick = addGalleryTag;
$("galleryTag").onkeydown = e => {
  if (e.key === "Enter") { e.preventDefault(); addGalleryTag(); }
};
async function canLeave() {
  return !pending && (!dirty || await ask(tr("Ungespeicherte Änderungen verwerfen?"), tr("Was du eingetragen hast, geht dabei verloren."), tr("Verwerfen"), true));
}
function fillEditor() {
  $("galleryTitle").value = entry.title;
  $("galleryTag").value = "";
  assigned = new Set(entry.tags);
  drawFacts();
  renderTags();
  dirty = false;
  const blocked = ["working","queued","quarantine"].includes(entry.job);
  editor.querySelectorAll("input,textarea,button").forEach(el=>el.disabled=blocked);
  $("galleryMessage").textContent = blocked ? tr("Bearbeitung nach Verarbeitung möglich.") : "";
}
async function inspectCard(i) {
  if (offset+i < 0 || offset+i >= result.total || !await canLeave()) return;
  pending = true;
  try {
    if (i < 0 || i >= result.items.length) {
      const forward = i >= result.items.length;
      await galleryBatch(forward ? 1 : -1);
      i = forward ? 0 : result.items.length-1;
    }
    const item = result.items[i];
    if (!item) return;
    editor.inert = true;
    const data = await api(base(item.id));
    if (view !== "gallery") return;
    entry = remember(data);
    indexInGrid = i;
    $("position").textContent = (offset+i+1)+" / "+decimal(result.total);
    $("backDoc").disabled = offset+i===0;
    $("forwardDoc").disabled = offset+i+1>=result.total;
    $("galleryInfo").textContent = ["D-"+entry.id,fmt(entry.day),entry.party].filter(Boolean).join(" · ");
    $("galleryOriginal").href = base(entry.id)+"/file/original";
    fillEditor();
    showSheet(1);
    if (!viewer.open) viewer.showModal();
    drawTab();
  } catch (error) {
    if (viewer.open) describe($("galleryMessage"), error.message, error.technical);
    else notice(error.message, error.technical);
  } finally {
    pending = editor.inert = false;
  }
}
$("backDoc").onclick = () => inspectCard(indexInGrid-1);
$("forwardDoc").onclick = () => inspectCard(indexInGrid+1);
editor.onsubmit = async e => {
  e.preventDefault();
  if (pending) return;
  addGalleryTag();
  pending = editor.inert = true;
  try {
    entry = remember(await api(base(entry.id),"PATCH",{
      title:$("galleryTitle").value, tags:[...assigned], revision:entry.revision
    }));
    changed = true;
    fillEditor();
    $("galleryMessage").textContent = tr("Gespeichert");
  } catch (error) {
    describe($("galleryMessage"), error.message, error.technical);
  } finally {
    pending = editor.inert = false;
  }
};
$("toggleMeta").onclick = () => {
  side.hidden = !side.hidden;
  $("toggleMeta").setAttribute("aria-expanded", !side.hidden);
};
let restoreSide = false;
function focusImage(enabled) {
  if (enabled === viewer.classList.contains("focused")) return;
  if (enabled) restoreSide = !side.hidden;
  side.hidden = enabled || !restoreSide;
  $("toggleMeta").hidden = enabled;
  $("toggleMeta").setAttribute("aria-expanded", !side.hidden);
  viewer.classList.toggle("focused",enabled);
  $("fullScreen").textContent = enabled ? tr("Zurück") : tr("Dokument-Vollbild");
  $("fullScreen").setAttribute("aria-pressed",enabled);
  pageWidth = enabled;
  zoom = 1;
  layoutImage({x:.5,y:.5},true);
}
$("fullScreen").onclick = () => focusImage(!viewer.classList.contains("focused"));
viewer.onkeydown = e => {
  if (e.target.matches("input,textarea") || e.altKey || e.ctrlKey || e.metaKey) return;
  const id = {ArrowLeft:"backDoc",ArrowRight:"forwardDoc",PageUp:"galleryBackPage",PageDown:"forwardPage"}[e.key];
  if (id) { e.preventDefault(); $(id).click(); }
};
async function leaveViewer() { if (await canLeave()) viewer.close(); }
$("exitViewer").onclick = leaveViewer;
viewer.oncancel = e => {
  if (viewer.classList.contains("focused")) {
    e.preventDefault();
    focusImage(false);
  } else if (pending || dirty) {
    e.preventDefault();
    leaveViewer();
  }
};
viewer.onclose = async () => {
  dirty = false;
  focusImage(false);
  if (side.hidden) $("toggleMeta").click();
  if (changed) { changed=false; await refresh(); }
};
