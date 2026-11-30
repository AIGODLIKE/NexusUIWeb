"use strict";
const SITE_API_INSTALL = {
  id: "api-install",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);

    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">面向安装脚本的入口</h2>
        <p>
          普通使用者优先使用插件的下载卡片。命令行供需要明确安装过程的作者使用：使用
          Python 3.11 或更高版本，让 nexus_web
          的父目录位于模块搜索路径中。它安装当前电脑对应的用户级公共运行组件，不是安装
          Blender
          插件，也不负责跨平台构建。执行安装前关闭所有正在使用该运行组件的
          Blender。
        </p>
      </section>
      <section class="article-section">
        <h2 id="commands">先查看帮助，再选择来源</h2>
        ${code(
          SITE_I18N.text("在包含 nexus_web 的目录中执行；不会启动 Blender"),
          "sh",
          "python3 -m nexus_web.runtime_downloader --help\npython3 -m nexus_web.runtime_downloader install --help",
        )}${code(
          SITE_I18N.text("本地安装；将路径换成已取得的当前平台运行组件 ZIP 的绝对路径"),
          "sh",
          'python3 -m nexus_web.runtime_downloader install --zip "/absolute/path/runtime.zip"',
        )}${code(
          SITE_I18N.text("在线安装；执行前核对当前发行材料的下载来源"),
          "sh",
          "python3 -m nexus_web.runtime_downloader install --online",
        )}
        <p>
          在线入口使用当前框架配置的下载清单，自动选择匹配的运行组件。--zip
          安装离线进行。网页本身不会执行这些命令。
        </p>
      </section>
      <section class="article-section">
        <h2 id="flags">参数与确认</h2>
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
                <td>--online / --zip PATH</td>
                <td>
                  必须二选一。ZIP
                  必须使用已存在文件的绝对路径，并通过平台、协议、身份及完整性验证。
                </td>
              </tr>
              <tr>
                <td>--manifest-url URL</td>
                <td>
                  仅用于在线来源覆盖；离线模式同时传入会报用法错误。不要把地址替换理解为绕过兼容性校验。
                </td>
              </tr>
              <tr>
                <td>--yes</td>
                <td>
                  跳过交互确认，适合已经明确授权的安装脚本。省略时仅 y 或 yes
                  继续，其余回答或输入结束均取消。
                </td>
              </tr>
              <tr>
                <td>--json</td>
                <td>仅将最终结果输出为 JSON，不会跳过安装确认。未传 --yes 时，标准输出还会包含确认说明与提示；已明确获准执行的自动安装脚本应组合使用 --yes --json。JSON 格式不是安装完成的额外保证。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          参数解析失败由命令行解析器报告，不保证也是最终 JSON 结构。脚本应先检查退出状态，再按上述模式处理最终结果；不要把含交互提示的整段标准输出当作一个 JSON 文档。
        </p>
      </section>
      <section class="article-section">
        <h2 id="result">退出状态与结果</h2>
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
                <td>0</td>
                <td>安装完成且已复核当前公共指针。</td>
              </tr>
              <tr>
                <td>1</td>
                <td>取消，包括用户未确认或中断安装等待；确认提示中的直接中断不保证使用此状态。</td>
              </tr>
              <tr>
                <td>2</td>
                <td>参数或当前环境不符合使用条件。</td>
              </tr>
              <tr>
                <td>10</td>
                <td>网络、无匹配包或下载目标变化。</td>
              </tr>
              <tr>
                <td>11</td>
                <td>安装包无效。</td>
              </tr>
              <tr>
                <td>12</td>
                <td>运行组件正在使用。</td>
              </tr>
              <tr>
                <td>13</td>
                <td>安装失败、空间不足、后台异常或已有作业占用。</td>
              </tr>
              <tr>
                <td>14</td>
                <td>安装后的复核失败。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          JSON 结果含 ok、code、message，存在时才含
          detail、package_id。package_id
          是包身份，不是磁盘路径。传输完成不等于解压、验证、激活和复核完成；只有最终成功结果才表示本次安装已完成。
        </p>
      </section>
      <section class="article-section">
        <h2 id="cancel">取消、占用和安装后核对</h2>
        <p>
          安装执行期间按 Ctrl+C 会结束当前等待并报告取消；后台安装进程仍需安全收尾，不能立即把它理解为磁盘事务已经回滚。若仍停留在开始安装前的确认提示，Ctrl+C 会交给解释器终止，不保证返回 JSON 或退出状态 1。出现占用时关闭使用中的 Blender，等待已有作业结束，不强删公共目录或手写 current.json。
        </p>
        <ol class="article-steps">
          <li>检查最终退出状态与提示。</li>
          <li>重新启动 Blender，从插件原有入口打开窗口。</li>
          <li>执行一项插件原有操作，确认内容与交互符合预期。</li>
        </ol>
        <p>
          命令行安装成功不证明所有
          GPU、窗口或业务功能通过。进一步见${link(
            "runtime",
            SITE_I18N.text("运行组件指南"),
          )}与${link("faq-install", SITE_I18N.text("下载和安装排障"))}。
        </p>
      </section>`;
  },
};
