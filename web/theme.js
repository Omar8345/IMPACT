"use strict";
(() => {
  const root = document.documentElement, toggle = document.querySelector("#theme-toggle");
  let theme = "dark";
  try { const s = localStorage.getItem("impact-theme"); if (s === "light" || s === "dark") theme = s; } catch {}
  root.dataset.theme = theme;
  if (!toggle) return;
  const sync = () => { const d = root.dataset.theme === "dark"; toggle.setAttribute("aria-pressed", String(d)); toggle.firstElementChild.textContent = d ? "☾" : "☀"; };
  sync();
  toggle.addEventListener("click", () => {
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark"; sync();
    try { localStorage.setItem("impact-theme", root.dataset.theme); } catch {}
  });
})();
