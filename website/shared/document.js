"use strict";

const SITE_DOCUMENT = {
  tools(escape) {
    const highlight = (code, language) => {
      if (!["python", "javascript", "json"].includes(language))
        return escape(code);
      const tokens =
        /("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|#[^\n]*|\/\/[^\n]*|\b(?:from|import|const|let|await|async|try|catch|return|if|else|True|False|None|true|false|null)\b|\b\d+\b)/g;
      let result = "",
        position = 0;
      for (const match of code.matchAll(tokens)) {
        result += escape(code.slice(position, match.index));
        const token = match[0];
        const kind = /^['"]/.test(token)
          ? "string"
          : /^(#|\/\/)/.test(token)
            ? "comment"
            : /^\d/.test(token)
              ? "number"
              : "keyword";
        result += `<span class="syntax-${kind}">${escape(token)}</span>`;
        position = match.index + token.length;
      }
      return result + escape(code.slice(position));
    };
    let block = 0;
    const code = (label, language, value) => {
      const id = `sample-code-${++block}`;
      return SITE_I18N.template`<figure class="code-block${language === SITE_I18N.text("说明") ? " instruction-block" : ""}"><figcaption><span>${escape(label)}</span><div><span class="code-language">${language === "text" ? SITE_I18N.text("纯文本") : escape(language)}</span><button type="button" data-copy="${id}" aria-label="复制${escape(label)}">复制</button></div></figcaption><pre tabindex="0" aria-label="${escape(label)}"><code id="${id}">${highlight(value, language)}</code></pre></figure>`;
    };
    return { code };
  },
  render({
    page,
    definition,
    version,
    body,
    status,
    previous,
    next,
    link,
    escape,
  }) {
    return SITE_I18N.template`<div class="wrap doc-layout reading-sample"><article>
      <div class="crumb"><a href="#/${page.section}">${escape(definition.title)}</a><span>/</span>${escape(page.group)}</div>
      <div class="article-meta"><span class="sample-badge">${escape(status)}</span><span>适用于 ${escape(version)}</span><a href="#/guide/compatibility?at=docs">版本说明</a><button class="copy-page" data-copy-link>复制页面链接</button></div>
      <h1 id="article-title">${escape(page.title)}</h1><p class="article-lead">${escape(page.summary)}</p>
      ${body}
      <div class="pager">${previous ? link(previous.id, `← ${previous.title}`) : SITE_I18N.template`<a href="#/${page.section}">← 返回全部主题</a>`}${next ? link(next.id, `${next.title} →`) : SITE_I18N.text('<a href="#/map">查看全部目录 →</a>')}</div>
      <p class="article-directory"><a href="#/${page.section}">${SITE_I18N.text("返回栏目：")}${escape(definition.title)}</a> · <a href="#/map">全部目录</a></p>
    </article></div>`;
  },
};
