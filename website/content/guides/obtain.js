"use strict";

const SITE_OBTAIN = {
  id: "obtain",
  render({ link, escape }) {
    return /* HTML */ SITE_I18N.template` <aside class="download-intro">
        <span class="download-icon" aria-hidden="true"></span>
        <div>
          <strong>源码与安装</strong>
          <p>源码包包含框架、官方示例和起步模板。</p>
        </div>
        <a href="#/guide/obtain?at=examples">安装说明 <span aria-hidden="true">→</span></a>
      </aside>
      <section class="article-section">
        <h2 id="materials">按制作方式准备材料</h2>
        <p><a href="${escape(SITE_PRODUCT.websiteUrl)}">官网</a> · <a href="${escape(SITE_PRODUCT.sourceUrl)}">项目源码</a> · <a href="${escape(SITE_PRODUCT.issuesUrl)}">问题反馈</a>。</p>
        <p>在插件内选择“下载并安装”，即可安装适合本机的运行组件。</p>
        <p>框架、官方示例和运行组件下载均免费。</p>
        <p>
          新建插件时，准备正式框架、起步模板与运行组件；迁移已有 Web 界面时，再带上自己的页面、构建产物和素材。模板与复制工具可以直接从源码使用。
        </p>
        <div
          class="table-scroll"
          role="region"
          aria-label="制作所需材料"
          tabindex="0"
        >
          <table>
            <thead>
              <tr>
                <th>材料</th>
                <th>用途</th>
                <th>拿到后先确认</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>正式框架源码</th>
                <td>放进自己的插件，提供接入能力。</td>
                <td>来源明确、文件完整，并与配套模板和清单属于同一套交付。</td>
              </tr>
              <tr>
                <th>起步模板与复制工具</th>
                <td>提供登记、开窗、通信、关闭及打包的结构。</td>
                <td>
                  确认模板目录和配套复制工具都在源码包中。
                </td>
              </tr>
              <tr>
                <th>运行组件</th>
                <td>在本机运行网页窗口。</td>
                <td>
                  与目标平台和框架匹配；在线安装时可随后取得，离线时需要提前准备
                  ZIP。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          打包自己的插件时，使用模板的复制工具加入所需框架文件。官方示例和维护工具留在源码目录。
        </p>
      </section>
      <section class="article-section">
        <h2 id="locate">在完整源码里找什么</h2>
        <ul class="check-list">
          <li><code>nexus_web/</code>：正式框架的复制来源。</li>
          <li>
            <a href="${escape(SITE_PRODUCT.templateUrl)}"><code>plugin-template/</code></a>：新插件的起步模板。
          </li>
          <li>
            <a href="${escape(SITE_PRODUCT.copyToolUrl)}"><code>copy_framework.py</code></a>：按照模板清单复制框架的工具。
          </li>
          <li>
            <code>examples/</code
            >：官方示例，用于阅读和体验，不是新插件的公共依赖。
          </li>
        </ul>
        <p>
          只有独立框架目录时，不一定有模板、复制工具和完整示例。请从同一版本的项目源码取得缺少的文件。仅持有这份手册也无法生成完整插件。
        </p>
      </section>
      <section class="article-section">
        <h2 id="examples">先从完整源码体验官方示例</h2>
        <p>
          下载并解压完整源码。在 Blender 的“编辑 → 偏好设置 → 获取扩展”中打开右上角的“存储库”，选择本地存储库“User Default”，在“高级”中查看目录。
        </p>
        <p>
          将包含 <code>blender_manifest.toml</code> 的整个源码目录复制到该存储库，命名为 <code>nexus_web_ui</code>。确认清单路径为 <code>nexus_web_ui/blender_manifest.toml</code>。如果同名目录已存在，先核对版本和自己的修改。
        </p>
        <p>
          回到偏好设置的“插件”，从右上角菜单刷新本地内容，搜索并启用 Nexus UI Web。离线安装说明见源码中的 <code>examples/panel/help-${SITE_I18N.language}.html</code>。
        </p>
        <p>
          展开插件可阅读用途、体验路线、本地帮助与许可。回到 3D
          视图侧栏，选择“Web”。缺少兼容运行组件时，先按下载卡片在线下载或用本地 ZIP
          离线安装，此时示例按钮可能尚未显示；已有兼容组件时直接复用。
          就绪后选择“示例窗口 → 悬浮界面”；“贴图工作台”在着色器编辑器右键菜单。
        </p>
        <p>
          本地帮助可以离线阅读，无需先安装运行组件。
        </p>
      </section>
      <section class="article-section">
        <h2 id="prepare">准备一个属于你的插件目录</h2>
        <ol class="article-steps">
          <li>
            先按${link("requirements", SITE_I18N.text("运行条件"))}确认
            Blender、平台和开发工具。
          </li>
          <li>
            在框架仓库之外选择一个新的插件目录。保留原始源码作为读取来源，不直接把框架仓库改成自己的插件。
          </li>
          <li>
            将完整起步模板放入新目录，按首次制作教程统一修改插件标识、类名和显示文字，保留版权与许可。
          </li>
          <li>
            在新插件中准备好模板的打包清单，再运行配套复制工具，把清单允许的框架文件加入新插件。
          </li>
          <li>
            保留网页、Python
            和清单之间的路径对应。修改或新增文件后，检查它是否会随插件交付。
          </li>
        </ol>
        <p>
          具体命令、目录树与名称替换表集中在<a
            href="#/guide/first-addon?at=prepare"
            >“准备自己的插件目录”</a
          >。已有插件请按接入或更新流程操作。
        </p>
      </section>
      <section class="article-section">
        <h2 id="copy-scope">哪些内容带走，哪些留在仓库</h2>
        <div
          class="table-scroll"
          role="region"
          aria-label="复制与交付范围"
          tabindex="0"
        >
          <table>
            <thead>
              <tr>
                <th>内容</th>
                <th>处理方式</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>模板自有文件</th>
                <td>作为插件起点，按自己的功能修改并保留必要归属。</td>
              </tr>
              <tr>
                <th>正式框架文件</th>
                <td>通过复制工具按清单加入，不混入缓存或临时文件。</td>
              </tr>
              <tr>
                <th>本地页面与所需资源</th>
                <td>
                  随插件交付；使用前端工具时带构建产物，不要求用户运行开发工程。
                </td>
              </tr>
              <tr>
                <th>运行组件</th>
                <td>独立安装或单独交付 ZIP，不嵌套进插件包。</td>
              </tr>
              <tr>
                <th>离线手册、质量检查、维护工具、官方示例</th>
                <td>不作为新插件的运行依赖。需要参考时阅读对应材料。</td>
              </tr>
              <tr>
                <th>仓库根目录的 CEF、缓存与本机配置</th>
                <td>不复制、不打包。它们不同于正式框架内部的 cef 源码目录。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="source-check">复制工具拒绝时，先查原因</h2>
        <details class="article-details">
          <summary>目标已经存在框架目录</summary>
          <p>
            工具会拒绝覆盖，防止把新建和更新混在一起。确认是否选错目标，或这个插件已经完成接入；现有插件需要升级时，按它自己的更新流程处理，不删除原目录后盲目重试。
          </p>
        </details>
        <details class="article-details">
          <summary>清单或源码身份不匹配</summary>
          <p>
            确认框架、模板和复制工具来自同一套完整材料。文件缺失或版本混用时，重新从同一版本的源码取得这三项材料，再运行检查。
          </p>
        </details>
        <details class="article-details">
          <summary>复制成功，是不是已经安装好了？</summary>
          <p>
            不是。复制成功只说明准备了框架文件；还要启用插件、安装匹配运行组件、打开窗口并完成一次实际操作。完整步骤见首次制作教程。
          </p>
        </details>
      </section>
      <section class="article-section">
        <h2 id="next">继续完成第一次开窗</h2>
        <div class="reading-next">
          <a href="#/guide/first-addon"
            ><span>开始制作</span><strong>制作第一个插件 →</strong>
            <p>从模板和复制命令，到安装、开窗与一次场景读取。</p></a
          >
          <a href="#/guide/runtime"
            ><span>出现安装提示时</span><strong>安装运行组件 →</strong>
            <p>选择在线或离线方式，并核对安装后的结果。</p></a
          >
        </div>
      </section>`;
  },
};
