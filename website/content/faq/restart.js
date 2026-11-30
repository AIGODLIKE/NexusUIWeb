"use strict";
const SITE_FAQ_RESTART = {
  id: "faq-restart",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">重启要求与身份冲突不是同一件事</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="版本提示分流"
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
                <td>restart_required：需要重启</td>
                <td>
                  当前已有服务仍被使用，较新的调用副本不能在此时接管。保存工作、正常退出
                  Blender 再启动。
                </td>
              </tr>
              <tr>
                <td>provider identity conflict：身份冲突</td>
                <td>
                  磁盘副本声称相同身份却内容或接口不一致，或身份缺失、格式不明。先让维护者修复材料，再完整重启。
                </td>
              </tr>
              <tr>
                <td>运行组件缺失或不兼容</td>
                <td>
                  这是本机运行包条件，按${link(
                    "faq-install",
                    SITE_I18N.text("运行组件安装说明"),
                  )}处理，不等同于框架副本冲突。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="evidence">不要只比较插件显示版本</h2>
        <p>
          插件业务版本、内嵌框架发行版本、框架兼容代次和公共运行组件协议各有用途。两个插件版本不同不等于冲突；同发行版本的框架也可能来自不同开发快照。诊断应以实际来源、身份和服务状态为准。
        </p>
        <p>
          记录原始提示及已启用的相关插件；维护者核对当前服务者与候选来源。不要通过改插件名称、调整启用顺序或随意提高内部编号决定谁生效。
        </p>
      </section>
      <section class="article-section">
        <h2 id="repair">按对应原因恢复</h2>
        <ol class="article-steps">
          <li>
            普通重启要求：保存工作，退出正在使用该服务的
            Blender，再正常启动。只关闭示例窗口不算重启。
          </li>
          <li>
            身份冲突：向插件或框架提供方取得一致的完整材料，由其核对身份与配套文件。重启不能修复磁盘冲突。
          </li>
          <li>
            存在未结束的文件对话框或真实操作：先完成或正常取消，不强行替换仍在使用的服务。
          </li>
          <li>
            修复后重新启动并检查原入口；不要自动更新其他插件或把多个副本合并成一个目录。
          </li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="avoid">不要绕过材料校验</h2>
        <p>
          复制或打包提示生成身份过期时，交由维护者按可信来源重新生成，不手改摘要、版本或兼容编号。当前不支持热替换：磁盘已更新、网页刷新成功与运行中的
          Python 已换成新版，是不同事实。
        </p>
        <p>
          共享运行服务不改变每个插件携带完整框架副本的方式。兼容说明见${link(
            "compatibility",
            SITE_I18N.text("版本兼容与升级"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">用重新启动后的实际结果判断</h2>
        <ul class="check-list">
          <li>同一入口不再出现原来的身份或重启错误。</li>
          <li>窗口、业务与关闭流程正常。</li>
          <li>
            需要报告兼容性时明确检查的真实组合，不把一次成功扩大为所有历史版本均兼容。
          </li>
        </ul>
      </section>
      <p>
        仍未解决时，按${link(
          "faq-open",
          SITE_I18N.text("提供有效排障信息"),
        )}整理最小复现与原始提示，再交给插件作者判断。
      </p>`;
  },
};
