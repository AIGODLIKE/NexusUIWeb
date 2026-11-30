"use strict";
const SITE_FAQ_STATE = {
  id: "faq-state",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">先区分单次读取与持续订阅</h2>
        <p>
          state.get
          只取一份快照，不会持续监听。需要随场景变化更新的界面，应建立订阅或使用状态容器；页面自己的变量也不会自动变成
          Blender 状态。
        </p>
      </section>
      <section class="article-section">
        <h2 id="declaration">确认查询确实包含目标数据</h2>
        <ol class="article-steps">
          <li>
            自定义状态声明
            fields；查询的字段、筛选排序及条数上限必须受该状态支持。
          </li>
          <li>
            核对单项与列表形态，读取 item 或 items，不能把 get
            的外层结果当成快照。
          </li>
          <li>
            筛选条件可能把目标排除，条数限制可能截断列表；先看实际返回结果，不能从页面缺一项就推断未刷新。
          </li>
          <li>
            自定义状态的筛选排序由处理函数实现，通用参数校验不会代替业务筛选。
          </li>
        </ol>
        <p>声明与返回示例见${link("api-state", SITE_I18N.text("状态、查询与刷新"))}。</p>
      </section>
      <section class="article-section">
        <h2 id="invalidate">数据改变后通知重新读取</h2>
        <p>
          自定义 Python 状态需要在相关数据改变后失效刷新。动作可以声明
          invalidates，也可由业务在修改后调用
          state.invalidate。若变化发生在动作之外，同样需要由插件的对应变化路径通知；框架不会猜测任意自定义数据何时变化。
        </p>
        <p>
          失效通知触发重新计算，不承诺每次都推送不同结果；数据相同可能复用快照。隐藏页面也不能被要求实时呈现每个中间值，不要用紧密轮询替代正确通知。
        </p>
      </section>
      <section class="article-section">
        <h2 id="connection">检查订阅是否仍属于当前页面</h2>
        <p>
          查看订阅错误、连接信号与清理时机。普通断线由 SDK
          尝试恢复活动订阅；stale 或 session_closed
          是旧文档终止，不能等待旧句柄无限恢复。重复挂载时必须释放旧监听，卸载早于订阅完成时还要释放迟到的句柄。
        </p>
        <p>
          状态容器保留的旧值可能同时带 error，不能只看 items
          就显示“最新”。拖动属性还需避免旧快照盖住本地预览，见${link(
            "api-page-transform",
            SITE_I18N.text("变换交互"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">从数据到画面逐层核对</h2>
        <ul class="check-list">
          <li>只改变一个值，确认 Python 状态处理结果发生对应变化。</li>
          <li>确认当前页面收到新快照并更新正确的控件。</li>
          <li>关闭重开或改变筛选后，没有重复通知和过期内容。</li>
        </ul>
        <p>事件用于提示发生过什么，不适合作为重新打开页面后的唯一状态来源。</p>
      </section>
      <p>
        仍未解决时，按${link(
          "faq-open",
          SITE_I18N.text("提供有效排障信息"),
        )}整理最小复现与原始提示，再交给插件作者判断。
      </p>`;
  },
};
