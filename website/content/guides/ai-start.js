"use strict";

const SITE_GUIDE_AI_START = {
  id: "ai-start",
  legacyChapters: ["prepare", "skill", "request", "route", "review"],
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="prepare">先确认材料，再做第一个小窗口</h2>
        <p>
          你描述想法，AI 按配套 Skill 编写代码，你再到 Blender
          中试用和反馈。Nexus UI Web 是承载界面的框架，Skill 是指导 AI
          使用它的指南、模板与工具。
        </p>
        <p>
          <strong>${escape(SITE_PRODUCT.releaseLabel)}：</strong>${escape(
            SITE_PRODUCT.releaseNotice,
          )}
          ${escape(SITE_PRODUCT.materialNotice)}
        </p>
        <ul class="check-list">
          <li>
            <strong>已有材料：</strong>准备同一套来源的完整
            Skill、框架与模板，将文件位置或已取得的仓库地址交给
            AI。${link("obtain", SITE_I18N.text("对照材料清单"), "materials")}。
          </li>
          <li>
            <a href="${escape(SITE_PRODUCT.sourceUrl)}">项目源码</a> ·
            <a href="#/home?at=experience">体验浏览器演示</a>
          </li>
          <li>
            <strong>电脑条件：</strong>Blender
            ${escape(SITE_PRODUCT.blenderMinimum)}
            起，${escape(SITE_PRODUCT.platforms)}。${escape(
              SITE_PRODUCT.unsupported,
            )}
            ${link("requirements", SITE_I18N.text("查看运行条件"))}。
          </li>
          <li>
            <strong>AI 工具：</strong>需要${escape(
              SITE_PRODUCT.aiRequirement,
            )}。本页默认使用本地
            Codex；其他工具先看${link(
              "ai-start",
              SITE_I18N.text("工具与安装方式"),
              "other-tools",
            )}。只有聊天能力的工具不能代你安装，普通云端会话也不能直接检查本机
            Blender。
          </li>
          <li>
            <strong>只是使用成品：</strong>不需要 Skill
            或制作工具，按${link(
              "requirements",
              SITE_I18N.text("成品使用条件"),
              "author-tools",
            )}准备即可。
          </li>
        </ul>
        <p>
          如果从零设计界面，可以先做“我的场景”：一个按钮读取场景名称和物体数量。让 AI 核对
          Python
          与配套材料；缺少运行组件时，通过${link(
            "runtime",
            SITE_I18N.text("运行组件说明"),
          )}准备。先完成打开、读取、关闭和重开，再扩展功能。
        </p>
      </section>
      <section class="article-section">
        <h2 id="skill">复制安装说明，让 Codex 帮你准备</h2>
        <p>
          复制下面的说明，粘贴到 Codex
          并发送。它会先确认来源，再获取完整资料、放到支持的位置，并检查能否识别。你不必自己研究安装目录。
        </p>
        <p>
          已有材料时，将来源与下方说明一起发送；没有材料时先完成上面的准备步骤。
        </p>
        ${code(SITE_I18N.text("复制给 Codex 的安装说明"), SITE_I18N.text("说明"), SITE_AI_WORKFLOWS.install)}
        <p>
          “已复制”表示文本已进入剪贴板，不表示安装完成。安装需要 Codex
          执行，并由它检查结果。能够操作本机文件、支持 Skill 的 AI
          工具才适用这条路线；只有聊天能力的工具无法直接安装。
        </p>
        <h3>怎样确认安装成功</h3>
        <p>
          安装后发送下面的确认说明。Codex 会自动发现新 Skill；应能识别 Nexus UI
          Web Skill，并读取完整入口与引用资料。如果没有出现，重启后再检查。
        </p>
        ${code(SITE_I18N.text("确认 Skill 与制作环境"), SITE_I18N.text("说明"), SITE_AI_WORKFLOWS.recognize)}
        <h3>手动安装</h3>
        <p>
          从项目仓库取得完整 Skill
          目录，保留入口、许可与声明、引用资料、脚本和模板，不要只复制入口文件。Skill
          不包含配套框架或运行组件，也不能作为 Blender
          插件安装。可以把已取得的文件位置交给 Codex，按上面的安装说明处理。
        </p>
        <p>完整 Skill 及起步模板各自的 LICENSE 与 NOTICE.md：独立提取后仍须保留。</p>
        <p>
          将取得的完整
          <code>nexus-ui-web</code> 文件夹放到用户目录下的
          <code>.agents/skills/</code>，使入口位于
          <code>~/.agents/skills/nexus-ui-web/SKILL.md</code>。安装目标已有同名
          Skill 时先比较，不重复堆放不同副本。
        </p>
        <p>
          <a
            href="https://learn.chatgpt.com/docs/build-skills"
            target="_blank"
            rel="noreferrer"
            >OpenAI 官方 Skill 说明</a
          >
        </p>
      </section>
      <section class="article-section">
        <h2 id="migration">把已有网页搬进 Blender</h2>
        <p>把网址或网页工程交给 AI。可以在 Blender 里直接打开原网站，也可以把原网页随插件安装。需要断网使用时，请指定一个断网也要完成的操作。</p>
        ${code(SITE_I18N.text("直接打开原站"), SITE_I18N.text("说明"), SITE_AI_WORKFLOWS.liveSite)}
        ${code(SITE_I18N.text("把原网页装进插件"), SITE_I18N.text("说明"), SITE_AI_WORKFLOWS.bundledSite)}
        <p>在 Blender 窗口里完成一次原网页的操作，并核对结果。若制作本地版，还要确认哪些功能随包可用、哪些仍需要服务。下面的“我的场景”示例适合想从零设计界面的用户。</p>
      </section>
      <section class="article-section">
        <h2 id="request">复制第一个需求，做出可用的小窗口</h2>
        <p>
          把下面的需求交给已经识别 Skill 的
          Codex。先确认自己的新插件位置，再让它按模板制作；不知道怎么选位置，可以让它解释每个位置的用途。
        </p>
        ${code(SITE_I18N.text("第一个界面的制作需求"), SITE_I18N.text("说明"), SITE_AI_WORKFLOWS.first)}
        <div
          class="table-scroll"
          role="region"
          aria-label="第一次制作的操作与完成判断"
          tabindex="0"
        >
          <table>
            <thead>
              <tr>
                <th>步骤</th>
                <th>你要做什么</th>
                <th>看到什么算完成</th>
                <th>卡住时</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>准备材料</th>
                <td>把已有配套材料的位置交给 Codex。</td>
                <td>能读取框架、模板和完整 Skill，并说明环境条件。</td>
                <td>
                  ${link(
                    "obtain",
                    SITE_I18N.text("核对缺少的材料"),
                    "materials",
                  )}；没有材料就先停在这里。
                </td>
              </tr>
              <tr>
                <th>识别 Skill</th>
                <td>发送上面的安装及确认说明。</td>
                <td>能识别 Skill 并读取引用资料。</td>
                <td>
                  按${link(
                    "ai-start",
                    SITE_I18N.text("安装与识别步骤"),
                    "skill",
                  )}核对，不把“已复制”当成功。
                </td>
              </tr>
              <tr>
                <th>制作窗口</th>
                <td>确认独立插件位置，发送第一个需求。</td>
                <td>生成自己的插件文件，并说明如何在 Blender 启用和打开。</td>
                <td>让 AI 说明缺少的来源或环境；不要重复创建项目。</td>
              </tr>
              <tr>
                <th>打开窗口</th>
                <td>按 AI 给出的实际入口打开；需要安装时按提示准备。</td>
                <td>在 Blender 中看到“我的场景”窗口和“读取场景”按钮。</td>
                <td>
                  ${link("runtime", SITE_I18N.text("准备运行组件"))}，或查看${link(
                    "faq-open",
                    SITE_I18N.text("窗口打不开"),
                  )}。
                </td>
              </tr>
              <tr>
                <th>读取场景</th>
                <td>点击“读取场景”，核对当前场景信息。</td>
                <td>显示的场景名称与物体数量符合实际。</td>
                <td>
                  将预期和实际结果交给
                  AI；参考${link("faq-action", SITE_I18N.text("按钮没有反应"))}。
                </td>
              </tr>
              <tr>
                <th>关闭重开</th>
                <td>关闭窗口，再从原入口打开并读取。</td>
                <td>窗口重新出现，按钮仍能读取正确结果。</td>
                <td>
                  说明关闭与重开的步骤，参考${link(
                    "faq-open",
                    SITE_I18N.text("打开问题"),
                  )}继续修复。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          可参考${link(
            "first-addon",
            SITE_I18N.text("完整起步教程"),
          )}了解模板与打开步骤，不必先读懂所有代码。生成了文件、网页能显示和
          Blender 操作成功是三个不同结果。
        </p>
      </section>
      <section class="article-section">
        <h2 id="cases">把示例换成自己的工具</h2>
        <p>
          首页三项交互展示的是浏览器里的效果模拟。以下需求可作为自己的起点，实际生成的布局与功能需要继续确认，不保证一次得到与手册演示完全相同的界面。
        </p>
        ${SITE_AI_WORKFLOWS.cases
          .map(
            (item) =>
              SITE_I18N.template`<h3>${item.tag}：${item.title}</h3><p>${item.description}</p>${code(SITE_I18N.template`${item.tag}的需求示例`, SITE_I18N.text("说明"), SITE_AI_WORKFLOWS.casePrompt(item))}<p>可以继续说：“${item.follow}” ${link(item.guide, item.guideTitle)}。</p>`,
          )
          .join("")}
        <p><a href="#/home?at=experience">回首页体验对应效果 →</a></p>
      </section>
      <section class="article-section">
        <h2 id="reference">有参考图，也可以从图片开始</h2>
        <p>
          把有权使用的参考图提供给
          Codex，指出需要参考的区域、布局和配色，再描述每个主要按钮点击后应该发生什么。图片能说明外观，操作仍需要文字补充。
        </p>
        ${code(
          SITE_I18N.text("配合参考图发送"),
          SITE_I18N.text("说明"),
          SITE_I18N.text("请使用 Nexus UI Web Skill，参考我附上的图片，为我的 Blender 插件制作窗口。\n保留：图片中的布局层次与配色。\n调整：文字改成中文，内容换成我自己的功能。\n操作：先做一个按钮，读取并显示当前场景信息。\n请先确认项目位置、参考范围和按钮行为，再制作；不要假设图片里的所有功能都已经实现。"),
        )}
        <p>
          先看布局与一项真实操作，后续再逐步调整细节。不同窗口尺寸、字体和素材会影响最终外观。
        </p>
      </section>
      <section class="article-section">
        <h2 id="iterate">看过第一版，再用对话修改</h2>
        <p>
          继续使用同一个插件项目，说明保留什么和改变什么。例如：“保留读取功能，窗口再窄一些，把按钮放到右侧。”不要每次都重新创建插件。
        </p>
        ${code(
          SITE_I18N.text("继续修改的反馈"),
          SITE_I18N.text("说明"),
          SITE_I18N.text("请使用 Nexus UI Web Skill，继续修改我的 Blender 插件。先确认现有项目位置，保留原有功能和打开入口。\n这次只调整：窗口窄一些，把读取按钮放到标题右侧。\n请检查调整后的按钮仍可读取场景，关闭后也能重新打开。\n不要重建项目、升级框架或顺带修改其他功能。"),
        )}
        <p>
          想增加搜索、导入图片或其他功能时，一次提出一个完整的小目标。更多方法见${link(
            "develop",
            SITE_I18N.text("继续修改与定位问题"),
          )}；需要交付安装包时再读${link("package", SITE_I18N.text("打包与交付插件"))}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="route">已有插件，按当前状态继续</h2>
        <ul class="check-list">
          <li>从未制作插件：可以用已有网址或网页工程开始，也可以照“我的场景”示例做一个新窗口。</li>
          <li>
            已有插件，想加入网页：提供当前源码，说明要增加的一个窗口与必须保留的功能，参考${link(
              "integrate",
              SITE_I18N.text("接入已有插件"),
            )}。
          </li>
          <li>
            已有 Nexus UI Web 窗口：继续修改同一个项目，沿用原有入口与框架版本。
          </li>
        </ul>
      </section>
      <section class="article-section">
        <h2 id="review">检查结果，遇到问题从这里开始</h2>
        <p>
          请 Codex
          说明实际检查了什么。移植网页时，核对原网页的操作和结果。测试“我的场景”示例时，确认按钮能读取真实场景，窗口关闭后还能重开。只有截图或浏览器预览，不能证明
          Blender 联动成功。
        </p>
        <ul class="check-list">
          <li>
            <strong>Skill 未识别：</strong>核对完整文件夹及加载位置，重启
            Codex；检查是否有同名副本或禁用设置。
          </li>
          <li>
            <strong>没有框架来源：</strong>按${link(
              "obtain",
              SITE_I18N.text("获取材料"),
            )}从项目仓库取得配套源码。
          </li>
          <li>
            <strong>运行组件缺失或安装失败：</strong>先按${link(
              "runtime",
              SITE_I18N.text("运行组件说明"),
            )}处理，失败时查看${link("faq-install", SITE_I18N.text("安装排障"))}。
          </li>
          <li>
            <strong>窗口打不开或页面空白：</strong>分别查看${link(
              "faq-open",
              SITE_I18N.text("窗口未打开"),
            )}和${link("faq-blank", SITE_I18N.text("页面空白"))}。
          </li>
          <li>
            <strong>按钮没有反应：</strong
            >记录点击了什么、期望什么以及实际结果，按${link(
              "faq-action",
              SITE_I18N.text("操作排障"),
            )}继续定位。
          </li>
        </ul>
        <p>
          更多真实操作检查见${link(
            "preview",
            SITE_I18N.text("本地预览与 Blender 验收"),
          )}。涉及拖动手感和动画流畅度的体验，需要亲自操作确认。
        </p>
      </section>
      <section class="article-section">
        <h2 id="other-tools">选择 AI 工具与安装方式</h2>
        <p>
          本教程以本地 Codex 为例。使用 Claude Code 或 Cursor 时，按各自文档安装 Skill，再在 Blender 中验证开窗和场景读取。
        </p>
        <ul class="check-list">
          <li>
            Claude Code：<code>~/.claude/skills/nexus-ui-web/</code>。参见<a
              href="https://code.claude.com/docs/en/skills"
              target="_blank"
              rel="noreferrer"
              >官方 Skill 说明</a
            >。
          </li>
          <li>
            Cursor：<code>~/.cursor/skills/nexus-ui-web/</code>。参见<a
              href="https://cursor.com/docs/skills"
              target="_blank"
              rel="noreferrer"
              >官方 Skill 说明</a
            >。
          </li>
        </ul>
        <p>
          这里描述的是本地工具。云端会话和其他产品的安装、文件访问与 Blender
          预览能力不同，不能照搬为同一承诺。
        </p>
      </section>
      <p>${link("ai", SITE_I18N.text("返回 AI 导览"))}</p>`;
  },
};
