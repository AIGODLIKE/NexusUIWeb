"use strict";
const SITE_FAQ_HIT = {
  id: "faq-hit",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">可见与可点击是两套相关信息</h2>
        <p>
          透明像素不会自动成为逐像素点击边界。宿主根据页面声明的形状判断命中；形状外透传是预期行为，控件在形状外却仍希望收到点击则属于布局与声明不一致。
        </p>
      </section>
      <section class="article-section">
        <h2 id="shape">检查完整可点击区域</h2>
        <ol class="article-steps">
          <li>
            确认整个面板而非仅标题带
            data-nexus-window。多个分离面板分别声明对应外形。
          </li>
          <li>
            按真实外观使用 rect、rounded、circle、ellipse 或有效 path 形状。
          </li>
          <li>
            path
            的点列使用归一化坐标，格式不合法会被忽略。先用简单形状定位，再恢复实际外形。
          </li>
          <li>
            没有 window
            标记时会退回整页矩形；命中快照缺失或尺寸不匹配也可能保守按矩形处理。因此缺标记不必然表现为点击穿透，也可能挡住后面的
            Blender。
          </li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="layout">排除遮挡与坐标不一致</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="点击位置异常"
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
                <td>控件画在形状之外</td>
                <td>
                  把控件放回有效范围，或让形状覆盖真实操作区；不要扩大成遮挡全屏的透明矩形。
                </td>
              </tr>
              <tr>
                <td>点击触发窗口拖动</td>
                <td>检查它是否落入拖动手柄；为自定义交互控件声明 no-drag。</td>
              </tr>
              <tr>
                <td>只在缩放或跨显示器后偏移</td>
                <td>
                  记录显示缩放、编辑器布局与实际点击位置；页面布局和命中必须使用一致的
                  CSS 坐标，不再自行叠乘设备倍率。
                </td>
              </tr>
              <tr>
                <td>看得见却被挡住</td>
                <td>
                  检查 DOM
                  覆盖层、pointer-events、网页层级和上层宿主窗口；透明遮罩也可能接收点击。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="input">按压开始的位置决定这一轮输入</h2>
        <p>
          一次鼠标按压由开始时的命中确定所有者。已经从 Blender
          开始拖动，再移到网页上方，不意味着这轮操作会改交网页；反之也不能因移动出控件就猜测宿主会重新分配所有权。先释放按键，再从目标区域重新开始检查。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">分别点击三个位置</h2>
        <ul class="check-list">
          <li>正文控件中心：收到预期点击。</li>
          <li>标题空白：按预期拖动窗口。</li>
          <li>透明外侧：可操作后面的 Blender，不被无形矩形挡住。</li>
        </ul>
        <p>
          检查边缘时使用实际目标显示缩放。静态截图不能证明点击命中正确，进一步原理见${link(
            "input",
            SITE_I18N.text("输入与快捷键"),
          )}。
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
