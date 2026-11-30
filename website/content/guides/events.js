"use strict";

const SITE_GUIDE_EVENTS = {
  id: "events",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="choose">事件适合提示发生了什么</h2>
        <p>
          “导出刚刚完成”适合事件，“当前导出进度为多少”适合状态。事件不是可随时重读的数据表；新打开页面应通过状态查询当前事实。不要仅靠最后一次事件恢复完整业务。
        </p>
      </section>
      <section class="article-section">
        <h2 id="send">由实际业务完成位置发送</h2>
        ${code(
          SITE_I18N.text("Python；plugin 是已绑定句柄"),
          "python",
          'plugin.bridge().event.emit("plugin.my_addon.job_done", {"name": "导出"})',
        )}
        <p>
          这行放在真实任务完成的路径中，不放在页面加载或任务刚开始时。事件载荷同样使用
          JSON 兼容数据；发送通知不会替你执行后台任务。
        </p>
      </section>
      <section class="article-section">
        <h2 id="receive">接收时保存订阅句柄</h2>
        <p>
          在外部脚本中订阅事件，用 output 显示状态。调用者保存订阅句柄，组件卸载时执行 await handle.release()。
        </p>
        ${code(
          SITE_I18N.text("事件订阅函数"),
          "javascript",
          'async function listenForCompletion(output) {\n  const webui = window.acquireNexusWebUI();\n  return await webui.event.on("plugin.my_addon.job_done", (payload, meta) => {\n    output.textContent = meta.dropped\n      ? "部分通知已丢弃，请重新读取任务状态。"\n      : `${payload.name}已完成。`;\n  });\n}',
        )}
        <p>
          调用函数时处理订阅失败；如果等待句柄期间组件已销毁，返回后也要释放。meta.dropped
          表示有较旧通知被丢弃，应读取实际状态，不把通知数量当作任务总数。
        </p>
      </section>
      <section class="article-section">
        <h2 id="connection">连接建立与业务完成是两回事</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="生命周期信号"
        >
          <table>
            <thead>
              <tr>
                <th>信号</th>
                <th>页面应如何理解</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>ready</td>
                <td>连接准备完成，仍需读取业务数据。</td>
              </tr>
              <tr>
                <td>stale</td>
                <td>当前会话信息已失效，不能继续把旧数据显示为最新。</td>
              </tr>
              <tr>
                <td>disconnected</td>
                <td>连接断开，保留说明，暂停依赖连接的操作。</td>
              </tr>
              <tr>
                <td>reconnected</td>
                <td>连接恢复，核对当前状态再继续。</td>
              </tr>
              <tr>
                <td>session_closed</td>
                <td>当前会话关闭，结束对应交互与监听。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          通过 webui.lifecycle.on 登记，返回的句柄用 release
          清理。不要在每次恢复时不加区分地再登记同一套页面监听。
        </p>
      </section>
      <section class="article-section">
        <h2 id="ready">正确取得 SDK</h2>
        ${code(
          SITE_I18N.text("可信本地页面的连接入口"),
          "javascript",
          "const webui = window.acquireNexusWebUI();\nawait webui.ready();",
        )}
        <p>
          上面可放入已有初始化异步函数并处理失败。whenNexusWebUIReady
          完成时返回的是准备信息，不是 SDK；不要从它的返回值调用 action 或
          state。普通浏览器和开发服务器没有这套桥，见${link(
            "page-resources",
            SITE_I18N.text("本地页面限制"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">检查关闭与恢复边界</h2>
        <ul class="check-list">
          <li>真实任务完成后才出现通知；任务失败显示失败。</li>
          <li>重新打开页面能通过状态得到当前结果，不等待下一次事件才显示。</li>
          <li>组件重复进入不重复弹出同一条通知。</li>
          <li>
            连接断开时不自动重发有副作用的动作；需要重启时保存工作并正常重启。
          </li>
        </ul>
      </section>`;
  },
};
