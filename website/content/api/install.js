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
                <td>仅将最终结果输出为 JSON，不会跳过安装确认。未传 --yes 时，--json 模式的确认提示写到标准错误（stderr），标准输出（stdout）仍只保留一条最终 JSON；已明确获准执行的自动安装脚本应组合使用 --yes --json，避免等待交互输入。JSON 格式不是安装完成的额外保证。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          命令行语法解析失败由参数解析器直接以退出码 2 报告，不输出最终 JSON；解析通过后的用法错误（如离线传入 --manifest-url，或 --zip 不是已存在的绝对路径且无法续用已有本地任务）则以退出码 2 输出原因码 usage。脚本应先检查退出码，再按上述规则解析 stdout 的单条 JSON 结果。
        </p>
      </section>
      <section class="article-section">
        <h2 id="result">退出状态与结果</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="退出码与原因码对照"
        >
          <table>
            <thead>
              <tr>
                <th>退出码</th>
                <th>JSON 原因码</th>
                <th>触发条件与说明</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>0</td>
                <td>ok</td>
                <td>安装完成且已复核当前公共指针与就绪标记，或现有运行组件已可用。</td>
              </tr>
              <tr>
                <td>1</td>
                <td>cancelled</td>
                <td>用户未确认、输入结束，或在确认提示及安装等待阶段按 Ctrl+C 取消。</td>
              </tr>
              <tr>
                <td>2</td>
                <td>usage（语法错误时无 JSON）</td>
                <td>语法解析失败直接退出 2 且无结果 JSON；解析通过后的用法错误返回原因码 usage。</td>
              </tr>
              <tr>
                <td>10</td>
                <td>network、invalid_manifest、incompatible、no_package、target_changed</td>
                <td>禁止联网或下载失败、清单无效、无适用包，以及在线或本地核对阶段发现组件不兼容或下载目标/本地包变化。</td>
              </tr>
              <tr>
                <td>11</td>
                <td>invalid_package</td>
                <td>安装包校验或解压阶段发现包无效或损坏。</td>
              </tr>
              <tr>
                <td>12</td>
                <td>in_use</td>
                <td>运行组件正被其他 Blender 实例占用。</td>
              </tr>
              <tr>
                <td>13</td>
                <td>install_failed、busy</td>
                <td>当前平台不受支持、磁盘空间不足、任务目录不可写或被占用、安装事务失败、后台异常或安装后清理未完成返回 install_failed；已有其他安装作业占用返回 busy。</td>
              </tr>
              <tr>
                <td>14</td>
                <td>start_failed、incompatible、invalid_package</td>
                <td>安装后复核失败：公共指针或就绪标记异常返回 start_failed；复核已装组件身份不兼容或无法核验时，按复核阶段返回退出码 14 并搭配 incompatible 或 invalid_package。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          JSON 结果的必填字段为 ok、code、message，可选字段仅在存在时输出 detail、package_id；全部 13 个 JSON 原因码见上表，同一原因码会因发生阶段不同而对应不同退出码（如 incompatible 可对应 10 或 14，invalid_package 可对应 11 或 14）。package_id 是包身份，不是磁盘路径。传输完成不等于解压、验证、激活和复核完成；只有最终成功结果才表示本次安装已完成。
        </p>
      </section>
      <section class="article-section">
        <h2 id="cancel">取消、占用和安装后核对</h2>
        <p>
          确认提示阶段按 Ctrl+C 会由安装器捕获并按取消处理，返回退出码 1（--json 模式下输出 code 为 cancelled 的 JSON）。安装执行期间按 Ctrl+C 会结束当前等待并同样报告取消；后台安装进程仍需安全收尾，不能立即把它理解为磁盘事务已经回滚。出现占用时关闭使用中的 Blender，等待已有作业结束，不强删公共目录或手写 current.json。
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
