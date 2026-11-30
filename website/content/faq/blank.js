"use strict";
const SITE_FAQ_BLANK = {
  id: "faq-blank",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">区分整页空白与局部空白</h2>
        <p>
          整页没有文字，常见于入口资源或初始化失败；只有弹窗、图表、图片为空，则先检查该组件自己的资源和尺寸。先记录第一次错误，不要通过反复刷新掩盖加载顺序问题。
        </p>
      </section>
      <section class="article-section">
        <h2 id="paths">按资源加载顺序查找</h2>
        <ol class="article-steps">
          <li>确认实际加载的 HTML 是当前构建输出，而非旧页面或源代码模板。</li>
          <li>
            HTML 中的脚本、样式、图片路径相对 HTML；CSS 的 url 路径相对
            CSS。移动目录后分别核对。
          </li>
          <li>
            第三方辅助脚本必须位于页面可读取的位置；普通浏览器找得到，不代表插件包也包含它。
          </li>
          <li>
            依赖网络的字体、脚本和图片在离线环境可能缺失。需要离线交付时随页面提供允许分发的依赖，并保留许可。
          </li>
        </ol>
        <p>
          打包与相对路径见${link(
            "page-resources",
            SITE_I18N.text("本地页面与资源路径"),
          )}和${link("package", SITE_I18N.text("打包与交付插件"))}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="scripts">本地页面禁止内联脚本</h2>
        <p>
          可信本地页禁止内联 script、onclick 等内联事件处理及 eval
          类执行。把脚本放到外部文件，用 script 的 src
          引用，再在脚本内绑定事件。不要通过放宽策略来掩盖页面写法问题。
        </p>
        <p>
          初始化异常、脚本加载顺序错误，或辅助文件版本混用也会阻止后续渲染。先修复原始错误；不要把所有请求失败都解释为需要重新安装运行组件。
        </p>
      </section>
      <section class="article-section">
        <h2 id="partial">局部组件需要看自身状态</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="局部空白判断"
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
                <td>隐藏后首次展开才空白</td>
                <td>
                  检查组件是否在尺寸为零时初始化；按该库实际支持的公开更新方式处理，不猜测私有刷新函数。
                </td>
              </tr>
              <tr>
                <td>模型或图片区域空白</td>
                <td>
                  先看资源是否取得，再看解码或渲染错误；转到${link(
                    "faq-resource",
                    SITE_I18N.text("资源读取排查"),
                  )}。
                </td>
              </tr>
              <tr>
                <td>本地服务数据加载失败</td>
                <td>
                  确认服务运行及系统权限；错误可能来自网络而非页面布局。使用实际错误判断，不能要求用户关闭整套安全设置。
                </td>
              </tr>
              <tr>
                <td>普通浏览器提示没有通信接口</td>
                <td>
                  这是预览与宿主页面的能力区别；在 Blender
                  的可信本地页检查业务。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="verify">用原来的空白位置验收</h2>
        <ul class="check-list">
          <li>首次打开即能显示正文，不靠第二次刷新。</li>
          <li>展开原来空白的弹窗、列表或图表，内容实际出现。</li>
          <li>检查一个依赖数据的功能，并确认失败时能看到有效说明。</li>
        </ul>
        <p>
          仅修复静态资源无需重新构建运行组件；页面显示正常也不代表真实 Blender
          通信已经通过。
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
