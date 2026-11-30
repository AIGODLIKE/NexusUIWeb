"use strict";

const SITE_GUIDE_PREVIEW = {
  id: "preview",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="levels">把两种预览分开使用</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="预览范围"
        >
          <table>
            <thead>
              <tr>
                <th>检查方式</th>
                <th>可以证明</th>
                <th>不能证明</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>浏览器查看</td>
                <td>排版、内容、资源地址与前端操作</td>
                <td>真实窗口命中、输入与 Blender 数据变化。</td>
              </tr>
              <tr>
                <td>Blender 本地窗口</td>
                <td>实际打开、输入、宿主联动</td>
                <td>其它平台、其它版本都已经通过。</td>
              </tr>
              <tr>
                <td>安装包检查</td>
                <td>包内资源和清单关系</td>
                <td>用户实际操作没有问题。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="browser">先把页面自己的问题解决</h2>
        <ol class="article-steps">
          <li>静态页面直接查看；已有构建工程先运行原构建流程。</li>
          <li>检查主要页面、展开内容和资源缺失。</li>
          <li>
            浏览器中没有 acquireNexusWebUI 是环境边界，不代表真实插件一定坏了。
          </li>
          <li>
            若有网页演示数据，标明它是模拟，不在正式业务中把连接失败静默替换成假结果。
          </li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="reload">页面刷新只作用于实际加载的产物</h2>
        ${code(
          SITE_I18N.text("仅开发期间的页面声明"),
          "python",
          'web.local_app("web/index.html", auto_reload=True)',
        )}
        <p>
          页面文件稳定后会整页刷新。若源码与安装副本分开，先构建并同步到 Blender
          实际加载的位置；编辑另一份源码并不会自动更新已加载页面。正式交付关闭
          auto_reload。
        </p>
        <p>
          Python 改动需要重新加载时应正常重启 Blender。更新 Blender 实际加载的框架副本前，先保存工作并完整退出 Blender，再替换、启动和验证；编辑另一处未加载的开发源码或刷新网页资源不受这项顺序限制。反复启停插件不等于已经更换运行中的服务。
        </p>
      </section>
      <section class="article-section">
        <h2 id="blender">用一条明确的验收路线</h2>
        <ol class="article-steps">
          <li>从用户真正使用的入口打开，确认窗口尺寸与内容。</li>
          <li>读取实际场景；执行一项预先确定的操作，核对真实结果。</li>
          <li>检查取消、无数据、失败提示和重复点击。</li>
          <li>检查透明边缘、标题拖动、输入及下拉内容。</li>
          <li>从页面关闭，再从原入口打开；开关入口另检查连续开关。</li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="evidence">如何描述检查结果</h2>
        <p>
          说明检查的平台、Blender
          环境、使用入口、执行步骤及实际结果。截图适合证明静态外观；输入法、拖动手感、连续操作与动画流畅度需要实际体验。未检查的平台或步骤明确保留，不用“测试通过”统称。
        </p>
        <p>
          手册中的模拟 Blender
          不会连接你的真实场景。阅读完手册，也不意味着本篇列出的真实操作已经代你执行。后续定位见${link(
            "develop",
            SITE_I18N.text("继续修改与定位问题"),
          )}。
        </p>
      </section>`;
  },
};
