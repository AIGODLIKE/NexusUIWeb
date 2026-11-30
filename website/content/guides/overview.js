"use strict";

const SITE_OVERVIEW = {
  id: "overview",
  render({ link }) {
    return /* HTML */ SITE_I18N.template` <section class="article-section">
        <h2 id="purpose">把熟悉的 Web 界面带进 Blender</h2>
        <p>
          Nexus UI Web 让已有的 HTML、CSS 和 JavaScript 界面在 Blender
          编辑器内成为工具窗口。原生网页、React、Vue 或其他前端项目，都可以沿用自己的布局、组件和交互；交付可本地加载的静态页面，再用 Python 连接 Blender 功能。
        </p>
        <p>
          例如，做一个材质工具：网页负责缩略图、筛选和参数布局；Python
          负责读取或修改 Blender
          数据；框架负责承载网页、传递输入和连接两端。已有的界面可以继续复用，新的功能通过公开接口逐步加入。
        </p>
        <div
          class="learning-diagram"
          role="img"
          aria-label="网页接收操作，Python 处理业务，网页显示结果"
        >
          <div>
            <span>界面</span><strong>接收操作</strong
            ><small>网页控件与布局</small>
          </div>
          <b aria-hidden="true">→</b>
          <div>
            <span>业务</span><strong>处理场景</strong
            ><small>插件的 Python 逻辑</small>
          </div>
          <b aria-hidden="true">→</b>
          <div>
            <span>反馈</span><strong>显示结果</strong
            ><small>数据回到界面</small>
          </div>
        </div>
        <p class="figure-caption">
          工作过程示意。手册演示不会连接本机 Blender。
        </p>
      </section>
      <section class="article-section">
        <h2 id="fit">什么需求适合用它</h2>
        <ul class="check-list">
          <li>
            <strong>希望自由安排界面。</strong
            >用网页布局制作卡片、工具面板、画布或复杂编辑界面，不局限于单一的控件排列。
          </li>
          <li>
            <strong>希望复用已有网页。</strong
            >保留原来的设计、组件与前端工具链，把构建后的静态文件放进插件，再连接需要的 Blender 操作。
          </li>
          <li>
            <strong>希望按功能扩展工具。</strong
            >表格、图表、节点编辑器或画布可以组合到同一工具中；用动作连接 Python，用状态更新界面，按需加入文件和资源交互。
          </li>
          <li>
            <strong>希望在编辑器内操作工具。</strong
            >窗口可以声明尺寸、位置和透明效果，网页再划分拖动区域与控件区域。
          </li>
        </ul>
        <p>
          如果只需要几个标准按钮，Blender
          自带面板可能更直接。采用网页界面意味着同时维护页面、插件逻辑和接入关系，也需要匹配的运行组件。先看${link(
            "windows",
            SITE_I18N.text("窗口使用说明"),
          )}与${link(
            "action-state",
            SITE_I18N.text("界面与 Blender 的连接方式"),
          )}，再判断这份自由度是否值得。
        </p>
      </section>
      <section class="article-section">
        <h2 id="parts">先分清这几部分</h2>
        <div
          class="table-scroll"
          role="region"
          aria-label="产品各部分的职责"
          tabindex="0"
        >
          <table>
            <thead>
              <tr>
                <th>部分</th>
                <th>它提供什么</th>
                <th>你怎样使用</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>正式框架</th>
                <td>窗口、输入、通信、资源等接入能力。</td>
                <td>按清单内嵌到自己的插件，通过公开接口调用。</td>
              </tr>
              <tr>
                <th>运行组件</th>
                <td>本机网页运行与绘制所需的程序。</td>
                <td>独立安装在用户级公共位置，与插件内的框架匹配。</td>
              </tr>
              <tr>
                <th>你的插件</th>
                <td>具体操作、网页内容和业务数据。</td>
                <td>从模板开始，或在既有插件中接入。</td>
              </tr>
              <tr>
                <th>官方示例</th>
                <td>完整应用场景与可参考的用法。</td>
                <td>阅读和体验；不把示例内部辅助代码作为插件依赖。</td>
              </tr>
              <tr>
                <th>第三方前端库</th>
                <td>按钮、画布、节点编辑器等具体界面能力。</td>
                <td>按各自文档与许可使用，将所需产物随页面交付。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          示例中出现某种画布或节点效果，不等于 Nexus UI Web
          自带了这套业务功能。框架承载它们，界面与业务仍由相应代码实现。
        </p>
      </section>
      <section class="article-section">
        <h2 id="boundaries">使用前要知道的边界</h2>
        <p>
          页面与 Python
          的通信用于可信本地页面。普通浏览器预览只能检查外观；开发服务器和远程页面不具备这套
          Blender 通信桥。最终需要在 Blender 中检查窗口、输入和业务结果。
        </p>
        <p>
          本地网页不需要常驻服务器，用户也不需要为了运行打包后的界面启动前端开发工具。但页面若使用在线服务，仍然需要网络；运行组件的在线安装和兼容更新检查也有各自的联网条件。${link(
            "requirements",
            SITE_I18N.text("查看环境与联网边界 →"),
          )}
        </p>
        <p>
          框架不会自动把普通网页按钮变成 Blender
          功能。你需要连接操作、处理失败，并在业务数据变化后通知相关状态刷新。自动撤销、进度显示和长任务处理也不能仅凭“接入了框架”就假定已经具备。
        </p>
      </section>
      <section class="article-section">
        <h2 id="nexusui">与 NexusUI 有什么关系</h2>
        <p>
          Nexus UI Web 源自 NexusUI 的 Web 部分，目前可以独立使用，不要求先安装
          NexusUI。当前的模板、文档和公开接口是接入依据，不沿用旧 Web 实现。
        </p>
        <p>
          同一插件可以同时使用两套框架，但应打开独立窗口；不能在一个窗口中混排两套控件、布局或弹窗。
        </p>
      </section>
      <section class="article-section">
        <h2 id="start">从这里开始</h2>
        <div class="reading-next">
          <a href="#/guide/requirements"
            ><span>下一步</span><strong>确认运行条件 →</strong>
            <p>先确认电脑、Blender 与运行组件是否满足要求。</p></a
          >
          <a href="#/guide/first-addon"
            ><span>已有准备材料</span><strong>制作第一个插件 →</strong>
            <p>从打开窗口开始，完成一次只读的场景调用。</p></a
          >
        </div>
        <p>
          已有网页或前端工程，可以直接阅读${link(
            "frontend",
            SITE_I18N.text("迁移网页与扩展组件"),
          )}或${link("integrate", SITE_I18N.text("接入已有插件"))}，按自己的情况开始。
        </p>
      </section>`;
  },
};
