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
  let collapsed = [];
  window.addEventListener("beforeprint", () => {
    collapsed = [...document.querySelectorAll("details:not([open])")];
    for (const item of collapsed) item.open = true;
  });
  window.addEventListener("afterprint", () => { for (const item of collapsed) item.open = false; });
  document.querySelector("#print").addEventListener("click", () => window.print());
  update();
})();
