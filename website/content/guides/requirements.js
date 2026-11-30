"use strict";

const SITE_REQUIREMENTS = {
  id: "requirements",
  render({ link, escape }) {
    return /* HTML */ SITE_I18N.template` <section class="article-section">
        <h2 id="platforms">先确认电脑与 Blender</h2>
        <p>
          支持
          ${escape(SITE_PRODUCT.platforms)}。${escape(SITE_PRODUCT.unsupported)}
        </p>
        <div
          class="table-scroll"
          role="region"
          aria-label="运行环境要求"
          tabindex="0"
        >
          <table>
            <thead>
              <tr>
                <th>项目</th>
                <th>当前要求</th>
                <th>如何理解</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>Blender</th>
                <td>${escape(SITE_PRODUCT.blenderMinimum)} 起</td>
                <td>这是声明的最低版本，不表示每个后续版本都已经逐一验收。</td>
              </tr>
              <tr>
                <th>Mac</th>
                <td>Apple 芯片，arm64；macOS 13 起</td>
                <td>
                  使用匹配架构的 Blender 与运行组件；当前不提供 Intel Mac 组件。
                </td>
              </tr>
              <tr>
                <th>Windows</th>
                <td>x64</td>
                <td>使用相应平台的运行组件，不能用 Mac 安装包替代。</td>
              </tr>
              <tr>
                <th>其他平台</th>
                <td>当前无对应运行组件</td>
                <td>
                  Linux、Intel Mac 等环境不能仅靠复制 Python
                  和网页文件获得支持。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>Mac 运行组件需要 macOS 13 或更高版本。使用插件无需安装 Xcode。</p>
        <p>
          确认正在使用的 Blender
          版本，而不只是电脑上安装过的版本。实际窗口还依赖本机图形环境；满足声明条件是起点，打开真实窗口并完成一次操作才是这台电脑上的结果。
        </p>
      </section>
      <section class="article-section">
        <h2 id="components">插件和运行组件，各自装什么</h2>
        <p>
          <strong>插件包</strong>携带你的 Python
          逻辑、本地网页和内嵌框架。<strong>运行组件</strong>独立安装在当前用户的公共位置，供使用
          Nexus UI Web 的插件调用，不塞进每个插件包。
        </p>
        <p>
          每个插件有自己的框架副本是正常设计，不应为了“去重”删除其他插件的框架。运行组件则按实际兼容要求使用，不能靠目录名字相同或版本数字相近判断匹配。
        </p>
        <p>
          缺失、损坏或不兼容时，按${link(
            "runtime",
            SITE_I18N.text("安装与检查运行组件"),
          )}处理。普通使用者不需要自行编译
          Chromium 或 CEF，也不需要安装完整框架仓库里的维护工具。
        </p>
      </section>
      <section class="article-section">
        <h2 id="author-tools">制作和使用，准备的工具不同</h2>
        <div
          class="table-scroll"
          role="region"
          aria-label="作者与使用者的工具区别"
          tabindex="0"
        >
          <table>
            <thead>
              <tr>
                <th>你要做什么</th>
                <th>需要准备</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>使用已制作的插件</th>
                <td>
                  支持的 Blender、插件包与匹配运行组件。本地页面随插件交付，使用者无需启动前端开发服务器。
                </td>
              </tr>
              <tr>
                <th>按起步教程制作</th>
                <td>
                  另需配套源码、起步模板、文本编辑器；使用框架复制工具时需要可运行的
                  Python 3.11 或更高版本。
                </td>
              </tr>
              <tr>
                <th>使用前端构建工具</th>
                <td>
                  按所选工具准备开发环境，并将构建后的静态文件交付。起步模板使用原生网页，不要求
                  Node.js。
                </td>
              </tr>
              <tr>
                <th>迁移已有 Web 界面</th>
                <td>
                  准备页面源码或静态构建产物及其资源，继续使用原有编辑器和构建工具；需要操作 Blender 的部分接入插件的 Python 动作与状态。
                </td>
              </tr>
              <tr>
                <th>维护框架或运行源码检查</th>
                <td>
                  先按
                  <a href="${escape(SITE_PRODUCT.sourceUrl)}/blob/main/docs/${SITE_I18N.language === "en" ? "en/gate.md#first-time-development-setup" : "zh/质量门禁.md#首次准备开发环境"}">首次开发环境准备</a>
                  安装框架开发所需的依赖和平台编译工具。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          Blender 自带 Python 并不保证你的终端中存在可直接运行的
          <code>python3</code>
          命令。复制工具无法启动时，先确认解释器；不要把这个问题误认为运行组件缺失。
        </p>
      </section>
      <section class="article-section">
        <h2 id="network">哪些地方需要联网</h2>
        <ul class="check-list">
          <li>
            <strong>本地界面：</strong
            >文件随插件交付，运行不需要常驻服务器。具体插件若依赖在线业务，另按业务要求联网。
          </li>
          <li>
            <strong>首次在线安装：</strong
            >显示缺失提示本身不联网，用户点击“下载并安装”后才请求组件。
          </li>
          <li>
            <strong>离线安装：</strong>提前取得匹配的运行组件
            ZIP，通过“本地安装包…”安装；安装过程不需要网络。
          </li>
          <li>
            <strong>兼容更新：</strong
            >只要 Blender 允许联网，已有可用组件均可检查更新，不受安装方式限制。相同安装包不重复提示；历史包没有组件版本时显示“未记录”，由用户选择是否安装兼容版本。检查不会自动下载安装。
          </li>
        </ul>
        <p>
          因此，“本地页面能离线使用”不等于“所有安装来源、插件业务都永不联网”。需要离线交付时，提前准备插件、匹配组件，以及业务用到的本地素材。
        </p>
      </section>
      <section class="article-section">
        <h2 id="preview">浏览器可见，还差哪一步</h2>
        <p>
          手册演示和普通浏览器预览可以检查颜色、布局和网页自身交互；它们不能证明
          Blender 通信、窗口拖动、透明命中、资源写回或本机运行组件正常。
        </p>
        <p>
          开发服务器和远程页面不提供 Blender
          通信桥。需要真实联动时，交付可加载的本地静态页面，并在 Blender
          中按${link("first-addon", SITE_I18N.text("首次制作教程"))}检查实际结果。
        </p>
        <p>
          遇到系统阻止程序运行或单位设备策略时，先查看明确提示并联系设备管理者，不以关闭系统保护作为常规安装步骤。
        </p>
      </section>
      <section class="article-section">
        <h2 id="next">条件符合后，准备材料</h2>
        <div class="reading-next">
          <a href="#/guide/obtain"
            ><span>下一步</span><strong>获取框架与准备环境 →</strong>
            <p>分清源码、模板与运行组件的用途和复制范围。</p></a
          >
          <a href="#/guide/runtime"
            ><span>已经拿到插件</span><strong>安装与检查运行组件 →</strong>
            <p>使用在线安装或本地 ZIP，检查真实窗口。</p></a
          >
        </div>
      </section>`;
  },
};
