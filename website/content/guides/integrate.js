"use strict";

const SITE_GUIDE_INTEGRATE = {
  id: "integrate",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="fit">先判断是否值得接入</h2>
        <p>
          适合需要自由网页布局、自定义外观或现成前端组件的 Blender
          工具。只有几个标准参数和按钮、原生面板已经够用时，可以继续使用原生界面，减少网页与运行组件的维护工作。
        </p>
        <p>
          接入需要维护网页、Python
          业务与两者之间的数据传递，并为使用者准备匹配的运行组件。先核对${link(
            "requirements",
            SITE_I18N.text("支持的平台与准备条件"),
          )}，再按文档接入页面和业务。
        </p>
        <p>
          界面样式在网页中处理，已有业务继续留在原函数中，通过公开动作接口调用；${link(
            "action-state",
            SITE_I18N.text("动作与状态教程"),
          )}说明如何把结果更新回界面。框架不自动迁移旧界面或改写业务。
        </p>
      </section>
      <section class="article-section">
        <h2 id="scope">先选一个能独立检查的功能</h2>
        <p>
          接入的目标是让网页调用已有业务。建议先增加一个独立窗口，或迁移一个职责明确的小面板；例如只把“显示对象信息”搬进网页。把整个复杂插件一次改成网页，容易同时改变入口、操作和业务，难以判断问题在哪里。
        </p>
        <p>
          如果插件已经有 Nexus UI
          Web，请直接进入${link(
            "develop",
            SITE_I18N.text("继续修改与定位问题"),
          )}。不要再次复制模板覆盖当前项目。
        </p>
      </section>
      <section class="article-section">
        <h2 id="inspect">接入前核对现有结构</h2>
        <ul class="check-list">
          <li>
            确认正式源码与 Blender
            实际加载的副本；后续通过已有同步或安装流程更新。
          </li>
          <li>
            找到登记、卸载、面板、菜单和原业务函数，写清要新增还是替换入口。
          </li>
          <li>
            检查插件格式：只有 bl_info、没有 blender_manifest.toml
            的旧格式，需要先决定是否迁移为现代扩展包。迁移会改变安装和交付方式。
          </li>
          <li>
            确认当前是否已有框架副本及其版本，不能把本次接入变成未计划的升级。
          </li>
        </ul>
      </section>
      <section class="article-section">
        <h2 id="implement">按这个顺序补齐接入</h2>
        <ol class="article-steps">
          <li>
            保留原清单的名称、版本和业务文件，只合并配套模板的框架路径段，并补齐运行组件下载和本地包安装所需的
            network、files 权限说明。
          </li>
          <li>
            按${link(
              "obtain",
              SITE_I18N.text("获取框架"),
            )}中的复制流程加入正式框架，不复制整个源码仓库。
          </li>
          <li>增加本地网页及其静态资源，逐文件加入打包清单。</li>
          <li>
            登记框架后复用一个插件句柄，声明窗口，在现有面板或菜单加入入口。
          </li>
          <li>
            在绑定后登记所需动作；动作调用现有业务函数，返回网页需要的数据，不复制第二套业务实现。
          </li>
          <li>卸载时先移除入口与回调，再释放句柄，最后取消框架登记。</li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="wiring">连接业务时保持原有语义</h2>
        <p>
          原功能如果依赖当前模式、活动对象或撤销事务，接入后仍然需要这些条件。网页传来的
          context 是通信上下文，不是 Blender 的
          bpy.context。不要仅因参数名称相同就直接替换原函数参数。
        </p>
        <p>
          从一次只读调用开始，确认入口与通信后再接入修改操作。完整起点见${link(
            "first-addon",
            SITE_I18N.text("制作第一个插件"),
          )}；参数、错误与刷新见${link(
            "actions",
            SITE_I18N.text("从界面调用 Python"),
          )}。原生面板与网页窗口可以并存，但不在一个窗口中混排两种控件。
        </p>
      </section>
      <section class="article-section">
        <h2 id="accept">同时验收新旧两条路线</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="接入验收"
        >
          <table>
            <thead>
              <tr>
                <th>检查</th>
                <th>应看到的结果</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>原入口</td>
                <td>原有功能、快捷键和清理保持正常。</td>
              </tr>
              <tr>
                <td>新增窗口</td>
                <td>同一入口可以按约定开关，页面关闭后可再次打开。</td>
              </tr>
              <tr>
                <td>业务操作</td>
                <td>
                  当前模式不合适或对象不存在时给出原因；成功时实际数据改变。
                </td>
              </tr>
              <tr>
                <td>停用与重启</td>
                <td>没有残留面板、定时器和重复登记。</td>
              </tr>
              <tr>
                <td>决定替换旧界面</td>
                <td>先完成这项功能的真实验收，再决定是否移除原入口。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          仅检查源码或看到窗口不等于迁移成功。${link(
            "lifecycle",
            SITE_I18N.text("登记与清理"),
          )}和${link("package", SITE_I18N.text("打包交付"))}补充后续步骤。
        </p>
      </section>`;
  },
};
