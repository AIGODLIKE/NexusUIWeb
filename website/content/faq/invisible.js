"use strict";
const SITE_FAQ_INVISIBLE = {
  id: "faq-invisible",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">透明窗口可能没有任何可见边框</h2>
        <p>
          如果窗口记录已经打开，却连空白背景也没有，先看是否使用透明窗口。透明背景加上未渲染的内容，会让整个窗口看起来不存在；这和开窗调用完全没有执行不同。
        </p>
      </section>
      <section class="article-section">
        <h2 id="page">先排除页面自身没有内容</h2>
        <ol class="article-steps">
          <li>
            作者检查页面是否一直停留在 visibility: hidden、display: none
            或全透明状态。
          </li>
          <li>检查初始化脚本是否报错，导致“显示内容”的步骤未执行。</li>
          <li>
            在普通浏览器中仅检查页面布局与静态资源；那里没有 Blender
            通信，不能要求真实数据操作成功。
          </li>
          <li>
            如果并不需要透明效果，作者可以明确使用不透明声明帮助定位；这是排查选择，不是让用户修改系统透明设置。
          </li>
        </ol>
        <p>
          具体资源与脚本问题转到${link("faq-blank", SITE_I18N.text("页面空白排查"))}。透明声明由
          Python 显式值优先，不能只改 HTML 后就认为已经切换。
        </p>
      </section>
      <section class="article-section">
        <h2 id="position">确认窗口仍在对应编辑器内</h2>
        <p>
          网页窗口属于 Blender
          的某个编辑器区域，不是任意桌面浮窗。若刚改变布局、移动显示器或拖动窗口，先检查对应区域。框架在默认位置或允许位移修正的放置策略下，会做最小纵向调整，尽量让顶部恢复区域可达；这不保证整个窗口都被重新居中。
        </p>
        <p>
          若能抓到顶部，拖回可见区域。完全没有内容时继续排查渲染，不要把看不见一律归结为位置。作者可用居中放置、合理初始大小重新建立最小复现；仅修改透明声明可能需要关闭后重新开窗。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">确认的是可见内容与可用控件</h2>
        <ul class="check-list">
          <li>在原先出问题的编辑器里看到真实内容。</li>
          <li>透明外部区域与控件区域行为符合预期。</li>
          <li>关闭再打开后依然可见，不依赖偶然调整布局。</li>
        </ul>
        <p>
          若普通浏览器内容正常、Blender
          内仍完全不可见，提供窗口状态和原始运行错误，由作者继续判断渲染层；不要自行删除公共运行组件。
        </p>
      </section>
      <p>
        仍未解决时，按${link(
          "faq-open",
          SITE_I18N.text("提供有效排障信息"),
        )}整理最小复现与原始提示，再交给插件作者判断。
      </p>`;
  },
};
