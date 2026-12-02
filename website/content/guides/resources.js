"use strict";

const SITE_GUIDE_RESOURCES = {
  id: "resources",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="reference">先传引用，再读取内容</h2>
        <p>
          Python 中的磁盘路径不是网页可直接访问的地址。通过 resource
          发布内容，得到资源引用，再由网页转换为可显示的 URL
          或读取字节。引用有作用范围和有效期，不能把它永久保存在配置里当成原始文件。
        </p>
      </section>
      <section class="article-section">
        <h2 id="publish">按来源选择发布方法</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="资源来源"
        >
          <table>
            <thead>
              <tr>
                <th>来源</th>
                <th>方法与要点</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>内存字节</td>
                <td>resource.bytes：提供 data 和 MIME 类型。</td>
              </tr>
              <tr>
                <td>磁盘文件</td>
                <td>resource.file：提供有效文件路径，由框架发布。</td>
              </tr>
              <tr>
                <td>Blender 图像</td>
                <td>
                  resource.image：普通 bytes 格式接受 data、path、image
                  三选一；rgba32f 格式接受 image、source 二选一。
                </td>
              </tr>
              <tr>
                <td>Blender 网格</td>
                <td>
                  resource.mesh：提供对象；默认三角形数量上限为
                  500000，复杂模型先考虑精简。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          plugin.bridge().resource 是发布入口。按需要设置 ttl_seconds 和
          window_key；动作中发布资源时可传
          context.window_key，多活动窗口必须明确目标。窗口限制不能通过换一个 URL
          绕过，也不能读取其它插件注册的资源。
        </p>
      </section>
      <section class="article-section">
        <h2 id="example">点击读取当前渲染结果</h2>
        <p>
          在 Python 模块中导入 bpy，通过 _get_plugin 取得已绑定句柄。绑定时登记一次读取渲染结果的动作。该动作读取已有结果，不会开始渲染。
        </p>
        ${code(
          SITE_I18N.text("模块中的资源读取函数"),
          "python",
          'def _render_preview(payload, context):\n    image = bpy.data.images.get("Render Result")\n    if image is None or not image.has_data:\n        return {"ok": False, "message": "还没有可用的渲染结果。"}\n    ref = _get_plugin().bridge().resource.image(\n        "render-preview", image=image, window_key=context.window_key, ttl_seconds=300\n    )\n    return {"ok": True, "ref": ref}',
        )}
        <p>在 _get_plugin 内部的 bind 成功后登记一次：</p>
        ${code(
          SITE_I18N.text("绑定后登记动作"),
          "python",
          '_plugin.bridge().action("plugin.my_addon.render_preview", _render_preview)',
        )}
        <p>
          在页面中添加 img 和状态提示元素。点击按钮时，将两者传给显示渲染结果的函数。
        </p>
        ${code(
          SITE_I18N.text("外部页面脚本"),
          "javascript",
          'async function refreshPreview(image, output) {\n  try {\n    const webui = window.acquireNexusWebUI();\n    const result = await webui.action.call("plugin.my_addon.render_preview");\n    if (!result.ok) { output.textContent = result.message; return; }\n    const { url } = await webui.resource.url(result.ref);\n    image.src = url;\n    output.textContent = "已取得预览地址，请检查图像是否显示。";\n  } catch (error) {\n    output.textContent = `预览读取失败：${error.message || String(error)}`;\n  }\n}',
        )}
        <p>
          地址取得后图像仍可能解码失败，实际页面应在 img 的 load 与 error
          事件中更新最终显示状态。需要解析二进制时使用
          resource.arrayBuffer，不要把图片字节当作文字。
        </p>
      </section>
      <section class="article-section">
        <h2 id="upload">网页内容回传给 Python</h2>
        <p>
          用 action.callWithResource 发送 Blob、ArrayBuffer 或字节视图，框架把
          resourceId 放入载荷。Python 在处理函数内用
          context.resource.take(resourceId)
          取得一次性临时文件。登记该动作时显式包含 nexus_web.action.plugin.call
          与 nexus_web.resource.write 两项权限。
        </p>
        <p>
          take
          只能成功接收一次，处理函数结束后框架删除暂存文件。需要持久化时，在处理函数内部完成读取或保存；不要把临时路径交给稍后运行的任务。文件具体用途、格式检查与写回
          Blender 仍由业务负责。
        </p>
      </section>
      <section class="article-section">
        <h2 id="lifetime">引用失效时重新取得</h2>
        <ul class="check-list">
          <li>临时地址过期时，用完整引用重新请求。若资源版本改变，取得最新引用。记录或数据已清理时，重新发布或导入。</li>
          <li>
            客户端已释放或窗口专属引用的窗口已关闭：重新核对引用，不继续使用失效数据。
          </li>
          <li>图像来源为空：先核对是否真的有渲染或图像数据。</li>
          <li>
            网格过大：降低复杂度或在明确成本后调整限制，不把失败隐藏成空模型。
          </li>
        </ul>
        <p>
          文件导入见${link("file-import", SITE_I18N.text("拖入与选择"))}，导出见${link(
            "file-export",
            SITE_I18N.text("保存文件"),
          )}。
        </p>
      </section>`;
  },
};
