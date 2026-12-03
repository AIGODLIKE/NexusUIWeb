"use strict";

const SITE_AI_WORKFLOWS = {
  install: SITE_I18N.template`请帮我安装 Nexus UI Web Skill，我想用它把网页搬进 Blender，也用它制作插件界面。
请先确认你能操作本机文件并支持本地 Skill；如果不支持，请直接告诉我。
正式源码：${SITE_PRODUCT.sourceUrl}；完整 Skill：${SITE_PRODUCT.skillUrl}。优先使用我提供的本地副本，否则从项目仓库取得完整 Skill。安装前确认目录中包含 SKILL.md、LICENSE、NOTICE.md、references、scripts、assets 和 agents 的完整内容。
如果你是 Codex，安装到当前用户的 ~/.agents/skills/nexus-ui-web；其他工具请先核对自己的官方 Skill 安装位置。若已存在同名 Skill，请先比较并说明差异，不要直接覆盖或重复安装。
完成后检查文件和相对引用，确认你能识别并读取这个 Skill，再告诉我是否需要新开对话或重启。
这一步只安装 Skill。不要安装 Blender 插件、运行组件，也不要改动我的项目或提交代码。`,
  recognize: SITE_I18N.template`我准备借助 Nexus UI Web Skill 制作 Blender 插件界面。请确认你能识别这个 Skill，读取它的入口和引用资料，并用一句话说明它适合做什么。
现在先检查制作环境，不要创建插件：需要 Blender ${SITE_PRODUCT.blenderMinimum} 起，支持 ${SITE_PRODUCT.platforms}。确认 Python、可用的 Nexus UI Web 配套框架和模板，以及运行组件状态。
正式框架来源是 ${SITE_PRODUCT.sourceUrl} 中的 nexus_web/。优先检查现有副本；如缺少框架或模板，请从仓库的同一版本取得，并报告仍缺少的文件。
请区分“文件已就绪”和“已经在 Blender 中运行成功”。`,
  liveSite: SITE_I18N.text("把这个网址放进 Blender，点插件就打开原站。保留网页原来的样子和操作。网址：[填入网址]"),
  bundledSite: SITE_I18N.text("把这个网页项目装进 Blender 插件，保留原来的界面和操作。我想断网也能用[填入操作]。如果这一步需要联网，先告诉我原因。项目：[填入位置或网址]"),
  first: SITE_I18N.template`请使用 Nexus UI Web Skill，帮我创建一个独立的 Blender 插件。
先和我确认新插件保存的位置，不要改动框架或官方示例。
界面：一个紧凑的深色窗口，中文标题“我的场景”，一个“读取场景”按钮，以及清楚的结果区域。
操作：点击按钮后，显示当前 Blender 场景名称和物体数量。
第一次只完成打开窗口、读取信息、关闭窗口和重新打开。不修改我的场景内容。
请核对所需环境与配套框架来源，再按照 Skill 的模板制作。
正式源码为 ${SITE_PRODUCT.sourceUrl}。请使用同一版本的框架与模板；缺少必需文件时，先指出缺项，取得后再制作。缺少运行组件时先说明，让我确认安装。
完成后告诉我从哪里打开，并说明哪些操作已经实际检查。不要自动提交、推送或发布。`,
  casePrompt(item) {
    return SITE_I18N.template`请使用 Nexus UI Web Skill，为我的 Blender 插件制作界面。
${item.prompt}\n请先确认我的项目位置、配套框架来源和按钮要完成的操作；缺少材料时先说明，不要改动框架或官方示例。`;
  },
  cases: [
    {
      mode: "scene",
      number: "01",
      tag: SITE_I18N.text("场景控制"),
      title: SITE_I18N.text("常用操作，\n一个面板完成。"),
      description: SITE_I18N.text("选择物体、调整变换，把经常使用的场景操作放在一起。"),
      prompt:
        SITE_I18N.text("做一个紧凑的场景工具，选择物体后，可以调整位置、旋转和缩放，并在界面中看到变化。"),
      result: SITE_I18N.text("选择物体 · 调整位置 · 查看变化"),
      follow: SITE_I18N.text("把常用的缩放放在最上面，数值旁边加一个重置按钮。"),
      guide: "action-state",
      guideTitle: SITE_I18N.text("了解界面与场景联动"),
    },
    {
      mode: "floating",
      number: "02",
      tag: SITE_I18N.text("透明与悬浮"),
      title: SITE_I18N.text("可以拖动的\n悬浮工具。"),
      description: SITE_I18N.text("让工具浮在视图上，用适合操作的形状与布局组织按钮。"),
      prompt:
        SITE_I18N.text("做一个可以拖动的悬浮工具，让我调整模型的颜色和大小，界面不要局限于方框。"),
      result: SITE_I18N.text("切换造型 · 拖动工具 · 调整颜色"),
      follow: SITE_I18N.text("界面再紧凑一点，保留拖动区域，把颜色选项排成一行。"),
      guide: "transparent",
      guideTitle: SITE_I18N.text("了解透明形状与拖动"),
    },
    {
      mode: "material",
      number: "03",
      tag: SITE_I18N.text("贴图工作台"),
      title: SITE_I18N.text("先预览，\n再应用材质。"),
      description: SITE_I18N.text("把纹理选择、质感调整和应用操作放在同一个界面。"),
      prompt:
        SITE_I18N.text("做一个贴图工作台，可以切换纹理、调整表面参数，再将效果应用到物体。"),
      result: SITE_I18N.text("切换纹理 · 调整质感 · 应用效果"),
      follow: SITE_I18N.text("把预览放大一点，让我先确认纹理，再点击应用。"),
      guide: "resources",
      guideTitle: SITE_I18N.text("了解图片与资源"),
    },
  ],
};
