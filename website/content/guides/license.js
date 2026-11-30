"use strict";
const SITE_GUIDE_LICENSE = {
  id: "license",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="costs">费用、商用与分发分别看什么？</h2>
        <p>
          框架、官方示例和运行组件均免费。项目暂不提供专门支持服务或响应时限承诺。
        </p>
        <p>
          计划商用或分发插件时，先核对下文的项目许可、运行组件声明，以及实际使用的组件库、字体、图片许可。商业用途不免除源码提供、版权与许可保留等适用义务；名称和标志另按品牌规则处理。可参阅
          <a href="https://www.gnu.org/licenses/gpl-faq.en.html"
            >GNU 官方许可问答</a
          >。
        </p>
      </section>
      <section class="article-section">
        <h2 id="project">项目自有代码与文档的许可</h2>
        <p>
          项目自研源码、文档和示例采用 Apache-2.0，另有声明的内容按其自身许可。官方示例随完整 Blender 扩展按 GPL-3.0-or-later 提供。网站随附<a href="LICENSE">Apache 2.0 正文</a>、<a href="NOTICE.md">网站声明</a>与<a href="THIRD_PARTY_LICENSES.md">网站第三方索引</a>。
        </p>
        <p>
          分发时请保留适用的许可和署名。按 Apache 2.0 分发改过的文件，要在文件中醒目标明已修改。按 GPL 分发修改版，还要注明相关修改日期。分发 GPL 覆盖的二进制文件时，要提供对应源码和重建材料，包括生成插件网页所用的可修改工程、锁定依赖和构建脚本。
        </p>
        <p>
          两种许可都允许收费分发。单独复用自研框架代码可遵循 Apache 2.0。按项目提供的内嵌方式分发 Blender 插件时，完整插件按 GPL 交付，保留框架的 Apache 许可，提供对应源码。
        </p>
        <p>
          <a href="https://www.gnu.org/licenses/gpl-3.0.html"
            >阅读 GNU GPL 第 3 版完整正文</a
          >。项目的“or later”范围以本项目声明为准，并非仅凭一份 GPL
          文本自行推定。
        </p>
      </section>
      <section class="article-section">
        <h2 id="framework">框架与运行组件各自携带声明</h2>
        <p>
          新版运行组件中，ACGGIT 自研代码仅按 Apache-2.0 提供。Mac 从 0.2.16 起采用这项声明。已分发的版本以各自包内声明为准，包括保留双授权的 Mac 0.2.14。CEF、Chromium 和其他第三方材料保留各自的许可。
          ${link("runtime", SITE_I18N.text("运行组件与对应源码"))}
        </p>
        <p>
          复制正式框架时保留其 LICENSE、NOTICE.md
          和适用第三方声明。运行组件单独分发，必须在实际包中携带项目许可与运行声明、对应
          CEF 许可和 Chromium
          第三方记录；不能仅用源码仓库里的一份总说明代替包内材料。
        </p>
        <p>
          Windows 组件的依赖与声明随包提供。插件与运行组件的交付区别见${link(
            "package",
            SITE_I18N.text("打包与交付插件"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="third-party">第三方材料保留自身许可</h2>
        <p>
          网页中使用的组件库、图标、字体和图像应分别保留适用的许可与来源。它们不因接入
          Nexus UI Web
          就成为框架自有内容；请按你的插件实际包含的材料核对对应声明。
        </p>
        <p>
          项目声明列出的自有示意图、插画、背景和标志图形按 Apache-2.0 提供。商标权与官方背书另有规则。第三方图像、HDR 和字体保留各自的许可和声明。
        </p>
      </section>
      <section class="article-section">
        <h2 id="brand">名称、标志与官方关系</h2>
        <p>
          Nexus UI Web 与 ACGGIT 独立于 Blender Foundation，不表示由 Blender
          官方发布、赞助或背书。
        </p>
        <p>
          Blender 名称、Logo
          与社区徽章另受商标和使用规范约束。软件许可不会自动授予这些商标权；应清楚展示自己项目的身份，避免暗示官方关系。参见
          <a href="https://www.blender.org/about/trademark-policy/"
            >Blender 商标政策</a
          >与<a href="https://www.blender.org/about/logo/">标志和社区徽章规范</a
          >。
        </p>
      </section>
      <section class="article-section">
        <h2 id="records">取得源码后从这些记录开始</h2>
        <ul class="check-list">
          <li>
            根目录 LICENSE、COPYING、NOTICE.md 和 THIRD_PARTY_LICENSES.md 分别提供许可正文、授权范围和第三方索引。
          </li>
          <li>复制框架时，保留框架目录内的 LICENSE、NOTICE.md 和 THIRD_PARTY_LICENSES.md，以及第三方索引指向的声明。</li>
          <li>单独使用起步模板或其他配套材料时，保留各自的 LICENSE 与 NOTICE.md。</li>
          <li>
            查找 Demo 用到的库、字体和素材时，先看仓库根目录的第三方索引，再查对应 Demo 随附的声明。
          </li>
          <li>
            实际运行组件包内的声明与版本对应源码材料：不能用其他版本的记录代替。
          </li>
        </ul>
        <p>
          分发时仍应按实际包含的源码、二进制及第三方材料核对许可和归属。
        </p>
      </section>`;
  },
};
