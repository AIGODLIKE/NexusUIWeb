from __future__ import annotations

import io
from pathlib import Path

from nexus_web.cef import launcher
from qa.tests.runtime.helper._helper_component_fixtures import (
    _MACOS_HELPER_SOURCE,
    _macos_helper_sources,
)


def test_macos_helper_request_quit_snapshots_surface_ids_before_closing() -> None:
    source = Path("nexus_web/cef/helper_src/macos/runtime/helper_runtime.cc").read_text(encoding="utf-8")
    request_quit_source = source.split("void HelperRuntime::RequestQuit", maxsplit=1)[1].split(
        "void HelperRuntime::ScheduleControlTick",
        maxsplit=1,
    )[0]

    # Closing a surface mutates surfaces_, so RequestQuit must snapshot the ids
    # first and drive the close loop from that snapshot, re-finding each entry --
    # never iterating surfaces_ directly while closing.
    assert "std::vector<std::string> surface_ids;" in request_quit_source
    assert "surface_ids.push_back(item.first);" in request_quit_source
    assert "for (const std::string& surface_id : surface_ids)" in request_quit_source
    assert "surfaces_.find(surface_id)" in request_quit_source


def test_helper_webui_latest_messages_are_coalesced_before_upstream_write() -> None:
    common_source = Path("nexus_web/cef/helper_src/common/runtime/webui_event_queue.cc").read_text(encoding="utf-8")
    common_header = Path("nexus_web/cef/helper_src/common/runtime/webui_event_queue.h").read_text(encoding="utf-8")
    event_contract = Path("nexus_web/cef/helper_src/common/contract/event_payload.h").read_text(encoding="utf-8")
    mac_outbox_source = (_MACOS_HELPER_SOURCE / "runtime/webui_event_outbox.cc").read_text(encoding="utf-8")
    mac_source = _macos_helper_sources("runtime/helper_runtime.cc", "runtime/webui_event_outbox.cc")
    mac_header = _macos_helper_sources("runtime/helper_runtime.h", "runtime/webui_event_outbox.h")
    windows_outbox_source = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/webui_event_outbox.cc"
    ).read_text(encoding="utf-8")
    windows_source = "\n".join(
        Path(path).read_text(encoding="utf-8")
        for path in (
            "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime.cc",
            "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_events.cc",
            "nexus_web/cef/helper_src/windows/runtime/src/runtime/webui_event_outbox.cc",
        )
    )
    windows_header = "\n".join(
        Path(path).read_text(encoding="utf-8")
        for path in (
            "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime.h",
            "nexus_web/cef/helper_src/windows/runtime/src/runtime/webui_event_outbox.h",
        )
    )

    assert "LatestPageMessageKey" in common_source
    assert "kInteractionTransformUpdateEventKind" not in event_contract
    assert 'kind != "latest"' in common_source
    assert "DecodeBase64String(encoded_payload)" not in common_source
    assert "QueueCoalescedWebUIEvent(surface_id, kind, encoded_payload" in common_source
    assert "pending_webui_latest_[key]" in common_source
    assert "pending_webui_latest_.erase(pending)" in common_source
    assert "RecordCoalescedLossy()" in common_source
    assert "AppendWebUIEventDirect(event)" in common_source
    assert "backpressure" in common_header
    assert "pending_webui_latest_" in common_header
    assert "TransformUpdateCoalesceDelayMs" not in common_source

    for source, header in ((mac_source, mac_header), (windows_source, windows_header)):
        assert "SchedulePendingWebUIEventFlush();" in source
        assert "kPendingWebUIEventFlushDelayMs = 4" in source
        assert "CefRefPtr<HelperRuntime>(this)" in source
        assert "queue_.HasPending()" in source
        assert "WebUIEventQueue queue_" in header
    assert "void WebUIEventOutbox::FlushPendingWebUIEvents()" in mac_source
    assert "void WebUIEventOutbox::Flush()" in windows_source
    assert "kTransformUpdateWriteFloorMs" not in common_source
    assert "last_webui_transform_write_ms_" not in common_source
    assert "last_webui_transform_write_ms_" not in common_header
    assert "CefRefPtr<HelperRuntime>" not in mac_outbox_source
    assert "CefRefPtr<HelperRuntime>" not in windows_outbox_source


def test_helper_webui_uses_browser_state_as_the_only_navigation_state_event() -> None:
    common_source = Path("nexus_web/cef/helper_src/common/runtime/webui_event_queue.cc").read_text(encoding="utf-8")
    mac_source = _macos_helper_sources("surface/surface_client_context.cc")
    windows_source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_callbacks.cc").read_text(
        encoding="utf-8"
    )
    pump_source = Path("nexus_web/runtime/session/webui/event_pump.py").read_text(encoding="utf-8")

    assert 'kind == "load_end"' not in common_source
    assert 'AppendWebUIEvent("load_end"' not in mac_source
    assert 'AppendWebUIEvent(surface->surface_id, "load_end"' not in windows_source
    assert 'event.kind == "load_end"' not in pump_source
    assert "AppendBrowserStateEvent();" in mac_source
    assert "AppendBrowserStateEvent(surface);" in windows_source
    on_load_end = windows_source.split("void HelperRuntime::OnLoadEnd(", 1)[1].split(
        "void HelperRuntime::OnLoadingStateChange(", 1
    )[0]
    assert "AppendBrowserStateEvent(surface);" not in on_load_end


def test_windows_helper_scopes_timer_resolution_to_input_and_owned_demands() -> None:
    outbox = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/webui_event_outbox.cc").read_text(
        encoding="utf-8"
    )
    timer = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/interactive_timer_resolution.cc").read_text(
        encoding="utf-8"
    )
    timer_header = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/interactive_timer_resolution.h"
    ).read_text(encoding="utf-8")
    pointer = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/pointer_sampler.cc").read_text(
        encoding="utf-8"
    )
    source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_events.cc").read_text(
        encoding="utf-8"
    )
    runtime = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime.cc").read_text(encoding="utf-8")
    transform_update_source = outbox.split(
        "bool WebUIEventOutbox::AppendWebUIEvent",
        maxsplit=1,
    )[1].split("bool WebUIEventOutbox::AppendBridgeEvent", maxsplit=1)[0]
    finish_source = source.split("void HelperRuntime::Finish", maxsplit=1)[1]
    destructor_source = runtime.split("HelperRuntime::~HelperRuntime()", maxsplit=1)[1].split(
        "CefRefPtr<CefLifeSpanHandler>",
        maxsplit=1,
    )[0]
    arm_pointer_source = pointer.split("bool PointerSampler::ArmForCurrentRate", maxsplit=1)[1].split(
        "void PointerSampler::FlushReleaseMove",
        maxsplit=1,
    )[0]
    run_pointer_sampler_source = pointer.split("void PointerSampler::Run", maxsplit=1)[1].split(
        "bool PointerSampler::DispatchMove",
        maxsplit=1,
    )[0]

    assert "#include <mmsystem.h>" in timer
    assert "kInteractiveTimerResolutionMs = 1" in timer
    assert "std::llround(1000000.0 / (normalized_rate * 2.0))" in pointer
    assert "host->SetFocus(true);" not in pointer
    assert "recovery_delay_ms_" not in pointer
    assert "(buttons & PhysicallyPressedPointerButtons()) != 0" in pointer
    assert "PhysicalButtonsStillPressed(buttons_)" in run_pointer_sampler_source
    assert "StopForPhysicalRelease();" in run_pointer_sampler_source
    assert "FlushReleaseMove(command.x, command.y, command.modifiers);" in pointer
    assert "release_flush_browser_ = nullptr;" in pointer
    assert "SamplePositionStatus::kSkipTick" in run_pointer_sampler_source
    assert "SamplePositionStatus::kStop" in run_pointer_sampler_source
    assert "timer_resolution_" not in transform_update_source
    assert "timer_resolution_.RenewPointer(surface_id_);" in arm_pointer_source
    assert "timer_resolution_.RenewPointer(surface_id_);" in run_pointer_sampler_source
    assert arm_pointer_source.index("RenewPointer(surface_id_)") < arm_pointer_source.index("arm_tick_timer_(")
    assert "GetAsyncKeyState(VK_LBUTTON)" in timer
    assert "demands_.WantsPrecision(now)" in timer
    assert "demands_.ForgetOwner(surface)" in timer
    assert "timeBeginPeriod(kInteractiveTimerResolutionMs)" in timer
    assert "timeEndPeriod(kInteractiveTimerResolutionMs)" in timer
    assert "interactive_timer_resolution_.Stop();" in finish_source
    assert "interactive_timer_resolution_.Stop();" in destructor_source
    assert "StopPointerSampler();" in finish_source
    assert "StopPointerSampler();" in destructor_source
    assert "generation != generation_" in run_pointer_sampler_source
    control = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_control.cc").read_text(
        encoding="utf-8"
    )
    input_source = control.split("bool HelperRuntime::SendPointer(", 1)[1].split(
        "void HelperRuntime::StopPointerSampler()", 1
    )[0]
    assert "StopPointerSampler();" not in input_source
    assert "pointer_sampler_.StopSurface(command.surface_id);" in input_source
    assert "bool active_" in timer_header
    assert "bool release_scheduled_" in timer_header


def test_windows_helper_opts_out_of_power_throttling_and_uses_high_res_pointer_sync() -> None:
    cmake = Path("nexus_web/cef/helper_src/windows/runtime/CMakeLists.txt").read_text(encoding="utf-8")
    entry = Path("nexus_web/cef/helper_src/windows/runtime/src/nexus_web_ui_runtime_windows.cpp").read_text(
        encoding="utf-8"
    )
    power = Path("nexus_web/cef/helper_src/windows/runtime/src/win/power_throttling.cc").read_text(encoding="utf-8")
    cef_app = Path("nexus_web/cef/helper_src/windows/runtime/src/app/cef_app.cc").read_text(encoding="utf-8")
    high_res = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/high_res_tick_timer.cc").read_text(
        encoding="utf-8"
    )
    control = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_control.cc").read_text(
        encoding="utf-8"
    )
    runtime = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime.cc").read_text(encoding="utf-8")
    hmac = Path("nexus_web/cef/helper_src/windows/runtime/src/win/hmac.cc").read_text(encoding="utf-8")
    surface = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_surface.cc").read_text(
        encoding="utf-8"
    )

    assert "src/runtime/high_res_tick_timer.cc" in cmake
    assert "src/win/power_throttling.cc" in cmake
    assert entry.index("DisableProcessPowerThrottling();") < entry.index("is_cef_subprocess")
    assert "PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION" in power
    assert "PROCESS_POWER_THROTTLING_EXECUTION_SPEED" in power
    assert "SetProcessInformation(GetCurrentProcess(), ProcessPowerThrottling," in power
    assert power.count("DisablePowerThrottlingFlag(") >= 3

    for flag in (
        "OnBeforeCommandLineProcessing",
        "disable-renderer-backgrounding",
        "disable-background-timer-throttling",
        "disable-backgrounding-occluded-windows",
        "UseEcoQoSForBackgroundProcess",
        "disable-features",
    ):
        assert flag in cef_app

    assert "CREATE_WAITABLE_TIMER_HIGH_RESOLUTION" in high_res
    assert "CreateWaitableTimerExW(" in high_res
    assert "CreateWaitableTimerW(" in high_res
    assert "SetWaitableTimerEx(" in high_res
    assert "tick_in_flight_.exchange(true" in high_res
    assert "CancelWaitableTimer(" in high_res
    shutdown_body = high_res.split("bool HighResTickTimer::Shutdown()", maxsplit=1)[1].split(
        "bool HighResTickTimer::IsStarted()", maxsplit=1
    )[0]
    assert shutdown_body.index("WaitForSingleObject(thread_to_join, INFINITE)") < shutdown_body.index(
        "timer_handle_.Reset()"
    )

    stop_sampler = control.split("void HelperRuntime::StopPointerSampler()", maxsplit=1)[1].split(
        "bool HelperRuntime::ArmPointerTimer(", maxsplit=1
    )[0]
    assert stop_sampler.index("pointer_timer_.Shutdown()") < stop_sampler.index(
        "self_ref.swap(pointer_timer_self_ref_)"
    )
    assert "pointer_sampler_.DeferMove(command, surface->has_screen_geometry)" in control
    assert "pointer_sampler_.FlushBeforeCommand(command);" in control
    assert "ApplyPendingSurfaceGeometry(*surface);" in control
    assert "if (PointerButtonsPressed(command.buttons))" in control
    assert "FlushPendingPointerMove(&pending_move);" in runtime
    assert "static const BCRYPT_ALG_HANDLE kAlgorithm = OpenSharedHmacSha256Algorithm();" in hmac
    assert "static ScopedBcryptAlgorithm" not in hmac
    assert "static nexus_web_helper::ScopedBcryptAlgorithm" not in hmac
    assert "if (geometry_changed)" in surface


def test_macos_helper_ime_rect_uses_composition_caret_source() -> None:
    source = Path("nexus_web/cef/helper_src/macos/surface/surface_client_context.cc").read_text(encoding="utf-8")
    header = Path("nexus_web/cef/helper_src/macos/surface/surface_client_context.h").read_text(encoding="utf-8")
    input_source = Path("nexus_web/cef/helper_src/macos/surface/input_dispatcher.cc").read_text(encoding="utf-8")
    common_input_source = Path("nexus_web/cef/helper_src/common/surface/cef_input.cc").read_text(encoding="utf-8")
    ime_source = source.split("void SurfaceClientContext::OnImeCompositionRangeChanged", maxsplit=1)[1].split(
        "void SurfaceClientContext::OnAcceleratedPaint",
        maxsplit=1,
    )[0]
    control_source = source.split("bool SurfaceClientContext::HandleControlCommand", maxsplit=1)[1].split(
        "bool SurfaceClientContext::ApplyScreenGeometry",
        maxsplit=1,
    )[0]

    assert "int ime_composition_caret_ = 0;" in header
    assert "ImeCaretRectForBounds(ime_composition_caret_, character_bounds)" in ime_source
    assert "character_bounds.back()" not in ime_source
    assert '"ime_composition_rect,"' in ime_source
    assert '"ime_rect,"' not in ime_source
    assert "&ime_composition_caret_" in control_source
    assert "ControlKind::kImeSetBase64" in input_source
    assert "g_input_dispatcher.SetImeComposition" in input_source
    assert "*ime_composition_caret = result.caret;" in input_source
    assert "return {true, std::max(from, to)};" in common_input_source


def test_macos_helper_launch_does_not_create_initial_surface() -> None:
    config_source = Path("nexus_web/cef/helper_src/macos/app/command_line_config.cc").read_text(encoding="utf-8")
    config_header = Path("nexus_web/cef/helper_src/macos/app/command_line_config.h").read_text(encoding="utf-8")
    runtime_source = Path("nexus_web/cef/helper_src/macos/runtime/helper_runtime.cc").read_text(encoding="utf-8")
    start_source = runtime_source.split("void HelperRuntime::Start()", maxsplit=1)[1].split(
        "void HelperRuntime::OnSurfaceCreated",
        maxsplit=1,
    )[0]

    forbidden = (
        "initial_surface",
        "has_initial_surface",
        "BuildProbeUrl",
        "nexus-web-ui-url",
        "nexus-web-ui-surface-id",
        "nexus-web-ui-frame-transport",
        "nexus-web-ui-frame-channel-id",
        "nexus-web-ui-frame-auth-token",
        "nexus-web-ui-frame-broker-service",
        "nexus-web-ui-frame-file",
        "nexus-web-ui-width",
        "nexus-web-ui-height",
        "nexus-web-ui-device-scale-factor",
        "nexus-web-ui-transparent",
    )
    for token in forbidden:
        assert token not in config_source
        assert token not in config_header
    assert "ScheduleControlTick();" in start_source
    assert "CreateSurface(" not in start_source
    assert 'RequestQuit(0, "missing_control_channel");' in start_source


def test_windows_helper_launch_does_not_create_initial_surface() -> None:
    config_source = Path("nexus_web/cef/helper_src/windows/runtime/src/app/command_line_config.cc").read_text(
        encoding="utf-8"
    )
    config_header = Path("nexus_web/cef/helper_src/windows/runtime/src/contract/helper_config.h").read_text(
        encoding="utf-8"
    )
    runtime_source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime.cc").read_text(
        encoding="utf-8"
    )
    entry_source = Path("nexus_web/cef/helper_src/windows/runtime/src/nexus_web_ui_runtime_windows.cpp").read_text(
        encoding="utf-8"
    )
    start_source = runtime_source.split("void HelperRuntime::Start()", maxsplit=1)[1].split(
        "void HelperRuntime::OnTimeout",
        maxsplit=1,
    )[0]

    forbidden = (
        "nexus-web-ui-url",
        "nexus-web-ui-surface-id",
        "nexus-web-ui-frame-transport",
        "nexus-web-ui-frame-channel-id",
        "nexus-web-ui-frame-auth-token",
        "nexus-web-ui-frame-broker-service",
        "nexus-web-ui-frame-file",
        "nexus-web-ui-width",
        "nexus-web-ui-height",
        "nexus-web-ui-device-scale-factor",
        "nexus-web-ui-transparent",
        "target-frames",
    )
    for token in forbidden:
        assert token not in config_source
        assert token not in config_header
    assert "struct HelperProcessOptions" in config_header
    assert "ProbeOptions" not in config_header
    assert "StartControlPolling();" in start_source
    assert "CreateOrUpdateSurface(" not in start_source
    assert 'Finish("missing_control_channel", false);' in start_source
    assert "BuildDefaultDataUrl" not in runtime_source
    assert "missing_control_channel" in entry_source


def test_windows_helper_runtime_uses_control_pipe_reader() -> None:
    source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime.cc").read_text(encoding="utf-8")

    assert "control_reader_(options.control_handle)" in source
    assert "control_reader_.Start" in source
    assert "ControlPipeDrainResult result = control_reader_.DrainLines()" in source
    assert "options_.control_file" not in source


def test_windows_helper_applies_per_surface_frame_rate() -> None:
    config_header = Path("nexus_web/cef/helper_src/windows/runtime/src/contract/helper_config.h").read_text(
        encoding="utf-8"
    )
    parser_source = Path("nexus_web/cef/helper_src/windows/runtime/src/app/command_line_config.cc").read_text(
        encoding="utf-8"
    )
    surface_source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_surface.cc").read_text(
        encoding="utf-8"
    )
    frame_rate_source = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_frame_rate.cc"
    ).read_text(encoding="utf-8")

    assert "int frame_rate = 60;" not in config_header
    assert "std::strtol" in parser_source
    assert "std::atoi" not in parser_source
    assert "errno = 0;" in parser_source
    assert "errno == ERANGE" in parser_source
    assert "std::numeric_limits<int>::max()" in parser_source
    assert 'GetSwitchValue("nexus-web-ui-frame-rate")' not in parser_source
    assert "browser_settings.windowless_frame_rate = surface->cef_target_fps;" in surface_source
    assert "SetWindowlessFrameRate(cef_target_fps);" in frame_rate_source
    assert "browser_settings.windowless_frame_rate = 60;" not in surface_source
    assert "window_info.external_begin_frame_enabled = false;" in surface_source


def test_helpers_skip_reapplying_an_unchanged_surface_frame_rate() -> None:
    macos_source = Path("nexus_web/cef/helper_src/macos/runtime/helper_runtime_control.cc").read_text(encoding="utf-8")
    windows_source = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_frame_rate.cc"
    ).read_text(encoding="utf-8")

    assert "found->second.launch.cef_target_fps != command.cef_target_fps" in macos_source
    assert "surface->cef_target_fps == cef_target_fps" in windows_source


def test_windows_diagnostics_report_uses_surface_snapshot_not_process_options() -> None:
    report_header = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/diagnostics_report.h").read_text(
        encoding="utf-8"
    )
    report_source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/diagnostics_report.cc").read_text(
        encoding="utf-8"
    )
    events_source = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_events.cc").read_text(
        encoding="utf-8"
    )

    assert "ProbeOptions" not in report_header
    assert "std::wstring result_dir" in report_header
    assert "report.result_dir + L" in report_source
    assert "options.width" not in report_source
    assert "options.height" not in report_source
    assert "options.scale_factor" not in report_source
    assert '"last_query_resource_hr: "' in report_source
    assert '\\"last_query_resource_hr\\": \\"' in report_source
    assert "report.width = surface.width" in events_source
    assert "report.height = surface.height" in events_source
    assert "report.scale_factor = surface.scale_factor" in events_source


def test_helper_launch_diagnostics_redacts_sensitive_command_arguments() -> None:
    handle = io.BytesIO()

    launcher._write_launch_diagnostics(
        handle,
        command=(
            "/helper",
            "--nexus-web-ui-process-token=process.secret",
            "--nexus-web-ui-frame-auth-token=frame.secret",
            "--nexus-web-ui-frame-channel-id=channel.visible",
        ),
        working_dir="/runtime",
        environment={},
    )

    text = handle.getvalue().decode("utf-8")
    assert "process.secret" not in text
    assert "frame.secret" not in text
    assert "--nexus-web-ui-process-token=<redacted>" in text
    assert "--nexus-web-ui-frame-auth-token=<redacted>" in text
    assert "--nexus-web-ui-frame-channel-id=channel.visible" in text
