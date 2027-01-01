"use strict";
// The page of the vault. Passwords, keys, titles and files stay in this window, see vaultcrypt.js.
const $ = id => document.getElementById(id);
const IDLE = 5 * 60 * 1000;
const views = ["setup", "recovery", "unlock", "rescue", "change", "inside"];
// Only these are ever shown. Any other type could run as a page with the rights of Papermind.
const pictures = {jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", webp: "image/webp", gif: "image/gif", heic: "image/heic", heif: "image/heif", tif: "image/tiff", tiff: "image/tiff"};
let stored = null, revision = 0, limit = 100;
let vaultKey = null, entries = [], touched = Date.now(), busy = 0;
let links = [];
// The transfer that is running. Closing the window stops it.
let job = null;
// A request without any answer for this long has failed. One piece has 4 MB, also over a slow line.
const PATIENCE = 3 * 60 * 1000;

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes))
    if (key in node && key !== "list") node[key] = value;
    else node.setAttribute(key, value);
  node.append(...children.filter(child => child !== null && child !== undefined && child !== false));
  return node;
}
function say(text, good = false) {
  const line = $("sheet").open ? $("sheetNotice") : $("notice");
  line.textContent = text;
  line.classList.toggle("good", good);
}
const stopped = () => Error(tr("Abgebrochen."));
// Waits for something the browser itself cannot stop, for example a file that iCloud still has to load.
const stoppable = (work, signal = job?.signal) => !signal ? work : new Promise((done, fail) => {
  if (signal.aborted) return fail(stopped());
  signal.addEventListener("abort", () => fail(stopped()), {once: true});
  work.then(done, fail);
});
async function send(url, method = "GET", body, signal = job?.signal) {
  const raw = body instanceof ArrayBuffer;
  if (signal?.aborted) throw stopped();
  let late = false;
  const both = new AbortController(), timer = setTimeout(() => { late = true; both.abort(); }, PATIENCE);
  signal?.addEventListener("abort", () => both.abort(), {once: true});
  const r = await fetch(url, {
    signal: both.signal, method, body: raw || !body ? body : JSON.stringify(body),
    headers: {"X-CSRF": document.querySelector("meta[name=csrf]").content, "Content-Type": raw ? "application/octet-stream" : "application/json"},
  }).catch(() => {
    if (signal?.aborted) throw stopped();
    if (late) throw Error(tr("Papermind hat drei Minuten lang nicht geantwortet. Versuche es noch einmal."));
    throw Error(tr("Papermind ist gerade nicht erreichbar. Prüfe deine Netzwerkverbindung und versuche es in einigen Minuten noch einmal."));
  }).finally(() => clearTimeout(timer));
  if (r.status === 401) {
    location.href = "/login";
    throw Error(tr("Bitte erneut anmelden."));
  }
  if (!r.ok) {
    const answer = await r.json().catch(() => ({}));
    throw Error(typeof answer.detail === "string" ? said(answer.detail) : tr("In Papermind ist ein Fehler aufgetreten. Versuche es in einigen Minuten noch einmal."));
  }
  return r;
}
const api = async (...request) => (await send(...request)).json();
// Runs one action, shows its error and keeps the vault open until it is done.
async function run(act, ...buttons) {
  say("");
  busy++;
  for (const button of buttons) button.disabled = true;
  try { return await act(); } catch (error) { say(error.message); } finally {
    busy--;
    touched = Date.now();
    for (const button of buttons) button.disabled = false;
  }
}
const onSubmit = (form, act) => form.onsubmit = event => {
  event.preventDefault();
  run(() => act(form.elements), ...form.querySelectorAll("footer button"));
};
const stem = name => name.replace(/\.[^.]{1,10}$/, "");
const ending = name => (/\.([^.]{1,10})$/.exec(name)?.[1] || "").toLowerCase();
const sizeText = size => size < 1024 * 1024 ? Math.max(1, Math.round(size / 1024)) + " KB" : (size / 1024 / 1024).toLocaleString(locale, {maximumFractionDigits: 1}) + " MB";
const today = () => new Intl.DateTimeFormat(locale, {day: "2-digit", month: LANGUAGE === "en" ? "short" : "2-digit", year: "numeric"}).format(new Date());

// Opening and locking

function view(name) {
  for (const id of views) {
    $(id).hidden = id !== name;
    if (id !== name) $(id).reset?.();
  }
  $("waiting").hidden = true;
  $("lock").hidden = !vaultKey;
  drawTags();
  $(name).querySelector("input:not([hidden])")?.focus();
}
// A fresh page is the surest way to forget the key and everything that was open.
function lockNow() { location.replace("/tresor"); }
$("lock").onclick = lockNow;
for (const kind of ["pointerdown", "keydown"]) addEventListener(kind, () => { touched = Date.now(); }, true);
const lockIdle = () => { if (vaultKey && !busy && Date.now() - touched > IDLE) lockNow(); };
setInterval(lockIdle, 5000);
document.addEventListener("visibilitychange", lockIdle);
addEventListener("pagehide", () => { if (vaultKey) document.body.hidden = true; });
addEventListener("pageshow", event => { if (event.persisted) lockNow(); });
addEventListener("beforeunload", event => { if (busy) event.preventDefault(); });

function newPassword(fields) {
  if (fields.first.value !== fields.second.value) throw Error(tr("Die Passwörter stimmen nicht überein."));
  if (fields.first.value.length < 12) throw Error(tr("Das Passwort braucht mindestens 12 Zeichen."));
  return fields.first.value;
}
async function opened(secrets, message) {
  try { return await vaultCrypt.unlock(stored, secrets); } catch { throw Error(message); }
}
async function saveKeys(keys) {
  revision = (await api("/api/vault", "PUT", {revision, keys})).revision;
  stored = keys;
}
async function enter(raw) {
  vaultKey = await vaultCrypt.aes(raw);
  raw.fill(0);
  await load();
  view("inside");
  fillPreviews();
  const wanted = /^#verschieben=([\d,]+)$/.exec(location.hash);
  history.replaceState(null, "", "/tresor");
  if (wanted) await openMove([...new Set(wanted[1].split(",").map(Number))].slice(0, 100));
}
async function load() {
  const report = await api("/api/vault");
  entries = [];
  let broken = 0;
  for (const {id, body, revision} of report.entries)
    try { entries.push({id, revision, content: await vaultCrypt.openEntry(vaultKey, id, revision, body)}); } catch { broken++; }
  draw();
  if (broken) say(tr("{0} Einträge lassen sich nicht öffnen. Lösche nichts und prüfe deine letzte Sicherung.", broken));
}

// The recovery key is shown before anything is stored. Only who has written it down goes on.
function showRecovery(raw, finish, back) {
  const written = vaultCrypt.recoveryKey();
  $("recoveryKey").textContent = written;
  view("recovery");
  $("recoveryBack").onclick = () => { $("recoveryKey").textContent = ""; raw.fill(0); back(); };
  $("copyKey").onclick = () => run(async () => {
    await navigator.clipboard.writeText(written);
    say(tr("Kopiert. Füge ihn an einem sicheren Ort ein und leere danach die Zwischenablage."), true);
  });
  $("printKey").onclick = () => {
    const page = el("div", {className: "printed"}, tr("Wiederherstellungsschlüssel für den Tresor in Papermind"), el("b", {}, written), today());
    document.body.append(page);
    document.body.classList.add("printing");
    addEventListener("afterprint", () => { page.remove(); document.body.classList.remove("printing"); }, {once: true});
    print();
  };
  onSubmit($("recovery"), async fields => {
    if (vaultCrypt.tidy(fields.check.value) !== written.slice(-4)) throw Error(tr("Die letzten vier Zeichen stimmen nicht. Vergleiche deine Abschrift."));
    await finish(await vaultCrypt.lockRecovery(raw, written));
    $("recoveryKey").textContent = "";
  });
}
onSubmit($("setup"), async fields => {
  const raw = vaultCrypt.random(32), locked = await vaultCrypt.lockPassword(raw, newPassword(fields));
  showRecovery(raw, async recovery => {
    await saveKeys({format: 1, ...locked, recovery});
    await enter(raw);
  }, () => view("setup"));
});
onSubmit($("unlock"), async fields => {
  await enter(await opened({password: fields.password.value}, tr("Das Passwort ist falsch.")));
});
$("forgot").onclick = () => view("rescue");
$("rescueBack").onclick = () => view("unlock");
onSubmit($("rescue"), async fields => {
  const password = newPassword(fields);
  const raw = await opened({recovery: fields.key.value}, tr("Der Wiederherstellungsschlüssel passt nicht. Prüfe jedes Zeichen."));
  await saveKeys({...stored, ...await vaultCrypt.lockPassword(raw, password)});
  await enter(raw);
  say(tr("Das neue Passwort gilt ab jetzt. Der Wiederherstellungsschlüssel bleibt gültig."), true);
});
function change(title, withPassword, act) {
  view("change");
  $("changeTitle").textContent = title;
  $("changeFields").hidden = !withPassword;
  for (const name of ["first", "second"]) $("change").elements[name].required = withPassword;
  onSubmit($("change"), async fields => {
    const password = withPassword && newPassword(fields);
    await act(await opened({password: fields.password.value}, tr("Das Passwort ist falsch.")), password);
  });
}
$("changeBack").onclick = () => view("inside");
$("newPassword").onclick = () => change(tr("Passwort ändern"), true, async (raw, password) => {
  await saveKeys({...stored, ...await vaultCrypt.lockPassword(raw, password)});
  raw.fill(0);
  view("inside");
  say(tr("Das neue Passwort gilt ab jetzt. Der Wiederherstellungsschlüssel bleibt gültig."), true);
});
$("newKey").onclick = () => change(tr("Neuen Wiederherstellungsschlüssel erstellen"), false, async raw =>
  showRecovery(raw, async recovery => {
    await saveKeys({...stored, recovery});
    raw.fill(0);
    view("inside");
    say(tr("Der neue Wiederherstellungsschlüssel gilt ab jetzt. Vernichte den alten, in älteren Sicherungen gilt er noch."), true);
  }, () => view("inside")));

// Files

function link(data, type) {
  const url = URL.createObjectURL(new Blob([data], {type}));
  links.push(url);
  return url;
}
let drawing = Promise.resolve();
// One after the other. Many large photos at once would bring the browser to a standstill.
const thumbnail = blob => drawing = drawing.then(() => shrink(blob));
// Some pictures, such as HEIC, a browser may show on a page only.
async function loaded(blob) {
  const url = URL.createObjectURL(blob), image = new Image();
  image.src = url;
  try { await image.decode(); } finally { URL.revokeObjectURL(url); }
  return image;
}
async function shrink(blob) {
  try {
    const image = await createImageBitmap(blob).catch(() => loaded(blob)), scale = Math.min(1, 480 / Math.max(image.width, image.height));
    const canvas = el("canvas", {width: Math.max(1, Math.round(image.width * scale)), height: Math.max(1, Math.round(image.height * scale))});
    canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
    image.close?.();
    return canvas.toDataURL("image/jpeg", 0.72).split(",")[1];
  } catch { return ""; }
}
const small = canvas => canvas.toDataURL("image/jpeg", 0.72).split(",")[1];
// The first page. Empty for a PDF that cannot be drawn, for example one with a password of its own.
async function firstPage(data) {
  const task = await vaultView.pdf(data);
  let timer;
  const draw = async () => small(await vaultView.drawPage(await (await task.promise).getPage(1), 480, 480));
  try {
    return await Promise.race([draw(), new Promise((_, fail) => { timer = setTimeout(() => fail(Error("slow")), 30000); })]);
  } catch { return ""; } finally {
    clearTimeout(timer);
    task.destroy().catch(() => {});
  }
}
// The preview of any file. undefined means that another try may help: with another browser
// or once the reader for PDFs can be loaded. Empty means that there is nothing to show.
async function preview(name, data) {
  const kind = ending(name);
  if (kind === "pdf") return firstPage(data).catch(() => undefined);
  if (pictures[kind]) return await shrink(new Blob([data], {type: pictures[kind]})) || undefined;
  if (vaultView.hasText(kind)) return vaultView.text(kind, data).then(text => text && small(vaultView.drawText(text)), () => "");
}
// Only the browsers of Apple open these. Others would fetch such a file for nothing each time.
const worthTrying = kind => kind === "pdf" || vaultView.hasText(kind) || (/^(heic|heif|tiff?)$/.test(kind) ? /^Apple/.test(navigator.vendor) : !!pictures[kind]);
const thumbLink = text => URL.createObjectURL(new Blob([Uint8Array.from(atob(text), c => c.charCodeAt(0))], {type: "image/jpeg"}));
// Sends the file encrypted, then reads it back. Only what can be opened again counts as stored.
async function keep(data, progress) {
  const id = vaultCrypt.name();
  const key = await vaultCrypt.sealFile(id, data, async (offset, part, done) => {
    await send("/api/vault/files/" + id + "?offset=" + offset, "PUT", part);
    progress(done);
  });
  return {id, key, size: data.length, sha: await vaultCrypt.sha(data)};
}
async function fetchFile(file) {
  const answer = await send("/api/vault/files/" + file.id);
  const data = await vaultCrypt.openFile(file.id, file.key, new Uint8Array(await answer.arrayBuffer())).catch(() => null);
  if (!data || await vaultCrypt.sha(data) !== file.sha) throw Error(tr("Die Datei ist beschädigt. Lösche nichts und prüfe deine letzte Sicherung."));
  return data;
}
const parts = content => content.files.flatMap(file => file.pages ? [file, file.pages] : [file]);
// The entry as it is now. Its preview may have come since the window was opened.
const latest = entry => entries.find(other => other.id === entry.id) || entry;
async function saveEntry(entry, content) {
  await filling;
  entry = latest(entry);
  const next = entry.revision + 1;
  const files = Object.fromEntries(parts(content).map(file => [file.id, vaultCrypt.sealedSize(file.size)]));
  await api("/api/vault/entries/" + entry.id, "PUT", {revision: entry.revision, files, body: await vaultCrypt.sealEntry(vaultKey, entry.id, next, content)});
  const fresh = {id: entry.id, revision: next, content};
  entries = [...entries.filter(other => other.id !== entry.id), fresh];
  return fresh;
}
const checkFiles = async files => { for (const file of files) await fetchFile(file); };

// Tags

// "" stands for entries without any tag, null for all entries.
let onlyTag = null;
const picked = new Set();
const tagsOf = entry => entry.content.tags || [];
const sortTags = names => names.sort((a, b) => a.localeCompare(b, locale, {numeric: true}));
const allTags = () => sortTags([...new Set(entries.flatMap(tagsOf))]);
// The same tag is not created twice only because of other capital letters.
function tidyTag(text, known = allTags()) {
  const name = text.normalize("NFC").replace(/\s+/g, " ").trim().slice(0, 60);
  return known.find(other => other.toLocaleLowerCase(locale) === name.toLocaleLowerCase(locale)) || name;
}
function tagInput(take) {
  const input = el("input", {maxLength: 60, placeholder: tr("Neuer Tag"), "aria-label": tr("Neuer Tag"), autocomplete: "off"});
  const add = () => { const text = input.value; input.value = ""; if (text.trim()) take(text); };
  // Enter in a window would send the whole form.
  input.onkeydown = event => { if (event.key === "Enter") { event.preventDefault(); add(); } };
  return {input, add, box: el("span", {className: "newTag"}, input, el("button", {type: "button", onclick: add}, tr("Hinzufügen")))};
}
const tagButton = (name, state, onclick) => el("button", {type: "button", className: "tagPick", "aria-pressed": state, onclick}, name);
// The tags of one window. value() also takes what was typed but not added.
function tagPicker(start) {
  const chosen = new Set(start), known = new Set([...allTags(), ...start]), row = el("span", {className: "tagRow"});
  const paint = () => row.replaceChildren(...sortTags([...known]).map(name => tagButton(name, chosen.has(name), () => { chosen.has(name) ? chosen.delete(name) : chosen.add(name); paint(); })));
  const fresh = tagInput(text => { const name = tidyTag(text, [...known]); known.add(name); chosen.add(name); paint(); });
  paint();
  return {box: el("div", {className: "tagBox", role: "group", "aria-label": tr("Tags")}, el("span", {}, tr("Tags")), row, fresh.box), value() { fresh.add(); return sortTags([...chosen]); }};
}
const startTags = () => onlyTag ? [onlyTag] : [];

function showTag(name) {
  onlyTag = name;
  picked.clear();
  draw();
}
function drawTags() {
  const names = allTags(), bare = entries.filter(entry => !tagsOf(entry).length).length;
  if (onlyTag !== null && !(onlyTag ? names.includes(onlyTag) : names.length)) onlyTag = null;
  $("vaultTags").hidden = $("inside").hidden || !names.length;
  const line = (label, name, count, icon) => el("button", {type: "button", "aria-pressed": onlyTag === name, onclick: () => showTag(name)}, el("i", {className: icon}), el("span", {}, label), el("small", {}, String(count)));
  $("tagList").replaceChildren(line(tr("Alle"), null, entries.length, "dot all"),
    ...names.map(name => line(name, name, entries.filter(entry => tagsOf(entry).includes(name)).length, "dot")),
    ...(bare ? [line(tr("Ohne Tags"), "", bare, "dot all")] : []));
}
function drawBar(shown) {
  const chosen = entries.filter(entry => picked.has(entry.id)), bar = $("tagBar");
  bar.hidden = !chosen.length;
  if (!chosen.length) return bar.replaceChildren();
  const fresh = tagInput(text => tagPicked(tidyTag(text), true));
  bar.replaceChildren(
    el("div", {className: "row"}, el("strong", {}, tr("{0} markiert", chosen.length)),
      chosen.length < shown.length && el("button", {type: "button", onclick: () => { for (const entry of shown) picked.add(entry.id); draw(); }}, tr("Alle markieren")),
      el("button", {type: "button", onclick: () => { picked.clear(); draw(); }}, tr("Auswahl aufheben"))),
    el("div", {className: "tagRow"}, ...allTags().map(name => {
      const have = chosen.filter(entry => tagsOf(entry).includes(name)).length, all = have === chosen.length;
      return tagButton(name, all ? "true" : have ? "mixed" : "false", () => tagPicked(name, !all));
    }), fresh.box));
}
// Gives the tag to all picked entries or takes it away. The choice stays for the next tag.
function tagPicked(name, on) {
  run(async () => {
    try {
      for (const entry of entries.filter(entry => picked.has(entry.id) && tagsOf(entry).includes(name) !== on))
        await saveEntry(entry, {...entry.content, tags: on ? sortTags([...tagsOf(entry), name]) : tagsOf(entry).filter(other => other !== name)});
    } finally { draw(); }
  }, ...$("tagBar").querySelectorAll("button, input"));
}

// The list

function draw() {
  for (const url of links) URL.revokeObjectURL(url);
  links = [];
  const words = $("vaultSearch").value.toLocaleLowerCase(locale).split(/\s+/).filter(Boolean);
  const text = ({content}) => [content.title, content.note, ...(content.tags || []), ...content.files.flatMap(file => [file.name, ...(file.facts || []).map(fact => fact[1])])].join(" ").toLocaleLowerCase(locale);
  for (const id of picked) if (!entries.some(entry => entry.id === id)) picked.delete(id);
  drawTags();
  const fits = entry => onlyTag === null || (onlyTag ? tagsOf(entry).includes(onlyTag) : !tagsOf(entry).length);
  // A picked entry stays in sight when its new tag no longer fits the choice on the left.
  const shown = entries.filter(entry => { const whole = text(entry); return picked.has(entry.id) || fits(entry) && words.every(word => whole.includes(word)); })
    .sort((a, b) => a.content.title.localeCompare(b.content.title, locale, {numeric: true}));
  $("entries").replaceChildren(...shown.map(entry => {
    const {title, files} = entry.content, thumb = files.find(file => file.thumb)?.thumb;
    const url = thumb && thumbLink(thumb);
    if (url) links.push(url);
    const pick = el("input", {type: "checkbox", checked: picked.has(entry.id), "aria-label": tr("{0} markieren", title)});
    pick.onchange = () => { pick.checked ? picked.add(entry.id) : picked.delete(entry.id); cell.classList.toggle("picked", pick.checked); drawBar(shown); };
    const cell = el("div", {className: "vaultCell" + (pick.checked ? " picked" : ""), "data-id": entry.id},
      el("button", {type: "button", className: "vaultCard", onclick: () => openEntry(latest(entry))},
        el("div", {className: "thumb"}, url ? el("img", {src: url, alt: ""}) : (ending(files[0]?.name || "") || "–").toUpperCase()),
        el("span", {}, title, el("small", {}, files.length === 1 ? tr("1 Datei") : tr("{0} Dateien", files.length)),
          tagsOf(entry).length > 0 && el("small", {className: "cardTags"}, tagsOf(entry).join(" · ")))),
      el("label", {className: "pickBox"}, pick));
    return cell;
  }));
  drawBar(shown);
  $("nothing").hidden = shown.length > 0;
  $("nothing").textContent = entries.length ? tr("Keine Treffer") : tr("Der Tresor ist noch leer. Nimm ein Foto auf oder wähle Dateien aus. Vorhandene Dokumente verschiebst du im Archiv oder in der Galerie mit „In den Tresor“.");
}
$("vaultSearch").oninput = () => { picked.clear(); draw(); };

let atClose = null;
function sheet(title, ...content) {
  $("sheetTitle").textContent = title;
  $("sheetNotice").textContent = "";
  $("sheetBody").replaceChildren(...content);
  if (!$("sheet").open) $("sheet").showModal();
  $("sheetBody").scrollTop = 0;
}
// Always closes. A running transfer is stopped first and says itself what has arrived.
function leave() {
  if (job) job.abort();
  else $("sheet").close();
}
$("sheetClose").onclick = $("sheetStop").onclick = leave;
$("sheet").addEventListener("cancel", event => { if (job) { event.preventDefault(); leave(); } });
$("sheet").onclose = () => {
  $("sheetBody").replaceChildren();
  atClose?.();
  atClose = null;
  draw();
};
// Stands above the contents of the window, so it is always in sight. Without done the end is not known yet.
function show(label, done) {
  $("sheetWork").hidden = false;
  $("sheetStep").textContent = label;
  if (done) $("sheetBar").value = done;
  else $("sheetBar").removeAttribute("value");
}
// Runs a transfer that can be stopped. saved() tells what is in the vault already.
async function transfer(act, saved) {
  const mine = job = new AbortController();
  show(tr("Wird vorbereitet …"));
  try { return await act(); } catch (error) {
    if (!mine.signal.aborted) throw error;
    job = null;
    $("sheet").close();
    // The last request may have arrived all the same. The list shows what is really there.
    await load().catch(() => {});
    say(tr("Abgebrochen.") + " " + saved());
  } finally {
    job = null;
    $("sheetWork").hidden = true;
  }
}
const arrived = count => count ? tr("Bereits im Tresor: {0}", count) : tr("Es wurde nichts in den Tresor gelegt.");

// Previews for files that were stored without one. Runs while nothing else happens and never
// in the way: it changes an entry only when no window is open and nothing is being saved.
let filling = Promise.resolve();
const free = async () => { while (busy || job || $("sheet").open) await new Promise(done => setTimeout(done, 500)); };
async function fillPreviews() {
  const missing = entry => entry.content.files.filter(file => file.thumb === undefined && worthTrying(ending(file.name)));
  const todo = entries.filter(entry => missing(entry).length).map(entry => entry.id);
  const line = $("previews");
  try {
    for (const [i, id] of todo.entries()) {
      await free();
      const find = () => entries.find(entry => entry.id === id), entry = find();
      if (!entry) continue;
      line.textContent = tr("Vorschaubild {0} von {1} wird erstellt …", i + 1, todo.length);
      line.hidden = false;
      const pages = new Map();
      for (const file of missing(entry)) {
        const thumb = await preview(file.name, await fetchFile(file));
        if (thumb !== undefined) pages.set(file.id, thumb);
      }
      if (!pages.size) continue;
      await free();
      // Nothing waits between here and the start of saving, so no change of the owner gets lost.
      const now = find();
      if (!now) continue;
      const files = now.content.files.map(file => pages.has(file.id) ? {...file, thumb: pages.get(file.id)} : file);
      const saving = saveEntry(now, {...now.content, files});
      filling = saving.catch(() => {});
      const fresh = await saving, first = files.find(file => file.thumb)?.thumb;
      const place = document.querySelector('.vaultCell[data-id="' + fresh.id + '"] .thumb');
      if (!place || !first) continue;
      const url = thumbLink(first);
      links.push(url);
      place.replaceChildren(el("img", {src: url, alt: ""}));
    }
  } catch { /* The next opening tries again. */ } finally { line.hidden = true; }
}

// Choosing and photographing files

let receiver = null;
function choose(input, take) {
  receiver = take;
  input.value = "";
  input.click();
}
for (const id of ["camera", "files"]) $(id).onchange = event => {
  const chosen = [...event.target.files];
  touched = Date.now();
  if (chosen.length) receiver?.(chosen, id === "camera");
};
function usable(files) {
  const bad = files.find(file => !file.size || file.size > limit * 1024 * 1024);
  if (bad) say(bad.size ? tr("{0} ist größer als {1} MB.", bad.name, limit) : tr("{0} ist leer.", bad.name));
  return files.filter(file => file.size && file.size <= limit * 1024 * 1024);
}
$("takePhoto").onclick = () => choose($("camera"), openAdd);
$("pickFiles").onclick = () => choose($("files"), openAdd);
const photoName = () => tr("Foto vom {0}", today());

async function storeFile(file, name, i, total) {
  const reading = tr("Datei {0} von {1} wird gelesen", i, total);
  show(reading);
  // The browser does not say that it waits for a cloud, and it may wait without end.
  const hint = setTimeout(() => show(reading + ". " + tr("Liegt sie noch in der Cloud, lädt dein Gerät sie zuerst herunter.")), 4000);
  let data;
  try { data = new Uint8Array(await stoppable(file.arrayBuffer())); } catch (error) {
    throw job?.signal.aborted ? error : Error(tr("{0} lässt sich nicht lesen. Liegt die Datei noch in der Cloud, lade sie zuerst auf dein Gerät.", file.name));
  } finally { clearTimeout(hint); }
  const label = tr("Datei {0} von {1} wird verschlüsselt und übertragen", i, total);
  show(label);
  const kept = await keep(data, done => show(label, done));
  // Without a preview the file is stored all the same.
  const thumb = await stoppable(preview(name, data));
  return {...kept, name, ...(thumb !== undefined && {thumb})};
}
function openAdd(files, photographed) {
  say("");
  const chosen = usable(files).map(file => ({file, photo: photographed}));
  if (!chosen.length) return;
  const title = el("input", {maxLength: 200, required: true, value: photographed ? photoName() : stem(chosen[0].file.name)});
  const note = el("textarea", {rows: 3, maxLength: 5000}), tags = tagPicker(startTags());
  const list = el("div", {className: "moveList"});
  const single = el("input", {type: "checkbox"});
  const singleRow = el("label", {className: "check"}, single, tr("Jede Datei als eigenen Eintrag ablegen"));
  const titleRow = el("label", {}, tr("Titel"), title);
  const more = (taken, photo) => { chosen.push(...usable(taken).map(file => ({file, photo}))); paint(); };
  const cells = new Map();
  const paint = () => {
    list.replaceChildren(...chosen.map((item, i) => {
      if (!cells.has(item)) {
        const box = el("div", {className: "vaultFile"}), head = el("div", {className: "row"});
        const name = el("span", {}, item.photo ? tr("Foto {0}", i + 1) : item.file.name, el("small", {}, sizeText(item.file.size)));
        head.append(name, el("button", {type: "button", onclick: () => { chosen.splice(chosen.indexOf(item), 1); chosen.length ? paint() : $("sheet").close(); }}, tr("Entfernen")));
        box.append(head);
        cells.set(item, box);
        if (pictures[ending(item.file.name)]) thumbnail(item.file).then(text => {
          if (!text || !box.isConnected) return;
          const url = thumbLink(text);
          links.push(url);
          box.append(el("img", {src: url, alt: ""}));
        });
      }
      return cells.get(item);
    }));
    singleRow.hidden = chosen.length < 2;
    titleRow.hidden = single.checked && chosen.length > 1;
    title.required = !titleRow.hidden;
  };
  single.onchange = paint;
  const form = el("form", {}, list,
    el("div", {className: "inline"},
      el("button", {type: "button", onclick: () => choose($("camera"), more)}, tr("Weiteres Foto, zum Beispiel die Rückseite")),
      el("button", {type: "button", onclick: () => choose($("files"), more)}, tr("Weitere Dateien"))),
    singleRow, titleRow, tags.box, el("label", {}, tr("Notiz"), note),
    el("p", {className: "muted"}, tr("Auf deinem Gerät bleiben die Originale liegen. Lösche sie dort selbst, wenn sie nur noch im Tresor sein sollen.")),
    el("footer", {}, el("button", {className: "primary"}, tr("In den Tresor legen"))));
  let saved = 0;
  onSubmit(form, () => transfer(async () => {
    const separate = single.checked && chosen.length > 1;
    const groups = separate ? chosen.map(item => [item]) : [[...chosen]];
    let count = 0;
    const total = chosen.length;
    for (const group of groups) {
      const records = [];
      for (const {file, photo} of group) {
        // Photos of all phones are called image.jpg.
        const name = photo ? photoName() + (total > 1 ? " · " + (count + 1) : "") + "." + (ending(file.name) || "jpg") : file.name;
        records.push(await storeFile(file, name, ++count, total));
      }
      const content = {title: separate ? stem(records[0].name) : title.value.trim(), note: note.value.trim(), tags: tags.value(), files: records};
      await saveEntry({id: vaultCrypt.name(), revision: 0}, content);
      saved += group.length;
      show(tr("Der Tresor wird geprüft"));
      await checkFiles(records);
      // What is stored is not sent again after a later error.
      for (const item of group) chosen.splice(chosen.indexOf(item), 1);
      paint();
    }
    $("sheet").close();
    say(total === 1 ? tr("1 Datei liegt jetzt verschlüsselt im Tresor.") : tr("{0} Dateien liegen jetzt verschlüsselt im Tresor.", total), true);
  }, () => arrived(saved)));
  paint();
  sheet(tr("In den Tresor legen"), form);
}

// All pages of a PDF. Each is drawn only when it comes into sight.
async function showPdf(data, shown, endings, link) {
  let gone = false, task, watch;
  endings.push(() => { gone = true; watch?.disconnect(); task?.destroy().catch(() => {}); });
  try {
    task = await vaultView.pdf(data);
    const book = await task.promise, first = (await book.getPage(1)).getViewport({scale: 1});
    if (gone) return;
    let drawing = Promise.resolve();
    const draw = (place, number) => drawing = drawing.then(async () => {
      if (gone) return;
      const canvas = await vaultView.drawPage(await book.getPage(number), Math.min(2000, Math.max(600, place.clientWidth) * Math.min(2, devicePixelRatio)));
      const blob = await new Promise(done => canvas.toBlob(done, "image/jpeg", 0.9));
      if (gone) return;
      place.style.aspectRatio = "";
      place.replaceChildren(el("img", {alt: tr("Seite {0}", number), src: link(blob)}));
    }).catch(() => { if (!gone) place.replaceChildren(el("p", {}, tr("Diese Seite lässt sich nicht anzeigen."))); });
    watch = new IntersectionObserver(seen => {
      for (const {isIntersecting, target} of seen) if (isIntersecting) { watch.unobserve(target); draw(target, Number(target.dataset.page)); }
    }, {root: $("sheetBody"), rootMargin: "600px"});
    const places = Array.from({length: book.numPages}, (_, i) => el("div", {className: "pdfPage", "data-page": i + 1, style: "aspect-ratio:" + first.width + "/" + first.height}));
    shown.replaceChildren(...places);
    for (const place of places) watch.observe(place);
  } catch { if (!gone) shown.replaceChildren(el("p", {}, tr("Für diese Datei gibt es keine Vorschau. Lade sie herunter."))); }
}

// One entry

function openEntry(entry) {
  const {content} = entry;
  const title = el("input", {maxLength: 200, required: true, value: content.title}), note = el("textarea", {rows: 3, maxLength: 5000, value: content.note || ""}), tags = tagPicker(tagsOf(entry));
  const urls = [], endings = [];
  atClose?.();
  atClose = () => { for (const end of endings) end(); for (const url of urls) URL.revokeObjectURL(url); };
  const picture = (data, type) => {
    const url = URL.createObjectURL(new Blob([data], {type}));
    urls.push(url);
    return url;
  };
  const update = async change => {
    entry = await saveEntry(entry, {...entry.content, title: title.value.trim() || entry.content.title, note: note.value.trim(), tags: tags.value(), ...change});
    openEntry(entry);
  };
  let added = 0;
  const add = (taken, photo) => run(() => transfer(async () => {
    const records = [], files = usable(taken);
    for (const [i, file] of files.entries()) {
      const name = photo ? photoName() + " · " + (entry.content.files.length + 1) + "." + (ending(file.name) || "jpg") : file.name;
      records.push(await storeFile(file, name, i + 1, files.length));
    }
    if (!records.length) return;
    await update({files: [...entry.content.files, ...records]});
    added = records.length;
    show(tr("Der Tresor wird geprüft"));
    await checkFiles(records);
  }, () => arrived(added)));
  const files = content.files.map(file => {
    const box = el("div", {className: "vaultFile"}), kind = ending(file.name), type = pictures[kind], shown = el("div", {className: "vaultPages"});
    const reveal = async () => {
      if (file.pages) {
        const all = await fetchFile(file.pages);
        let at = 0;
        const images = file.pages.parts.map((size, i) => el("img", {loading: "lazy", alt: tr("Seite {0}", i + 1), src: picture(all.subarray(at, at += size), "image/jpeg")}));
        shown.replaceChildren(...images);
      } else if (type) {
        const image = el("img", {alt: file.name, src: picture(await fetchFile(file), type)});
        image.onerror = () => shown.replaceChildren(el("p", {}, tr("Dieser Browser kann das Bildformat nicht anzeigen. Lade die Datei herunter.")));
        shown.replaceChildren(image);
      } else if (kind === "pdf") await showPdf(await fetchFile(file), shown, endings, blob => picture(blob, "image/jpeg"));
      else if (vaultView.hasText(kind)) {
        const text = await vaultView.text(kind, await fetchFile(file)).catch(() => "");
        if (!text) return shown.replaceChildren(el("p", {}, tr("Für diese Datei gibt es keine Vorschau. Lade sie herunter.")));
        shown.replaceChildren(el("pre", {className: "vaultText"}, text));
        if (kind !== "txt") shown.append(el("small", {}, tr("Vereinfachte Ansicht nur mit dem Text. Das Original lädst du herunter.")));
      } else shown.replaceChildren(el("p", {}, tr("Für diese Datei gibt es keine Vorschau. Lade sie herunter.")));
    };
    const pdf = el("button", {type: "button"}, tr("PDF öffnen")), save = el("button", {type: "button"}, tr("Herunterladen")), drop = el("button", {type: "button"}, tr("Löschen"));
    pdf.onclick = () => {
      // Opened at once, otherwise the browser blocks the window.
      const tab = open("", "_blank");
      run(async () => {
        try {
          const url = picture(await fetchFile(file), "application/pdf");
          if (tab) tab.location = url;
          else throw Error(tr("Der Browser hat das neue Fenster blockiert. Lade die Datei herunter."));
        } catch (error) { tab?.close(); throw error; }
      }, pdf);
    };
    save.onclick = () => run(async () => el("a", {href: picture(await fetchFile(file), "application/octet-stream"), download: file.name}).click(), save);
    drop.onclick = async () => {
      if (await ask(tr("Diese Datei aus dem Tresor löschen?"), file.name + "\n\n" + tr("Das lässt sich nicht zurücknehmen."), tr("Löschen"), true))
        run(() => update({files: entry.content.files.filter(other => other.id !== file.id)}), drop);
    };
    box.append(el("div", {className: "row"}, el("span", {}, file.name, el("small", {}, sizeText(file.size))),
      el("div", {className: "inline"}, ending(file.name) === "pdf" && pdf, save, content.files.length > 1 && drop)), shown);
    if (file.facts?.length) box.append(el("details", {}, el("summary", {}, tr("Angaben aus dem Archiv")), el("dl", {className: "vaultFacts"}, ...file.facts.flatMap(([name, value]) => [el("dt", {}, tr(name)), el("dd", {}, value)]))));
    run(reveal);
    return box;
  });
  const form = el("form", {}, el("label", {}, tr("Titel"), title), tags.box, ...files,
    el("div", {className: "inline"},
      el("button", {type: "button", onclick: () => choose($("camera"), add)}, tr("Foto ergänzen")),
      el("button", {type: "button", onclick: () => choose($("files"), add)}, tr("Datei ergänzen"))),
    el("label", {}, tr("Notiz"), note),
    el("footer", {}, el("button", {className: "primary"}, tr("Speichern")),
      el("button", {type: "button", className: "away", onclick: async event => {
        const button = event.currentTarget;
        if (await ask(tr("„{0}“ endgültig löschen?", content.title), tr("Der Eintrag und seine Dateien verschwinden aus dem Tresor. Das lässt sich nicht zurücknehmen."), tr("Endgültig löschen"), true))
          run(async () => {
            await api("/api/vault/entries/" + entry.id + "?revision=" + latest(entry).revision, "DELETE");
            entries = entries.filter(other => other.id !== entry.id);
            $("sheet").close();
          }, button);
      }}, tr("Eintrag löschen"))));
  onSubmit(form, async () => {
    await update({});
    $("sheet").close();
    say(tr("Gespeichert."), true);
  });
  sheet(content.title, form);
}

// Documents from the archive

const factNames = {party: "Absender", kind: "Typ", day: "Dokumentdatum", reference: "Referenz", amount: "Betrag", due: "Fälligkeit", tags: "Tags", note: "Notiz", summary: "Zusammenfassung", description: "Bildbeschreibung"};
function facts(d) {
  const values = {...d, day: d.day && showDay(d.day), due: d.due && showDay(d.due), amount: [d.amount, d.currency].filter(Boolean).join(" "), tags: d.tags.join(", ")};
  return Object.entries(factNames).filter(([key]) => values[key]).map(([key, name]) => [name, values[key]]);
}
async function fromArchive(d, progress) {
  const place = "/api/documents/" + d.id + "/file/";
  const data = new Uint8Array(await (await send(place + "original")).arrayBuffer());
  if (await vaultCrypt.sha(data) !== d.sha) throw Error(tr("Das Original von „{0}“ passt nicht zu seiner Prüfsumme. Es bleibt im Archiv.", d.title));
  const images = [];
  for (const role of d.previews) images.push(new Uint8Array(await (await send(place + role)).arrayBuffer()));
  // Photos keep their own picture. The pages stand for all that a browser cannot show.
  const file = {...await keep(data, done => progress(done * (images.length ? 0.6 : 1))), name: d.name, facts: facts(d)};
  if (images.length) {
    const all = new Uint8Array(images.reduce((sum, image) => sum + image.length, 0));
    let at = 0;
    for (const image of images) { all.set(image, at); at += image.length; }
    file.pages = {...await keep(all, done => progress(0.6 + done * 0.4)), parts: images.map(image => image.length)};
  }
  const thumb = await thumbnail(new Blob([images[0] || data]));
  if (thumb) file.thumb = thumb;
  return file;
}
async function openMove(ids) {
  let items = (await api("/api/vault/documents", "POST", {ids})).items;
  if (!items.length) return say(tr("Diese Dokumente sind nicht mehr im Archiv."));
  const tags = tagPicker(startTags()), list = el("ul", {className: "moveList"}), together = el("input", {type: "checkbox"}), title = el("input", {maxLength: 200, value: items[0].title});
  const togetherRow = el("label", {className: "check"}, together, tr("Alles in einen Eintrag legen, zum Beispiel Vorder- und Rückseite")), titleRow = el("label", {}, tr("Titel"), title);
  const move = el("button", {className: "primary"}, tr("In den Tresor verschieben"));
  const extra = el("p", {className: "warning"});
  const paint = () => {
    const chosen = new Set(items.map(d => d.id));
    let open = 0;
    list.replaceChildren(...items.map(d => {
      const others = d.related.filter(other => !chosen.has(other.id));
      open += others.length;
      return el("li", {}, el("strong", {}, d.title), el("small", {}, ["D-" + d.id, d.name, sizeText(d.size), d.trash && tr("im Papierkorb"), d.busy && tr("wird gerade bearbeitet")].filter(Boolean).join(" · ")),
        ...others.map(other => {
          const box = el("input", {type: "checkbox"});
          box.onchange = () => run(async () => {
            items.push(...(await api("/api/vault/documents", "POST", {ids: [other.id]})).items);
            paint();
          }, box);
          return el("label", {className: "check"}, box, other.trash ? tr("„{0}“ (D-{1}, im Papierkorb) auch verschieben", other.title, other.id) : tr("„{0}“ (D-{1}) auch verschieben", other.title, other.id));
        }));
    }));
    extra.hidden = !open;
    extra.textContent = tr("Im Archiv liegen noch andere Fassungen mit diesem Inhalt, zum Beispiel Dubletten oder der ursprüngliche Scan. Ohne Haken bleiben sie dort lesbar.");
    togetherRow.hidden = items.length < 2;
    titleRow.hidden = !together.checked || items.length < 2;
    move.disabled = items.some(d => d.busy);
  };
  together.onchange = paint;
  const form = el("form", {}, list, extra, togetherRow, titleRow, tags.box,
    el("p", {}, tr("Papermind legt Original und Seitenbilder verschlüsselt in den Tresor und liest sie zur Kontrolle zurück. Erst dann löscht es das Dokument mit Text, Zusammenfassung und Freigaben endgültig aus dem Archiv.")),
    el("p", {className: "warning"}, tr("Ältere Sicherungen, Snapshots und Zweitkopien enthalten das Dokument weiterhin unverschlüsselt. Lösche sie dort selbst, wenn das nicht so bleiben soll.")),
    el("footer", {}, move));
  let saved = 0;
  onSubmit(form, async () => {
    if (!await ask(items.length === 1 ? tr("Dieses Dokument in den Tresor verschieben?") : tr("{0} Dokumente in den Tresor verschieben?", items.length), tr("Original und Angaben werden im Archiv endgültig gelöscht. Danach brauchst du zum Öffnen das Tresorpasswort."), tr("Verschieben"), true)) return;
    await transfer(transport, () => arrived(saved));
  });
  const transport = async () => {
    const joined = together.checked && items.length > 1, total = items.length;
    let count = 0;
    for (const group of joined ? [[...items]] : items.map(d => [d])) {
      const files = [];
      for (const d of group) {
        const label = tr("Dokument {0} von {1} wird verschlüsselt", ++count, total);
        show(label);
        files.push(await fromArchive(d, done => show(label, done)));
      }
      const content = {title: joined ? title.value.trim() || group[0].title : group[0].title, note: "", tags: tags.value(), files};
      const entry = await saveEntry({id: vaultCrypt.name(), revision: 0}, content);
      show(tr("Der Tresor wird geprüft"));
      await checkFiles(parts(content));
      await api("/api/vault/erase", "POST", {entry: entry.id, revisions: Object.fromEntries(group.map(d => [d.id, d.revision]))}, null).catch(error => {
        throw Error(tr("„{0}“ liegt im Tresor, ist aber auch noch im Archiv.", content.title) + " " + error.message);
      });
      saved += group.length;
      items = items.filter(d => !group.includes(d));
      paint();
    }
    $("sheet").close();
    say(total === 1 ? tr("Das Dokument liegt jetzt nur noch im Tresor.") : tr("{0} Dokumente liegen jetzt nur noch im Tresor.", total), true);
  };
  paint();
  sheet(tr("In den Tresor verschieben"), form);
}

run(async () => {
  $("waiting").textContent = tr("Der Tresor wird geladen …");
  $("waiting").hidden = false;
  if (!globalThis.crypto?.subtle) throw Error(tr("Der Tresor braucht eine sichere Verbindung. Öffne Papermind über https oder direkt auf dem Server."));
  const report = await api("/api/vault");
  ({keys: stored, revision, limit} = report);
  view(stored ? "unlock" : "setup");
});
