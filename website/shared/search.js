"use strict";

const SITE_SEARCH = {
  // A small vocabulary bridges common symptoms and the documentation wording.
  synonyms: [
    [SITE_I18N.text("我不会写代码"), SITE_I18N.text("不会写代码"), SITE_I18N.text("不懂代码"), SITE_I18N.text("零基础")],
    [SITE_I18N.text("安装失败"), SITE_I18N.text("装不上"), SITE_I18N.text("安装不了"), SITE_I18N.text("下载或安装失败")],
    [SITE_I18N.text("窗口打不开"), SITE_I18N.text("窗口没有出现"), SITE_I18N.text("没有窗口"), SITE_I18N.text("没有打开窗口")],
    [SITE_I18N.text("怎么求助"), SITE_I18N.text("联系作者"), SITE_I18N.text("问题反馈"), SITE_I18N.text("排障信息")],
    [SITE_I18N.text("白屏"), SITE_I18N.text("空白")],
    [SITE_I18N.text("打不开"), SITE_I18N.text("无法打开"), SITE_I18N.text("没有打开")],
    [SITE_I18N.text("拖拽"), SITE_I18N.text("拖动")],
    [SITE_I18N.text("报错"), SITE_I18N.text("错误")],
    [SITE_I18N.text("侧栏"), SITE_I18N.text("侧边栏"), SITE_I18N.text("n面板"), SITE_I18N.text("n 面板")],
  ].map((group) => group.map((term) => term.toLocaleLowerCase())),
  termsFor(value) {
    const normalized = value.toLocaleLowerCase().trim();
    const phrase = this.synonyms.find((group) => group.includes(normalized));
    if (phrase) return [phrase];
    return normalized
      .replace(/\bn\s+面板/g, SITE_I18N.text("n面板"))
      .split(/\s+/)
      .filter(Boolean)
      .map(
        (word) => this.synonyms.find((group) => group.includes(word)) || [word],
      );
  },
  create({ entries, sections, render, url, escape }) {
    let documents;
    const normalize = (text) => text.toLocaleLowerCase();
    const plain = (node) => node.textContent.replace(/\s+/g, " ").trim();
    function locate(text, word, start = 0) {
      if (word !== "ai") return text.indexOf(word, start);
      const abbreviation = /\bai\b/g;
      abbreviation.lastIndex = start;
      return abbreviation.exec(text)?.index ?? -1;
    }
    const highlight = (text, terms) => {
      const lower = normalize(text),
        ranges = [];
      for (const term of terms.flat()) {
        let start = locate(lower, term);
        while (start !== -1) {
          ranges.push([start, start + term.length]);
          start = locate(lower, term, start + term.length);
        }
      }
      ranges.sort((a, b) => a[0] - b[0]);
      let result = "",
        cursor = 0;
      for (const [start, end] of ranges) {
        if (start < cursor) continue;
        result +=
          escape(text.slice(cursor, start)) +
          `<mark>${escape(text.slice(start, end))}</mark>`;
        cursor = end;
      }
      return result + escape(text.slice(cursor));
    };
    function build() {
      return entries.map((page) => {
        const chunks = [];
        const root = document.createElement("div");
        root.innerHTML = render(page).replace(
          /<\/(h[1-6]|p|li|td|th|pre|summary)>/g,
          "</$1> ",
        );
        root
          .querySelectorAll("button, .code-language, [aria-hidden]")
          .forEach((node) => node.remove());
        root.querySelectorAll(".article-section").forEach((section) => {
          const heading = section.querySelector("h2");
          section.querySelectorAll(".source-file").forEach((file) => {
            chunks.push({
              id: file.id,
              title: (file.querySelector("figcaption > span") || file.querySelector(":scope > summary")).textContent,
              text: plain(file),
            });
            file.remove();
          });
          chunks.push({
            id: heading.id,
            title: heading.textContent,
            text: plain(section),
          });
          section.remove();
        });
        root
          .querySelectorAll(".pager, .article-directory, .article-meta")
          .forEach((node) => node.remove());
        chunks.push({
          id: "article-title",
          title: SITE_I18N.text("页面介绍"),
          text: plain(root),
        });
        return {
          page,
          chunks,
          text: normalize(
            [page.title, page.summary, ...chunks.map((c) => c.text)].join(" "),
          ),
        };
      });
    }
    return (value) => {
      const terms = this.termsFor(value);
      if (!terms.length) return { count: 0, html: "" };
      documents ||= build();
      const contains = (text, group) =>
        group.some((word) => locate(normalize(text), word) >= 0);
      const hits = documents
        .filter((doc) => terms.every((group) => contains(doc.text, group)))
        .map(({ page, chunks }) => {
          const chunk = chunks
            .map((chunk) => ({
              ...chunk,
              score:
                terms.filter((group) => contains(chunk.text, group)).length +
                terms.filter((group) => contains(chunk.title, group)).length,
            }))
            .sort((a, b) => b.score - a.score)[0];
          const text = chunk.score ? chunk.text : page.summary;
          const positions = terms
            .flat()
            .map((word) => locate(normalize(text), word))
            .filter((n) => n >= 0);
          const start = Math.max(
            0,
            (positions.length ? Math.min(...positions) : 0) - 24,
          );
          const snippet =
            (start ? "…" : "") +
            text.slice(start, start + 105) +
            (text.length > start + 105 ? "…" : "");
          const score =
            terms.filter((group) => contains(page.title, group)).length * 8 +
            chunk.score;
          return { page, chunk, snippet, score };
        })
        .sort((a, b) => b.score - a.score);
      return {
        count: hits.length,
        html: hits
          .map(
            ({ page, chunk, snippet }) =>
              SITE_I18N.template`<a class="search-result" href="${url(page)}?at=${chunk.id}&amp;find=${encodeURIComponent(value)}"><strong>${highlight(page.title, terms)}</strong><span>${escape(sections.find((s) => s.id === page.section).title)} · 正文</span><span>${highlight(chunk.title, terms)}</span><p>${highlight(snippet, terms)}</p></a>`,
          )
          .join(""),
      };
    };
  },
};
