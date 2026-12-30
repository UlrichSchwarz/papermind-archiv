"use strict";
// One corrected type for all documents of the same form. The owner sees the list first.
function kindButton() {
  return '<div id="kindMore" hidden><button type="button" class="link" id="kindForMore">' + tr("Typ für alle ähnlichen Dokumente übernehmen") + "</button></div>";
}
function bindKind(d, form) {
  const field = form.elements.kind, draw = () => $("kindMore").hidden = !field.value.trim();
  field.addEventListener("input", draw);
  // A title made of sender and type follows the new type, as it does for the others.
  let before = d.kind;
  field.addEventListener("change", () => {
    const title = form.elements.title, kind = field.value.trim();
    if (!kind) return;
    if (title.value === d.party + " · " + before) title.value = d.party + " · " + kind;
    before = kind;
  });
  draw();
  $("kindForMore").onclick = async e => {
    const button = e.currentTarget, kind = field.value.trim(), label = button.textContent;
    button.disabled = true;
    button.textContent = tr("Suche ähnliche Dokumente …");
    try {
      const {items} = await api(base(d.id) + "/alike?" + new URLSearchParams({kind}));
      if (!button.isConnected) return;
      if (items.length) openKinds(d, kind, items);
      else notice(tr("Keine ähnlichen Dokumente mit einem anderen Typ gefunden."));
    } finally {
      button.disabled = false;
      button.textContent = label;
    }
  };
}
function openKinds(d, kind, items) {
  show(tr("Typ „{0}“ übernehmen", kind),
    "<p>" + tr("Diese Dokumente sehen ähnlich aus, haben aber einen anderen Typ. Entferne den Haken, wo der neue Typ nicht passt. Geändert wird nur der Typ, abgelegt wird nichts.") + "</p>" +
    (items.some(item => item.chosen) ? '<p class="muted">' + tr("Von dir schon bestätigte Dokumente sind nicht angehakt.") + "</p>" : "") +
    '<form id="kindForm"><label class="check"><input type="checkbox" id="kindAll">' + tr("Alle auswählen") + '</label><div class="kindList">' +
    items.map(item => '<label class="check entry"><input type="checkbox" name="doc" value="' + item.id + '"' + (item.chosen ? "" : " checked") + ">" +
      (item.preview ? '<img class="thumb" alt="" loading="lazy" src="' + base(item.id) + '/file/preview-1?small=true">' : "") +
      "<span><strong>" + esc(item.title) + "</strong><small>" +
      esc([item.kind || tr("Ohne Typ"), fmt(item.day), item.state === "filed" ? tr("Abgelegt") : tr("Im Eingang"), "D-" + item.id].join(" · ")) +
      "</small></span></label>").join("") +
    '</div><div class="kindFooter"><button class="primary"></button></div></form>');
  const form = $("kindForm"), all = $("kindAll"), submit = form.querySelector(".primary");
  const boxes = [...form.querySelectorAll("[name=doc]")];
  const draw = () => {
    const count = boxes.filter(box => box.checked).length;
    all.checked = count === boxes.length;
    all.indeterminate = count > 0 && !all.checked;
    submit.disabled = !count;
    submit.textContent = count ? tr("Für {0} übernehmen", plural(count, tr("Dokument"), tr("Dokumente"))) : tr("Nichts ausgewählt");
  };
  form.onchange = e => {
    if (e.target === all) boxes.forEach(box => box.checked = all.checked);
    draw();
  };
  draw();
  form.onsubmit = async e => {
    e.preventDefault();
    const revisions = {};
    items.forEach((item, i) => { if (boxes[i].checked) revisions[item.id] = item.revision; });
    submit.disabled = true;
    try {
      const r = await api("/api/kinds", "POST", {kind, revisions});
      const open = unsaved;
      modal.close();
      await refresh(d.id, page);
      notice(tr("{0} jetzt den Typ „{1}“.", plural(r.changed, tr("Dokument hat"), tr("Dokumente haben")), r.kind) +
        (open ? " " + tr("Speichere noch das geöffnete Dokument.") : ""));
    } finally {
      if (submit.isConnected) submit.disabled = false;
    }
  };
}
