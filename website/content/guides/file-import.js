"use strict";

const SITE_GUIDE_FILE_IMPORT = {
  id: "file-import",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="choose">先分清文件、截图和网页内部拖动</h2>
        <p>
          桌面文件拖入与文件粘贴由宿主处理，页面接收资源事件，不会收到普通 HTML5
          dragover
          高亮。网页内拖一张卡片是另外一种交互，两者不能混用。默认文件交互可用，截图位图的粘贴则需要显式开启
          paste_image。
        </p>
      </section>
      <section class="article-section">
        <h2 id="scripts">准备页面工具脚本</h2>
        <p>
          从本插件框架的 websdk 目录复制以下脚本到
          web/vendor，并逐个加入插件打包清单。只在需要资源交互的页面加载，不从
          CDN 引用。
        </p>
        ${code(
          SITE_I18N.text("放在页面底部，保持顺序"),
          "html",
          '<script src="vendor/nexus-resource-io.js"></script>\n<script src="vendor/nexus-resource-dom.js"></script>\n<script src="vendor/nexus-resource-kit.js"></script>',
        )}
        <p>
          io 提供操作，dom 提供属性与适配，kit 最后挂载。核心 action/state
          通信是可信本地页面自动注入的，不需要复制另一个核心注入脚本。
        </p>
      </section>
      <section class="article-section">
        <h2 id="gallery">最小图片导入区域</h2>
        <p>
          在窗口内放置图片容器和选择按钮，保留拖动与关闭区域，并按上一节的顺序加载脚本。
        </p>
        ${code(
          SITE_I18N.text("图片容器与选择按钮"),
          "html",
          SITE_I18N.text('<div id="gallery" data-nexus-import="images" data-nexus-import-mode="append"></div>\n<button type="button" data-nexus-pick="images"\n  data-nexus-accept="image/*" data-nexus-target="#gallery">选择图片</button>'),
        )}
        ${code(
          SITE_I18N.text("导入区域样式（加入现有样式文件）"),
          "css",
          '#gallery {\n  min-height: 120px;\n  border: 1px dashed currentColor;\n}',
        )}
        <p>区域必须有可见、可命中的面积；空容器不会自动获得高度。将文件拖入该区域，或使用明确指定目标的选择按钮。粘贴按事件位置命中区域；当前宿主没有提供粘贴坐标时使用视口中心，不跟随鼠标。要自动显示粘贴内容，视口中心须落在该区域；需要自行指定目标时使用导入回调。</p>
        <p>要粘贴截图，请在窗口的 resource_io 声明中允许图片粘贴，并省略 external_files。</p>
        ${code(
          SITE_I18N.text("为窗口配置图片导入"),
          "python",
          'resource_io=web.resource_io(\n    imports=web.resource_imports(sources=("drop", "paste_files", "paste_image"))\n)',
        )}
      </section>
      <section class="article-section">
        <h2 id="custom">按功能选择更直接的工具</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="页面工具"
        >
          <table>
            <thead>
              <tr>
                <th>方式</th>
                <th>适合什么</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>属性方式</td>
                <td>适合用页面标记指定导入目标的图片集合或简单画布。</td>
              </tr>
              <tr>
                <td>普通文件输入</td>
                <td>
                  加载 nexus-file-input-takeover.js 后使用 input type="file"。
                  禁用的输入框不会打开选择窗口。
                </td>
              </tr>
              <tr>
                <td>自定义组件</td>
                <td>
                  需要局部坐标时登记适配器，声明 canHandle 与 import；io 和 dom
                  都要加载。
                </td>
              </tr>
              <tr>
                <td>自定义 JavaScript</td>
                <td>
                  使用 resourceIO.pickFiles、onImages 或 importDirectory
                  处理自己的界面逻辑。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="cancel">取消与部分失败都需要区分</h2>
        <p>
          pickFiles、pickImages、importDirectory 取消时返回
          null，不把取消当成异常。通过返回值或 onImport 检查完整结果：files
          表示已收到的资源，图片或文字即使解码失败也可能仍在其中，并同时列入
          rejected。实际可用内容要看
          images、texts、binaries；二进制引用还需自行读取和解析。 onFiles 只表示
          files 非空，不能把它当成内容全部可用的成功通知。
        </p>
        <p>
          主动选择成功后，匹配的回调也会收到同一结果，此时订阅编号为 null。
          如果已通过选择调用的返回值处理结果，可在回调中跳过这种情况。
        </p>
        <p>
          声明可限制类型、数量和大小；扫描发现文件不意味着最终全部接受。选项过滤也不能代替业务对实际内容的检查。resource_io
          只适用于本地页面，且与 external_files 互斥。
        </p>
      </section>
      <section class="article-section">
        <h2 id="accept">实际试一次完整导入</h2>
        <ol class="article-steps">
          <li>选择一张支持的图片，确认内容进入目标容器。</li>
          <li>取消选择，原内容保留且没有虚假的错误。</li>
          <li>拖入文件，检查资源事件而非 HTML5 事件。</li>
          <li>若启用截图粘贴，单独检查截图与普通文本粘贴。</li>
          <li>导入含不支持文件的目录，显示实际接受和拒绝结果。</li>
        </ol>
        <p>
          需要将内容交回业务时看${link(
            "resources",
            SITE_I18N.text("网页资源回传"),
          )}，导入成功不等于已经写入
          Blender。
        </p>
      </section>`;
  },
};
