"use strict";

const SITE_API_RESOURCES = {
  id: "api-resources",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.definitions[name]);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="routes">发布资源、接收上传与配置文件交互</h2>
        <p>
          Python 向网页提供内容使用
          <code>plugin.bridge().resource</code>；网页上传给动作处理函数使用
          <code>context.resource.take</code
          >；用户选择、拖入和保存文件则由窗口的文件交互声明约束。这三件事有不同的结果和生命周期。
        </p>
        ${definition("WebBridgeResource")}
        <p>
          所有发布方法返回 WebResourceRef，不返回可直接赋给 img.src
          的路径。网页再用 resource.url 或 resource.arrayBuffer
          读取，教程见${link("resources", SITE_I18N.text("图片、文件与网格资源"))}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="scope">共用参数：键、窗口和有效期</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="资源共用参数"
        >
          <table>
            <thead>
              <tr>
                <th>参数</th>
                <th>要求</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>key</td>
                <td>
                  必填非空资源标识。相同作用域内重新发布同键会更新版本；消费新返回的引用，不自行递增
                  revision。
                </td>
              </tr>
              <tr>
                <td>window_key</td>
                <td>
                  默认
                  None。发布必须能确定本客户端的活动窗口和页面文档；多活动窗口且不在对应状态查询上下文中时，必须明确指定真实窗口键。
                </td>
              </tr>
              <tr>
                <td>ttl_seconds</td>
                <td>
                  默认 None，使用当前 600
                  秒有效期；显式值须为正的有限数字，不能用 0 或无穷表示永久。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          状态回调发布资源时会使用当前查询文档；显式窗口键须与它一致。动作中建议传入
          context.window_key，不能认为动作上下文会自动替多窗口选择目标。尚未打开窗口或页面没有活动文档时，不能预先发布可用引用。
        </p>
        <p>
          引用绑定客户端、窗口和页面文档，不是插件之间通用的地址。页面重载、关闭、客户端释放或资源失效后需重新取得有效引用；不要把引用和能力
          URL 当成永久文件位置保存。
        </p>
      </section>
      <section class="article-section">
        <h2 id="bytes">bytes 与 file：二进制与文本</h2>
        ${definition("WebResourceFileKind")}
        <p>
          <code
            >resource.bytes(key, *, data, mime, kind="binary", window_key=None,
            ttl_seconds=None)</code
          >
          接受 bytes、bytearray 或 memoryview；<code
            >resource.file(key, *, path, mime, kind="binary", window_key=None,
            ttl_seconds=None)</code
          >
          接受有效文件路径。mime 必填，kind 可为 binary 或 text。
        </p>
        <p>
          这些入口发布二进制或文本数据，文本先编码为字节。image 已支持的
          PNG、JPEG、WebP、GIF 和 Radiance HDR 必须走 image，不能通过改 MIME
          伪装为普通二进制。EXR、TIFF、BMP、ICO、AVIF、SVG、TGA
          等未纳入图片解码契约的格式可作为原始二进制或文本传输，由页面自行解析。file
          读取并发布文件内容，不代表网页可以浏览整个目录。
        </p>
        ${code(
          SITE_I18N.text("只读资源动作；绑定后登记 setup_resources"),
          "python",
          'from .nexus_web import WebPlugin, WebBridgeContext, WebJSONValue\n\ndef setup_resources(plugin: WebPlugin) -> None:\n    def read_note(payload: WebJSONValue, context: WebBridgeContext) -> WebJSONValue:\n        return plugin.bridge().resource.bytes(\n            "note", data="这是插件提供的说明。".encode("utf-8"),\n            mime="text/plain", kind="text",\n            window_key=context.window_key, ttl_seconds=300,\n        )\n    plugin.bridge().action("plugin.my_addon.note", read_note)',
        )}
        <p>
          仅在实际本地页面请求时发布，不在登记时立即执行读取函数。网页结果就是引用，可交给
          resource.arrayBuffer 后用 TextDecoder 解码；调用失败需显示原因。
        </p>
      </section>
      <section class="article-section">
        <h2 id="image">image：图像来源必须与格式对应</h2>
        <p>
          image 的四个来源参数 data、path、image、source
          必须恰好提供一个，但并非每个 format 都支持这四项。format=bytes
          且使用 data 时，必须显式提供受支持且与内容匹配的 mime，不能沿用默认
          application/octet-stream；path 可按文件后缀推断类型。实际内容仍会验证。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="图像格式与来源"
        >
          <table>
            <thead>
              <tr>
                <th>format</th>
                <th>可用来源</th>
                <th>用途与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>bytes（默认）</td>
                <td>data / path / image 三选一</td>
                <td>
                  编码后的图片字节、图像文件或 Blender 图像；不接受
                  source。Blender 图像可使用原文件，必要时导出
                  PNG，并不承诺所有格式都无损原样提供。
                </td>
              </tr>
              <tr>
                <td>rgba32f</td>
                <td>image / source 二选一</td>
                <td>
                  提供 RGBA 浮点像素；不接受 data / path。来源须有有效 size 和
                  pixels，四通道像素数量须与宽高对应。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          rgba32f 是原始像素，不是浏览器直接显示的
          PNG；读取字节后按返回的格式与尺寸处理。颜色空间和图像显示仍由使用它的页面负责，不能把取得引用等同于显示正确。
        </p>
        <details>
          <summary>查看图像来源和像素类型</summary>
          ${definition("WebResourceImageFormat")}${definition(
            "WebResourceImageSource",
          )}${definition("WebResourceImagePixels")}
        </details>
        <p>
          这些协议描述来源对象需要提供的能力，不要求插件另建一套图像类；通常直接传现有
          Blender 图像。自有来源还必须满足实际像素长度和读取约束。
        </p>
      </section>
      <section class="article-section">
        <h2 id="mesh">mesh：发布可供网页绘制的几何数据</h2>
        <p>
          object 与 mesh 必须二选一。object 路线可指定
          depsgraph，框架取得求值后网格并清理临时网格；它自带对象矩阵，不接受额外
          object_matrix。直接 mesh 路线可传
          object_matrix，网格的业务所有权仍由调用方管理。
        </p>
        <p>
          max_triangles 默认
          500000，限制导出的三角形数量。输出带网格描述和二进制数据，不是完整
          Blender 场景或材质工程，也不会自动在手册中生成模型。读取方按 meshMeta
          解读数据，不能把字节当作任意模型文件交给加载器。
        </p>
        <details>
          <summary>查看网格来源协议</summary>
          ${definition("WebResourceMeshObjectSource")}${definition(
            "WebResourceMeshSource",
          )}
        </details>
        <p>
          超限、无效几何或来源已失效时应显示原因。为网页预览先控制模型复杂度，不通过无限提高上限掩盖性能问题。
        </p>
      </section>
      <section class="article-section">
        <h2 id="ref">ref 与 WebResourceRef</h2>
        <p>
          <code>resource.ref(key, *, window_key=None)</code>
          查询已发布且仍有效的当前引用，不会重新读取源文件或发布新内容。多窗口时明确目标键；不存在或失效时调用失败。
        </p>
        ${definition("WebResourceRef")}
        <p>
          网页可见字段为
          resourceId、kind、mime、byteLength、revision，图像或网格还可带尺寸、格式和网格描述等信息。Python
          返回的是字典，字段使用这里的大小写；不能用 taken.resource_id
          的写法读取普通引用。
        </p>
        <p>
          引用不是权限凭据的可编辑替代品。原样交给公开资源接口，不自行拼接
          URL、修改身份字段或跨窗口复制。只在业务成功后把新引用交给页面，失败时保留实际错误。
        </p>
      </section>
      <section class="article-section">
        <h2 id="take">take：网页上传的临时内容</h2>
        ${definition("WebBridgeActionResource")}${definition(
          "WebTakenResource",
        )}
        <p>
          动作声明同时包含 nexus_web.action.plugin.call 与
          nexus_web.resource.write 后，处理函数可用 payload.resourceId 调用 take
          一次。资源只能在本次动作范围内消费，临时 path 在处理函数结束后被清理。
        </p>
        <p>
          读取前检查业务预期的
          MIME、大小和格式，不能只信扩展名。要交给后续任务，先在回调内转为任务拥有的数据或正式业务文件；不要直接返回临时路径。写回
          Blender
          对象还需明确目标身份和状态守卫，详见${link(
            "api-actions",
            SITE_I18N.text("动作与调用上下文"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="imports">resource_imports：限制用户导入</h2>
        ${definition("resource_imports")}
        <p>
          accept 默认 PNG、JPEG、WebP、GIF、SVG 的 MIME 元组；sources 默认 drop
          和 paste_files。可选来源还包括
          paste_image、pick_files、import_directory。粘贴截图像素需要明确声明
          paste_image；不应把“默认拖入粘贴可用”理解为默认接受截图像素。
        </p>
        <p>
          max_files 默认 16，单文件 max_file_bytes 为 10485760（10 MiB），单批
          max_batch_bytes 为 67108864（64 MiB）。directory_recursive 默认
          False，max_directory_files 默认
          256；目录扫描出的候选仍需经过数量、类型和大小限制，不是扫描成功就全部导入成功。
        </p>
        <p>
          返回
          WebResourceImportsSpec。窗口不显式声明时保留框架默认文件交互；显式声明用于约束类型和预算；普通入口无需逐项列入
          sources，paste_image 用于开启截图接管。浏览器普通 HTML5 drop
          不是宿主文件拖入事件，网页应使用对应文件工具。
        </p>
        <details>
          <summary>查看导入配置类型</summary>
          ${definition("WebResourceImportsSpec")}${definition(
            "WebResourceImportSource",
          )}
        </details>
      </section>
      <section class="article-section">
        <h2 id="exports">resource_exports：限制保存与导出</h2>
        ${definition("resource_exports")}
        <p>
          accept 默认 PNG、JPEG、JSON、纯文本与普通二进制。单文件默认
          67108864（64 MiB），单批默认 201326592（192 MiB）。返回
          WebResourceExportsSpec；它只是允许范围，不能代替用户选择保存位置。
        </p>
        <ul class="check-list">
          <li>
            confirm（默认）：文件重名时返回需确认的结果，网页应完成确认流程，不假定框架自动弹出业务确认界面。
          </li>
          <li>overwrite：允许覆盖；只有业务确定要覆盖时才选择。</li>
          <li>rename：通过重命名处理重名。</li>
          <li>error：重名时报错，不静默覆盖。</li>
        </ul>
        <details>
          <summary>查看导出配置类型</summary>
          ${definition("WebResourceExportsSpec")}${definition(
            "WebResourceOverwritePolicy",
          )}
        </details>
        <p>
          保存取消和失败需要检查实际结果，用户取消不等于异常；批量保存也可能部分成功。完整页面处理见${link(
            "file-export",
            SITE_I18N.text("保存文件与导出结果"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="policy">组合到窗口：resource_io 或 external_files</h2>
        ${definition("resource_io")}
        <p>
          imports、exports 默认 None，可按需传对应声明，返回
          WebResourceIOSpec。传给 web.window 的 resource_io，只支持本地页面。
        </p>
        ${definition("external_files")}
        <p>
          external_files 是拖入与粘贴文件的简明配置：默认接受五类图像、gestures
          为 drop / paste，数量与大小默认值同导入配置。它与 resource_io
          互斥，不在一个窗口同时声明。需要截图、目录和统一导出配置时采用
          resource_io。
        </p>
        ${code(
          SITE_I18N.text("为现有窗口配置文件权限"),
          "python",
          'resource_io=web.resource_io(\n    imports=web.resource_imports(\n        accept=("image/png", "image/jpeg"),\n        sources=("drop", "paste_files", "paste_image", "pick_files"),\n    ),\n    exports=web.resource_exports(accept=("image/png",)),\n)',
        )}
        <details>
          <summary>查看组合及简明配置类型</summary>
          ${definition("WebResourceIOSpec")}${definition(
            "WebExternalFilesSpec",
          )}
        </details>
        <p>
          本页定义 Python
          允许的范围；复制哪些网页脚本、脚本顺序、导入后的显示和文件选择结果见${link(
            "file-import",
            SITE_I18N.text("文件交互教程"),
          )}；逐项用法见${link("api-page-files", SITE_I18N.text("资源读取与文件工具"))}。
        </p>
      </section>`;
  },
};
