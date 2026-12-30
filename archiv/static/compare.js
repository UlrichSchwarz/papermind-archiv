"use strict";
// Two documents that are probably the same, side by side. The owner decides which one stays.
let compareTurn = 0;
const twinLater = new Set();
function drawTwins(s) {
  $("twinCount").textContent = decimal(s.twins);
  $("twinText").textContent = s.twins ? tr("vermutlich doppelt") : tr("gefunden");
  $("twinState").textContent = s.twins_waiting ? tr("Prüft noch {0}", plural(s.twins_waiting, tr("Dokument"), tr("Dokumente"))) : tr("Alle Dokumente sind geprüft");
  $("twinOpen").hidden = !s.twins;
  $("twinCount").closest("section").dataset.state = s.twins ? "open" : "";
}
// One pair after the other. Those put off come back with the next visit.
async function openTwins(first = true) {
  if (first) twinLater.clear();
  const {pairs} = await api("/api/twins");
  const left = pairs.filter(pair => !twinLater.has(pair.join()));
  if (left.length) return openCompare(...left[0], left.length);
  modal.close();
  notice(pairs.length ? tr("Den Rest kannst du später vergleichen.") : tr("Alles verglichen."));
}
$("twinOpen").onclick = () => openTwins();
// With "waiting", the pair is part of the list of all duplicates.
async function openCompare(id, other, waiting = 0) {
  const turn = ++compareTurn;
  // The older document is always on the left.
  const docs = await Promise.all([id, other].sort((a, b) => a - b).map(doc => api(base(doc))));
  if (turn !== compareTurn) return;
  const facts = [
    [tr("Datum"), d => fmt(d.day)], [tr("Betrag"), d => d.amount || "–"], [tr("Seiten"), d => String(d.pages.length)],
    [tr("Importiert"), d => new Date(d.imported).toLocaleDateString(locale)],
    [tr("Status"), d => d.state === "filed" ? tr("Abgelegt") : tr("Im Eingang")],
  ];
  const others = waiting ? [] : [...new Set(docs.flatMap(d => d.similar))].filter(doc => doc !== id).sort((a, b) => a - b);
  const last = Math.max(...docs.map(d => d.pages.length), 1);
  show(tr("Vielleicht doppelt vorhanden"),
    "<p>" + tr("Vergleiche beide Dokumente. Unterschiede sind gelb. Was du löschst, kommt in den Papierkorb.") + "</p>" +
    (others.length > 1 ? '<label class="compareOther">' + tr("Vergleichen mit") + '<select id="compareOther">' + others.map(doc =>
      '<option value="' + doc + '"' + (doc === other ? " selected" : "") + ">D-" + doc + "</option>").join("") + "</select></label>" : "") +
    '<div class="row compareTools">' + (last > 1 ? '<div class="inline"><button type="button" data-step="-1" aria-label="' + tr("Vorherige Seite") + '">←</button>' +
      '<span id="comparePage" aria-live="polite"></span><button type="button" data-step="1" aria-label="' + tr("Nächste Seite") + '">→</button></div>' : "<span></span>") +
    '<div class="inline">' + (waiting ? "<small>" + tr("Noch {0}", waiting) + '</small><button type="button" id="twinSkip">' + tr("Später") + "</button>" : "") +
    '<button type="button" id="keepBoth">' + tr("Beide behalten") + "</button></div></div>" +
    '<div class="compare">' + docs.map((d, i) => '<section aria-label="' + tr("Dokument D-{0}", d.id) + '"><h3>' + esc(d.title) + "</h3><small>D-" + d.id + "</small><dl>" +
      facts.map(([name, read]) => "<div" + (read(d) !== read(docs[1 - i]) ? ' class="differs"' : "") + "><dt>" + name + "</dt><dd>" + esc(read(d)) + "</dd></div>").join("") +
      '</dl><button type="button" class="danger" data-delete="' + d.id + '">' + tr("Dieses löschen") + '</button><div class="comparePreview"></div></section>').join("") +
    "</div>", true);
  const body = $("modalBody"), places = body.querySelectorAll(".comparePreview");
  let number = 1;
  const draw = () => {
    docs.forEach((d, i) => {
      const name = tr("Seite {0} von D-{1}", number, d.id), file = base(d.id) + "/file/preview-" + number;
      places[i].innerHTML = d.files.includes("preview-" + number)
        ? '<a href="' + file + '" target="_blank" rel="noopener" title="' + tr("Groß öffnen") + '"><img src="' + file + '" alt="' + name + '"></a>'
        : "<p>" + (number > d.pages.length ? tr("Keine Seite {0}", number) : tr("Keine Vorschau")) + "</p>";
    });
    if (last < 2) return;
    $("comparePage").textContent = tr("Seite {0} von {1}", number, last);
    for (const button of body.querySelectorAll("[data-step]"))
      button.disabled = number + Number(button.dataset.step) < 1 || number + Number(button.dataset.step) > last;
  };
  draw();
  for (const button of body.querySelectorAll("[data-step]"))
    button.onclick = () => { number += Number(button.dataset.step); draw(); };
  if ($("compareOther")) $("compareOther").onchange = e => openCompare(id, Number(e.target.value));
  const settled = async (left, more, message) => {
    editing = unsaved = false;
    if (waiting) await openTwins(false);
    else if (more.length) await openCompare(left.id, more[0]);
    else {
      modal.close();
      notice(message);
    }
    await (view === "dashboard" ? dashboard() : refresh(left.id, 1));
  };
  if ($("twinSkip")) $("twinSkip").onclick = () => {
    twinLater.add(docs.map(d => d.id).join());
    openTwins(false);
  };
  $("keepBoth").onclick = async e => {
    e.currentTarget.disabled = true;
    await api("/api/twins/" + docs[0].id + "/" + docs[1].id, "PUT");
    const mine = docs.find(d => d.id === id);
    await settled(mine, mine.similar.filter(doc => doc !== other), tr("Beide bleiben im Archiv."));
  };
  for (const button of body.querySelectorAll("[data-delete]")) button.onclick = async () => {
    const gone = docs.find(d => d.id === Number(button.dataset.delete)), left = docs.find(d => d !== gone);
    if (!await ask(tr("„{0}“ (D-{1}) in den Papierkorb legen?", gone.title, gone.id), tr("Freigaben für dieses Dokument enden."), tr("In den Papierkorb"), true)) return;
    const buttons = body.querySelectorAll("[data-delete]");
    buttons.forEach(b => b.disabled = true);
    try {
      await api("/portal/trash/" + gone.id + "?" + new URLSearchParams({restore: false, revision: gone.revision}), "PUT");
    } catch (error) {
      buttons.forEach(b => b.disabled = false);
      return notice(error.message, error.technical);
    }
    await settled(left, left.similar.filter(doc => doc !== gone.id), tr("D-{0} liegt im Papierkorb.", gone.id));
  };
}
