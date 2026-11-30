// Render existing article templates into directly readable, dependency-free HTML.
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

import { writeArticlePages } from "./article_pages.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const sourceShell = fs.readFileSync(
  path.join(root, "tools/shell.html"),
  "utf8",
);
const context = vm.createContext({});
const chinese = vm.createContext({
  URL,
  window: { location: { href: "https://nexusui.studio/?lang=zh" }, localStorage: { getItem: () => null } },
  document: { documentElement: {} },
});
let chineseTitles;
for (const match of sourceShell.matchAll(
  /<script\b[^>]*src="([^"?]+)[^"]*"[^>]*>/g,
)) {
  if (!/^(locales\/|content\/|pages\/ai\/ai\.js|shared\/(?:i18n|document)\.js)/.test(match[1]))
    continue;
  const file = match[1];
  const script = fs.readFileSync(path.join(root, file), "utf8");
  vm.runInContext(script, context, { filename: file });
  if (!chineseTitles) {
    vm.runInContext(script, chinese, { filename: file });
    if (file === "content/catalog.js") {
      chineseTitles = new Map(vm.runInContext("SITE_CATALOG.entries.map(page => [page.id, page.title])", chinese));
    }
  }
}
const app = fs.readFileSync(path.join(root, "app.js"), "utf8");
const names = app.match(/const complete = new Map\(\s*\[([\s\S]*?)\]\.map/)[1];
const data = vm.runInContext(
  `({ catalog: SITE_CATALOG, version: SITE_STARTER_SOURCES.version, document: SITE_DOCUMENT, ai: SITE_AI_PAGE, articles: [${names}] })`,
  context,
);
data.chineseTitles = chineseTitles;
writeArticlePages(root, sourceShell, data, vm.runInContext("SITE_I18N.text", context));
console.log(`Generated ${data.catalog.entries.length} articles from existing content.`);
