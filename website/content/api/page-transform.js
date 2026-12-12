"use strict";
const SITE_API_PAGE_TRANSFORM = {
  id: "api-page-transform",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.pageDefinitions[name]);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">适用范围与目标数值</h2>
        <p>
          通过
          <code>webui.interaction.transform</code>
          为位置、旋转和缩放建立一轮“开始 → 预览 →
          确认或取消”。它不是材质、网格编辑、文件写入或任意业务操作的通用撤销工具。
        </p>
        ${definition("WebUITransformTarget")}${definition(
          "WebUITransformUpdate",
        )}
        <p>
          targetId
          来自当前场景状态的对象标识，不使用显示名称或自行构造的编号。propertyPath
          接受 location、rotation、rotation_euler、scale：rotation 按对象当前
          rotationMode 读写三轴弧度（欧拉沿用自身轴序，四元数与轴角按 XYZ
          换算），rotation_euler 保留直接读写欧拉通道的旧语义，两者共用同一对象的旋转锁。value
          是三个有限数值组成的数组，传完整绝对值，不是本次鼠标移动的增量。旋转传弧度，页面显示角度时应换算；其余值使用对应
          Blender 属性的数值。
        </p>
        <p>
          开始手势时保存基准值，后续都从该基准计算，避免拿刚收到的预览值重复叠加。位置对应对象
          location
          属性，不要把世界坐标直接当作有父对象的局部位置。对象已删除或目标不再可用时，应显示失败并重新读取场景。
        </p>
      </section>
      <section class="article-section">
        <h2 id="begin">begin：建立一次变换</h2>
        ${definition("WebUITransformAPI")}${definition(
          "WebUITransformBeginOptions",
        )}
        <p>
          targets 为非空、不重复的目标与属性组合。interactionId 可省略，由 SDK
          生成；自行提供时每轮操作使用独立标识，不在尚未结束的操作间复用。requestOptions
          是开始请求的选项，也可按类型使用外层请求选项；存在内层 requestOptions
          时优先使用内层。
        </p>
        <p>
          begin 异步返回交互句柄，只有拿到句柄后才调用
          update、commit、cancel。不要把 Promise
          当成句柄。开始可能因为目标、连接或状态问题失败，失败后不要继续显示为“正在拖动”。
        </p>
        ${definition("WebUITransformInteraction")}
      </section>
      <section class="article-section">
        <h2 id="preview">update：发送预览，不是确认写入</h2>
        <p>
          <code>handle.update(updates)</code> 同步返回布尔值；交互已结束时返回
          false，参数不合法可能同步抛错。返回 true
          只表示本地接受更新，不是宿主已完成预览的确认。
        </p>
        <p>
          每次可以只传变化的目标与属性；SDK 会在本轮操作中累计各项最新值，每次发送累计快照。连续高频更新会合并，同一目标与属性保留最新值。更新只能涉及
          begin 中声明的目标与属性；最终确认仍须覆盖本轮全部目标。
        </p>
        <p>
          不要每次鼠标移动都调用普通
          action，也不要每次移动都建立新交互或新增撤销步骤。界面可即时显示本地预览，最终按宿主结果与后续状态校准。
        </p>
      </section>
      <section class="article-section">
        <h2 id="finish">commit 与 cancel：明确结束</h2>
        ${definition("WebUITransformCommitResult")}${definition(
          "WebUITransformCancelResult",
        )}
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="变换结束方法"
        >
          <table>
            <thead>
              <tr>
                <th>接口或字段</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><code>commit(updates?, options?)</code></td>
                <td>
                  异步确认；省略 updates
                  使用本轮累计的预览值，但必须已存在有效值。最终集合必须覆盖本轮所有目标。
                </td>
              </tr>
              <tr>
                <td><code>cancel(options?)</code></td>
                <td>
                  异步请求恢复本轮起始值。结束后再 cancel 可能返回 cancelled:
                  false，不会撤销已确认的业务。
                </td>
              </tr>
              <tr>
                <td><code>dispose()</code></td>
                <td>
                  同步清理，活动交互会尝试取消；不返回可等待的恢复结果。需要确认取消结果时使用
                  await cancel()。
                </td>
              </tr>
              <tr>
                <td><code>active</code></td>
                <td>
                  说明该句柄仍可接受更新。确认请求发出后已经结束本地更新，不表示宿主写入已经成功。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          previewErrors、writeErrors 与 undoErrorCode 必须检查；undoPushed 为
          false
          不必然是失败，但不能宣称本次已产生撤销记录。取消也可能因为对象被删除或连接失败而无法恢复，不能无条件显示“已恢复”。
        </p>
        ${code(
          SITE_I18N.text("在确认回调中判断结果；output 是已有提示元素"),
          "javascript",
          'function showCommitResult(result, output) {\n  const failed = result.previewErrors > 0 || result.writeErrors > 0 || Boolean(result.undoErrorCode);\n  output.textContent = failed\n    ? "变换或撤销有错误，请核对场景。"\n    : result.undoPushed\n      ? "变换已确认。"\n      : "操作已结束，没有新增撤销记录，请核对场景。";\n}',
        )}
        <p>
          commit 请求拒绝或超时后，不自动重做，也不通过再次 cancel
          假装保证回滚；重新读取实际状态，由用户决定下一步。
        </p>
      </section>
      <section class="article-section">
        <h2 id="drag">drag：接管一轮指针手势</h2>
        ${definition("WebUITransformDragOptions")}${definition(
          "WebUITransformDragGesture",
        )}
        <p>
          在真实 pointerdown 处理函数中同步调用 drag，把 PointerEvent
          原样传入；不要先 await 后再读取 currentTarget。element
          默认取开始事件的控件，也可明确传入。控件应设置 touch-action:
          none，并避免与窗口拖动区域重叠。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="指针辅助参数"
        >
          <table>
            <thead>
              <tr>
                <th>接口或字段</th>
                <th>用法与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><code>targets</code></td>
                <td>固定本轮目标。updates 每次只更新这些目标。</td>
              </tr>
              <tr>
                <td><code>updates(event, context)</code></td>
                <td>
                  根据起始值和指针位移计算绝对值；单目标可返回三元数组。context.phase 为 start、move、end：开始和移动可只返回变化项；结束时显式返回的列表须覆盖全部目标，返回空数组则沿用已覆盖全部目标的累计预览。
                </td>
              </tr>
              <tr>
                <td><code>onPreview</code></td>
                <td>用于页面即时预览，可能早于宿主完成写入；不是成功通知。</td>
              </tr>
              <tr>
                <td><code>onCommit / onCancel</code></td>
                <td>异步结束后通知，仍需检查结果。</td>
              </tr>
              <tr>
                <td><code>onError</code></td>
                <td>
                  处理开始、移动、确认与取消路径中的错误，并提供可见反馈。
                </td>
              </tr>
              <tr>
                <td><code>requestOptions / beginOptions</code></td>
                <td>
                  有 requestOptions 时开始请求优先使用它；只定制开始阶段时使用
                  beginOptions。
                </td>
              </tr>
              <tr>
                <td><code>commitOptions / cancelOptions</code></td>
                <td>分别定制结束请求，省略时沿用 requestOptions。</td>
              </tr>
              <tr>
                <td><code>ready / cancel()</code></td>
                <td>
                  ready 是开始交互的 Promise，不是整轮手势完成；cancel() 返回
                  void，结果通过回调观察。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          辅助方法接管后续指针移动、松开确认、pointercancel 与 Esc
          取消，并清理这些监听。应用仍负责移除自己添加的 pointerdown
          监听，以及卸载时取消当前手势。不要再添加第二套松开确认逻辑。
        </p>
      </section>
      <section class="article-section">
        <h2 id="example">示例：拖动控件改变 X 位置</h2>
        <p>
          以下绑定函数用于已有控件。readTarget 由你的场景订阅提供
          <code>{id, location: [x, y, z]}</code>；找不到活动对象时返回
          null。每次按下固定该对象与位置。showCommitResult 使用上一节函数。
        </p>
        ${code(
          SITE_I18N.text("组件挂载时调用，保存返回的清理函数"),
          "javascript",
          'function bindPositionDrag(control, output, readTarget) {\n  const webui = window.acquireNexusWebUI();\n  let gesture = null;\n  let busy = false;\n  let disposed = false;\n  function report(error) {\n    if (!disposed) output.textContent = `${error.code || "变换失败"}：${error.message}`;\n  }\n  function start(event) {\n    if (event.button !== 0 || busy || disposed) return;\n    try {\n      const target = readTarget();\n      if (!target) {\n        output.textContent = "请先选择一个对象。";\n        return;\n      }\n      const initial = [...target.location];\n      const startX = event.clientX;\n      busy = true;\n      gesture = webui.interaction.transform.drag(event, {\n        element: control,\n        targets: [{targetId: target.id, propertyPath: "location"}],\n        updates(pointer) {\n          return [initial[0] + (pointer.clientX - startX) * 0.01, initial[1], initial[2]];\n        },\n        onCommit(result) {\n          busy = false;\n          if (!disposed) showCommitResult(result, output);\n        },\n        onCancel(result) {\n          busy = false;\n          if (!disposed) output.textContent = result.writeErrors > 0\n            ? "恢复有错误，请核对场景。"\n            : "取消已处理，请核对当前位置。";\n        },\n        onError(error) {\n          // Keep the control locked until this failed gesture is unmounted.\n          report(error);\n        },\n      });\n      gesture.ready.catch(report);\n    } catch (error) {\n      report(error);\n    }\n  }\n  control.addEventListener("pointerdown", start);\n  return () => {\n    disposed = true;\n    control.removeEventListener("pointerdown", start);\n    gesture?.cancel();\n  };\n}',
        )}
        <p>卸载时直接请求取消，不以 active 为清理前提；指针已松开时仍可能有等待中的开始请求，由 SDK 判断是否仍可取消。</p>
        <p>
          此处每像素 0.01 个位置单位只是控件灵敏度，不是 SDK
          固定值。确认期间保持
          busy，避免第二次手势覆盖未完成的确认；发生错误后重新读取场景并重新挂载控件，而不是盲目继续写入。示例仅限制左键，应用可按自己的控件设计选择输入方式。
        </p>
      </section>
      <section class="article-section">
        <h2 id="reconcile">isSuppressed：避免旧快照覆盖拖动值</h2>
        <p>
          <code
            >webui.interaction.transform.isSuppressed(targetId,
            propertyPath)</code
          >
          判断某目标属性是否仍在本地交互抑制期。它不会自动阻止你的渲染代码；订阅回调应主动跳过正在操作的字段。
        </p>
        ${code(
          SITE_I18N.text("放在已有位置快照渲染路径中"),
          "javascript",
          'if (!webui.interaction.transform.isSuppressed(item.id, "location")) {\n  renderLocation(item.location);\n}',
        )}
        <p>
          其他对象和无关字段仍可正常更新。确认后等待权威快照校准；抑制结束不等于每一项业务都成功，仍需检查确认结果。不要用
          isSuppressed 代替权限检查或目标有效性检查。
        </p>
      </section>
      <section class="article-section">
        <h2 id="cleanup">清理与真实场景检查</h2>
        <p>
          手工 begin 创建的交互，要覆盖用户取消、组件卸载和等待 begin
          期间卸载的路径；即使组件已销毁，迟到的句柄也要取消。drag
          句柄在开始尚未完成时调用 cancel，会等开始处理后走取消路径。
        </p>
        <p>
          失去连接时停用控件，不依赖 dispose
          作为已恢复场景的证据。只有自己创建的手势由该组件管理，不要在一个控件卸载时销毁整页
          SDK。
        </p>
        <ul class="check-list">
          <li>松开后对象数值与显示一致；重复挂载不会重复处理手势。</li>
          <li>Esc 取消、指针取消和关闭控件都能结束预览。</li>
          <li>多目标最终结果完整，确认后的撤销与重做按真实记录检查。</li>
          <li>对象删除、连接失败时给出错误，不继续显示成功。</li>
        </ul>
        <p>
          以上操作和拖动手感需要在真实 Blender
          中验收。浏览器预览不能代替这项检查；完整任务路线见${link(
            "transform",
            SITE_I18N.text("变换交互教程"),
          )}。
        </p>
      </section>`;
  },
};
