"use strict";
const SITE_FAQ_DRAG = {
  id: "faq-drag",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">先判断拖的是窗口还是页面内容</h2>
        <p>
          本页处理整个悬浮窗口的位置拖动。模型旋转、滑块、画布平移属于网页自身交互，不应把这些操作区域标成宿主窗口拖动手柄。
        </p>
      </section>
      <section class="article-section">
        <h2 id="transparent">有效透明设置必须开启</h2>
        <p>
          CSS 拖动区域仅在有效透明窗口中参与宿主拖动裁决。Python
          显式透明值优先于 HTML 声明，只有 CSS
          背景透明并不够。改动表面透明设置后要关闭并重新打开，不能只刷新期待旧表面自动改变。
        </p>
      </section>
      <section class="article-section">
        <h2 id="markers">完整外形与手柄分别声明</h2>
        ${code(
          SITE_I18N.text("最小页面结构；透明由窗口声明开启"),
          "html",
          SITE_I18N.text('<main data-nexus-window data-nexus-hit="rounded">\n  <header data-nexus-drag>工具标题</header>\n  <button type="button">执行操作</button>\n</main>'),
        )}
        <p>
          完整可点击面板是 window 区域，标题空白是 drag 区域。若只把标题写成
          window，正文可能根本不在有效命中范围内。实际 HTML
          元素应有可见尺寸，并位于窗口视口内。
        </p>
      </section>
      <section class="article-section">
        <h2 id="controls">排除控件与裁剪影响</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="手柄不能拖动的原因"
        >
          <table>
            <thead>
              <tr>
                <th>看到什么</th>
                <th>如何判断与处理</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>按在按钮或输入框上</td>
                <td>
                  原生按钮、输入框、链接和可编辑内容自动排除拖动，应从标题空白处按下。
                </td>
              </tr>
              <tr>
                <td>第三方控件变成了拖动手柄</td>
                <td>
                  在控件宿主元素增加
                  data-nexus-no-drag，避免内部按钮未被自动识别。
                </td>
              </tr>
              <tr>
                <td>拖动标记存在但无效</td>
                <td>
                  检查 display、visibility、透明度、pointer-events，以及滚动和
                  overflow 裁剪；标记不代表元素实际可命中。
                </td>
              </tr>
              <tr>
                <td>替换页面后失效</td>
                <td>检查构建输出是否丢失标记；不要只检查未打包的源码。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          no-drag 优先于
          drag。宿主窗口拖动由左键按下并超过小位移阈值启动，中键与右键不负责启动它。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">验证标题与控件各自的行为</h2>
        <ul class="check-list">
          <li>拖动标题空白时窗口移动，而非只选中文字。</li>
          <li>按钮可以执行自己的功能，不拖动整个窗口。</li>
          <li>改变窗口位置后仍能操作正文；裁剪外侧不抢占输入。</li>
        </ul>
        <p>
          完整布局说明见${link(
            "transparent",
            SITE_I18N.text("透明窗口与异形界面"),
          )}。实际手感需要在
          Blender 中检查。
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
