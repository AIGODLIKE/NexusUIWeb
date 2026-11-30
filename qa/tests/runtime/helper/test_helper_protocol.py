from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import cast

import pytest

from nexus_web.build_scripts.generators.embedded_sources import webui_interaction_source
from nexus_web.build_scripts.generators.helper_protocols import (
    generated_macos_protocol_cmake_text,
    generated_protocol_header_text,
    helper_protocol_outputs_are_current,
)
from nexus_web.cef.args import HelperFrameChannel, HelperSurfaceLaunch
from nexus_web.cef.protocol import (
    HelperControlCommandKind,
    HelperPointerCommand,
    format_ack_line,
    format_browser_command,
    format_close_surface_command,
    format_create_surface_command,
    format_ime_command,
    format_pointer_command,
    format_resize_surface_command,
    format_status_command,
    format_surface_frame_rate_command,
    format_surface_geometry_command,
    global_target,
    parse_ack_line,
)
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime.input import keyboard as web_keyboard_module
from nexus_web.runtime.input.ime.commands import WebIMEInputKind

_MACOS_RUNTIME_SOURCE = Path("nexus_web/cef/helper_src/macos/runtime")
_CONTROL_PROTOCOL_SOURCE = Path("nexus_web/cef/helper_src/common/contract/control_protocol.cc")
_CONTROL_PROTOCOL_HEADER = Path("nexus_web/cef/helper_src/common/contract/control_protocol.h")


def _base64_text(value: str) -> str:
    return base64.b64encode(value.encode("utf-8")).decode("ascii")


def _macos_runtime_sources(*relative_paths: str) -> str:
    return "\n".join(
        (_MACOS_RUNTIME_SOURCE / relative_path).read_text(encoding="utf-8") for relative_path in relative_paths
    )


def _local_document_source() -> str:
    return Path("nexus_web/cef/helper_src/common/surface/local_document_resource.cc").read_text(encoding="utf-8")


def _local_document_csp(source: str) -> str:
    matches = re.findall(
        r'constexpr const char\* kLocalDocument(?:Isolation|Network)ContentSecurityPolicy =\n((?:\s+".*"\s*)+);',
        source,
    )
    assert len(matches) == 2
    return "".join("".join(re.findall(r'"([^"]*)"', match)) for match in matches)


def _csp_directive(policy: str, name: str) -> str:
    prefix = f"{name} "
    for item in policy.split(";"):
        directive = item.strip()
        if directive.startswith(prefix):
            return directive[len(prefix) :]
    raise AssertionError(f"missing CSP directive: {name}")


def test_helper_control_surface_lifecycle_commands_use_v2_wire_format() -> None:
    create_line = format_create_surface_command(
        sequence=7,
        surface=HelperSurfaceLaunch(
            surface_id="surface.main",
            url="https://example.test/app.html",
            width=640,
            height=480,
            scale_factor=2.0,
            transparent=True,
            cef_target_fps=120,
            frame_channel=HelperFrameChannel(
                transport="macos_xpc",
                channel_id="runtime.demo.session.slot1",
                auth_token="token.main",
                broker_service="io.nexuswebui.framebroker.v1",
            ),
        ),
        frame_auth_token="token.main",
        frame_file="",
        browser_state_key="runtime/default",
    )
    resize_line = format_resize_surface_command(
        sequence=8,
        surface_id="surface.main",
        width=800,
        height=600,
        scale_factor=1.5,
    )
    geometry_line = format_surface_geometry_command(
        sequence=9,
        surface_id="surface.main",
        geometry_sequence=3,
        screen_left_px=-120,
        screen_top_px=40,
        screen_right_px=680,
        screen_bottom_px=640,
        view_width_dip=800,
        view_height_dip=600,
        scale_factor=1.5,
    )
    close_line = format_close_surface_command(sequence=10, surface_id="surface.main")

    assert create_line.strip().split() == [
        "v2",
        "7",
        "-",
        "create_surface",
        "surface.main",
        _base64_text("https://example.test/app.html"),
        "macos_xpc",
        "runtime.demo.session.slot1",
        "token.main",
        "io.nexuswebui.framebroker.v1",
        "-",
        "640",
        "480",
        "2",
        "runtime/default",
        "120",
        "1",
        # Optional trailing field: no local resource root for a remote page.
        "-",
        "-",  # No prepared preload identity for this control-only fixture.
    ]
    assert resize_line == "v2 8 surface.main resize_surface 800 600 1.5\n"
    assert geometry_line == "v2 9 surface.main surface_geometry 3 -120 40 680 640 800 600 1.5\n"
    assert (
        format_surface_frame_rate_command(
            sequence=10,
            surface_id="surface.main",
            cef_target_fps=60,
        )
        == "v2 10 surface.main surface_frame_rate 60\n"
    )
    assert close_line == "v2 10 surface.main close_surface\n"


def test_helper_pointer_command_preserves_wire_defaults() -> None:
    command = HelperPointerCommand(
        sequence=11,
        surface_id="surface.main",
        kind="move",
        x=4,
        y=5,
    )

    assert command.delta_x == 0
    assert command.delta_y == 0
    assert command.button == 0
    assert command.buttons == 0
    assert command.modifiers == 0
    assert command.click_count == 1
    assert format_pointer_command(command) == "v2 11 surface.main move 4 5 0 0 0 0 0 1\n"


def test_helper_pointer_parser_requires_complete_parameters_and_valid_button_state() -> None:
    source = _CONTROL_PROTOCOL_SOURCE.read_text(encoding="utf-8")
    parser = source.split("bool ParsePointerCommand", maxsplit=1)[1].split("\n}\n", maxsplit=1)[0]
    assert "command->has_pointer_position = true;" in parser
    assert "if (!(stream >> command->x >> command->y >> command->delta_x >>" in parser
    assert "command->modifiers >> command->click_count))" in parser
    assert "return !command->surface_id.empty() && command->has_pointer_position &&" in parser
    assert "HasValidPointerTarget(*command) &&" in parser
    assert "HasValidPointerButtonState(*command);" in parser


def test_helper_frame_rate_command_rejects_non_integer_values() -> None:
    with pytest.raises(ValueError, match="integer between 30 and 144"):
        format_surface_frame_rate_command(
            sequence=1,
            surface_id="surface.main",
            cef_target_fps=cast(int, 60.0),
        )


def test_cache_bypassing_reload_has_its_own_helper_wire_command() -> None:
    assert (
        format_browser_command(
            sequence=11,
            surface_id="surface.main",
            kind=HelperControlCommandKind.BROWSER_RELOAD_IGNORE_CACHE,
        )
        == "v2 11 surface.main browser_reload_ignore_cache\n"
    )

    protocol = _CONTROL_PROTOCOL_SOURCE.read_text(encoding="utf-8")
    macos_dispatch = Path("nexus_web/cef/helper_src/macos/surface/input_dispatcher.cc").read_text(encoding="utf-8")
    macos_control = _macos_runtime_sources("helper_runtime_control.cc")
    windows_dispatch = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_control.cc").read_text(
        encoding="utf-8"
    )
    windows_events = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_events.cc").read_text(
        encoding="utf-8"
    )

    assert '"browser_reload_ignore_cache"' in protocol
    assert "bool IsBrowserControlKind(ControlKind kind)" in protocol
    assert "IsParameterlessBrowserControlKind(kind)" in protocol
    assert "else if (IsBrowserControlKind(command.kind))" in macos_dispatch
    assert "browser->ReloadIgnoreCache();" in macos_dispatch
    assert "browser->ReloadIgnoreCache();" in windows_dispatch
    assert "ControlKind::kBrowserReloadIgnoreCache" in macos_control
    assert "ControlKind::kBrowserReloadIgnoreCache" in windows_events


def test_helper_create_surface_cpp_parsers_keep_python_wire_order() -> None:
    source = _CONTROL_PROTOCOL_SOURCE.read_text(encoding="utf-8")
    create_stream = (
        source.split("bool ParseCreateSurface", maxsplit=1)[1]
        .split("if (!(stream >>", maxsplit=1)[1]
        .split(")) {", maxsplit=1)[0]
    )
    fields = (
        "command->surface_id",
        "encoded_url",
        "command->frame_channel.transport",
        "command->frame_channel.channel_id",
        "auth_token",
        "broker_service",
        "encoded_frame_file",
        "command->width",
        "command->height",
        "command->scale_factor",
        "command->browser_state_key",
        "command->cef_target_fps",
    )
    positions = tuple(create_stream.index(field) for field in fields)
    assert positions == tuple(sorted(positions))

    assert '"surface_geometry"' in source
    assert '"surface_frame_rate"' in source
    assert '{"resize",' not in source
    geometry_stream = source.split("bool ParseSurfaceGeometry", maxsplit=1)[1].split(")) {", maxsplit=1)[0]
    geometry_fields = (
        "command->geometry_sequence",
        "command->screen_left_px",
        "command->screen_top_px",
        "command->screen_right_px",
        "command->screen_bottom_px",
        "command->view_width_dip",
        "command->view_height_dip",
        "command->scale_factor",
    )
    positions = tuple(geometry_stream.index(field) for field in geometry_fields)
    assert positions == tuple(sorted(positions))


def test_helper_pointer_modifiers_have_single_common_implementation() -> None:
    common_input = Path("nexus_web/cef/helper_src/common/surface/cef_input.cc").read_text(encoding="utf-8")
    macos_input = Path("nexus_web/cef/helper_src/macos/surface/input_dispatcher.cc").read_text(encoding="utf-8")
    windows_input = Path("nexus_web/cef/helper_src/windows/runtime/src/surface/input_dispatcher.cc").read_text(
        encoding="utf-8"
    )

    assert common_input.count("int CefEventModifiersForCommand") == 1
    assert "kPointerDown ||\n      command.kind ==" in common_input
    assert "kPointerUp ||\n      command.kind ==" in common_input
    assert "kPointerClick) {\n    buttons |= command.button;" in common_input
    assert "int CefEventModifiersForCommand" not in macos_input
    assert "int CefEventModifiersForCommand" not in windows_input


def test_helper_pointer_clicks_do_not_inject_pressed_mouse_move() -> None:
    macos_input = Path("nexus_web/cef/helper_src/macos/surface/input_dispatcher.cc").read_text(encoding="utf-8")
    windows_control = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_control.cc").read_text(
        encoding="utf-8"
    )

    assert ("command.kind == ControlKind::kPointerDown) {\n      CefMouseEvent hover = event;") in macos_input
    assert ("command.kind == ControlKind::kPointerClick) {\n      CefMouseEvent hover = event;") in macos_input
    assert "host->SendMouseMoveEvent(hover, false);" in macos_input
    assert (
        "hover.modifiers &= ~(EVENTFLAG_LEFT_MOUSE_BUTTON |\n"
        "                           EVENTFLAG_MIDDLE_MOUSE_BUTTON |\n"
        "                           EVENTFLAG_RIGHT_MOUSE_BUTTON);"
    ) in macos_input
    assert (
        "host->SendMouseMoveEvent(event, false);\n"
        "      host->SendMouseClickEvent(event, CefMouseButtonForCommand(command), false,"
    ) not in macos_input
    assert (
        "case ControlKind::kPointerDown:\n"
        "      host->SetFocus(true);\n"
        "      host->SendMouseClickEvent(event, MouseButton(command.button), false,"
    ) in windows_control
    assert (
        "case ControlKind::kPointerClick:\n"
        "      host->SetFocus(true);\n"
        "      host->SendMouseClickEvent(event, MouseButton(command.button), false,"
    ) in windows_control


def test_local_document_csp_opens_network_egress_without_reopening_inline_scripts() -> None:
    policy = _local_document_csp(_local_document_source())

    assert _csp_directive(policy, "default-src") == "'none'"
    # Network egress is deliberately open (http:/https:, plus ws:/wss: on
    # connect-src): local plugin pages talk to loopback companion services
    # such as http://127.0.0.1:<port>. 'unsafe-inline'/'unsafe-eval' remain
    # red lines for scripts.
    assert _csp_directive(policy, "script-src") == "file: http: https: 'wasm-unsafe-eval'"
    assert "'unsafe-inline'" not in _csp_directive(policy, "script-src")
    assert "'unsafe-eval'" not in _csp_directive(policy, "script-src")
    assert _csp_directive(policy, "style-src") == "file: http: https: 'unsafe-inline'"
    # blob: lets a page load/fetch its own in-memory object URLs
    # (URL.createObjectURL) -- an in-process handle, not network egress --
    # which standard image/canvas libraries rely on.
    assert _csp_directive(policy, "img-src") == "file: data: blob: nexus-web: http: https:"
    assert _csp_directive(policy, "font-src") == "file: data: blob: nexus-web: http: https:"
    assert _csp_directive(policy, "media-src") == "file: data: blob: nexus-web: http: https:"
    assert _csp_directive(policy, "connect-src") == "file: data: blob: nexus-web: http: https: ws: wss:"
    assert _csp_directive(policy, "frame-src") == "'none'"
    assert _csp_directive(policy, "object-src") == "'none'"
    assert _csp_directive(policy, "base-uri") == "'none'"
    assert _csp_directive(policy, "form-action") == "'none'"
    # worker-src allows background threads from a bundled local script or an
    # in-memory blob (was 'none'); workers inherit this document policy.
    assert _csp_directive(policy, "worker-src") == "file: blob:"
    assert "http:" in policy
    assert "https:" in policy


def test_capability_and_virtual_localhost_factories_are_registered_per_browser_state_context() -> None:
    mac_app = Path("nexus_web/cef/helper_src/macos/probe_app.cc").read_text(encoding="utf-8")
    win_app = Path("nexus_web/cef/helper_src/windows/runtime/src/app/cef_app.cc").read_text(encoding="utf-8")
    mac_store = Path("nexus_web/cef/helper_src/macos/runtime/browser_state_store.cc").read_text(encoding="utf-8")
    win_store = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/browser_state_store.cc").read_text(
        encoding="utf-8"
    )
    common_browser_store = Path("nexus_web/cef/helper_src/common/runtime/browser_state_store.cc").read_text(
        encoding="utf-8"
    )
    common_store = Path("nexus_web/cef/helper_src/common/runtime/resource_store.cc").read_text(encoding="utf-8")
    common_scheme = Path("nexus_web/cef/helper_src/common/runtime/resource_scheme.cc").read_text(encoding="utf-8")
    common_constants = Path("nexus_web/cef/helper_src/common/runtime/resource_scheme_constants.h").read_text(
        encoding="utf-8"
    )
    mac_fs = Path("nexus_web/cef/helper_src/macos/runtime/resource_scheme_fs.cc").read_text(encoding="utf-8")
    common_budget = Path("nexus_web/cef/helper_src/common/runtime/resource_budget.cc").read_text(encoding="utf-8")
    common_manifest = Path("nexus_web/cef/helper_src/common/runtime/resource_manifest.cc").read_text(encoding="utf-8")
    common_manifest_header = Path("nexus_web/cef/helper_src/common/runtime/resource_manifest.h").read_text(
        encoding="utf-8"
    )
    win_fs = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/resource_scheme_fs.cc").read_text(
        encoding="utf-8"
    )

    for app_source in (mac_app, win_app):
        assert "OnRegisterCustomSchemes" in app_source
        assert "RegisterNexusWebResourceScheme(registrar)" in app_source
    assert "CreateResourceContextHandler" in common_browser_store
    assert "OnRequestContextInitialized" in common_scheme
    assert common_scheme.count("RegisterSchemeHandlerFactory(") == 1
    assert "RegisterSchemeHandlerFactory(kSchemeName, CefString(), this)" in common_scheme
    assert "HmacSha256Hex(kBrowserStatePathKey, browser_state_key)" in win_store
    assert "kBrowserStateDigestHexLength = 32" in win_store
    assert '"bs-" + profile_digest.substr(0, kBrowserStateDigestHexLength)' in win_store
    assert 'parts.insert(parts.begin(), "browser_state")' not in win_store
    assert "nexus_web_resource_scheme::Sha256Hex(browser_state_key)" in mac_store
    assert "kBrowserStateDigestHexLength = 32" in mac_store
    assert '"bs-" + profile_digest.substr(0, kBrowserStateDigestHexLength)' in mac_store
    assert 'parts.insert(parts.begin(), "browser_state")' not in mac_store

    assert "CEF_SCHEME_OPTION_STANDARD" in common_scheme
    assert "CEF_SCHEME_OPTION_SECURE" in common_scheme
    assert "CEF_SCHEME_OPTION_CORS_ENABLED" in common_scheme
    assert "CEF_SCHEME_OPTION_FETCH_ENABLED" in common_scheme
    assert "CEF_SCHEME_OPTION_CSP_BYPASSING" not in common_scheme
    assert "CEF_SCHEME_OPTION_LOCAL" not in common_scheme
    assert "CEF_SCHEME_OPTION_DISPLAY_ISOLATED" not in common_scheme
    assert '{"Access-Control-Allow-Headers", "Content-Type"}' in common_scheme
    assert '"GET, OPTIONS"' in common_scheme
    assert '"POST, OPTIONS"' in common_scheme
    assert "Content-Type, Range" not in common_scheme
    assert "parsed.host == kUploadHost" in common_scheme
    assert "ParseResourceHost" in common_scheme
    assert "GetResourceRequestHandler" in common_scheme
    assert "!ParseLocalPageUrl(request->GetURL().ToString(), &origin, &path)" in common_scheme
    assert "CreateLocalPageRequestHandler" in common_scheme
    assert 'method == "OPTIONS"' in common_scheme
    assert 'method != "POST"' in common_scheme
    assert "body_.clear()" in common_scheme
    assert 'method != "GET"' in common_scheme
    assert common_scheme.index('method == "OPTIONS"') < common_scheme.index("ParseResourceUrl(request->GetURL()")
    assert "RT_IMAGE" in common_scheme
    assert "RT_SCRIPT" not in common_scheme
    assert "RT_WORKER" not in common_scheme
    assert "read_stream_.Cancel()" in common_scheme
    stream = Path("nexus_web/cef/helper_src/common/runtime/resource_read_stream.cc").read_text(encoding="utf-8")
    assert "ReleaseReadBudgetReservation(length_, delivered_)" in stream
    assert "ReadSinglePostBytes" in common_scheme
    assert "ParseUploadManifest" in common_scheme
    assert "upload_replay" in common_scheme
    assert 'Reject("token_digest_failed")' in common_scheme
    assert "const bool data_deleted" in common_scheme
    assert "store_->DeleteData(manifest.data_file_name)" in common_scheme
    assert '"upload_finalize_cleanup_failed"' in common_scheme
    assert "std::ifstream" not in common_scheme

    assert 'inline constexpr char kSchemeName[] = "nexus-web"' in common_constants
    assert 'inline constexpr char kResourceHost[] = "resource"' in common_constants
    assert 'inline constexpr char kUploadHost[] = "upload"' in common_constants
    assert "inline constexpr int kShortDigestLength = 12" in common_constants
    assert "inline constexpr std::int64_t kMaxUploadBytes = 64LL * 1024LL * 1024LL" in common_constants

    assert "CefString(&parts.fragment)" in common_manifest
    assert "ParseUploadManifest" in common_manifest
    assert "ReadSinglePostBytes" in common_manifest
    assert "std::isfinite(value)" in common_manifest
    assert "std::trunc(value) != value" in common_manifest
    assert "kMaxManifestBytes = 64 * 1024" in common_manifest_header
    assert "ReadFileToStringLimited" not in common_manifest
    assert "ReadFile(" not in common_manifest
    assert "SetFilePointerEx" not in common_manifest

    assert "kMaxInFlightReads = 4" in common_budget
    assert "kMaxInFlightBytes = 512LL * 1024LL * 1024LL" in common_budget
    assert "kRollingDeliveryWindowSeconds = 60.0" in common_budget
    assert "kMaxDeliveredBytesPerWindow = 1024LL * 1024LL * 1024LL" in " ".join(common_budget.split())
    assert "ResourceReadBudgetTracker" in common_budget
    assert "g_read_budget_tracker" in common_budget
    assert "g_upload_budget_tracker" in common_budget
    assert "static ResourceReadBudgetTracker tracker" not in common_budget
    assert "TryAcquireReadBudget" in stream
    assert "CommitReadBudgetDelivered" in stream
    assert "ReleaseReadBudgetReservation" in stream
    assert "TryAcquireUploadBudget" in common_scheme
    assert "ReleaseUploadBudgetReservation" in common_scheme
    assert "ReadBudgetTracker()" not in common_scheme
    assert "UploadBudgetTracker()" not in common_scheme
    assert "ResourceReadBudgetTracker" not in common_scheme
    assert "g_read_budget_tracker" not in common_scheme
    assert "read_concurrency_exceeded" in common_budget
    assert "read_bytes_exceeded" in common_budget
    assert "delivery_window_exceeded" in common_budget

    assert "OpenExistingFileWithinRoot" in mac_fs
    assert "ReadFileChunk" in mac_fs
    assert "errno == EINTR" in mac_fs
    assert "ReadFileToStringLimited" in mac_fs
    assert "CreateResourceStore" in mac_fs
    assert "PosixResourceFileSystem" in mac_fs
    assert "O_NOFOLLOW" in mac_fs
    assert "F_GETPATH" in mac_fs
    assert "renameatx_np" in mac_fs
    assert "RENAME_EXCL" in mac_fs
    assert "::open(" not in common_scheme
    assert "::read(" not in common_scheme
    assert "::unlink(" not in common_scheme
    assert "::fsync(" not in common_scheme

    assert "OpenExistingFileWithinRoot" in win_fs
    assert "ReadFileToStringLimited" in win_fs
    assert "CreateResourceStore" in win_fs
    assert "WindowsResourceFileSystem" in win_fs
    assert "FILE_FLAG_OPEN_REPARSE_POINT" in win_fs
    assert "HandleFinalPathIsWithinRoot" in win_fs
    assert "MoveFileExW" in win_fs
    assert "MOVEFILE_WRITE_THROUGH" in win_fs
    assert "MOVEFILE_REPLACE_EXISTING" not in win_fs
    assert "SetFileInformationByHandle" in win_fs
    assert "DeleteFileW(" not in win_fs
    assert "CreateFileW(" not in common_scheme
    assert "DeleteFileW(" not in common_scheme
    assert "FlushFileBuffers(" not in common_scheme
    assert "MoveFileExW" not in common_scheme
    assert "GetFullPathNameW(path.c_str()" not in win_fs
    assert 'kManifestDirectory[] = "manifests"' in common_store
    assert 'kDataDirectory[] = "data"' in common_store
    assert 'kTempDirectory[] = "tmp"' in common_store
    assert 'kManifestSuffix[] = ".json"' in common_store
    assert 'data_file_name + "." + token_short_digest + ".tmp"' in common_store
    mac_runtime_source = _macos_runtime_sources(
        "helper_runtime.cc",
        "resource_reject_throttle.cc",
    )
    windows_runtime_source = "\n".join(
        Path(path).read_text(encoding="utf-8")
        for path in (
            "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime.cc",
            "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_events.cc",
            "nexus_web/cef/helper_src/windows/runtime/src/runtime/resource_reject_throttle.cc",
        )
    )
    resource_identity_source = Path("nexus_web/cef/helper_src/common/runtime/resource_identity_registry.cc").read_text(
        encoding="utf-8"
    )
    assert "FlushResourceRejectOnUI" in mac_runtime_source
    assert "ResourceRejectThrottle::FlushOnUI" in windows_runtime_source
    for runtime_source in (mac_runtime_source, windows_runtime_source):
        assert "CefPostDelayedTask(" in runtime_source
        assert "CEF_REQUIRE_UI_THREAD();" in runtime_source
    assert "IsSameFrameworkLocalDocument(frame_url, found.frame_url)" in resource_identity_source
    assert "ResourceIdentityRegistry::ResolveBrowser" in resource_identity_source
    assert "!browser || !frame || !frame->IsMain()" in resource_identity_source
    assert "if (!IsFrameworkLocalUrl(frame_url))" in resource_identity_source
    assert "identities_.find(browser->GetIdentifier())" in resource_identity_source
    assert "found.session_id.empty()" in resource_identity_source
    assert "found.document_id.empty()" in resource_identity_source
    assert "identity->frame_url = frame_url" in resource_identity_source
    reject_policy = Path("nexus_web/cef/helper_src/common/runtime/resource_reject_policy.cc").read_text(
        encoding="utf-8"
    )
    assert "flush_scheduled_" in reject_policy
    assert "ClearSurface" in mac_runtime_source
    assert "ClearResourceRejectState" not in mac_runtime_source
    assert "CefRefPtr<HelperRuntime>" not in (_MACOS_RUNTIME_SOURCE / "resource_reject_throttle.cc").read_text(
        encoding="utf-8"
    )
    assert "CefRefPtr<HelperRuntime>" not in Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/resource_reject_throttle.cc"
    ).read_text(encoding="utf-8")
    assert "ClearSurface" in windows_runtime_source


def test_local_document_csp_covers_common_html_entry_extensions() -> None:
    source = _local_document_source()
    normalized = " ".join(source.split())

    assert 'extension.empty() || extension == "html" || extension == "htm" || extension == "xhtml"' in normalized
    assert 'path.find_last_of("/\\\\")' in source
    assert "if (path.empty())" in source
    assert "separator + 1 >= path.size()" in source
    assert "if (!path_resolver(request->GetURL().ToString(), path))" in source


def test_local_document_platform_path_adapters_preserve_native_path_rules() -> None:
    macos_source = Path("nexus_web/cef/helper_src/macos/surface/surface_resource_handler.cc").read_text(
        encoding="utf-8"
    )
    windows_source = Path("nexus_web/cef/helper_src/windows/runtime/src/surface/cef_surface_client.cc").read_text(
        encoding="utf-8"
    )

    for source in (macos_source, windows_source):
        assert "CefParseURL(url, parts)" in source
        assert 'CefString(&parts.scheme).ToString() != "file"' in source
        assert "CefURIDecode(" in source
        assert "UU_URL_SPECIAL_CHARS_EXCEPT_PATH_SEPARATORS" in source
    assert 'if (!host.empty() && host != "localhost")' in windows_source
    assert 'resolved_path = "//" + host + path' in windows_source
    assert "path[0] == '/'" in windows_source
    assert "path[2] == ':'" in windows_source
    assert "path.erase(0, 1)" in windows_source


def test_local_network_permission_policy_is_wired_on_both_platforms() -> None:
    common_policy = Path("nexus_web/cef/helper_src/common/surface/framework_permission_policy.cc").read_text(
        encoding="utf-8"
    )
    macos_header = Path("nexus_web/cef/helper_src/macos/surface/cef_surface_client.h").read_text(encoding="utf-8")
    macos_source = Path("nexus_web/cef/helper_src/macos/surface/cef_surface_client.cc").read_text(encoding="utf-8")
    windows_header = Path("nexus_web/cef/helper_src/windows/runtime/src/surface/cef_surface_client.h").read_text(
        encoding="utf-8"
    )
    windows_source = Path("nexus_web/cef/helper_src/windows/runtime/src/surface/cef_surface_client.cc").read_text(
        encoding="utf-8"
    )

    assert "requested_permissions != 0" in common_policy
    assert "(requested_permissions & ~allowed_network_permissions) == 0" in common_policy
    assert "IsFrameworkLocalOrigin(requesting_origin)" in common_policy
    for header, source in ((macos_header, macos_source), (windows_header, windows_source)):
        assert '#include "include/cef_permission_handler.h"' in header
        assert "GetPermissionHandler()" in header
        assert "OnShowPermissionPrompt(" in header
        assert "ShouldAcceptFrameworkLocalNetworkPermission(" in source
        assert "CEF_PERMISSION_RESULT_ACCEPT" in source
    assert "CEF_PERMISSION_TYPE_LOCAL_NETWORK |" in macos_source
    assert "CEF_PERMISSION_TYPE_LOOPBACK_NETWORK" in macos_source
    assert "CEF_PERMISSION_TYPE_LOCAL_NETWORK_ACCESS" not in macos_source
    assert "CEF_PERMISSION_TYPE_LOCAL_NETWORK |" in windows_source
    assert "CEF_PERMISSION_TYPE_LOOPBACK_NETWORK" in windows_source
    assert "CEF_PERMISSION_TYPE_LOCAL_NETWORK_ACCESS" not in windows_source


def test_keyboard_key_names_match_python_and_cpp_key_code_tables() -> None:
    """The common CEF input table contains the complete wire vocabulary.

    Platform adapters map the resulting ProtocolKey to NSEvent or scan-code
    values without repeating the protocol string table.
    """

    host_key_names = sorted(web_keyboard_module._NAMED_KEY_NAMES.values())
    assert len(host_key_names) >= 60, "expected the full navigation/digit/numpad/punctuation/function/modifier set"

    common_source = Path("nexus_web/cef/helper_src/common/surface/cef_input.cc").read_text(encoding="utf-8")
    table_rows = re.findall(r'^\s*\{"([^"]+)", ProtocolKey::(\w+),', common_source, re.MULTILINE)
    assert len(table_rows) == len(set(table_rows)), "common key table contains duplicate rows"
    assert sorted(name for name, _protocol_key in table_rows) == host_key_names

    macos_source = Path("nexus_web/cef/helper_src/macos/surface/key_code_table.cc").read_text(encoding="utf-8")
    for _name, protocol_key in table_rows:
        assert f"{{ProtocolKey::{protocol_key}," in macos_source, (
            f"macOS key adapter is missing ProtocolKey::{protocol_key}"
        )


def test_keyboard_printable_key_names_have_character_table_entries() -> None:
    """Every printable named key must carry characters on its key events.

    Chromium derives the DOM ``key`` of printable keys from the key event's
    character fields; a zero character makes the page see an unidentifiable
    key, so letter/digit/punctuation shortcuts silently never match (the
    incident behind this test: canvas hotkeys dead while typing still worked).
    Letters are computed by a generic length-1 rule on both sides and are
    deliberately not table rows.
    """

    printable_names = (
        "space",
        "enter",
        *(str(digit) for digit in range(10)),
        *(f"numpad_{digit}" for digit in range(10)),
        "numpad_enter",
        "numpad_period",
        "numpad_slash",
        "numpad_asterix",
        "numpad_minus",
        "numpad_plus",
        "comma",
        "period",
        "semi_colon",
        "quote",
        "accent_grave",
        "minus",
        "equal",
        "left_bracket",
        "right_bracket",
        "back_slash",
        "slash",
    )
    common_source = Path("nexus_web/cef/helper_src/common/surface/cef_input.cc").read_text(encoding="utf-8")
    table_lines = {
        match.group(1): match.group(0)
        for match in re.finditer(r'^\s*\{"([^"]+)", ProtocolKey::.*$', common_source, re.MULTILINE)
    }

    for key_name in printable_names:
        assert "u'" in table_lines[key_name], f"common character table is missing {key_name!r}"


def test_keyboard_macos_named_editing_keys_carry_nsevent_characters() -> None:
    """macOS named editing/navigation/function keys must carry characters.

    macOS OSR re-synthesizes an NSEvent from every injected key event, and a
    zero-character ``key_up`` comes back out of that synthesis as a second
    keydown (the incident behind this test: one Backspace press deleted two
    characters and arrow keys moved twice; the page never saw a keyup). Real
    NSEvents carry 0x7F / NSxxxFunctionKey characters for these keys, so the
    helper table must mirror them. Windows injects events without that
    synthesis step and deliberately keeps these rows characterless.
    """

    protocol_keys = (
        "kBackspace",
        "kTab",
        "kEscape",
        "kDelete",
        "kInsert",
        "kLeft",
        "kUp",
        "kRight",
        "kDown",
        "kHome",
        "kEnd",
        "kPageUp",
        "kPageDown",
        *(f"kF{index}" for index in range(1, 13)),
    )
    macos_source = Path("nexus_web/cef/helper_src/macos/surface/key_code_table.cc").read_text(encoding="utf-8")
    table_lines = {
        match.group(1): match.group(0)
        for match in re.finditer(r"^\s*\{ProtocolKey::(\w+),.*$", macos_source, re.MULTILINE)
    }
    for protocol_key in protocol_keys:
        assert "u'" in table_lines[protocol_key], f"macOS NSEvent characters are missing for {protocol_key}"


def test_keyboard_protocol_uses_key_down_and_key_up_not_the_retired_key_kind() -> None:
    assert HelperControlCommandKind.KEY_DOWN.value == "key_down"
    assert HelperControlCommandKind.KEY_UP.value == "key_up"
    assert not hasattr(HelperControlCommandKind, "KEY")

    protocol_source = _CONTROL_PROTOCOL_SOURCE.read_text(encoding="utf-8")
    protocol_header = _CONTROL_PROTOCOL_HEADER.read_text(encoding="utf-8")

    for source in (protocol_source, protocol_header):
        assert "kKeyDown" in source
        assert "kKeyUp" in source
        # The retired single "key" command must be fully gone, not just
        # shadowed: kKeyDown/kKeyUp share the "kKey" prefix, so this checks
        # for the exact retired identifier as a whole word.
        assert re.search(r"\bkKey\b", source) is None

    assert '"key_down"' in protocol_source
    assert '"key_up"' in protocol_source


def test_plain_text_char_events_and_ime_commits_stay_distinct() -> None:
    """Lock the input distinction that lets keydown preventDefault stop text."""

    macos_dispatch = Path("nexus_web/cef/helper_src/macos/surface/input_dispatcher.cc").read_text(encoding="utf-8")
    common_dispatch = Path("nexus_web/cef/helper_src/common/surface/cef_input.cc").read_text(encoding="utf-8")
    windows_control = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_control.cc").read_text(
        encoding="utf-8"
    )

    assert "CefInputDispatcher::SendPlainText" in common_dispatch
    assert "SendKeyboardEvent(host, KEYEVENT_CHAR" in common_dispatch
    assert "CefInputDispatcher::CommitImeText" in common_dispatch
    assert "host->ImeCommitText" in common_dispatch
    for method in (
        "DispatchKeyDown",
        "DispatchKeyUp",
        "SendPlainText",
        "CommitImeText",
        "SetImeComposition",
        "FinishImeComposition",
        "CancelImeComposition",
    ):
        body = common_dispatch.split(f"CefInputDispatcher::{method}(", 1)[1].split("\n}", 1)[0]
        assert "CEF_REQUIRE_UI_THREAD();" in body

    assert (
        "command.kind == ControlKind::kTextBase64) {\n    return g_input_dispatcher.SendPlainText(host, text);"
    ) in macos_dispatch
    assert (
        "command.kind == ControlKind::kImeCommitBase64) {\n    return g_input_dispatcher.CommitImeText(host, text);"
    ) in macos_dispatch
    assert (
        "command.kind == ControlKind::kTextBase64) {\n    return WindowsInputDispatcher().SendPlainText(host, text);"
    ) in windows_control
    assert (
        "command.kind == ControlKind::kImeCommitBase64) {\n"
        "    return WindowsInputDispatcher().CommitImeText(host, text);"
    ) in windows_control


def test_edit_commands_travel_with_keydown_instead_of_running_after_its_ack() -> None:
    source = Path("nexus_web/cef/helper_src/common/surface/cef_input.cc").read_text(encoding="utf-8")
    sender = source.split("bool SendKeyboardEvent(", 1)[1].split("\n}", 1)[0]
    assert 'params->SetString("type", "rawKeyDown")' in sender
    assert 'params->SetList("commands", commands)' in sender
    assert 'host->ExecuteDevToolsMethod(0, "Input.dispatchKeyEvent", params) > 0' in sender
    assert 'params->SetString("key",' in sender and 'params->SetString("code",' in sender
    assert 'params->SetInt("modifiers", 4 | ((modifiers & EVENTFLAG_SHIFT_DOWN) ? 8 : 0))' in sender
    matcher = source.split("const char* BrowserEditCommandForKey(", 1)[1].split("\n}", 1)[0]
    for key, command in (("A", "SelectAll"), ("C", "Copy"), ("V", "Paste"), ("X", "Cut"), ("Y", "Redo")):
        assert f"case '{key}': return \"{command}\";" in matcher
    assert 'case \'Z\': return (modifiers & EVENTFLAG_SHIFT_DOWN) ? "Redo" : "Undo";' in matcher
    assert "EVENTFLAG_CONTROL_DOWN | EVENTFLAG_ALT_DOWN" in matcher
    assert "windows_key_code != 'Z'" in matcher
    named_key = source.split("CefInputDispatcher::SendNamedKey(", 1)[1].split("\n}", 1)[0]
    assert "is_key_up ? nullptr :" in named_key
    assert "BrowserEditCommandForKey(resolved.windows_key_code, modifiers)" in named_key
    assert "characters.unmodified, edit_command)" in named_key
    for method, up in (("DispatchKeyDown", "false"), ("DispatchKeyUp", "true")):
        body = source.split(f"CefInputDispatcher::{method}(", 1)[1].split("\n}", 1)[0]
        assert f"return SendNamedKey(host, name, modifiers, {up});" in body
    assert "OnKeyEvent" not in source
    assert "edit_command_consumed_keys_" not in source
    assert "CefInputDispatcher::ForgetBrowser" not in source
    for command in ("SelectAll", "Copy", "Paste", "Cut", "Undo", "Redo"):
        assert f"->{command}(" not in source


def test_helper_ime_command_names_match_python_and_cpp_parsers() -> None:
    expected_wire_names = {
        WebIMEInputKind.COMMIT.value,
        WebIMEInputKind.SET_COMPOSITION.value,
        WebIMEInputKind.FINISH.value,
        WebIMEInputKind.CANCEL.value,
    }
    helper_wire_names = {
        HelperControlCommandKind.IME_COMMIT_BASE64.value,
        HelperControlCommandKind.IME_SET_BASE64.value,
        HelperControlCommandKind.IME_FINISH.value,
        HelperControlCommandKind.IME_CANCEL.value,
    }
    protocol_source = _CONTROL_PROTOCOL_SOURCE.read_text(encoding="utf-8")

    assert helper_wire_names == expected_wire_names
    assert (
        format_ime_command(
            sequence=12,
            surface_id="surface.main",
            kind=WebIMEInputKind.SET_COMPOSITION.value,
            payload=_base64_text("ni"),
            selection_from=1,
            selection_to=2,
        )
        == f"v2 12 surface.main ime_set64 {_base64_text('ni')} 1 2\n"
    )
    for wire_name in expected_wire_names:
        assert f'"{wire_name}"' in protocol_source


def test_windows_helper_self_generates_shared_frame_channel_and_rejects_control_path() -> None:
    source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_surface.cc").read_text(
        encoding="utf-8"
    )
    control_source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_control.cc").read_text(
        encoding="utf-8"
    )

    assert "FrameFileFromServiceName" not in source
    # The formal helper derives shared-memory object names from the channel id
    # and rejects host-provided frame paths or frame keys in the Windows control line.
    assert 'BuildFrameObjectName("Descriptor", slot_suffix, epoch)' in source
    assert 'BuildFrameObjectName("Event", slot_suffix, epoch)' not in source
    assert "CreateFileMappingW" in source
    assert "CreateEventW" not in source
    assert "invalid_windows_shared_memory_channel" in source
    assert "PathIsSafeWithinRoot(options_.result_dir" not in source
    assert "unsupported_frame_transport" in control_source
    assert "windows helper requires windows_shared_memory frame transport" in control_source
    assert "windows_frame_secret_or_path_in_control" in control_source
    assert "command.frame_channel.auth_token.empty()" in control_source
    assert "surface.frame_file" not in source
    assert "EnsureDirectoryTree(ParentDirectory(surface.frame_file));" not in source


def test_windows_helper_surface_geometry_updates_osr_screen_callbacks() -> None:
    callbacks_source = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_callbacks.cc"
    ).read_text(encoding="utf-8")
    surface_source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_surface.cc").read_text(
        encoding="utf-8"
    )
    control_source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_control.cc").read_text(
        encoding="utf-8"
    )

    assert "HelperRuntime::GetScreenPoint(" in callbacks_source
    assert "HelperRuntime::GetRootScreenRect(" in callbacks_source
    assert "std::floor" in callbacks_source
    assert "surface->view_width_dip" in callbacks_source
    assert "surface->view_height_dip" in callbacks_source
    assert "HelperRuntime::UpdateSurfaceGeometry" in surface_source
    assert "host->NotifyScreenInfoChanged();" in surface_source
    geometry_apply_source = surface_source.split("void HelperRuntime::ApplyPendingSurfaceGeometry", maxsplit=1)[
        1
    ].split("bool HelperRuntime::CloseSurface", maxsplit=1)[0]
    assert "const bool view_size_changed" in geometry_apply_source
    assert "surface.has_screen_geometry ? surface.view_width_dip : surface.width" in geometry_apply_source
    assert "surface.has_screen_geometry ? surface.view_height_dip : surface.height" in geometry_apply_source
    assert re.search(r"if \(view_size_changed\) \{\s+host->WasResized\(\);", geometry_apply_source)
    resize_source = surface_source.split("bool HelperRuntime::ResizeSurface", maxsplit=1)[1].split(
        "bool HelperRuntime::UpdateSurfaceGeometry", maxsplit=1
    )[0]
    assert resize_source.index("ApplyPendingSurfaceGeometry(*surface)") < resize_source.index("surface->width = width")
    assert "ControlKind::kSurfaceGeometry" in control_source


def test_helpers_use_generated_protocol_versions() -> None:
    windows_config = Path("nexus_web/cef/helper_src/windows/runtime/src/contract/helper_config.h").read_text(
        encoding="utf-8"
    )
    windows_status = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_surface.cc").read_text(
        encoding="utf-8"
    )
    macos_config = Path("nexus_web/cef/helper_src/macos/contract/helper_config.h").read_text(encoding="utf-8")
    macos_status = Path("nexus_web/cef/helper_src/macos/runtime/status_json.cc").read_text(encoding="utf-8")
    macos_cmake = Path("nexus_web/cef/helper_src/macos/CMakeLists.txt").read_text(encoding="utf-8")
    protocol_header = Path("nexus_web/cef/helper_src/common/contract/protocol_versions.h").read_text(encoding="utf-8")
    protocol_cmake = Path("nexus_web/cef/helper_src/macos/contract/protocol_versions.cmake").read_text(encoding="utf-8")

    assert helper_protocol_outputs_are_current()
    assert protocol_header == generated_protocol_header_text()
    assert protocol_cmake == generated_macos_protocol_cmake_text()
    assert "common/contract/protocol_versions.h" in windows_config
    assert "common/contract/protocol_versions.h" in macos_config
    assert "protocol_versions.cmake" in macos_cmake
    assert f"kNexusWebUIBinaryProtocol = {CURRENT_WEB_PROTOCOL};" in protocol_header
    assert '"binary_protocol":' not in windows_status
    assert ',"binary_protocol":' not in macos_status
    assert '\\"binary_protocol\\":" << nexus_web_helper::kNexusWebUIBinaryProtocol' in windows_status
    assert '\\"binary_protocol\\":" << nexus_web_helper::kNexusWebUIBinaryProtocol' in macos_status


def test_macos_helper_surface_geometry_updates_osr_screen_callbacks() -> None:
    handler_header = Path("nexus_web/cef/helper_src/macos/surface/surface_ui_handlers.h").read_text(encoding="utf-8")
    context_source = Path("nexus_web/cef/helper_src/macos/surface/surface_client_context.cc").read_text(
        encoding="utf-8"
    )

    assert "bool GetRootScreenRect(CefRefPtr<CefBrowser> browser," in handler_header
    assert "bool GetScreenPoint(CefRefPtr<CefBrowser> browser," in handler_header
    assert "bool SurfaceClientContext::GetRootScreenRect(" in context_source
    assert "bool SurfaceClientContext::GetScreenPoint(" in context_source
    assert "rect = CefRect(0, 0, std::max(1, width), std::max(1, height));" in context_source
    assert "screenX = FloorToInt(static_cast<double>(screen_left_px_) / scale) + viewX;" in context_source
    assert "screenY = FloorToInt(static_cast<double>(screen_top_px_) / scale) + viewY;" in context_source
    assert "screen_info.rect = view_rect;" in context_source

    geometry_apply_source = context_source.split("bool SurfaceClientContext::ApplyScreenGeometry", maxsplit=1)[1].split(
        "void SurfaceClientContext::RequestCloseForManager", maxsplit=1
    )[0]
    assert "const bool view_size_changed" in geometry_apply_source
    assert "has_screen_geometry_ ? view_width_dip_ : width_" in geometry_apply_source
    assert "has_screen_geometry_ ? view_height_dip_ : height_" in geometry_apply_source
    assert "if (view_size_changed) {\n      host->WasResized();" in geometry_apply_source


def test_macos_helper_composes_popup_frames_before_transport() -> None:
    cmake_source = Path("nexus_web/cef/helper_src/macos/CMakeLists.txt").read_text(encoding="utf-8")
    handler_header = Path("nexus_web/cef/helper_src/macos/surface/surface_ui_handlers.h").read_text(encoding="utf-8")
    handler_source = Path("nexus_web/cef/helper_src/macos/surface/surface_ui_handlers.cc").read_text(encoding="utf-8")
    context_source = Path("nexus_web/cef/helper_src/macos/surface/surface_client_context.cc").read_text(
        encoding="utf-8"
    )
    transport_source = Path("nexus_web/cef/helper_src/macos/surface/macos_frame_transport.cc").read_text(
        encoding="utf-8"
    )
    compositor_source = Path("nexus_web/cef/helper_src/macos/surface/macos_popup_compositor.mm").read_text(
        encoding="utf-8"
    )

    assert "surface/macos_popup_compositor.mm" in cmake_source
    assert '"-framework Metal"' in cmake_source
    assert "void OnPopupShow(CefRefPtr<CefBrowser> browser, bool show) override;" in handler_header
    assert "void SurfaceRenderHandler::OnPopupShow(" in handler_source
    assert "void SurfaceRenderHandler::OnPopupSize(" in handler_source
    assert "void SurfaceClientContext::OnPopupShow(" in context_source
    assert "void SurfaceClientContext::OnPopupSize(" in context_source
    assert "type == PET_POPUP ? MacOSPopupCompositor::Layer::kPopup" in context_source
    assert "popup_compositor_.OutputSurface()" in context_source
    assert "frame_transport_.SendAcceleratedFrame(surface, width, height" not in context_source
    assert context_source.count("popup_compositor_.OutputHeight(), paint_count_);") == 3
    assert "QueueLatestFrame(surface, width, height, paint_count);" in transport_source
    assert "kOutputRingDepth = 3" in compositor_source
    assert "if (!popup_requested)" in compositor_source
    assert "copyFromTexture:candidate_popup" in compositor_source
    assert "waitUntilCompleted" in compositor_source


def test_helpers_apply_latest_surface_geometry_without_resize_ack_storm() -> None:
    windows_surface_source = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_surface.cc"
    ).read_text(encoding="utf-8")
    windows_control_source = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_control.cc"
    ).read_text(encoding="utf-8")
    macos_runtime_source = Path("nexus_web/cef/helper_src/macos/runtime/helper_runtime.cc").read_text(encoding="utf-8")

    for source in (windows_surface_source, macos_runtime_source):
        assert "has_pending_screen_geometry" in source
        assert "pending_geometry_sequence" in source
        assert "command.geometry_sequence <= " in source
        assert "ApplyPendingSurfaceGeometry" in source
        assert "surface geometry updated" in source
    assert 'AppendControlAck(command.sequence, command.surface_id, "surface_geometry", "ok"' not in (
        windows_control_source
    )
    assert "host->NotifyScreenInfoChanged();" in windows_surface_source
    assert "ApplyScreenGeometry" in macos_runtime_source


def test_helpers_forward_renderer_text_focus_events() -> None:
    windows_app_source = Path("nexus_web/cef/helper_src/windows/runtime/src/app/cef_app.cc").read_text(encoding="utf-8")
    windows_webui_source = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_webui.cc"
    ).read_text(encoding="utf-8")
    macos_app_source = Path("nexus_web/cef/helper_src/macos/probe_app.cc").read_text(encoding="utf-8")
    macos_webui_source = Path("nexus_web/cef/helper_src/macos/surface/surface_client_context_webui.cc").read_text(
        encoding="utf-8"
    )
    renderer_source = Path("nexus_web/cef/helper_src/common/surface/webui_renderer_context.cc").read_text(
        encoding="utf-8"
    )

    for source in (windows_app_source, macos_app_source):
        assert "OnFocusedNodeChanged" in source
        assert "renderer_context_.OnFocusedNodeChanged" in source
    assert "kNexusWebTextFocusMessageName" in renderer_source
    assert "node->IsEditable()" in renderer_source
    for source in (windows_webui_source, macos_webui_source):
        assert "kNexusWebTextFocusMessageName" in source
        assert "TextFocusJson" in source
        assert '"text_focus"' in source


def test_renderer_context_tracks_cef_browser_instances_and_always_releases_v8_contexts() -> None:
    renderer_header = Path("nexus_web/cef/helper_src/common/surface/webui_renderer_context.h").read_text(
        encoding="utf-8"
    )
    renderer_source = Path("nexus_web/cef/helper_src/common/surface/webui_renderer_context.cc").read_text(
        encoding="utf-8"
    )
    upstream_header = Path("nexus_web/cef/helper_src/common/surface/webui_upstream.h").read_text(encoding="utf-8")
    upstream_source = Path("nexus_web/cef/helper_src/common/surface/webui_upstream.cc").read_text(encoding="utf-8")
    released_source = renderer_source.split("void WebUIRendererContext::OnContextReleased", maxsplit=1)[1].split(
        "void WebUIRendererContext::OnFocusedNodeChanged", maxsplit=1
    )[0]

    assert "struct BrowserRecord" in renderer_header
    assert renderer_header.count("CefRefPtr<CefBrowser> browser;") == 2
    assert "std::map<int, WebUIBrowserMetadata>" not in renderer_header
    assert "SameBrowser(record.browser, browser)" in renderer_source
    assert "upstreams_->ForgetBrowser(browser);" in renderer_source
    assert "CefRefPtr<CefBrowser> browser;" in upstream_header
    assert "browser_id" not in upstream_header + upstream_source
    assert "item->second.browser->IsSame(browser)" in upstream_source
    assert "const WebUIBrowserMetadata* metadata = BrowserMetadata(browser);" in released_source
    assert "if (metadata && !item->lifecycle_released)" in released_source
    assert released_source.index("context_records_.erase(item);") > released_source.index(
        "if (metadata && !item->lifecycle_released)"
    )
    assert "{kPostMessageFunctionName, kNativeSelectFunctionName}" in renderer_source
    assert "record.exports.emplace_back(name, function);" in renderer_source
    assert "current->IsSame(item->second) && !global->DeleteValue(item->first)" in renderer_source
    assert "*record.bindings_active = false;" in renderer_source
    assert "ReleaseResources(*item)" not in released_source
    assert "*item->bindings_active = false;" in released_source
    assert 'CefV8Value::CreateString("pagehide"), record.release_listener' in renderer_source
    assert "record.cleanup.clear();" in renderer_source
    assert "record.exports.clear();" in renderer_source


def test_macos_native_select_uses_process_message_not_title_bridge() -> None:
    event_protocol = Path("nexus_web/cef/helper_src/common/contract/event_payload.h").read_text(encoding="utf-8")
    macos_surface_source = Path("nexus_web/cef/helper_src/macos/surface/surface_client_context.cc").read_text(
        encoding="utf-8"
    )
    macos_webui_source = Path("nexus_web/cef/helper_src/macos/surface/surface_client_context_webui.cc").read_text(
        encoding="utf-8"
    )
    macos_native_select_source = Path(
        "nexus_web/cef/helper_src/macos/surface/surface_client_context_native_select.cc"
    ).read_text(encoding="utf-8")
    macos_windowless_view_source = Path("nexus_web/cef/helper_src/macos/runtime/windowless_parent_view.mm").read_text(
        encoding="utf-8"
    )
    interaction_script = webui_interaction_source()
    renderer_source = Path("nexus_web/cef/helper_src/common/surface/webui_renderer_context.cc").read_text(
        encoding="utf-8"
    )
    macos_app_header = Path("nexus_web/cef/helper_src/macos/probe_app.h").read_text(encoding="utf-8")

    assert "kNexusNativeSelectMenuMessageName" not in event_protocol
    assert "renderer_context_{true}" in macos_app_header
    assert "nexusWebUINativeSelect" in renderer_source
    assert "upstreams && upstreams->Post(context_token_" in renderer_source
    assert "HandleNativeSelectMenuRequest(message.encoded_payload)" in macos_webui_source
    assert "elementKey" in macos_native_select_source
    assert "CefRefPtr<SurfaceClientContext> self(this);" in macos_native_select_source
    assert "[self, token, sequence]" in macos_native_select_source
    assert "CFRunLoopPerformBlock" in macos_windowless_view_source
    assert "cancelTracking" in macos_windowless_view_source
    assert "nexusWebUINativeSelect(encode(payload))" in interaction_script
    assert "registerHostMessageHandler('@nexus.native_select',receiveNativeSelectResult)" in interaction_script
    assert "__nexusNativeSelectCommit" not in interaction_script
    assert "NEXUS_MAC_MENU" not in macos_surface_source
    assert "NEXUS_MAC_MENU" not in macos_webui_source
    assert "NEXUS_MAC_MENU" not in macos_native_select_source
    assert "NEXUS_MAC_MENU" not in interaction_script


def test_windows_helper_ime_rect_is_surface_local_and_insert_caret_anchored() -> None:
    callbacks_source = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_callbacks.cc"
    ).read_text(encoding="utf-8")
    control_source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_control.cc").read_text(
        encoding="utf-8"
    )
    header_source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime.h").read_text(
        encoding="utf-8"
    )
    common_input_source = Path("nexus_web/cef/helper_src/common/surface/cef_input.cc").read_text(encoding="utf-8")
    probe_source = Path("nexus_web/runtime/input/ime/probe.py").read_text(encoding="utf-8")

    assert "ime_composition_caret" in header_source
    assert "const int from = std::max(0, std::min(selection_from, length));" in common_input_source
    assert "const int to = std::max(0, std::min(selection_to, length));" in common_input_source
    assert "surface->ime_composition_caret = result.caret;" in control_source
    assert "ScreenDipRectForSurface(surface)" in callbacks_source
    assert "SurfaceLocalRectForImeBounds" not in callbacks_source
    assert "rect.x - view_rect.x" not in callbacks_source
    assert "ImeCaretRectForSurface" in callbacks_source
    assert "anchor.x + anchor.width" in callbacks_source
    assert "character_bounds.back()" not in callbacks_source
    assert '"ime_composition_rect,"' in callbacks_source
    assert '"ime_rect," + std::to_string(caret_x)' not in callbacks_source
    assert '"ime_probe_rect,"' in probe_source
    assert "surface->ime_rect_count += 1;" in callbacks_source
    assert "surface.ime_rect_count = 0;" in Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_surface.cc"
    ).read_text(encoding="utf-8")


def test_web_ime_probe_projects_text_control_caret_through_visual_scale() -> None:
    probe_source = Path("nexus_web/runtime/input/ime/probe.py").read_text(encoding="utf-8")

    assert 'mirror.style.left = "0px";' in probe_source
    assert 'mirror.style.top = "0px";' in probe_source
    assert "var mirrorBounds = mirror.getBoundingClientRect();" in probe_source
    assert "var unscaledWidth = unscaledElementWidth(element, bounds, style);" in probe_source
    assert "var unscaledHeight = unscaledElementHeight(element, bounds, style);" in probe_source
    assert "var scaleX = positiveNumber(bounds.width / unscaledWidth, 1);" in probe_source
    assert "var scaleY = positiveNumber(bounds.height / unscaledHeight, 1);" in probe_source
    assert "function caretLineHeight(style)" in probe_source
    assert (
        "var normalHeight = Number.isFinite(parsedFontSize) && parsedFontSize > 0 ? parsedFontSize * 1.2 : 16;"
        in probe_source
    )
    assert "return Math.min(parsedLineHeight, normalHeight);" in probe_source
    assert "var localX = markerBounds.left - mirrorBounds.left - Number(element.scrollLeft || 0);" in probe_source
    assert "var localY = markerBounds.top - mirrorBounds.top - Number(element.scrollTop || 0);" in probe_source
    assert "left: bounds.left + localX * scaleX," in probe_source
    assert "top: bounds.top + localY * scaleY," in probe_source
    assert "height: caretLineHeight(style) * scaleY," in probe_source
    assert "height: lineHeight(style) * scaleY," not in probe_source
    assert "measureText" not in probe_source
    assert "left: markerBounds.left - Number(element.scrollLeft || 0)" not in probe_source
    assert "top: markerBounds.top - Number(element.scrollTop || 0)" not in probe_source


def test_helper_control_ack_round_trips_global_and_surface_results() -> None:
    status_line = format_status_command(sequence=10)
    status_ack_line = format_ack_line(
        sequence=10,
        target=global_target(),
        kind=HelperControlCommandKind.STATUS,
        code="ok",
        message="ready",
    )
    resize_ack_line = format_ack_line(
        sequence=11,
        target="surface.main",
        kind=HelperControlCommandKind.RESIZE_SURFACE,
        code="failed",
        message="bad size",
    )

    status_ack = parse_ack_line(status_ack_line)
    resize_ack = parse_ack_line(resize_ack_line)

    assert status_line == "v2 10 - status\n"
    assert status_ack is not None
    assert status_ack.sequence == 10
    assert status_ack.kind == HelperControlCommandKind.STATUS
    assert status_ack.code == "ok"
    assert status_ack.ok
    assert status_ack.surface_id is None
    assert status_ack.message == "ready"
    assert resize_ack is not None
    assert resize_ack.sequence == 11
    assert resize_ack.kind == HelperControlCommandKind.RESIZE_SURFACE
    assert resize_ack.code == "failed"
    assert not resize_ack.ok
    assert resize_ack.surface_id == "surface.main"
    assert resize_ack.message == "bad size"


def test_helper_control_ack_round_trips_empty_message() -> None:
    empty_ack_line = format_ack_line(
        sequence=12,
        target=global_target(),
        kind=HelperControlCommandKind.STATUS,
        code="ok",
        message="",
    )

    empty_ack = parse_ack_line(empty_ack_line)

    assert empty_ack_line == "v2_ack 12 - status ok -"
    assert empty_ack is not None
    assert empty_ack.sequence == 12
    assert empty_ack.code == "ok"
    assert empty_ack.message == ""


def test_helper_control_rejects_invalid_tokens_and_ack_lines() -> None:
    with pytest.raises(ValueError, match="sequence must be positive"):
        format_close_surface_command(sequence=0, surface_id="surface.main")
    with pytest.raises(ValueError, match="surface_id must not be the global target"):
        format_close_surface_command(sequence=1, surface_id=global_target())
    with pytest.raises(ValueError, match="width must be positive"):
        format_resize_surface_command(sequence=1, surface_id="surface.main", width=0, height=1, scale_factor=1.0)
    with pytest.raises(ValueError, match="screen rect must be non-empty"):
        format_surface_geometry_command(
            sequence=1,
            surface_id="surface.main",
            geometry_sequence=1,
            screen_left_px=10,
            screen_top_px=10,
            screen_right_px=10,
            screen_bottom_px=20,
            view_width_dip=1,
            view_height_dip=1,
            scale_factor=1.0,
        )

    assert parse_ack_line("v1_ack 1 - status ok cmVhZHk=") is None
    assert parse_ack_line("v2_ack 0 - status ok cmVhZHk=") is None
    assert parse_ack_line("v2_ack 1 - status ok not-base64") is None
