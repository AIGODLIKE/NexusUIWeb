"use strict";

const SITE_GUIDE_DEVELOP = {
  id: "develop",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="target">继续同一个项目</h2>
        <p>
          先确认插件名称、源码位置、框架副本、网页入口和 Blender
          当前加载位置。之后的小修改继续沿用这一套，不能因为要改外观就重新生成插件、换标识或覆盖模板。
        </p>
        <p>
          有独立源码仓库时只改源码，通过原来的构建与安装方式更新；不要同时手工修改源码和已安装副本。
        </p>
      </section>
      <section class="article-section">
        <h2 id="locate">先看现象落在哪一层</h2>
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="定位路线"
        >
          <table>
            <thead>
              <tr>
                <th>现象</th>
                <th>先检查</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>排版和图片不对</td>
                <td>网页源码、构建输出、资源地址。</td>
              </tr>
              <tr>
                <td>点击无响应</td>
                <td>脚本加载、动作名称、绑定后登记、原始错误。</td>
              </tr>
              <tr>
                <td>读取正常但数据不刷新</td>
                <td>状态失效通知与组件订阅。</td>
              </tr>
              <tr>
                <td>标题拖不动或控件点不中</td>
                <td>透明声明、命中标记、拖动排除。</td>
              </tr>
              <tr>
                <td>更改后完全没变化</td>
                <td>Blender 加载的是哪份文件，是否已同步或重启。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="article-section">
        <h2 id="error">保留最初的错误信息</h2>
        <p>
          优先使用项目已有状态提示、诊断信息或日志。没有可见错误时才加最小临时诊断；找到原因后移除。不要把所有异常吞掉，也不要为一次排查建立永久调试面板。
        </p>
        <p>
          出现 action 或 state undefined 时，检查是否把 whenNexusWebUIReady
          的返回值误当成 SDK；真正的入口是 acquireNexusWebUI。
        </p>
      </section>
      <section class="article-section">
        <h2 id="change">按依赖关系完成一次修改</h2>
        <ol class="article-steps">
          <li>找到当前功能的源文件和业务调用，不复制另一套实现。</li>
          <li>
            只改当前问题需要的页面或逻辑；框架升级、格式迁移与工具链替换分别决定。
          </li>
          <li>前端工程按原流程构建；静态页面更新实际入口引用。</li>
          <li>新增运行文件时同步清单；删除或替换文件时核对引用。</li>
          <li>复查原问题和直接受影响的功能，说明没有检查的真实行为。</li>
        </ol>
      </section>
      <section class="article-section">
        <h2 id="report">给下一次调整留下清楚的结果</h2>
        <p>
          例如：“改了名称输入校验；空值和不存在对象会提示原因；普通页面语法已检查；真实对象读取等待你操作确认。”这种结果比笼统说“全部修复”更容易接着维护。
        </p>
        <p>
          准备交付时再进入${link(
            "package",
            SITE_I18N.text("打包与交付"),
          )}；想更新框架先看${link(
            "compatibility",
            SITE_I18N.text("更新与多插件共存"),
          )}，不要把更新当成通用排障方法。
        </p>
      </section>`;
  },
};
