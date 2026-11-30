"use strict";

const SITE_GUIDE_ACTIONS = {
  id: "actions",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="prepare">沿用第一个插件的绑定位置</h2>
        <p>
          本篇以${link("first-addon", SITE_I18N.text("起步教程"))}为基础。Python 已导入
          bpy，_get_plugin
          已负责按需绑定。下面示例增加一个只读动作，按对象名称查询类型，不修改场景。动作名中的
          my_addon 应改成你的实际插件标识，两端保持一致。
        </p>
      </section>
      <section class="article-section">
        <h2 id="python">在模块中定义处理函数</h2>
        ${code(
          SITE_I18N.text("插件业务模块"),
          "python",
          'def _inspect_object(payload, context):\n    name = payload.get("name") if isinstance(payload, dict) else None\n    if not isinstance(name, str) or not name.strip():\n        return {"ok": False, "message": "请输入对象名称。"}\n    obj = bpy.context.scene.objects.get(name)\n    if obj is None:\n        return {"ok": False, "message": "当前场景没有这个对象。"}\n    return {"ok": True, "name": obj.name, "type": obj.type}\n',
        )}
        <p>
          在 _get_plugin 的 bind
          成功后登记一次；不要把登记放入页面每次点击路径，也不要覆盖已有动作。
        </p>
        ${code(
          SITE_I18N.text("绑定后增加这一行"),
          "python",
          '_plugin.bridge().action("plugin.my_addon.inspect_object", _inspect_object)',
        )}
      </section>
      <section class="article-section">
        <h2 id="page">页面按钮发出请求并显示结果</h2>
        <p>
          在页面中添加对象名称输入框、读取按钮和结果区域。将按钮逻辑放在同目录的 inspect.js，保留关闭和拖动脚本。
        </p>
        ${code(
          SITE_I18N.text("网页控件"),
          "html",
          SITE_I18N.text('<label>对象名称 <input id="object-name" type="text"></label>\n<button id="inspect" type="button">读取对象</button>\n<p id="inspect-result" role="status"></p>\n<script src="inspect.js"></script>'),
        )}${code(
          "inspect.js",
          "javascript",
          'const button = document.getElementById("inspect");\nconst input = document.getElementById("object-name");\nconst output = document.getElementById("inspect-result");\nbutton.addEventListener("click", async () => {\n  button.disabled = true;\n  try {\n    const result = await window.acquireNexusWebUI().action.call(\n      "plugin.my_addon.inspect_object", { name: input.value }\n    );\n    output.textContent = result.ok\n      ? `${result.name}：${result.type}` : result.message;\n  } catch (error) {\n    output.textContent = `读取失败：${error.message || String(error)}`;\n  } finally {\n    button.disabled = false;\n  }\n});',
        )}
      </section>
      <section class="article-section">
        <h2 id="contract">参数与执行条件需要由插件判断</h2>
        <p>
          context 携带调用来源、用户触发信息和窗口标识，不是
          bpy.context。修改场景前还需检查模式、目标是否仍存在以及原业务的权限或选择条件。不要把网页给出的名称、数值或“成功”字段直接当成事实。
        </p>
        <p>
          动作回传只使用 JSON
          兼容数据。业务失败返回明确原因；未预期的异常不要吞掉或伪造成功。页面异步调用应捕获失败并恢复按钮可用。
        </p>
      </section>
      <section class="article-section">
        <h2 id="refresh">修改动作要连接状态刷新</h2>
        <p>
          若动作确实改变了已发布状态，登记动作时通过
          invalidates=("plugin.my_addon.objects",)
          声明影响的状态，动作成功后框架会让它刷新；也可在实际变化通知处手动
          invalidate。状态必须先按自己的字段结构登记，见${link(
            "state",
            SITE_I18N.text("让界面跟随数据变化"),
          )}。
        </p>
        <p>
          本篇只读动作不需要刷新或撤销。要做可撤销变换，请先看${link(
            "transform",
            SITE_I18N.text("拖动数值与撤销"),
          )}，不能把普通
          action 当成自动撤销事务。
        </p>
      </section>
      <section class="article-section">
        <h2 id="accept">用三个输入验收</h2>
        <ul class="check-list">
          <li>输入当前场景存在的对象名称，应显示实际名称与类型。</li>
          <li>输入不存在的名称或空白，应说明原因，按钮仍可再次使用。</li>
          <li>
            让动作名故意不匹配仅用于临时排查时，应看到调用失败；恢复正确名称后再交付。
          </li>
        </ul>
        <p>
          脚本文件需加入插件打包清单；普通浏览器中没有 Blender
          通信，不能直接验收这次读取。
        </p>
      </section>`;
  },
};
