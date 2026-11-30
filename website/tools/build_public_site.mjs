// Assemble the public reading edition. Project implementations are never bundle inputs.
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";
import { escape, writeArticlePages } from "./article_pages.mjs";
import { buildPublicIcons } from "./presentation_icons.mjs";
import { publicNotices } from "./public_notices.mjs";
import { buildPublicReading } from "./public_reading.mjs";

const site = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dest = path.resolve(process.argv[2]);
if (!fs.statSync(dest).isDirectory() || fs.readdirSync(dest).length) throw Error("Use an empty public output directory.");
function bytes(file) {
  const input = path.join(site, file);
  if (fs.realpathSync(input) !== path.join(fs.realpathSync(site), file) || !fs.statSync(input).isFile()) {
    throw Error("Unexpected public website input: " + file);
  }
  return fs.readFileSync(input);
}
const read = (file) => bytes(file).toString("utf8");
const logo = "data:image/png;base64," + bytes("assets/logo.png").toString("base64");
const pattern = "data:image/png;base64," + bytes("assets/floating-pattern.png").toString("base64");
const presentation = path.join(dest, "presentation");
fs.mkdirSync(presentation);
for (const file of ["share.jpg", "share-en.jpg"]) fs.writeFileSync(path.join(presentation, file), bytes("assets/" + file));

const publicIcons = buildPublicIcons(bytes);
const reading = buildPublicReading(site);
for (const [lang, copy] of Object.entries(reading)) copy.articles.license.body += publicNotices(lang, read);
fs.writeFileSync(path.join(presentation, "reading.js"), "const publicReading=" + JSON.stringify(reading) + ";\n");

// Only layout, browser UI and the website's stand-alone mock workspace run in visitors' browsers.
const viewerFiles = [
  "shared/i18n.js", "shared/theme.js", "shared/document.js", "shared/search.js",
  "demos/blender/renderer.js", "demos/blender/floating.js", "demos/blender/layout.js",
  "demos/blender/viewport-controls.js", "demos/blender/lab.js",
  "pages/home/hero-animation.js", "pages/home/home.js", "app.js"
];
const cssFiles = [
  "shared/theme.css", "shared/site.css", "shared/document.css", "pages/home/home.css",
  "pages/ai/ai.css", "demos/blender/lab.css", "demos/blender/floating.css"
];
const profile = read("intro/index.html");
const authorShell = read("tools/shell.html");
const split = authorShell.indexOf("<body>");
if (split < 0) throw Error("Missing site shell");
const publicBody = authorShell.slice(split)
  .replace(/<a href="https:\/\/github\.com\/AIGODLIKE\/NexusUIWeb\/tree\/main\/website">网站源码<\/a>/, "")
  .replaceAll("assets/logo.svg", logo);
if (/github\.com\/AIGODLIKE|<script\b/i.test(publicBody)) throw Error("Unexpected site shell content");
const head = profile.slice(0, profile.indexOf("</head>"));
const shell = head + '<link rel="icon" href="'+logo+'">' +
  '<link rel="stylesheet" href="presentation/site.css">' +
  '<script defer src="presentation/reading.js"></script><script defer src="presentation/site.js"></script></head>\n' + publicBody;
const context = vm.createContext({});
vm.runInContext(read("locales/en.js"), context);
vm.runInContext(read("shared/i18n.js"), context);
vm.runInContext(read("shared/document.js"), context);
const get = expression => vm.runInContext(expression, context);
const data = reading.en;
writeArticlePages(dest, shell, {
  catalog: data, document: get("SITE_DOCUMENT"), version: data.version,
  chineseTitles: new Map(reading.zh.entries.map(page => [page.id, page.title])),
  ai: {...data.ai, render: () => data.ai.body},
  articles: Object.entries(data.articles).map(([id, article]) => ({id, render: () => article.body}))
}, get("SITE_I18N.text"));
const homePath = path.join(dest, "index.html");
const fallback = profile.match(/<main>([\s\S]*?)<\/main>/)[1];
const shareTitle = profile.match(/<meta property="og:title" content="[^"]*"\s*\/?>/)[0];
const shareDescription = profile.match(/<meta property="og:description" content="[^"]*"\s*\/?>/)[0];
const home = fs.readFileSync(homePath, "utf8")
  .replace('<main id="main" tabindex="-1"></main>', () => '<main id="main" tabindex="-1"><noscript>'+fallback+'</noscript></main>')
  .replace(/<meta property="og:title" content="[^"]*"\s*\/?>/, () => shareTitle)
  .replace(/<meta property="og:description" content="[^"]*"\s*\/?>/, () => shareDescription);
fs.writeFileSync(homePath, home);
const englishTitle = profile.match(/<title>([^<]+)<\/title>/)[1];
const englishDescription = "Bring existing web interfaces into Blender and connect them to scenes, tools and file operations.";
fs.writeFileSync(path.join(dest, "index.en.html"), home
  .replace(shareTitle, '<meta property="og:title" content="' + escape(englishTitle) + '" />')
  .replace(shareDescription, '<meta property="og:description" content="' + englishDescription + '" />')
  .replace(/<meta name="description" content="[^"]*"\s*\/?>/, '<meta name="description" content="' + englishDescription + '" />')
  .replace("presentation/share.jpg", "presentation/share-en.jpg")
  .replace("</head>", '<meta property="og:url" content="https://nexusui.studio/?lang=en" /></head>'));

const browserModules = Object.fromEntries(viewerFiles.map(file => [file, read(file)]));
const visibleText = [publicBody, ...Object.values(browserModules)].join("\n").replace(/\s+/g, " ");
const dictionary = Object.fromEntries(Object.entries(get("SITE_ENGLISH")).filter(([source]) => visibleText.includes(source)));
const types = Object.entries(data.articles).map(([id, a]) => {
  if (!/^SITE_[A-Z_]+$/.test(a.binding)) throw Error("Unexpected reading identifier");
  return 'const '+a.binding+'=article('+JSON.stringify(id)+');';
});
const readingBindings = `
const currentReading=publicReading[SITE_I18N.language];
const SITE_PRODUCT=currentReading.product;
const SITE_CATALOG=currentReading;
const SITE_STARTER_SOURCES={version:currentReading.version};
const SITE_AI_PAGE={...currentReading.ai,id:"ai",render:()=>currentReading.ai.body};
function article(id){const a=currentReading.articles[id];return {id,legacyChapters:a.legacyChapters,render:()=>a.body};}
${types.join("\n")}`;
const pieces = [
  "const SITE_ENGLISH="+JSON.stringify(dictionary)+";", browserModules["shared/i18n.js"],
  readingBindings, "const publicIcons="+JSON.stringify(publicIcons)+";"
];
for (const name of viewerFiles.slice(1)) {
  let js = browserModules[name];
  if (name === "demos/blender/layout.js" || name === "demos/blender/viewport-controls.js") {
    js = js.replaceAll('assets/blender-icons/${name}.svg', '${publicIcons[name]}')
      .replaceAll('assets/blender-icons/${icon}.svg', '${publicIcons[icon]}')
      .replaceAll("assets/blender-icons/tool-select.svg", publicIcons["tool-select"])
      .replaceAll("assets/logo.svg", logo);
  }
  pieces.push(js);
}
function compile(source, loader, output) {
  const args = ["exec", "--yes", "--offline", "--package=esbuild@0.25.12", "--", "esbuild",
    "--minify", "--legal-comments=none", "--charset=utf8", "--target=es2020", "--loader="+loader];
  // npm.cmd needs the Windows shell; only fixed command arguments are passed.
  const contents = execFileSync(process.platform==="win32" ? "npm.cmd":"npm", args,
    {input:source, maxBuffer:16*1024*1024, shell:process.platform==="win32"});
  fs.writeFileSync(path.join(presentation, output), contents);
}
compile("(()=>{\n" + pieces.join("\n;\n") + "\n})();", "js", "site.js");
compile(cssFiles.map(read).join("\n").replaceAll("../../assets/floating-pattern.png", pattern), "css", "site.css");
