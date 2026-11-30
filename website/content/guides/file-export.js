"use strict";

const SITE_GUIDE_FILE_EXPORT = {
  id: "file-export",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="destination">保存到磁盘和写回 Blender 是两件事</h2>
        <p>
          保存文件把文字、图片或数据输出到用户选择的位置；写回 Blender
          是把结果交给插件业务，再更新图像、材质或其它数据。网页画布看到了效果、文件保存成功，都不能证明
          Blender 节点已经改变。
        </p>
      </section>
      <section class="article-section">
        <h2 id="single">从一个文字文件开始</h2>
        <p>
          先按${link("file-import", SITE_I18N.text("文件工具脚本顺序"))}加载 Resource IO。在外部脚本中实现保存操作，点击按钮时调用，并用 output 显示结果。
        </p>
        ${code(
          SITE_I18N.text("保存文字的完整处理函数"),
          "javascript",
          'async function saveNotes(output) {\n  try {\n    const webui = window.acquireNexusWebUI();\n    const bytes = new TextEncoder().encode("我的创作记录");\n    const result = await webui.resourceIO.saveFile(bytes, {\n      name: "notes.txt", mime: "text/plain"\n    });\n    output.textContent = result.cancelled ? "已取消保存。"\n      : result.ok ? `已保存：${result.fileName}`\n      : `保存失败：${result.message || "请检查保存位置。"}`;\n  } catch (error) {\n    output.textContent = `保存请求失败：${error.message || String(error)}`;\n  }\n}',
        )}
      </section>
      <section class="article-section">
        <h2 id="formats">图片、数据与批量保存</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="导出方式"
        >
          <table>
            <thead>
              <tr>
                <th>结果</th>
                <th>工具</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>普通文字</td>
                <td>saveText 或编码后 saveFile。</td>
              </tr>
              <tr>
                <td>结构化数据</td>
                <td>saveJSON；数据仍需能表示为 JSON。</td>
              </tr>
              <tr>
                <td>画布图像</td>
                <td>saveCanvas；确认画布内容已绘制完成且可导出。</td>
              </tr>
              <tr>
                <td>多个文件</td>
                <td>saveFiles 返回逐项结果，应逐项统计成功、取消或失败。</td>
              </tr>
              <tr>
                <td>普通下载链接</td>
                <td>需要 nexus-download-takeover.js 接管 a download。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          批量输出不能只根据第一项宣布全部成功。需要复用目录时使用对应选择目录能力和公开目的地引用，不自己拼接猜测的本机路径。
        </p>
      </section>
      <section class="article-section">
        <h2 id="conflict">重名不是自动确认覆盖</h2>
        <p>
          保存结果可能包含 name_conflict。当前底层 confirm 与 error
          都会在重名时失败，不会自动出现一个额外的宿主覆盖确认框。应先让用户决定覆盖、换名或取消，再按公开冲突选项执行；不要静默覆盖已有文件。
        </p>
        <p>使用底层保存接口重试时，必须重新选择目标并重新上传内容，不能重交旧标识；重新调用高层保存工具会完成这些步骤。具体限制见${link("api-page-files", SITE_I18N.text("底层文件操作"), "low-level")}。</p>
        <p>
          用户取消保存框会返回带 cancelled 的结果，业务失败也可能正常返回
          ok:false；只有 catch 不足以处理这些情况。
        </p>
      </section>
      <section class="article-section">
        <h2 id="writeback">需要写回场景时</h2>
        <ol class="article-steps">
          <li>把处理结果作为资源附件发送给已登记的动作。</li>
          <li>Python 在处理函数中接收一次性资源，校验实际格式与目标。</li>
          <li>调用插件已有图像或场景写入逻辑，返回真实结果。</li>
          <li>通知相关状态刷新，界面显示业务结果而非单纯的上传完成。</li>
        </ol>
        <p>
          临时文件生命周期见${link(
            "resources",
            SITE_I18N.text("资源回传"),
          )}。手册中的贴图工作台演示仍是模拟，真实写回需在
          Blender 中验收。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">交付前打开实际文件检查</h2>
        <ul class="check-list">
          <li>保存后文件名、类型、内容和大小符合预期。</li>
          <li>取消不会提示成功，也不抹掉当前作品。</li>
          <li>重名、只读位置或单项失败能说明实际结果。</li>
          <li>写回场景的功能另外检查真实对象与节点，不用磁盘文件代替。</li>
        </ul>
      </section>`;
  },
};
