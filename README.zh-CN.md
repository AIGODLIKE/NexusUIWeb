<h1 align="center">
  <img src="assets/brand/nexus-web-logo.svg" width="40" height="40" align="top" alt="">
  Nexus UI Web
</h1>

<p align="center">用现代网页技术，为 Blender 插件制作界面。</p>

<p align="center">
  <a href="#运行要求"><img src="assets/readme/badges/blender.svg" alt="Blender macOS 与 Windows 最低版本 5.0.0" height="26"></a>
  <a href="#运行要求"><img src="assets/readme/badges/macos.svg" alt="macOS：Apple 芯片，arm64" height="26"></a>
  <a href="#运行要求"><img src="assets/readme/badges/windows.svg" alt="Windows x64" height="26"></a>
  <a href="LICENSE"><img src="assets/readme/badges/license.svg" alt="Apache-2.0 许可" height="26"></a>
</p>

<p align="center">
  <a href="#快速开始"><strong>快速开始 →</strong></a> &nbsp; · &nbsp;
  <a href="#界面展示">示例展示</a> &nbsp; · &nbsp;
  <a href="#运行要求">运行要求</a> &nbsp; · &nbsp;
  <a href="#文档导航">文档</a>
</p>

<p align="center"><sub><a href="README.md">English</a> · <strong>简体中文</strong> &nbsp; · &nbsp; <a href="https://nexusui.studio/">官网</a> &nbsp; · &nbsp; <a href="skill/nexus-ui-web/">AI 开发 Skill</a> &nbsp; · &nbsp; <a href="https://github.com/AIGODLIKE/NexusUIWeb/issues">问题反馈</a></sub></p>

**Nexus UI Web 是面向 Blender 插件的网页界面框架。** 用 **HTML、CSS 和 JavaScript** 设计界面，用 **Python** 编写插件逻辑，让网页界面与 Blender 中的操作和数据联动。

界面以悬浮窗口呈现在 Blender 编辑器中，框架负责窗口管理、输入处理和双向通信。你可以先体验官方示例，从模板开始开发，或使用配套 Skill 让 AI 协助制作自己的插件。

<a href="assets/readme/overview-zh.svg">
  <img src="assets/readme/overview-zh.svg" width="1920" alt="Nexus UI Web 工作原理：插件中的网页渲染为 Blender 界面，界面操作与 Python 逻辑双向通信。">
</a>

<p align="center"><a href="assets/readme/overview-zh.svg">查看完整原理图 ↗</a> &nbsp; · &nbsp; <a href="assets/readme/overview-static.svg">静态图</a><br><sub>动画展示数据流向，不代表实测速度。</sub></p>

## 网页的表现力，Blender 的工作流

<table>
<tr>
<td width="50%" valign="top">
<h3>自由设计前端</h3>
<p>用熟悉的网页技术设计工具界面，将构建后的网页和资源随插件一起分发。</p>
<a href="docs/zh/入口边界.md">本地网页应用&nbsp;→</a>
</td>
<td width="50%" valign="top">
<h3>界面与逻辑联动</h3>
<p>从网页触发 Python 操作，再将插件的数据与状态更新到界面。</p>
<a href="docs/zh/通信协议.md">连接业务逻辑&nbsp;→</a>
</td>
</tr>
<tr>
<td valign="top">
<h3>悬浮工具窗口</h3>
<p>设置尺寸、位置和透明效果，定义网页拖动区域；按需开启边缘调整大小，由网页负责响应式布局。</p>
<a href="docs/zh/窗口输入.md">窗口与输入&nbsp;→</a>
</td>
<td valign="top">
<h3>文件交互</h3>
<p>将文件拖入、粘贴、导入和导出接入界面，制作适合自己工作流的资源工具。</p>
<a href="skill/nexus-ui-web/references/22-file-interaction.md">文件交互指南&nbsp;→</a>
</td>
</tr>
<tr>
<td valign="top">
<h3>本地开发迭代</h3>
<p>开发时可开启本地文件变更后的页面刷新，在 Blender 中查看修改结果。</p>
<a href="docs/zh/资源权限.md">资源加载规则&nbsp;→</a>
</td>
<td valign="top">
<h3>多插件共存</h3>
<p>每个插件携带自己的框架副本，共享运行服务，各自的通信与资源保持隔离。</p>
<a href="docs/zh/运行架构.md">运行架构&nbsp;→</a>
</td>
</tr>
</table>

## 界面展示

官方示例随完整源码提供，展示如何用同一套框架制作不同的 Blender 工具：

| 示例源码 | 可以了解什么 | 在 Blender 中打开 |
| --- | --- | --- |
| [悬浮界面](examples/demos/floating_ui/) | 最小悬浮界面与开窗配置 | 3D 视图侧栏 → Web → 示例窗口 |
| [场景联动](examples/demos/scene_sync/) | 将场景数据连接到网页界面 | 3D 视图侧栏 → Web → 示例窗口 |
| [贴图工作台](examples/demos/texture_studio/) | 贴图资源与文件交互 | 着色器编辑器 → 右键菜单 → 打开贴图工作台 |

[查看全部示例 →](skill/nexus-ui-web/references/97-example-guide.md) 探索画布、节点和更多交互用法。

### 直接从源码体验

项目源码、模板、官方示例和手册均可从 GitHub 仓库下载。运行组件所需的第三方材料随包交付。官网可阅读中英文文档、搜索并操作三个浏览器演示。公司下载服务仅提供 Mac、Windows 运行组件和两者共用的一份下载清单。

1. 打开 [GitHub 仓库](https://github.com/AIGODLIKE/NexusUIWeb)，选择 **Code → Download ZIP**，解压下载的源码。按照[安装指南](https://nexusui.studio/articles/guide-obtain.html?lang=zh#examples)，将源码目录命名为 `nexus_web_ui`，放入当前 Blender 的本地扩展存储库，并在偏好设置中刷新、启用 **Nexus UI Web**。
2. 进入 **3D 视图侧栏 → Web**。缺少匹配的运行组件时，先按下载卡片安装；已有兼容组件时直接复用。
3. 组件就绪后，选择 **示例窗口 → 悬浮界面**，或尝试上表中的其他示例。

Mac 当前采用用户手动放行方式，运行组件尚未经过 Apple 公证。首次下载被系统拦截时，按[三步放行说明](https://nexusui.studio/articles/guide-runtime.html?lang=zh#online)确认后，回到仍打开的 Blender 下载卡片点“重试”，安装成功后打开示例。

> 离线阅读安装指南时，在浏览器中打开解压目录里的 `examples/panel/help-zh.html`。**源码压缩包不能通过 Blender 的“从磁盘安装”直接安装**；官方示例从源码启用，无需自行打包，也不另行提供示例安装包。

可选的**智能助手示例**需要[单独配置](https://nexusui.studio/ai.html?lang=zh#ai-assistant)。使用者自行选择 AI 服务、提供服务凭据并承担调用费用；基础示例不需要配置 AI 服务。

## 快速开始

### 让 AI 协助制作

配套的 [Nexus UI Web Skill](skill/nexus-ui-web/)为 AI 提供制作流程、模板和接口参考。

1. 使用支持 Skill 且能读写本地文件的 AI 工具，按该工具的方式安装**完整 Skill 目录**，保留其中的指南、脚本、模板和许可文件。
2. 让 AI 确认已经识别此 Skill，并告诉它完整框架源码的位置。
3. 想把网站搬进 Blender，就把网址或网页工程交给 AI。有原工程时优先把网页装进插件。给了网址但没指定方式时，AI 应先询问要在本机使用网页文件，还是在 Blender 里直接打开原站。选一个常用操作在 Blender 里试；需要断网使用时，从第一次打开就断网验证。详见[网页移植指南](skill/nexus-ui-web/references/14-web-migration.md)。

也可以描述新界面、提供设计参考图，或让 AI 继续修改已有插件。

具体步骤见[AI 制作指南](https://nexusui.studio/articles/guide-ai-start.html?lang=zh#skill)。这条路线使用你自己的 AI 开发工具，不需要先启用 Blender 中的智能助手示例。

### 自己开发插件

1. 将[起步模板](skill/nexus-ui-web/assets/plugin-template/)复制到新的插件目录，按[创建指南](skill/nexus-ui-web/references/10-create-addon.md)设置插件名称与标识。
2. 使用[框架复制工具](skill/nexus-ui-web/scripts/copy_framework.py)，从本仓库复制模板清单允许的框架文件，再编写自己的网页和 Python 逻辑。
3. 在 Blender 中启用并检查插件，按[交付指南](skill/nexus-ui-web/references/40-packaging-and-delivery.md)整理文件清单和安装包。

例如，在模板中声明一个居中、透明的窗口：

```python
from .nexus_web import web

spec = web.window(
    web.local_app("web/index.html"),
    title="My Blender Tool",
    size=web.window_size((640, 420)),
    placement=web.window_placement("center"),
    transparent=True,
)
```

这段代码只声明窗口，不会自行打开。请从[完整模板](skill/nexus-ui-web/assets/plugin-template/__init__.py)开始，保留框架登记、绑定、开关窗口与清理逻辑。页面路径相对于绑定插件时指定的资源根目录。

已有插件需要接入时，使用[集成指南](skill/nexus-ui-web/references/31-integrate-existing-addon.md)。网页构建和资源加载要求见[资源说明](docs/zh/资源权限.md)。

**将框架内嵌到自己的插件中**，通过 `nexus_web` 和 `nexus_web.web` 的公开接口接入。官方示例用于体验和学习，无需复制到自己的插件中。

## 运行要求

| 组成部分 | 要求 |
| --- | --- |
| Blender | macOS 与 Windows 最低 **5.0.0** |
| 平台 | **Apple 芯片的 macOS（arm64）** 或 **Windows x64**；不提供 Intel Mac 和 Linux 运行组件 |
| 你的插件 | 内嵌框架与本地网页资源 |
| 运行组件 | 与框架匹配，独立安装，供同一用户的插件共享 |

运行组件缺失或不兼容时，按内置下载卡片安装，也可使用匹配的本地运行组件 ZIP 离线安装。显示缺包卡片本身不会联网；在线下载安装在你确认后才开始。已有兼容组件会直接复用。

已有可用运行组件、有插件接入且 Blender 允许联网时，框架可在后台向 ACGGIT 下载服务查询适用更新，不受组件安装来源限制，包括在线下载、本地 ZIP、源码开发和来源记录不完整的安装。检查只查询下载信息，不自动下载或安装；安装或更新仍需你确认。本地 ZIP 安装过程本身保持离线；断网或 Blender 禁止联网不影响现有可用组件继续使用。安装详情见[运行架构](docs/zh/运行架构.md)。

本地界面不需要常驻开发服务器，页面使用的在线服务仍需要网络。**Blender 通信桥用于可信本地页面；开发服务器和远程页面不具备这套桥接能力。**

本源码的框架版本以根目录的 [`blender_manifest.toml`](blender_manifest.toml)（`version` 字段）为准；运行组件按平台独立编号，不与框架版本号绑定。0.x 阶段只维护最新正式版，不保证版本间兼容，也不承诺直接兼容 1.0；升级前请阅读[版本与兼容说明](docs/zh/运行架构.md#扩展注册)。

## 文档导航

Skill 及其配套指南使用英文。

| 制作插件 | 理解框架 |
| --- | --- |
| [创建新插件](skill/nexus-ui-web/references/10-create-addon.md) | [公开入口与生命周期](docs/zh/入口边界.md) |
| [动作与状态指南](skill/nexus-ui-web/references/20-actions-and-state.md) | [通信协议](docs/zh/通信协议.md) |
| [窗口指南](skill/nexus-ui-web/references/30-windows-and-layout.md) · [文件指南](skill/nexus-ui-web/references/22-file-interaction.md) | [窗口输入](docs/zh/窗口输入.md) · [资源边界](docs/zh/资源权限.md) |
| [Python 接口](skill/nexus-ui-web/references/95-python-api-reference.md) · [页面 SDK](skill/nexus-ui-web/references/96-page-sdk-reference.md) | [架构地图](docs/zh/架构地图.md) · [全部文档](docs/README.md) |

通过 [GitHub 问题反馈区](https://github.com/AIGODLIKE/NexusUIWeb/issues)报告问题或提问。项目不提供专门支持服务或响应时限承诺。

## 仓库结构

<details>
<summary><strong>查看源码、示例与开发资料</strong></summary>

| 目录 | 用途 |
| --- | --- |
| [nexus_web/](nexus_web/) | 框架源码；通过复制工具内嵌到自己的插件 |
| [examples/](examples/) | 与仓库根扩展一起构成官方示例插件，供体验和学习 |
| [skill/nexus-ui-web/](skill/nexus-ui-web/) | AI 开发流程、模板、脚本和接口参考 |
| [docs/](docs/README.md) | 中英文开发与架构文档 |
| [qa/](qa/) | 框架维护检查，使用方式见 [GATE.md](GATE.md) |

示例内部实现和维护工具不属于公开接口，也不是制作插件时需要复制的框架依赖。

第一次维护框架时，请先完成[开发环境准备](docs/zh/质量门禁.md#首次准备开发环境)，再按任务补齐平台编译工具。插件作者和普通使用者继续按上面的路线使用。

</details>

## 与 NexusUI 的关系

Nexus UI Web 源自 NexusUI 的 Web 部分，可以独立使用。同一插件可以同时采用两套框架，但需要分别使用独立窗口。具体接入与共存方式见[入口说明](docs/zh/入口边界.md)。

## 许可与致谢

框架、官方示例和运行组件免费提供。项目自研源码采用 [Apache-2.0](LICENSE)。新版独立运行组件中的自研代码仅按 Apache-2.0 提供，已分发版本以随包声明为准。作为完整 Blender 扩展交付的框架与官方示例按 [GPL-3.0-or-later](COPYING) 提供，包括直接从源码启用的版本。各自的授权范围见 [NOTICE](NOTICE.md)。第三方软件与素材保留各自的许可和版权声明。视觉素材与品牌的使用范围也以 NOTICE 为准，代码许可不自动授予商标权或官方背书。

分发内嵌框架的插件时，须保留许可与第三方声明，并提供对应的可修改源码及必要构建材料。具体要求见[交付指南](skill/nexus-ui-web/references/40-packaging-and-delivery.md)。

感谢 **Blender、CEF、Chromium** 及相关开源项目提供的基础。官方示例还使用了 Excalidraw、React Flow、Three.js 等项目，完整归属见[第三方许可索引](THIRD_PARTY_LICENSES.md)。

---

<p align="center"><a href="#快速开始">开始制作插件</a> &nbsp; · &nbsp; <a href="#文档导航">查阅文档</a> &nbsp; · &nbsp; <a href="README.md">English</a></p>
