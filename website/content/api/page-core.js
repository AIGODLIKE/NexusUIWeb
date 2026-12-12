"use strict";
const SITE_API_PAGE_CORE = {
  id: "api-page-core",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.pageDefinitions[name]);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="ready">取得接口与等待就绪</h2>
        <p>
          可信本地页面由宿主注入通信接口，无需从网络下载
          SDK。普通浏览器和开发服务器预览不具备 Blender
          通信能力；取得对象也不等于握手已经成功。
        </p>
        ${code(
          SITE_I18N.text("在页面的异步初始化函数中执行"),
          "javascript",
          "const webui = window.acquireNexusWebUI();\nconst info = await webui.ready();\n// info 是握手信息，不是另一个 SDK 对象。",
        )}${definition("WebUIReadyInfo")}
        <p>
          <code>window.whenNexusWebUIReady()</code> 同样返回准备信息。features
          是协商得到的功能集合，不是插件业务已经执行的证明。初始化调用方必须处理失败；不要访问内部全局对象。
        </p>
      </section>
      <section class="article-section">
        <h2 id="requests">参数、超时与错误</h2>
        ${definition("WebUIRequestOptions")}${definition(
          "WebUIError",
        )}${definition("WebUIJSONValue")}
        <p>
          timeoutMs 默认 5000 毫秒，是单次页面请求的等待预算，不是 Python
          任务的取消期限，也不是整段业务的总超时。就绪等待、重试与上传等步骤可能让总耗时更长。
        </p>
        <p>
          retryAttempts 用于支持重试的纯读取，传 0～3 的整数，默认额外尝试 2
          次。当前 state.get 与 state.describe
          在可重试错误上使用它；动作调用不会因此自动重发。连续失败时读取可能暂时被拒绝。
        </p>
        <p>
          通过 try/catch 或 Promise.catch 处理拒绝，保留
          code、message，以及存在时的 debugId。retryable
          不是“所有操作都能安全重做”的保证。写入超时或断线后，应先查询实际结果，避免重复创建、删除或导出。
        </p>
      </section>
      <section class="article-section">
        <h2 id="actions">action.call：调用插件动作</h2>
        ${code(
          SITE_I18N.text("公开调用形式"),
          "javascript",
          "await webui.action.call(name, payload, options);",
        )}
        <p>
          name 与 Python 登记名称完全一致；payload 可省略，省略时发送
          null，其他内容遵守 JSON 数据契约。返回 Promise，成功值是插件业务返回的
          JSON，不是固定的成功对象。
        </p>
        ${code(
          SITE_I18N.text("调用动作参考中登记的 echo 动作；output 为提示元素"),
          "javascript",
          'async function showEcho(output) {\n  const webui = window.acquireNexusWebUI();\n  try {\n    const result = await webui.action.call("plugin.my_addon.echo", {text: "你好"});\n    output.textContent = result && result.ok === true\n      ? result.text\n      : "动作已返回，请检查业务结果。";\n  } catch (error) {\n    output.textContent = `${error.code || "调用失败"}：${error.message}`;\n  }\n}',
        )}
        <p>
          业务返回 <code>{ok: false}</code> 不会自动变成 Promise
          拒绝；按该动作的约定判断。需要资源附件时使用
          action.callWithResource，完整文件流程见${link(
            "api-page-files",
            SITE_I18N.text("资源读取与文件工具"),
          )}；Python
          参数与上下文见${link("api-actions", SITE_I18N.text("动作与调用上下文"))}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="get">state.get 与 describe：单次查询</h2>
        ${code(
          SITE_I18N.text("公开调用形式"),
          "javascript",
          "const result = await webui.state.get(key, query, options);\nconst schema = await webui.state.describe(key, options);",
        )}${definition("WebUIStateGetResult")}
        <p>
          get 返回包含 canonicalKey 与 snapshot 的外层对象；列表数据位于
          <code>result.snapshot.items</code>，单项数据位于
          <code>result.snapshot.item</code>，空项可能是
          null。它不建立持续监听。snapshotRevision
          是宿主维护的快照版本，不应自行递增或当作业务计数。
        </p>
        <p>
          describe 查询可用状态描述；省略 key 或传 null 查询目录，指定 key
          查询该项描述，返回对象而非订阅句柄。使用实际描述确认查询能力，不能从
          TypeScript 中存在某个字段推断所有状态均接受它。
        </p>
        ${definition("WebUIStateQuery")}${definition("WebUIStateSortEntry")}
        <p>
          fields 选择字段，filter 提交筛选值，sort 可用字段名或方向对象，limit
          限制条数。当前自定义状态和下列内置状态均不接受
          cursor；id、ids、sceneId 等额外参数要按具体状态使用。Python
          自定义状态通用查询接受
          fields、filter、sort、limit；筛选排序由插件处理函数完成，详见${link(
            "api-state",
            SITE_I18N.text("状态声明与查询范围"),
          )}。
        </p>
        <p>
          stateRef 是部分 blender.*
          单次查询返回的不透明保护引用，不保证自定义状态返回它。需要带版本保护写入时，保留实际快照和对应引用，不拼接、猜测或永久缓存保护字段。
        </p>
      </section>
      <section class="article-section">
        <h2 id="blender">内置 Blender 状态与对象操作</h2>
        <p>
          以下状态由框架提供，不需要自行登记。未指定 sceneId / viewLayerId
          时，使用当前网页窗口绑定的 Blender
          上下文；这些标识应从实际状态取得，不使用对象名称或自行拼接的编号。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="内置状态"
        >
          <table>
            <thead>
              <tr>
                <th>状态</th>
                <th>结果与查询</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>blender.context</td>
                <td>
                  snapshot.item 包含 sceneId、viewLayerId、mode、windowId。
                </td>
              </tr>
              <tr>
                <td>blender.objects / blender.selection</td>
                <td>
                  snapshot.items 为当前视图层的对象列表或已选对象列表；默认返回
                  id、type，默认最多 100 项，可将 limit 设到 1000。
                </td>
              </tr>
              <tr>
                <td>blender.activeObject</td>
                <td>snapshot.item 为活动对象，无活动对象时为 null。</td>
              </tr>
              <tr>
                <td>blender.object</td>
                <td>
                  必须提供 id 或 ids。id 返回单对象；ids 返回
                  snapshot.item.items 批量列表，并可能包含 missingIds。ids 最多
                  1000 个，返回条数仍受 limit 约束。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          对象列表可按 type、visible、active、selected 筛选，按 id、type
          排序；name 必须通过 fields 显式请求，不是可排序字段。对象详情默认包括
          id、type、location、rotation、rotationMode、rotationEffective、scale、visible、selected；
          rotation 保留直接读取欧拉通道的弧度数组，对应变换接口的
          rotation_euler；rotationEffective 按当前 rotationMode
          返回三轴弧度（欧拉沿用自身轴序，四元数与轴角约定 XYZ），对应变换接口的
          rotation。列表受条数和消息大小限制，检查
          truncated，不能把列表长度当作全场景对象总数。
          单对象初次查询不存在会失败；已建立的详情订阅中对象随后删除，item
          可变为 null。
        </p>
        <p>
          <code>action.call("blender.object.select", payload)</code>
          取消目标视图层其他对象的选择，再选中并激活目标，返回 {id,
          selected:true}。
          <code>blender.object.delete</code> 删除对象及其在各集合中的链接，成功时返回 {id, deleted:true}。启用 Blender 全局撤销且撤销步数大于 0 时，每次成功删除都占一个独立撤销步骤。选择对象不会单独建立撤销步骤。删除前请在插件界面确认目标。
        </p>
        <p>
          两种内置动作都要求 payload 携带
          id、stateKey、canonicalKey，另带一次查询返回的 stateRef，
          或同一有效订阅的 subscriptionId 与 snapshotRevision。stateKey
          只能来自上述四种对象状态；
          目标必须实际出现在该快照中。来源过期或对象变化时重新读取并确认，不猜测保护字段，也不盲目重试删除。
          自定义 plugin.*
          动作的守卫格式另见${link("api-actions", SITE_I18N.text("动作状态守卫"), "guards")}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="subscribe">state.subscribe：持续快照与释放</h2>
        ${code(
          SITE_I18N.text("公开调用形式"),
          "javascript",
          "const handle = await webui.state.subscribe(key, query, (snapshot, meta) => {\n  // snapshot 可以为 null；先检查 meta.error。\n}, options);",
        )}${definition("WebUISubscriptionHandle")}${definition(
          "WebUISubscriptionMeta",
        )}
        <p>
          回调接收快照本身，不是 get 的外层结果。回调可能早于订阅 Promise
          返回，因此不要在首次回调中读取尚未赋值的
          handle。句柄就绪也不保证第一份快照已收到；getSnapshot() 在此时可能是
          null。
        </p>
        <p>
          meta.error
          表示订阅错误，应停止把旧数据当成最新。相同查询可能在内部共享订阅，组件仍需分别保存自己的句柄，卸载时释放自己的监听。优先
          <code>await handle.release()</code>；也可使用 unsubscribe 别名或
          <code>webui.state.unsubscribe(handle, options)</code
          >。传订阅标识字符串时必须明确其归属，避免误清理共享监听。
        </p>
        <p>
          调用声明了 state_guard_keys 的插件动作时，payload 中的 stateKey
          使用实际订阅的状态名，canonicalKey 与 subscriptionId
          取自当前句柄或该次回调的 meta，snapshotRevision
          取自对应快照。只有订阅无错误且这些值齐全时才允许提交；快照更新后同步更新守卫，不能把不同订阅的字段混在一起。需要资源写回时，还应携带该快照中的目标
          ID，见${link("api-actions", SITE_I18N.text("动作状态守卫"), "guards")}。
        </p>
        ${definition("WebUIReleasable")}${code(
          SITE_I18N.text("返回立即可用的清理函数，覆盖订阅尚未完成时卸载"),
          "javascript",
          'function mountPresets(output) {\n  const webui = window.acquireNexusWebUI();\n  let closed = false;\n  let handle = null;\n  const pending = webui.state.subscribe(\n    "plugin.my_addon.presets", null, (snapshot, meta) => {\n      if (closed) return;\n      output.textContent = meta.error\n        ? `${meta.error.code}：${meta.error.message}`\n        : snapshot ? `收到 ${snapshot.items.length} 项预设` : "正在读取……";\n    },\n  ).then(async (subscription) => {\n    if (closed) await subscription.release();\n    else handle = subscription;\n  });\n  // 页面中显示订阅或异步释放失败，不留下未处理的拒绝。\n  pending.catch((error) => {\n    if (!closed) output.textContent = `${error.code || "订阅失败"}：${error.message}`;\n  });\n  return async () => {\n    closed = true;\n    if (handle) {\n      const current = handle;\n      handle = null;\n      await current.release();\n    }\n    await pending;\n  };\n}',
        )}
        <p>
          上例配合 Python
          参考中的列表预设状态。调用方保存清理函数，在界面卸载时等待并处理清理失败；不再将失败写入已移除的控件。
        </p>
      </section>
      <section class="article-section">
        <h2 id="store">state.store：供页面读取的状态容器</h2>
        ${definition("WebUIStoreOptions")}${definition("WebUIStateStore")}
        <p>
          <code>webui.state.store(key, query, options)</code>
          同步返回容器，内部异步建立订阅。默认 shape 为 list；单项必须指定
          item，与 Python 状态形态对应。getSnapshot()
          总能读取当前容器状态，但初始 loading 为
          true，不能把初始空数据解释为宿主已返回空结果。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="状态容器的字段与操作"
        >
          <table>
            <thead>
              <tr>
                <th>接口或字段</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><code>loading / error</code></td>
                <td>
                  收到真实快照或错误后结束加载。发生错误时仍可能保留旧值，应同时检查
                  error。
                </td>
              </tr>
              <tr>
                <td><code>items / ids / entities</code></td>
                <td>
                  列表容器提供条目、有序标识及按标识访问的对象；另有 truncated
                  与 nextCursor。
                </td>
              </tr>
              <tr>
                <td><code>item</code></td>
                <td>单项容器提供对象或 null，不能按列表读取。</td>
              </tr>
              <tr>
                <td><code>subscribe(listener)</code></td>
                <td>
                  立即回调当前容器快照，之后通知变化；返回同步清理函数，仅移除这位监听者。
                </td>
              </tr>
              <tr>
                <td><code>select(selector, listener, equalityFn?)</code></td>
                <td>
                  立即计算选中值，之后在选中值或订阅元信息变化时回调；默认使用
                  Object.is 比较。
                </td>
              </tr>
              <tr>
                <td><code>dispose()</code></td>
                <td>同步释放整个容器及其监听；组件仅在拥有该容器时销毁它。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          等价内容会复用快照引用。不要直接修改快照或 entities
          中的对象；页面编辑值另存，确认后调用动作。临时断线不会把容器自动变成
          loading，页面还需监听连接状态并停用写入入口。前端框架接法留在${link(
            "api-adapters",
            SITE_I18N.text("前端适配参考"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="events">event.on 与 lifecycle.on：两类通知</h2>
        ${code(
          SITE_I18N.text("公开调用形式"),
          "javascript",
          'const eventHandle = await webui.event.on(name, (payload, meta) => {}, options);\nconst lifecycleHandle = webui.lifecycle.on("disconnected", (payload) => {});',
        )}${definition("WebUIEventMeta")}${definition(
          "WebUIEventHandle",
        )}${definition("WebUILifecycleHandle")}
        <p>
          插件事件接收实际 JSON 载荷；meta.dropped 为 true
          时，较旧通知被丢弃，需要重新查询业务事实。事件不回放历史，也不等于持久任务记录。event.on
          是异步订阅，释放也异步；lifecycle.on 是同步本地监听，release 返回
          {released}。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="连接信号"
        >
          <table>
            <thead>
              <tr>
                <th>接口或字段</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><code>ready</code></td>
                <td>
                  一次握手完成；监听不是历史回放，初始化仍应 await
                  ready()，不要只等通知。
                </td>
              </tr>
              <tr>
                <td><code>disconnected</code></td>
                <td>
                  当前连接断开，待处理请求失败；SDK
                  会尝试重连并恢复仍有效的状态与事件订阅。
                </td>
              </tr>
              <tr>
                <td><code>reconnected</code></td>
                <td>
                  恢复握手与活动订阅后通知；核对当前业务结果，不重复建立同一套监听，也不重放写入动作。
                </td>
              </tr>
              <tr>
                <td><code>stale / session_closed</code></td>
                <td>
                  旧文档或会话失效，原订阅终止；不能按普通暂时断线继续等待旧页面恢复。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          事件的发送与接收示例见${link(
            "api-events",
            SITE_I18N.text("事件与推送"),
          )}。通知回调应保持短小；异步业务自行处理拒绝，框架不会替回调等待业务结束。
        </p>
      </section>
      <section class="article-section">
        <h2 id="window">关闭当前窗口与页面级清理</h2>
        ${definition("WebUIWindowAPI")}${definition(
          "WebUIWindowCloseOptions",
        )}${definition("WebUIWindowCloseResult")}
        <p>
          <code>await webui.window.close({reason: "完成"})</code>
          请求关闭当前网页所在窗口，不是关闭任意窗口或退出 Blender。reason
          可省略；正常结果为 {closed:
          true}，失败通过拒绝报告。不要把旧页面关闭后可能来不及显示的提示作为唯一业务完成依据。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="按拥有者释放"
        >
          <table>
            <thead>
              <tr>
                <th>接口或字段</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><code>事件 / 状态句柄</code></td>
                <td>await handle.release()；仅释放该组件持有的订阅。</td>
              </tr>
              <tr>
                <td><code>连接监听</code></td>
                <td>handle.release()，同步返回释放结果。</td>
              </tr>
              <tr>
                <td><code>状态容器</code></td>
                <td>先移除自己的监听；容器归自己拥有时再 store.dispose()。</td>
              </tr>
              <tr>
                <td><code>变换手势</code></td>
                <td>结束或取消自己的操作，见变换交互参考。</td>
              </tr>
              <tr>
                <td><code>webui.dispose()</code></td>
                <td>
                  终止整个文档的共享通信对象；不适合作为单个组件的卸载操作，不会关闭
                  Blender 窗口。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          同页多处取得的是共享
          SDK。不要因为一个标签页区域切换就销毁整页连接。组件销毁时还应移除自己添加的
          DOM 监听、定时器与异步工作。
        </p>
      </section>`;
  },
};
