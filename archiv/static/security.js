"use strict";
(() => {
  const filter = document.querySelector("#filter");
  const controls = [...document.querySelectorAll(".operator input")];
  const error = document.querySelector("[role=alert]");
  const setup = document.querySelector("#reviewForm");
  if (setup) {
    const zones = setup.querySelector("datalist");
    const zone = setup.elements.zone;
    const hint = setup.querySelector("[role=status]");
    const invalid = hint.textContent;
    const profile = setup.elements.profile;
    const files = setup.querySelector("#reviewFiles");
    function sources() {
      const byProfile = {lxc: "host.json + guest.json", pi: "host.json",
        docker: "host.json + container.json"};
      files.parentElement.hidden = profile.value === "off";
      files.textContent = byProfile[profile.value] || "";
    }
    profile.addEventListener("change", sources);
    sources();
    const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    for (const key of new Set([browserZone, ...(Intl.supportedValuesOf?.("timeZone") || [])])) {
      if (key && key !== "UTC") zones.append(new Option(key, key));
    }
    if (location.hash === "#update-review") setup.closest("details").open = true;
    setup.addEventListener("submit", async event => {
      event.preventDefault();
      const button = setup.querySelector("button");
      button.disabled = true;
      hint.textContent = invalid;
      hint.hidden = error.hidden = true;
      try {
        const response = await fetch("/api/security/update-review", {
          method: "PUT", headers: {"Content-Type": "application/json",
            "X-CSRF": document.querySelector('meta[name="csrf"]').content},
          body: JSON.stringify({profile: profile.value,
            clock: setup.elements.clock.value, zone: zone.value.trim()}),
        });
        if (response.status === 422) { hint.hidden = false; return; }
        if (!response.ok) throw new Error();
        location.hash = setup.elements.profile.value === "off" ? "update-review" : "daily-patches";
        location.reload();
      } catch {
        error.hidden = false;
        hint.textContent = error.textContent;
        hint.hidden = false;
      } finally { button.disabled = false; }
    });
  }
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
