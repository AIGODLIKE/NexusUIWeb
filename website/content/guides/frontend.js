"use strict";

const SITE_GUIDE_FRONTEND = {
  id: "frontend",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="choose">把已有 Web 界面带进 Blender</h2>
        <p>
          已有的 HTML、CSS 和 JavaScript 可以继续使用；React、Vue、Svelte
          等项目沿用自己的组件与构建流程。把可在浏览器中运行的静态产物放进插件，再连接需要的
          Blender 功能，就能在 Blender 中使用熟悉的网页界面，无需将布局重写为原生面板。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="界面制作路线"
        >
          <table>
            <thead>
              <tr>
                <th>路线</th>
                <th>适用条件</th>
                <th>交付内容</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>原生 HTML、CSS、JavaScript</td>
                <td>小工具或现有静态页面</td>
                <td>直接可加载的网页文件。</td>
              </tr>
              <tr>
                <td>可直接运行的第三方发行文件</td>
                <td>官方确实提供浏览器可用入口</td>
                <td>固定版本脚本、样式及依赖素材。</td>
              </tr>
              <tr>
                <td>前端工程构建</td>
                <td>已有框架工程或组件依赖打包</td>
                <td>构建后的静态页面，同时保留开发源码用于维护。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          小工具可以直接使用原生网页，已有工程继续使用当前工具链。界面的布局、样式和组件由网页负责，Blender
          业务由插件的 Python 负责；两端按需要连接。
        </p>
      </section>
      <section class="article-section">
        <h2 id="migrate">迁移只需理清三件事</h2>
        <ol class="article-steps">
          <li>
            <strong>准备页面。</strong>
            原生网页直接保留 HTML、CSS、JavaScript 和素材；React、Vue 等工程生成生产构建，交付
            index.html 与它引用的文件。已有组件、主题和交互逻辑继续复用。
          </li>
          <li>
            <strong>在 Blender 中打开。</strong>
            将正式框架 nexus_web 嵌入插件，绑定页面资源根，用 web.local_app("index.html")
            声明入口，再通过 web.window 和插件句柄打开。Vite 的 dist 目录可直接作为资源根；页面位于更宽资源根的子目录时，使用
            base: "./" 让构建资源相对入口解析。
          </li>
          <li>
            <strong>接上需要的功能。</strong>
            保留网页现有的按钮和组件，把需要访问 Blender 的操作接到已登记的 Python
            动作，再用状态订阅把场景数据送回界面。普通网页交互继续在前端运行。
          </li>
        </ol>
        <p>
          最小插件与完整生命周期见${link(
            "first-addon",
            SITE_I18N.text("制作第一个插件"),
          )}；已有插件可按${link(
            "integrate",
            SITE_I18N.text("接入已有插件"),
          )}逐步加入网页窗口。整个流程可以直接编写代码完成。
        </p>
        <p>
          这里复用的是可本地运行的前端页面与构建产物。Blender 桥接只提供给插件的可信本地页面，远程网址和开发服务器页面不会自动获得控制能力；依赖服务端渲染、数据库或在线
          API 的功能仍需相应后端与网络条件。
        </p>
        <p>迁移含登录的页面前，先核对服务商是否允许内嵌浏览器授权。普通网页弹窗不会继承主窗口的 Blender 通信与资源能力；Google 等服务商还可能禁止内嵌授权。需要系统浏览器登录时，插件作者须另行设计授权与结果回传，不能假定原网页弹窗流程可直接迁入。边界见${link("page-resources", SITE_I18N.text("页面能力与导航边界"), "navigation")}。</p>
      </section>
      <section class="article-section">
        <h2 id="extend">用现成组件扩展自己的工具</h2>
        <p>
          组件库提供界面，插件提供业务。可以继续使用项目已有的表格、图表、表单、节点编辑器或画布库，并通过公开接口连接场景、文件与自定义操作。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="Web 组件与 Blender 功能的组合"
        >
          <table>
            <thead>
              <tr>
                <th>已有 Web 能力</th>
                <th>接入 Blender 后可以制作</th>
                <th>连接方式</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>表格、搜索与筛选</td>
                <td>对象列表、资产目录与批量操作面板</td>
                <td>订阅插件发布的数据，按钮调用已登记的 Python 动作。</td>
              </tr>
              <tr>
                <td>表单、滑块与图表</td>
                <td>参数面板、场景统计与任务进度</td>
                <td>用动作提交输入，用状态快照更新显示；交互式变换使用对应的撤销接口。</td>
              </tr>
              <tr>
                <td>画布与图像编辑组件</td>
                <td>贴图工作台、素材整理与图像导入导出</td>
                <td>通过资源与文件接口接收素材、保存结果，按组件的数据模型接入适配器。</td>
              </tr>
              <tr>
                <td>节点编辑器与自定义交互</td>
                <td>自己的流程编辑器与专业工具界面</td>
                <td>在 Python 中实现数据和业务映射；网页节点不会自动成为 Blender 节点。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          上表是可组合的开发方向。按${link(
            "action-state",
            SITE_I18N.text("动作与状态教程"),
          )}完成业务连接；React、Vue、Svelte 的状态适配与 Fabric.js
          的资源适配见${link(
            "api-adapters",
            SITE_I18N.text("前端适配与现有辅助工具"),
          )}。第三方库由项目自行提供，并核对所用版本与许可。
        </p>
      </section>
      <section class="article-section">
        <h2 id="assets">把一个页面需要的资源准备齐</h2>
        <ol class="article-steps">
          <li>
            核对所用库的官方入口、实际版本、依赖和许可，不凭名称猜测是否有全局脚本。
          </li>
          <li>将所需字体、图标、图片及 CSS 引用的资源随网页一同打包，使用本地文件。</li>
          <li>
            使用本地相对路径，构建工具的资源基址按部署位置设置为相对形式。
          </li>
          <li>
            第三方库只负责自己的控件，宿主拖动、透明命中和关闭仍保留在窗口外壳。
          </li>
          <li>实际展开下拉、对话框与提示层，确认隐藏内容也已加载。</li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="structure">源码与交付文件保持清楚</h2>
        <p>
          开发目录保留前端源码、依赖清单、锁文件和构建配置；插件安装包只收录需要运行的静态产物。维护时改源码后重新构建，不长期手改压缩文件。生成的文件名带摘要时，构建后同步核对打包清单。
        </p>
        <p>
          使用 Vue、React、Svelte 或 Fabric.js
          时，可按需求使用框架现有适配文件。适配器不会替你安装第三方库，也不会替代资源脚本顺序。具体入口和清理方式见${link(
            "api-adapters",
            SITE_I18N.text("前端适配与现有辅助工具"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="shell">让关闭入口不依赖整个应用成功</h2>
        <p>
          将关闭等关键宿主操作放在独立外部脚本，应用初始化失败时仍能退出窗口。透明外壳保留
          data-nexus-window、拖动与排除标记；自定义组件内部使用 Shadow DOM
          时，在宿主元素排除拖动。
        </p>
        <p>
          本地页面禁止内联 JavaScript 和 onclick 等 HTML 事件属性。经典脚本与 ES
          模块均可使用；裸包名导入需要构建工具解析，不能直接放到交付页面。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">构建成功后再检查实际页面</h2>
        <ul class="check-list">
          <li>打开的是最终产物入口，样式、字体和图片完整。</li>
          <li>资源地址没有指向开发者机器的绝对路径或开发服务器。</li>
          <li>保留中文字体回退，文字不过度溢出。</li>
          <li>在真实本地窗口检查动作和输入，普通浏览器只检查网页自身。</li>
        </ul>
        <p>
          下一步阅读${link("page-resources", SITE_I18N.text("页面资源限制"))}与${link(
            "package",
            SITE_I18N.text("打包交付"),
          )}。
        </p>
      </section>`;
  },
};
