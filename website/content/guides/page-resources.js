"use strict";

const SITE_GUIDE_PAGE_RESOURCES = {
  id: "page-resources",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="root">页面路径相对绑定的资源根</h2>
        <p>
          bind 时指定插件资源根；web.local_app("web/index.html")
          相对这个根定位。HTML 内的相对脚本和图片路径再相对页面定位，CSS 的 url
          则相对样式文件定位。移动文件时分别检查，不能把它们都按插件根解释。
        </p>
        <p>
          这些文件通过本地资源通道加载，不需要让用户启动服务器，也不能直接用开发者电脑上的绝对路径替代。
        </p>
      </section>
      <section class="article-section">
        <h2 id="script">把脚本放到独立文件</h2>
        ${code(
          SITE_I18N.text("本地页面的引用方式"),
          "html",
          SITE_I18N.text('<link rel="stylesheet" href="./style.css">\n<button id="run" type="button">执行</button>\n<script src="./app.js"></script>'),
        )}
        <p>
          在 app.js 用 addEventListener 绑定按钮。不要写内联 script 或
          onclick。ES 模块要使用可解析的相对地址；依赖 bare package
          名称时先构建，不靠浏览器猜测模块位置。
        </p>
      </section>
      <section class="article-section">
        <h2 id="bridge">不同页面能做的事不同</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="页面能力"
        >
          <table>
            <thead>
              <tr>
                <th>位置</th>
                <th>可检查什么</th>
                <th>Blender 通信</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>可信本地页面</td>
                <td>完整插件界面、动作、状态、资源</td>
                <td>可用。</td>
              </tr>
              <tr>
                <td>普通浏览器预览</td>
                <td>网页布局和前端自身行为</td>
                <td>没有宿主桥。</td>
              </tr>
              <tr>
                <td>回环开发服务器</td>
                <td>前端开发显示</td>
                <td>不注入桥。</td>
              </tr>
              <tr>
                <td>远程页面</td>
                <td>普通网页显示的既有边界</td>
                <td>不提供访问本地插件的通信桥。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          不要把开发服务器当成联调捷径。新插件使用可信本地页面；远程访问不属于当前插件接入主线。
        </p>
      </section>
      <section class="article-section">
        <h2 id="navigation">不要让工具意外离开自己的页面</h2>
        <p>普通网页弹窗不继承插件主窗口的通信桥、预加载脚本或资源能力。第三方登录还须遵守服务商的内嵌浏览器政策；例如<a href="https://developers.google.com/identity/protocols/oauth2/policies">Google OAuth</a> 禁止应用控制的内嵌浏览器授权。框架不绕过此类限制。</p>
        <p>
          可信本地工具导航到外部页面后，外部页面没有动作、状态和资源桥。需要保留工具能力时，避免把主要工具窗口用于外部导航。只有取得本地
          SDK 才能调用，并不能给远程页面注入同等能力。
        </p>
      </section>
      <section class="article-section">
        <h2 id="isolation">资源引用不能跨插件借用</h2>
        <p>
          本地资源按插件和客户端隔离。页面收到的资源引用才是读取入口；磁盘路径、其它插件引用或已经失效的临时地址都不能被当成通用下载地址。实际二进制内容应通过${link(
            "resources",
            SITE_I18N.text("资源发布和读取"),
          )}传递。
        </p>
      </section>
      <section class="article-section">
        <h2 id="debug">按加载链定位空白页面</h2>
        <ol class="article-steps">
          <li>核对 local_app 路径和 bind 根是否对应。</li>
          <li>核对 HTML 的脚本、样式与 CSS 的图片地址。</li>
          <li>核对脚本是否被写成内联或裸包名导入。</li>
          <li>核对当前打开的是构建产物和 Blender 加载的那份插件。</li>
          <li>网页自身正常后，再核对桥是否存在和业务登记是否执行。</li>
        </ol>
        <p>不要用空模块吞掉加载错误或重复覆盖样式来掩盖缺失资源。</p>
      </section>`;
  },
};
