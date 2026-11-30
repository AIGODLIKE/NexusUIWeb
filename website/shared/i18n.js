"use strict";

const SITE_I18N = (() => {
  const normalize = (value) => value.replace(/\s+/g, " ").trim();
  const key = "nexus-site-language";
  let language = "en";
  if (typeof window !== "undefined") {
    const requested = new URL(window.location.href).searchParams.get("lang");
    let saved;
    try {
      saved = window.localStorage.getItem(key);
    } catch (error) {
      if (error.name !== "SecurityError") throw error;
    }
    language = ["en", "zh"].includes(requested)
      ? requested
      : ["en", "zh"].includes(saved)
        ? saved
        : "en";
    document.documentElement.lang = language === "zh" ? "zh-CN" : "en";
  }
  const cache = new Map();
  const escapePattern = (value) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  // Compile small, first-character groups instead of one document-sized regex.
  const groups = new Map();
  for (const source of Object.keys(SITE_ENGLISH)) {
    const first = source[0];
    if (!groups.has(first)) groups.set(first, []);
    groups.get(first).push(source);
  }
  const patterns = new Map();
  function replaceFragments(value) {
    let result = "";
    for (let index = 0; index < value.length; ) {
      const first = value[index];
      if (!patterns.has(first) && groups.has(first)) {
        patterns.set(
          first,
          new RegExp(
            groups
              .get(first)
              .sort((a, b) => b.length - a.length)
              .map((source) => escapePattern(source).replace(/ /g, "\\s+"))
              .join("|"),
            "y",
          ),
        );
      }
      const pattern = patterns.get(first);
      if (pattern) {
        pattern.lastIndex = index;
        const match = pattern.exec(value);
        if (match) {
          result += SITE_ENGLISH[normalize(match[0])];
          index += match[0].length;
          continue;
        }
      }
      result += value[index++];
    }
    return result;
  }
  const punctuation = (value) =>
    value
      .replace(
        /[。，、：；（）]/g,
        (mark) =>
          ({
            "。": ". ",
            "，": ", ",
            "、": ", ",
            "：": ": ",
            "；": "; ",
            "（": " (",
            "）": ") ",
          })[mark],
      );
  function text(value) {
    if (language === "zh") return value;
    if (!/[\p{Script=Han}]/u.test(value)) return punctuation(value);
    if (cache.has(value)) return cache.get(value);
    const source = normalize(value);
    const result = Object.hasOwn(SITE_ENGLISH, source)
      ? value.match(/^\s*/)[0] + SITE_ENGLISH[source] + value.match(/\s*$/)[0]
      : replaceFragments(value);
    const localized = punctuation(result);
    cache.set(value, localized);
    return localized;
  }
  function template(parts, ...values) {
    const result = parts.reduce(
      (result, part, index) =>
        result + text(part) + (index < values.length ? values[index] : ""),
      "",
    );
    if (language === "zh") return result;
    // Chinese prose can touch inline elements; English words need separators.
    // Leave complete code samples untouched, including their highlighted spans.
    return result.split(/(<pre\b[\s\S]*?<\/pre>)/gi).map((part, index) =>
      index % 2 ? part : part
        .replace(/([\w.!?;)])(<(?:a|strong|em|code)\b)/g, "$1 $2")
        .replace(/(<\/(?:a|strong|em|code)\s*>)([\w(])/g, "$1 $2")
        .replace(/(<\/(?:a|strong|em|code)\s*>)(<(?:a|strong|em|code)\b)/g, "$1 $2")
        .replace(/(<\/(?:a|strong|em|code)\s*>)\s+([.,;:!?])/g, "$1$2"),
    ).join("");
  }
  function initialize() {
    const base = document.querySelector("base");
    if (base) {
      if (base.dataset.siteEntry) {
        // Preserve document-relative resources before enabling site-relative app navigation.
        for (const node of document.querySelectorAll('[src^="../"], [href^="../"]')) {
          const name = node.hasAttribute("src") ? "src" : "href";
          node.setAttribute(name, new URL(node.getAttribute(name), location.href).href);
        }
      }
      const address = new URL(base.dataset.siteEntry || base.href, location.href);
      address.searchParams.set("lang", language);
      base.href = address.href;
    }
    document.querySelectorAll("[data-site-zh]").forEach((node) => {
      node.textContent = text(node.dataset.siteZh);
    });
    for (const name of ["aria-label", "title", "placeholder", "alt"]) {
      document.querySelectorAll(`[data-site-zh-${name}]`).forEach((node) => {
        node.setAttribute(
          name,
          text(node.getAttribute(`data-site-zh-${name}`)),
        );
      });
    }
    for (const link of document.querySelectorAll("a[data-article-index]")) {
      link.href = `articles/index.html?lang=${language}`;
    }
    for (const link of document.querySelectorAll("a[data-site-route]")) {
      link.href = link.dataset.siteRoute;
    }
    document.querySelectorAll("[data-language-switch]").forEach((button) => {
      button.textContent = language === "en" ? "中文" : "English";
      button.setAttribute(
        "aria-label",
        language === "en" ? "切换为中文" : "Switch to English",
      );
      button.addEventListener("click", () => {
        const next = language === "en" ? "zh" : "en";
        try {
          localStorage.setItem(key, next);
        } catch (error) {
          if (!["SecurityError", "QuotaExceededError"].includes(error.name))
            throw error;
        }
        const address = new URL(location.href);
        address.searchParams.set("lang", next);
        location.assign(address.href);
      });
    });
  }
  return { text, template, language, initialize };
})();
