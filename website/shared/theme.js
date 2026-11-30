"use strict";

(() => {
  const key = "nexus-site-theme";
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  let choice = "system";
  try {
    const saved = localStorage.getItem(key);
    if (["system", "dark", "light"].includes(saved)) choice = saved;
  } catch (error) {
    if (error.name !== "SecurityError") throw error;
  }
  function apply() {
    document.documentElement.dataset.theme =
      choice === "system" ? (system.matches ? "dark" : "light") : choice;
    const dark = document.documentElement.dataset.theme === "dark";
    document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
      button.setAttribute("aria-checked", String(dark));
      button.title = dark ? SITE_I18N.text("切换为浅色") : SITE_I18N.text("切换为深色");
    });
    document
      .querySelectorAll("[data-theme-auto]")
      .forEach((button) =>
        button.setAttribute("aria-pressed", String(choice === "system")),
      );
    window.dispatchEvent(new Event("site-theme-change"));
  }
  apply();
  system.addEventListener("change", () => {
    if (choice === "system") apply();
  });
  function choose(value) {
    choice = value;
    try {
      localStorage.setItem(key, choice);
    } catch (error) {
      if (!["SecurityError", "QuotaExceededError"].includes(error.name))
        throw error;
    }
    apply();
  }
  document.addEventListener("DOMContentLoaded", () => {
    apply();
    document.querySelectorAll("[data-theme-toggle]").forEach((button) =>
      button.addEventListener("click", () => {
        choose(
          document.documentElement.dataset.theme === "dark" ? "light" : "dark",
        );
      }),
    );
    document
      .querySelectorAll("[data-theme-auto]")
      .forEach((button) =>
        button.addEventListener("click", () => choose("system")),
      );
  });
})();
