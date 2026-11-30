"use strict";
const SITE_API_TYPES = {
  id: "api-types",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);

    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="read">如何阅读这些定义</h2>
        <p>
          按名称查询接口的参数、字段与返回值，按任务查看使用示例。Protocol 描述可调用的方法，dataclass 描述数据结构，Literal 列出允许值，Callable 描述回调签名。&lt;factory&gt; 表示构造器会生成默认值。
        </p>
      </section>
      <section class="article-section">
        <h2 id="families">按任务选择类型</h2>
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
                <td>入口与环境</td>
                <td>
                  bind、WebPlugin、登记与清理、运行状态：${link(
                    "api-entry",
                    SITE_I18N.text("入口参考"),
                  )}；异常与面板辅助：${link("api-errors", SITE_I18N.text("错误与提示"))}。
                </td>
              </tr>
              <tr>
                <td>窗口与声明</td>
                <td>
                  来源、尺寸、位置、多区域、浏览状态与逐实例结果：${link(
                    "api-windows",
                    SITE_I18N.text("窗口参考"),
                  )}。
                </td>
              </tr>
              <tr>
                <td>动作与上下文</td>
                <td>
                  JSON载荷、WebBridgeContext、附件消费：${link(
                    "api-actions",
                    SITE_I18N.text("动作参考"),
                  )}。
                </td>
              </tr>
              <tr>
                <td>状态与字段</td>
                <td>
                  查询、字段类型、item/list、敏感度与回调：${link(
                    "api-state",
                    SITE_I18N.text("状态参考"),
                  )}。
                </td>
              </tr>
              <tr>
                <td>事件与资源</td>
                <td>
                  瞬时事件：${link(
                    "api-events",
                    SITE_I18N.text("事件参考"),
                  )}；图像、网格协议、文件导入导出：${link(
                    "api-resources",
                    SITE_I18N.text("资源参考"),
                  )}。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="values">容易混淆的值</h2>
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
                <td>WebWindowInstanceAction</td>
                <td>
                  opened 表示新开，reused
                  表示复用；不能据此推断所有目标区域都成功。
                </td>
              </tr>
              <tr>
                <td>WebAreaScope / WebExistingPolicy</td>
                <td>
                  current 为当前区域，same_type 为匹配区域；已有实例按
                  error/reuse 处理。
                </td>
              </tr>
              <tr>
                <td>WebBrowserStateKind</td>
                <td>
                  plugin/client/window/ephemeral/named
                  决定浏览数据隔离；不等于把业务数据自动保存在 Blender 文件里。
                </td>
              </tr>
              <tr>
                <td>WebWindowOverflowMode</td>
                <td>
                  none 不执行移位恢复，shift 按布局规则移位；不是缩放整个网页。
                </td>
              </tr>
              <tr>
                <td>WebWindowPlacementName / Mode / Container</td>
                <td>
                  九种锚点、placement/position 两种定位方式，容器为
                  area。坐标和边距按窗口指南解释。
                </td>
              </tr>
              <tr>
                <td>WebStateFieldType / Shape / Sensitivity</td>
                <td>
                  字段类型用于查询契约；item/list
                  决定形状；safe_metadata/user_content 描述状态内容类别。
                </td>
              </tr>
              <tr>
                <td>WebResourceOverwritePolicy</td>
                <td>
                  confirm
                  当前不弹出宿主覆盖确认；遇同名返回冲突。只有明确用户意图后才换
                  overwrite 或 rename。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="definitions">完整公开定义索引</h2>
        ${Object.entries(SITE_API_SOURCES.definitions)
          .map(
            ([name, value]) =>
              `<details class="source-file article-details" id="type-${escape(name)}"><summary>${escape(name)}</summary>${code(name, SITE_I18N.text("公开定义"), value)}</details>`,
          )
          .join("")}
      </section>
      <section class="article-section">
        <h2 id="ownership">回调、结果与生命周期</h2>
        <p>
          动作回调接收 payload/context，状态回调接收 query/context；不在 JSON
          返回值里放 Blender
          对象或文件句柄。窗口结果应查看逐实例内容，公开协议对象由框架返回。WebPlugin.dispose
          与桥接清理需要归属明确，详见${link(
            "lifecycle",
            SITE_I18N.text("生命周期教程"),
          )}。页面导航的冻结边界同样适用于索引中保留的
          WebBrowser 与 remote_page 定义；列出名字不意味着开放新用法。
        </p>
      </section>`;
  },
};
