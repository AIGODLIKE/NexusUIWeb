"use strict";

const SITE_RUNTIME_GUIDE = {
  id: "runtime",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template` <section class="article-section">
        <h2 id="purpose">它与插件分开安装</h2>
        <p>
          运行组件是让网页在 Blender
          内运行所需的本机程序。你的插件携带网页、Python
          和框架，运行组件放在当前用户的公共位置；不需要把它复制到每个插件里，也不需要自行编译
          CEF。
        </p>
        <p>
          已经拿到插件的使用者可以按本页说明，在 Blender
          中安装；正在制作插件的作者，则在${link(
            "first-addon",
            SITE_I18N.text("首次制作教程"),
          )}启用插件后按提示继续。安装前先确认${link(
            "requirements",
            SITE_I18N.text("平台与 Blender 版本"),
          )}符合要求。
        </p>
        <p>
          在 Blender 的安装卡片中选择“下载并安装”，即可取得适合当前平台的运行组件。离线安装时，选择“本地安装包…”并打开对应平台的 ZIP 文件。包内的许可目录包含第三方源码、许可和构建说明。
        </p>
      </section>
      <section class="article-section">
        <h2 id="prompt">什么时候会出现卡片</h2>
        <p>
          插件启用并成功绑定框架后，发现运行组件缺失、损坏或不兼容时，可以显示内置安装卡片；不要求网页窗口先成功打开。显示缺失提示本身不会开始下载。
        </p>
        <p>
          如果没有卡片也没有窗口，先检查插件是否启用、有无报错，以及是否进入正确的插件入口。曾经关闭提示后没有再次出现时，可先保存工作、重启
          Blender，再启用插件并尝试打开。不要把“没看见卡片”当作组件一定完整。
        </p>
        <p>
          在 Blender 中打开插件的安装卡片，选择在线或离线安装。
        </p>
      </section>
      <section class="article-section">
        <h2 id="online">方式一：在线下载并安装</h2>
        <p>${link("runtime", SITE_I18N.text("Mac 提示无法打开组件？查看首次放行步骤"), "macos-approval")}</p>
        <ol class="article-steps">
          <li>
            在支持的平台中启用插件，进入插件的网页窗口入口，查看安装卡片。
          </li>
          <li>
            确认允许这次联网下载后，点击<strong>下载并安装</strong>。系统按平台和兼容条件选择组件，不需要自己猜包名。
          </li>
          <li>
            等待下载、校验、解压和安装完成。下载到 100%
            仍不等于全部完成，后面还有安装与启动。
          </li>
          <li>
            若提示组件正在使用，关闭 Web 窗口及其他正在使用 Nexus UI Web 的
            Blender，再按提示继续。
          </li>
          <li>
            看到“运行组件已就绪，插件现在可以使用。”后，回到插件入口打开窗口，完成本页后面的实际检查。
          </li>
        </ol>
        <h3 id="macos-approval">Mac 首次下载后如何放行</h3>
        <p>当前运行组件使用本地签名，尚未经过 Apple 公证。确认信任来源并愿意运行后，按以下三步操作。</p>
        <ol class="article-steps">
          <li>保持 Blender 和原下载卡片打开。系统提示未打开 NexusWebUIRuntime 时，点“完成”。</li>
          <li>前往“系统设置 → 隐私与安全”（部分版本称“隐私与安全性”），在“安全性”中点“仍要打开”，按系统提示确认。</li>
          <li>回到原下载卡片点“重试”，安装成功后打开示例。</li>
        </ol>
        <p>更新后可能需要再次确认。若单位策略禁止放行，请联系管理员。</p>
        <p>
          如果 Blender
          当前不允许联网，卡片会说明原因；无法联网的环境可以改用本地安装包。
        </p>
      </section>
      <section class="article-section">
        <h2 id="offline">方式二：使用本地安装包</h2>
        <ol class="article-steps">
          <li>
            选择已取得的运行组件 ZIP。请先核对它适用于当前电脑，并与插件要求的版本匹配。
          </li>
          <li>保留 ZIP 原样，不自行重打包，不把文件拆开粘贴到插件目录。</li>
          <li>在卡片中点击<strong>本地安装包…</strong>，选中这份 ZIP。</li>
          <li>
            等待校验和安装。离线入口不联网，但同样检查安装包结构与兼容性，不会因“本地文件”跳过检查。
          </li>
          <li>出现就绪提示后，在 Blender 中打开实际插件窗口。</li>
        </ol>
        <p>
          如果已有可用组件，Blender 可能不会显示安装卡片。需要手动更换版本时，先保存工作并退出 Blender。然后在包含 nexus_web 的插件目录中使用 Python 3.11 运行以下命令，把示例路径换成运行组件 ZIP 的绝对路径。
        </p>
        ${code(
          SITE_I18N.text("手动安装"),
          "shell",
          'python -m nexus_web.runtime_downloader install --zip "/absolute/path/runtime.zip"',
        )}
        <p>
          提示安装包无效时，先确认选的不是插件 ZIP、Mac 与 Windows
          没有选反，并向提供方核对文件完整性。不要改包名或解压后拼接文件来绕过校验。
        </p>
      </section>
      <section class="article-section">
        <h2 id="download-controls">暂停、继续与清空缓存</h2>
        <div
          class="table-scroll"
          role="region"
          aria-label="下载操作的作用"
          tabindex="0"
        >
          <table>
            <thead>
              <tr>
                <th>按钮</th>
                <th>什么时候使用</th>
                <th>会发生什么</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>暂停</th>
                <td>下载过程中需要暂时停止。</td>
                <td>停止当前下载，保留可用于后续继续的下载数据。</td>
              </tr>
              <tr>
                <th>继续</th>
                <td>下载暂停后，准备继续。</td>
                <td>
                  尝试续传；是否能复用已有数据取决于服务器与下载文件状态。
                </td>
              </tr>
              <tr>
                <th>重试</th>
                <td>排除网络、空间等原因之后。</td>
                <td>再次尝试作业，不代表错误原因已自动消失。</td>
              </tr>
              <tr>
                <th>重新选择安装包…</th>
                <td>本地 ZIP 无效或不匹配。</td>
                <td>选择另一份正确的组件 ZIP。</td>
              </tr>
              <tr>
                <th>清空缓存</th>
                <td>存在下载缓存，且当前状态允许清理时。</td>
                <td>
                  清理下载数据，下次可能需要重新下载；不是卸载当前已安装组件。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          按钮随作业状态出现，并非一直全部可用。活动安装进程仍占用下载目录时会拒绝清理；此时不要手动删除公共运行目录。校验、解压和安装也不是普通下载阶段，按卡片当前可用操作处理。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">怎样判断真的可用</h2>
        <ul class="check-list">
          <li>
            <strong>安装完成：</strong
            >不只看下载进度，还要确认没有停留在校验、安装或启动错误。
          </li>
          <li>
            <strong>窗口可见：</strong
            >从实际插件入口打开网页窗口，内容应完整显示，而不只是普通浏览器能看见。
          </li>
          <li>
            <strong>输入有效：</strong
            >试用一个普通控件，检查文字输入、点击或窗口拖动。
          </li>
          <li>
            <strong>业务有效：</strong
            >按起步教程执行一次只读场景查询，检查网页显示的结果与当前场景一致。
          </li>
          <li>
            <strong>关闭有效：</strong>关闭并重新打开窗口，确认能正常继续使用。
          </li>
        </ul>
        <p>
          看到“已找到组件”后，打开插件窗口并试用一项功能。
        </p>
      </section>
      <section class="article-section">
        <h2 id="errors">常见提示怎么处理</h2>
        <div
          class="table-scroll"
          role="region"
          aria-label="安装提示与处理办法"
          tabindex="0"
        >
          <table>
            <thead>
              <tr>
                <th>提示或现象</th>
                <th>先做什么</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>下载失败</th>
                <td>
                  检查网络和 Blender 在线访问条件；恢复后重试，或改用匹配的本地
                  ZIP。
                </td>
              </tr>
              <tr>
                <th>没有可用于此电脑的运行组件</th>
                <td>
                  核对支持平台、架构与配套来源；重复下载或改文件名不能解决不匹配。
                </td>
              </tr>
              <tr>
                <th>磁盘空间不足</th>
                <td>
                  为下载、解压与安装留出空间。不要只按 ZIP
                  大小估算，也不要误删当前正在使用的组件。
                </td>
              </tr>
              <tr>
                <th>组件正在使用</th>
                <td>
                  关闭 Web 窗口和其他使用组件的
                  Blender；保存工作后再按提示处理，避免强行覆盖正在运行的程序。
                </td>
              </tr>
              <tr>
                <th>已有安装任务</th>
                <td>
                  检查另一个 Blender
                  或安装进程是否正在处理，等待其结束；不要同时启动多份安装。
                </td>
              </tr>
              <tr>
                <th>安装完成，但运行组件未能启动</th>
                <td>
                  记下系统提示，检查程序被阻止的原因，再重试或联系插件提供方。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          需要进一步诊断时，提供操作步骤、提示原文、Blender
          版本、系统架构、框架来源与使用的安装方式。不要发送密码、私钥或无关个人文件。
        </p>
      </section>
      <section class="article-section">
        <h2 id="updates">更新与离线来源</h2>
        <p>
          替换插件内嵌的框架前，先退出 Blender。重新打开并启用插件后，只要 Blender 允许联网，框架就会在后台检查已安装的组件。发现兼容新版时，卡片会列出当前版本、新版本和下载大小，点击“下载并更新”即可安装。在线和本地 ZIP 安装的组件都可以检查更新。
        </p>
        <p>
          历史包没有版本记录时显示“未记录”，提供兼容组件的“下载并安装”按钮。检查不会自动下载安装；本地 ZIP 安装过程本身仍保持离线。运行组件独立使用三段数字版本；更新它不会更新插件内的框架源码或插件业务。
        </p>
        <p>
          安装器管理公共目录中的当前版本。不要手动拷贝、拼接运行文件，或把多个插件的框架副本合并成一份。
        </p>
      </section>
      <section class="article-section">
        <h2 id="next">回到你的第一个工具</h2>
        <div class="reading-next">
          <a href="#/guide/first-addon?at=verify"
            ><span>已经准备好插件</span><strong>打开并检查结果 →</strong>
            <p>完成一次场景读取，确认界面与业务接通。</p></a
          >
          <a href="#/guide/obtain"
            ><span>还缺源码或模板</span><strong>准备制作材料 →</strong>
            <p>先拿齐插件所需的文件，再开始首次制作。</p></a
          >
        </div>
      </section>`;
  },
};
