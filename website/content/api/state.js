"use strict";

const SITE_API_STATE = {
  id: "api-state",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.definitions[name]);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="declare">state：声明可查询的数据</h2>
        <p>
          状态用于回答“现在是什么”，页面可读取一次或持续订阅。绑定后用
          <code>plugin.bridge().state</code>
          登记，回调负责读取当前数据。步骤教程见${link(
            "state",
            SITE_I18N.text("让界面跟随数据变化"),
          )}。
        </p>
        ${definition("WebBridgeState")}
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="状态声明参数"
        >
          <table>
            <thead>
              <tr>
                <th>参数</th>
                <th>含义和限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>key、handler</td>
                <td>
                  plugin.* 状态名与同步查询函数。省略 handler
                  返回装饰器，传入时登记并返回原函数。同一客户端不能重复登记同一个
                  key。
                </td>
              </tr>
              <tr>
                <td>shape</td>
                <td>
                  默认 item，表示单项；list 表示列表。影响网页从 snapshot.item
                  还是 snapshot.items 读取数据。
                </td>
              </tr>
              <tr>
                <td>fields</td>
                <td>
                  签名虽然为
                  None，实际必须声明非空字段表；不要省略。建议为每个字段明确
                  type。
                </td>
              </tr>
              <tr>
                <td>default_fields</td>
                <td>
                  默认空元组，查询省略字段时使用全部已声明字段；提供时只能引用已声明字段。
                </td>
              </tr>
              <tr>
                <td>filterable、sortable</td>
                <td>
                  默认空元组，表示不接受对应查询字段。声明只是允许传入，不会替业务执行筛选与排序。
                </td>
              </tr>
              <tr>
                <td>default_limit、max_limit</td>
                <td>
                  默认均为 None；提供时必须是正整数，default_limit 不得超过
                  max_limit。请求超过 max_limit 会失败，不是静默截断为上限。
                </td>
              </tr>
              <tr>
                <td>permissions、sensitivity</td>
                <td>
                  默认权限 nexus_web.state.plugin.read，敏感度
                  safe_metadata；含用户内容时如实声明
                  user_content，不能用错误标记绕过既有权限。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="fields">字段表与相关类型</h2>
        ${definition("WebStateFieldType")}
        <p>
          fields 是“字段名 → 字段说明”的字典，不是数据本身。type
          支持字符串、数字、整数、布尔值、对象、数组和 null；nullable
          描述是否允许空值，enum 是允许的标量值元组。permissions 与 sensitivity
          可为字段单独声明；类型信息不代替回调中的业务校验。
        </p>
        ${code(
          SITE_I18N.text("字段表示例"),
          "python",
          'fields = {\n    "id": {"type": "string"},\n    "name": {"type": "string"},\n    "selected": {"type": "boolean"},\n    "note": {"type": "string", "nullable": True, "sensitivity": "user_content"},\n}',
        )}
        <details>
          <summary>查看字段、形态与敏感度定义</summary>
          ${definition("WebStateFieldSchema")}${definition(
            "WebStateShape",
          )}${definition("WebStateSensitivity")}
        </details>
        <p>
          用普通字典描述状态字段，无需实例化 WebStateFieldSchema。ForwardRef 表示延迟解析的类型，NotRequired 表示可以省略该字段。
        </p>
      </section>
      <section class="article-section">
        <h2 id="query">回调收到的查询与上下文</h2>
        ${definition("WebStateHandler")} ${definition("WebStateQuery")}
        ${definition("WebStateContext")}
        <p>
          回调签名为 (query, context)。query.fields 是已归一化的字段元组；filter
          是允许筛选字段及其值的映射；sort 为排序条件元组；limit
          是本次条数限制；raw
          是规范化后的查询映射，不是任意额外请求数据。context 提供 origin 和可选
          window_key，不是 bpy.context。
        </p>
        <p>
          插件状态的公开通用查询键只有 fields、filter、sort、limit，没有
          offset、page 或 cursor 分页参数。sort 元素可以是已声明字段名，或含
          field 与 direction（asc /
          desc）的对象。查询未知字段、未允许的筛选排序字段或超限条数会失败。
        </p>
        <p>
          <strong>实际筛选和排序由回调完成。</strong
          >框架会做查询检查、返回字段投影和列表 limit 截取，但不会代替回调按
          filter 筛选、按 sort
          排序。先处理数据顺序，再返回列表，不能提前截断导致结果不正确。
        </p>
      </section>
      <section class="article-section">
        <h2 id="result">返回什么：item 与 list</h2>
        <p>
          item 可返回一个对象，或返回带 item 字段的对象；list
          可返回对象列表，或带 items 列表的对象。空列表返回 []，没有单项可返回
          None。内容必须是 JSON 数据，不能返回 Blender 对象或生成器。
        </p>
        <p>
          框架将结果组织为快照，按请求 fields 选取对象字段；列表超过 limit
          时只保留前面的项，并可标记 truncated。列表里的字符串 id 可生成成员
          ID，用于关联状态来源；需要基于列表操作对象时，声明并返回稳定的 id。
        </p>
        ${code(
          SITE_I18N.text("独立只读示例；绑定后调用 setup_state 一次"),
          "python",
          'from .nexus_web import WebPlugin, WebStateQuery, WebStateContext, WebJSONValue\n\n_ROWS = [\n    {"id": "draft", "name": "草稿", "selected": False},\n    {"id": "final", "name": "定稿", "selected": True},\n]\n\ndef list_presets(query: WebStateQuery, context: WebStateContext) -> WebJSONValue:\n    rows = [dict(row) for row in _ROWS]\n    if "selected" in query.filter:\n        selected = query.filter["selected"]\n        if not isinstance(selected, bool):\n            raise ValueError("selected must be a boolean")\n        rows = [row for row in rows if row["selected"] == selected]\n    for order in reversed(query.sort):\n        if isinstance(order, str):\n            field, descending = order, False\n        elif isinstance(order, dict):\n            field = order["field"]\n            descending = order["direction"] == "desc"\n        else:\n            raise ValueError("Invalid sort entry")\n        if field != "name":\n            raise ValueError("Only name sorting is supported")\n        rows.sort(key=lambda row: row["name"], reverse=descending)\n    return rows\n\ndef setup_state(plugin: WebPlugin) -> None:\n    plugin.bridge().state(\n        "plugin.my_addon.presets", list_presets, shape="list",\n        fields={"id": {"type": "string"}, "name": {"type": "string"},\n                "selected": {"type": "boolean"}},\n        filterable=("selected",), sortable=("name",),\n        default_limit=20, max_limit=100,\n    )',
        )}
        <p>
          这份示例读取插件自有的两条演示记录，不改变
          Blender。示例名称、字段及页面调用须对应；回调不手动包一层
          snapshot，网页读取时才从框架结果中取 snapshot。
        </p>
        ${code(
          SITE_I18N.text("外部页面脚本；放在现有异步读取流程中"),
          "javascript",
          'const webui = window.acquireNexusWebUI();\nconst { snapshot } = await webui.state.get("plugin.my_addon.presets", {\n  fields: ["id", "name", "selected"],\n  filter: { selected: true },\n  sort: [{ field: "name", direction: "asc" }],\n  limit: 20,\n});\n// Render snapshot.items in your existing view.',
        )}
      </section>
      <section class="article-section">
        <h2 id="invalidate">invalidate：数据变化后通知重读</h2>
        <p>
          <code>bridge.state.invalidate(key)</code> 返回
          None。先完成业务数据变化，再通知对应
          key；同一动作完成后自动刷新可通过动作的 invalidates 声明关联。Blender
          里发生变化并不自动使插件自定义状态失效，需要接入本插件已有的变化通知。
        </p>
        <p>
          invalidate
          不返回新快照，也不保证每次调用都产生一次通知：投影内容未变化时可以不推送；隐藏页面可能延后收敛。snapshotRevision
          由框架管理，不能自行递增或用本地时间代替。
        </p>
        <p>
          查询回调保持只读，不在每次重读时创建或修改场景。反复 invalidate
          与回调相互触发会造成无意义的刷新，先找真实的数据变化入口。
        </p>
      </section>
      <section class="article-section">
        <h2 id="cleanup">错误与订阅清理</h2>
        <p>
          缺字段、重复 key
          属于登记错误；非法查询、权限不足、未知状态属于查询失败；回调抛错或返回不支持的结果会让页面读取失败。不要用空列表代替所有异常，否则用户无法区分“没有数据”和“读取出错”。
        </p>
        <p>
          页面不再使用订阅时调用
          state.unsubscribe；异步订阅尚未建立就离开页面时，也要在建立完成后释放，具体示例见${link(
            "state",
            SITE_I18N.text("订阅生命周期"),
          )}。Python
          的公开 WebBridgeState 没有逐项 remove
          方法，不调用内部移除入口；整个通信或客户端释放时清理登记。
        </p>
      </section>`;
  },
};
