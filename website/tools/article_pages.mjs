import fs from "node:fs";
import path from "node:path";

export const escape = (value) =>
  String(value).replace(
    /[&<>"']/g,
    (char) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        char
      ],
  );

// Keep the shell readable in English without JavaScript. Source labels let the
// browser restore Chinese without maintaining a second layout.
function localizeShell(source, translate) {
  const [head, body] = source.split("<body>");
  const localizedHead = head
    .replace(
      /<title>([^<]*)<\/title>/g,
      (_, value) => `<title>${escape(translate(value))}</title>`,
    )
    .replace(
      /(<meta\b[^>]*content=")([^"]*)(")/g,
      (_, before, value, after) => before + escape(translate(value)) + after,
    );
  const localizedBody = body
    .replace(
      /(aria-label|title|placeholder|alt)="([^"]*)"/g,
      (original, name, value) =>
        /[\p{Script=Han}]/u.test(value)
          ? `${name}="${escape(translate(value))}" data-site-zh-${name}="${escape(value)}"`
          : original,
    )
    .replace(
      /<([a-z][a-z0-9-]*)(\s[^<>]*?)?>([^<>]*[\p{Script=Han}][^<>]*)<\/\1\s*>/gu,
      (original, tag, attributes = "", value) => {
        if (/\stranslate="no"/.test(attributes)) return original;
        return `<${tag}${attributes} data-site-zh="${escape(value)}">${escape(translate(value))}</${tag}>`;
      },
    );
  return `${localizedHead}<body>${localizedBody}`;
}

// Native fragment links must resolve against the actual document, including its query.
// The interactive shell uses its site root after initialization.
function optionalReader(html, body, address, base) {
  const siteDirectory = path.posix.dirname(base);
  const targets = [...body.matchAll(/<(?:section|h[1-6]|pre|details)\b[^>]*\bid="([\w-]+)"/g)].map((match) => match[1]);
  const jumpRules = targets.map((id) => `.optional-guide:has(#${id}:target) > a[href="#${id}"]`).join(",\n");
  const jumps = targets.map((id) => `<a hidden href="#${id}">Jump to the shared section ↓</a>`).join("");
  const reading = body
    .replace(/href="#\/(?:guide|api|faq|map)"/g, 'href="articles/index.html"')
    .replace(/<a\b[^>]*href="(?:index\.html\?lang=en)?#\/home\?at=experience"[^>]*>([^<]+)<\/a>/g, "$1 (requires JavaScript)")
    .replace(/href="index\.html\?lang=en#\/home">[^<]+</g, 'href="articles/index.html">Article index<');
  const fallback = `<noscript><a class="reader-index" href="articles/index.html">Nexus UI Web · Article index</a><input id="show-optional-guide" type="checkbox" autocomplete="off"> <label for="show-optional-guide">Show AI content</label><div class="optional-guide" hidden>${jumps}${reading}</div></noscript>`;
  return html.replace(`<base href="${base}" />`, `<base data-site-entry="${base}" />\n    <noscript><style>${jumpRules} { display: inline-block !important; }</style></noscript>`)
    .replace('property="og:image" content="assets/share.jpg"', `property="og:image" content="${path.posix.join(siteDirectory, "assets/share.jpg")}"`)
    .replace('<main id="main" tabindex="-1"></main>', () => `<main id="main" tabindex="-1">${fallback}</main>`)
    .replace(/(<(?:a|link|script|img)\b[^<>]*?\s(?:href|src)=")([^"]+)"/gi, (whole, before, value) => {
      if (value.startsWith(`${address}#`)) return before + value.slice(address.length) + '"';
      if (/^(?:#|\/|[a-z][\w+.-]*:)/i.test(value)) return whole;
      return before + path.posix.join(siteDirectory, value) + '"';
    });
}

export function writeArticlePages(root, sourceShell, data, translate) {
  const shell = localizeShell(sourceShell, translate);
  fs.writeFileSync(path.join(root, "index.html"), shell.replace(/[ \t]+$/gm, ""));
  const output = path.join(root, "articles");
  fs.mkdirSync(output, { recursive: true });
  const filename = (page) => `${page.section}-${page.id}.html`;
  const link = (id, text, anchor, className = "") => {
    const page = id === "ai" ? data.ai : data.catalog.entries.find((item) => item.id === id);
    if (!page) throw new Error(`Unknown article: ${id}`);
    const file = id === "ai" ? "ai.html" : `articles/${filename(page)}`;
    return `<a${className ? ` class="${escape(className)}"` : ""} href="${file}${anchor ? `#${encodeURIComponent(anchor)}` : ""}">${escape(text || page.title)}</a>`;
  };
  function renderPage(page, body, base, route, kind, address, chineseTitle) {
    const chapterBody = body
      .replace(/href="#\/(guide|api|faq|map)"/g, (_, section) =>
        `href="articles/index.html${section === "map" ? "" : "#" + section}"`)
      .replace(/href="#\/([^/"?]+)\/([^/"?]+)(?:\?at=([^"&]+))?"/g,
        (original, section, id, chapter) => {
          const target = data.catalog.entries.find((item) => item.id === id && item.section === section);
          return target ? `href="articles/${filename(target)}${chapter ? `#${chapter}` : ""}"` : original;
        })
      .replace(/<h2\b([^>]*\bid="([^"]+)"[^>]*)>([^<]*)<\/h2>/g,
        (_, attributes, id, title) => `<h2${attributes} aria-label="${title}">${title}<a class="chapter-link" href="${address}#${encodeURIComponent(id)}" aria-label="${title} section link">#</a></h2>`);
    // A shared URL keeps its destination without revealing the optional guide on first paint.
    const { title, summary } = page.aiOnly
      ? { title: "Optional guide", summary: "Choose whether to open this guide." }
      : page;
    const zh = page.aiOnly ? "可选指南" : chineseTitle;
    if (!zh) throw new Error(`Missing Chinese share title for ${address}`);
    const shareTitle = zh === title ? title : `${zh} · ${title}`;
    const html = shell
      .replace("<head>", `<head>\n    <base href="${base}" />`)
      .replace(
        /<title>.*?<\/title>/,
        `<title>${escape(title)} · Nexus UI Web</title>`,
      )
      .replace(
        /(<meta\s+name="description"\s+content=")[^"]*/,
        `$1${escape(summary)}`,
      )
      .replace(
        /(<meta\s+property="og:title"\s+content=")[^"]*/,
        (_, prefix) => prefix + escape(shareTitle) + " · Nexus UI Web",
      )
      .replace(
        /(<meta\s+property="og:description"\s+content=")[^"]*/,
        `$1${escape(summary)}`,
      )
      .replace('content="website"', `content="${kind === "article" ? "article" : "website"}"`)
      .replace(
        "<body>",
        `<body data-route="${route}" data-page="${kind}">`,
      )
      .replace(
        '<main id="main" tabindex="-1"></main>',
        () => `<main id="main" tabindex="-1">${page.aiOnly ? "" : chapterBody}</main>`,
      )
      .replace('class="skip" href="#main"', `class="skip" href="${address}#main"`);
    return page.aiOnly ? optionalReader(html, chapterBody, address, base) : html;
  }
  for (const page of data.catalog.entries) {
    const article = data.articles.find((item) => item.id === page.id);
    const body = data.document.render({
      page,
      definition: data.catalog.sections.find((s) => s.id === page.section),
      version: data.version,
      body: article.render({ escape, link }),
      status:
        page.section === "api"
          ? translate("接口参考")
          : page.section === "faq"
            ? translate("排障说明")
            : translate("使用指南"),
      link,
      escape,
    });
    const chineseTitle = data.chineseTitles.get(page.id);
    const html = renderPage(page, body, "../index.html", `/${page.section}/${page.id}`, "article", `articles/${filename(page)}`, chineseTitle);
    fs.writeFileSync(
      path.join(output, filename(page)),
      html.replace(/[ \t]+$/gm, ""),
    );
  }
  fs.writeFileSync(
    path.join(root, "ai.html"),
    renderPage(data.ai, data.ai.render({ escape, link }), "index.html", "/ai", "home", "ai.html")
      .replace('id="site-sidebar"', 'id="site-sidebar" hidden')
      .replace('id="home-header" hidden', 'id="home-header"')
      .replace(/[ \t]+$/gm, ""),
  );

  const indexPage = {title: "Article index", summary: "Browse guides, API references, and troubleshooting by topic."};
  const openingAnswer = ({ openingQuestion }) => openingQuestion
    ? `<h3 id="${openingQuestion.id}">${escape(openingQuestion.title)}</h3>${openingQuestion.paragraphs.map((paragraph) => `<p>${escape(paragraph)}</p>`).join("")}`
    : "";
  const directory = `<div class="wrap"><h1>${indexPage.title}</h1>${data.catalog.sections.map((section) =>
    `<section id="${section.id}"><h2>${escape(section.title)}</h2>${openingAnswer(section)}<ul>${data.catalog.entries.filter((page) => page.section === section.id && !page.aiOnly).map((page) => `<li>${link(page.id)}</li>`).join("")}</ul></section>`
  ).join("")}</div>`;
  fs.writeFileSync(
    path.join(output, "index.html"),
    renderPage(indexPage, directory, "../index.html", "/map", "index", "articles/index.html", "文章索引")
      .replace(/[ \t]+$/gm, ""),
  );
}
