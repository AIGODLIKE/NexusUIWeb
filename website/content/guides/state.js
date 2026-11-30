"use strict";

const SITE_GUIDE_STATE = {
  id: "state",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="declare">声明字段，再提供查询函数</h2>
        <p>
          状态表示“现在是什么”。下面在已导入 bpy
          的插件模块定义查询函数，再在绑定完成处登记一次；它返回当前场景的名称与帧，不修改场景。
        </p>
        ${code(
          SITE_I18N.text("模块中的查询函数"),
          "python",
          'def _scene_snapshot(query, context):\n    scene = bpy.context.scene\n    return {"name": scene.name, "frame": scene.frame_current}',
        )}
        <p>
          在 _get_plugin 中的 bind 成功后增加以下登记，不放在模块加载的顶层。
        </p>
        ${code(
          SITE_I18N.text("绑定后登记一次"),
          "python",
          '_plugin.bridge().state(\n    "plugin.my_addon.scene", _scene_snapshot, shape="item",\n    fields={"name": {"type": "string"}, "frame": {"type": "integer"}},\n)',
        )}
        <p>
          fields 必须声明每个返回字段的类型；列表用 shape="list"，单项用
          shape="item"。不要只换 shape 而不改变查询结果结构。
        </p>
      </section>
      <section class="article-section">
        <h2 id="read">读取一次，还是持续订阅</h2>
        ${code(
          SITE_I18N.text("外部页面脚本中的单次读取函数"),
          "javascript",
          'async function readScene(output) {\n  try {\n    const { snapshot } = await window.acquireNexusWebUI().state.get(\n      "plugin.my_addon.scene", null\n    );\n    output.textContent = snapshot?.item\n      ? `${snapshot.item.name} · 第 ${snapshot.item.frame} 帧` : "暂无数据";\n  } catch (error) {\n    output.textContent = `读取失败：${error.message || String(error)}`;\n  }\n}',
        )}
        <p>
          output 是页面已有的提示元素，在按钮事件或页面初始化中调用
          readScene(output)。单项读取 snapshot.item，列表读取
          snapshot.items；get 返回的是包含 snapshot
          的对象，不是直接返回业务数据。
        </p>
      </section>
      <section class="article-section">
        <h2 id="subscribe">组件显示时订阅，离开时释放</h2>
        <p>
          在外部脚本中定义 mountScene(output)。组件挂载时调用它并保存清理函数，卸载时调用并等待清理完成。即使组件在订阅建立前卸载，也要释放随后返回的句柄，并处理清理错误。
        </p>
        ${code(
          SITE_I18N.text("持续订阅与配对清理"),
          "javascript",
          'function mountScene(output) {\n  const webui = window.acquireNexusWebUI();\n  let active = true;\n  const pending = webui.state.subscribe("plugin.my_addon.scene", null, (snapshot, meta) => {\n    if (!active) return;\n    if (meta.error) {\n      output.textContent = `订阅读取失败：${meta.error.message}`;\n      return;\n    }\n    output.textContent = snapshot?.item\n      ? `${snapshot.item.name} · 第 ${snapshot.item.frame} 帧` : "暂无数据";\n  });\n  pending.catch((error) => {\n    if (active) output.textContent = `订阅读取失败：${error.message || String(error)}`;\n  });\n  return async function unmountScene() {\n    active = false;\n    const handle = await pending;\n    await webui.state.unsubscribe(handle);\n  };\n}',
        )}
        <p>
          持续面板用 subscribe(key, query, callback)，回调参数直接是快照。保存
          await subscribe
          返回的句柄；组件销毁或切换到不再使用此数据的页面时，await
          webui.state.unsubscribe(handle)。
        </p>
        <p>
          订阅建立也是异步过程。如果组件在等待时被移除，句柄返回后仍需释放，避免重新进入页面累积监听。整个页面真正结束才释放共用
          SDK。状态查询的参数与结果见${link("api-state", SITE_I18N.text("状态接口参考"))}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="invalidate">为什么数据变了，页面却没变</h2>
        ${code(
          SITE_I18N.text("放在实际业务变化通知处；_plugin 仍有效"),
          "python",
          '_plugin.bridge().state.invalidate("plugin.my_addon.scene")',
        )}
        <p>
          上面通知框架重新读取该状态。当前帧从 Blender
          时间轴变化时，你的插件需要在既有帧变化回调中发出通知，并在卸载时移除回调。只登记查询函数并不自动监听
          Blender。网页动作引发变化时，也可以通过动作的 invalidates 关联刷新。
        </p>
      </section>
      <section class="article-section">
        <h2 id="query">列表多时按需要查询</h2>
        <p>
          自定义 plugin.* 状态接受 fields、filter、sort 和 limit
          四类查询参数，不支持 cursor、offset 或 page
          分页。先声明允许筛选、排序的字段和数量上限，再由 Python
          查询函数完成实际筛选与排序；框架负责参数检查、字段投影和条数截取。
        </p>
        <p>
          列表可能被截断，不要把返回条数当作全部数据量。网页通用类型中的游标等其他字段只适用于明确支持它们的状态，具体范围见${link(
            "api-state",
            SITE_I18N.text("状态声明与查询范围"),
          )}。
        </p>
        <p>
          只有已声明的字段应返回给页面。敏感或大体量数据按实际用途选择，不把所有
          Blender 内部信息都塞进状态。并发状态保护返回 resync_required
          时，需要重新同步再判断是否重试，不能盲目重复修改动作。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">至少检查两个方向</h2>
        <ol class="article-steps">
          <li>打开页面，确认初始快照真实。</li>
          <li>通过网页动作修改，确认关联状态更新。</li>
          <li>通过 Blender 原有入口修改，确认变化通知也能更新。</li>
          <li>关闭并重开，确认没有重复回调，失效目标有清楚结果。</li>
        </ol>
      </section>`;
  },
};
