"use strict";

const SITE_GUIDE_ACTION_STATE = {
  id: "action-state",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="flow">一次操作怎样走完两端</h2>
        <ol class="article-steps">
          <li>用户点击网页按钮，页面收集必要参数。</li>
          <li>页面异步调用已登记的动作。</li>
          <li>Python 校验参数和当前场景条件，执行业务，返回可序列化结果。</li>
          <li>页面显示成功或失败；受影响的状态通知刷新。</li>
          <li>订阅者取得新的真实快照，更新列表或面板。</li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="choose">动作、状态与事件怎样选择</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="通信方式"
        >
          <table>
            <thead>
              <tr>
                <th>需求</th>
                <th>使用什么</th>
                <th>原因</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>点击创建或修改</td>
                <td>动作</td>
                <td>一次请求需要参数、结果和失败处理。</td>
              </tr>
              <tr>
                <td>显示当前对象或进度</td>
                <td>状态</td>
                <td>新打开页面也能读取当前事实。</td>
              </tr>
              <tr>
                <td>提示任务刚刚完成</td>
                <td>事件</td>
                <td>它表达一次发生，不代替持久数据。</td>
              </tr>
              <tr>
                <td>显示图片或文件</td>
                <td>资源引用</td>
                <td>传引用，再按需要取内容，避免传本机路径。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="start">先完成只读，再增加修改</h2>
        <p>
          从${link(
            "first-addon",
            SITE_I18N.text("制作第一个插件"),
          )}读取场景开始，确认页面在可信本地窗口中运行、绑定后登记动作、两端名称相同。再按${link(
            "actions",
            SITE_I18N.text("调用 Python"),
          )}增加业务参数。
        </p>
        <p>
          确认一次调用正常后，使用${link(
            "state",
            SITE_I18N.text("状态订阅"),
          )}减少反复手动读取。若
          Blender 自身发生变化，插件要通过已知的数据变化通知调用
          invalidate；框架不会自动观察所有业务数据。
        </p>
      </section>
      <section class="article-section">
        <h2 id="errors">把业务拒绝和通信失败分开</h2>
        <p>
          例如“没有活动对象”可以是动作正常返回的业务拒绝；脚本未登记、连接失效或参数无法编码则可能使异步调用失败。页面两种情况都应说明原因，不应只把按钮变灰，也不要一律显示“操作成功”。
        </p>
        <p>
          返回字符串、数字、布尔、数组、对象或空值，不直接返回 Blender
          对象、路径对象或向量实例。动作处理位于 Blender
          主线程，长循环会阻塞界面，不能因为网页使用 await 就认为 Python
          在后台运行。
        </p>
      </section>
      <section class="article-section">
        <h2 id="accept">用一条真实链路确认结果</h2>
        <ul class="check-list">
          <li>初次打开读取的是实际场景，不是演示常量。</li>
          <li>用户动作改变业务后，返回结果与实际对象一致。</li>
          <li>从 Blender 原入口修改后，网页通过状态刷新得到新值。</li>
          <li>重复打开页面没有重复订阅或重复执行。</li>
        </ul>
        <p>事件使用与断线处理见${link("events", SITE_I18N.text("事件与连接状态"))}。</p>
      </section>`;
  },
};
