"use strict";
const SITE_API_ERRORS = {
  id: "api-errors",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.definitions[name]);

    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="choose">区分环境状态、操作异常和业务结果</h2>
        <p>
          环境状态回答“能否使用”；操作异常表示调用未按契约完成；业务动作也可能正常返回一个表示失败的对象。不能把这三者混为一谈。网页端的
          WebUIError 使用通信错误代码，Python 的 WebErrorKind
          使用公开错误大类，二者不是同一枚举。
        </p>
      </section>
      <section class="article-section">
        <h2 id="exception">Python 操作异常</h2>
        ${definition("NexusWebError")}${definition(
          "WebOperationError",
        )}${definition("WebErrorInfo")}${definition("WebErrorKind")}
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="用法对照"
        >
          <table>
            <thead>
              <tr>
                <th>项目</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>invalid_input / permission_denied</td>
                <td>检查参数或已声明的访问范围，不通过放宽权限来掩盖错误。</td>
              </tr>
              <tr>
                <td>not_found / already_exists</td>
                <td>
                  检查资源是否存在，以及是否重复开窗；按窗口入口约定处理。
                </td>
              </tr>
              <tr>
                <td>resource_exhausted</td>
                <td>检查实例、资源或容量限制。</td>
              </tr>
              <tr>
                <td>runtime_missing / runtime_incompatible</td>
                <td>引导用户使用现有运行组件安装流程。</td>
              </tr>
              <tr>
                <td>helper_failed / render_failed</td>
                <td>保留提示原文与 hint，按运行组件和页面显示问题排查。</td>
              </tr>
              <tr>
                <td>navigation_blocked</td>
                <td>核对网址、端口和页面入口。打开远程页面使用非回环 HTTPS 地址，已打开窗口的导航接受 HTTP(S)。</td>
              </tr>
              <tr>
                <td>internal_error</td>
                <td>保留复现步骤，交给作者定位；不把未预期错误当作成功。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          捕获 WebOperationError 后读取 exc.info.message、exc.kind 与 exc.hint。要统一处理框架异常，可捕获基类 NexusWebError。
        </p>
      </section>
      <section class="article-section">
        <h2 id="availability">环境可用性是只读检查</h2>
        ${definition("WebRuntimeStatus")}${definition(
          "probe_web_runtime_availability",
        )}${definition("require_web_runtime_available")}
        <p>
          available 是可用性判断，reason/hint 用于说明原因，can_retry
          表示可重试性。probe 返回状态；require
          在不可用时抛出操作异常。它们不替代真实开窗与交互验证。status
          是状态字符串，应保留原值，不凭网页列出的几个常见值推断永远只有这些状态。
        </p>
      </section>
      <section class="article-section">
        <h2 id="notice">在 Blender 面板中显示提示</h2>
        <p>
          通过 from .nexus_web import ui 使用以下独立公开模块；它绘制在 Blender
          面板，不是网页通知组件。retryable
          只表达提示状态，不会自动创建重试按钮或执行安装。
        </p>
        ${definition("WebUINotice")}${definition(
          "WebUINoticeSeverity",
        )}${definition("ui_notice")}${definition(
          "web_runtime_notice",
        )}${definition("draw_ui_message")}${definition(
          "draw_ui_notice",
        )}${definition("draw_web_runtime_notice")}${definition("wrap_ui_text")}
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="用法对照"
        >
          <table>
            <thead>
              <tr>
                <th>项目</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>ui_notice</td>
                <td>
                  构造不可变提示，整理标题与文字空白。severity 为 info、warning
                  或 error。
                </td>
              </tr>
              <tr>
                <td>web_runtime_notice</td>
                <td>
                  传入状态或省略后现场核对；可用时返回
                  None。准备中为信息，其余不可用状态为错误。
                </td>
              </tr>
              <tr>
                <td>draw_ui_notice / draw_ui_message</td>
                <td>
                  绘制非空文字时返回 True，没有可绘制内容时返回 False。layout
                  需要 Blender 面板的 label，boxed=True 时还需要 box。
                </td>
              </tr>
              <tr>
                <td>draw_web_runtime_notice</td>
                <td>可用时返回 False，不额外显示成功提示。</td>
              </tr>
              <tr>
                <td>wrap_ui_text</td>
                <td>
                  返回字符串元组；width
                  默认72，至少12，按显示宽度换行而非像素；max_lines 必须为正数或
                  None。参数错误会抛 ValueError。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        ${code(
          SITE_I18N.text("放入已有面板的 draw 方法；包内已复制 nexus_web"),
          "python",
          'from .nexus_web import ui\n\ndef draw(self, context):\n    if ui.draw_web_runtime_notice(self.layout):\n        return\n    self.layout.label(text="网页功能可用")',
        )}
        <p>上例只隐藏依赖运行组件的内容。若插件按需绑定，必须把唯一开窗按钮放在提前结束绘制之前，或放在不受此分支影响的位置，让缺包时仍能通过开窗触发绑定与安装卡片。面板绘制本身只查询和展示状态，不执行绑定、下载或安装。</p>
      </section>
      <section class="article-section">
        <h2 id="next">处理与复核</h2>
        <p>
          不要在 draw
          方法里下载或安装。由既有安装卡片处理用户主动选择；可用之后再从正常入口开窗。继续阅读${link(
            "faq-install",
            SITE_I18N.text("安装排障"),
          )}、${link("faq-restart", SITE_I18N.text("重启与冲突"))}和${link(
            "api-page-core",
            SITE_I18N.text("网页错误与异步调用"),
          )}。
        </p>
      </section>`;
  },
};
