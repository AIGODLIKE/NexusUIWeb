"use strict";

const SITE_GUIDE_PACKAGE = {
  id: "package",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="deliverables">交付插件包，保留开发源码</h2>
        <p>
          插件安装包包含自己的业务代码、网页静态产物和清单允许的正式框架文件。源码工程用于继续维护，运行组件独立安装；不要把整个仓库或前端开发目录一起压缩给使用者。
        </p>
        <p>
          本篇面向你制作的用户插件。官方示例随完整源码提供供体验和学习，不提供单独的示例插件 ZIP，也不要求体验者打包；示例内部代码不是自己的运行依赖。
        </p>
      </section>
      <section class="article-section">
        <h2 id="prepare">打包前逐项检查</h2>
        <ul class="check-list">
          <li>关闭开发用 auto_reload，核对插件名称、版本和最低运行条件。</li>
          <li>需要离线使用的脚本、字体与图片本地齐全；使用在线资源时写清条件，保留随包文件的许可与归属。</li>
          <li>清单写明实际支持平台、维护者，以及文件、网络和剪贴板的真实用途。</li>
          <li>
            清单逐文件列出业务 Python、网页及静态资源；框架段来自对应正式版本。
          </li>
          <li>
            不包含
            node_modules、缓存、源码映射、前端开发工程、本机配置和私人文件。
          </li>
          <li>
            根目录 CEF 是本机载荷，不进包；正式框架内的 nexus_web/cef
            是源码，按清单保留。
          </li>
          <li>运行组件 ZIP 独立提供或由安装提示获取，不嵌套进插件 ZIP。</li>
        </ul>
      </section>
      <section class="article-section">
        <h2 id="build">使用正式构建与校验入口</h2>
        <p>
          开发者在自己的插件项目使用 Blender
          扩展构建命令。下面的路径是占位示意，blender
          替换为本机实际可执行程序，源目录替换为自己的插件；需在你的电脑上执行。
        </p>
        ${code(
          SITE_I18N.text("扩展构建与校验命令"),
          "shell",
          "blender --factory-startup --offline-mode --command extension build --source-dir /path/my_addon --output-dir /path/output\nblender --factory-startup --offline-mode --command extension validate /path/output/my_addon-0.1.0.zip",
        )}
        <p>将 --factory-startup --offline-mode 放在 --command 之前，构建与校验无需加载日常场景、偏好、已启用插件或联网；不要保存覆盖日常偏好。</p>
        <p>
          实际包名跟随清单名称和版本，校验时用构建产生的真实文件名。不能用手工压缩目录代替清单控制与校验。
        </p>
      </section>
      <section class="article-section">
        <h2 id="inspect">检查实际 ZIP，而不只读清单</h2>
        <ol class="article-steps">
          <li>
            查看包内文件列表，确认入口、所有脚本、样式、字体、图片和辅助脚本齐全。
          </li>
          <li>检查是否混入依赖目录、缓存或只供开发使用的文件。</li>
          <li>核对体积主要来源；异常大时先查字体、贴图和库是否整套复制。</li>
          <li>
            从包内入口追踪相对资源路径，确认不会引用开发者电脑上的绝对位置。
          </li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="install">在隔离测试环境安装检查</h2>
        <p>
          选择不覆盖正常用户插件与工作数据的隔离测试配置，安装实际
          ZIP，再从正常入口打开。检查运行组件提示、页面加载、主要业务、取消、关闭和重开。已有同名插件时，不为了测试随意卸载或覆盖用户工作环境。
        </p>
        <p>
          在每个支持的平台安装生成的插件包，打开窗口并试用一项主要功能。
        </p>
      </section>
      <section class="article-section">
        <h2 id="recipient">成品使用者需要准备什么？</h2>
        <p>
          接收者需要支持的 Blender、你的插件安装包与匹配运行组件，无需安装开发工具或前端开发环境。若插件自身接入在线服务，再按插件说明准备账号与网络。
        </p>
        <p>
          插件包与运行组件分别交付。使用起步模板分发插件时，保留插件的 GPL 许可、内嵌框架的 Apache 许可和适用的第三方声明。运行组件按随包许可交付。${link(
            "license",
            SITE_I18N.text("费用与商用分发说明"),
            "costs",
          )}列出需要分别确认的事项。
        </p>
      </section>
      <section class="article-section">
        <h2 id="handoff">让接收者知道如何开始</h2>
        <ul class="check-list">
          <li>
            告诉用户插件名称、支持环境、入口在哪里，以及第一次应该看到什么。
          </li>
          <li>
            运行组件缺失时使用“下载并安装”；离线时提供匹配包并选择“本地安装包…”。
          </li>
          <li>
            说明依赖额外网络服务的业务条件，不把本地网页等同于所有功能完全离线。
          </li>
          <li>随交付单独提供对应的可修改源码与必要构建材料，或给出接收者可访问的固定版本源码入口；仅自己保留一份不能代替源码交付。</li>
          <li>复制后的框架含原生编译文件，但没有完整重建源码；另行提供与其构建身份及文件摘要匹配的完整仓库源码、原生构建工具和固定依赖，不能仅凭版本号相同就视为对应。</li>
        </ul>
        <p>
          相关前置说明：${link("requirements", SITE_I18N.text("运行条件"))}、${link(
            "runtime",
            SITE_I18N.text("运行组件"),
          )}、${link(
            "preview",
            SITE_I18N.text("真实验收"),
          )}。
        </p>
      </section>`;
  },
};
