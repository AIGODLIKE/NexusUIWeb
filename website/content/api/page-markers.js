"use strict";
const SITE_API_PAGE_MARKERS = {
  id: "api-page-markers",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);

    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="window">透明窗口的命中形状</h2>
        <p>
          首先在 Python 窗口声明中设置
          transparent=True，再定义网页可见区域。Python
          显式设置优先于页面声明。命中是几何区域判断，不是逐像素分析透明度。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="用法对照"
        >
          <table>
            <thead>
              <tr>
                <th>项目</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>data-nexus-window</td>
                <td>
                  放在完整面板或独立可点击区域上，不要只圈住标题栏。缺失时回退整页矩形。
                </td>
              </tr>
              <tr>
                <td>data-nexus-hit</td>
                <td>
                  支持
                  rect、rounded、circle、ellipse、path。形状必须与实际界面一致。
                </td>
              </tr>
              <tr>
                <td>data-nexus-hit-path</td>
                <td>path 的点列使用0到1的归一化坐标；格式无效的形状被忽略。</td>
              </tr>
              <tr>
                <td>数量与裁剪</td>
                <td>
                  最多32个窗口形状与96个拖动/排除矩形；未渲染、不可见、完全透明、不接收指针或被完全裁剪的区域不作有效拖动区域。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          移动、字体加载、滚动和布局变化会更新几何快照。没有有效快照时宿主保守按矩形处理，不能依靠暂时无快照实现点击穿透。
        </p>
      </section>
      <section class="article-section">
        <h2 id="drag">拖动、排除和文字选择</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="用法对照"
        >
          <table>
            <thead>
              <tr>
                <th>项目</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>data-nexus-drag</td>
                <td>
                  宿主窗口拖动手柄；不要放在需要网页中键、右键菜单或自身指针手势的工作区上。
                </td>
              </tr>
              <tr>
                <td>data-nexus-no-drag</td>
                <td>声明手柄内部的例外，优先保留控件操作。</td>
              </tr>
              <tr>
                <td>data-nexus-selectable</td>
                <td>
                  允许展示文字被选择，后代继承；输入框与可编辑内容本身仍可选择。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        ${code(
          SITE_I18N.text("透明页面结构；样式另存外部 CSS"),
          "html",
          SITE_I18N.text('<main data-nexus-window data-nexus-hit="rounded">\n  <header data-nexus-drag>\n    <span>我的工具</span>\n    <button type="button" data-nexus-no-drag>关闭</button>\n  </header>\n  <p data-nexus-selectable>可复制的说明</p>\n  <input aria-label="名称">\n</main>'),
        )}
        <p>
          关闭按钮仍需自己的业务处理器。输入框、按钮等标准控件有自动排除，但自定义复杂控件要明确设置
          no-drag。宿主拖动默认只处理左键；中键平移不等于移动窗口。
        </p>
      </section>
      <section class="article-section">
        <h2 id="files">文件交互标记</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="用法对照"
        >
          <table>
            <thead>
              <tr>
                <th>项目</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>data-nexus-import="images|text|files|event"</td>
                <td>
                  分别显示图片、文字、文件条目，或仅交给事件处理而不自动渲染 DOM 或绘制画布；竖线表示选一个值。
                </td>
              </tr>
              <tr>
                <td>data-nexus-import-mode="append|replace|event"</td>
                <td>
                  默认追加；replace 替换目标内容；event 跳过内置 DOM 渲染与画布绘制。定向选择按钮显式声明的导入属性优先于目标容器。
                </td>
              </tr>
              <tr>
                <td>data-nexus-import-max / data-nexus-import-fit</td>
                <td>
                  max 为本次显示数量的正整数上限；fit 设置图片的
                  object-fit，不改变宿主导入预算。
                </td>
              </tr>
              <tr>
                <td>data-nexus-pick / data-nexus-accept / data-nexus-target</td>
                <td>
                  pick 选择 images、files 或 directory；pick="images" 省略 accept 时默认按图片筛选，与 pickImages 一致。target 指定目标选择器，目录选择不使用 accept 过滤。
                </td>
              </tr>
              <tr>
                <td>data-nexus-save / data-nexus-source / data-nexus-name</td>
                <td>
                  save="image" 保存 canvas 或已加载的 img；json 解析来源文字为 JSON，text 保存文字。source 指定来源选择器，name 为建议文件名。取消静默，重名冲突、损坏来源或写入失败时给出默认错误提示；不会自动调用自定义适配器的 export，也不能对任意元素截图。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          完整可复制用法见${link("file-import", SITE_I18N.text("导入教程"))}与${link(
            "file-export",
            SITE_I18N.text("保存教程"),
          )}。按钮的
          target 只使用内置 DOM 或画布导入，不会自动转交自定义适配器；落点超出画布范围时内置画布自动回落到像素中心。
          复杂组件通过自己的选择处理器更新内部状态；需要自定义保存结果或失败界面时，直接调用脚本保存接口并呈现返回结果。
        </p>
      </section>
      <section class="article-section">
        <h2 id="scripts">脚本顺序与可选层</h2>
        ${code(
          SITE_I18N.text("网页资源脚本；从自己的框架副本复制到本地 websdk 目录"),
          "html",
          '<script defer src="websdk/nexus-resource-io.js"></script>\n<script defer src="websdk/nexus-resource-dom.js"></script>\n<script defer src="websdk/nexus-resource-kit.js"></script>\n<script defer src="app.js"></script>',
        )}
        <p>
          通信核心由可信宿主页面注入，不需要也不存在另一个用于手动注入核心的脚本。io
          和 dom 在 kit
          之前；业务脚本在辅助脚本之后。不要给这些有顺序依赖的脚本使用
          async。普通浏览器不会因此获得 Blender 通信。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="用法对照"
        >
          <table>
            <thead>
              <tr>
                <th>项目</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>只读资源图片</td>
                <td>可以只加载 kit，获得 loadImage 等读取方法。</td>
              </tr>
              <tr>
                <td>高层文件操作</td>
                <td>io 在 kit 之前；需要属性或组件适配时再加入 dom。</td>
              </tr>
              <tr>
                <td>标准文件输入 / 下载链接接管</td>
                <td>
                  分别加载 file-input-takeover 或
                  download-takeover，默认启用；不要与自己的处理器重复执行同一操作。
                </td>
              </tr>
              <tr>
                <td>React / Vue / Svelte</td>
                <td>按所用框架选一个适配层，不需要全部加载。</td>
              </tr>
              <tr>
                <td>类型文件</td>
                <td>两个 .d.ts 一起用于编辑器，不通过 script 标签执行。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="verify">排查边界</h2>
        <p>
          先核对脚本和样式实际加载，再确认窗口声明与页面标记。网页可见不代表拖动快照正确；命中范围与实际内容应一致。参见${link(
            "faq-drag",
            SITE_I18N.text("无法拖动"),
          )}、${link("faq-hit", SITE_I18N.text("点击穿透或点不到控件"))}。
        </p>
      </section>`;
  },
};
