"use strict";
const SITE_API_ADAPTERS = {
  id: "api-adapters",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.pageDefinitions[name]);

    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">适配层连接状态，不提供组件库</h2>
        <p>
          框架不内置 React、Vue、Svelte 或
          Fabric。按自己的构建方式提供第三方库，再加载对应辅助脚本。三个状态适配器都使用同一
          state.store；不会把普通浏览器变成 Blender，也不会自动把网页节点转换成
          Blender 节点。
        </p>
      </section>
      <section class="article-section">
        <h2 id="react">React：组件读取状态快照</h2>
        ${definition("NexusWebUIReactModule")}${definition(
          "NexusWebUIReactHooks",
        )}
        <p>
          createWebUIHooks(React, webui?) 需要 React18或更新版本的
          useSyncExternalStore。useWebUIState(key, query?, options?)
          返回快照，默认 list；详情状态显式指定
          shape:"item"。适配器在订阅阶段创建容器，卸载时释放，避免在渲染中创建副作用。key/query/options
          内容变化会重建订阅。
        </p>
        ${code(
          SITE_I18N.text("组件代码；React 与适配脚本已经加载"),
          "javascript",
          'const { useWebUIState } = NexusWebUIReact.createWebUIHooks(React);\nfunction ObjectCount() {\n  const state = useWebUIState("blender.objects", { fields: ["id", "name"] });\n  if (state.loading) return React.createElement("p", null, "加载中");\n  if (state.error) return React.createElement("p", null, state.error.message);\n  return React.createElement("p", null, "当前列表：" + state.items.length);\n}',
        )}
        <p>
          列表可能截断，items.length 不一定是 Blender
          场景对象总数；是否有更多结果应看快照字段。
        </p>
      </section>
      <section class="article-section">
        <h2 id="vue">Vue：浅响应快照与清理</h2>
        ${definition("NexusWebUIVueModule")}${definition(
          "NexusWebUIVueComposables",
        )}${definition("NexusWebUIVueState")}
        <p>
          createWebUIComposables(Vue, webui?) 使用 Vue3
          shallowRef。useWebUIState 返回 snapshot、store、dispose；在 JavaScript
          中读取 snapshot.value，模板按 Vue
          规则解包。在组件作用域中自动清理，作用域外调用者必须
          dispose。它不自动观察一个后来被修改的 query 对象；换查询时重新创建容器并清理旧容器。
        </p>
      </section>
      <section class="article-section">
        <h2 id="svelte">Svelte：订阅与资源释放分开</h2>
        ${definition("NexusWebUISvelteModule")}${definition(
          "NexusWebUISvelteStores",
        )}${definition("NexusWebUISvelteStore")}
        <p>
          createWebUIStores(webui?) 的 stateStore 返回兼容 Svelte
          订阅的对象，不需要传入框架命名空间。订阅会立即给出当前快照；移除最后一个视图订阅不等于销毁底层宿主容器，应在所属组件销毁时调用
          dispose。
        </p>
      </section>
      <section class="article-section">
        <h2 id="components">文件与复杂画布适配</h2>
        ${definition("NexusResourceAdapter")}${definition(
          "NexusResourceAdapterContext",
        )}${definition("NexusResourceAdapterHandle")}${definition(
          "NexusResourceAdapterFabricModule",
        )}${definition("NexusResourceAdapterFabricOptions")}
        <p>
          registerAdapter 返回异步注册结果，保存 handle 并在组件卸载时调用
          unregister。canHandle 判断归属，import
          把事件转换成组件自己的数据模型，export 返回 Blob 与 MIME，dispose
          清理适配器持有的资源。不要只往复杂画布旁边插入 img 就当作组件已导入。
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
                <td>priority</td>
                <td>
                  值高的先尝试；自定义默认50，内置 canvas10、DOM0。让 canHandle
                  只命中自己的组件。
                </td>
              </tr>
              <tr>
                <td>坐标</td>
                <td>
                  ctx.point 为 CSS 页面坐标；localPoint
                  可换到元素本地坐标，组件自己的缩放和平移仍需按其坐标系统换算。
                </td>
              </tr>
              <tr>
                <td>Fabric</td>
                <td>
                  提供 canvas 与对应 fabric 命名空间，create 得到适配器，再交给
                  resourceIO.registerAdapter。支持范围以模块
                  ADAPTED_LIBRARY_VERSION_RANGE 为准，不推断所有版本兼容。
                </td>
              </tr>
              <tr>
                <td>标准接管</td>
                <td>
                  NexusFileInputTakeover 与 NexusDownloadTakeover 均提供
                  enable/disable，加载即启用。禁用只停止这一层接管，不撤销
                  Python 权限。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="cleanup">维护一份生命周期</h2>
        <p>
          不要让框架适配器和手动 state.subscribe
          同时维护同一块状态，也不要在热更新后遗留旧 DOM
          事件。适配器消费的是快照；动作、资源和业务仍调用对应公开接口。详细关联见${link(
            "api-page-core",
            SITE_I18N.text("状态容器"),
          )}、${link("api-page-files", SITE_I18N.text("资源和文件工具"))}、${link(
            "frontend",
            SITE_I18N.text("前端接入教程"),
          )}。
        </p>
      </section>`;
  },
};
