"use strict";

const SITE_AI_PAGE = {
  aiOnly: true,
  title: SITE_I18N.text("借助 AI，开始制作"),
  summary: SITE_I18N.text("借助配套 Skill，从想法和参考图开始，逐步制作、检查和修改自己的 Blender 插件界面。"),
  render({ escape, link }) {
    const prompt = (number, title, description, id, value) => SITE_I18N.template`
      <article class="ai-step">
        <span class="ai-number">${number}</span><h3>${title}</h3><p>${description}</p>
        <button class="button" data-copy="${id}">复制说明</button>
        <details><summary>查看完整说明</summary><pre id="${id}">${escape(value)}</pre></details>
      </article>`;
    return SITE_I18N.template`<div class="home-wrap ai-wrap">
      <section class="ai-hero" aria-labelledby="ai-title">
        <div>
          <p class="eyebrow">NEXUS UI WEB · AI</p>
          <h1 id="ai-title">从一个想法，<br /><em>到你的工具。</em></h1>
          <p class="ai-lead">用想法和参考图，逐步制作 Blender 插件界面。</p>
          <p class="ai-description">AI 按配套 Skill 编写和修改代码；你在 Blender 中检查实际效果。先从一个能打开、读取场景、关闭和重开的小窗口开始。</p>
          <div class="buttons">
            ${link("ai-start", SITE_I18N.text("开始第一个插件 ↗"), "request", "button primary")}
            ${link("ai-start", SITE_I18N.text("查看 AI 制作教程"), undefined, "button")}
          </div>
          <p class="ai-subnote">可选的开发方式 · 同一套框架与公开接口</p>
        </div>
        <div class="ai-flow" aria-label="从需求到实际检查的制作过程">
          <p class="ai-flow-label">想法 → 代码 → 实际工具</p>
          <div><span>01</span><h3>你来描述</h3><p>说明布局、参考图和按钮的实际用途。</p></div>
          <div><span>02</span><h3>AI 协助制作</h3><p>按 Skill 和模板编写代码，连接 Blender 功能。</p></div>
          <div><span>03</span><h3>在 Blender 中确认</h3><p>检查真实效果，再通过反馈继续修改。</p></div>
        </div>
      </section>
      <section class="ai-section" id="ai-prepare">
        <div class="ai-section-heading"><p class="section-kicker">01 / 准备与开始</p><h2>把准备做好，<br />再做第一个窗口。</h2><p>需要${escape(SITE_PRODUCT.aiRequirement)}，以及配套框架、模板和 Blender。Skill 是制作指南，不包含正式框架或运行组件。</p></div>
        <p>${escape(SITE_PRODUCT.releaseNotice)}</p>
        <div class="ai-resource-links">
          <a href="${escape(SITE_PRODUCT.sourceUrl)}">取得项目源码 ↗</a>
          <a href="${escape(SITE_PRODUCT.skillUrl)}">取得完整 Skill ↗</a>
          ${link("obtain", SITE_I18N.text("核对配套材料"), "materials")}
          ${link("ai-start", SITE_I18N.text("AI 工具与环境条件"), "other-tools")}
        </div>
        <div class="ai-steps">
          ${prompt("01", SITE_I18N.text("安装完整 Skill"), SITE_I18N.text("将安装说明和已取得的材料交给 AI，先完成环境准备。"), "ai-install", SITE_AI_WORKFLOWS.install)}
          ${prompt("02", SITE_I18N.text("确认已经识别"), SITE_I18N.text("让 AI 确认能读取 Skill、框架与模板，再开始制作。"), "ai-recognize", SITE_AI_WORKFLOWS.recognize)}
          ${prompt("03", SITE_I18N.text("做一个小窗口"), SITE_I18N.text("从“我的场景”开始，用一个按钮读取场景名称与物体数量。"), "ai-first", SITE_AI_WORKFLOWS.first)}
        </div>
        <p class="ai-subnote">复制说明只会复制文字；安装与真实运行需要由你的工具执行和检查。</p>
      </section>
      <section class="ai-section" id="ai-ideas">
        <div class="ai-section-heading"><p class="section-kicker">02 / 描述你的需求</p><h2>让需求具体一点。</h2><p>说明要保留的布局、需要调整的内容，以及按钮点击后应该发生什么。参考图说明外观，操作仍需要文字补充。需要拖动边缘调整窗口时请明确说明；使用组件库不会自动开启。</p></div>
        <div class="ai-cases">${SITE_AI_WORKFLOWS.cases.map((item) => SITE_I18N.template`
          <article class="ai-case"><span class="ai-number">${item.number} / ${item.tag}</span><h3>${item.title.replace(/\n/g, " ")}</h3><blockquote>${escape(item.prompt)}</blockquote><details><summary>查看可复制的需求</summary><pre id="ai-case-${item.mode}">${escape(SITE_AI_WORKFLOWS.casePrompt(item))}</pre><button class="button" data-copy="ai-case-${item.mode}">复制这段需求</button></details>${link(item.guide, item.guideTitle)}</article>`).join("")}</div>
        <div class="ai-resource-links">${link("ai-start", SITE_I18N.text("更多需求示例"), "cases")}${link("ai-start", SITE_I18N.text("从参考图开始"), "reference")}<a href="index.html?lang=${SITE_I18N.language}#/home?at=experience">体验浏览器交互演示 ↗</a></div>
        <p class="ai-subnote">需求示例用于说明制作方向；手册中的交互演示是浏览器模拟，不连接本机 Blender，也不代表实时 AI 生成。</p>
      </section>
      <section class="ai-section" id="ai-continue">
        <div class="ai-section-heading"><p class="section-kicker">03 / 按你的项目继续</p><h2>从当前需要的地方开始。</h2></div>
        <div class="ai-routes">
          <article><span>01</span><h3>创建新插件</h3><p>先完成打开、读取、关闭和重开，再增加实际功能。</p>${link("ai-start", SITE_I18N.text("查看制作路线 ↗"), "request")}</article>
          <article><span>02</span><h3>接入已有插件</h3><p>保留原有功能与入口，为合适的工作流增加网页界面。</p>${link("integrate", SITE_I18N.text("查看接入指南 ↗"))}</article>
          <article><span>03</span><h3>继续修改界面</h3><p>说明这次要调整的地方，让 AI 在现有项目上继续。</p>${link("ai-start", SITE_I18N.text("查看修改示例 ↗"), "iterate")}</article>
        </div>
        <p class="ai-check">请 AI 说明实际检查了什么。生成文件、浏览器能显示和 Blender 联动成功是不同结果。${link("ai-start", SITE_I18N.text("查看检查与排障"), "review")} · ${link("preview", SITE_I18N.text("真实运行验收"))}</p>
      </section>
      <section class="ai-assistant" id="ai-assistant">
        <p class="section-kicker">可选示例 / 智能助手</p><h2>也可以了解插件中的智能助手。</h2>
        <p>智能助手示例使用你选择的 AI 服务，调用费用由你承担。用 AI 制作插件无需启用这个示例。</p>
        <ol>
          <li><a href="${escape(SITE_PRODUCT.uvInstallUrl)}">安装 uv</a>，重启 Blender，再打开“Web → 示例窗口 → Nexus Agent”，选择“准备 Nexus Agent”。这会下载助手所需的独立环境。</li>
          <li>在助手设置中填写兼容 Chat Completions 的服务地址和自己的 API 密钥。获取模型列表后选择模型，或手动填写模型名称，再发一条消息确认聊天可用。</li>
          <li>如需读取或修改场景，选择支持工具调用的模型，并按源码中的本地帮助配置 Blender MCP。</li>
        </ol>
        <a href="${escape(SITE_PRODUCT.exampleGuideUrl)}">查看完整示例指南 ↗</a>
      </section>
      <div class="ai-closing"><a class="button" href="index.html?lang=${SITE_I18N.language}#/home">返回普通首页</a><button class="button" data-copy-link>复制页面链接</button><p>随时返回普通首页，继续阅读框架与开发文档。</p></div>
    </div>`;
  },
};
