"use strict";

// Shared publication and environment facts for the website and copied instructions.
const SITE_REPOSITORY_URL = "https://github.com/AIGODLIKE/NexusUIWeb";
const SITE_SKILL_URL = SITE_REPOSITORY_URL + "/tree/main/skill/nexus-ui-web";
const SITE_PRODUCT = {
  uvInstallUrl: "https://docs.astral.sh/uv/getting-started/installation/",
  websiteUrl: "https://nexusui.studio/",
  sourceUrl: SITE_REPOSITORY_URL,
  issuesUrl: SITE_REPOSITORY_URL + "/issues",
  skillUrl: SITE_SKILL_URL,
  templateUrl: SITE_SKILL_URL + "/assets/plugin-template",
  copyToolUrl: SITE_REPOSITORY_URL + "/blob/main/skill/nexus-ui-web/scripts/copy_framework.py",
  exampleGuideUrl: SITE_REPOSITORY_URL + "/blob/main/skill/nexus-ui-web/references/97-example-guide.md",
  setupUrl: SITE_REPOSITORY_URL + "/blob/main/docs/" + (SITE_I18N.language === "en"
    ? "en/gate.md#first-time-development-setup" : "zh/质量门禁.md#首次准备开发环境"),
  releaseLabel: SITE_I18N.text("获取与使用"),
  releaseNotice: SITE_I18N.text("项目 GitHub 仓库包含框架源码、官方示例和起步模板。"),
  materialNotice:
    SITE_I18N.text("开始制作前，请取得同一版本的框架与模板。运行组件通过插件内的下载卡片单独安装。"),
  supportNotice:
    SITE_I18N.text("框架问题请通过项目的 GitHub Issues 反馈。使用第三方插件遇到问题时，请先联系插件作者。"),
  blenderMinimum: "5.0.0",
  platforms: SITE_I18N.text("Apple 芯片 Mac · Windows x64"),
  unsupported: SITE_I18N.text("当前不提供 Intel Mac 或 Linux 运行组件。"),
  aiRequirement: SITE_I18N.text("支持本地 Skill、能读写项目文件并执行制作所需命令的 AI 工具"),
};
