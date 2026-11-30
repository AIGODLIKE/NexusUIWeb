"""Blender-native translations for the examples workspace."""

from __future__ import annotations

from collections.abc import Mapping

from ..shared import _blender

_TRANSLATION_KEY = __name__
_DEFAULT_CONTEXT = "*"
_OPERATOR_CONTEXT = "Operator"

_ZH_HANS: Mapping[str, str] = {
    "About Nexus UI Web": "用途说明",
    "Build Blender add-on interfaces with web technology.": "用网页技术为 Blender 插件制作界面。",
    "This extension contains the official examples for exploring and learning.": "本扩展提供官方示例，供体验与学习。",
    "Your own add-on embeds the framework; it does not require these examples.": "制作自己的插件只需内嵌框架，无需依赖本示例。",
    "Apple silicon Mac and Windows x64; Blender 5.0 or later.": "支持 Apple 芯片 Mac、Windows x64，最低 Blender 5.0。",
    "Start Exploring": "开始体验",
    "3D Viewport sidebar > Web > Example Windows > Floating UI": "3D 视图侧栏 → Web → 示例窗口 → 悬浮界面",
    "Texture Studio: Shader Editor > right-click > Open Texture Studio": "贴图工作台：着色器编辑器 → 右键 → 打开贴图工作台",
    "Click Floating UI again in the sidebar to close it.": "再次点击侧栏中的“悬浮界面”即可关闭窗口。",
    "If the runtime is missing or incompatible, install it from the download card or a local ZIP before opening an example.": "运行组件缺失或不兼容时，先按下载卡片或用本地 ZIP 安装，再打开示例。",
    "An already compatible runtime is reused. AI features need separate setup.": "已有兼容运行组件时直接复用。智能助手还需单独准备。",
    "Learn and Get Help": "学习与帮助",
    "Guide and AI Skill": "入门与 AI Skill 指南",
    "License and Credits": "许可与第三方声明",
    "Browse Source": "浏览源码",
    "Official Website": "官方网站",
    "Project on GitHub": "项目源码",
    "Report an Issue": "问题反馈",
    "Report framework issues on GitHub. For help with a third-party add-on, contact its author.": "框架问题请通过 GitHub 反馈。第三方插件的使用问题请先联系插件作者。",
    "Status Information": "状态信息",
    "Position Calibration": "位置校准",
    "Plugin Scale": "插件缩放",
    "Retry": "重新检测",
    "Resolve Current Blender": "解析当前 Blender",
    "Select blender.pdb": "选择 blender.pdb",
    "Clear Selected PDB": "清除已选 PDB",
    "Start Background Process": "启动后台程序",
    "Stop Background Process": "关闭后台程序",
    "Toggle Example Window": "切换示例窗口",
    "Open Texture Studio": "打开贴图工作台",
    "Calibrate Example Window Position": "校准示例窗口位置",
    "Voxel World Roam": "体素世界漫游",
    "Example Windows": "示例窗口",
    "Interaction Lab": "交互实验室",
    "Floating UI": "悬浮界面",
    "Scene Sync": "场景联动",
    "Framework Tour": "框架导览",
    "Texture Studio": "贴图工作台",
    "Infinite Canvas": "无限画布",
    "Node Studio": "节点工作台",
    "Holographic Card": "全息卡片",
    "Voxel World": "体素世界",
    "Performance": "性能",
    "Frame Rate: {value}": "界面帧率：{value}",
    "CEF Frame Rate: {value}": "Web 帧率：{value}",
    "Frame: {value}": "画面尺寸：{value}",
    "Texture {value}": "纹理 {value}",
    "Overall Status": "总体状态",
    "Status": "状态",
    "Details": "详情",
    "{label} (continued)": "{label}续",
    "Last Failure": "最近失败",
    "Last Error": "最近错误",
    "Runtime Status": "运行状态",
    "Runtime Package": "运行组件",
    "Native Bridge": "原生桥接",
    "Background Process": "后台程序",
    "Session/Slot": "会话/槽位",
    "Symbol Resolution": "符号解析",
    "Runtime Details": "运行详情",
    "Background Pool": "后台池",
    "Symbol Details": "符号详情",
    "Diagnostics": "诊断信息",
    "Size Source": "尺寸来源",
    "Host Declaration": "宿主声明",
    "CSS Viewport": "CSS 视口",
    "Display Size": "显示尺寸",
    "Device Scale": "设备缩放",
    "Current Position": "当前坐标",
    "Top Left": "左上",
    "Top": "上",
    "Top Right": "右上",
    "Middle Left": "左中",
    "Center": "中心",
    "Middle Right": "右中",
    "Bottom Left": "左下",
    "Bottom": "下",
    "Bottom Right": "右下",
    "Unavailable": "不可用",
    "Not Created": "未创建",
    "Shared": "已共享",
    "Waiting for Shared Runtime": "等待共享运行时",
    "Unsupported Platform": "平台不支持",
    "Self-check Passed": "已通过自检",
    "Resolving": "解析中",
    "Missing": "缺失",
    "Failed": "失败",
    "Waiting for Bridge": "等待桥接层",
    "Ready": "已就绪",
    "Not Required": "不需要",
    "Not Started": "未启动",
    "Not Installed": "未安装",
    "Missing or Incomplete": "缺失或不完整",
    "Runtime Hook Not Implemented": "运行钩子未实现",
    "Not Checked": "未检测",
    "Not Ready": "未就绪",
    "No Session": "无会话",
    "Unused": "未占用",
    "Error": "错误",
    "New": "新建",
    "Checking": "预检中",
    "Starting Background Process": "启动后台中",
    "Starting Slot": "启动槽位中",
    "Waiting for Background Confirmation": "等待后台确认",
    "Waiting for First Frame": "占位未绘制",
    "Running": "运行中",
    "Hidden": "已隐藏",
    "Closing": "关闭中",
    "Closed": "已关闭",
    "Starting": "启动中",
    "Stopping": "停止中",
    "Stopped": "已释放",
    "Occupied": "已占用",
    "Faulted": "异常",
    "Exited": "已退出",
    "Crashed": "异常退出",
    "Start Failed": "启动失败",
    "Restart Limited": "重启受限",
    "Manifest Missing": "清单缺失",
    "Invalid Manifest": "清单无效",
    "Placeholder Package": "占位包",
    "Invalid Path": "路径无效",
    "Load Failed": "加载失败",
    "Missing Symbols": "符号缺失",
    "ABI Mismatch": "ABI 不匹配",
    "Structure Mismatch": "结构体不匹配",
    "Invalid Metadata": "元数据无效",
    "Vulkan Required": "需要 Vulkan",
    "Symbol Configuration Missing": "符号配置缺失",
    "Symbol Configuration Failed": "符号配置失败",
    "Not Selected": "未选择",
    "Incompatible": "不兼容",
    "Platform Mismatch": "平台不匹配",
    "Incomplete Files": "文件不完整",
    "Installation Required": "需要安装",
    "Update Required": "需要更新",
    "Data Path Not Writable": "数据目录不可写",
    "Nexus UI Web is available": "Nexus UI Web 已可用",
    "The Web runtime is unavailable.": "Web 运行时不可用。",
    "The Web runtime package is missing or incomplete.": "Web 运行组件缺失或不完整。",
    "The Web runtime package is incompatible.": "Web 运行组件不兼容。",
    "The Web runtime package does not match this platform.": "Web 运行组件平台不匹配。",
    "The Web runtime package is damaged or missing required files.": "Web 运行组件损坏或缺少关键文件。",
    "The Web runtime data directory is not writable.": "Web 运行数据目录不可写。",
    "Nexus UI Web is preparing symbols for this Blender installation.": "Nexus UI Web 正在准备当前 Blender 的符号。",
    "The background process is unavailable.": "后台程序不可用。",
    "This platform is not currently supported by Nexus UI Web.": "当前平台暂不支持 Nexus UI Web。",
    "This build has not connected the Web runtime hooks yet.": "当前构建尚未接入 Web 运行时钩子。",
    "The Web runtime is not ready.": "Web 运行时尚未就绪。",
    "The Web runtime package has not been selected or installed in the expected location.": "Web 运行组件尚未选择或未放到约定位置。",
    "Install the Web runtime package.": "需要安装 Web 运行组件。",
    "Update the Web runtime package.": "需要更新 Web 运行组件。",
    "The background process failed to start.": "后台程序启动失败。",
    "The background process exited unexpectedly.": "后台程序异常退出。",
    "The background process reached its restart limit.": "后台程序已达到重启上限。",
    "The native bridge manifest is missing.": "原生桥接层清单缺失。",
    "The native bridge manifest is invalid.": "原生桥接层清单无效。",
    "The native bridge is still a placeholder package.": "原生桥接层仍是占位包。",
    "The native bridge is not installed.": "原生桥接层尚未安装。",
    "The native bridge path is invalid.": "原生桥接层路径无效。",
    "The native bridge library failed to load.": "原生桥接层动态库加载失败。",
    "The native bridge is missing required symbols.": "原生桥接层缺少必要符号。",
    "The native bridge ABI version does not match.": "原生桥接层 ABI 版本不匹配。",
    "The native bridge structure size does not match.": "原生桥接层结构体大小不匹配。",
    "The native bridge returned invalid metadata.": "原生桥接层返回的元数据无效。",
    "The Windows native bridge GPU path requires Blender to use Vulkan.": "Windows 原生桥接层正式 GPU 路线需要 Blender 使用 Vulkan 后端。",
    "The native bridge is missing symbol configuration for this Blender installation.": "原生桥接层缺少当前 Blender 的符号配置。",
    "The native bridge symbol configuration failed.": "原生桥接层符号配置失败。",
    "The background process runtime is not installed.": "后台程序运行时尚未安装。",
    "This platform is outside the initial support scope.": "当前平台不在首批支持范围内。",
    "Waiting for Self-check": "等待自检",
    "Waiting for Check": "等待检测",
    "A compatible Web runtime package is required.": "需要安装兼容的 Web 运行组件。",
    "Use the runtime download card to install a matching package.": "请通过运行组件下载卡片安装匹配的组件。",
    "A matching local ZIP can also be installed offline.": "也可选择匹配的本地 ZIP 离线安装。",
    "Then click Retry.": "完成后点击重新检测。",
    "Runtime data path is not writable.": "Web 运行数据目录不可写。",
    "Check local permissions, then retry.": "请检查本地权限后重新检测。",
    "Web runtime package is not usable.": "Web 运行组件不可用。",
    "Nexus UI Web is not installed.": "Nexus UI Web 未安装。",
    "Install or enable the Web runtime before opening a Nexus UI Web demo.": "请先安装或启用 Web 运行能力，再打开 Nexus UI Web 示例。",
    "The Web runtime still has an unavailable dependency; the panel is running in safe mode.": "Web 运行时仍有未迁移依赖，N 面板已安全降级。",
    "{detail} Reason: {reason}": "{detail} 原因：{reason}",
    "Background PID {pid}": "后台 PID {pid}",
    "Background process is running": "后台进程已运行",
    "{status} · Executable {path}": "{status} · 启动路径 {path}",
    "Blender Process {pid}": "Blender 进程 {pid}",
    "Background Process {pid}": "后台进程 {pid}",
    "Background Process --": "后台进程 --",
    "Latest window failure: {error_code} · {message}": "最近窗口失败：{error_code} · {message}",
    "Latest window failure: {message}": "最近窗口失败：{message}",
    "Unsupported Texture Format": "纹理格式不支持",
    "GPU Copy Failed": "GPU 复制失败",
    "GPU Import Failed": "GPU 导入失败",
    "Stale Bridge Symbols": "桥接符号已过期",
    "Native Draw Failed": "原生绘制失败",
    "Unknown": "未知",
    "Unknown reason": "未知原因",
    "{status}: {message}": "{status}：{message}",
    "Failed to read background process status: {message}": "读取后台程序状态失败：{message}",
    "Failed to start background process: {message}": "后台程序启动失败：{message}",
    "Select a file named blender.pdb.": "请选择名为 blender.pdb 的文件。",
    "The selected blender.pdb file does not exist or cannot be read.": "选择的 blender.pdb 文件不存在或无法读取。",
    "The current Blender PDB identity cannot be read, so the blender.pdb directory was not saved.": "当前 Blender 的 PDB 身份不可读，不能安全保存 blender.pdb 目录。",
    "Failed to save the blender.pdb directory: {message}": "blender.pdb 目录保存失败：{message}",
    "The blender.pdb directory was saved, but automatic symbol resolution failed: {message}": "已记录 blender.pdb 目录，但自动解析符号失败：{message}",
    "The blender.pdb directory was saved and symbols are being resolved again. If it still does not match, select the blender.pdb for the current Blender installation.": "已记录 blender.pdb 目录，正在重新解析符号。若仍提示不匹配，请重新选择当前 Blender 的 blender.pdb。",
    "The selected blender.pdb directory was cleared and symbols are being resolved again.": "已清除手动选择的 blender.pdb 目录，正在重新解析符号。",
    "No blender.pdb directory is currently selected.": "当前没有手动选择的 blender.pdb 目录。",
    "Failed to open demo: the button did not provide a window key.": "示例打开失败：按钮没有传入窗口标识。",
    "Failed to open demo: the Web availability module is not loaded.": "示例打开失败：Web 可用性模块未加载。",
    "Failed to open demo: unknown window {window_key}.": "示例打开失败：未知窗口 {window_key}。",
    "Opening demo: {name}": "正在打开示例：{name}",
    "Failed to refresh demo: action bridge registration failed.": "示例刷新失败：动作桥注册失败。",
    "Failed to open demo: could not read the current session: {message}": "示例打开失败：读取当前会话失败：{message}",
    "Failed to open demo: all Web window slots are in use.": "示例打开失败：当前 Web 窗口槽位已满。",
    "Starting background process...": "正在启动后台程序……",
    "Failed to open demo: {message}": "示例打开失败：{message}",
    "Failed to open demo: {name} has no window configuration.": "示例打开失败：{name} 没有窗口配置。",
    "Failed to open demo: action bridge registration failed.": "示例打开失败：动作桥注册失败。",
    "Creating demo window...": "正在创建示例窗口……",
    "The Web package is not loaded.": "Web package 未加载。",
    "Unknown demo: {window_key}": "未知示例：{window_key}",
    "{message}; demo client cleanup failed: {error}": "{message}；示例客户端清理失败：{error}",
    "No matching target area could be opened.": "没有匹配到可打开的目标区域。",
    "Some target windows opened: {opened}/{total}; {message}": "目标窗口部分打开：{opened}/{total}；{message}",
    "Some target windows opened: {opened}/{total}.": "目标窗口部分打开：{opened}/{total}。",
    "Esc Exit": "Esc 退出",
}

TRANSLATIONS = {
    "zh_HANS": {
        (context, source): translation
        for source, translation in _ZH_HANS.items()
        for context in (_DEFAULT_CONTEXT, _OPERATOR_CONTEXT)
    }
}

_registered = False


def _translations_api(bpy: object | None = None) -> object | None:
    module = _blender.load_bpy_module() if bpy is None else bpy
    app = getattr(module, "app", None)
    return getattr(app, "translations", None)


def iface(message: str) -> str:
    """Translate one Blender interface message, or return its English source."""

    translations = _translations_api()
    translate = getattr(translations, "pgettext_iface", None)
    if not callable(translate):
        return message
    translated = translate(message)
    return translated if isinstance(translated, str) else message


def format_iface(message: str, /, **values: object) -> str:
    """Translate a fixed template before inserting user or runtime values."""

    return iface(message).format(**values)


def register(bpy: object) -> None:
    """Register examples translations with Blender once."""

    global _registered  # noqa: PLW0603 - mirrors Blender registration lifecycle.
    if _registered:
        return
    translations = _translations_api(bpy)
    register_translations = getattr(translations, "register", None)
    if not callable(register_translations):
        raise RuntimeError("Blender translations are unavailable.")
    register_translations(_TRANSLATION_KEY, TRANSLATIONS)
    _registered = True


def unregister(bpy: object) -> None:
    """Remove examples translations from Blender."""

    global _registered  # noqa: PLW0603 - mirrors Blender registration lifecycle.
    if not _registered:
        return
    translations = _translations_api(bpy)
    unregister_translations = getattr(translations, "unregister", None)
    if not callable(unregister_translations):
        raise RuntimeError("Blender translations are unavailable during cleanup.")
    unregister_translations(_TRANSLATION_KEY)
    _registered = False
