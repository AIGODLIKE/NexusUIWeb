"use strict";
const SITE_GUIDE_SECURITY = {
  id: "security",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="origin">可信页面由加载方式和当前文档决定</h2>
        <p>
          “文件存在本机”不自动代表拥有 Blender
          操作能力。框架只向当前插件客户端的可信本地文档提供通信；文档重载和导航都会影响当前身份。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="页面来源与能力"
        >
          <table>
            <thead>
              <tr>
                <th>来源或边界</th>
                <th>能力与限制</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>插件的可信本地页面</td>
                <td>
                  通过正式本地入口加载，可使用该客户端的公开动作、状态、事件、资源与交互。
                </td>
              </tr>
              <tr>
                <td>普通浏览器预览</td>
                <td>
                  可以检查前端内容，没有宿主桥；手册演示不会连接本机 Blender。
                </td>
              </tr>
              <tr>
                <td>回环开发服务器</td>
                <td>用于页面开发显示，不注入业务桥。</td>
              </tr>
              <tr>
                <td>远程页面或本地页跳转到外部地址</td>
                <td>
                  按既有普通网页边界显示，不因此获得本地插件接口；远程桥接方向不在当前支持范围。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          当前本地文档使用运行组件内部接管的虚拟 localhost 来源，不要求作者启动
          HTTP
          服务器。它与普通回环开发服务器不是同一种加载方式，不能只凭地址看起来像
          localhost 判断权限。
        </p>
      </section>
      <section class="article-section">
        <h2 id="roots">页面文件与运行资源分别管理</h2>
        <p>
          本地入口相对已注册资源根，路径解析后必须仍在根内。HTML、样式和辅助脚本按各自相对路径加载，不能通过
          ..
          跨到其他插件目录。不同插件与客户端即使使用相同根名称，也不会因此共享资源。
        </p>
        <p>
          运行时图片、文件与网格通过公开资源入口发布，网页收到资源引用，再取得内容或临时地址。一次性资源能力使用
          nexus-web
          资源通道；它不是可任意读取磁盘、加载脚本或跨插件借用的公共地址。详见${link(
            "api-resources",
            SITE_I18N.text("资源与文件配置"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="scripts">可信本地页也有脚本约束</h2>
        <p>
          当前策略允许外部脚本和样式，并允许相应 HTTP(S)
          网络资源与连接；样式可以使用内联声明。禁止内联脚本、eval、iframe
          嵌入页面、object、表单提交和外部 base
          地址等行为。网络访问还受实际服务、浏览器规则和系统权限影响。
        </p>
        <p>
          能从网络加载脚本不等于该脚本安全。第三方代码在本地页面执行时，应按你信任的页面依赖管理；这套来源隔离不是第三方代码或导入文件的内容审计。不要把“不跨插件读取”理解为自动消除了插件自身引入的风险。
        </p>
        <p>
          前端写法见${link("page-resources", SITE_I18N.text("本地页面与资源路径"))}；有明确 CSP
          错误时修正脚本组织，不让用户放宽整套策略。
        </p>
      </section>
      <section class="article-section">
        <h2 id="writes">资源上传不等于写入业务目标</h2>
        <p>
          上传把网页字节放入临时资源区。需要由动作消费时，Python
          声明相应资源写入权限；处理函数取得的临时文件只在该次动作范围内可用。声明状态守卫的写回还需匹配当前目标与快照，不能让网页按任意对象名称或
          Python 路径决定写到哪里。
        </p>
        <p>
          这些校验不能代替业务验证。处理函数仍需确认输入、允许操作的对象和结果；不要把页面传来的“用户发起”字段当成额外的真实授权证明。权限拒绝时应核对实际契约，而不是删除保护字段。
        </p>
      </section>
      <section class="article-section">
        <h2 id="files">导入导出不会给页面真实磁盘路径</h2>
        <p>
          原生文件选择、桌面拖入和粘贴通过资源流程交付引用；保存目标也以不透明引用表达。页面应检查每项导入或保存结果，不把选择结束当作任务成功。
        </p>
        <p>
          文件类型和预算约束有助于控制允许的输入，但不是内容安全审计。上传、导入租约、临时读取
          URL
          与保存目标具有不同寿命；文档失效后不应继续复用旧票据。用户取消是正常结果，不应触发无限重试。
        </p>
        <p>
          支持方式见${link("file-import", SITE_I18N.text("文件导入"))}和${link(
            "file-export",
            SITE_I18N.text("文件导出"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="limits">不能据此推导出的能力</h2>
        <ul class="check-list">
          <li>不能从普通网页直接取得或伪造本地业务桥。</li>
          <li>
            不能读取其他插件注册的资源，或把旧文档的引用长期保存作为文件地址。
          </li>
          <li>不能把 Cookie、缓存复用范围当成资源授权范围。</li>
          <li>
            不能通过修改身份、关闭保护或拼接内部地址把未支持的远程联调变成正式功能。
          </li>
        </ul>
        <p>
          遇到接口限制先核对${link("faq-action", SITE_I18N.text("动作排查"))}或${link(
            "faq-resource",
            SITE_I18N.text("资源排查"),
          )}，保留实际拒绝原因，再由作者判断业务该如何调整。
        </p>
      </section>`;
  },
};
