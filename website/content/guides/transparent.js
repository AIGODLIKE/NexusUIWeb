"use strict";

const SITE_GUIDE_TRANSPARENT = {
  id: "transparent",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="shapes">外观看起来透明，不等于点击会穿透</h2>
        <p>
          CSS
          决定看到的形状，页面标记告诉宿主哪里接收点击。要制作异形工具，需要同时让两者一致。透明窗口才读取这些标记；不透明窗口仍采用矩形命中。
        </p>
        <p>
          圆形工具可以用圆形命中，圆角卡片使用圆角命中。不要为追随装饰线的每一个像素而制造难点中的控件边缘。
        </p>
      </section>
      <section class="article-section">
        <h2 id="markup">在完整工具外壳上标记点击区域</h2>
        ${code(
          SITE_I18N.text("放入本地页面的工具外壳"),
          "html",
          SITE_I18N.text('<main class="tool" data-nexus-window data-nexus-hit="rounded">\n  <header data-nexus-drag>\n    <span>我的工具</span>\n    <button id="close" type="button" data-nexus-no-drag>关闭</button>\n  </header>\n  <section>在这里放置控件</section>\n</main>\n<script src="host.js"></script>'),
        )}
        <p>
          tool 的背景和圆角由 CSS 绘制，host.js 绑定关闭按钮。窗口声明需设置 transparent=True。创建窗口的步骤见${link(
            "first-addon",
            SITE_I18N.text("起步教程"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="controls">把拖动与控件点击分开</h2>
        <ul class="check-list">
          <li>data-nexus-window 放在完整可点击外壳上，不要只放在标题栏。</li>
          <li>
            data-nexus-drag 只标标题等拖动区域；正文滑块不应成为窗口拖动把手。
          </li>
          <li>
            普通浅层原生控件通常自动排除拖动；自定义组件，尤其内部使用 Shadow
            DOM 的控件，应在组件宿主添加 data-nexus-no-drag。
          </li>
          <li>
            需要选择的展示文字可以使用 data-nexus-selectable；同时核对 CSS 的
            user-select 与遮罩层 pointer-events。
          </li>
        </ul>
      </section>
      <section class="article-section">
        <h2 id="transparent-space">检查透明区域与弹出内容</h2>
        <p>
          卡片外透明区域应允许操作后面的
          Blender；卡片内部按钮应正常点击。展开菜单、下拉列表、提示层后还要检查新出现的内容是否位于正确的可交互范围。只检查初始截图，无法证明隐藏内容能点中。
        </p>
        <p>
          更新整个网页或更换前端组件库时，保留宿主外壳及独立关闭脚本。组件库只负责自己绘制的界面，不会自动替你完成宿主命中配置。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">按四个位置实际检查</h2>
        <ol class="article-steps">
          <li>拖标题：窗口移动，正文操作不应误拖窗口。</li>
          <li>点按钮和输入框：执行操作并正确获得焦点。</li>
          <li>点透明外侧：Blender 接收操作，不被整张透明矩形挡住。</li>
          <li>关闭并再次打开：入口仍可用，窗口不残留。</li>
        </ol>
        <p>
          如果窗口完全不可见，先检查页面是否成功加载以及是否真的需要透明。空页面加透明背景可能连窗口轮廓都看不到。
        </p>
      </section>`;
  },
};
