from __future__ import annotations

from pathlib import Path

import pytest

from nexus_web.cef import args as cef_args
from nexus_web.identity import paths as runtime_paths
from nexus_web.identity import resolution as _identity
from nexus_web.identity import runtime as runtime_identity
from nexus_web.native.symbols import fsutil
from nexus_web.native.symbols.blender_pdb_resolver import resolve_blender_symbols
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL


def test_runtime_identity_seals_display_and_machine_names() -> None:
    assert runtime_identity.PRODUCT_NAME == "Nexus UI Web"
    assert runtime_identity.PYTHON_PACKAGE == "nexus_web"
    assert runtime_identity.BLENDER_EXTENSION_ID == "nexus_web_ui"
    assert ".".join(str(part) for part in runtime_identity.WEB_VERSION) == runtime_identity.WEB_VERSION_TEXT
    assert runtime_identity.RUNTIME_NAME == "NexusWebUIRuntime"
    assert runtime_identity.USER_DIRECTORY_NAME == "Nexus UI Web"


def test_runtime_identity_seals_runtime_prefixes() -> None:
    assert runtime_identity.ENV_PREFIX == "NEXUS_WEB_UI_"
    assert runtime_identity.CLI_PREFIX == "--nexus-web-ui-"
    assert runtime_identity.PACKAGE_ID_PREFIX == "nexus-web-ui-runtime-"
    assert runtime_identity.PLIST_PROTOCOL_KEY == "NexusWebUIProtocol"


def test_runtime_identity_seals_helper_names() -> None:
    assert runtime_identity.MACOS_RUNTIME_APP_NAME == "NexusWebUIRuntime.app"
    assert runtime_identity.MACOS_RUNTIME_EXECUTABLE_NAME == "NexusWebUIRuntime"
    assert runtime_identity.MACOS_RUNTIME_BUNDLE_ID == "io.nexuswebui.runtime"
    assert runtime_identity.MACOS_RUNTIME_IDENTITY_FILENAME == "nexus_web_ui_runtime.json"
    assert runtime_identity.MACOS_RUNTIME_KIND == "macos_nexus_web_ui_runtime"
    assert runtime_identity.MACOS_HELPER_APP_NAME == "NexusWebUIRuntime Helper.app"
    assert runtime_identity.MACOS_HELPER_ALERTS_APP_NAME == "NexusWebUIRuntime Helper (Alerts).app"
    assert runtime_identity.MACOS_HELPER_GPU_APP_NAME == "NexusWebUIRuntime Helper (GPU).app"
    assert runtime_identity.MACOS_HELPER_PLUGIN_APP_NAME == "NexusWebUIRuntime Helper (Plugin).app"
    assert runtime_identity.MACOS_HELPER_RENDERER_APP_NAME == "NexusWebUIRuntime Helper (Renderer).app"
    assert runtime_identity.WINDOWS_RUNTIME_EXE_NAME == "NexusWebUIRuntime.exe"
    assert runtime_identity.WINDOWS_RUNTIME_DIR_NAME == "nexus_web_ui_runtime"
    assert runtime_identity.WINDOWS_RUNTIME_IDENTITY_FILENAME == "nexus_web_ui_runtime.json"
    assert runtime_identity.WINDOWS_RUNTIME_KIND == "windows_nexus_web_ui_runtime"


def test_runtime_identity_helper_builds_sealed_cli_names() -> None:
    assert runtime_identity.cli_name("runtime-id") == "--nexus-web-ui-runtime-id"


def test_import_identity_uses_sealed_package_identity() -> None:
    assert _identity.WEB_PACKAGE_LEAF == runtime_identity.PYTHON_PACKAGE
    assert _identity.WEB_DEFAULT_OWNER_ID == runtime_identity.PYTHON_PACKAGE
    assert _identity.WEB_SHARED_NAMESPACE_PREFIX == runtime_identity.PYTHON_PACKAGE


@pytest.mark.parametrize(
    ("module_name", "package_root", "host_package"),
    (
        ("nexus_web.provider.registry", "nexus_web", None),
        ("addon.nexus_web.provider.registry", "addon.nexus_web", "addon"),
        (
            "extensions.nexus_web.addon.nexus_web.provider.registry",
            "extensions.nexus_web.addon.nexus_web",
            "extensions.nexus_web.addon",
        ),
    ),
)
def test_import_identity_resolves_the_embedded_package_boundary(
    module_name: str, package_root: str, host_package: str | None
) -> None:
    assert _identity.resolve_import_identity(module_name=module_name) == _identity.WebImportIdentity(
        package_root=package_root,
        owner_id=host_package or "nexus_web",
        host_package=host_package,
        embedded=host_package is not None,
    )


def test_legacy_web_runtime_home_is_ignored(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    legacy_home = tmp_path / "legacy"
    legacy_home_env = "NEXUSUI" + "_" + "WEB" + "SURFACE" + "_HOME"
    monkeypatch.setenv(legacy_home_env, str(legacy_home))
    monkeypatch.delenv(runtime_identity.HOME_ENV_NAME, raising=False)
    monkeypatch.delenv(runtime_identity.CONFIG_DIR_ENV_NAME, raising=False)
    monkeypatch.delenv(runtime_identity.DATA_DIR_ENV_NAME, raising=False)
    monkeypatch.setattr(runtime_paths, "is_macos", lambda: True)
    monkeypatch.setattr(runtime_paths, "is_windows", lambda: False)

    assert runtime_paths.user_web_runtime_root() != legacy_home
    assert runtime_paths.runtime_config_dir() != legacy_home / "config"
    assert runtime_paths.user_web_runtime_root().parts[-1] == runtime_identity.USER_DIRECTORY_NAME


def test_new_runtime_path_overrides_are_independent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    data_dir = tmp_path / "data"
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(config_dir))
    monkeypatch.setenv(runtime_identity.DATA_DIR_ENV_NAME, str(data_dir))
    monkeypatch.setenv(runtime_identity.CACHE_DIR_ENV_NAME, str(cache_dir))

    helper_paths = runtime_paths.runtime_helper_data_paths_for_scope(
        runtime_paths.WebDataScope(runtime_id="runtime.demo", helper_key="helper.demo")
    )
    browser_paths = runtime_paths.runtime_browser_state_data_paths_for_scope(
        helper_paths,
        browser_state_key="runtime/default",
    )

    assert runtime_paths.runtime_config_dir() == config_dir
    assert helper_paths.root.is_relative_to(data_dir)
    assert helper_paths.cef_root_dir.is_relative_to(cache_dir)
    assert browser_paths.cef_cache_path.is_relative_to(helper_paths.cef_root_dir)


def test_windows_symbol_caches_use_new_user_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    local_app_data = tmp_path / "local_app_data"
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    monkeypatch.delenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", raising=False)

    expected = local_app_data / runtime_identity.USER_DIRECTORY_NAME / "blender_symbol_cache"

    assert fsutil._cache_dir() == expected
    assert resolve_blender_symbols.default_cache_dir() == expected


def test_helper_command_and_environment_use_sealed_runtime_names(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(cef_args.os, "name", "nt")
    helper_paths = runtime_paths.WebHelperDataPaths(
        root=tmp_path / "data",
        control_dir=tmp_path / "data" / "control",
        state_dir=tmp_path / "data" / "state",
        logs_dir=tmp_path / "data" / "logs",
        crash_dumps_dir=tmp_path / "data" / "crash_dumps",
        cef_root_dir=tmp_path / "data" / "cef_root",
    )
    browser_paths = runtime_paths.WebBrowserStateDataPaths(
        browser_state_key="runtime/default",
        cef_cache_path=tmp_path / "cache" / "runtime" / "default",
    )
    config = cef_args.HelperLaunchConfig(
        runtime_id="runtime.demo",
        executable=tmp_path / runtime_identity.WINDOWS_RUNTIME_EXE_NAME,
        package_path=tmp_path / runtime_identity.WINDOWS_RUNTIME_DIR_NAME,
        helper_paths=helper_paths,
        browser_state_paths=browser_paths,
        host_process_id=123,
        resource_cache_dir=tmp_path / "resources",
        host_watchdog_handle=456,
        process_token="process.token",
        helper_protocol=CURRENT_WEB_PROTOCOL,
        upstream_handle=789,
        upstream_slot_count=128,
        upstream_payload_capacity=65536,
        upstream_epoch=123456,
    )

    command = cef_args.helper_command(config)
    env = cef_args.helper_environment(config, base={})

    command_text = "\n".join(command)
    assert "--nexus-web-ui-runtime-id=runtime.demo" in command
    assert "--nexus-web-ui-frame-rate=" not in command_text
    assert "--nexus-web-ui-frame-file=" not in command_text
    assert "--nexus-web-ui-message-file=" not in command_text
    assert "--nexus-web-ui-bridge-file=" not in command_text
    assert "--nexus-web-ui-upstream-handle=789" in command
    assert "--nexus-web-ui-upstream-slot-count=128" in command
    assert "--nexus-web-ui-upstream-payload-capacity=65536" in command
    assert "--nexus-web-ui-upstream-epoch=123456" in command
    assert f"--nexus-web-ui-resource-cache-dir={tmp_path / 'resources'}" in command
    assert "--nexus-web-ui-transparent" not in command
    assert "--nexus-web-ui-url=" not in command_text
    assert "--nexus-web-ui-surface-id=" not in command_text
    legacy_runtime_arg = "--" + "nexus" + "-runtime-id"
    legacy_frame_arg = "--" + "nexus" + "-frame-file"
    assert legacy_runtime_arg not in command_text
    assert legacy_frame_arg not in command_text
    assert env[runtime_identity.RUNTIME_ID_ENV_NAME] == "runtime.demo"
    # The frame handoff path is never published through an inherited/pollutable
    # environment variable or launch command; formal surfaces use create_surface.
    assert "NEXUS_WEB_UI_FRAME_FILE" not in env
    legacy_runtime_env = "NEXUSUI" + "_" + "WEB" + "SURFACE" + "_RUNTIME_ID"
    legacy_frame_env = "NEXUS" + "_" + "ROUTE_A" + "_" + "FRAME_FILE"
    assert legacy_runtime_env not in env
    assert legacy_frame_env not in env
