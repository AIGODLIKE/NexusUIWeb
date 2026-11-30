import { useEffect, useState } from "react";

let locale = "en";
let messages = Object.create(null);
let started = false;
const listeners = new Set();

export function t(key, values = {}, fallback = key) {
  let result = String(messages[key] ?? fallback);
  Object.entries(values).forEach(([name, value]) => {
    result = result.replaceAll(`{${name}}`, String(value));
  });
  return result;
}

export function currentLocale() {
  return locale;
}

function applyI18n(snapshot) {
  const item = snapshot?.item || {};
  messages = item.messages || Object.create(null);
  locale = item.locale === "zh-CN" ? "zh-CN" : "en";
  document.documentElement.lang = locale;
  document.title = t("page.title", {}, "Nexus Agent");
  listeners.forEach((listener) => listener(locale));
}

async function startI18n() {
  if (started) return;
  started = true;
  const startedAt = Date.now();
  while (Date.now() - startedAt < 5000) {
    const acquire = window.acquireNexusWebUI;
    const webui = typeof acquire === "function" ? acquire() : null;
    if (webui) {
      try {
        await webui.ready();
        await webui.state.subscribe("plugin.i18n", {}, applyI18n);
      } catch (_error) {
        // The standalone preview intentionally remains usable in English.
      }
      return;
    }
    await new Promise((resolve) => window.setTimeout(resolve, 16));
  }
}

export function useI18n() {
  const [value, setValue] = useState(locale);
  useEffect(() => {
    listeners.add(setValue);
    void startI18n();
    return () => listeners.delete(setValue);
  }, []);
  return value;
}
