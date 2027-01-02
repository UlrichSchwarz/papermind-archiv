"use strict";
(() => {
  const filter = document.querySelector("#filter");
  const controls = [...document.querySelectorAll(".operator input")];
  const error = document.querySelector("[role=alert]");
  function update() {
    document.body.classList.toggle("onlyOpen", filter.checked);
    document.querySelector("#remaining").textContent = controls.filter(c => !c.checked).length;
  }
  filter.addEventListener("change", update);
  for (const input of controls) {
    input.addEventListener("change", async () => {
      const checked = input.checked;
      input.disabled = true;
      error.hidden = true;
      try {
        const response = await fetch("/api/security/checklist/" + input.value + "?checked=" + checked, {
          method: "PUT", headers: {"X-CSRF": document.querySelector('meta[name="csrf"]').content},
        });
        if (!response.ok) throw new Error();
        input.closest("label").querySelector("time").textContent = (await response.json()).at;
      } catch {
        input.checked = !checked;
        error.hidden = false;
      } finally {
        input.disabled = false;
        update();
      }
    });
  }
  for (const box of document.querySelectorAll(".prompt")) {
    const text = box.querySelector("pre");
    box.querySelector("button").addEventListener("click", async () => {
      let result = "#copied";
      try {
        await navigator.clipboard.writeText(text.textContent);
      } catch {
        box.querySelector("details").open = true;
        getSelection().selectAllChildren(text);
        result = "#selected";
      }
      for (const status of document.querySelectorAll(".prompt [role=status]")) status.textContent = "";
      box.querySelector("[role=status]").textContent = document.querySelector(result).textContent;
    });
  }
  let collapsed = [];
  window.addEventListener("beforeprint", () => {
    collapsed = [...document.querySelectorAll(".auditRow:not([open])")];
    for (const item of collapsed) item.open = true;
  });
  window.addEventListener("afterprint", () => { for (const item of collapsed) item.open = false; });
  document.querySelector("#print").addEventListener("click", () => window.print());
  update();
})();
