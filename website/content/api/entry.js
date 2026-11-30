"use strict";

const SITE_API_ENTRY = {
  id: "api-entry",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.definitions[name]);
    return /* HTML */ SITE_I18N.template` <section class="article-section">
        <h2 id="start">先确定调用位置</h2>
        <p>
          这些接口由插件的 Python
          代码调用。导入使用插件内的相对路径；导入框架本身不会启动运行组件。首次制作先阅读${link(
            "first-addon",
            SITE_I18N.text("完整起步教程"),
          )}，本页适合写代码时查参数和结果。
        </p>
        ${code(
          SITE_I18N.text("插件入口中的导入"),
          "python",
          "from .nexus_web import (\n    bind, register_provider, unregister_provider,\n    probe_web_runtime_availability, require_web_runtime_available,\n    WebOperationError,\n)\nfrom .nexus_web import web",
        )}
        <ol class="article-steps">
          <li>启用插件时登记框架副本，再登记自有操作器与面板。</li>
          <li>用户打开工具时，按需绑定客户端，并登记动作和状态。</li>
          <li>使用同一个客户端打开窗口、查询状态和处理通信。</li>
          <li>停用时移除自有入口与回调，释放客户端，再取消框架登记。</li>
        </ol>
        <p>
          公开定义中的
          <code>self</code>
          表示返回对象上的方法，调用时不传入它。类型注解中的引号是 Python
          的延迟类型写法；定义展示用于查阅，不是可以整段执行的插件代码。
        </p>
      </section>
      <section class="article-section">
        <h2 id="provider">登记与取消登记</h2>
        ${definition("register_provider")}
        <p>
          无参数、无返回数据。在插件
          <code>register()</code>
          中调用，让这份框架参与运行服务协调。重复登记是幂等的，但不会清空已有错误。登记不等于开窗，也不保证下一行立即可以绑定：冷启动协调尚未稳定时，绑定会给出可重试的公开错误。
        </p>
        ${definition("unregister_provider")}
        <p>
          在插件
          <code>unregister()</code>
          中调用；之前先释放本插件全部客户端。本副本若仍服务其它插件，取消登记可能被拒绝，应保留并呈现实际错误，不能把异常吞掉后宣称退出成功。不要自行选择、接管或关闭其它插件的运行服务。
        </p>
        <p>
          完整的登记结构与失败处理沿用${link(
            "first-addon",
            SITE_I18N.text("起步模板"),
          )}；不要增加固定等待时间来猜测服务已经就绪。
        </p>
      </section>
      <section class="article-section">
        <h2 id="bind">bind：取得插件客户端</h2>
        ${definition("bind")}
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="绑定参数"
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
                <td><code>plugin_id</code></td>
                <td>
                  使用非空且稳定的插件标识。起步模板使用 nexus_starter；改名时同步更新所有引用。也可以在插件根入口使用 __package__。选择一种方式并在插件内保持一致。
                </td>
              </tr>
              <tr>
                <td><code>root</code></td>
                <td>
                  可选路径或字符串，默认
                  None；作为本客户端的默认资源根。建议和模板一样明确传入插件根目录。页面声明可以指定自己的根目录。
                </td>
              </tr>
              <tr>
                <td><code>client_key</code></td>
                <td>
                  默认
                  None，归一化后使用插件身份。只有确实需要独立客户端时才指定不同值。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          返回
          <code>WebPlugin</code
          >。同一副本中，同一插件、客户端与资源根的有效绑定会复用现有句柄；同一身份却换资源根会报错。不能靠更换客户端键绕过窗口归属或更新已经加载的框架。
        </p>
        ${code(
          SITE_I18N.text("在插件根入口中按需绑定"),
          "python",
          "from pathlib import Path\nfrom .nexus_web import bind, WebPlugin\n\n_plugin: WebPlugin | None = None\n\ndef get_plugin() -> WebPlugin:\n    global _plugin\n    if _plugin is None or _plugin.disposed:\n        _plugin = bind(__package__, root=Path(__file__).resolve().parent)\n    return _plugin",
        )}
        <p>
          在插件根入口的生命周期中绑定客户端。尚未登记、服务启动中、身份或根目录冲突、原服务失效都可能导致绑定失败。请在调用入口显示错误和处理提示。
        </p>
      </section>
      <section class="article-section">
        <h2 id="client">WebPlugin：可以使用哪些成员</h2>
        ${definition("WebPlugin")}
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="客户端成员"
        >
          <table>
            <thead>
              <tr>
                <th>成员</th>
                <th>用途</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><code>plugin_id / client_key / root</code></td>
                <td>
                  只读身份与资源根；root 可以为 None。不是随时可改的客户端配置。
                </td>
              </tr>
              <tr>
                <td><code>disposed</code></td>
                <td>
                  只读释放状态；不是“窗口当前开着”或“运行组件可用”的判断。
                </td>
              </tr>
              <tr>
                <td><code>open_window / close_window / close_windows</code></td>
                <td>
                  打开、单个关闭和整组关闭；详见${link(
                    "api-windows",
                    SITE_I18N.text("窗口与页面声明"),
                  )}。
                </td>
              </tr>
              <tr>
                <td><code>browser(window_key)</code></td>
                <td>取得某个真实窗口的浏览状态控制对象；不会创建窗口。</td>
              </tr>
              <tr>
                <td><code>bridge()</code></td>
                <td>
                  取得本客户端通信对象，登记动作、状态和资源。需有效绑定；用法见${link(
                    "action-state",
                    SITE_I18N.text("动作、状态与事件指南"),
                  )}。
                </td>
              </tr>
              <tr>
                <td><code>begin_drag / drag_state / cancel_drag</code></td>
                <td>
                  开始、查询或取消插件拥有的图片拖放；落点接收和业务处理由插件决定，见${link(
                    "api-windows",
                    SITE_I18N.text("通用图片拖放"),
                    "image-drag",
                  )}。
                </td>
              </tr>
              <tr>
                <td><code>dispose()</code></td>
                <td>释放整个客户端的窗口和通信资源；见下面的清理约定。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          通过 bind 获取对象，不直接构造
          WebPlugin，不读取下划线成员或依赖内部服务对象。
        </p>
      </section>
      <section class="article-section">
        <h2 id="runtime">查询运行组件是否可用</h2>
        ${definition("probe_web_runtime_availability")}
        <p>
          返回可读状态，不启动运行组件。适合面板提示和启用前检查；它不会替代用户点击下载或选择本地安装包，也不证明页面已经加载成功。
        </p>
        ${definition("WebRuntimeStatus")}
        <ul class="check-list">
          <li>
            <code>available</code>：当前是否可用，按此布尔值判断，不依赖 reason
            文案。
          </li>
          <li>
            <code>status</code>：状态标识；<code>reason</code> 是说明文本，<code
              >hint</code
            >
            是可选处理建议。
          </li>
          <li>
            <code>can_retry</code>：是否允许重试的提示，默认
            False；不表示重试必定成功，不用于启动无限重试。
          </li>
        </ul>
        ${definition("require_web_runtime_available")}
        <p>
          可用时返回 None，不可用时抛出 WebOperationError。需要显示状态用
          probe，需要把不可用情况交给异常处理用
          require。两者都不是安装命令。面板显示可沿用模板的运行组件提示，使用者操作见${link(
            "runtime",
            SITE_I18N.text("安装与检查运行组件"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="dispose">释放、失败与重启</h2>
        <p>
          <code>plugin.dispose()</code>
          成功后客户端不再接受业务操作，重复释放已经成功释放的对象会直接返回。它不会替你移除插件自行登记的面板、定时器或业务回调。仅调用
          <code>bridge.dispose()</code>
          是清理通信登记，不能代替整个客户端的释放。
        </p>
        ${code(
          SITE_I18N.text("停用时清理客户端"),
          "python",
          "def release_plugin() -> None:\n    global _plugin\n    if _plugin is not None:\n        _plugin.dispose()\n        _plugin = None",
        )}
        <p>
          用保存的 _plugin 释放客户端。只有 dispose 成功后才清空引用；清理失败时保留句柄和错误，停止使用该客户端。完成插件自身的清理并释放客户端后，再调用 unregister_provider。更新磁盘上的框架后，如需重启，请按${link(
            "compatibility",
            SITE_I18N.text("框架更新说明"),
          )}处理。
        </p>
      </section>
      <section class="article-section">
        <h2 id="errors">异常和结果对象分别处理</h2>
        <p>
          绑定、声明和浏览器控制可能抛出
          <code>WebOperationError</code>；开关窗口则需检查返回结果的
          <code>ok</code>。不要只写 try/except
          却忽略失败结果，也不要把返回对象本身当成成功布尔值。
        </p>
        ${definition("WebOperationError")} ${definition("WebErrorInfo")}
        <p>
          <code>exc.kind</code> 用于判断错误分类，<code>exc.info.message</code>
          用于说明，<code>exc.hint</code>
          为可选建议。声明参数错误应修正参数；运行组件缺失按安装说明处理；身份或代次问题根据提示核对来源或重启，不能一律重新安装。
        </p>
        <details>
          <summary>查看公开错误分类</summary>
          ${definition("WebErrorKind")}
        </details>
        <p>
          本页覆盖入口相关错误；完整说明见${link(
            "api-errors",
            SITE_I18N.text("错误与提示"),
          )}及${link("api-actions", SITE_I18N.text("动作回调参考"))}。
        </p>
      </section>`;
  },
};
