"use strict";
const SITE_FAQ_INSTALL = {
  id: "faq-install",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">先区分插件包与运行组件包</h2>
        <p>
          运行组件让网页在本机运行，它与插件分开交付。选择插件 ZIP
          不能安装运行组件，Mac 与 Windows
          的包也不能互换。显示下载卡片不等于已经开始联网或安装。
        </p>
      </section>
      <section class="article-section">
        <h2 id="route">选择正确的恢复入口</h2>
        <ol class="article-steps">
          <li>有网络且允许 Blender 联网时，使用卡片的“下载并安装”。</li>
          <li>
            离线时使用“本地安装包…”，选择提供方给出的匹配运行组件
            ZIP；本地安装仍会校验结构与兼容性。
          </li>
          <li>
            包不匹配时用“重新选择安装包…”，不要重命名、拆包拼接或修改身份绕过校验。
          </li>
          <li>
            进度到 100%
            后继续等待校验和安装结果；“运行组件已就绪，插件现在可以使用。”与下载完成不是同一状态。
          </li>
        </ol>
        <p>
          详细操作见${link(
            "runtime",
            SITE_I18N.text("安装与检查运行组件"),
          )}。请使用项目提供方确认的兼容安装包。
        </p>
      </section>
      <section class="article-section">
        <h2 id="errors">根据实际提示处理</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="安装失败类型"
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
                <td>网络失败或禁止联网</td>
                <td>
                  核对网络和 Blender
                  在线访问条件；修复后重试，或使用匹配的离线包。
                </td>
              </tr>
              <tr>
                <td>磁盘空间不足</td>
                <td>空间要覆盖下载、解压与安装，不能只按压缩包大小估计。</td>
              </tr>
              <tr>
                <td>组件正在使用或已有安装任务</td>
                <td>
                  保存工作，关闭正在使用组件的 Blender
                  或等待已有任务结束；不要强行覆盖程序或同时多次安装。
                </td>
              </tr>
              <tr>
                <td>安装文件损坏或不兼容</td>
                <td>
                  向提供方重新取得匹配材料；重复点击不能修复包内身份或平台不匹配。
                </td>
              </tr>
              <tr>
                <td>安装完成但启动失败</td>
                <td>
                  保留具体提示，判断系统阻止、原生桥或运行程序错误。文件存在不能证明组件可用。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="cache">卡片关闭与缓存处理</h2>
        <p>
          关闭卡片不表示问题已解决，也不等于卸载。先确认插件成功启用并绑定；有新的缺包事件时卡片可以再次显示。必要时保存工作后正常重启并从插件入口重现，不反复启停所有插件。
        </p>
        <p>
          “清空缓存”处理的是下载数据，不是通用修复按钮；安装任务仍在占用时不要手工删除公共目录。当前有效组件由安装器管理，不能从源码缓存目录随便复制一个运行程序替代。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">完成后回到真实插件检查</h2>
        <ul class="check-list">
          <li>卡片不再停留在安装或启动错误。</li>
          <li>从插件入口打开实际网页窗口。</li>
          <li>完成一项原有功能并核对结果，再正常关闭。</li>
        </ul>
        <p>
          若仍失败，反馈安装方式、平台、提示原文和使用的包来源；不要把下载日志中无关个人路径或凭据公开。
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
