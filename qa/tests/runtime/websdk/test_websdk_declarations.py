from __future__ import annotations

from qa.tests.runtime.websdk._sdk_sources import (
    _REPO_ROOT,
    _bridge_sdk_source,
)


def test_websdk_type_declarations_cover_sdk_surface() -> None:
    websdk_root = _REPO_ROOT / "nexus_web/websdk"
    declarations = (websdk_root / "nexus-webui.d.ts").read_text(encoding="utf-8")
    resource_io_declarations = (websdk_root / "nexus-resource-io.d.ts").read_text(encoding="utf-8")
    sdk_source = _bridge_sdk_source()
    sdk_surface = (
        "acquireNexusWebUI",
        "whenNexusWebUIReady",
        "ready",
        "dispose",
        "action",
        "callWithResource",
        "state",
        "lifecycle",
        "event",
        "window",
        "close",
        "resource",
        "interaction",
        "transform",
        "begin",
        "drag",
        "isSuppressed",
        "subscribe",
        "unsubscribe",
        "describe",
        "store",
        "getSnapshot",
        "info",
        "upload",
        "url",
        "arrayBuffer",
    )
    for name in sdk_surface:
        assert name in sdk_source, f"SDK script lost symbol: {name}"
        assert name in declarations, f"nexus-webui.d.ts is missing SDK symbol: {name}"
    adapters = {
        "nexus-webui-react.js": ("createWebUIHooks", "useWebUIState"),
        "nexus-webui-vue.js": ("createWebUIComposables", "useWebUIState"),
        "nexus-webui-svelte.js": ("createWebUIStores", "stateStore"),
    }
    for filename, factories in adapters.items():
        source = (websdk_root / filename).read_text(encoding="utf-8")
        for factory in factories:
            assert factory in source, f"{filename} is missing factory: {factory}"
            assert factory in declarations, f"nexus-webui.d.ts is missing adapter symbol: {factory}"
    resource_kit = (websdk_root / "nexus-resource-kit.js").read_text(encoding="utf-8")
    for name in (
        "NEXUS_RESOURCE_KIT_VERSION",
        "NexusResourceKit",
        "attach",
        "loadImage",
        "loadImageBitmap",
        "loadHDRBytes",
    ):
        assert name in resource_kit, f"nexus-resource-kit.js is missing symbol: {name}"
        assert name in declarations, f"nexus-webui.d.ts is missing resource kit symbol: {name}"
    takeover_declaration = (
        "export interface NexusTakeoverModule {\n  readonly version: string;\n  enable(): void;\n  disable(): void;\n}"
    )
    assert takeover_declaration in resource_io_declarations
    for filename, module_name, version_name in (
        ("nexus-file-input-takeover.js", "NexusFileInputTakeover", "NEXUS_FILE_INPUT_TAKEOVER_VERSION"),
        ("nexus-download-takeover.js", "NexusDownloadTakeover", "NEXUS_DOWNLOAD_TAKEOVER_VERSION"),
    ):
        source = (websdk_root / filename).read_text(encoding="utf-8")
        for name in (module_name, version_name, "enable", "disable"):
            assert name in source, f"{filename} is missing takeover symbol: {name}"
        assert f"const {module_name}: NexusTakeoverModule;" in resource_io_declarations
        assert f"const {version_name}: string;" in resource_io_declarations
    result_interface = (
        "export interface WebUIStateGetResult {\n"
        "  canonicalKey: string;\n"
        "  snapshot: WebUISnapshot;\n"
        "  stateRef?: string;\n"
        "}"
    )
    assert result_interface in declarations
    assert "): Promise<WebUIStateGetResult>;" in declarations
    assert "Promise<WebUISnapshot & Record<string, WebUIJSONValue>>" not in declarations
    sort_entry = "export type WebUIStateSortEntry =\n  | string\n  | { field: string; direction: 'asc' | 'desc' };"
    assert sort_entry in declarations
    assert "sort?: readonly WebUIStateSortEntry[];" in declarations
    assert "WebUIJSONValue | readonly WebUIStateSortEntry[] | undefined" in declarations
