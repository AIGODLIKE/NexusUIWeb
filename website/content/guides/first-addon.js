"use strict";

const SITE_FIRST_ADDON = {
  id: "first-addon",
  legacyChapters: [
    "outcome",
    "requirements",
    "prepare",
    "window",
    "actions",
    "verify",
    "troubleshooting",
    "next",
  ],
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`
      <div class="article-path">
        <span>准备模板</span><i aria-hidden="true">→</i><span>声明窗口</span
        ><i aria-hidden="true">→</i><span>连接动作</span
        ><i aria-hidden="true">→</i><span>检查结果</span>
      </div>
      <aside class="callout">
        <span class="callout-symbol" aria-hidden="true">i</span>
        <div>
          <strong>先取得配套源码，再开始制作</strong>
          <p>
            ${escape(
              SITE_PRODUCT.releaseNotice,
            )}
            用同一版本的模板和框架完成本教程。页面末尾列出模板文件，方便边读边对照。
          </p>
        </div>
      </aside>

      <section class="article-section">
        <h2 id="outcome">先看看要完成什么</h2>
        <p>
          我们从一个小工具开始：在 Blender
          里打开网页窗口，点击按钮，读取当前场景的名称、对象数量和当前帧，再把结果显示到界面上。
        </p>
        <div
          class="learning-diagram"
          role="img"
          aria-label="流程示意：网页按钮发出动作，Python 读取场景，网页显示结果。"
        >
          <div>
            <span>你的网页</span><strong>点击按钮</strong
            ><small>发出一个动作</small>
          </div>
          <b aria-hidden="true">→</b>
          <div>
            <span>Blender 插件</span><strong>读取场景</strong
            ><small>Python 完成业务</small>
          </div>
          <b aria-hidden="true">→</b>
          <div>
            <span>你的网页</span><strong>显示结果</strong
            ><small>呈现返回的数据</small>
          </div>
        </div>
        <p class="figure-caption">
          联动过程示意。手册演示不会连接你电脑里的 Blender。
        </p>
        <p>
          这个例子只读取场景，不需要先搭建复杂业务。完成之后，你就能理解窗口、网页和
          Python 怎样配合，再逐步加入自己的功能。
        </p>
      </section>

      <section class="article-section">
        <h2 id="requirements">开始前，准备这三样</h2>
        <p>
          先分清插件源码和运行组件：前者包含你要修改的网页与逻辑，后者负责让网页在
          Blender 中运行。
        </p>
        <div
          class="table-scroll"
          role="region"
          aria-label="准备材料对照表，可横向滚动"
          tabindex="0"
        >
          <table>
            <caption>
              运行前的准备材料
            </caption>
            <thead>
              <tr>
                <th scope="col">准备材料</th>
                <th scope="col">用途</th>
                <th scope="col">需要确认</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Blender</th>
                <td>承载插件与网页窗口</td>
                <td>
                  当前最低版本为
                  ${escape(SITE_PRODUCT.blenderMinimum)}；运行组件支持
                  ${escape(SITE_PRODUCT.platforms)}。${escape(
                    SITE_PRODUCT.unsupported,
                  )}${link("requirements", SITE_I18N.text("查看运行条件 →"))}
                </td>
              </tr>
              <tr>
                <th scope="row">起步模板与框架</th>
                <td>提供完整的接入结构</td>
                <td>以自己的插件为目标，复制清单允许的框架文件。</td>
              </tr>
              <tr>
                <th scope="row">匹配的运行组件</th>
                <td>提供本机网页运行能力</td>
                <td>独立安装，支持下载卡片与本地 ZIP 安装。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="article-section">
        <h2 id="prepare">01 · 准备自己的插件目录</h2>
        <p>
          从仓库提供的完整起步模板开始。模板位于
          <a href="${escape(SITE_PRODUCT.templateUrl)}"><code>plugin-template/</code></a>；将它复制到新的插件目录，再按模板清单使用配套复制工具加入
          <code>nexus_web/</code>。
        </p>
        <p>
          不确定哪些材料需要带入插件时，先阅读${link(
            "obtain",
            SITE_I18N.text("获取框架与准备环境"),
          )}；已经拿齐材料则从下面继续。
        </p>
        ${code(
          SITE_I18N.text("插件目录"),
          "text",
          `my_addon/
├── blender_manifest.toml
├── __init__.py
├── _opening.py
├── LICENSE
├── NOTICE.md
├── nexus_web/
└── web/
    ├── index.html
    ├── style.css
    ├── host.js
    └── app.js`,
        )}
        <ol class="article-steps">
          <li>
            在仓库中找到
            <code>plugin-template/</code
            >，复制整个目录到仓库之外的新目录，例如
            <code>my_addon/</code>。不要覆盖已有插件。
          </li>
          <li>
            按下表统一替换名称。文本编辑器选择“在文件夹中替换”，范围只限新插件的代码和显示文字，跳过版权、许可声明；不要替换原始模板。
          </li>
          <li>
            在源码中找到 copy_framework.py，在它所在的 scripts 文件夹打开终端，再运行下面的命令。
          </li>
        </ol>
        ${code(
          SITE_I18N.text("复制框架 · 终端命令"),
          "shell",
          `python3 copy_framework.py --source "../../../nexus_web" --target "../../../../my_addon"`,
        )}
        <p>
          上例将新插件放在仓库的同级目录。使用其他位置时，替换
          <code>../../../../my_addon</code> 为实际位置。命令需要 Python 3.11
          或更高版本；它按模板清单复制正式框架，已有框架目录时会拒绝覆盖。
        </p>
        <p>
          修改插件名称时，保留模板原有的版权与许可声明；为自己的新增代码补充实际作者信息，不把已有作者归属替换成自己。
        </p>
        <p>
          <code>__init__.py</code> 负责登记、入口和 Python 逻辑；<code
            >_opening.py</code
          >
          负责侧栏开窗反馈；<code>web/</code>
          负责页面；<code>nexus_web/</code> 是内嵌的正式框架。
        </p>
        <div
          class="table-scroll"
          role="region"
          aria-label="模板名称修改对照表，可横向滚动"
          tabindex="0"
        >
          <table>
            <caption>
              复制模板后，要保持一致的名称
            </caption>
            <thead>
              <tr>
                <th scope="col">需要修改</th>
                <th scope="col">出现位置</th>
                <th scope="col">修改原则</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">插件标识</th>
                <td>目录名、清单、Python</td>
                <td>
                  将 <code>nexus_starter</code> 替换为
                  <code>my_addon</code>，将类名前缀
                  <code>NEXUS_STARTER</code> 替换为 <code>MY_ADDON</code>。
                </td>
              </tr>
              <tr>
                <th scope="row">动作名称</th>
                <td>Python 注册与网页调用</td>
                <td>
                  将两端的 <code>plugin.nexus_starter.scene_info</code> 同步改为
                  <code>plugin.my_addon.scene_info</code>。
                </td>
              </tr>
              <tr>
                <th scope="row">显示名称与归属</th>
                <td>清单、面板、窗口</td>
                <td>
                  将 <code>Nexus Starter</code> 改为“我的第一个工具”，将清单中的
                  <code>Your Name</code>
                  替换为实际维护者；可将开窗按钮文字改为“打开／关闭工具”、网页按钮改为“读取场景信息”。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <aside class="callout caution">
          <span class="callout-symbol" aria-hidden="true">!</span>
          <div>
            <strong>复制的范围要准确</strong>
            <p>
              使用清单驱动的框架复制工具，不要直接复制整个仓库。官方示例用于参考；示例内部辅助代码、运行组件和本机缓存不属于你的框架复制目标。
            </p>
          </div>
        </aside>
      </section>

      <section class="article-section">
        <h2 id="window">02 · 声明第一个窗口</h2>
        <p>
          模板支持 Apple 芯片 Mac 和 Windows x64，最低 Blender 版本为 5.0.0。按插件实际用途填写网络、文件和剪贴板权限，保留框架与模板的版权声明。维护者、官网与反馈地址填写自己的信息，未知网址留空。
        </p>
        <p>
          窗口的页面、标题、大小和位置在 Python
          中声明。下面这段放在模板已有的开窗操作中，用来替换对应的窗口配置。
        </p>
        ${code(
          SITE_I18N.text("用 Python 配置窗口"),
          "python",
          `spec = web.window(
    web.local_app("web/index.html"),
    title="我的第一个工具",
    size=web.window_size((640, 420)),
    placement=web.window_placement("center"),
    transparent=True,
)`,
        )}
        <p>
          这里使用
          <code>web.local_app</code>
          加载插件里的本地网页。路径相对于绑定插件时提供的资源根目录；按照模板，资源根就是插件目录。
        </p>
        <div
          class="table-scroll"
          role="region"
          aria-label="窗口配置说明，可横向滚动"
          tabindex="0"
        >
          <table>
            <caption>
              这几个配置分别决定什么
            </caption>
            <thead>
              <tr>
                <th scope="col">配置</th>
                <th scope="col">例子</th>
                <th scope="col">作用</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row"><code>local_app</code></th>
                <td><code>web/index.html</code></td>
                <td>指定本地页面入口。</td>
              </tr>
              <tr>
                <th scope="row"><code>size</code></th>
                <td><code>(640, 420)</code></td>
                <td>声明窗口的宽与高。</td>
              </tr>
              <tr>
                <th scope="row"><code>placement</code></th>
                <td><code>center</code></td>
                <td>声明窗口的初始位置。</td>
              </tr>
              <tr>
                <th scope="row"><code>transparent</code></th>
                <td><code>True</code></td>
                <td>启用透明窗口，与网页形状和拖动区域配合。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <aside class="callout">
          <span class="callout-symbol" aria-hidden="true">i</span>
          <div>
            <strong>声明窗口，还不等于打开窗口</strong>
            <p>
              保留模板中的登记、延迟绑定、打开与关闭、错误处理和释放流程。窗口由用户操作触发，不能只复制上面的配置就省略完整接入过程。
            </p>
          </div>
        </aside>
      </section>

      <section class="article-section">
        <h2 id="actions">03 · 让网页按钮调用 Python</h2>
        <p>
          模板已经登记了一个读取场景信息的动作。网页通过
          <code>window.acquireNexusWebUI()</code>
          获取通信接口，再按相同的动作名称调用它。
        </p>
        <p>
          下面的讲解片段保留原模板动作名，便于与末尾完整源码对照。按上文改名后，请在自己的文件里使用
          <code>plugin.my_addon.scene_info</code>，不要把原名称覆盖回去。
        </p>
        ${code(
          SITE_I18N.text("用 JavaScript 读取场景"),
          "javascript",
          `const button = document.getElementById("scene-info");
const output = document.getElementById("output");

button.addEventListener("click", async () => {
  output.textContent = "正在读取场景…";
  try {
    const webui = window.acquireNexusWebUI();
    const result = await webui.action.call(
      "plugin.nexus_starter.scene_info"
    );
    output.textContent = JSON.stringify(result, null, 2);
  } catch (error) {
    output.textContent = "读取失败：" + error.message;
  }
});`,
        )}
        <p>
          沿用模板中的按钮、输出区域和关闭逻辑。将 JavaScript 放在独立脚本文件中，保持窗口标记和脚本加载顺序。
        </p>
        <p>
          Python 返回场景名称、物体数量和当前帧。界面显示当前场景的实际值。
        </p>
        ${code(
          SITE_I18N.text("返回数据的形状 · 示意"),
          "json",
          `{
  "scene": "Scene",
  "objects": 3,
  "frame": 1
}`,
        )}
        <p>
          动作适合表达一次操作。需要让页面持续跟随 Blender
          数据变化时，再使用状态查询、订阅和更新通知。${link(
            "action-state",
            SITE_I18N.text("了解动作与状态的区别 →"),
          )}
        </p>
      </section>

      <section class="article-section">
        <h2 id="install">04 · 安装自己的插件</h2>
        <p>
          先做静态检查，再通过 Blender
          的扩展打包命令产生安装包。不要直接压缩整个仓库。
        </p>
        ${code(
          SITE_I18N.text("检查页面 · 在刚才的 scripts 文件夹执行"),
          "shell",
          `python3 check_page.py "../../../../my_addon"`,
        )}
        <p>
          先看 ok 和具体问题。coverage_complete 表示适用的本地静态检查是否完整，未覆盖的本地入口需人工核对。nonlocal_windows 中的远程页或开发服务器页应在 Blender 里打开并操作。remote_resources 列出已识别的联网依赖，承诺离线使用时加 --offline 检查，再断网验收。
        </p>
        <p>打包前，将终端的工作目录切回仓库根目录。</p>
        ${code(
          SITE_I18N.text("生成并验证插件安装包"),
          "shell",
          `blender --factory-startup --offline-mode --command extension build --source-dir "../my_addon" --output-dir "../dist"
blender --factory-startup --offline-mode --command extension validate "../dist/my_addon-0.1.0.zip"`,
        )}
        <p>将 --factory-startup --offline-mode 放在 --command 之前，构建与校验无需加载日常场景、偏好、已启用插件或联网；不要保存覆盖日常偏好。</p>
        <p>
          以上从仓库根目录执行；<code>blender</code> 指你安装的 Blender
          可执行文件。若提示找不到命令，将它换成可执行文件的完整路径并加引号。先在插件之外新建
          <code>dist/</code>
          输出目录，再运行构建命令；更改版本后，验证命令中的文件名也要相应修改。
        </p>
        <ol class="article-steps">
          <li>
            在 Blender 的偏好设置中找到“从磁盘安装”，选择刚生成的插件
            ZIP，安装并启用。同名插件已存在时，先确认是否更新，不要覆盖自己的其他工作。
          </li>
          <li>
            回到三维视图，将鼠标移入视图并按
            <strong>N</strong>
            展开侧栏，找到你设置的“我的第一个工具”分类，点击“打开／关闭工具”。
          </li>
          <li>
            如果未修改显示名称，模板默认分类为
            <code>Nexus Starter</code>，开窗按钮为
            <code>Open/Close Demo Window</code>。
          </li>
        </ol>
        <aside class="callout">
          <span class="callout-symbol" aria-hidden="true">i</span>
          <div>
            <strong>运行组件是单独安装的</strong>
            <p>
              首次打开时如果出现运行组件卡片，选择“下载并安装”，或使用“本地安装包…”选择项目提供方交付的匹配
              ZIP。联网下载只在你选择后发生；离线安装不需要联网。插件 ZIP
              和运行组件 ZIP
              是两个不同的文件。运行组件通过插件内的下载卡片或提供方给出的匹配安装包取得，不与插件 ZIP 混装。
            </p>
          </div>
        </aside>
      </section>
      <section class="article-section">
        <h2 id="verify">05 · 检查真实结果</h2>
        <p>
          在目标 Blender
          中启用你自己的插件，通过配置的入口打开窗口。运行组件缺失或不匹配时，先按${link(
            "runtime",
            SITE_I18N.text("安装与检查运行组件"),
          )}处理。
        </p>
        <p>
          页面加载后会自动读取一次场景，随后点击读取按钮可以再次获取。原模板按钮文字为
          <code>Get Scene Info</code>，按上文修改后可显示“读取场景信息”。把
          Blender 时间轴切到另一帧后重新读取，返回数据里的
          <code>frame</code> 应同步变化；对象数量变化后，<code>objects</code>
          应与场景一致。这里是按次读取，不是自动持续订阅。
        </p>
        <ul class="check-list">
          <li>
            <strong>窗口能打开。</strong>确认位置、尺寸和页面内容符合预期。
          </li>
          <li>
            <strong>按钮能读取数据。</strong>对照 Blender
            中的场景名、对象数量和当前帧，确认显示的是实际结果。
          </li>
          <li>
            <strong>失败时有提示。</strong
            >页面出错时能够看到原因，而不是一直停在等待状态。
          </li>
          <li>
            <strong>窗口能关闭并再次打开。</strong
            >同时检查关闭按钮、入口的开关行为和插件停用后的清理。
          </li>
        </ul>
        <details class="article-details">
          <summary>为什么只在普通浏览器里打开网页还不够？</summary>
          <p>
            普通浏览器可以检查页面布局和自身交互，但不会自动获得插件的 Blender
            通信接口。真实开窗、输入、资源和动作联动，需要在 Blender
            中检查。${link("preview", SITE_I18N.text("了解两种预览的区别 →"))}
          </p>
        </details>
      </section>

      <section class="article-section">
        <h2 id="edit-deliver">06 · 修改与交付</h2>
        <p>
          先改网页标题、按钮文字或配色，确认新页面可见，再改变 Python
          业务逻辑。开发网页时可在
          <code>web.local_app("web/index.html", auto_reload=True)</code>
          中启用自动刷新；交付时删掉这项设置或改为 <code>False</code>。Python 改动需要重新加载时重启 Blender；更新实际加载的框架副本时，必须先保存并完整退出 Blender，再替换、启动和验证。编辑未加载的开发源码与网页资源刷新不受这项顺序限制，不把刷新网页当成 Python 代码已经全部生效。
        </p>
        <p>
          新增插件自己的 Python
          文件或网页资源时，把每个文件逐项加入插件清单；只填写目录不会自动包含其中的文件。模板已列出四份网页文件，新增图片、字体或脚本也要补入清单。构建后打开
          ZIP
          检查，确认运行所需文件齐全，且不包含依赖目录、缓存与开发工程。再次运行检查、构建和安装包验证，并在目标环境核对打开、读取、关闭与重新打开。把插件包交给使用者时，同时说明运行组件的安装方式。
        </p>
      </section>
      <section class="article-section">
        <h2 id="troubleshooting">遇到问题，从这里查</h2>
        <p>
          先根据现象确定检查方向，避免同时修改页面和插件，把问题变得更难判断。
        </p>
        <div
          class="table-scroll"
          role="region"
          aria-label="常见现象与检查方向，可横向滚动"
          tabindex="0"
        >
          <table>
            <caption>
              从现象找到对应的排查入口
            </caption>
            <thead>
              <tr>
                <th scope="col">看到的现象</th>
                <th scope="col">先检查什么</th>
                <th scope="col">继续阅读</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">点击后没有窗口</th>
                <td>运行组件、登记绑定、打开入口。</td>
                <td>${link("faq-open", SITE_I18N.text("没有打开窗口"))}</td>
              </tr>
              <tr>
                <th scope="row">窗口空白</th>
                <td>页面路径、脚本加载、构建后的资源。</td>
                <td>${link("faq-blank", SITE_I18N.text("页面空白"))}</td>
              </tr>
              <tr>
                <th scope="row">按钮调用失败</th>
                <td>动作名是否一致、页面是否为可信本地页面。</td>
                <td>${link("faq-action", SITE_I18N.text("功能没有反应"))}</td>
              </tr>
              <tr>
                <th scope="row">标题区域拖不动</th>
                <td>透明设置与网页拖动标记。</td>
                <td>${link("faq-drag", SITE_I18N.text("拖动区域"))}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="article-section">
        <h2 id="complete-source">完整模板源码</h2>
        <p>
          下面的文件直接来自当前起步模板，包含许可与声明，保留原始标识和原始代码。它们不是上述讲解片段的拼接结果；复制之后仍需统一改名、补齐框架，再按步骤安装。清单较长，因为正式框架按文件列出；不要手工删减成整目录通配。
        </p>
        ${Object.entries(SITE_STARTER_SOURCES.files)
          .map(
            ([name, text]) =>
              SITE_I18N.template`<details class="article-details source-file" id="source-${name.replace(/[^a-z0-9]+/gi, "-")}"><summary>${escape(name)}<span>完整文件 · 可复制</span></summary>${code(name, name.endsWith(".py") ? "python" : name.endsWith(".js") ? "javascript" : name.endsWith(".css") ? "css" : name.endsWith(".toml") ? "toml" : name.endsWith(".html") ? "html" : name.endsWith(".md") ? "markdown" : SITE_I18N.text("纯文本"), text)}</details>`,
          )
          .join("")}
      </section>
      <section class="article-section">
        <h2 id="next">接下来，做成自己的工具</h2>
        <p>
          能完成一次真实调用后，再逐步加入自己的界面和业务逻辑。打包前核对清单中的框架文件、新增的
          Python 文件与每一份网页资源；运行组件保持独立安装。
        </p>
        <div class="reading-next">
          <a href="#/guide/windows"
            ><span>完善界面</span><strong>窗口的位置、尺寸与开关 ↗</strong>
            <p>调整窗口，让它适合你的工具。</p></a
          ><a href="#/guide/package"
            ><span>准备交付</span><strong>打包与交付插件 ↗</strong>
            <p>明确插件内包含什么，交付前检查什么。</p></a
          >
        </div>
      </section>
    `;
  },
};
