"use strict";

const SITE_GUIDE_LIFECYCLE = {
  id: "lifecycle",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="roles">四个步骤各负责什么</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="生命周期"
        >
          <table>
            <thead>
              <tr>
                <th>步骤</th>
                <th>作用</th>
                <th>常见误解</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>登记</td>
                <td>让内嵌框架参与运行服务协调</td>
                <td>导入框架不等于已经登记。</td>
              </tr>
              <tr>
                <td>绑定</td>
                <td>取得本插件的客户端句柄和资源根</td>
                <td>绑定不等于打开窗口。</td>
              </tr>
              <tr>
                <td>打开</td>
                <td>把声明的页面显示到有效编辑器区域</td>
                <td>声明尺寸和页面本身不会开窗。</td>
              </tr>
              <tr>
                <td>释放与取消登记</td>
                <td>清理本客户端，再退出框架协调</td>
                <td>关闭一个窗口不等于释放整个插件。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="order">启用与停用的顺序</h2>
        <p>
          模板采用按需绑定：启用插件先登记框架与界面入口，第一次执行入口时才绑定和登记动作。多个按钮复用同一句柄；不要每次点击都创建客户端。
        </p>
        ${code(
          SITE_I18N.text("生命周期顺序示意"),
          "text",
          SITE_I18N.text("启用：登记框架 → 登记操作器与面板\n首次操作：绑定客户端 → 登记动作 / 状态 → 打开窗口\n继续使用：复用句柄与固定窗口标识\n停用：移除入口和自有回调 → 释放客户端 → 取消框架登记"),
        )}
        <p>
          可复制的完整实现以${link(
            "first-addon",
            SITE_I18N.text("第一个插件的完整源码"),
          )}为准。已有插件应将步骤合并到原有登记函数中，不另建互不知情的两套入口。
        </p>
      </section>
      <section class="article-section">
        <h2 id="ownership">谁创建的内容，谁负责清理</h2>
        <ul class="check-list">
          <li>
            Python 插件自行移除登记过的菜单、快捷键、定时器、处理器和业务订阅。
          </li>
          <li>
            客户端 dispose
            用于释放本客户端窗口与通信资源；不要用它代替自有业务清理。
          </li>
          <li>
            页面中已经不使用的状态、事件订阅要释放；路由切换后不应留下重复监听。
          </li>
          <li>
            只有整个页面不再使用 SDK 时才 dispose
            SDK；关闭一个组件不要销毁所有组件共用的连接。
          </li>
        </ul>
      </section>
      <section class="article-section">
        <h2 id="multiple">多个插件各自内嵌，共享运行服务</h2>
        <p>
          每个插件保留自己的框架副本和身份。运行服务会按框架规则协调负责人；插件作者不应依赖谁先启用、哪个插件名称排序靠前，也不应读取其它插件的内部资源。
        </p>
        <p>
          同一个插件确实需要独立客户端时才使用不同
          client_key。普通单窗口工具保留默认客户端即可。窗口存储隔离与多实例见${link(
            "windows",
            SITE_I18N.text("窗口的位置、尺寸与开关"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="restart">磁盘更新后为什么还要重启</h2>
        <p>
          替换磁盘文件不会自动替换已经加载的运行服务。当前不支持热替换；提示需要重启时，先保存工作，关闭
          Blender，再启动验证。身份冲突不是普通刷新问题，需要先核对来源，不能反复开关窗口来掩盖。
        </p>
        <p>
          检查清理时，停用再正常启动应没有重复入口；这项真实结果与源码顺序检查是两种证据。进一步见${link(
            "compatibility",
            SITE_I18N.text("框架更新与多插件共存"),
          )}。
        </p>
      </section>`;
  },
};
