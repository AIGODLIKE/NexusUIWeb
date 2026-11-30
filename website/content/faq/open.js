"use strict";
const SITE_FAQ_OPEN = {
  id: "faq-open",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="scope">先确认属于哪一种现象</h2>
        <p>
          先保留第一次点击后的原始提示，停止连续点击。入口按钮出现、按钮变色、窗口记录存在，分别只能证明不同步骤发生过，不能证明网页已经显示。
        </p>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="开窗问题分流"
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
                <td>出现运行组件安装卡片</td>
                <td>
                  ${link(
                    "faq-install",
                    SITE_I18N.text("检查下载与安装"),
                  )}，显示卡片本身不会联网下载。
                </td>
              </tr>
              <tr>
                <td>记录显示打开，但完全看不见</td>
                <td>${link("faq-invisible", SITE_I18N.text("检查透明页面与窗口位置"))}。</td>
              </tr>
              <tr>
                <td>能看到窗口，正文空白</td>
                <td>${link("faq-blank", SITE_I18N.text("检查网页资源与脚本"))}。</td>
              </tr>
              <tr>
                <td>明确提示重启或身份冲突</td>
                <td>
                  ${link(
                    "faq-restart",
                    SITE_I18N.text("先处理版本与当前服务状态"),
                  )}，不要把它当成路径错误。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="entry">插件入口是否真的执行</h2>
        <ol class="article-steps">
          <li>
            确认插件已启用，正在使用作者说明的入口；部分入口是开关，再点一次可能关闭已有窗口。
          </li>
          <li>
            作者检查登记框架、绑定客户端和开窗调用是否按顺序完成。只构造窗口声明不会显示窗口。
          </li>
          <li>
            从启动脚本或过早的定时器开窗，可能还没有可用的 Blender
            编辑器上下文。改在界面已就绪的正常入口复现，保留原始错误。
          </li>
          <li>多区域开窗要逐项检查结果；一个区域成功不等于所有目标都成功。</li>
        </ol>
        <p>
          登记和生命周期见${link(
            "api-entry",
            SITE_I18N.text("框架入口参考"),
          )}；入口语义见${link(
            "entry-points",
            SITE_I18N.text("设置插件入口"),
          )}。不要通过随机换窗口名称或每次替换重开掩盖重复调用问题。
        </p>
      </section>
      <section class="article-section">
        <h2 id="source">检查页面与运行条件</h2>
        <p>Windows 使用 Vulkan 时，首次准备符号可能需要一点时间。若提示找不到或不匹配 blender.pdb，请在官方示例的 Web 面板点“选择 blender.pdb”，选择与当前 Blender 可执行程序来自同一构建的文件。等解析完成后再打开示例窗口。使用 OpenGL 时无需此文件。</p>
        <p>
          页面入口相对该页面实际使用的资源根；页面显式指定的资源根优先，否则使用绑定时提供的默认根。入口文件必须实际存在且仍位于根内。路径大小写、目录移动和未生成的前端输出都会影响开窗。作者应确认打包产物包含页面，而不是只在开发机器上有文件。
        </p>
        <p>
          运行组件的轻量检查不启动网页，也不能证明
          GPU、输入和业务正常。若报告原生桥或运行程序错误，保存具体原因，不把所有不可用问题都归结为缺包。
        </p>
      </section>
      <section class="article-section">
        <h2 id="verify">怎样确认修复</h2>
        <ul class="check-list">
          <li>从原来的入口打开一次，出现预期的内容。</li>
          <li>完成一项插件原有操作，核对实际结果；只读查询可优先用于检查。</li>
          <li>按入口约定关闭再打开，确认没有重复窗口或失效按钮。</li>
        </ul>
        <p>
          Python 改动需要重新加载时应正常重启 Blender。替换 Blender 实际加载的框架副本前，先保存并完整退出 Blender，再替换、启动和验证；编辑尚未加载的开发源码或刷新网页资源不受这项顺序限制。只刷新网页不能证明新 Python 已加载。
        </p>
      </section>
      <section class="article-section">
        <h2 id="report">提供有效排障信息</h2>
        <p>
          ${escape(SITE_PRODUCT.supportNotice)}
          材料还没拿到时，先看${link(
            "obtain",
            SITE_I18N.text("获取材料"),
          )}；已经安装但无法使用时，使用下面的同一份反馈清单。
        </p>
        <p>
          交给作者的信息越具体，越容易判断问题在页面、插件还是运行环境。不必先猜原因。
        </p>
        ${code(
          SITE_I18N.text("可复制的反馈清单"),
          SITE_I18N.text("文本"),
          SITE_I18N.text("现象：点击哪个入口，实际发生了什么\n预期：本来应该看到什么\n步骤：从启动开始，最短的复现过程\n环境：系统与架构、Blender 版本、插件版本\n材料：插件与框架来源，运行组件提示或版本\n错误：提示原文，存在时附错误编号和诊断编号\n变化：最近是否更换插件、框架、显示器或系统设置\n附件：仅相关截图和最小示例；移除密钥与私人数据"),
        )}
        <p><a href="${escape(SITE_PRODUCT.issuesUrl)}">问题反馈 ↗</a></p>
        <p>
          优先使用插件已有的错误提示和诊断入口。并非每个插件都有同一套调试面板或诊断文件；不要让用户寻找不存在的通用菜单。无法定位时由作者补充最小临时诊断，定位后移除。
        </p>
      </section>`;
  },
};
