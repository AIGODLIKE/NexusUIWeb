"use strict";
const SITE_FAQ_ACTION = {
  id: "faq-action",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">按钮动画不等于 Python 执行</h2>
        <p>
          先分开观察：按钮是否收到点击、网页是否发起请求、Python
          是否返回、业务结果是否正确、界面是否刷新。停在哪一步，决定下一步查哪里。
        </p>
      </section>
      <section class="article-section">
        <h2 id="page">先检查网页与连接</h2>
        <ol class="article-steps">
          <li>
            如果按钮完全点不到，先查${link(
              "faq-hit",
              SITE_I18N.text("命中区域"),
            )}，不要先修改动作注册。
          </li>
          <li>
            普通浏览器、开发服务器和远程页没有可信本地桥。实际联调要在插件的本地页面中进行。
          </li>
          <li>
            等待连接就绪，并查看调用拒绝的原始错误；只取得 SDK
            对象不表示连接已成功。
          </li>
          <li>
            页面跳转、重载或关闭后，旧文档不再是有效调用者。不要让旧异步回调继续触发业务。
          </li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="handler">检查登记、参数与业务处理</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="动作链路判断"
        >
          <table>
            <thead>
              <tr>
                <th>看到什么</th>
                <th>如何判断与处理</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>名称不匹配或未登记</td>
                <td>
                  前后端使用完全一致的名称，确认在当前插件客户端登记；不要改另一个插件的注册表。
                </td>
              </tr>
              <tr>
                <td>参数不满足要求</td>
                <td>
                  核对 JSON 结构及业务验证，保留错误结果；不能传原始 Blender
                  对象或文件句柄。
                </td>
              </tr>
              <tr>
                <td>资源写回被拒绝</td>
                <td>
                  核对资源写入声明、当前目标及实际守卫快照；不要通过删除权限或版本检查解决。
                </td>
              </tr>
              <tr>
                <td>处理函数异常</td>
                <td>
                  由作者从已有诊断读取原始原因，修复业务；通用“操作失败”不足以判断框架版本冲突。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="result">返回、刷新与重试是不同问题</h2>
        <p>
          Promise 正常返回不一定是业务成功；处理函数可以返回 {ok:
          false}。反过来，Python
          已经修改数据但页面没变化，应查${link(
            "faq-state",
            SITE_I18N.text("状态刷新"),
          )}，不要重复执行原动作。
        </p>
        <p>
          超时是页面未等到结果，不保证任务未执行或已取消。有副作用的动作在重试前先核对实际结果，避免重复创建或写入。详见${link(
            "api-page-core",
            SITE_I18N.text("网页核心接口"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">只做一次，核对实际结果</h2>
        <ul class="check-list">
          <li>一次点击对应预期的一次业务操作。</li>
          <li>成功和失败都有正确反馈。</li>
          <li>界面能反映新的实际状态，关闭重开后仍一致。</li>
        </ul>
        <p>
          如果问题仅是回调登记或页面代码，修复该处即可，不需要改框架内部接口。
        </p>
      </section>
      <p>
        仍未解决时，按${link(
          "faq-open",
          SITE_I18N.text("提供有效排障信息"),
        )}整理最小复现与原始提示，再交给插件作者判断。
      </p>`;
  },
};
