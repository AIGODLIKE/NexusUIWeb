"use strict";

const SITE_GUIDE_TRANSFORM = {
  id: "transform",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">连续拖动是一项完整操作</h2>
        <p>
          拖动位置、旋转或缩放时，用户期待移动过程中看到预览，松开后确认，取消后恢复。这和每移动一像素就发一次普通动作不同。当前变换接口的属性范围是
          location、rotation、rotation_euler 与 scale，不是所有 Blender 属性的通用撤销器。
        </p>
        <p>
          已有插件应复用自己的操作与撤销逻辑。需要这套属性变换能力时，先阅读${link(
            "api-page-transform",
            SITE_I18N.text("变换接口说明"),
          )}，不要把它应用到材质、文件写入或任意业务动作上。
        </p>
      </section>
      <section class="article-section">
        <h2 id="target">准备真实目标与数值</h2>
        <ol class="article-steps">
          <li>
            从当前场景状态取得目标标识，原样传给变换接口；不要使用对象显示名称或自行拼接标识。
          </li>
          <li>一次操作开始时固定目标及属性，取得开始时的三个轴数值。</li>
          <li>
            位置与缩放传三维数值；rotation 按对象当前旋转模式传三轴弧度，rotation_euler
            保留直接写入欧拉通道的旧语义，界面若显示角度应在两端边界明确换算。
          </li>
          <li>对象删除、目标失效或模式改变时报告失败，不能继续显示成功。</li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="gesture">按开始、预览、结束组织</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="变换生命周期"
        >
          <table>
            <thead>
              <tr>
                <th>步骤</th>
                <th>处理</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>开始</td>
                <td>begin 声明本次目标；也可由 drag 辅助方法接管指针过程。</td>
              </tr>
              <tr>
                <td>预览</td>
                <td>
                  update 可只提交变化项，SDK 累计本轮各目标与属性的最新值；最终确认仍须覆盖全部目标。
                </td>
              </tr>
              <tr>
                <td>确认</td>
                <td>commit 等待结果，检查写入、预览和撤销字段。</td>
              </tr>
              <tr>
                <td>取消</td>
                <td>
                  cancel
                  请求取消；页面切换或控件销毁时也需要结束仍在进行的操作。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          drag
          提供指针辅助与预览、确认、取消和错误回调。选择一种生命周期实现，不要让自写鼠标监听与辅助方法同时处理同一次手势。
        </p>
      </section>
      <section class="article-section">
        <h2 id="result">请求返回了，也要检查确认结果</h2>
        <p>
          commit 返回对象包括 previewErrors、writeErrors、undoPushed
          和可能的错误编号。Promise
          成功返回不意味着每个写入及撤销步骤均成功。以下代码仅放在已有确认回调中，result
          是该次提交返回值。
        </p>
        ${code(
          SITE_I18N.text("检查变换与撤销结果"),
          "javascript",
          'const hasErrors = result.previewErrors > 0 || result.writeErrors > 0 || Boolean(result.undoErrorCode);\noutput.textContent = hasErrors\n  ? "变换或撤销发生错误，请查看错误信息并核对场景。"\n  : result.undoPushed\n    ? "变换已确认，可检查撤销结果。"\n    : "操作已结束，本次没有新增撤销记录，请核对实际场景。";',
        )}
        <p>
          output
          是页面已有的提示元素。没有新增撤销记录不应直接等同于操作失败，也不能宣称本次可以撤销；结合错误字段和实际场景判断。
        </p>
      </section>
      <section class="article-section">
        <h2 id="state">避免状态刷新与手势相互拉扯</h2>
        <p>
          持续订阅的数据可能在拖动时回传。用变换接口的 isSuppressed
          判断对应目标和属性是否处于抑制期，避免旧快照覆盖当前拖动预览。手势结束后按真实状态更新，不能把局部显示值永久当成场景事实。
        </p>
      </section>
      <section class="article-section">
        <h2 id="accept">在真实场景检查完整过程</h2>
        <ul class="check-list">
          <li>拖动后松开：对象与界面数值一致。</li>
          <li>按 Esc 取消：恢复预期值，控件不再处于拖动状态。</li>
          <li>确认后撤销与重做：场景及订阅显示一致；检查实际撤销记录。</li>
          <li>拖动中关闭页面、目标被移除：结束交互并报告原因。</li>
        </ul>
        <p>手册中的模型的操作只展示概念，不证明真实 Blender 撤销已通过。</p>
      </section>`;
  },
};
