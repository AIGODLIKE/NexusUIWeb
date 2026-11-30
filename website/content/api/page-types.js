"use strict";
const SITE_API_PAGE_TYPES = {
  id: "api-page-types",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.pageDefinitions[name]);

    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="read">类型、可选字段与版本</h2>
        <p>
          这里列出网页通信、资源、变换和前端适配的类型。可选字段可以省略，null 表示明确的空值。readonly 字段只供读取。泛型描述业务数据的类型，运行时仍需校验输入。
        </p>
      </section>
      <section class="article-section">
        <h2 id="results">先认清返回形状</h2>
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
                <td>ready</td>
                <td>
                  返回就绪信息，不是 SDK；仍通过 acquireNexusWebUI 获取接口。
                </td>
              </tr>
              <tr>
                <td>state.get</td>
                <td>
                  有 canonicalKey 和 snapshot；snapshot.item 可为 null，列表使用
                  items，并检查截断。
                </td>
              </tr>
              <tr>
                <td>state.store</td>
                <td>
                  同步返回容器，初始
                  loading=true；快照引用稳定，不要原地改快照。
                </td>
              </tr>
              <tr>
                <td>订阅与事件</td>
                <td>
                  建立订阅返回 Promise，完成后拿句柄；lifecycle.on
                  返回同步句柄。
                </td>
              </tr>
              <tr>
                <td>底层文件操作</td>
                <td>
                  operationId 加 result 的封装；用户取消与业务失败分别判断。
                </td>
              </tr>
              <tr>
                <td>高层选择与保存</td>
                <td>
                  导入选择取消为 null；pickSaveDirectory 取消返回
                  {cancelled:true}；保存结果含 cancelled/ok。saveFiles
                  正常提交逐项返回，取消选择时只有一个取消结果。
                </td>
              </tr>
              <tr>
                <td>变换</td>
                <td>
                  begin 返回 Promise，drag 立即返回手势对象。ready
                  只表示开始交互；最终确认、取消或失败由
                  onCommit、onCancel、onError 回调报告，手势没有 finished 属性。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="errors">错误不等于空结果</h2>
        ${definition("WebUIError")}${definition("WebUIRequestOptions")}
        <p>
          拒绝时读取 code/message，存在时附
          retryable/debugId。超时预算默认5000毫秒；retryAttempts
          只针对支持的纯读取重试，范围0到3，默认2。调用超时不保证 Python
          操作已撤销。业务动作返回的 ok:false
          是业务协议，不会因为带这个字段就自动抛异常。
        </p>
      </section>
      <section class="article-section">
        <h2 id="index">完整网页定义索引</h2>
        ${Object.entries(SITE_API_SOURCES.pageDefinitions)
          .map(
            ([name, value]) =>
              `<details class="source-file article-details" id="type-${escape(name)}"><summary>${escape(name)}</summary>${code(name, SITE_I18N.text("公开定义"), value)}</details>`,
          )
          .join("")}
      </section>
      <section class="article-section">
        <h2 id="links">从定义回到用法</h2>
        <p>
          ${link("api-page-core", SITE_I18N.text("连接、状态与事件"))} ·
          ${link("api-page-transform", SITE_I18N.text("变换交互"))} ·
          ${link("api-page-files", SITE_I18N.text("资源与文件工具"))} ·
          ${link(
            "api-adapters",
            SITE_I18N.text("前端适配"),
          )}。代码辅助脚本随框架副本取得；不要仅更新类型文件就假定旧运行环境具有新能力。
        </p>
      </section>`;
  },
};
