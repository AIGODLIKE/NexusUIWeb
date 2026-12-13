"use strict";
const SITE_API_PAGE_FILES = {
  id: "api-page-files",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.pageDefinitions[name]);

    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="layers">先选择需要的层</h2>
        <p>
          以下接口运行在获得通信接口的可信本地网页中。基础 resource 与
          externalFiles 由宿主注入；resourceIO、图像读取和 DOM
          接管需要额外辅助脚本。Python
          窗口未声明文件策略时也有默认文件交互；显式声明用于限制类型与预算，截图粘贴则需单独开启。
          网页过滤选项不能放宽宿主策略。
        </p>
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
                <td>基础 resource</td>
                <td>资源引用与字节传输，以及底层选择和保存事务。</td>
              </tr>
              <tr>
                <td>resourceIO</td>
                <td>把导入分类、文件选择与保存组合成常用操作。</td>
              </tr>
              <tr>
                <td>DOM 与接管脚本</td>
                <td>把按钮、文件输入、下载链接或组件连接到同一套资源操作。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>加载顺序见${link("api-page-markers", SITE_I18N.text("页面标记与脚本加载"))}。</p>
      </section>
      <section class="article-section">
        <h2 id="read">引用、字节与附件</h2>
        ${definition("WebUIResourceRef")}${definition(
          "WebUIResourceInfoResult",
        )}${definition("WebUIResourceUrlResult")}${definition(
          "WebUIResourceUploadBody",
        )}${definition("WebUIResourceUploadOptions")}${definition(
          "WebUIResourceUploadResult",
        )}${definition("WebUIActionWithResourceInput")}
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
                <td>resource.info(resourceId, options?)</td>
                <td>返回包含 resourceRef 的对象，不是引用本身或文件内容。</td>
              </tr>
              <tr>
                <td>resource.url(ref, options?)</td>
                <td>
                  返回临时
                  URL、到期时间和引用；用于图片等可显示资源，不能作为永久地址保存。
                </td>
              </tr>
              <tr>
                <td>resource.arrayBuffer(ref, options?)</td>
                <td>
                  读取字节；RGBA 浮点像素、HDR 与网格数据要按实际格式处理。
                </td>
              </tr>
              <tr>
                <td>resource.upload(bytes, options?)</td>
                <td>
                  上传 Blob、ArrayBuffer 或视图；返回 resourceId
                  等上传信息，不会自动写入 Blender。
                </td>
              </tr>
              <tr>
                <td>action.callWithResource(name, input, options?)</td>
                <td>
                  上传附件并发起动作；业务参数放 params，框架附加 resourceId，由
                  Python 动作接收和处理。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          附件属于当前作用域。临时 URL 到期后，同一文档可用完整引用再请求地址，前提是记录和数据仍在、版本匹配且预算允许。版本变化时重新取得当前引用，数据已清理时需要重新发布或导入。${link(
            "api-resources",
            SITE_I18N.text("Python 资源参考"),
          )}解释上传后的读取与消费。
        </p>
        <p>视频资源可在可信虚拟本地页面中使用 resource.url(ref, {mode: "media"})，将返回的临时地址赋给 video.src；需要匹配的运行组件，且资源 MIME 必须为 video/*。媒体模式支持按字节范围读取，不转码；能否播放取决于实际 CEF 包的解码能力，不能由文件扩展名或可分段读取推断。地址到期或切换资源时，应停止旧播放并按业务状态重新取得有效引用。</p>
        ${code(
          SITE_I18N.text("取得有效视频引用后；调用方处理失败与地址到期"),
          "javascript",
          'async function setVideoSource(webui, video, resourceRef) {\n  const media = await webui.resource.url(resourceRef, { mode: "media" });\n  video.src = media.url;\n}',
        )}
      </section>
      <section class="article-section">
        <h2 id="kit">图像与 HDR 读取辅助</h2>
        ${definition("NexusResourceKitMethods")}${definition(
          "NexusResourceImageResult",
        )}${definition("NexusResourceImageBitmapResult")}${definition(
          "NexusResourceHDRBytesResult",
        )}
        <p>
          加载 kit 后，loadImage 得到 image/ref/meta，loadImageBitmap 得到
          bitmap/ref/meta，loadHDRBytes 得到 buffer/ref/meta。检查
          meta.format、尺寸和颜色信息；HDR
          字节仍需要合适的解析器。用完自行持有的 ImageBitmap 要
          close，不再使用的显示对象应从界面解除引用。
        </p>
      </section>
      <section class="article-section">
        <h2 id="io">高层选择、导入与保存</h2>
        ${definition("NexusResourceIO")}${definition(
          "NexusPickOptions",
        )}${definition("NexusPickFilesOptions")}${definition(
          "NexusImportEventMeta",
        )}${definition("NexusSaveOptions")}${definition(
          "NexusSaveFilesItem",
        )}${definition("NexusSaveResult")}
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
                <td>onImport / onFiles / onImages / onText</td>
                <td>
                  异步返回监听句柄。onImport 接收完整结果；后三者分别在
                  files、images、texts 非空时回调。files
                  包含收到但可能解码失败的资源，不代表内容可用。
                  主动选择完成时也会回调，此时 meta.subscriptionId 为 null。
                </td>
              </tr>
              <tr>
                <td>pickFiles / pickImages / importDirectory</td>
                <td>
                  返回分类后的导入事件；原生选择取消返回 null。pickFiles 与
                  pickImages 支持可选布尔 multiple（默认 true 多选，false
                  打开单文件选择框；目录与保存选择不支持）。pickSaveDirectory
                  的取消结果则为 {cancelled:true}。
                </td>
              </tr>
              <tr>
                <td>saveFile / saveText / saveJSON / saveCanvas</td>
                <td>
                  返回保存结果；先判断 cancelled，再判断
                  ok。文件类型过滤不代替内容格式与权限。
                </td>
              </tr>
              <tr>
                <td>saveFiles</td>
                <td>
                  正常提交返回逐项结果；取消选择时仅返回一个 cancelled
                  结果，不能假定数组长度总与输入相同。
                  上传等步骤也可能直接拒绝，调用方需捕获异常，再逐项检查保存结果。
                </td>
              </tr>
              <tr>
                <td>callActionWithResource</td>
                <td>
                  组合附件上传与动作调用；接收
                  resource、mime、params，按动作约定检查返回的业务结果。
                </td>
              </tr>
              <tr>
                <td>registerAdapter / enableDOM</td>
                <td>需要 DOM 扩展，缺少时拒绝并报告 unsupported_feature。</td>
              </tr>
              <tr>
                <td>dispose</td>
                <td>
                  结束该共享文件工具实例，清空它的全部导入监听与 DOM 适配器；仅由整页所有者在结束使用时调用。独立的核心状态与事件订阅不在其销毁范围内。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        ${code(
          SITE_I18N.text("外部脚本函数；在已有按钮处理器中 await 调用并呈现结果"),
          "javascript",
          'async function saveSettings(settings) {\n  const webui = window.acquireNexusWebUI();\n  await webui.ready();\n  const result = await webui.resourceIO.saveJSON(settings, {name: "settings.json"});\n  if (result.cancelled) return "已取消";\n  if (!result.ok) throw new Error(result.message || result.code || "保存失败");\n  return "已保存：" + result.fileName;\n}',
        )}
        <p>
          调用前按标记页加载 io → dom → kit；settings 必须为 JSON
          数据。调用方在用户按钮动作中捕获异常并显示，不自动重复执行保存。
        </p>
      </section>
      <section class="article-section">
        <h2 id="imports">导入事件与坐标</h2>
        ${definition("NexusImportEvent")}${definition(
          "NexusImportPlacement",
        )}${definition("NexusImportedBinary")}${definition(
          "WebUIExternalFilesImportEvent",
        )}
        <p>
          高层事件包含 images、texts、binaries 和 rejected；原始事件只有
          files/rejected 等传输信息。point 是页面 CSS 坐标，不是 Blender
          坐标。fallbackPoint 在缺失或越界时使用视口中心。binary
          分类只表示已有引用，没有预先读取字节；在导入租期内读取并自行保留需要的内容，不将引用当永久文件路径。
        </p>
      </section>
      <section class="article-section">
        <h2 id="low-level">底层事务与取消</h2>
        ${definition("WebUIResourceOperationEnvelope")}${definition(
          "WebUIDestinationRef",
        )}${definition("WebUISaveCommitItem")}${definition(
          "WebUISaveCommitOutcome",
        )}${definition("WebUIImportReceiptRecord")}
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
                <td>pickFiles / importDirectory</td>
                <td>
                  返回 operationId 与 result；result
                  为原始导入事件或取消结果。pickFiles 支持可选布尔
                  multiple（默认 true，false 打开单文件选择框）。
                </td>
              </tr>
              <tr>
                <td>pickSaveTarget / pickSaveDirectory</td>
                <td>返回临时目标引用或取消，不返回真实磁盘路径。</td>
              </tr>
              <tr>
                <td>commitSaveResource / commitSaveResources</td>
                <td>
                  使用 destinationId 和已上传 resourceId 提交，逐项检查
                  ok/code。
                </td>
              </tr>
              <tr>
                <td>cancelOperation(operationId)</td>
                <td>
                  请求取消指定操作；本地等待中的原操作会以 cancelled
                  拒绝。取消回执不能作为业务完成证据。
                </td>
              </tr>
              <tr>
                <td>reportImport(records)</td>
                <td>
                  报告 loaded/failed/released 对应的导入消费状态；真实枚举值为
                  resource_loaded、failed、released。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          保存冲突策略 confirm 当前与 error 一样返回
          name_conflict，不会弹出宿主确认界面。底层提交会接管保存目标与上传暂存内容；即使因重名未写出文件，旧标识也不能再次提交。用户确认后，重新选择保存目标、重新上传内容，再以获准的 overwrite 或 rename 策略提交，且仍受窗口策略限制。重新调用高层保存工具会重新选择和上传。不要把超时当作取消或盲目重复写入。
        </p>
      </section>
      <section class="article-section">
        <h2 id="cleanup">结束与排障</h2>
        <p>同一页面的组件通常取得同一个 resourceIO 实例，并非按组件自动隔离。组件卸载时只释放自己取得的监听句柄，或调用自己适配器的 unregister；不要销毁整页共享实例，否则其他组件的文件监听也会停止。整页结束时再由所有者调用 dispose，并另行释放独立的核心状态与事件订阅。</p>
        <p>
          高层监听句柄的 release/unsubscribe
          都是异步清理；组件卸载时等待或处理其失败，注册组件适配器返回的
          unregister
          则同步调用。底层与高层不要对同一事件重复消费。详见${link(
            "api-adapters",
            SITE_I18N.text("适配器生命周期"),
          )}、${link("file-import", SITE_I18N.text("导入教程"))}、${link(
            "file-export",
            SITE_I18N.text("导出教程"),
          )}。
        </p>
      </section>`;
  },
};
