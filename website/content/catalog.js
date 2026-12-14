"use strict";
const SITE_CATALOG = {
  "sources": {
    "intro": [
      "README.zh-CN.md",
      "blender_manifest.toml"
    ],
    "entry": [
      "docs/zh/入口边界.md"
    ],
    "architecture": [
      "docs/zh/架构地图.md",
      "docs/zh/运行架构.md"
    ],
    "runtime": [
      "docs/zh/运行架构.md",
      "docs/zh/质量门禁.md",
      "skill/nexus-ui-web/references/00-environment.md"
    ],
    "create": [
      "skill/nexus-ui-web/references/10-create-addon.md",
      "skill/nexus-ui-web/assets/plugin-template/__init__.py",
      "skill/nexus-ui-web/assets/plugin-template/_opening.py"
    ],
    "ai": [
      "skill/nexus-ui-web/references/14-web-migration.md",
      "skill/nexus-ui-web/references/00-environment.md",
      "skill/nexus-ui-web/references/11-quick-demo.md",
      "skill/nexus-ui-web/references/32-continue-development.md"
    ],
    "integrate": [
      "skill/nexus-ui-web/references/31-integrate-existing-addon.md"
    ],
    "entries": [
      "skill/nexus-ui-web/references/12-entry-points.md"
    ],
    "windows": [
      "docs/zh/窗口输入.md",
      "skill/nexus-ui-web/references/30-windows-and-layout.md"
    ],
    "actions": [
      "skill/nexus-ui-web/references/20-actions-and-state.md",
      "docs/zh/通信协议.md"
    ],
    "advanced": [
      "skill/nexus-ui-web/references/90-advanced-usage.md",
      "docs/zh/通信协议.md"
    ],
    "resources": [
      "skill/nexus-ui-web/references/21-resources.md",
      "docs/zh/资源权限.md"
    ],
    "files": [
      "skill/nexus-ui-web/references/22-file-interaction.md",
      "docs/zh/窗口输入.md"
    ],
    "frontend": [
      "skill/nexus-ui-web/references/05-frontend-options.md",
      "docs/zh/资源权限.md"
    ],
    "develop": [
      "skill/nexus-ui-web/references/41-development-and-debugging.md",
      "skill/nexus-ui-web/references/32-continue-development.md"
    ],
    "package": [
      "skill/nexus-ui-web/references/40-packaging-and-delivery.md",
      "blender_manifest.toml"
    ],
    "python": [
      "qa/tests/contracts/public_api_baseline.txt",
      "skill/nexus-ui-web/references/95-python-api-reference.md"
    ],
    "page": [
      "skill/nexus-ui-web/references/96-page-sdk-reference.md",
      "nexus_web/websdk/nexus-webui.d.ts",
      "nexus_web/websdk/nexus-resource-io.d.ts"
    ],
    "faq": [
      "skill/nexus-ui-web/references/50-troubleshooting.md"
    ],
    "license": [
      "LICENSE",
      "COPYING",
      "NOTICE.md",
      "THIRD_PARTY_LICENSES.md"
    ]
  },
  "entries": [
    {
      "id": "overview",
      "section": "guide",
      "group": SITE_I18N.text("认识项目"),
      "title": SITE_I18N.text("Nexus UI Web 是什么"),
      "summary": SITE_I18N.text("把现有 Web 界面与前端组件带入 Blender，复用 Python 业务逻辑，按需扩展场景、状态与文件交互。"),
      "outline": [
        SITE_I18N.text("能解决哪些界面需求"),
        SITE_I18N.text("网页界面如何与 Blender 配合"),
        SITE_I18N.text("框架、官方示例与第三方组件的区别"),
        SITE_I18N.text("与 NexusUI 的关系及共存边界")
      ],
      "related": [
        "frontend",
        "requirements",
        "first-addon"
      ],
      "sources": [
        "intro",
        "entry"
      ]
    },
    {
      "id": "requirements",
      "section": "guide",
      "group": SITE_I18N.text("认识项目"),
      "title": SITE_I18N.text("运行条件与支持范围"),
      "summary": SITE_I18N.template`插件由内嵌框架和本地页面组成，另需匹配的运行组件。Blender ${SITE_PRODUCT.blenderMinimum} 起，${SITE_PRODUCT.platforms}。`,
      "outline": [
        SITE_I18N.text("Blender 版本与系统范围"),
        SITE_I18N.text("Apple 芯片 Mac 与 Windows x64 的条件"),
        SITE_I18N.text("运行组件和插件的区别"),
        SITE_I18N.text("离线可用部分与需要网络的功能"),
        SITE_I18N.text("当前不支持的情况")
      ],
      "related": [
        "runtime",
        "preview"
      ],
      "sources": [
        "intro",
        "entry"
      ]
    },
    {
      "id": "obtain",
      "extraSources": [
        "skill/nexus-ui-web/scripts/copy_framework.py"
      ],
      "section": "guide",
      "group": SITE_I18N.text("开始制作"),
      "title": SITE_I18N.text("获取框架与准备环境"),
      "summary": SITE_I18N.template`准备框架、起步模板与运行组件，沿用自己的编辑器与前端工具。${SITE_PRODUCT.releaseNotice}`,
      "outline": [
        SITE_I18N.text("各项准备材料及作用"),
        SITE_I18N.text("框架来源和版本核对"),
        SITE_I18N.text("模板与框架复制的正确范围"),
        SITE_I18N.text("首次启用前的检查"),
        SITE_I18N.text("复制检查与安装验收")
      ],
      "related": [
        "runtime",
        "first-addon"
      ],
      "sources": [
        "runtime",
        "create",
        "ai"
      ]
    },
    {
      "id": "runtime",
      "extraSources": [
        "nexus_web/runtime_downloader/panel.py",
        "nexus_web/runtime_downloader/controller.py",
        "nexus_web/runtime_downloader/panel_session.py"
      ],
      "section": "guide",
      "group": SITE_I18N.text("开始制作"),
      "title": SITE_I18N.text("安装与检查运行组件"),
      "summary": SITE_I18N.text("运行组件独立安装。内置下载卡片支持用户选择下载，也支持安装本地 ZIP。"),
      "outline": [
        SITE_I18N.text("何时出现下载卡片"),
        SITE_I18N.text("在线下载与离线安装"),
        SITE_I18N.text("缺失、不匹配与安装失败的区别"),
        SITE_I18N.text("如何判断安装完成"),
        SITE_I18N.text("暂停、继续下载与清理下载缓存"),
        SITE_I18N.text("组件被使用时的处理")
      ],
      "related": [
        "requirements",
        "faq-install"
      ],
      "sources": [
        "runtime",
        "create",
        "ai"
      ]
    },
    {
      "id": "ai-start",
      "aiOnly": true,
      "extraSources": [
        "skill/nexus-ui-web/SKILL.md"
      ],
      "section": "guide",
      "group": SITE_I18N.text("开始制作"),
      "title": SITE_I18N.text("让 AI 帮你制作插件"),
      "summary": SITE_I18N.text("安装 Skill 后，可以让 AI 把网站或网页项目搬进 Blender，也可以从一个读取场景的小窗口开始设计。"),
      "outline": [
        SITE_I18N.text("所需材料、电脑条件与 AI 工具"),
        SITE_I18N.text("Skill 的安装与识别"),
        SITE_I18N.text("把已有网页搬进 Blender"),
        SITE_I18N.text("第一次制作的操作、完成判断与排障"),
        SITE_I18N.text("怎样描述想实现的效果"),
        SITE_I18N.text("新建与接入已有插件的不同路线"),
        SITE_I18N.text("怎样让 AI 分步交付"),
        SITE_I18N.text("查看结果与继续修改")
      ],
      "related": [
        "first-addon",
        "integrate",
        "preview"
      ],
      "sources": [
        "runtime",
        "create",
        "ai"
      ]
    },
    {
      "id": "first-addon",
      "section": "guide",
      "group": SITE_I18N.text("开始制作"),
      "title": SITE_I18N.text("制作第一个插件"),
      "summary": SITE_I18N.text("从完整模板开始，逐步完成一个可打开、可操作、可关闭的网页界面。"),
      "outline": [
        SITE_I18N.text("准备插件目录与修改必要名称"),
        SITE_I18N.text("复制正式框架并核对清单"),
        SITE_I18N.text("登记、绑定与开窗的关系"),
        SITE_I18N.text("替换页面并接入一个动作"),
        SITE_I18N.text("启用后应该看到什么"),
        SITE_I18N.text("关闭清理与打包")
      ],
      "related": [
        "entry-points",
        "action-state",
        "package"
      ],
      "sources": [
        "runtime",
        "create",
        "package"
      ],
      "extraSources": [
        "skill/nexus-ui-web/assets/plugin-template/web/index.html",
        "skill/nexus-ui-web/assets/plugin-template/web/app.js"
      ]
    },
    {
      "id": "integrate",
      "section": "guide",
      "group": SITE_I18N.text("接入与入口"),
      "title": SITE_I18N.text("接入已有 Blender 插件"),
      "summary": SITE_I18N.text("保留已有功能和入口，让新的网页界面连接原有 Python 逻辑。"),
      "outline": [
        SITE_I18N.text("识别现有插件结构"),
        SITE_I18N.text("选择接入位置"),
        SITE_I18N.text("保留原有登记与清理"),
        SITE_I18N.text("连接已有功能"),
        SITE_I18N.text("旧格式与共存条件"),
        SITE_I18N.text("验证原功能和新界面")
      ],
      "related": [
        "entry-points",
        "lifecycle",
        "package"
      ],
      "sources": [
        "integrate",
        "entries",
        "entry"
      ]
    },
    {
      "id": "entry-points",
      "section": "guide",
      "group": SITE_I18N.text("接入与入口"),
      "title": SITE_I18N.text("选择界面打开入口"),
      "summary": SITE_I18N.text("从插件的真实使用场景选择侧栏、菜单或其他入口，并保持清楚的开关行为。"),
      "outline": [
        SITE_I18N.text("侧栏按钮入口"),
        SITE_I18N.text("菜单与右键入口"),
        SITE_I18N.text("快捷键入口"),
        SITE_I18N.text("开窗与开关切换的区别"),
        SITE_I18N.text("启动时机和上下文要求")
      ],
      "related": [
        "windows",
        "lifecycle"
      ],
      "sources": [
        "integrate",
        "entries",
        "entry"
      ]
    },
    {
      "id": "lifecycle",
      "section": "guide",
      "group": SITE_I18N.text("接入与入口"),
      "title": SITE_I18N.text("登记、绑定与清理"),
      "summary": SITE_I18N.text("明确框架何时可用，界面何时打开，以及关闭插件时如何释放资源。"),
      "outline": [
        SITE_I18N.text("登记和绑定的顺序"),
        SITE_I18N.text("用户触发开窗"),
        SITE_I18N.text("释放客户端与取消登记"),
        SITE_I18N.text("多插件情况下的负责人"),
        SITE_I18N.text("磁盘更新和重启条件")
      ],
      "related": [
        "api-entry",
        "compatibility",
        "faq-restart"
      ],
      "sources": [
        "integrate",
        "entries",
        "entry"
      ]
    },
    {
      "id": "windows",
      "section": "guide",
      "group": SITE_I18N.text("窗口与交互"),
      "title": SITE_I18N.text("窗口的位置、尺寸与开关"),
      "summary": SITE_I18N.text("根据 Blender 编辑器区域配置窗口，保持打开、关闭和重复点击的行为一致。"),
      "outline": [
        SITE_I18N.text("声明尺寸与位置"),
        SITE_I18N.text("窗口和编辑器区域关系"),
        SITE_I18N.text("显示、关闭和再次打开"),
        SITE_I18N.text("缩放与屏幕变化"),
        SITE_I18N.text("多窗口及多实例"),
        SITE_I18N.text("从网页关闭当前窗口")
      ],
      "related": [
        "transparent",
        "api-windows"
      ],
      "sources": [
        "windows"
      ]
    },
    {
      "id": "transparent",
      "section": "guide",
      "group": SITE_I18N.text("窗口与交互"),
      "title": SITE_I18N.text("透明形状与拖动区域"),
      "summary": SITE_I18N.text("网页的外观和接收点击的区域需要配合声明，透明区域与拖动区域有不同职责。"),
      "outline": [
        SITE_I18N.text("可见形状与点击形状"),
        SITE_I18N.text("标题拖动区域"),
        SITE_I18N.text("按钮和文字的非拖动区域"),
        SITE_I18N.text("透明处点击穿透"),
        SITE_I18N.text("常见标记遗漏")
      ],
      "related": [
        "input",
        "faq-drag",
        "faq-hit"
      ],
      "sources": [
        "windows"
      ]
    },
    {
      "id": "input",
      "section": "guide",
      "group": SITE_I18N.text("窗口与交互"),
      "title": SITE_I18N.text("文字、键盘与指针输入"),
      "summary": SITE_I18N.text("说明网页控件和 Blender 宿主之间的输入边界，帮助制作可正常操作的界面。"),
      "outline": [
        SITE_I18N.text("文字选择和中文输入"),
        SITE_I18N.text("焦点与键盘事件"),
        SITE_I18N.text("指针和滚动"),
        SITE_I18N.text("原生下拉交互"),
        SITE_I18N.text("缩放下的操作检查")
      ],
      "related": [
        "transparent",
        "transform"
      ],
      "sources": [
        "windows"
      ]
    },
    {
      "id": "transform",
      "extraSources": [
        "nexus_web/websdk/nexus-webui.d.ts",
        "examples/demos/scene_sync/web/app.js"
      ],
      "section": "guide",
      "group": SITE_I18N.text("窗口与交互"),
      "title": SITE_I18N.text("拖动数值与撤销"),
      "summary": SITE_I18N.text("将连续拖动组织为开始、预览、确认或取消，解释它与 Blender 撤销的关系。"),
      "outline": [
        SITE_I18N.text("变换交互的适用范围"),
        SITE_I18N.text("拖动开始与预览"),
        SITE_I18N.text("确认和取消"),
        SITE_I18N.text("撤销与状态同步"),
        SITE_I18N.text("错误与结束清理")
      ],
      "related": [
        "api-page-transform",
        "state"
      ],
      "sources": [
        "windows"
      ]
    },
    {
      "id": "action-state",
      "section": "guide",
      "group": SITE_I18N.text("动作、状态与事件"),
      "title": SITE_I18N.text("界面怎样连接 Blender"),
      "summary": SITE_I18N.text("页面发送操作，Python 执行业务逻辑，再把结果和状态送回界面。"),
      "outline": [
        SITE_I18N.text("一次操作的完整路径"),
        SITE_I18N.text("动作、状态和事件各自用途"),
        SITE_I18N.text("输入参数与结果"),
        SITE_I18N.text("更新状态的时机"),
        SITE_I18N.text("完整联动示例")
      ],
      "related": [
        "actions",
        "state",
        "events"
      ],
      "sources": [
        "actions",
        "advanced"
      ]
    },
    {
      "id": "actions",
      "section": "guide",
      "group": SITE_I18N.text("动作、状态与事件"),
      "title": SITE_I18N.text("从界面调用 Python"),
      "summary": SITE_I18N.text("把用户操作接到插件动作，明确参数、结果和失败提示。"),
      "outline": [
        SITE_I18N.text("声明与登记动作"),
        SITE_I18N.text("页面调用及等待结果"),
        SITE_I18N.text("校验输入与权限"),
        SITE_I18N.text("处理业务失败"),
        SITE_I18N.text("修改后刷新相关状态")
      ],
      "related": [
        "api-actions",
        "state",
        "faq-action"
      ],
      "sources": [
        "actions",
        "advanced"
      ]
    },
    {
      "id": "state",
      "extraSources": [
        "nexus_web/websdk/nexus-webui.d.ts"
      ],
      "section": "guide",
      "group": SITE_I18N.text("动作、状态与事件"),
      "title": SITE_I18N.text("让界面跟随数据变化"),
      "summary": SITE_I18N.text("声明可读取的状态和字段，按需查询或订阅，并在业务变化后通知更新。"),
      "outline": [
        SITE_I18N.text("声明字段与数据形态"),
        SITE_I18N.text("单次查询和持续订阅"),
        SITE_I18N.text("筛选、排序与条数限制"),
        SITE_I18N.text("通知状态失效"),
        SITE_I18N.text("取消订阅与清理")
      ],
      "related": [
        "api-state",
        "faq-state"
      ],
      "sources": [
        "actions",
        "advanced"
      ]
    },
    {
      "id": "events",
      "extraSources": [
        "nexus_web/websdk/nexus-webui.d.ts"
      ],
      "section": "guide",
      "group": SITE_I18N.text("动作、状态与事件"),
      "title": SITE_I18N.text("事件与连接状态"),
      "summary": SITE_I18N.text("处理插件推送的事件，并识别页面连接建立、断开和失效。"),
      "outline": [
        SITE_I18N.text("发送与接收事件"),
        SITE_I18N.text("事件和状态的区别"),
        SITE_I18N.text("连接生命周期"),
        SITE_I18N.text("订阅句柄清理"),
        SITE_I18N.text("断开与重启的边界")
      ],
      "related": [
        "api-events",
        "lifecycle",
        "faq-restart"
      ],
      "sources": [
        "actions",
        "advanced"
      ]
    },
    {
      "id": "resources",
      "section": "guide",
      "group": SITE_I18N.text("资源与文件"),
      "title": SITE_I18N.text("图片、文件与网格资源"),
      "summary": SITE_I18N.text("通过资源引用把数据交给界面，避免把本机文件路径当成网页可读地址。"),
      "outline": [
        SITE_I18N.text("发布图片、二进制与网格"),
        SITE_I18N.text("取得引用并在网页读取"),
        SITE_I18N.text("有效期和作用范围"),
        SITE_I18N.text("从网页回传资源"),
        SITE_I18N.text("回传资源的一次性接收与临时文件清理"),
        SITE_I18N.text("资源失败的判断")
      ],
      "related": [
        "api-resources",
        "faq-resource"
      ],
      "sources": [
        "resources",
        "files"
      ]
    },
    {
      "id": "file-import",
      "extraSources": [
        "nexus_web/websdk/nexus-resource-io.d.ts"
      ],
      "section": "guide",
      "group": SITE_I18N.text("资源与文件"),
      "title": SITE_I18N.text("拖入、粘贴与选择文件"),
      "summary": SITE_I18N.text("将文件导入接到网页和插件逻辑，选择适合场景的页面工具。"),
      "outline": [
        SITE_I18N.text("所需脚本与加载顺序"),
        SITE_I18N.text("拖入、粘贴和选择"),
        SITE_I18N.text("文件类型与目录导入"),
        SITE_I18N.text("取消和失败"),
        SITE_I18N.text("把资源交给 Python")
      ],
      "related": [
        "api-page-files",
        "file-export"
      ],
      "sources": [
        "resources",
        "files"
      ]
    },
    {
      "id": "file-export",
      "extraSources": [
        "nexus_web/websdk/nexus-resource-io.d.ts"
      ],
      "section": "guide",
      "group": SITE_I18N.text("资源与文件"),
      "title": SITE_I18N.text("保存文件与导出结果"),
      "summary": SITE_I18N.text("将页面结果保存为文件，或交回 Blender，由各自接口承担正确的职责。"),
      "outline": [
        SITE_I18N.text("选择保存位置"),
        SITE_I18N.text("单文件和批量导出"),
        SITE_I18N.text("保存图片、文字及数据"),
        SITE_I18N.text("用户取消与错误"),
        SITE_I18N.text("文件导出和 Blender 写回的区别")
      ],
      "related": [
        "api-page-files"
      ],
      "sources": [
        "resources",
        "files"
      ]
    },
    {
      "id": "frontend",
      "section": "guide",
      "group": SITE_I18N.text("前端与开发交付"),
      "title": SITE_I18N.text("把现有 Web 界面迁入 Blender"),
      "summary": SITE_I18N.text("复用 HTML、CSS、JavaScript 或前端工程的构建产物，接入本地窗口，再按需连接 Blender 动作、状态与文件工具。"),
      "outline": [
        SITE_I18N.text("原生网页与已有前端适配"),
        SITE_I18N.text("第三方组件的归属"),
        SITE_I18N.text("本地资源和构建路径"),
        SITE_I18N.text("脚本与样式加载"),
        SITE_I18N.text("第三方库接入检查")
      ],
      "related": [
        "first-addon",
        "action-state",
        "page-resources",
        "preview",
        "api-adapters"
      ],
      "sources": [
        "frontend",
        "develop",
        "package"
      ]
    },
    {
      "id": "page-resources",
      "section": "guide",
      "group": SITE_I18N.text("前端与开发交付"),
      "title": SITE_I18N.text("本地资源与页面限制"),
      "summary": SITE_I18N.text("说明插件内网页的资源根、脚本规则和允许的加载方式。"),
      "outline": [
        SITE_I18N.text("资源根与相对路径"),
        SITE_I18N.text("本地脚本加载约束"),
        SITE_I18N.text("插件之间的资源隔离"),
        SITE_I18N.text("开发服务器与远程页面的能力限制"),
        SITE_I18N.text("导航边界")
      ],
      "related": [
        "resources",
        "faq-blank",
        "security"
      ],
      "sources": [
        "frontend",
        "develop",
        "package"
      ]
    },
    {
      "id": "preview",
      "section": "guide",
      "group": SITE_I18N.text("前端与开发交付"),
      "title": SITE_I18N.text("本地预览与 Blender 验收"),
      "summary": SITE_I18N.text("浏览器可以检查网页自身；真实窗口、宿主联动和输入手感需要在 Blender 中查看。"),
      "outline": [
        SITE_I18N.text("浏览器能检查什么"),
        SITE_I18N.text("哪些必须在 Blender 中验证"),
        SITE_I18N.text("前端构建与整页刷新"),
        SITE_I18N.text("修改后的启动与重启"),
        SITE_I18N.text("怎样记录可复查的结果")
      ],
      "related": [
        "develop",
        "faq-invisible"
      ],
      "sources": [
        "frontend",
        "develop",
        "package"
      ]
    },
    {
      "id": "develop",
      "section": "guide",
      "group": SITE_I18N.text("前端与开发交付"),
      "title": SITE_I18N.text("继续修改与定位问题"),
      "summary": SITE_I18N.text("沿用现有插件和技术选择，定位实际故障，再完成必要的验证。"),
      "outline": [
        SITE_I18N.text("保持同一个插件目标"),
        SITE_I18N.text("区分页面、业务和框架问题"),
        SITE_I18N.text("查看现有错误信息"),
        SITE_I18N.text("最小修复与检查范围"),
        SITE_I18N.text("更新后的结果确认")
      ],
      "related": [
        "preview",
        "faq-open",
        "compatibility"
      ],
      "sources": [
        "frontend",
        "develop",
        "package"
      ]
    },
    {
      "id": "compatibility",
      "extraSources": [
        "docs/zh/入口边界.md",
        "docs/zh/运行架构.md"
      ],
      "section": "guide",
      "group": SITE_I18N.text("前端与开发交付"),
      "title": SITE_I18N.text("框架更新与多插件共存"),
      "summary": SITE_I18N.text("区分插件版本、框架版本与运行组件匹配，解释何时需要重启以及冲突如何处理。"),
      "outline": [
        SITE_I18N.text("更新内嵌副本的条件"),
        SITE_I18N.text("运行组件匹配"),
        SITE_I18N.text("多个插件共享服务"),
        SITE_I18N.text("需要重启和身份冲突的区别"),
        SITE_I18N.text("当前不支持热替换")
      ],
      "related": [
        "runtime",
        "faq-restart",
        "architecture"
      ],
      "sources": [
        "frontend",
        "develop",
        "package"
      ]
    },
    {
      "id": "package",
      "section": "guide",
      "group": SITE_I18N.text("前端与开发交付"),
      "title": SITE_I18N.text("打包与交付插件"),
      "summary": SITE_I18N.text("插件包含内嵌框架和本地网页，运行组件独立安装，示例内部实现不属于复制目标。"),
      "outline": [
        SITE_I18N.text("打包前检查"),
        SITE_I18N.text("模板清单与新增文件"),
        SITE_I18N.text("源码和安装包的区别"),
        SITE_I18N.text("运行组件独立交付"),
        SITE_I18N.text("目标环境安装与结果验证")
      ],
      "related": [
        "requirements",
        "license"
      ],
      "sources": [
        "frontend",
        "develop",
        "package"
      ]
    },
    {
      "id": "architecture",
      "section": "guide",
      "group": SITE_I18N.text("深入原理与归属"),
      "title": SITE_I18N.text("运行架构与职责"),
      "summary": SITE_I18N.text("理解框架如何连接网页与 Blender，以及插件作者可以依赖哪些公开层。"),
      "outline": [
        SITE_I18N.text("总体运行链路"),
        SITE_I18N.text("框架副本与共享服务"),
        SITE_I18N.text("窗口和会话"),
        SITE_I18N.text("渲染与输入方向"),
        SITE_I18N.text("公共接口与内部实现边界")
      ],
      "related": [
        "lifecycle",
        "api-entry",
        "security",
        "faq-open"
      ],
      "sources": [
        "architecture",
        "entry"
      ],
      "extraSources": [
        "docs/zh/运行架构.md",
        "docs/zh/架构地图.md",
        "docs/zh/入口边界.md"
      ]
    },
    {
      "id": "security",
      "section": "guide",
      "group": SITE_I18N.text("深入原理与归属"),
      "title": SITE_I18N.text("资源、通信与访问边界"),
      "summary": SITE_I18N.text("说明本地可信页面、资源隔离和远程页面限制，帮助正确判断哪些场景受支持。"),
      "outline": [
        SITE_I18N.text("可信本地页面"),
        SITE_I18N.text("资源和客户端作用范围"),
        SITE_I18N.text("通信与权限"),
        SITE_I18N.text("远程页面的功能限制"),
        SITE_I18N.text("不承诺的访问能力")
      ],
      "related": [
        "page-resources",
        "api-resources",
        "faq-resource",
        "architecture"
      ],
      "sources": [
        "resources",
        "advanced"
      ],
      "extraSources": [
        "docs/zh/资源权限.md",
        "docs/zh/通信协议.md",
        "nexus_web/NOTICE.md"
      ]
    },
    {
      "id": "license",
      "section": "guide",
      "group": SITE_I18N.text("深入原理与归属"),
      "title": SITE_I18N.text("许可与第三方归属"),
      "summary": SITE_I18N.text("按项目现有许可和声明说明代码、第三方材料及品牌的使用边界。"),
      "outline": [
        SITE_I18N.text("项目代码许可"),
        SITE_I18N.text("第三方库和素材归属"),
        SITE_I18N.text("示例所用项目"),
        SITE_I18N.text("名称和标志"),
        SITE_I18N.text("许可文件的阅读入口")
      ],
      "related": [
        "overview",
        "package",
        "frontend"
      ],
      "sources": [
        "license"
      ],
      "extraSources": [
        "NOTICE.md",
        "THIRD_PARTY_LICENSES.md",
        "nexus_web/NOTICE.md",
        "nexus_web/THIRD_PARTY_LICENSES.md"
      ]
    },
    {
      "id": "api-entry",
      "section": "api",
      "group": SITE_I18N.text("Python 接口"),
      "title": SITE_I18N.text("框架入口与生命周期"),
      "summary": SITE_I18N.text("查找登记、绑定、客户端和释放接口，以及对应返回对象。"),
      "outline": [
        SITE_I18N.text("入口与调用位置"),
        SITE_I18N.text("登记与取消登记"),
        SITE_I18N.text("绑定参数与客户端"),
        SITE_I18N.text("运行组件状态"),
        SITE_I18N.text("释放与错误处理")
      ],
      "related": [
        "lifecycle",
        "api-types"
      ],
      "sources": [
        "python"
      ],
      "extraSources": [
        "qa/tests/contracts/public_api_baseline.txt",
        "nexus_web/__init__.py",
        "nexus_web/app.py",
        "nexus_web/extension_lifecycle.py",
        "docs/zh/入口边界.md"
      ]
    },
    {
      "id": "api-windows",
      "section": "api",
      "group": SITE_I18N.text("Python 接口"),
      "title": SITE_I18N.text("窗口与页面声明"),
      "summary": SITE_I18N.text("查找尺寸、位置、目标区域和页面声明；声明本身不会打开窗口。"),
      "outline": [
        SITE_I18N.text("页面来源"),
        SITE_I18N.text("尺寸与初始位置"),
        SITE_I18N.text("窗口声明与浏览存储"),
        SITE_I18N.text("目标区域"),
        SITE_I18N.text("打开关闭及逐实例结果"),
        SITE_I18N.text("通用图片拖放"),
        SITE_I18N.text("浏览器配置复用范围")
      ],
      "related": [
        "windows",
        "transparent",
        "api-types"
      ],
      "sources": [
        "python"
      ],
      "extraSources": [
        "qa/tests/contracts/public_api_baseline.txt",
        "nexus_web/web.py",
        "nexus_web/api.py",
        "nexus_web/public.py",
        "docs/zh/入口边界.md",
        "docs/zh/窗口输入.md"
      ]
    },
    {
      "id": "api-actions",
      "section": "api",
      "group": SITE_I18N.text("Python 接口"),
      "title": SITE_I18N.text("动作与调用上下文"),
      "summary": SITE_I18N.text("查找动作注册、参数、上下文、资源附件及结果契约。"),
      "outline": [
        SITE_I18N.text("动作签名"),
        SITE_I18N.text("输入与结果"),
        SITE_I18N.text("调用上下文"),
        SITE_I18N.text("权限与失效通知"),
        SITE_I18N.text("取消注册与错误")
      ],
      "related": [
        "actions",
        "api-errors"
      ],
      "sources": [
        "python"
      ],
      "extraSources": [
        "nexus_web/public.py",
        "nexus_web/runtime/webui/action/registry.py",
        "nexus_web/runtime/webui/action/guard.py",
        "docs/zh/资源权限.md"
      ]
    },
    {
      "id": "api-state",
      "section": "api",
      "group": SITE_I18N.text("Python 接口"),
      "title": SITE_I18N.text("状态、查询与刷新"),
      "summary": SITE_I18N.text("查找状态声明、字段、查询形态和失效通知。"),
      "outline": [
        SITE_I18N.text("字段声明与默认值"),
        SITE_I18N.text("单项与列表结果"),
        SITE_I18N.text("查询范围、筛选排序与条数限制"),
        SITE_I18N.text("失效刷新与清理"),
        SITE_I18N.text("相关类型")
      ],
      "related": [
        "state",
        "api-types"
      ],
      "sources": [
        "python"
      ],
      "extraSources": [
        "nexus_web/public.py",
        "nexus_web/runtime/webui/state/query.py",
        "nexus_web/runtime/webui/state/registry.py",
        "docs/zh/通信协议.md"
      ]
    },
    {
      "id": "api-events",
      "section": "api",
      "group": SITE_I18N.text("Python 接口"),
      "title": SITE_I18N.text("事件与推送"),
      "summary": SITE_I18N.text("查找 Python 向页面推送事件的公开方式。"),
      "outline": [
        SITE_I18N.text("事件名和数据"),
        SITE_I18N.text("发送时机"),
        SITE_I18N.text("结果和错误"),
        SITE_I18N.text("页面接收方式"),
        SITE_I18N.text("生命周期")
      ],
      "related": [
        "events",
        "api-page-core"
      ],
      "sources": [
        "python"
      ],
      "extraSources": [
        "nexus_web/runtime/webui/event_dispatch.py",
        "nexus_web/websdk/nexus-webui.d.ts"
      ]
    },
    {
      "id": "api-resources",
      "section": "api",
      "group": SITE_I18N.text("Python 接口"),
      "title": SITE_I18N.text("资源与文件配置"),
      "summary": SITE_I18N.text("查找图片、文件、网格与二进制资源，以及导入导出配置。"),
      "outline": [
        SITE_I18N.text("资源发布方法"),
        SITE_I18N.text("资源引用类型"),
        SITE_I18N.text("一次性接收与临时文件的清理时机"),
        SITE_I18N.text("导入导出声明"),
        SITE_I18N.text("有效期与权限"),
        SITE_I18N.text("结果及错误")
      ],
      "related": [
        "resources",
        "api-page-files"
      ],
      "sources": [
        "python"
      ],
      "extraSources": [
        "nexus_web/runtime/webui/resource/public.py",
        "nexus_web/runtime/webui/resource/mesh.py",
        "nexus_web/contracts/window.py",
        "skill/nexus-ui-web/references/22-file-interaction.md"
      ]
    },
    {
      "id": "api-errors",
      "section": "api",
      "group": SITE_I18N.text("Python 接口"),
      "title": SITE_I18N.text("错误、状态与面板提示"),
      "summary": SITE_I18N.text("查找错误类型、可用性状态以及公开的提示辅助接口。"),
      "outline": [
        SITE_I18N.text("错误种类与字段"),
        SITE_I18N.text("环境可用性状态"),
        SITE_I18N.text("面板提示声明和绘制"),
        SITE_I18N.text("返回结果"),
        SITE_I18N.text("哪些错误需要用户处理")
      ],
      "related": [
        "faq-open",
        "api-types"
      ],
      "sources": [
        "python"
      ],
      "extraSources": [
        "qa/tests/contracts/public_api_baseline.txt",
        "nexus_web/ui.py"
      ]
    },
    {
      "id": "api-types",
      "section": "api",
      "group": SITE_I18N.text("Python 接口"),
      "title": SITE_I18N.text("公共类型、枚举与结果"),
      "summary": SITE_I18N.text("集中查询公共签名涉及的声明、对象、回调、类型和枚举，并链接到使用位置。"),
      "outline": [
        SITE_I18N.text("类型索引"),
        SITE_I18N.text("字段和默认值"),
        SITE_I18N.text("枚举含义"),
        SITE_I18N.text("回调参数与返回值"),
        SITE_I18N.text("引用该类型的接口")
      ],
      "related": [
        "api-entry",
        "api-windows"
      ],
      "sources": [
        "python"
      ],
      "extraSources": [
        "qa/tests/contracts/public_api_baseline.txt"
      ]
    },
    {
      "id": "api-install",
      "section": "api",
      "group": SITE_I18N.text("Python 接口"),
      "title": SITE_I18N.text("运行组件命令行入口"),
      "summary": SITE_I18N.text("提供现有公开安装命令的参数、结果和退出状态说明。"),
      "outline": [
        SITE_I18N.text("入口与环境条件"),
        SITE_I18N.text("安装参数"),
        SITE_I18N.text("取消和占用"),
        SITE_I18N.text("退出状态"),
        SITE_I18N.text("安装后的核对")
      ],
      "related": [
        "runtime",
        "faq-install"
      ],
      "sources": [
        "python"
      ],
      "extraSources": [
        "qa/tests/contracts/public_api_baseline.txt",
        "nexus_web/runtime_downloader/cli.py"
      ]
    },
    {
      "id": "api-page-core",
      "section": "api",
      "group": SITE_I18N.text("网页接口"),
      "title": SITE_I18N.text("连接、动作、状态与事件"),
      "summary": SITE_I18N.text("查找页面获得通信接口后的公开操作与生命周期。"),
      "outline": [
        SITE_I18N.text("获得接口与就绪"),
        SITE_I18N.text("参数、超时与错误"),
        SITE_I18N.text("动作调用"),
        SITE_I18N.text("状态查询、订阅与容器"),
        SITE_I18N.text("内置场景状态与对象操作"),
        SITE_I18N.text("事件与连接恢复"),
        SITE_I18N.text("窗口关闭与清理")
      ],
      "related": [
        "action-state",
        "events",
        "api-page-types",
        "api-windows"
      ],
      "sources": [
        "page"
      ],
      "extraSources": [
        "nexus_web/websdk/nexus-webui.d.ts",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_core.js.in",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_state.js.in",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_subscriptions.js.in",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_lifecycle.js.in",
        "nexus_web/backend/webui/state/providers.py",
        "nexus_web/backend/webui/actions.py"
      ]
    },
    {
      "id": "api-page-files",
      "section": "api",
      "group": SITE_I18N.text("网页接口"),
      "title": SITE_I18N.text("资源读取与文件工具"),
      "summary": SITE_I18N.text("查找网页资源读取、导入导出和资源附件操作。"),
      "outline": [
        SITE_I18N.text("资源读取和上传"),
        SITE_I18N.text("文件选择与保存"),
        SITE_I18N.text("导入监听"),
        SITE_I18N.text("适配器注册"),
        SITE_I18N.text("取消、错误与清理")
      ],
      "related": [
        "file-import",
        "file-export",
        "api-page-types"
      ],
      "sources": [
        "page"
      ],
      "extraSources": [
        "nexus_web/websdk/nexus-webui.d.ts",
        "nexus_web/websdk/nexus-resource-io.d.ts"
      ]
    },
    {
      "id": "api-page-markers",
      "section": "api",
      "group": SITE_I18N.text("网页接口"),
      "title": SITE_I18N.text("页面标记与脚本加载"),
      "summary": SITE_I18N.text("查找透明形状、拖动、文件交互标记及辅助脚本的加载顺序。"),
      "outline": [
        SITE_I18N.text("窗口形状与命中"),
        SITE_I18N.text("拖动和非拖动区域"),
        SITE_I18N.text("文件交互标记"),
        SITE_I18N.text("脚本依赖顺序"),
        SITE_I18N.text("适用条件")
      ],
      "related": [
        "transparent",
        "file-import"
      ],
      "sources": [
        "page",
        "windows"
      ],
      "extraSources": [
        "nexus_web/websdk/nexus-webui.d.ts",
        "nexus_web/websdk/nexus-resource-io.d.ts"
      ]
    },
    {
      "id": "api-page-transform",
      "section": "api",
      "group": SITE_I18N.text("网页接口"),
      "title": SITE_I18N.text("变换交互"),
      "summary": SITE_I18N.text("查找数值拖动、预览、确认和取消的公开网页接口。"),
      "outline": [
        SITE_I18N.text("开始交互"),
        SITE_I18N.text("绑定拖动"),
        SITE_I18N.text("状态与结果"),
        SITE_I18N.text("确认和取消"),
        SITE_I18N.text("异常与结束清理")
      ],
      "related": [
        "transform"
      ],
      "sources": [
        "page"
      ],
      "extraSources": [
        "nexus_web/websdk/nexus-webui.d.ts",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_transform.js.in",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_state.js.in",
        "nexus_web/backend/webui/interaction_transform.py",
        "nexus_web/runtime/webui/interaction/transform_finalize.py"
      ]
    },
    {
      "id": "api-adapters",
      "section": "api",
      "group": SITE_I18N.text("网页接口"),
      "title": SITE_I18N.text("前端适配与现有辅助工具"),
      "summary": SITE_I18N.text("介绍仓库已有的前端适配层和文件交互辅助方式，说明使用条件。"),
      "outline": [
        SITE_I18N.text("已有前端适配"),
        SITE_I18N.text("状态存储连接"),
        SITE_I18N.text("文件导入导出接管"),
        SITE_I18N.text("脚本顺序"),
        SITE_I18N.text("生命周期与能力范围")
      ],
      "related": [
        "frontend",
        "api-page-files"
      ],
      "sources": [
        "page",
        "frontend"
      ],
      "extraSources": [
        "nexus_web/websdk/nexus-webui.d.ts",
        "nexus_web/websdk/nexus-resource-io.d.ts"
      ]
    },
    {
      "id": "api-page-types",
      "section": "api",
      "group": SITE_I18N.text("网页接口"),
      "title": SITE_I18N.text("网页类型与异步结果"),
      "summary": SITE_I18N.text("查询网页公开定义涉及的配置、句柄、消息与返回类型。"),
      "outline": [
        SITE_I18N.text("配置与可选字段"),
        SITE_I18N.text("成功结果"),
        SITE_I18N.text("错误和取消"),
        SITE_I18N.text("订阅句柄"),
        SITE_I18N.text("相关方法与版本")
      ],
      "related": [
        "api-page-core",
        "api-page-files"
      ],
      "sources": [
        "page"
      ],
      "extraSources": [
        "nexus_web/websdk/nexus-webui.d.ts",
        "nexus_web/websdk/nexus-resource-io.d.ts"
      ]
    },
    {
      "id": "faq-open",
      "section": "faq",
      "group": SITE_I18N.text("打开与显示"),
      "title": SITE_I18N.text("点击后没有打开窗口"),
      "summary": SITE_I18N.text("从环境、入口和页面路径逐步判断，避免反复点击掩盖问题。"),
      "outline": [
        SITE_I18N.text("确认运行组件状态"),
        SITE_I18N.text("核对入口登记与绑定"),
        SITE_I18N.text("检查资源根与页面路径"),
        SITE_I18N.text("识别启动未就绪"),
        SITE_I18N.text("判断是否需要重启")
      ],
      "related": [
        "faq-invisible",
        "faq-install",
        "faq-blank",
        "faq-restart",
        "entry-points"
      ],
      "sources": [
        "faq",
        "runtime",
        "windows"
      ],
      "extraSources": [
        "skill/nexus-ui-web/references/50-troubleshooting.md",
        "docs/zh/入口边界.md",
        "docs/zh/运行架构.md"
      ]
    },
    {
      "id": "faq-invisible",
      "section": "faq",
      "group": SITE_I18N.text("打开与显示"),
      "title": SITE_I18N.text("窗口打开了却完全看不见"),
      "summary": SITE_I18N.text("透明页面没有渲染时可能连边框也不可见，需要与普通空白页区别处理。"),
      "outline": [
        SITE_I18N.text("确认透明窗口与页面内容"),
        SITE_I18N.text("判断位置和可拖动边缘"),
        SITE_I18N.text("检查网页自身是否正常"),
        SITE_I18N.text("定位渲染问题")
      ],
      "related": [
        "transparent",
        "preview",
        "faq-blank"
      ],
      "sources": [
        "faq",
        "runtime",
        "windows"
      ],
      "extraSources": [
        "docs/zh/窗口输入.md",
        "skill/nexus-ui-web/references/50-troubleshooting.md"
      ]
    },
    {
      "id": "faq-blank",
      "section": "faq",
      "group": SITE_I18N.text("打开与显示"),
      "title": SITE_I18N.text("页面空白或部分内容不显示"),
      "summary": SITE_I18N.text("按页面脚本、资源路径和组件状态定位白屏及局部空白。"),
      "outline": [
        SITE_I18N.text("脚本和样式是否加载"),
        SITE_I18N.text("内联脚本限制"),
        SITE_I18N.text("构建资源路径"),
        SITE_I18N.text("JavaScript 错误"),
        SITE_I18N.text("隐藏组件与第三方资源")
      ],
      "related": [
        "page-resources",
        "develop"
      ],
      "sources": [
        "faq",
        "runtime",
        "windows"
      ],
      "extraSources": [
        "docs/zh/资源权限.md",
        "skill/nexus-ui-web/references/41-development-and-debugging.md"
      ]
    },
    {
      "id": "faq-install",
      "section": "faq",
      "group": SITE_I18N.text("打开与显示"),
      "title": SITE_I18N.text("运行组件下载或安装失败"),
      "summary": SITE_I18N.text("区分网络、包匹配、安装占用和安装完成后的状态问题。"),
      "outline": [
        SITE_I18N.text("下载和本地安装的区别"),
        SITE_I18N.text("包与环境是否匹配"),
        SITE_I18N.text("安装被占用"),
        SITE_I18N.text("卡片关闭后的处理"),
        SITE_I18N.text("安装结果核对")
      ],
      "related": [
        "runtime",
        "requirements"
      ],
      "sources": [
        "faq",
        "runtime",
        "windows"
      ],
      "extraSources": [
        "nexus_web/runtime_downloader/panel.py",
        "nexus_web/runtime_downloader/cli.py",
        "docs/zh/运行架构.md"
      ]
    },
    {
      "id": "faq-action",
      "section": "faq",
      "group": SITE_I18N.text("操作与数据"),
      "title": SITE_I18N.text("按钮能点但功能没有反应"),
      "summary": SITE_I18N.text("区分网页控件自身响应和动作真正到达 Python 的过程。"),
      "outline": [
        SITE_I18N.text("动作名与登记"),
        SITE_I18N.text("页面来源是否可信"),
        SITE_I18N.text("调用失败信息"),
        SITE_I18N.text("权限和业务异常"),
        SITE_I18N.text("结果与状态刷新")
      ],
      "related": [
        "actions",
        "api-actions"
      ],
      "sources": [
        "faq",
        "actions",
        "resources",
        "windows"
      ],
      "extraSources": [
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_core.js.in",
        "nexus_web/runtime/webui/action/registry.py",
        "docs/zh/资源权限.md"
      ]
    },
    {
      "id": "faq-state",
      "section": "faq",
      "group": SITE_I18N.text("操作与数据"),
      "title": SITE_I18N.text("Blender 数据变了，界面没更新"),
      "summary": SITE_I18N.text("确认状态声明、订阅和失效通知是否配合正确。"),
      "outline": [
        SITE_I18N.text("声明字段和查询"),
        SITE_I18N.text("是否订阅"),
        SITE_I18N.text("修改后是否通知更新"),
        SITE_I18N.text("连接是否失效"),
        SITE_I18N.text("取消与重新建立的边界")
      ],
      "related": [
        "state",
        "events"
      ],
      "sources": [
        "faq",
        "actions",
        "resources",
        "windows"
      ],
      "extraSources": [
        "nexus_web/runtime/webui/state/registry.py",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_subscriptions.js.in",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_lifecycle.js.in"
      ]
    },
    {
      "id": "faq-drag",
      "section": "faq",
      "group": SITE_I18N.text("操作与数据"),
      "title": SITE_I18N.text("标题区域无法拖动"),
      "summary": SITE_I18N.text("检查窗口透明设置和拖动标记，并排除按钮抢占拖动区域。"),
      "outline": [
        SITE_I18N.text("透明设置"),
        SITE_I18N.text("窗口形状和拖动标记"),
        SITE_I18N.text("按钮与第三方控件"),
        SITE_I18N.text("替换界面后标记丢失")
      ],
      "related": [
        "transparent",
        "api-page-markers"
      ],
      "sources": [
        "faq",
        "actions",
        "resources",
        "windows"
      ],
      "extraSources": [
        "docs/zh/窗口输入.md",
        "nexus_web/runtime/preload_resources/interaction/webui_interaction_snapshot.js.in"
      ]
    },
    {
      "id": "faq-hit",
      "section": "faq",
      "group": SITE_I18N.text("操作与数据"),
      "title": SITE_I18N.text("点不到控件或点击穿透"),
      "summary": SITE_I18N.text("检查可见形状、命中区域与透明区域是否一致。"),
      "outline": [
        SITE_I18N.text("哪些地方应该接收点击"),
        SITE_I18N.text("形状与命中标记"),
        SITE_I18N.text("控件是否在有效区域"),
        SITE_I18N.text("缩放下的边界")
      ],
      "related": [
        "transparent",
        "input"
      ],
      "sources": [
        "faq",
        "actions",
        "resources",
        "windows"
      ],
      "extraSources": [
        "docs/zh/窗口输入.md",
        "nexus_web/runtime/preload_resources/interaction/webui_interaction_geometry.js.in"
      ]
    },
    {
      "id": "faq-resource",
      "section": "faq",
      "group": SITE_I18N.text("操作与数据"),
      "title": SITE_I18N.text("图片或文件资源读不到"),
      "summary": SITE_I18N.text("检查资源是否发布、是否过期及是否把磁盘路径当成网页地址。"),
      "outline": [
        SITE_I18N.text("发布与引用"),
        SITE_I18N.text("有效期"),
        SITE_I18N.text("作用范围"),
        SITE_I18N.text("页面读取方式"),
        SITE_I18N.text("资源错误结果")
      ],
      "related": [
        "resources",
        "api-resources"
      ],
      "sources": [
        "faq",
        "actions",
        "resources",
        "windows"
      ],
      "extraSources": [
        "docs/zh/资源权限.md",
        "nexus_web/runtime/webui/resource/public.py",
        "nexus_web/websdk/nexus-resource-io.d.ts"
      ]
    },
    {
      "id": "faq-restart",
      "section": "faq",
      "group": SITE_I18N.text("操作与数据"),
      "title": SITE_I18N.text("提示重启或版本冲突"),
      "summary": SITE_I18N.text("先区分普通重启要求与磁盘身份冲突；重启不能修复磁盘内容冲突。"),
      "outline": [
        SITE_I18N.text("需要重启的条件"),
        SITE_I18N.text("身份冲突的含义"),
        SITE_I18N.text("当前服务仍在使用"),
        SITE_I18N.text("谁负责修复框架副本"),
        SITE_I18N.text("修复后的重新启动")
      ],
      "related": [
        "compatibility",
        "lifecycle"
      ],
      "sources": [
        "faq",
        "actions",
        "resources",
        "windows"
      ],
      "extraSources": [
        "docs/zh/运行架构.md",
        "skill/nexus-ui-web/references/50-troubleshooting.md"
      ]
    }
  ],
  "sections": [
    {
      "id": "guide",
      "title": SITE_I18N.text("使用指南"),
      "intro": SITE_I18N.text("从已有 Web 界面或起步模板开始，将页面接入 Blender，再逐步扩展场景操作、实时状态与文件交互，直到打包交付。")
    },
    {
      "id": "api",
      "title": SITE_I18N.text("接口参考"),
      "intro": SITE_I18N.text("查询 Python 和网页接口的参数、返回值、错误处理和类型。")
    },
    {
      "id": "faq",
      "title": SITE_I18N.text("常见问题"),
      "intro": SITE_I18N.text("按遇到的现象查找原因和解决步骤。"),
      "openingQuestion": {
        "id": "webview",
        "title": SITE_I18N.text("Nexus UI Web 和直接在 Blender 里打开网页有什么区别？"),
        "paragraphs": [
          SITE_I18N.text("点网页链接，通常会打开系统浏览器；用 WebView，则可以留在 Blender 窗口里浏览和操作网页。"),
          SITE_I18N.text("Nexus UI Web 还把网页显示、鼠标键盘操作，以及网页与 Blender 之间的通信都接好了。插件作者可以直接复用原来的网页，把精力放在工具本身。比如做一个材质库，只需告诉插件点击「应用」后该怎样给模型换材质，网页按钮怎么把这次点击传给 Blender，框架已经处理好了。")
        ]
      }
    }
  ]
};
