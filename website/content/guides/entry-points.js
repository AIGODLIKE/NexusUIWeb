"use strict";

const SITE_GUIDE_ENTRY_POINTS = {
  id: "entry-points",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="choose">入口放在用户会找的位置</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="入口选择"
        >
          <table>
            <thead>
              <tr>
                <th>位置</th>
                <th>适合的情况</th>
                <th>要注意什么</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>侧栏</td>
                <td>反复使用的小工具</td>
                <td>沿用自己的插件分类，不占用官方示例分类。</td>
              </tr>
              <tr>
                <td>顶部菜单或视图标题栏</td>
                <td>整体工具或高频入口</td>
                <td>显示清楚的名称，避免只能猜图标。</td>
              </tr>
              <tr>
                <td>对象右键菜单</td>
                <td>依赖对象上下文的操作</td>
                <td>仅在对应编辑器和模式里出现。</td>
              </tr>
              <tr>
                <td>快捷键</td>
                <td>已有稳定工作流的熟练用户</td>
                <td>核对冲突并允许在偏好设置中修改。</td>
              </tr>
              <tr>
                <td>自动打开</td>
                <td>明确需要启动即显示</td>
                <td>等待编辑器上下文就绪；不能直接在登记时开窗。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="semantics">先决定打开，还是开关切换</h2>
        <p>
          “打开”表示已经显示时保持原窗口；“开关切换”表示第一次打开、第二次关闭。侧栏的新窗口按钮通常采用后者。多个入口可以共用窗口声明与底层函数，但不能因此把原来的“仅打开”入口改成开关。
        </p>
        <p>
          不要用替换旧窗口模拟关闭，也不要每点击一次生成新窗口标识。完整开关处理可复用${link(
            "first-addon",
            SITE_I18N.text("起步教程的操作器"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="panel">给现有侧栏增加一个按钮</h2>
        <p>
          在面板类中添加按钮，使用已登记操作器的实际标识代替 my_addon.open_window。保留操作器的 register 与 unregister。
        </p>
        ${code(
          SITE_I18N.text("现有面板的绘制方法"),
          "python",
          'def draw(self, context):\n    ui.draw_web_runtime_notice(self.layout)\n    self.layout.operator("my_addon.open_window", text="打开 / 关闭工具")',
        )}
        <p>
          ui 来自本插件的
          .nexus_web。运行组件不可用时先显示原因，按钮仍可让用户触发安装提示。不要在绘制面板时绑定或打开窗口。
        </p>
      </section>
      <section class="article-section">
        <h2 id="register">登记与移除必须成对</h2>
        <ol class="article-steps">
          <li>先登记框架，再登记操作器和面板。</li>
          <li>
            菜单追加的回调在卸载时
            remove；快捷键保存实际登记项，卸载时逐项移除。
          </li>
          <li>
            自动打开需要等待有效窗口与编辑器区域，再用对应上下文调用仅打开函数。尚未执行的定时器也要在卸载时取消。
          </li>
          <li>移除入口后释放插件句柄，再取消框架登记。</li>
        </ol>
        <p>
          不需要自动打开时，采用普通用户按钮最简单。完整顺序见${link(
            "lifecycle",
            SITE_I18N.text("登记、绑定与清理"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">按入口原本的意义检查</h2>
        <p>
          开关按钮从关闭状态开始，依次点击三次，应当打开、关闭、再次打开；页面自行关闭后，入口还能打开。仅打开入口重复点击应保留原窗口。快捷键还需检查网页聚焦与失焦时的行为，见${link(
            "input",
            SITE_I18N.text("输入与焦点"),
          )}。
        </p>
      </section>`;
  },
};
