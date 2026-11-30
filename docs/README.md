# Nexus UI Web 文档

本目录面向插件作者和框架贡献者，介绍公开入口、资源权限、窗口输入、通信协议、运行架构与质量检查。制作插件的步骤、模板和示例用法见 [Skill 参考资料](../skill/nexus-ui-web/SKILL.md)。

接口与运行行为对应本仓库的框架版本。架构文档解释实现及其边界，质量检查入口见 [GATE.md](../GATE.md)。

中文文档在 `zh/`，英文版在 `en/`（[English index](en/README.md)）。中文为维护来源，两种语言随同一变更更新。

## 仓库边界

仓库根扩展与 [`examples/`](../examples/) 共同构成官方完整示例插件，供学习和维护使用。它们不属于正式 `nexus_web/` 框架，也不是公共 API。插件作者应复制正式的 `nexus_web/` 框架目录，不应复制或依赖 `examples/` 中的示例与维护实现。

## 阅读顺序

1. [入口边界](zh/入口边界.md)：项目定位与最小上手示例、公开入口、插件绑定、窗口与浏览器控制、WebUI bridge、Resource IO 用法、Core / Web 共存边界。
2. [架构地图](zh/架构地图.md)：仓库分几层、每个目录管什么、`runtime/` 子领域依赖方向、新增代码归位决策。
3. [资源权限](zh/资源权限.md)：本地页面、开发服务器、远程 HTTPS 页面、资源根隔离、导航校验、WebUI 信任边界、Resource IO 权限与生命周期。
4. [窗口输入](zh/窗口输入.md)：尺寸、viewport、placement、宿主位置、透明命中、网页拖拽、指针、键盘、IME、resize 和 DPI 边界。
5. [通信协议](zh/通信协议.md)：本地可信 WebUI bridge、request / response、host message、helper control、上行事件通道、浏览器状态和错误脱敏。
6. [运行架构](zh/运行架构.md)：Web 自有 provider、host、runtime、helper、native bridge、运行包、测试/发行包、缺包边界、平台身份和验证范围。
7. [质量门禁](zh/质量门禁.md)：维护者首次准备开发环境、`precise` / `full` 两种源码级门禁、路径升级规则、静态红线、QA 目录和测试/发行包边界。

## 文件集合

正式 `docs/` 维护：本索引、`zh/` 下的 7 篇中文内容文档，以及 `en/` 下对应的英文版：

- [README.md](README.md)
- [zh/入口边界.md](zh/入口边界.md)
- [zh/架构地图.md](zh/架构地图.md)
- [zh/资源权限.md](zh/资源权限.md)
- [zh/窗口输入.md](zh/窗口输入.md)
- [zh/通信协议.md](zh/通信协议.md)
- [zh/运行架构.md](zh/运行架构.md)
- [zh/质量门禁.md](zh/质量门禁.md)
- [en/README.md](en/README.md)
- [en/entry.md](en/entry.md)
- [en/map.md](en/map.md)
- [en/resource.md](en/resource.md)
- [en/input.md](en/input.md)
- [en/protocol.md](en/protocol.md)
- [en/runtime.md](en/runtime.md)
- [en/gate.md](en/gate.md)

## 文档边界

架构与协议文档描述当前接口、运行机制和限制；源码定位信息供贡献者查阅。基础环境准备和质量检查步骤集中在[质量门禁](zh/质量门禁.md#首次准备开发环境)，平台编译工具与 SDK 准备见[运行架构](zh/运行架构.md#维护者编译准备)，使用任务由 Skill 参考资料说明。

源码检查、平台构建和真实 Blender 验证各有覆盖范围，详见[质量门禁](zh/质量门禁.md#全量模式)。维护文档时同步中英文、索引和本地链接；正式文档集合及小节结构由现有合同测试核对。
