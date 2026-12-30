"use strict";
// Papermind's own question window instead of the plain one of the browser. Resolves to true or false.
let askOpen;
function ask(question, text, yes, danger = false) {
  askOpen?.(false);
  const box = document.createElement("dialog"), title = document.createElement("h2"), about = document.createElement("p"),
    buttons = document.createElement("div"), no = document.createElement("button"), go = document.createElement("button");
  box.className = "ask";
  box.setAttribute("role", "alertdialog");
  box.setAttribute("aria-labelledby", title.id = "askTitle");
  title.textContent = question;
  about.textContent = text;
  if (text) box.setAttribute("aria-describedby", about.id = "askText");
  else about.hidden = true;
  buttons.className = "askButtons";
  no.type = go.type = "button";
  // The setup assistant uses this window without translations.
  no.textContent = typeof tr === "function" ? tr("Abbrechen") : "Abbrechen";
  go.textContent = yes;
  go.className = danger ? "danger" : "primary";
  buttons.append(no, go);
  box.append(title, about, buttons);
  document.body.append(box);
  return new Promise(resolve => {
    const answer = askOpen = value => {
      if (askOpen === answer) askOpen = null;
      // Closing first returns the focus to the button that asked.
      if (box.open) box.close();
      box.remove();
      resolve(value);
    };
    no.onclick = () => answer(false);
    go.onclick = () => answer(true);
    box.onclose = () => answer(false);
    box.onkeydown = e => {
      e.stopPropagation();
      if (e.key !== "Escape" || e.isComposing) return;
      e.preventDefault();
      answer(false);
    };
    box.showModal();
    // Enter must not delete anything by accident.
    (danger ? no : go).focus();
  });
}
