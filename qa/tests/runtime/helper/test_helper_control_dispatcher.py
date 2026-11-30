from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from pytest import MonkeyPatch
from typing_extensions import override

from nexus_web.cef.args import HelperLaunchConfig
from nexus_web.cef.commands import HelperCommandWriteResult
from nexus_web.cef.control import (
    reset_helper_control_fifo,
)
from nexus_web.cef.protocol import HelperControlAck, HelperControlCommandKind
from nexus_web.contracts.types import WebSurfaceScreenGeometry
from nexus_web.identity.paths import WebHelperDataPaths
from nexus_web.runtime.helper.control_ack_log import HelperControlAckLogCursor, compact_helper_control_ack_log
from nexus_web.runtime.helper.control_channel import HelperControlChannel
from nexus_web.runtime.helper.control_client import HelperControlClient
from nexus_web.runtime.helper.control_dispatcher import HelperControlDispatcher
from nexus_web.runtime.helper.lifecycle_policy import HelperLifecyclePolicy
from qa.tests.runtime._runtime_fixtures import _helper_paths
from qa.tests.runtime.helper._helper_component_fixtures import (
    _ack_line,
    _control_dispatcher,
    _geometry,
    _launch_config,
    close_helper_control_anchor,
    open_helper_control_anchor,
)


def test_control_dispatcher_surface_geometry_reports_format_write_failed(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)

    result = _control_dispatcher().update_surface_geometry(
        runtime_id="runtime.main",
        config=_launch_config(helper_paths),
        surface_id="surface.main",
        geometry=WebSurfaceScreenGeometry(
            geometry_sequence=1,
            screen_left_px=10,
            screen_top_px=10,
            screen_right_px=10,
            screen_bottom_px=20,
            view_width_dip=64,
            view_height_dip=64,
            scale_factor=1.0,
        ),
        browser_state_key="runtime/default",
    )

    assert not result.ok
    assert result.failure_code == "write_failed"
    assert result.message.startswith("Nexus UI Web helper surface_geometry request failed:")


def test_control_dispatcher_surface_geometry_uses_control_sequence_for_payload(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    captured: list[tuple[int, int]] = []

    def request_surface_geometry(
        _config: HelperLaunchConfig,
        *,
        sequence: int,
        surface_id: str,
        geometry: WebSurfaceScreenGeometry,
    ) -> HelperCommandWriteResult:
        del surface_id
        captured.append((sequence, geometry.geometry_sequence))
        return HelperCommandWriteResult(ok=True, message="surface geometry requested")

    monkeypatch.setattr(
        "nexus_web.runtime.helper.control_dispatcher.request_helper_surface_geometry",
        request_surface_geometry,
    )
    dispatcher = _control_dispatcher()

    first = dispatcher.update_surface_geometry(
        runtime_id="runtime.main",
        config=_launch_config(_helper_paths(tmp_path)),
        surface_id="surface.main",
        geometry=_geometry(),
        browser_state_key="runtime/default",
    )
    second = dispatcher.update_surface_geometry(
        runtime_id="runtime.main",
        config=_launch_config(_helper_paths(tmp_path)),
        surface_id="surface.main",
        geometry=_geometry(),
        browser_state_key="runtime/default",
    )

    assert first.ok
    assert second.ok
    assert captured == [(first.sequence, first.sequence), (second.sequence, second.sequence)]


def test_helpers_ack_only_lifecycle_and_cache_bypassing_reload_commands() -> None:
    mac_control_source = Path("nexus_web/cef/helper_src/macos/runtime/helper_runtime_control.cc").read_text(
        encoding="utf-8"
    )
    windows_events_source = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_events.cc"
    ).read_text(encoding="utf-8")
    windows_control_source = Path(
        "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_control.cc"
    ).read_text(encoding="utf-8")

    mac_ack_filter = mac_control_source.split("bool ShouldWriteControlAck", maxsplit=1)[1].split(
        "}  // namespace",
        maxsplit=1,
    )[0]
    windows_ack_filter = windows_events_source.split("bool HelperRuntime::ShouldWriteControlAck", maxsplit=1)[1].split(
        "void HelperRuntime::WriteControlAck", maxsplit=1
    )[0]

    for token in (
        "kCreateSurface",
        "kResizeSurface",
        "kSurfaceGeometry",
        "kCloseSurface",
        "kStatus",
        "kResetSurfaces",
        "kBrowserReloadIgnoreCache",
    ):
        assert re.search(rf"\b{token}\b", mac_ack_filter) is not None
    for token in (
        "kCreateSurface",
        "kResizeSurface",
        "kSurfaceGeometry",
        "kCloseSurface",
        "kStatus",
        "kResetSurfaces",
        "kBrowserReloadIgnoreCache",
    ):
        assert re.search(rf"\b{token}\b", windows_ack_filter) is not None

    fire_and_forget_tokens = (
        "kBrowserNavigate",
        "kBrowserBack",
        "kBrowserForward",
        "kBrowserReload",
        "kBrowserStop",
        "kJavaScriptBase64",
        "kTextBase64",
        "kImeCommitBase64",
        "kImeSetBase64",
        "kImeFinish",
        "kImeCancel",
        "kKeyDown",
        "kKeyUp",
        "kPointerMove",
        "kPointerDown",
        "kPointerUp",
        "kPointerClick",
        "kPointerWheel",
        "kPointerLeave",
    )
    for token in fire_and_forget_tokens:
        assert re.search(rf"\b{token}\b", mac_ack_filter) is None
        assert re.search(rf"\b{token}\b", windows_ack_filter) is None
    pointer_branch = windows_control_source.split("case ControlKind::kPointerMove:", maxsplit=1)[1].split(
        "default:",
        maxsplit=1,
    )[0]
    assert "WriteControlAck" not in pointer_branch


def test_control_dispatcher_surface_geometry_latest_does_not_wait_for_required_ack(tmp_path: Path) -> None:
    class _NoWaitControlChannel(HelperControlChannel):
        __slots__ = ("wait_calls",)

        def __init__(self, *, policy: HelperLifecyclePolicy) -> None:
            super().__init__(policy=policy)
            self.wait_calls = 0

        @override
        def wait_for_ack(
            self,
            *,
            helper_paths: WebHelperDataPaths | None,
            launch_config: HelperLaunchConfig | None,
            sequence: int,
            kind: HelperControlCommandKind,
            accepted_targets: tuple[str, ...],
            require_ack: bool = False,
            timeout_seconds: float | None = None,
        ) -> HelperControlAck | None:
            del helper_paths, launch_config, sequence, kind, accepted_targets, require_ack, timeout_seconds
            self.wait_calls += 1
            raise AssertionError("surface_geometry latest dispatch must not wait for ACK")

    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    close_anchor = open_helper_control_anchor(helper_paths)
    policy = HelperLifecyclePolicy(control_ack_timeout_seconds=3.0)
    channel = _NoWaitControlChannel(policy=policy)
    dispatcher = HelperControlDispatcher(
        channel=channel,
        client=HelperControlClient(channel=channel, policy=policy),
        policy=policy,
    )

    try:
        result = dispatcher.update_surface_geometry(
            runtime_id="runtime.main",
            config=_launch_config(helper_paths, requires_control_ack=True),
            surface_id="surface.main",
            geometry=_geometry(),
            browser_state_key="runtime/default",
        )
    finally:
        close_helper_control_anchor(close_anchor)

    assert result.ok
    assert result.failure_code is None
    assert channel.wait_calls == 0


def test_control_dispatcher_pumps_latest_surface_geometry_ack(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    close_anchor = open_helper_control_anchor(helper_paths)
    policy = HelperLifecyclePolicy(control_ack_timeout_seconds=3.0)
    channel = HelperControlChannel(policy=policy)
    dispatcher = HelperControlDispatcher(
        channel=channel,
        client=HelperControlClient(channel=channel, policy=policy),
        policy=policy,
    )

    try:
        result = dispatcher.update_surface_geometry(
            runtime_id="runtime.main",
            config=_launch_config(helper_paths, requires_control_ack=True),
            surface_id="surface.main",
            geometry=_geometry(),
            browser_state_key="runtime/default",
        )
    finally:
        close_helper_control_anchor(close_anchor)
    helper_paths.control_ack_log_path.write_text(
        _ack_line(
            sequence=result.sequence,
            target="surface.main",
            kind=HelperControlCommandKind.SURFACE_GEOMETRY,
            code="ok",
            message="surface geometry updated",
        )
        + "\n",
        encoding="utf-8",
    )

    launch_config = _launch_config(helper_paths, requires_control_ack=True)
    dispatcher.pump_acks(helper_paths=helper_paths, launch_config=launch_config)
    dispatcher.pump_acks(helper_paths=helper_paths, launch_config=launch_config)
    payload = cast(Mapping[str, object], json.loads(helper_paths.timing_log_path.read_text(encoding="utf-8")))
    detail = cast(Mapping[str, object], payload["detail"])

    assert dispatcher._ack_pump._pending == {}
    assert payload["event"] == "surface_geometry_ack"
    assert detail["sequence"] == result.sequence
    assert detail["message"] == "surface geometry updated"


def test_control_dispatcher_ack_pump_reads_incrementally_once_per_pump(tmp_path: Path) -> None:
    class _IncrementalOnlyChannel(HelperControlChannel):
        __slots__ = ("incremental_calls",)

        def __init__(self, *, policy: HelperLifecyclePolicy) -> None:
            super().__init__(policy=policy)
            self.incremental_calls = 0

        @override
        def read_acks(
            self,
            helper_paths: WebHelperDataPaths,
            *,
            after_sequence: int = 0,
            surface_id: str | None = None,
            kind: str | None = None,
        ) -> tuple[HelperControlAck, ...]:
            del helper_paths, after_sequence, surface_id, kind
            raise AssertionError("latest ACK pump must not use full-file reads")

        @override
        def read_acks_incremental(
            self,
            helper_paths: WebHelperDataPaths,
            *,
            cursor: HelperControlAckLogCursor,
        ) -> tuple[tuple[HelperControlAck, ...], HelperControlAckLogCursor]:
            self.incremental_calls += 1
            return super().read_acks_incremental(helper_paths, cursor=cursor)

    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    close_anchor = open_helper_control_anchor(helper_paths)
    policy = HelperLifecyclePolicy(control_ack_timeout_seconds=3.0)
    channel = _IncrementalOnlyChannel(policy=policy)
    dispatcher = HelperControlDispatcher(
        channel=channel,
        client=HelperControlClient(channel=channel, policy=policy),
        policy=policy,
    )

    try:
        first = dispatcher.update_surface_geometry(
            runtime_id="runtime.main",
            config=_launch_config(helper_paths, requires_control_ack=True),
            surface_id="surface.one",
            geometry=_geometry(),
            browser_state_key="runtime/default",
        )
        second = dispatcher.update_surface_geometry(
            runtime_id="runtime.main",
            config=_launch_config(helper_paths, requires_control_ack=True),
            surface_id="surface.two",
            geometry=_geometry(),
            browser_state_key="runtime/default",
        )
    finally:
        close_helper_control_anchor(close_anchor)
    helper_paths.control_ack_log_path.write_text(
        _ack_line(
            sequence=first.sequence,
            target="surface.one",
            kind=HelperControlCommandKind.SURFACE_GEOMETRY,
            code="ok",
            message="first geometry updated",
        )
        + "\n"
        + _ack_line(
            sequence=second.sequence,
            target="surface.two",
            kind=HelperControlCommandKind.SURFACE_GEOMETRY,
            code="ok",
            message="second geometry updated",
        )
        + "\n",
        encoding="utf-8",
    )

    dispatcher.pump_acks(
        helper_paths=helper_paths,
        launch_config=_launch_config(helper_paths, requires_control_ack=True),
    )

    assert dispatcher._ack_pump._pending == {}
    assert channel.incremental_calls == 1


def test_helper_control_ack_log_compaction_keeps_unread_tail(tmp_path: Path) -> None:
    ack_path = tmp_path / "control.ack"
    ack_path.write_text("v2_ack 1 surface geometry ok b2s=\n", encoding="utf-8")
    stat_result = ack_path.stat()

    unread_cursor = HelperControlAckLogCursor(offset=0, inode=stat_result.st_ino)
    kept_cursor = compact_helper_control_ack_log(ack_path, cursor=unread_cursor, min_size=1)

    assert kept_cursor == unread_cursor
    assert ack_path.read_text(encoding="utf-8") == "v2_ack 1 surface geometry ok b2s=\n"

    consumed_cursor = HelperControlAckLogCursor(offset=stat_result.st_size, inode=stat_result.st_ino)
    compacted_cursor = compact_helper_control_ack_log(ack_path, cursor=consumed_cursor, min_size=1)

    assert compacted_cursor == HelperControlAckLogCursor()
    assert ack_path.read_bytes() == b""


def test_control_dispatcher_clear_pending_acks_discards_latest_geometry_ack(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    close_anchor = open_helper_control_anchor(helper_paths)
    policy = HelperLifecyclePolicy(control_ack_timeout_seconds=3.0)
    channel = HelperControlChannel(policy=policy)
    dispatcher = HelperControlDispatcher(
        channel=channel,
        client=HelperControlClient(channel=channel, policy=policy),
        policy=policy,
    )

    try:
        result = dispatcher.update_surface_geometry(
            runtime_id="runtime.main",
            config=_launch_config(helper_paths, requires_control_ack=True),
            surface_id="surface.main",
            geometry=_geometry(),
            browser_state_key="runtime/default",
        )
    finally:
        close_helper_control_anchor(close_anchor)
    dispatcher.clear_pending_acks()
    helper_paths.control_ack_log_path.write_text(
        _ack_line(
            sequence=result.sequence,
            target="surface.main",
            kind=HelperControlCommandKind.SURFACE_GEOMETRY,
            code="ok",
            message="stale surface geometry ack",
        )
        + "\n",
        encoding="utf-8",
    )

    dispatcher.pump_acks(
        helper_paths=helper_paths,
        launch_config=_launch_config(helper_paths, requires_control_ack=True),
    )

    assert not helper_paths.timing_log_path.exists()
