// Compile the reading copy locally. Only the returned text and markup reach the public site.
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { exampleNotes, typeNotes } from "./reading_notes.mjs";

const escape = (value) => String(value).replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);

function definitionSummary(name, value, en) {
  const lines = String(value).replace(/\/\*[\s\S]*?\*\//g, "").split("\n");
  const first = lines[0];
  const fields = [];
  const methods = [];
  const options = [];
  const parameters = [];
  let returns = "";
  const named = (key, type) => `<code>${escape(key)}</code>${type ? ` (${escape(type)})` : ""}`;
  const plainType = (type) => {
    // Some reflected annotations contain the private module that produced a forward reference.
    const reference = /^ForwardRef\('([^']+)'/.exec(type);
    const result = (reference?.[1] || type).trim().replace(/^['"]|['"]$/g, "");
    return result.length < 100 && !/nexus_web\.|[{};]/.test(result) ? result : "";
  };
  if (first.startsWith("def ")) {
    // Quoted annotations may themselves contain commas, union types and string literals.
    for (const m of first.matchAll(/(?:\(|,\s+)\*{0,2}(\w+):\s*(?:'([^']*)'|"([^"]*)"|(\w+))(?:\s*=\s*(None|True|False|\d+(?:\.\d+)?|'[^']*'|"[^"]*"|\(\)))?/g)) {
      const type = plainType(m[2] ?? m[3] ?? m[4]);
      const defaultValue = m[5] === undefined ? "" : (en ? ", default " : "，默认 ") + m[5];
      parameters.push(named(m[1], type + defaultValue));
    }
    returns = plainType(first.split(" -> ")[1] || "");
  } else {
    for (const line of lines.slice(1)) {
      const enumMember = /^\s+\w+ = '([a-z_]+)'$/.exec(line);
      if (enumMember) options.push(named(enumMember[1]));
      const member = /^\s{2}(?:readonly\s+|@property\s+)?([\w$]+)(\?)?\s*([(:<])/.exec(line);
      if (!member || member[1].startsWith("_")) continue;
      if (member[3] === ":") {
        const type = plainType(line.slice(member[0].length).trim().replace(/;$/, "").split(" = ")[0]);
        fields.push(named(member[1], [type, member[2] ? (en ? "optional" : "可选") : ""].filter(Boolean).join(", ")));
      } else {
        const returnType = line.split(/\)\s*(?:->|:)\s*/)[1] || "";
        methods.push(named(member[1], plainType(returnType.replace(/;$/, ""))));
      }
    }
    if (/^export type\b|^[\w]+ = .*Literal\[/.test(first)) {
      for (const match of lines.join(" ").matchAll(/['"]([\w.-]{1,60})['"]/g)) options.push(named(match[1]));
    }
  }
  const names = (label, values) => values.length
    ? `<p>${label} · ${[...new Set(values)].join(en ? ", " : "、")}</p>`
    : "";
  const explanation = typeNotes[name]?.[en ? 1 : 0];
  if (!explanation && !returns && ![parameters, fields, methods, options].some(items => items.length)) {
    throw new Error("Missing public explanation for " + name);
  }
  return `<div class="reference-summary"><strong><code>${escape(name)}</code></strong>${explanation ? "<p>" + escape(explanation) + "</p>" : ""}${
    names(en ? "Parameters" : "参数", parameters) +
    names(en ? "Fields" : "字段", fields) + names(en ? "Methods" : "方法", methods) +
    names(en ? "Named values" : "命名值", options) +
    (returns ? `<p>${en ? "Returns" : "返回值"} · <code>${escape(returns)}</code></p>` : "")
  }</div>`;
}

const withheld = "https://unpublished.invalid";
const documentationHosts = new Set([
  "www.gnu.org", "www.blender.org", "developers.google.com", "learn.chatgpt.com",
  "code.claude.com", "cursor.com",
]);
function checkReadingMarkup(body, allowedPreformattedText) {
  if (/<(?:script|iframe|object|embed|link|style|base|img|svg|form|textarea)\b|\s(?:src|srcset|on[a-z]+|style|download)\s*=/i.test(body)) {
    throw new Error("Non-reading content in a public article");
  }
  for (const match of body.matchAll(/<pre\b[^>]*>([\s\S]*?)<\/pre>/gi)) {
    const value = match[1].replace(/^<code\b[^>]*>([\s\S]*)<\/code>$/, "$1");
    if (!allowedPreformattedText.has(value)) throw new Error("Unreviewed preformatted content in public article");
  }
}
function publicLinks(html, lang) {
  const readingLink = (href, zh, en) => `<a href="${href}">${lang === "zh" ? zh : en}</a>`;
  // The authors' article templates supply the markup. Unknown destinations fail the build.
  return html.replace(/<a\b([^>]*?)\bhref="([^"]*)"([^>]*)>([\s\S]*?)<\/a\s*>/gi,
    (anchor, _before, href, _after, label) => {
      if (href === withheld) return readingLink("#/guide/obtain?at=locate", "在源码中查找文件", "Find files in the source archive");
      if (href === withheld + "/issues") return readingLink("#/faq/faq-open?at=report", "整理问题反馈", "Prepare a bug report");
      if (href === withheld + "/tree/main/skill/nexus-ui-web") return readingLink("#/guide/ai-start?at=skill", "安装 Skill", "Install the Skill");
      if (href === withheld + "/blob/main/skill/nexus-ui-web/references/97-example-guide.md")
        return readingLink("#/guide/obtain?at=examples", "安装官方示例", "Install the official examples");
      if (href.startsWith(withheld + "/")) return label.replace(/\s*[↗→]\s*$/, "");
      const notice = {"NOTICE.md": "site-notices", "THIRD_PARTY_LICENSES.md": "third-party-notices", LICENSE: "apache-license"}[href];
      if (notice) return `<a href="#/guide/license?at=${notice}">${label}</a>`;
      if (href.startsWith("#") ||
          /^index\.html\?lang=(en|zh)#\/home(?:\?|$)/.test(href)) return anchor;
      if (href === "https://nexusui.studio/") return `<a href="#/home">${label}</a>`;
      if (href.startsWith("https://") && documentationHosts.has(new URL(href).hostname)) return anchor;
      throw new Error(`Unreviewed ${lang} reference in public reading copy: ${href}`);
    });
}

// These offline passages point at adjacent implementation samples. Keep their instructions
// accurate in the web edition, which exposes the workflow and its public interfaces.
function publicInstructions(html, language) {
  const passages = language === "zh" ? [
    ['可复制的完整实现以<a href="#/guide/first-addon">第一个插件的完整源码</a>为准。', '完整接入流程见<a href="#/guide/first-addon">第一个插件制作教程</a>。'],
    ["完整可复制用法见", "导入与保存的操作步骤见"],
    ["下面这段放在模板已有的开窗操作中，用来替换对应的窗口配置。", "在模板已有的开窗操作中设置这些选项。"],
    ["不能只复制上面的配置就省略完整接入过程。", "这些开窗设置还需要配合完整的接入过程。"],
    ["完整实现与验收见", "操作流程与验收见"],
    ["以下代码仅放在已有确认回调中，result", "应在已有确认回调中检查结果，result"],
    ["它会先确认来源，再获取完整资料、放到支持的位置，并检查能否识别。", "请让它先核对你已提供的本地材料，再安装到支持的位置并检查能否识别。材料不全时，先列出缺项。"],
  ] : [
    ['The complete copyable implementation is in <a href="#/guide/first-addon">Complete first-add-on source</a>.', 'For the integration workflow, see <a href="#/guide/first-addon">Building your first add-on</a>.'],
    ["For complete copyable examples, see", "For the import and save workflows, see"],
    ["Replace the matching configuration inside the template's existing opening operation with this fragment.", "Set these options in the template's existing window-opening operation."],
    ["Copying configuration does not replace integration.", "These window settings work alongside the full integration lifecycle."],
    ["Use this only inside an existing commit callback with its result.", "Check these values in the existing commit callback."],
    ["It will verify the source, obtain complete materials, install in a supported location, and check recognition.", "Ask it to check the local files you supply, install the skill in a supported location and verify recognition. Ask it to identify any missing materials first."],
  ];
  for (const [before, after] of passages) html = html.replaceAll(before, after);
  return html;
}

function publicCopy(language, root) {
  const en = language === "en";
  const choose = (zh, english) => en ? english : zh;
  const read = (file) => fs.readFileSync(path.join(root, file), "utf8");
  const context = vm.createContext({
    URL,
    window: { location: { href: `https://nexusui.studio/?lang=${language}` }, localStorage: { getItem: () => null } },
    document: { documentElement: {} },
  });
  const load = (name) => vm.runInContext(read(name), context, { filename: name });
  const get = (name) => vm.runInContext(name, context);
  const source = read("tools/shell.html");
  load("locales/en.js");
  load("shared/i18n.js");
  load("shared/document.js");
  load("content/product.js");
  const product = get("SITE_PRODUCT");
  Object.assign(product, {
    sourceUrl: withheld, issuesUrl: withheld + "/issues", skillUrl: withheld + "/tree/main/skill/nexus-ui-web",
    supportNotice: choose("保留问题描述、复现步骤和已脱敏的诊断信息。使用第三方插件时，可先联系插件作者。", "Keep the issue description, steps to reproduce it and redacted diagnostics. For a third-party add-on, contact its author."),
  });
  load("content/ai-workflows.js");
  const workflows = get("SITE_AI_WORKFLOWS");
  workflows.install = choose(
    "请帮我从我提供的本地材料安装 Nexus UI Web Skill。确认工具支持本地 Skill，核对目录、许可和版本。遇到同名安装时保留已有内容，缺少文件时列出缺项。只安装 Skill，不修改我的插件或 Blender 环境。",
    "Install the Nexus UI Web Skill from the local files I provide. Verify local skill support and check the directory, license, and version. Preserve any existing installation and list any missing files. Only install the skill. Leave my add-on and Blender environment unchanged.");
  workflows.recognize = choose(
    "请确认你能读取本机的 Nexus UI Web Skill，并说明它适合做什么。核对 Blender 版本、支持的平台、配套框架和模板的本地位置，以及运行组件是否就绪。区分文件存在与实际运行通过。缺少材料时先告诉我，不创建或修改插件。",
    "Check that you can read the local Nexus UI Web Skill and explain its purpose. Verify the Blender version, supported platform, local framework and template, and runtime status. Distinguish available files from a working Blender installation. Report missing materials before creating or changing an add-on.");
  workflows.first = choose(
    "请使用我提供的本地 Nexus UI Web Skill 和同版材料，在我确认的位置创建一个独立 Blender 插件。做一个紧凑的深色窗口，中文标题为“我的场景”，点击“读取场景”可显示当前场景名称与物体数量。只完成打开窗口、读取、关闭和重新打开；不要修改场景、框架或官方示例。缺少运行组件时先让我确认安装。完成后说明打开方式和实际检查结果，不提交、不推送。",
    "Use my local Nexus UI Web Skill and matching materials to create a separate Blender add-on in the location I confirm. Make a compact dark window titled My Scene, with a Read Scene button that shows the current scene name and object count. Test opening, reading, closing and reopening it. Keep my scene, framework and official examples intact. Ask before installing a missing runtime. Explain how to open the tool and what you tested. Do not commit or push.");

  load("content/generated/api-sources.js");
  const api = get("SITE_API_SOURCES");
  const version = api.version;
  // Rendering the public article never opens the starter template or its generated source copy.
  context.SITE_STARTER_SOURCES = { version, files: {} };
  load("content/catalog.js");
  load("pages/ai/ai.js");
  const articleObjects = [];
  for (const match of source.matchAll(/<script\b[^>]*src="(content\/(?:api|faq|guides)\/[\w-]+\.js)(?:\?[^"]*)?"/g)) {
    const file = match[1];
    const script = read(file);
    const symbol = /^const (SITE_[A-Z_]+)\s*=/m.exec(script);
    if (!symbol) throw new Error(`Unknown article module: ${file}`);
    vm.runInContext(script, context, { filename: file });
    articleObjects.push({ binding: symbol[1], article: get(symbol[1]) });
  }
  const catalog = get("SITE_CATALOG");
  const entries = catalog.entries.map(({ id, section, group, title, summary, outline, related, aiOnly }) =>
    ({ id, section, group, title, summary, outline, related, ...(aiOnly ? {aiOnly: true} : {}) }));
  if (articleObjects.length !== entries.length) throw new Error("Article modules and catalog differ.");
  const ai = get("SITE_AI_PAGE");
  const link = (id, label, anchor, className = "") => {
    const page = id === "ai" ? ai : entries.find(entry => entry.id === id);
    if (!page) throw new Error(`Missing article: ${id}`);
    const route = id === "ai" ? "#/ai" : `#/${page.section}/${id}`;
    return `<a${className ? ` class="${escape(className)}"` : ""} href="${route}${anchor ? `?at=${encodeURIComponent(anchor)}` : ""}">${escape(label || page.title)}</a>`;
  };
  const document = get("SITE_DOCUMENT");
  const originalTools = document.tools;
  const i18n = get("SITE_I18N");
  const notes = new Map(exampleNotes.map(([key, zh, english]) => [i18n.text(key), choose(zh, english)]));
  const definitionLabel = i18n.text("公开定义");
  const promptLabel = i18n.text("说明");
  const textLabel = i18n.text("文本");
  const articles = {};
  for (const { binding, article } of articleObjects) {
    const approvedText = new Set();
    document.tools = (escapeValue) => {
      const original = originalTools(escapeValue);
      const textBlock = (label, format, value) => {
        approvedText.add(escape(value));
        return original.code(label, format, value);
      };
      return { code(label, format, value) {
        if (format === definitionLabel) return definitionSummary(label, value, en);
        if (article.id === "ai-start" && format === promptLabel) return textBlock(label, format, value);
        if ((article.id === "faq-open" && format === textLabel) ||
            (["first-addon", "lifecycle"].includes(article.id) && format === "text"))
          return textBlock(label, format, value);
        if (["shell", "sh"].includes(format)) {
          const localCommands = /^(?:python3? (?:-m nexus_web\.runtime_downloader|copy_framework\.py|check_page\.py) |blender --factory-startup --offline-mode )/;
          if (!value.trim().split("\n").every(line => localCommands.test(line)) || /https?:|[|;&`$<>]/.test(value))
            throw new Error(`Unreviewed public command in ${article.id}`);
          return textBlock(label, format, value);
        }
        const key = label === i18n.text("公开调用形式") ? value.match(/webui\.([a-z]+\.[a-z]+)/)?.[1] : label;
        const instruction = notes.get(key);
        if (!instruction) throw new Error(`Missing reading instructions: ${article.id} / ${label}`);
        const calls = [...new Set([...String(value).matchAll(/\b((?:webui|plugin|web|window)\.[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\s*\(/g)].map(match => match[1]))];
        return `<p class="example-purpose"><strong>${choose("示例操作", "Example")} · ${escape(label)}</strong><br>${escape(instruction)}${
          calls.length ? `<br>${choose("使用的接口", "Interfaces used")} · <code>${calls.map(escape).join("</code>, <code>")}</code>` : ""
        }</p>`;
      }};
    };
    let html = publicInstructions(publicLinks(article.render({ escape, link }), language), language);
    if (article.id === "first-addon") {
      html = html.replace(/<h2 id="complete-source">[\s\S]*?<\/section>/,
        `<h2 id="complete-source">${choose("完整模板的获取方式", "Getting the complete template")}</h2><p>${escape(product.releaseNotice)}</p></section>`)
        .replace("页面末尾列出模板文件，方便边读边对照。", "")
        .replace("The template files are listed at the end for reference.", "")
        .replace("下面的讲解片段保留原模板动作名，便于与末尾完整源码对照。", "")
        .replace("These explanatory snippets retain original action names for comparison with complete source below.", "");
    }
    if (article.id === "runtime") {
      html = html.replace(/<p>\s*(?:运行组件由插件从公司下载服务获取|The add-on downloads runtime components from the company service)[\s\S]*?<\/p>/i,
        `<p>${choose("在 Blender 的安装卡片中选择“下载并安装”。离线安装时，选择“本地安装包…”并打开对应平台的 ZIP 文件。", "Choose Download & Install in Blender’s installation card. To install offline, choose Local Package… and open the ZIP for your platform.")}</p>`);
    }
    if (article.id === "api-types" || article.id === "api-page-types") {
      html = html.replace(/(<h2 id="(?:definitions|index)">)[^<]+(<\/h2>)/, `$1${choose("接口与成员索引", "Interface and member index")}$2`);
    }
    if (articles[article.id] || !entries.some(entry => entry.id === article.id)) throw new Error(`Invalid article id: ${article.id}`);
    checkReadingMarkup(html, approvedText);
    articles[article.id] = { binding, body: html, legacyChapters: article.legacyChapters || [] };
  }
  const aiBody = publicLinks(ai.render({ escape, link }), language);
  checkReadingMarkup(aiBody, new Set([
    workflows.install, workflows.recognize, workflows.first, ...workflows.cases.map(item => workflows.casePrompt(item)),
  ].map(escape)));
  const result = { version, sections: catalog.sections, entries, articles,
    product: { blenderMinimum: product.blenderMinimum, platforms: product.platforms, unsupported: product.unsupported, supportNotice: product.supportNotice },
    ai: { title: ai.title, summary: ai.summary, aiOnly: true, body: aiBody } };
  const serialized = JSON.stringify(result);
  if (/unpublished\.invalid|github\.com\/AIGODLIKE\/NexusUIWeb|oss-cn-|website-source\.tar|BEGIN (?:RSA |OPENSSH )?PRIVATE KEY/i.test(serialized))
    throw new Error("Unpublished source or download reference in public reading copy.");
  return result;
}

export function buildPublicReading(websiteRoot) {
  return { zh: publicCopy("zh", websiteRoot), en: publicCopy("en", websiteRoot) };
}
