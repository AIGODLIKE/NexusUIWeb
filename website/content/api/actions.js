"use strict";

const SITE_API_ACTIONS = {
  id: "api-actions",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.definitions[name]);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="register">action：登记可由页面调用的操作</h2>
        <p>
          在 bind 成功后，通过
          <code>plugin.bridge()</code>
          取得通信对象，再登记一次动作。只有受信任的本地页面能调用；开发服务器或远程页面不会注入通信。完整步骤见${link(
            "actions",
            SITE_I18N.text("从界面调用 Python"),
          )}。
        </p>
        ${definition("WebBridge")}
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="动作登记参数"
        >
          <table>
            <thead>
              <tr>
                <th>参数</th>
                <th>含义与默认行为</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>name</td>
                <td>
                  必填，使用 plugin.* 名称，例如
                  plugin.my_addon.inspect；两端必须一致。名称不能用于冒充内置
                  blender.* 操作。
                </td>
              </tr>
              <tr>
                <td>handler</td>
                <td>
                  处理函数；传入函数时登记并返回原函数，省略时返回装饰器。登记结果不是本次动作的执行结果。
                </td>
              </tr>
              <tr>
                <td>invalidates</td>
                <td>
                  默认空元组。成功完成协议调用后，使这些本客户端 plugin.*
                  状态失效，以便重新生成订阅快照。
                </td>
              </tr>
              <tr>
                <td>permissions</td>
                <td>
                  默认包含
                  nexus_web.action.plugin.call。需要消费网页上传资源时，另外声明
                  nexus_web.resource.write；权限列表是替换值，不是自动追加。
                </td>
              </tr>
              <tr>
                <td>state_guard_keys</td>
                <td>
                  默认空元组。非空时限制操作必须基于指定 plugin.*
                  状态的有效订阅快照，详见下面的状态守卫。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          同名动作重复登记会失败。不要在每次按钮点击或开窗时重新登记；需更换处理函数时，先移除原登记，再登记新函数。
        </p>
      </section>
      <section class="article-section">
        <h2 id="handler">处理函数：输入、返回与运行位置</h2>
        ${definition("WebBridgeActionHandler")}
        <p>
          函数接收两个位置参数 <code>(payload, context)</code>。payload
          是页面传来的 JSON
          数据，不保证是字典；先检查结构、类型和业务范围，再操作数据。context
          不是 bpy.context。回调在 Blender
          主线程同步执行，不能返回协程或在其中做长时间阻塞工作。
        </p>
        ${definition("WebJSONValue")}
        <details>
          <summary>查看 JSON 标量类型</summary>
          ${definition("WebJSONScalar")}
        </details>
        <p>
          结果只能包含字符串、有限数字、布尔值、None、列表和字符串键字典。不要返回
          Blender
          对象、向量、Path、bytes、集合或协程；二进制内容通过${link(
            "api-resources",
            SITE_I18N.text("资源引用"),
          )}传递。JSON
          中的 null 对应 Python 的 None。
        </p>
        ${code(
          SITE_I18N.text("绑定后调用一次；只回显文本，不修改场景"),
          "python",
          'from .nexus_web import WebBridgeContext, WebJSONValue, WebPlugin\n\ndef echo_text(payload: WebJSONValue, context: WebBridgeContext) -> WebJSONValue:\n    if not isinstance(payload, dict):\n        return {"ok": False, "message": "请输入文本参数。"}\n    text = payload.get("text")\n    if not isinstance(text, str) or len(text) > 200:\n        return {"ok": False, "message": "文本须为 200 字以内的字符串。"}\n    return {"ok": True, "text": text}\n\ndef setup_actions(plugin: WebPlugin) -> None:\n    plugin.bridge().action("plugin.my_addon.echo", echo_text)',
        )}
        <p>
          将 my_addon 替换为本插件的名称并同步修改页面调用。装饰器写法也可使用
          <code>@bridge.action("plugin.my_addon.echo")</code
          >；选择一种登记方式，不要对同一动作使用两种方式重复登记。
        </p>
      </section>
      <section class="article-section">
        <h2 id="context">WebBridgeContext：本次调用来自哪里</h2>
        ${definition("WebBridgeContext")}
        <ul class="check-list">
          <li>
            origin：本次调用的页面来源标识，用于理解上下文，不是用户身份。
          </li>
          <li>
            user_initiated：公开上下文标志，默认
            True；不能将它当作插件业务授权或真实鼠标点击的独立证明。
          </li>
          <li>
            window_key：可选真实窗口键；多窗口业务使用它确定当前实例，不靠当前选中窗口猜测。
          </li>
          <li>
            resource：本次动作的上传资源接收入口，普通业务不需要手动构造。
          </li>
        </ul>
        <p>
          类型定义中的默认资源工厂不提供真实接收能力，必须使用框架传入的
          context。不要保存它供另一次操作复用。
        </p>
      </section>
      <section class="article-section">
        <h2 id="results">业务结果与调用失败分开判断</h2>
        <p>
          页面用 <code>await webui.action.call(name, payload)</code> 得到 Python
          的返回值。函数正常返回
          <code>{"ok": False}</code>
          仍是一次成功的协议调用：页面必须检查业务字段，配置的 invalidates
          仍可能执行。函数抛错、未登记、权限不足或连接失效则按调用失败处理。
        </p>
        ${code(
          SITE_I18N.text("从已有按钮事件调用；output 为页面提示元素"),
          "javascript",
          'async function echoFromClick(output) {\n  try {\n    const webui = window.acquireNexusWebUI();\n    const result = await webui.action.call("plugin.my_addon.echo", { text: "你好" });\n    output.textContent = result.ok ? result.text : result.message;\n  } catch (error) {\n    output.textContent = `调用失败：${error.message || String(error)}`;\n  }\n}',
        )}
        <p>
          动作本身不承诺 Blender
          撤销，也不会自动撤销处理函数出错前已经完成的修改。场景操作应沿用插件自身的撤销和错误处理设计；变换交互另见${link(
            "transform",
            SITE_I18N.text("拖动数值与撤销"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="guards">状态守卫：避免根据旧列表写错对象</h2>
        <p>
          声明 state_guard_keys 后，页面载荷需要包含匹配订阅的
          stateKey、canonicalKey、subscriptionId 和
          snapshotRevision。它们来自当前实际订阅，不手写版本号，也不把一次性查询的
          stateRef 当作自定义插件订阅守卫。
        </p>
        <p>
          同时声明资源写权限时，还必须携带 targetId、targetIds 或
          targetRef.id(s)，目标须属于守卫快照中的成员
          ID。快照过期或目标不匹配时，处理函数不会执行，页面应重新取得状态、让用户确认目标，而不是删除守卫参数强行重试。
        </p>
        <p>
          真实资源写回仍由插件确认目标存在、类型与业务条件正确；守卫不能代替业务校验。网页侧字段的取得方式见${link(
            "api-page-core",
            SITE_I18N.text("持续快照与释放"),
            "subscribe",
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="resource">接收一次性上传资源</h2>
        ${definition("WebBridgeActionResource")}
        ${definition("WebTakenResource")}
        <p>
          页面通过 callWithResource 上传后，payload 的 resourceId
          是接收键；处理函数调用
          context.resource.take(resourceId)。只有声明资源写权限的动作可以消费，且必须属于当前动作来源，不能传任意磁盘路径。
        </p>
        <p>
          成功返回对象包含 resource_id、临时
          path、mime、byte_length。同一资源只能成功 take
          一次，处理函数结束后框架清理暂存文件。需要内容时在回调内读完或写入业务目标，不把临时路径交给稍后运行的任务。格式、大小和目标校验仍不可省略，见${link(
            "api-resources",
            SITE_I18N.text("资源与文件配置"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="cleanup">移除登记与清理</h2>
        <p>
          <code>bridge.remove_action(name)</code> 移除本客户端的指定动作，返回
          None。它不会撤销已经完成的业务修改。<code>bridge.dispose()</code>
          清理本通信对象的登记；整个插件停用时使用${link(
            "api-entry",
            SITE_I18N.text("客户端释放流程"),
          )}，不要只清通信而遗留窗口。
        </p>
        <p>
          Python
          登记失败应保留实际异常；网页调用失败显示可理解的原因。内置动作和插件自定义动作的错误类型不应靠匹配中文文本推断。
        </p>
      </section>`;
  },
};
