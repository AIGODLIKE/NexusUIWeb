"use strict";
const SITE_GUIDE_ARCHITECTURE = {
  id: "architecture",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="overview">界面、业务与运行环境各自做什么</h2>
        <p>
          插件作者制作网页和 Python
          业务，并在插件中携带正式框架。网页运行所需的本机程序由公共运行组件提供。三者协作，才形成
          Blender 中可操作的界面。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="运行职责"
        >
          <table>
            <thead>
              <tr>
                <th>职责或过程</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>你的网页</td>
                <td>
                  负责布局、控件、局部状态与反馈；通过公开网页接口请求业务。
                </td>
              </tr>
              <tr>
                <td>你的 Python 业务</td>
                <td>
                  读取和修改 Blender
                  数据，验证参数与目标，注册动作与状态，并发送事件。
                </td>
              </tr>
              <tr>
                <td>Nexus UI Web 框架</td>
                <td>
                  管理窗口、客户端、消息与资源，把公开调用交给当前有效运行服务。
                </td>
              </tr>
              <tr>
                <td>公共运行组件</td>
                <td>
                  承载网页执行和画面传递所需的本机程序；按平台及协议等条件安装。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          普通浏览器中的手册演示只模拟交互，不运行你的插件。需要真实任务效果时，应在
          Blender 中使用插件的可信本地页面。
        </p>
      </section>
      <section class="article-section">
        <h2 id="window">从开窗到画面出现</h2>
        <ol class="article-steps">
          <li>插件通过公开入口提交页面、窗口尺寸与目标区域声明。</li>
          <li>当前有效服务校验来源、资源路径、运行条件和窗口所属编辑器。</li>
          <li>
            运行会话建立对应网页表面，运行组件中的浏览器执行 HTML、CSS 与
            JavaScript。
          </li>
          <li>网页画面经平台的帧传递与绘制通路显示在 Blender 编辑器里。</li>
        </ol>
        <p>
          因此，窗口声明成功、运行组件已找到、网页首帧出现和业务可用，是不同检查点。界面不是一个独立桌面浏览器窗口直接嵌进去；目标编辑器变化也会影响窗口归属。开窗参数见${link(
            "api-windows",
            SITE_I18N.text("窗口与页面声明"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="messages">画面与业务消息走不同职责</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="双向交互"
        >
          <table>
            <thead>
              <tr>
                <th>职责或过程</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>用户输入 → 网页</td>
                <td>
                  宿主根据命中、焦点和按压归属转交指针、键盘与输入法；标题手柄可由宿主处理窗口拖动。
                </td>
              </tr>
              <tr>
                <td>网页 → Python</td>
                <td>
                  动作传递请求与 JSON 数据，处理函数验证后执行业务并返回结果。
                </td>
              </tr>
              <tr>
                <td>Python → 网页</td>
                <td>
                  状态提供当前事实，事件提示刚发生的事情；资源引用用于图像与较大数据。
                </td>
              </tr>
              <tr>
                <td>网页 → 场景连续变换</td>
                <td>专用变换交互组织预览、确认与取消，结果仍需核对。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          不能从按钮有动画推断 Python
          已执行，也不能从场景已改变推断网页已经得到新快照。教学入口见${link(
            "action-state",
            SITE_I18N.text("动作与状态联动"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="copies">框架副本与共享服务</h2>
        <p>
          每个插件携带自己的完整框架副本，通过公共入口绑定客户端。运行时由协调机制选择有效服务，调用副本不直接建立一套互不认识的私有服务。共享的是受协调的运行职责，不是要求用户另装一个共享框架插件。
        </p>
        <p>
          不同插件的客户端、动作与资源仍保持各自作用域。选举使用框架身份与兼容条件，不用插件显示名称或手动启用顺序代表版本高低。现有服务仍被使用时，不会为了新副本强行热替换；具体提示见${link(
            "faq-restart",
            SITE_I18N.text("重启与身份冲突"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="lifecycle">文档、窗口与插件的寿命不同</h2>
        <ul class="check-list">
          <li>
            页面重载会重建文档，旧订阅、临时资源和异步操作不能继续当作新文档的数据。
          </li>
          <li>
            关闭窗口清理对应会话；切换某个网页组件则只清理该组件拥有的监听和手势。
          </li>
          <li>
            插件停用时释放自己的客户端与登记，不能清理其他插件仍在使用的服务。
          </li>
          <li>
            浏览器持久状态控制缓存、Cookie 等复用，不等于保存所有 JavaScript
            内存或业务数据。
          </li>
        </ul>
        <p>
          详细清理方式见${link("lifecycle", SITE_I18N.text("客户端生命周期"))}和${link(
            "api-page-core",
            SITE_I18N.text("网页核心接口"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="boundary">插件作者应依赖的边界</h2>
        <p>
          正式复制目标是 nexus_web，普通作者使用 nexus_web 与 nexus_web.web
          的公开接口。examples 是学习材料，内部
          host、runtime、原生桥和运行组件缓存不是稳定业务接口。直接导入框架保持轻量；登记、绑定和开窗各有明确阶段。
        </p>
        <p>
          网页样式和文档变化不需要重建运行组件；影响原生执行或协议的修改则需要对应平台构建与验证。源码检查、静态预览、真实窗口输入和实际业务验收相互不能代替。
        </p>
      </section>`;
  },
};
