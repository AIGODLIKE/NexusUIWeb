"use strict";

const SITE_API_EVENTS = {
  id: "api-events",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.definitions[name]);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="choose">事件告诉页面“刚刚发生了什么”</h2>
        <p>
          一次任务完成、导入结果或轻量通知可以使用事件。需要后来打开的页面仍能读到当前值，应使用${link(
            "api-state",
            SITE_I18N.text("状态接口"),
          )}；需要页面请求
          Python
          并等待结果，应使用${link(
            "api-actions",
            SITE_I18N.text("动作接口"),
          )}。事件不代替持久状态或请求回复。
        </p>
      </section>
      <section class="article-section">
        <h2 id="emit">event.emit：发送插件事件</h2>
        ${definition("WebBridgeEvent")}
        <p>
          通过 <code>plugin.bridge().event.emit(name, payload)</code> 调用。name
          使用 plugin.* 名称，前后端完全一致；payload 默认 None，可以传 JSON
          数据。返回 None，不是接收人数，也不是页面已经显示的确认。
        </p>
        ${definition("WebEventPayload")}
        <p>
          不要在载荷中放 Blender
          对象、文件句柄或原始字节；需要图像与大文件时，先${link(
            "api-resources",
            SITE_I18N.text("发布资源引用"),
          )}。发送作用于当前插件客户端中已订阅该名称的文档，不是跨插件广播。
        </p>
        ${code(
          SITE_I18N.text("业务完成后调用；plugin 是已绑定客户端"),
          "python",
          'plugin.bridge().event.emit(\n    "plugin.my_addon.task_finished",\n    {"label": "预览准备完成", "count": 3},\n)',
        )}
      </section>
      <section class="article-section">
        <h2 id="receive">先订阅，再触发业务</h2>
        <p>
          事件面向当前订阅者排队，没有历史回放承诺。页面先建立订阅，然后允许用户触发对应任务，避免发送早于监听。若必须在重新打开后恢复结果，把结果放入状态，事件只做提示。
        </p>
        ${code(
          SITE_I18N.text("外部页面模块；mount 完成后再启用任务入口"),
          "javascript",
          'async function mountTaskNotice(output) {\n  const webui = window.acquireNexusWebUI();\n  const subscription = await webui.event.on(\n    "plugin.my_addon.task_finished",\n    (payload, meta) => {\n      if (meta.dropped) {\n        output.textContent = "部分通知已丢弃，请重新读取任务状态。";\n        return;\n      }\n      const label = payload?.label;\n      output.textContent = typeof label === "string" ? label : "任务状态已更新。";\n    },\n  );\n  return () => subscription.release();\n}',
        )}
        <p>
          调用方等待 mountTaskNotice
          完成，保存返回的清理函数，在该界面卸载时调用并处理清理失败。若卸载早于订阅完成，应在订阅成功后立即清理；不要直接丢弃这个尚未完成的
          Promise。完整连接状态与卸载处理见${link(
            "events",
            SITE_I18N.text("事件与连接状态教程"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="delivery">发送成功不等于业务验收成功</h2>
        <p>
          没有匹配订阅者时不会产生可见通知；窗口关闭、页面重载或连接中断也可能使旧文档不再接收。不要依赖事件作为必须到达的交付记录，也不要因发送未抛错就宣称任务结果已被用户看到。
        </p>
        <p>
          需要判断实际任务成功与否，由业务提供明确结果；事件中的自定义 ok
          字段也只是一份业务数据。高频进度值适合合并更新，当前值通常更适合用状态表达。
        </p>
      </section>
      <section class="article-section">
        <h2 id="cleanup">错误、名称与生命周期</h2>
        <p>
          名称不合法、载荷无法表达为
          JSON、客户端已释放等情况会失败，应保留原始错误用于排查。不要发送框架保留命名空间中的事件，或把插件事件伪装成连接
          ready、disconnected 等信号。
        </p>
        <p>
          Python 无需先登记某个事件处理函数；emit
          是发送操作。页面监听需要取消订阅；连接通知使用
          lifecycle.on，插件事件使用 event.on；两者返回的句柄均应在不再使用时
          release。插件停用时仍需清理自有任务与客户端。
        </p>
      </section>`;
  },
};
