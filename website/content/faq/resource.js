"use strict";
const SITE_FAQ_RESOURCE = {
  id: "faq-resource",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">先分清哪类资源</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="资源问题分流"
        >
          <table>
            <thead>
              <tr>
                <th>看到什么</th>
                <th>如何判断与处理</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>随页面打包的图片或脚本</td>
                <td>
                  先查相对路径与打包清单，见${link(
                    "faq-blank",
                    SITE_I18N.text("页面资源排查"),
                  )}。
                </td>
              </tr>
              <tr>
                <td>Python 发布的图片、文件或网格</td>
                <td>确认得到当前页面可用的资源引用，再读取内容。</td>
              </tr>
              <tr>
                <td>用户刚选择或拖入的文件</td>
                <td>
                  检查导入结果逐项成功与拒绝原因；收到引用不代表已成功解码或保存。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="reference">引用有作用域，也有生命周期</h2>
        <p>
          不能把真实磁盘路径、file://
          或另一个插件收到的引用当成网页通用地址。资源依赖发布它的插件、客户端与文档范围；页面重载或关闭后旧引用可能失效。多窗口发布时，作者要使用实际请求窗口的上下文。
        </p>
        <p>
          区分资源引用和临时读取 URL。URL
          过期时，在引用仍有效的前提下重新请求地址；引用本身已失效，就重新发布或重新导入。不能仅修改地址时间或无限重试。
        </p>
      </section>
      <section class="article-section">
        <h2 id="format">取得数据后仍要匹配解码方式</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="格式与结果"
        >
          <table>
            <thead>
              <tr>
                <th>看到什么</th>
                <th>如何判断与处理</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>普通图片无法显示</td>
                <td>
                  核对 MIME 与实际文件头、发布方式和解码错误；不要只改扩展名。
                </td>
              </tr>
              <tr>
                <td>浮点图像无法作为普通图片打开</td>
                <td>
                  rgba32f 是浮点像素，不是 PNG
                  文件。按对应读取方式处理，不能直接当作 img 的文件地址。
                </td>
              </tr>
              <tr>
                <td>网格已经返回但看不到模型</td>
                <td>
                  网格资源是数据，不是自动加入网页三维场景的对象；页面需按元数据构造并渲染。
                </td>
              </tr>
              <tr>
                <td>上传后没有改动 Blender</td>
                <td>
                  上传只是暂存；业务写入还需要注册动作、权限、有效目标和结果处理。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          支持来源、格式和示例见${link(
            "api-resources",
            SITE_I18N.text("资源与文件配置"),
          )}；不要用普通
          file/bytes 绕过受支持图像入口的约束。
        </p>
      </section>
      <section class="article-section">
        <h2 id="imports">导入与保存不能只看文件选择完成</h2>
        <p>
          用户取消选择属于正常结果，不应报成网络失败。每项导入有独立生命周期；读取后的页面数据与仍需读取的引用不同，不要把临时引用长期保存到项目配置中。
        </p>
        <p>
          文件类型、数量与字节预算会影响导入，逐项显示拒绝原因。保存目标是受作用域约束的引用，不是磁盘路径；收到目标也不是保存完成，继续检查提交结果与覆盖策略。详见${link(
            "file-import",
            SITE_I18N.text("文件导入"),
          )}和${link("file-export", SITE_I18N.text("文件导出"))}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">确认读取与业务结果</h2>
        <ul class="check-list">
          <li>检查实际文件内容或图像，而非仅确认有一个资源编号。</li>
          <li>同一流程中逐项显示成功、拒绝或取消结果。</li>
          <li>重新打开页面后重新取得有效资源，旧地址失效时能正确处理。</li>
        </ul>
        <p>
          不要向诊断附件上传整份私人项目；优先提供能重现问题的小型无敏感资源。
        </p>
      </section>
      <p>
        仍未解决时，按${link(
          "faq-open",
          SITE_I18N.text("提供有效排障信息"),
        )}整理最小复现与原始提示，再交给插件作者判断。
      </p>`;
  },
};
