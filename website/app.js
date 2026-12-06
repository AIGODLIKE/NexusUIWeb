"use strict";

SITE_I18N.initialize();
document.documentElement.classList.add("site-interactive");

(() => {
  const { entries, sections } = SITE_CATALOG;
  const visibleEntries = entries.filter((page) => !page.aiOnly);
  const { version } = SITE_STARTER_SOURCES;
  const complete = new Map(
    [
      SITE_API_ERRORS,
      SITE_API_TYPES,
      SITE_API_INSTALL,
      SITE_API_PAGE_FILES,
      SITE_API_PAGE_MARKERS,
      SITE_API_ADAPTERS,
      SITE_API_PAGE_TYPES,
      SITE_API_ENTRY,
      SITE_API_WINDOWS,
      SITE_API_ACTIONS,
      SITE_API_STATE,
      SITE_API_EVENTS,
      SITE_API_RESOURCES,
      SITE_API_PAGE_CORE,
      SITE_API_PAGE_TRANSFORM,
      SITE_FAQ_OPEN,
      SITE_FAQ_INVISIBLE,
      SITE_FAQ_BLANK,
      SITE_FAQ_INSTALL,
      SITE_FAQ_ACTION,
      SITE_FAQ_STATE,
      SITE_FAQ_DRAG,
      SITE_FAQ_HIT,
      SITE_FAQ_RESOURCE,
      SITE_FAQ_RESTART,
      SITE_GUIDE_ARCHITECTURE,
      SITE_GUIDE_SECURITY,
      SITE_GUIDE_LICENSE,
      SITE_OVERVIEW,
      SITE_REQUIREMENTS,
      SITE_OBTAIN,
      SITE_RUNTIME_GUIDE,
      SITE_FIRST_ADDON,
      SITE_GUIDE_AI_START,
      SITE_GUIDE_INTEGRATE,
      SITE_GUIDE_ENTRY_POINTS,
      SITE_GUIDE_LIFECYCLE,
      SITE_GUIDE_WINDOWS,
      SITE_GUIDE_TRANSPARENT,
      SITE_GUIDE_INPUT,
      SITE_GUIDE_TRANSFORM,
      SITE_GUIDE_ACTION_STATE,
      SITE_GUIDE_ACTIONS,
      SITE_GUIDE_STATE,
      SITE_GUIDE_EVENTS,
      SITE_GUIDE_RESOURCES,
      SITE_GUIDE_FILE_IMPORT,
      SITE_GUIDE_FILE_EXPORT,
      SITE_GUIDE_FRONTEND,
      SITE_GUIDE_PAGE_RESOURCES,
      SITE_GUIDE_PREVIEW,
      SITE_GUIDE_DEVELOP,
      SITE_GUIDE_COMPATIBILITY,
      SITE_GUIDE_PACKAGE,
    ].map((article) => [article.id, article]),
  );
  const pages = new Map(entries.map((page) => [page.id, page]));
  const main = document.getElementById("main");
  const navigation = document.getElementById("site-navigation");
  const escape = (value) =>
    String(value).replace(
      /[&<>"']/g,
      (char) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[char],
    );
  const url = (page) => `#/${page.section}/${page.id}`;
  const link = (id, text, anchor, className = "") => {
    const page = id === "ai" ? SITE_AI_PAGE : pages.get(id);
    const route = id === "ai" ? "#/ai" : url(page);
    const hash = route + (anchor ? `?at=${encodeURIComponent(anchor)}` : "");
    const target = page.aiOnly ? new URL(hash, location.href).href : hash;
    return `<a${className ? ` class="${escape(className)}"` : ""} href="${escape(target)}">${escape(text || page.title)}</a>`;
  };
  const card = (page, tag) =>
    SITE_I18N.template`<a class="card" href="${url(page)}">${tag ? `<span class="tag">${escape(tag)}</span>` : ""}<h3>${escape(page.title)}</h3><p>${escape(page.summary)}</p><span class="arrow">阅读全文 →</span></a>`;
  const sectionTitle = (title, description = "", more = "", id = "") =>
    `<div class="section-heading"><div><h2${id ? ` id="${escape(id)}"` : ""}>${title}</h2>${description ? `<p>${description}</p>` : ""}</div>${more}</div>`;
  const groupsFor = (section) => [
    ...new Set(
      visibleEntries
        .filter((page) => page.section === section)
        .map((page) => page.group),
    ),
  ];
  const home = () => SITE_HOME.render({ link, escape });
  let disposeHome = null;
  const aiSwitch = document.getElementById("ai-content-switch");
  const aiSessionKey = "nexus-site-ai-enabled";
  let aiEnabled = false;
  let awaitingAI = false;
  function readAIChoice() {
    try {
      aiEnabled = sessionStorage.getItem(aiSessionKey) === "1";
    } catch (error) {
      if (error.name !== "SecurityError") throw error;
      aiEnabled = false;
    }
  }
  function setAIChoice(enabled) {
    aiEnabled = enabled;
    try {
      if (enabled) sessionStorage.setItem(aiSessionKey, "1");
      else sessionStorage.removeItem(aiSessionKey);
    } catch (error) {
      if (!["SecurityError", "QuotaExceededError"].includes(error.name)) throw error;
    }
  }
  readAIChoice();

  function index(section) {
    const definition = sections.find((item) => item.id === section);
    let content = SITE_I18N.template`<p class="eyebrow">按主题查找</p><h1>${definition.title}</h1><p class="lead">${definition.intro}</p>`;
    if (section === "guide") {
      content += SITE_I18N.template`<section class="section">${sectionTitle(SITE_I18N.text("从你的 Web 界面开始"), SITE_I18N.template`Blender ${escape(SITE_PRODUCT.blenderMinimum)} 起 · ${escape(SITE_PRODUCT.platforms)}。复用已有页面，或从模板创建第一个窗口，再连接需要的 Blender 功能。`, "", "getting-started")}<div class="grid">${["frontend", "first-addon", "integrate"].map((id, i) => card(pages.get(id), [SITE_I18N.text("迁入现有 Web 界面"), SITE_I18N.text("从模板开始"), SITE_I18N.text("接入已有插件")][i])).join("")}</div><p class="note">开始前先${link("obtain", SITE_I18N.text("核对所需材料"))}。只使用别人做好的插件？查看${link("requirements", SITE_I18N.text("成品使用条件"), "author-tools")}。</p></section>`;
    }
    if (section === "faq") {
      const { id, title, paragraphs } = definition.openingQuestion;
      content += `<section class="section"><h2 id="${id}">${escape(title)}</h2>${paragraphs.map((paragraph) => `<p>${escape(paragraph)}</p>`).join("")}</section>`;
      content += SITE_I18N.template`<p class="note">如果需要报告问题，可以先${link("faq-open", SITE_I18N.text("整理排障信息"))}。</p>`;
    }
    if (section === "api")
      content += SITE_I18N.template`<div class="grid">${["api-entry", "api-windows", "api-actions", "api-state", "api-events", "api-resources", "api-page-core", "api-page-transform"].map((id) => card(pages.get(id), SITE_I18N.text("接口参考"))).join("")}</div>`;
    for (const [groupIndex, group] of groupsFor(section).entries())
      content += `<section class="section">${sectionTitle(escape(group), "", "", `chapter-${groupIndex + 1}`)}<ul class="topic-list">${visibleEntries
        .filter((page) => page.section === section && page.group === group)
        .map(
          (page) =>
            `<li><a href="${url(page)}"><strong>${escape(page.title)}</strong><span>${escape(page.summary)}</span><b aria-hidden="true">↗</b></a></li>`,
        )
        .join("")}</ul></section>`;
    return `<div class="wrap">${content}</div>`;
  }

  function detail(page) {
    const definition = sections.find((item) => item.id === page.section);
    const siblings = visibleEntries.filter((item) => item.section === page.section);
    const position = siblings.indexOf(page);
    const previous = siblings[position - 1];
    const next = position >= 0 ? siblings[position + 1] : undefined;
    return SITE_DOCUMENT.render({
      page,
      definition,
      version,
      escape,
      link,
      previous,
      next,
      status:
        page.section === "api"
          ? SITE_I18N.text("接口参考")
          : page.section === "faq"
            ? SITE_I18N.text("排障说明")
            : SITE_I18N.text("使用指南"),
      body: complete.get(page.id).render({ escape, link }),
    });
  }

  function openingQuestionLink(section) {
    const question = section.openingQuestion;
    return question ? `<a href="#/${section.id}?at=${question.id}">${escape(question.title)}</a>` : "";
  }

  function sitemap() {
    return SITE_I18N.template`<div class="wrap"><h1>手册目录</h1><p class="lead">按主题浏览使用指南、接口参考和常见问题。</p><div class="buttons"><a class="button" href="#/home">返回首页</a></div>${sections
      .map(
        (section) =>
          `<section class="section">${sectionTitle(section.title, section.intro, SITE_I18N.template`<a href="#/${section.id}">进入栏目 →</a>`)}${openingQuestionLink(section)}<div class="grid">${groupsFor(
            section.id,
          )
            .map(
              (group) =>
                `<div class="map-group"><h3>${escape(group)}</h3>${visibleEntries
                  .filter(
                    (page) =>
                      page.section === section.id && page.group === group,
                  )
                  .map((page) => link(page.id))
                  .join("")}</div>`,
            )
            .join("")}</div></section>`,
      )
      .join("")}</div>`;
  }

  const tree = document.getElementById("topic-tree");
  const sidebarScroll = document.getElementById("sidebar-scroll");
  const query = document.getElementById("directory-query");
  const toc = document.getElementById("page-toc");
  const groupState = new Map();
  const scrollState = new Map();
  let treeSection = "";
  let lastRoute = "";
  let chapterNodes = [];
  let searchActive = false;
  let browseScroll = 0;

  function updateSidebar(section, page) {
    const nextSection = sections.some((item) => item.id === section)
      ? section
      : "guide";
    if (treeSection !== nextSection) {
      if (treeSection)
        scrollState.set(treeSection, searchActive ? browseScroll : sidebarScroll.scrollTop);
      treeSection = nextSection;
      const definition = sections.find((item) => item.id === nextSection);
      tree.innerHTML = `<div class="tree-label">${definition.title}</div>${openingQuestionLink(definition)}${groupsFor(
        nextSection,
      )
        .map((group, index) => {
          const key = `${nextSection}:${group}`;
          const open = groupState.has(key) ? groupState.get(key) : index < 2;
          return `<details data-group="${escape(key)}" ${open ? "open" : ""}><summary>${escape(group)}</summary><div class="tree-children">${visibleEntries
            .filter(
              (item) => item.section === nextSection && item.group === group,
            )
            .map(
              (item) =>
                `<a href="${url(item)}" data-page="${item.id}">${escape(item.title)}</a>`,
            )
            .join("")}</div></details>`;
        })
        .join("")}`;
      tree
        .querySelectorAll("details")
        .forEach((detail) =>
          detail.addEventListener("toggle", () =>
            groupState.set(detail.dataset.group, detail.open),
          ),
        );
      if (searchActive) browseScroll = scrollState.get(nextSection) || 0;
      else sidebarScroll.scrollTop = scrollState.get(nextSection) || 0;
    }
    navigation.innerHTML = [
      { id: "home", title: SITE_I18N.text("项目首页") },
      { id: "guide/frontend", title: SITE_I18N.text("迁入 Web 界面") },
      ...sections,
    ]
      .map(
        (item) =>
          `<a href="#/${item.id}" ${item.id === (page?.id === "frontend" ? "guide/frontend" : section) ? 'aria-current="page"' : ""}><span>${item.title}</span><span class="nav-mark" aria-hidden="true">${item.id === (page?.id === "frontend" ? "guide/frontend" : section) ? "•" : ""}</span></a>`,
      )
      .join("");
    tree.querySelectorAll("a[data-page]").forEach((anchor) => {
      const active = anchor.dataset.page === page?.id;
      if (active) {
        anchor.setAttribute("aria-current", "page");
        anchor.closest("details").open = true;
      } else anchor.removeAttribute("aria-current");
    });
    const active = tree.querySelector('a[aria-current="page"]');
    if (active && !searchActive) {
      const bounds = sidebarScroll.getBoundingClientRect();
      const item = active.getBoundingClientRect();
      if (item.bottom > bounds.bottom || item.top < bounds.top)
        sidebarScroll.scrollTop += item.top - bounds.top - bounds.height / 2;
    }
  }

  const search = SITE_SEARCH.create({
    entries: visibleEntries,
    sections,
    render: detail,
    url,
    escape,
  });
  function updateSearch() {
    const value = query.value.trim();
    const results = document.getElementById("search-results");
    const browse = document.getElementById("browse-tree");
    const wasSearching = searchActive;
    if (value && !wasSearching) browseScroll = sidebarScroll.scrollTop;
    searchActive = Boolean(value);
    results.hidden = !value;
    browse.hidden = Boolean(value);
    if (!value) {
      results.innerHTML = "";
      document.getElementById("search-status").textContent = "";
      if (wasSearching) sidebarScroll.scrollTop = browseScroll;
      return;
    }
    const matches = search(value);
    document.getElementById("search-status").textContent =
      SITE_I18N.template`找到 ${matches.count} 个主题`;
    results.innerHTML = SITE_I18N.template`<p class="search-count">${matches.count} 个相关主题 · 正文与目录</p>${matches.count ? matches.html : SITE_I18N.text('<p class="search-empty">没有找到相关内容。可以从<a href="#/guide/frontend">Web 界面迁移指南</a>开始，或检查<a href="#/faq/faq-install">安装失败</a>、<a href="#/faq/faq-open">窗口打不开</a>；也可<a href="#/map">浏览全部目录</a>。</p>')}`;
    sidebarScroll.scrollTop = 0;
  }

  function updateToc(route) {
    const landing = route === "/home" || route === "/ai";
    const chapterAddress = (chapter) => {
      const address = new URL(location.href);
      address.hash = document.body.dataset.route === route
        ? encodeURIComponent(chapter)
        : `${route}?at=${encodeURIComponent(chapter)}`;
      return address.href;
    };
    chapterNodes = [...main.querySelectorAll("h2")];
    toc.innerHTML = SITE_I18N.template`<p>本页目录</p><nav aria-label="章节跳转">${chapterNodes
      .map((heading, index) => {
        heading.id ||= `chapter-${index + 1}`;
        const title = heading.textContent;
        heading.setAttribute("aria-label", title);
        const anchor = document.createElement("a");
        anchor.className = "chapter-link";
        anchor.href = chapterAddress(heading.id);
        anchor.setAttribute("aria-label", SITE_I18N.template`${title}的章节链接`);
        anchor.textContent = "#";
        if (!landing) heading.append(anchor);
        return `<a href="${escape(chapterAddress(heading.id))}">${escape(title)}</a>`;
      })
      .join("")}</nav>`;
    toc.hidden = chapterNodes.length < 2 || landing;
    document.body.classList.toggle("has-toc", !toc.hidden);
    highlightChapter();
  }

  function highlightChapter() {
    const current =
      chapterNodes
        .filter((heading) => heading.getBoundingClientRect().top <= 130)
        .at(-1) || chapterNodes[0];
    toc.querySelectorAll("a").forEach((anchor) => {
      if (current && (anchor.hash === `#${encodeURIComponent(current.id)}` || anchor.hash.endsWith(`at=${current.id}`)))
        anchor.setAttribute("aria-current", "location");
      else anchor.removeAttribute("aria-current");
    });
  }

  function setMenu(open, restoreFocus = false) {
    document.body.classList.toggle("menu-open", open);
    document.getElementById("page-shell").inert = open;
    document.querySelector(".skip").inert = open;
    document.getElementById("menu-backdrop").hidden = !open;
    document
      .getElementById("open-menu")
      .setAttribute("aria-expanded", String(open));
    if (open) document.getElementById("close-menu").focus();
    else if (restoreFocus) document.getElementById("open-menu").focus();
  }

  function render() {
    const fragment = location.hash.slice(1);
    const documentRoute = document.body.dataset.route;
    const nativeChapter = fragment && !fragment.startsWith("/");
    const explicit = nativeChapter
      ? `${documentRoute || "/home"}?at=${fragment}`
      : fragment || documentRoute;
    const raw = explicit || "/home";
    if (!explicit) history.replaceState(null, "", `#${raw}`);
    const [rawPath, parameters = ""] = raw.split("?");
    const requested = rawPath.split("/").filter(Boolean);
    const requestedPath = requested.length ? `/${requested.join("/")}` : "/home";
    const requestedPage = pages.get(requested[1]);
    const isAIArticle = requested.length === 2 && requestedPage?.section === requested[0] && requestedPage.aiOnly;
    awaitingAI = !aiEnabled && (requestedPath === "/ai" || isAIArticle);
    document.getElementById("shared-guide-note").hidden = !awaitingAI;
    if (requestedPath === "/home" && aiEnabled) setAIChoice(false);
    const path = awaitingAI ? "/home" : requestedPath;
    const route = awaitingAI ? ["home"] : requested;
    const [section = "home", id] = route;
    const page = id ? pages.get(id) : undefined;
    const validPage = page && page.section === section && route.length === 2;
    const validIndex = !id && sections.some((item) => item.id === section);
    const validHome = !id && section === "home";
    const validAI = !id && section === "ai";
    const validLanding = validHome || validAI;
    if (validLanding) {
      aiSwitch.setAttribute("aria-checked", String(validAI));
      aiSwitch.title = SITE_I18N.text(awaitingAI ? "打开分享的内容" : validAI ? "返回普通首页" : "查看 AI 导览");
    }
    const validMap = !id && section === "map";
    const title = validPage
      ? page.title
      : validIndex
        ? sections.find((item) => item.id === section).title
        : validAI
          ? SITE_AI_PAGE.title
        : validHome
          ? SITE_I18N.text("让所有 Web 成为 Blender 的小程序")
          : validMap
            ? SITE_I18N.text("全部目录")
            : SITE_I18N.text("没有找到这个页面");
    document.title = `${title} · Nexus UI Web`;
    const description = validPage
      ? page.summary
      : validAI
        ? SITE_AI_PAGE.summary
      : validIndex
        ? sections.find((item) => item.id === section).intro
        : SITE_I18N.text("Nexus UI Web 是面向 Blender 插件的 Web UI 框架。复用现有 HTML、CSS、JavaScript 与前端组件，把 Web 界面带入 Blender，按需连接场景操作、实时状态和文件工具。");
    document.querySelector('meta[name="description"]').content = description;
    document.querySelector('meta[property="og:title"]').content =
      document.title;
    document.querySelector('meta[property="og:description"]').content =
      description;
    if (lastRoute !== path) {
      disposeHome?.();
      disposeHome = null;
      setMenu(false);
      document.getElementById("copy-status").textContent = "";
      document.getElementById("site-sidebar").hidden = validLanding;
      document.getElementById("home-header").hidden = !validLanding;
      document.body.dataset.page = validLanding
        ? "home"
        : validPage
          ? "article"
          : "index";
      document.getElementById("review-section").textContent =
        sections.find((item) => item.id === section)?.title || SITE_I18N.text("中文文档");
      main.innerHTML = validPage
        ? detail(page)
        : validIndex
          ? index(section)
          : validAI
            ? SITE_AI_PAGE.render({ escape, link })
          : validHome
            ? home()
            : validMap
              ? sitemap()
              : SITE_I18N.text('<div class="wrap"><h1>没有找到这个页面</h1><p class="lead">这个目录地址不存在。可以从左侧目录继续浏览。</p><a class="button" href="#/home">返回首页</a></div>');
      if (validHome) disposeHome = SITE_HOME.mount(main);
      if (!validLanding) updateSidebar(section, validPage ? page : undefined);
      updateToc(path);
      if (lastRoute) {
        window.scrollTo(0, 0);
        main.focus({ preventScroll: true });
      }
      lastRoute = path;
    } else if (!parameters) {
      window.scrollTo(0, 0);
      main.focus({ preventScroll: true });
    }
    const params = new URLSearchParams(awaitingAI ? "" : parameters);
    const find = params.get("find");
    if (find) {
      const terms = SITE_SEARCH.termsFor(find);
      main.querySelectorAll("details:not(.source-file)").forEach((item) => {
        const text = item.textContent.toLocaleLowerCase();
        if (terms.some((group) => group.some((word) => text.includes(word))))
          item.open = true;
      });
    }
    const chapter = params.get("at");
    if (chapter) {
      const oldIndex = /^chapter-\d+$/.test(chapter)
        ? Number(chapter.slice(8)) - 1
        : -1;
      const legacy = complete.get(id)?.legacyChapters?.[oldIndex];
      const target =
        document.getElementById(legacy || chapter) || chapterNodes[oldIndex];
      if (target && main.contains(target)) {
        for (let details = target.closest("details"); details; details = details.parentElement.closest("details")) {
          details.open = true;
        }
        if (!target.hasAttribute("tabindex") && target.tabIndex < 0) target.tabIndex = -1;
        target.focus({ preventScroll: true });
        target.scrollIntoView({ block: "start" });
      }
    }
    if (params.has("search")) {
      if (matchMedia("(max-width: 680px)").matches) setMenu(true);
      query.focus();
    }
    highlightChapter();
  }

  query.addEventListener("input", updateSearch);
  const supportDialog = document.getElementById("support-dialog");
  const supportMessage = supportDialog.querySelector(".support-message");
  supportMessage.prepend(supportMessage.querySelector(`p:lang(${SITE_I18N.language})`));
  document.querySelectorAll(".support-trigger").forEach((button) => {
    button.addEventListener("click", () => supportDialog.showModal());
  });
  supportDialog.addEventListener("click", (event) => {
    if (event.target === supportDialog) supportDialog.close();
  });
  aiSwitch.addEventListener("click", () => {
    const enable = lastRoute !== "/ai";
    setAIChoice(enable);
    if (awaitingAI) render();
    else location.hash = enable ? "/ai" : "/home";
  });
  main.addEventListener("click", async (event) => {
    const pageLink = event.target.closest("button[data-copy-link]");
    if (pageLink) {
      const route = lastRoute;
      const [section, id] = route.split("/").filter(Boolean);
      const page = pages.get(id);
      const address =
        route === "/ai"
          ? new URL(`ai.html?lang=${SITE_I18N.language}`, document.baseURI).href
        : page?.section === section
          ? new URL(`articles/${section}-${id}.html?lang=${SITE_I18N.language}`, document.baseURI).href
          : location.href;
      try {
        await navigator.clipboard.writeText(address);
        if (pageLink.isConnected) {
          pageLink.textContent = SITE_I18N.text("链接已复制");
          document.getElementById("copy-status").textContent = SITE_I18N.text("页面链接已复制");
        }
      } catch {
        if (!pageLink.isConnected) return;
        let input = main.querySelector(".copy-link-fallback");
        if (!input) {
          input = document.createElement("input");
          input.className = "copy-link-fallback";
          input.readOnly = true;
          input.setAttribute("aria-label", SITE_I18N.text("页面链接，请手动复制"));
          pageLink.after(input);
        }
        input.value = address;
        input.focus();
        input.select();
        document.getElementById("copy-status").textContent =
          SITE_I18N.text("自动复制不可用，已选中页面链接，请手动复制。");
      }
      return;
    }
    const button = event.target.closest("button[data-copy]");
    if (!button) return;
    const code = document.getElementById(button.dataset.copy);
    try {
      await navigator.clipboard.writeText(code.textContent);
    } catch {
      if (!code.isConnected) return;
      const details = code.closest("details");
      if (details) details.open = true;
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      button.textContent = SITE_I18N.text("已选中");
      document.getElementById("copy-status").textContent =
        SITE_I18N.text("浏览器未允许自动复制，已选中内容，请手动复制。");
      return;
    }
    if (!button.isConnected) return;
    button.textContent = SITE_I18N.text("已复制");
    document.getElementById("copy-status").textContent =
      SITE_I18N.text("内容已复制，请粘贴到目标位置");
  });
  document
    .getElementById("search-results")
    .addEventListener("click", (event) => {
      if (event.target.closest("a")) {
        query.value = "";
        updateSearch();
      }
    });
  document.getElementById("site-sidebar").addEventListener("click", (event) => {
    if (event.target.closest("a")) {
      setMenu(false);
      main.focus({ preventScroll: true });
    }
  });
  document
    .getElementById("open-menu")
    .addEventListener("click", () =>
      setMenu(!document.body.classList.contains("menu-open")),
    );
  document
    .getElementById("close-menu")
    .addEventListener("click", () => setMenu(false, true));
  document
    .getElementById("menu-backdrop")
    .addEventListener("click", () => setMenu(false, true));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (document.body.classList.contains("menu-open")) setMenu(false, true);
      else if (document.activeElement === query) {
        query.value = "";
        updateSearch();
      }
    }
  });
  window
    .matchMedia("(max-width: 680px)")
    .addEventListener("change", () => setMenu(false));
  document.querySelector(".skip").addEventListener("click", (event) => {
    event.preventDefault();
    main.focus();
    main.scrollIntoView();
  });
  window.addEventListener("scroll", highlightChapter, { passive: true });
  window.addEventListener("hashchange", () => {
    if (supportDialog.open) supportDialog.close();
    render();
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) {
      readAIChoice();
      render();
    }
  });
  // The exported shell carries no external links, so the header's repository
  // entry is added here; it is the same address the home page download uses.
  (() => {
    const nav = document.querySelector("#home-header nav");
    if (!nav || nav.querySelector(".home-github")) return;
    const link = document.createElement("a");
    link.className = "home-github";
    link.href = SITE_PRODUCT.sourceUrl;
    link.target = "_blank";
    link.rel = "noopener";
    link.append("GitHub ");
    const mark = document.createElement("span");
    mark.setAttribute("aria-hidden", "true");
    mark.textContent = "↗";
    link.append(mark);
    nav.append(link);
  })();
  render();
})();
