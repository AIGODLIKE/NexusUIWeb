from __future__ import annotations

import base64
import json
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import cast

from pytest import MonkeyPatch
from typing_extensions import override

from nexus_web.cef import commands as cef_commands
from nexus_web.cef.args import HelperLaunchConfig, HelperSurfaceLaunch
from nexus_web.cef.page_data import PageDataMessage, PageDataTarget
from nexus_web.cef.protocol import HelperControlCommandKind
from nexus_web.contracts.availability import (
    WebHelperStatus,
)
from nexus_web.contracts.types import WebSurfaceScreenGeometry
from nexus_web.runtime.helper.control_dispatcher import HelperControlAckCompletion, HelperControlDispatcher
from nexus_web.runtime.helper.control_results import HelperControlResult
from nexus_web.runtime.helper.event_readback import HelperEventReadback
from nexus_web.runtime.helper.state import HelperProcessState
from nexus_web.runtime.helper.surface_controller import HelperSurfaceController
from nexus_web.runtime.helper.upstream_pending import UpstreamReceipt
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from qa.tests.runtime._runtime_fixtures import _helper_paths
from qa.tests.runtime.helper._helper_component_fixtures import (
    _ack_line,
    _geometry,
    _launch_config,
    _running_surface_controller,
    _StartedProcess,
    _surface,
    _surface_controller,
    close_helper_control_anchor,
)


def test_surface_controller_retains_binding_for_nonrunning_live_process(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(
        runtime_id="runtime.main",
        helper_paths=helper_paths,
        process=cast("subprocess.Popen[bytes]", _StartedProcess(1234)),
    )
    controller, control_anchor = _running_surface_controller(state, helper_paths, _surface("surface.two"))

    try:
        state.status = WebHelperStatus.START_FAILED
        result = controller.remove_surface("surface.two")
    finally:
        close_helper_control_anchor(control_anchor)

    assert result.status == WebHelperStatus.START_FAILED
    assert controller.has_surface("surface.two")
    assert controller.pending_surface_ids() == ("surface.two",)


def test_surface_controller_forgets_binding_after_process_identity_changes(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(
        runtime_id="runtime.main",
        helper_paths=helper_paths,
        process=cast("subprocess.Popen[bytes]", _StartedProcess(1234)),
    )
    controller, control_anchor = _running_surface_controller(state, helper_paths, _surface("surface.two"))

    try:
        state.process = cast("subprocess.Popen[bytes]", _StartedProcess(5678))
        controller.remove_surface("surface.two")
    finally:
        close_helper_control_anchor(control_anchor)

    assert not controller.has_surface("surface.two")


def test_surface_controller_close_returns_immediately_and_retains_cleanup_responsibility(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(runtime_id="runtime.main", helper_paths=helper_paths)
    controller, close_anchor = _running_surface_controller(state, helper_paths, _surface("surface.two"))
    state.launch_config = _launch_config(helper_paths, requires_control_ack=True)

    try:
        closed = controller.remove_surface("surface.two")
    finally:
        close_helper_control_anchor(close_anchor)

    assert closed.status == WebHelperStatus.RUNNING
    assert closed.message == "Nexus UI Web helper close_surface requested."
    assert controller.has_surface("surface.two")
    assert controller.pending_surface_ids() == ("surface.two",)


def test_surface_controller_reaps_async_surface_not_found_close_ack(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(runtime_id="runtime.main", helper_paths=helper_paths)
    controller, close_anchor = _running_surface_controller(state, helper_paths, _surface("surface.two"))

    try:
        controller.remove_surface("surface.two")
    finally:
        close_helper_control_anchor(close_anchor)
    ticket = next(iter(controller._control._ack_pump._pending.values()))
    helper_paths.control_ack_log_path.write_text(
        helper_paths.control_ack_log_path.read_text(encoding="utf-8")
        + _ack_line(
            sequence=ticket.sequence,
            target="surface.two",
            kind=HelperControlCommandKind.CLOSE_SURFACE,
            code="failed",
            message="surface not found",
        )
        + "\n",
        encoding="utf-8",
    )

    controller._control.pump_acks(
        helper_paths=helper_paths,
        launch_config=state.launch_config,
    )
    controller.reap_close_completions()

    assert not controller.has_surface("surface.two")


def test_surface_controller_rejects_frame_rate_update_for_missing_surface() -> None:
    state = HelperProcessState(runtime_id="runtime.main", status=WebHelperStatus.RUNNING)
    controller = _surface_controller(state)

    result = controller.update_surface_frame_rate("surface.missing", 120)

    assert result.status == WebHelperStatus.START_FAILED
    assert result.message == "Nexus UI Web helper has no active surface target."
    assert state.status == WebHelperStatus.RUNNING


def test_surface_controller_rejects_resize_and_geometry_for_missing_surface() -> None:
    state = HelperProcessState(runtime_id="runtime.main", status=WebHelperStatus.RUNNING)
    controller = _surface_controller(state)

    surface = _surface("surface.missing")
    resized = controller.resize_surface(surface.surface_id, surface)
    requested = controller.request_visible_resize(surface)
    geometry = controller.update_surface_geometry(
        "surface.missing",
        WebSurfaceScreenGeometry(
            geometry_sequence=1,
            screen_left_px=0,
            screen_top_px=0,
            screen_right_px=64,
            screen_bottom_px=64,
            view_width_dip=64,
            view_height_dip=64,
            scale_factor=1.0,
        ),
    )

    assert resized.status == WebHelperStatus.START_FAILED
    assert requested.status == WebHelperStatus.START_FAILED
    assert geometry.status == WebHelperStatus.START_FAILED
    assert state.status == WebHelperStatus.RUNNING


def test_surface_controller_rejects_browser_state_change_without_poisoning_helper(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(runtime_id="runtime.main", helper_paths=helper_paths)
    controller, control_anchor = _running_surface_controller(state, helper_paths, _surface("surface.main"))

    try:
        result = controller.add_surface(
            surface=_surface("surface.main"),
            browser_state_key="browser/changed",
        )
    finally:
        close_helper_control_anchor(control_anchor)

    assert result.status == WebHelperStatus.START_FAILED
    assert result.message == "Nexus UI Web helper browser_state_key cannot change for a running surface."
    assert state.status == WebHelperStatus.RUNNING
    assert controller.has_surface("surface.main")


def test_surface_controller_reports_changed_launch_create_ack_failure(tmp_path: Path) -> None:
    class _CreateResultControl(HelperControlDispatcher):
        __slots__ = ("results",)

        def __init__(self) -> None:
            self.results = [
                HelperControlResult(
                    ok=True,
                    message="created",
                    sequence=1,
                    kind=HelperControlCommandKind.CREATE_SURFACE,
                    target="surface.main",
                ),
                HelperControlResult(
                    ok=False,
                    message="create rejected",
                    sequence=2,
                    kind=HelperControlCommandKind.CREATE_SURFACE,
                    target="surface.main",
                    failure_code="ack_failed",
                ),
            ]

        @override
        def create_surface(
            self,
            *,
            runtime_id: str,
            config: HelperLaunchConfig,
            surface: HelperSurfaceLaunch,
            browser_state_key: str,
            preload_fingerprint: str = "",
        ) -> HelperControlResult:
            del runtime_id, config, surface, browser_state_key
            return self.results.pop(0)

    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(
        runtime_id="runtime.main",
        helper_paths=helper_paths,
        launch_config=_launch_config(helper_paths),
        status=WebHelperStatus.RUNNING,
    )
    controller = HelperSurfaceController(
        state=state,
        control=_CreateResultControl(),
        readback=HelperEventReadback(),
        describe=state.info,
    )
    original = _surface("surface.main")
    changed = replace(original, url="https://changed.example.test/")

    assert (
        controller.add_surface(surface=original, browser_state_key="runtime/default").status == WebHelperStatus.RUNNING
    )
    failed = controller.add_surface(surface=changed, browser_state_key="runtime/default")

    assert failed.status == WebHelperStatus.START_FAILED
    assert failed.message == "Surface source and policy cannot change."
    assert state.status == WebHelperStatus.RUNNING
    assert (
        controller.add_surface(
            surface=original,
            browser_state_key="runtime/default",
        ).status
        == WebHelperStatus.RUNNING
    )


def test_surface_controller_propagates_initial_geometry_failure(tmp_path: Path) -> None:
    class _GeometryFailControl(HelperControlDispatcher):
        def __init__(self) -> None:
            self.close_calls = 0

        @override
        def take_create_completion(self, surface_id: str) -> HelperControlAckCompletion | None:
            return HelperControlAckCompletion(True, "created")

        @override
        def forget_create(self, surface_id: str) -> None:
            pass

        @override
        def create_surface(
            self,
            *,
            runtime_id: str,
            config: HelperLaunchConfig,
            surface: HelperSurfaceLaunch,
            browser_state_key: str,
            preload_fingerprint: str = "",
        ) -> HelperControlResult:
            del runtime_id, config, browser_state_key
            return HelperControlResult(
                ok=True,
                message="created",
                sequence=1,
                kind=HelperControlCommandKind.CREATE_SURFACE,
                target=surface.surface_id,
            )

        @override
        def update_surface_geometry(
            self,
            *,
            runtime_id: str,
            config: HelperLaunchConfig,
            surface_id: str,
            geometry: WebSurfaceScreenGeometry,
            browser_state_key: str | None,
        ) -> HelperControlResult:
            del runtime_id, config, geometry, browser_state_key
            return HelperControlResult(
                ok=False,
                message="geometry rejected",
                sequence=2,
                kind=HelperControlCommandKind.SURFACE_GEOMETRY,
                target=surface_id,
                failure_code="ack_failed",
            )

        @override
        def close_surface(
            self,
            *,
            runtime_id: str,
            config: HelperLaunchConfig,
            surface_id: str,
            browser_state_key: str | None,
        ) -> HelperControlResult:
            del runtime_id, config, browser_state_key
            self.close_calls += 1
            return HelperControlResult(
                ok=True,
                message="closed",
                sequence=3,
                kind=HelperControlCommandKind.CLOSE_SURFACE,
                target=surface_id,
            )

    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(
        runtime_id="runtime.main",
        helper_paths=helper_paths,
        launch_config=_launch_config(helper_paths),
        status=WebHelperStatus.RUNNING,
    )
    controller = HelperSurfaceController(
        state=state,
        control=_GeometryFailControl(),
        readback=HelperEventReadback(),
        describe=state.info,
    )

    result = controller.add_surface(
        surface=replace(_surface("surface.main"), screen_geometry=_geometry()),
        browser_state_key="runtime/default",
    )

    assert result.status == WebHelperStatus.RUNNING
    controller.advance_creates()
    controller.advance_creates()
    completion = controller.surface_creation_result("surface.main")
    assert completion is not None and not completion.ok
    assert completion.message == "geometry rejected"
    controller.remove_surface("surface.main")
    assert state.status == WebHelperStatus.RUNNING
    assert controller.has_surface("surface.main")
    assert controller.pending_surface_ids() == ("surface.main",)


def test_surface_controller_reports_browser_command_write_failure(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(runtime_id="runtime.main", helper_paths=helper_paths)
    controller, control_anchor = _running_surface_controller(state, helper_paths, _surface("surface.reload"))
    close_helper_control_anchor(control_anchor)

    def fail_write(*_args: object, **_kwargs: object) -> None:
        raise BrokenPipeError("test control writer disconnected")

    monkeypatch.setattr(cef_commands, "write_helper_control_line", fail_write)

    result = controller.browser_command(
        "surface.reload",
        HelperControlCommandKind.BROWSER_RELOAD_IGNORE_CACHE,
    )

    assert result.status == WebHelperStatus.START_FAILED
    assert "failed" in result.message.lower()


def test_surface_controller_preserves_running_helper_after_reload_ack_rejection(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(runtime_id="runtime.main", helper_paths=helper_paths)
    controller, control_anchor = _running_surface_controller(state, helper_paths, _surface("surface.reload"))
    helper_paths.control_ack_log_path.write_text(
        _ack_line(
            sequence=2,
            target="surface.reload",
            kind=HelperControlCommandKind.BROWSER_RELOAD_IGNORE_CACHE,
            code="failed",
            message="reload rejected",
        )
        + "\n",
        encoding="utf-8",
    )

    try:
        result = controller.browser_command(
            "surface.reload",
            HelperControlCommandKind.BROWSER_RELOAD_IGNORE_CACHE,
        )
    finally:
        close_helper_control_anchor(control_anchor)

    assert result.status == WebHelperStatus.START_FAILED
    assert state.status == WebHelperStatus.RUNNING
    assert state.message.endswith("reload rejected")


def test_page_fault_ownership_includes_process_epoch_and_creation_sequence(tmp_path: Path) -> None:
    from nexus_web.runtime.helper.lifecycle import HelperLifecycle
    from nexus_web.runtime.helper.page_faults import PageFault

    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(runtime_id="runtime.main", helper_paths=helper_paths)
    controller, control_anchor = _running_surface_controller(state, helper_paths, _surface("surface.two"))
    try:
        assert state.launch_config is not None
        binding = controller._bindings["surface.two"]
        assert binding.create_sequence > 0
        fault = PageFault(
            state.launch_config.upstream_epoch, 1, "surface.two", "document", "failed", binding.create_sequence, 1
        )
        lifecycle = HelperLifecycle(runtime_id=state.runtime_id)
        lifecycle._state = state
        lifecycle._surfaces = controller
        assert lifecycle.owns_page_fault(fault)
        assert not lifecycle.owns_page_fault(replace(fault, epoch=fault.epoch + 1))
        assert not lifecycle.owns_page_fault(replace(fault, surface_sequence=fault.surface_sequence + 1))
        assert not lifecycle.owns_page_fault(replace(fault, surface_id="unbound"))
    finally:
        close_helper_control_anchor(control_anchor)


def test_live_reset_settles_pending_upstream_and_preserves_unknown_downlink(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    def reset(self: HelperControlDispatcher, *, config: HelperLaunchConfig) -> HelperControlResult:
        return HelperControlResult(True, "reset", 2, HelperControlCommandKind.RESET_SURFACES, "-")

    helper_paths = _helper_paths(tmp_path)
    state = HelperProcessState(runtime_id="runtime.main", helper_paths=helper_paths)
    controller, anchor = _running_surface_controller(state, helper_paths, _surface("surface.main"))
    monkeypatch.setattr(HelperControlDispatcher, "reset_surfaces", reset)
    readback = controller._readback
    target = PageDataTarget("doc", "ctx", 123, 1)
    identity = base64.b64encode(
        json.dumps({"trusted": True, "documentId": "doc", "contextToken": "ctx", "pageGeneration": 1}).encode()
    ).decode()
    try:
        assert controller.page_delivery.admit_context(
            WebUIHelperEvent(1, "context_created", identity, "surface.main", 123), 1
        )
        assert (
            controller.page_delivery.enqueue("surface.main", target, 1, (PageDataMessage("host", "e30="),))
            == "accepted"
        )
        controller.page_delivery.pump(lambda surface, to, creation, messages, end, deadline: "accepted")
        readback._pending.settle_native(9)
        readback._pending.append(WebUIHelperEvent(10, "ordered", "e30=", "surface.main", 123, "ctx"), size=4)
        assert controller.reset_surfaces().status == WebHelperStatus.RUNNING
        assert not controller.has_surface("surface.main")
        receipts: list[UpstreamReceipt] = []

        def submit(batch: tuple[UpstreamReceipt, ...]) -> bool:
            receipts.extend(batch)
            return True

        assert readback._pending.flush(submit)
        assert set(receipts) == {UpstreamReceipt(9, 2), UpstreamReceipt(10, 0)}
        assert controller.page_delivery._charged() == 1
        assert (
            controller.page_delivery.enqueue("surface.main", target, 1, (PageDataMessage("host", "e30="),)) == "stale"
        )
        controller.clear_bindings()
        assert controller.page_delivery._charged() == 0
        assert not readback.feedback_pending()
    finally:
        close_helper_control_anchor(anchor)
