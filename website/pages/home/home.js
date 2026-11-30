"use strict";

const SITE_HOME = {
  render({ version, link, escape }) {
    return /* HTML */ SITE_I18N.template`<div class="home-wrap">
      <section class="home-hero" aria-label="Nexus UI Web：将 Web 界面带入 Blender">
        <div class="hero-stage">
          <canvas id="brand-canvas" aria-hidden="true"></canvas>
          <div class="hero-copy">
            <p class="eyebrow">NEXUS UI WEB · WEB → BLENDER</p>
            <h1><span>让所有 Web </span><em>成为 Blender 的小程序</em></h1>
            <p class="hero-lead">熟悉的 Web，更多可能。</p>
            <p class="hero-description">
              复用已有网页、组件与交互，在 Blender 中构建自己的工具。
              从原生 HTML、CSS、JavaScript 到 React、Vue，保留你的设计与开发方式，连接场景、数据和 Python 功能。
            </p>
            <div class="hero-actions">
              <a class="hero-action github-download" href="${escape(SITE_PRODUCT.sourceUrl || "#/guide/obtain")}"><span class="download-icon" aria-hidden="true"></span>${SITE_I18N.text(SITE_PRODUCT.sourceUrl ? "GitHub 下载" : "GitHub 下载指南")}</a>
              <a class="hero-action demo-action" href="#/home?at=experience"><span class="play-icon" aria-hidden="true"></span>体验演示</a>
            </div>
            <p class="hero-note">
              <a href="#/guide/frontend">移植指南 <span aria-hidden="true">→</span></a>
            </p>
          </div>
        </div>
        <div class="hero-baseline">
          <ol class="hero-how" aria-label="从现有网页到 Blender 工具">
            <li><b>01</b><span>带上现有 Web</span></li>
            <li><b>02</b><span>连接 Blender</span></li>
            <li><b>03</b><span>扩展你的工具</span></li>
          </ol>
          <p>网页负责呈现与交互<br /><span>Python 连接你的 Blender 工作流。</span></p>
        </div>
      </section>
      <section class="migration-section" id="web-to-blender" aria-labelledby="migration-title">
        <div class="migration-intro">
          <p class="section-kicker">01 / WEB → BLENDER</p>
          <h2 id="migration-title">已有的 Web，<br /><span>就是新的起点。</span></h2>
          <p>一个网页、一套组件，或一个完整前端项目。把它们带进 Blender，延续原来的布局、样式和交互，再接上需要的工具功能。</p>
          <div class="web-stack" aria-label="可复用的前端技术">
            <span>HTML / CSS / JS</span><span>React</span><span>Vue</span><span>Svelte</span><span>Canvas / SVG</span>
          </div>
          <a class="text-link" href="#/guide/frontend">查看完整移植指南 →</a>
        </div>
        <ol class="migration-steps">
          <li><span class="step-number">1</span><div>
            <h3>带上你的页面</h3>
            <p>直接使用静态网页，或沿用现有前端项目的构建流程。将输出的 HTML、CSS、JavaScript 和素材放入插件。</p>
            <a class="text-link" href="#/guide/frontend?at=choose">选择接入方式 →</a>
          </div></li>
          <li><span class="step-number">2</span><div>
            <h3>在 Blender 中打开</h3>
            <p>内嵌框架，指定本地页面入口，打开 Web 窗口。按需设置位置、尺寸、透明形状和拖动区域。</p>
            <a class="text-link" href="#/guide/first-addon">从完整模板开始 →</a>
          </div></li>
          <li><span class="step-number">3</span><div>
            <h3>接上真正的功能</h3>
            <p>将按钮、表单和拖放连接到 Python 动作，用状态同步呈现场景变化。已有插件的业务逻辑也能继续使用。</p>
            <a class="text-link" href="#/guide/action-state">连接动作与状态 →</a>
          </div></li>
        </ol>
        <p class="migration-source-note">复用页面，按需适配：资源随插件交付，Blender 操作通过本地页面桥接。依赖服务器的业务保留后端；页面资源和脚本遵循运行环境要求。<a href="#/guide/page-resources">查看接入要求 →</a></p>
      </section>
      <section
        class="hero-result"
        id="experience"
        aria-labelledby="experience-title"
      >
        <span
          id="make-cases"
          class="experience-anchor"
          aria-hidden="true"
        ></span>
        <div class="experience-intro">
          <div>
            <p class="section-kicker">02 / 交互演示</p>
            <h2 id="experience-title">
              你的工具，<br /><span>可以这样操作。</span>
            </h2>
          </div>
          <div class="demo-context">
            <div class="request-label"><span>自由布局，真实交互</span></div>
            <p>悬浮工具、场景参数、材质控制。用熟悉的网页交互，组织属于你的 Blender 工作流。</p>
            <p class="demo-context-note">以下为浏览器交互演示，不连接本机 Blender。</p>
            <a class="text-link" href="#/guide/transparent">了解窗口与交互 →</a>
          </div>
          <div class="lab-caption">
            <p>
              <strong class="lab-caption-title">界面有形，创作无界。</strong
              ><span class="lab-caption-description"
                >选择造型，拖动控制点塑形，再把颜色拖到作品上。</span
              >
            </p>
            <a class="lab-example-link" href="#/guide/transparent"
              >阅读透明形状与拖动教程 ↗</a
            >
          </div>
        </div>
        <div class="experience-stage">
          <div class="experience-toolbar">
            <button class="text-button" data-lab-detail aria-pressed="false">
              展开完整界面 ↗
            </button>
          </div>
          ${SITE_LAB_LAYOUT.render()}
          <p class="mobile-demo-note">
            手机上可查看和切换效果；拖动、三维操作建议在电脑上体验。
          </p>
        </div>
      </section>
      <section
        class="start-section start-section-early"
        id="start-routes"
        aria-labelledby="chapter-7"
      >
        <p class="section-kicker">03 / 选择起点</p>
        <h2 id="chapter-7">选择适合你的起点。</h2>
        <p class="home-content-note">
          Blender ${escape(SITE_PRODUCT.blenderMinimum)} 起 ·
          ${escape(SITE_PRODUCT.platforms)}。${escape(SITE_PRODUCT.unsupported)}
          <a href="#/guide/requirements">查看运行条件 →</a>
        </p>
        <div class="start-routes">
          ${[
            [
              "frontend",
              SITE_I18N.text("移植已有 Web 界面"),
              SITE_I18N.text("复用页面与组件，将构建产物带入 Blender，再按需连接功能。"),
            ],
            [
              "first-addon",
              SITE_I18N.text("直接编写代码"),
              SITE_I18N.text("从完整模板出发，打开窗口、读取场景，再验证和打包自己的插件。"),
            ],
            [
              "integrate",
              SITE_I18N.text("接入已有插件"),
              SITE_I18N.text("保留原来的功能与入口，为合适的工作流增加网页窗口。"),
            ],
          ]
            .map(
              ([id, title, desc], i) =>
                SITE_I18N.template`<a href="#/guide/${id}"><span>0${i + 1}</span><h3>${title}</h3><p>${desc}</p><small>查看指南 ↗</small></a>`,
            )
            .join("")}
        </div>
      </section>
      <section class="capability-section">
        <div class="editorial-heading">
          <p class="section-kicker">04 / 框架能力</p>
          <h2 id="chapter-6">界面之外，还能继续扩展。</h2>
          <p>
            从一个工具窗口，扩展到完整工作流。<br />复用 Web 组件处理界面，用 Python 连接 Blender 的实际功能。
          </p>
          <div
            class="connection-art"
            aria-label="网页动作经 Python 作用于 Blender，状态返回界面的流程示意"
          >
            <svg viewBox="0 0 420 160" aria-hidden="true">
              <path class="connection-path" d="M50 65H370M370 105H50" />
              <path class="connection-signal" d="M50 65H370M370 105H50" />
              <g class="connection-node">
                <rect x="10" y="54" width="110" height="60" rx="8" />
                <rect x="155" y="54" width="110" height="60" rx="8" />
                <rect x="300" y="54" width="110" height="60" rx="8" />
              </g>
              <g class="connection-text">
                <text x="65" y="89">网页界面</text>
                <text x="210" y="89">Python</text>
                <text x="355" y="89">Blender</text>
              </g>
              <text class="connection-caption" x="210" y="30">动作传递 →</text>
              <text class="connection-caption" x="210" y="146">
                ← 状态返回
              </text></svg
            ><span>动作与状态 · 流程示意</span>
          </div>
        </div>
        <div class="capability-list">
          ${[
            [
              "frontend",
              "01",
              SITE_I18N.text("复用成熟的 Web 组件"),
              SITE_I18N.text("把表格、图表、编辑器与 Canvas 交互带进工具，沿用熟悉的组件和设计系统。"),
            ],
            [
              "windows",
              "02",
              SITE_I18N.text("打开和管理窗口"),
              SITE_I18N.text("为 Blender 编辑器配置悬浮窗口的位置与尺寸，组织工具的打开与关闭。"),
            ],
            [
              "transparent",
              "03",
              SITE_I18N.text("设置透明形状与拖动区域"),
              SITE_I18N.text("结合透明背景、可见形状与拖动区域，让窗口成为设计的一部分。"),
            ],
            [
              "action-state",
              "04",
              SITE_I18N.text("连接 Python 与界面数据"),
              SITE_I18N.text("把页面动作交给 Python 处理，再将业务状态呈现在界面中。"),
            ],
            [
              "file-import",
              "05",
              SITE_I18N.text("导入、读取与导出文件"),
              SITE_I18N.text("串联图片、文件选择、拖入与粘贴，以及处理结果的导出。"),
            ],
            [
              "compatibility",
              "06",
              SITE_I18N.text("更新框架与多插件共存"),
              SITE_I18N.text("每个插件内嵌框架副本，共享服务，同时隔离资源与调用的归属。"),
            ],
            [
              "develop",
              "07",
              SITE_I18N.text("开发、预览与定位问题"),
              SITE_I18N.text("把构建后的网页随插件交付；开发时可开启本地文件变更刷新，逐步检查真实效果。"),
            ],
          ]
            .map(
              ([id, n, title, desc]) =>
                `<a href="#/guide/${id}"><span>${n}</span><div><h3>${title}</h3><p>${desc}</p></div><b aria-hidden="true">↗</b></a>`,
            )
            .join("")}
        </div>
      </section>
      <div class="extension-cases" aria-label="可扩展的工具方向">
        <a href="#/guide/file-import"><span>01 / ASSETS</span><h3>资产与素材浏览器</h3><p>组合卡片、搜索、预览和文件导入，把素材整理接入创作流程。</p><small>探索文件交互 ↗</small></a>
        <a href="#/guide/action-state"><span>02 / SCENE</span><h3>场景与批量工具</h3><p>让表格、筛选和参数面板连接场景状态与 Python 批处理。</p><small>探索动作与状态 ↗</small></a>
        <a href="#/guide/frontend"><span>03 / EDITORS</span><h3>自定义编辑器</h3><p>复用 Canvas、SVG 与前端组件，制作可视化参数、图形和交互编辑工具。</p><small>探索前端接入 ↗</small></a>
      </div>
      <p class="home-content-note extension-note">以上是可构建的工具方向；具体业务功能由你的插件实现，框架提供窗口、输入与通信。</p>
      <section class="home-conditions" aria-labelledby="home-conditions-title">
        <div>
          <p class="section-kicker">05 / 运行条件</p>
          <h2 id="home-conditions-title">开始前，<br />准备这些。</h2>
          <p>制作方式可以不同，运行环境需要满足相同要求。</p>
          <a href="#/guide/first-addon?at=requirements"
            >查看教程中的准备步骤 ↗</a
          >
        </div>
        <div class="home-environment">
          <dl>
            <div>
              <dt>Blender</dt>
              <dd>${escape(SITE_PRODUCT.blenderMinimum)} 起</dd>
            </div>
            <div>
              <dt>支持平台</dt>
              <dd>
                ${escape(SITE_PRODUCT.platforms)}<small
                  >${escape(SITE_PRODUCT.unsupported)}</small
                >
              </dd>
            </div>
            <div>
              <dt>插件内包含</dt>
              <dd>
                你的网页、Python 逻辑与框架副本<small
                  >通过配套模板和复制工具准备。</small
                >
              </dd>
            </div>
            <div>
              <dt>单独安装</dt>
              <dd>
                与平台和框架匹配的运行组件<small
                  >由插件内的下载卡片引导，也支持本地 ZIP 离线安装。</small
                >
              </dd>
            </div>
          </dl>
        </div>
      </section>
      <section class="home-faq" aria-labelledby="home-faq-title">
        <div>
          <p class="section-kicker">06 / 常见问题</p>
          <h2 id="home-faq-title">关于移植与扩展</h2>
          <p>从现有页面到可交付插件，了解接入方式与运行条件。</p>
          <a href="#/guide?search=1">搜索文档 ↗</a>
        </div>
        <div class="home-answers">
          <details>
            <summary>已有 Web 项目需要重写吗？</summary>
            <p>通常可以复用原有布局、样式、组件和前端逻辑。静态页面直接准备文件；React、Vue 等工程使用构建产物。需要接入的部分是页面资源路径、窗口行为，以及与 Blender 的动作和状态通信。</p>
            <a href="#/guide/frontend">查看 Web 移植指南 →</a>
          </details>
          <details>
            <summary>可以把任意网站网址直接变成 Blender 工具吗？</summary>
            <p>这里的移植是复用你拥有或获准使用的 Web 源码与构建产物。操作 Blender 的桥接面向随插件交付的可信本地页面；远程网址不自动获得 Blender 控制能力。服务端渲染、数据库等功能仍需相应后端。</p>
          </details>
          <details>
            <summary>可以用自己熟悉的组件库吗？</summary>
            <p>可以选择原生网页或第三方组件。将浏览器可运行的脚本、样式、字体与素材一起交付，并适配本地资源和脚本要求；框架不限定视觉风格或组件体系。</p>
          </details>
          <details>
            <summary>只能做界面，还是也能扩展功能？</summary>
            <p>页面可以调用插件注册的 Python 动作，读取和订阅状态，并结合文件选择、拖放与导出。你可以继续使用已有 Blender 逻辑，逐步增加资产管理、批量处理或自定义编辑器等功能。</p>
          </details>
          <details>
            <summary>手册中的演示会操作我的 Blender 吗？</summary>
            <p>不会。首页演示在浏览器中模拟界面与场景交互。自己的插件接入后，需要在 Blender 中检查窗口、输入与实际业务功能。</p>
          </details>
          <details>
            <summary>使用时需要服务器，或者一直联网吗？</summary>
            <p>
              随插件交付的本地网页不需要常驻开发服务器。运行组件可按需下载，也可通过本地
              ZIP 离线安装；页面若调用在线业务服务，仍需要网络。Blender
              通信桥用于可信本地页面，开发服务器和远程页面不具备这套桥接能力。
            </p>
          </details>
          <details>
            <summary>如何创建自己的第一个插件？</summary>
            <p>
              从完整模板准备网页、Python 逻辑与框架副本。先打开一个窗口、连接一个动作，再逐步加入现有页面和其他功能。
            </p>
            <a href="#/guide/first-addon?at=prepare">按教程准备自己的插件 ↗</a>
          </details>
          <details>
            <summary>费用、商用和交付有什么要求？</summary>
            <p>
              框架、官方示例和运行组件均免费；商用与分发需核对代码、运行组件及所用素材的许可。
            </p>
            <p>
              ${link("license", SITE_I18N.text("查看费用与许可"), "costs")} ·
              ${link("package", SITE_I18N.text("如何交付成品"), "recipient")}
            </p>
          </details>
          <details>
            <summary>遇到问题去哪里求助？</summary>
            <p>${escape(SITE_PRODUCT.supportNotice)}</p>
            ${SITE_PRODUCT.sourceUrl ? SITE_I18N.template`<p><a href="${escape(SITE_PRODUCT.sourceUrl)}">项目源码 ↗</a> · <a href="${escape(SITE_PRODUCT.issuesUrl)}">问题反馈 ↗</a></p>` : ""}
            <p>${link("faq-open", SITE_I18N.text("整理问题与反馈材料"), "report")}</p>
          </details>
          <details>
            <summary>需要先安装 NexusUI 吗？</summary>
            <p>
              不需要。Nexus UI Web 源自 NexusUI 的 Web
              部分，可以独立接入。同一插件可以使用两套框架，但要使用独立窗口，不能在一个窗口中混排两套内容。
            </p>
          </details>
        </div>
      </section>
      <section class="home-closing">
        <p class="section-kicker">NEXUS UI WEB · BLENDER UI 框架</p>
        <h2 id="chapter-10">为你的下一个插件，<br />做一个更合适的界面。</h2>
        <p>让已有的网页与组件，成为 Blender 里的下一件好工具。</p>
        <div class="buttons">
          <a class="button primary" href="#/guide/frontend"
            >开始移植 Web 界面 ↗</a
          ><a href="#/map">浏览全部文档 →</a>
        </div>
        <div class="home-credit">
          <p>
            项目自研源码采用 Apache-2.0。包含官方示例的完整 Blender 扩展按 GPL-3.0-or-later 提供。第三方软件与素材保留各自许可。
          </p>
          <p>
            感谢 Blender、CEF、Chromium
            及相关开源项目。${link("license", SITE_I18N.text("许可与第三方归属专题 ↗"))}
          </p>
        </div>
      </section>
    </div>`;
  },

  mount(root) {
    const abort = new AbortController();
    const on = (node, type, callback) =>
      node.addEventListener(type, callback, { signal: abort.signal });
    const brand = root.querySelector("#brand-canvas");
    const disposeLab = SITE_LAB.mount(root);
    const detailButton = root.querySelector("[data-lab-detail]");
    on(detailButton, "click", () => {
      const expanded = detailButton.getAttribute("aria-pressed") !== "true";
      detailButton.setAttribute("aria-pressed", String(expanded));
      detailButton.textContent = expanded
        ? SITE_I18N.text("收起完整界面 ↙")
        : SITE_I18N.text("展开完整界面 ↗");
      root
        .querySelector(".experience-stage")
        .classList.toggle("show-lab-detail", expanded);
    });
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const syncMotion = () =>
      root.classList.toggle(
        "motion-active",
        !document.hidden && !reduced.matches,
      );
    on(reduced, "change", syncMotion);
    on(document, "visibilitychange", syncMotion);
    const disposeHero = SITE_HERO_ANIMATION.mount(brand);
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) =>
        entry.target.classList.toggle("in-view", entry.isIntersecting),
      );
    });
    root
      .querySelectorAll(".connection-art")
      .forEach((node) => observer.observe(node));
    syncMotion();
    return () => {
      disposeLab();
      disposeHero();
      abort.abort();
      observer.disconnect();
      root.classList.remove("motion-active");
    };
  },
};
