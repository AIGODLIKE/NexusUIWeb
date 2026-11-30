from __future__ import annotations

__all__ = [
    "_ack_line",
    "_AliveProcess",
    "_ClosableUpstream",
    "_control_channel",
    "_control_client",
    "_control_dispatcher",
    "_DescribeControl",
    "_ExitedProcess",
    "_geometry",
    "_HandshakeControl",
    "_HandshakeProcessOwner",
    "_helper_info",
    "_helper_timing_events",
    "_launch_config",
    "_MACOS_HELPER_SOURCE",
    "_macos_helper_sources",
    "_PendingSurfaceLifecycle",
    "_PollingProcessOwner",
    "_public_store_package",
    "_RecordingControlChannel",
    "_redirect_helper_runtime_roots",
    "_running_surface_controller",
    "_runtime_package",
    "_session_info",
    "_StartedProcess",
    "_surface",
    "_surface_controller",
    "_test_upstream_channel",
    "_usage_lease_paths",
    "_write_bridge_event",
    "_write_webui_event",
    "close_helper_control_anchor",
    "open_helper_control_anchor",
]

import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import cast

from pytest import MonkeyPatch
from typing_extensions import override

from nexus_web.cef.args import HelperFrameChannel, HelperLaunchConfig, HelperSurfaceLaunch
from nexus_web.cef.control import (
    close_helper_control_anchor as _close_helper_control_anchor,
)
from nexus_web.cef.control import (
    close_helper_control_writer,
    register_windows_control_pipe_writer,
    reset_helper_control_fifo,
)
from nexus_web.cef.control import (
    open_helper_control_anchor as _open_helper_control_anchor,
)
from nexus_web.cef.page_data import page_transport_now
from nexus_web.cef.protocol import HelperControlAck, HelperControlCommandKind, format_ack_line, global_target
from nexus_web.cef.windows_lifecycle import close_windows_handle, create_control_pipe
from nexus_web.contracts.availability import (
    WebHelperProcessInfo,
    WebHelperStatus,
    WebRuntimePackageInfo,
    WebRuntimePackageStatus,
)
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.contracts.types import WebSurfaceScreenGeometry
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect
from nexus_web.identity.paths import WebBrowserStateDataPaths, WebDataScope, WebHelperDataPaths
from nexus_web.runtime.availability.package import public_runtime
from nexus_web.runtime.availability.package.install import public_runtime_layout
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime.helper.control_channel import HelperControlChannel
from nexus_web.runtime.helper.control_client import HelperControlClient, HelperStatusPayloadResult
from nexus_web.runtime.helper.control_dispatcher import HelperControlDispatcher
from nexus_web.runtime.helper.event_readback import HelperEventReadback
from nexus_web.runtime.helper.lifecycle_policy import HelperLifecyclePolicy
from nexus_web.runtime.helper.process_owner import HelperProcessOwner
from nexus_web.runtime.helper.state import HelperProcessState
from nexus_web.runtime.helper.surface_controller import HelperSurfaceController
from nexus_web.runtime.helper.upstream import (
    UPSTREAM_CHANNEL_BRIDGE,
    UPSTREAM_CHANNEL_WEBUI,
    HostUpstreamChannel,
    create_host_upstream_channel,
)
from qa.tests.runtime.helper._upstream_test_writer import write_upstream_event

_TestControlAnchor = int | tuple[int, WebHelperDataPaths] | None


def open_helper_control_anchor(helper_paths: WebHelperDataPaths) -> _TestControlAnchor:
    if os.name != "nt":
        return _open_helper_control_anchor(helper_paths)
    pipe = create_control_pipe()
    assert pipe is not None
    read_handle, write_handle = pipe
    register_windows_control_pipe_writer(helper_paths, write_handle)
    return (read_handle, helper_paths)


def close_helper_control_anchor(anchor: _TestControlAnchor) -> None:
    if not isinstance(anchor, tuple):
        _close_helper_control_anchor(anchor)
        return
    read_handle, helper_paths = anchor
    close_helper_control_writer(helper_paths)
    close_windows_handle(read_handle)


def _test_upstream_channel() -> HostUpstreamChannel:
    return create_host_upstream_channel(slot_count=8, payload_capacity=1024)


def _write_webui_event(channel: HostUpstreamChannel, surface_id: str, kind: str, payload: str) -> None:
    if kind in {"latest", "ordered", "text_focus"}:
        wrapper: dict[str, str | int] = {"contextToken": "context.test", "payload": payload}
        if kind != "text_focus":
            wrapper["key"] = "test-operation"
            wrapper["deadline"] = int(page_transport_now() * 1000) + 5000
        payload = json.dumps(
            wrapper,
            separators=(",", ":"),
        )
    assert write_upstream_event(
        channel,
        logical_channel=UPSTREAM_CHANNEL_WEBUI,
        surface_id=surface_id,
        kind=kind,
        payload=payload.encode("utf-8"),
    )


def _write_bridge_event(channel: HostUpstreamChannel, surface_id: str, payload: str) -> None:
    assert write_upstream_event(
        channel,
        logical_channel=UPSTREAM_CHANNEL_BRIDGE,
        surface_id=surface_id,
        kind="ime_viewport_rect",
        payload=payload.encode("utf-8"),
    )


_MACOS_HELPER_SOURCE = Path("nexus_web/cef/helper_src/macos")


def _macos_helper_sources(*relative_paths: str) -> str:
    return "\n".join(
        (_MACOS_HELPER_SOURCE / relative_path).read_text(encoding="utf-8") for relative_path in relative_paths
    )


class _PendingSurfaceLifecycle:
    def __init__(self) -> None:
        self.policy = HelperLifecyclePolicy()
        self.surfaces: set[str] = set()
        self.pending: set[str] = set()
        self.completed: set[str] = set()
        self.exhausted: set[str] = set()
        self.stop_calls = 0
        self.stopped = False

    def describe(self) -> WebHelperProcessInfo:
        for surface_id in tuple(self.completed):
            self.pending.discard(surface_id)
            self.surfaces.discard(surface_id)
            self.completed.discard(surface_id)
        if self.stopped:
            return replace(_helper_info(message="stopped"), status=WebHelperStatus.STOPPED, pid=None)
        return _helper_info()

    def ensure_running(
        self,
        package: WebRuntimePackageInfo,
        *,
        data_scope: WebDataScope | None = None,
    ) -> WebHelperProcessInfo:
        del package, data_scope
        return self.describe()

    def add_surface(self, *, surface: HelperSurfaceLaunch, browser_state_key: str) -> WebHelperProcessInfo:
        del browser_state_key
        self.surfaces.add(surface.surface_id)
        return self.describe()

    def has_surface(self, surface_id: str) -> bool:
        return surface_id in self.surfaces

    def remove_surface(self, surface_id: str) -> WebHelperProcessInfo:
        if surface_id in self.surfaces:
            self.pending.add(surface_id)
        return self.describe()

    def has_pending_surfaces(self) -> bool:
        return bool(self.pending)

    def surface_close_exhausted(self, surface_id: str) -> bool:
        return surface_id in self.exhausted

    def stop(self) -> WebHelperProcessInfo:
        self.stop_calls += 1
        self.stopped = True
        self.surfaces.clear()
        self.pending.clear()
        return self.describe()

    def begin_stop(self) -> WebHelperProcessInfo:
        return self.stop()

    def poll_stop(self) -> bool:
        return True


class _AliveProcess:
    """Stand-in for a still-running helper subprocess (poll() == None)."""

    def poll(self) -> int | None:
        return None


class _ExitedProcess:
    """Stand-in for a helper subprocess that has exited (poll() returns a code)."""

    def __init__(self, exit_code: int) -> None:
        self._exit_code = exit_code

    def poll(self) -> int | None:
        return self._exit_code


class _StartedProcess:
    """Stand-in for a helper subprocess that stays alive after startup."""

    def __init__(self, pid: int) -> None:
        self.pid = pid

    def poll(self) -> int | None:
        return None


class _ClosableUpstream:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def _control_channel() -> HelperControlChannel:
    return HelperControlChannel(policy=HelperLifecyclePolicy(control_ack_timeout_seconds=0.0))


def _control_client() -> HelperControlClient:
    policy = HelperLifecyclePolicy(control_ack_timeout_seconds=0.0)
    return HelperControlClient(channel=HelperControlChannel(policy=policy), policy=policy)


def _control_dispatcher() -> HelperControlDispatcher:
    policy = HelperLifecyclePolicy(control_ack_timeout_seconds=0.0)
    channel = HelperControlChannel(policy=policy)
    return HelperControlDispatcher(
        channel=channel,
        client=HelperControlClient(channel=channel, policy=policy),
        policy=policy,
    )


class _RecordingControlChannel(HelperControlChannel):
    __slots__ = ("wait_require_ack", "wait_timeout_seconds")

    def __init__(self, *, policy: HelperLifecyclePolicy) -> None:
        super().__init__(policy=policy)
        self.wait_require_ack: bool | None = None
        self.wait_timeout_seconds: float | None = None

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
        del helper_paths, launch_config, accepted_targets
        self.wait_require_ack = require_ack
        self.wait_timeout_seconds = timeout_seconds
        return HelperControlAck(
            sequence=sequence,
            target=global_target(),
            kind=kind.value,
            code="ok",
            message="recorded",
        )


class _HandshakeControl(HelperControlDispatcher):
    __slots__ = ("_messages", "_payloads", "status_calls")

    def __init__(
        self,
        *,
        payload: Mapping[str, object] | None,
        message: str = "status",
        payloads: Sequence[Mapping[str, object] | None] | None = None,
        messages: Sequence[str] | None = None,
    ) -> None:
        self._payloads = tuple(payloads) if payloads is not None else (payload,)
        self._messages = tuple(messages) if messages is not None else (message,)
        self.status_calls = 0

    @override
    def clear_pending_acks(self) -> None:
        return None

    @override
    def status_payload(self, *, config: HelperLaunchConfig) -> HelperStatusPayloadResult:
        del config
        index = min(self.status_calls, len(self._payloads) - 1)
        message_index = min(self.status_calls, len(self._messages) - 1)
        self.status_calls += 1
        return HelperStatusPayloadResult(payload=self._payloads[index], message=self._messages[message_index])

    @override
    def request_quit(self, config: HelperLaunchConfig) -> str:
        del config
        return "quit"

    @override
    def pump_acks(self, *, helper_paths: WebHelperDataPaths | None, launch_config: HelperLaunchConfig | None) -> None:
        del helper_paths, launch_config


class _HandshakeProcessOwner(HelperProcessOwner):
    __slots__ = ("force_exit", "helper_paths", "state", "stopped")

    def __init__(self, state: HelperProcessState, helper_paths: WebHelperDataPaths) -> None:
        self.state = state
        self.helper_paths = helper_paths
        self.stopped = False
        self.force_exit = False

    @override
    def poll_process(self) -> bool:
        if self.force_exit:
            self.state.status = WebHelperStatus.CRASHED
            return True
        return False

    @override
    def start_new_process(
        self,
        package: WebRuntimePackageInfo,
        *,
        data_scope: WebDataScope | None,
        reset_readback: Callable[[], None],
    ) -> WebHelperProcessInfo:
        del package, data_scope, reset_readback
        self.state.helper_paths = self.helper_paths
        self.state.launch_config = _launch_config(self.helper_paths)
        self.state.status = WebHelperStatus.RUNNING
        self.state.message = "started"
        return self.state.info()

    @override
    def stop(self, *, quit_request: Callable[[HelperLaunchConfig], str]) -> WebHelperProcessInfo:
        del quit_request
        self.stopped = True
        self.state.status = WebHelperStatus.STOPPED
        self.state.message = "stopped"
        return self.state.info()


class _DescribeControl(HelperControlDispatcher):
    __slots__ = ("clear_calls", "pump_calls")

    def __init__(self) -> None:
        self.clear_calls = 0
        self.pump_calls = 0

    @override
    def clear_pending_acks(self) -> None:
        self.clear_calls += 1

    @override
    def pump_acks(
        self,
        *,
        helper_paths: WebHelperDataPaths | None,
        launch_config: HelperLaunchConfig | None,
    ) -> None:
        del helper_paths, launch_config
        self.pump_calls += 1


class _PollingProcessOwner(HelperProcessOwner):
    __slots__ = ("exited",)

    def __init__(self, *, exited: bool) -> None:
        self.exited = exited

    @override
    def poll_process(self) -> bool:
        return self.exited


def _surface_controller(state: HelperProcessState) -> HelperSurfaceController:
    return HelperSurfaceController(
        state=state,
        control=_control_dispatcher(),
        readback=HelperEventReadback(),
        describe=state.info,
    )


def _running_surface_controller(
    state: HelperProcessState,
    helper_paths: WebHelperDataPaths,
    surface: HelperSurfaceLaunch,
) -> tuple[HelperSurfaceController, _TestControlAnchor]:
    reset_helper_control_fifo(helper_paths)
    control_anchor = open_helper_control_anchor(helper_paths)
    state.status = WebHelperStatus.RUNNING
    state.launch_config = _launch_config(helper_paths)
    controller = _surface_controller(state)
    created = controller.add_surface(surface=surface, browser_state_key="runtime/default")
    assert created.status == WebHelperStatus.RUNNING
    assert controller.has_surface(surface.surface_id)
    controller.advance_creates()
    ticket = next(iter(controller._control._ack_pump._pending.values()))
    helper_paths.control_ack_log_path.write_text(
        _ack_line(
            sequence=ticket.sequence,
            target=surface.surface_id,
            kind=HelperControlCommandKind.CREATE_SURFACE,
            code="ok",
            message="created",
        )
        + "\n",
        encoding="utf-8",
    )
    controller._control.pump_acks(helper_paths=helper_paths, launch_config=state.launch_config)
    controller.advance_creates()
    return controller, control_anchor


def _launch_config(
    helper_paths: WebHelperDataPaths,
    *,
    requires_control_ack: bool = False,
) -> HelperLaunchConfig:
    return HelperLaunchConfig(
        runtime_id="runtime.main",
        executable=helper_paths.root / "helper",
        package_path=helper_paths.root / "package",
        helper_paths=helper_paths,
        browser_state_paths=WebBrowserStateDataPaths(
            browser_state_key="runtime/default",
            cef_cache_path=helper_paths.cef_root_dir / "browser_state" / "runtime" / "default",
        ),
        host_process_id=123,
        helper_key="helper.main",
        requires_control_ack=requires_control_ack,
    )


def _surface(surface_id: str) -> HelperSurfaceLaunch:
    return HelperSurfaceLaunch(
        surface_id=surface_id,
        url="https://example.test/",
        frame_channel=HelperFrameChannel(
            transport="macos_xpc",
            channel_id="runtime.demo.session.slot1",
            auth_token="token.main",
            broker_service="io.nexuswebui.framebroker.v1",
        ),
        width=64,
        height=64,
    )


def _geometry() -> WebSurfaceScreenGeometry:
    return WebSurfaceScreenGeometry(
        geometry_sequence=1,
        screen_left_px=10,
        screen_top_px=20,
        screen_right_px=74,
        screen_bottom_px=84,
        view_width_dip=64,
        view_height_dip=64,
        scale_factor=1.0,
    )


def _helper_info(*, message: str = "running") -> WebHelperProcessInfo:
    return WebHelperProcessInfo(
        status=WebHelperStatus.RUNNING,
        pid=1234,
        executable="/tmp/helper",
        working_dir="/tmp/package",
        data_root="/tmp/data",
        started_at_monotonic=1.0,
        last_exit_code=None,
        restart_count=0,
        message=message,
    )


def _session_info(
    *,
    surface_id: str,
    browser_state_key: str,
) -> WebSessionInfo:
    return WebSessionInfo(
        session_id="session.main",
        plugin_id="plugin.main",
        client_key="client.main",
        helper_key="shared",
        browser_state_key=browser_state_key,
        surface_id=surface_id,
        source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        status=WebSessionStatus.WAITING_CREATE_ACK,
        slot=WebSlotInfo(slot_id=1, status=WebSlotStatus.STARTING, message="starting"),
        rect=WebWindowRect(x=0, y=0, width=64, height=64),
        css_viewport_size=WebViewportSize(width=64, height=64),
        pixel_size=WebBackingPixelSize(width=64, height=64),
        scale_factor=1.0,
        browser_id=None,
        document_id=None,
        current_url=None,
        title=None,
        can_go_back=False,
        can_go_forward=False,
        loading=False,
        hidden=False,
        debug_name=None,
        created_at_monotonic=1.0,
        updated_at_monotonic=1.0,
        error_code=None,
        message="waiting",
    )


def _ack_line(
    *,
    sequence: int,
    target: str,
    kind: HelperControlCommandKind,
    code: str,
    message: str,
) -> str:
    return format_ack_line(sequence=sequence, target=target, kind=kind, code=code, message=message)


def _redirect_helper_runtime_roots(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("NEXUS_WEB_UI_CACHE_DIR", str(tmp_path / "cache"))


def _helper_timing_events(state: HelperProcessState) -> list[Mapping[str, object]]:
    assert state.helper_paths is not None
    return [
        cast(Mapping[str, object], json.loads(line))
        for line in state.helper_paths.timing_log_path.read_text(encoding="utf-8").splitlines()
    ]


def _public_store_package(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
    *,
    web_protocol: int | None = CURRENT_WEB_PROTOCOL,
) -> WebRuntimePackageInfo:
    """Return a package info consistent with a fake public runtime store."""

    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path / "home")
    layout = public_runtime_layout("macos", "arm64")
    package_id = "nexus-web-ui-runtime-macos-arm64-test-20260630T080000Z-lease01"
    package_root = layout.package_root(package_id)
    package_root.mkdir(parents=True)
    public_runtime.write_ready_sentinel(layout, package_id)
    public_runtime.write_current_pointer(layout, package_id)
    return WebRuntimePackageInfo(
        status=WebRuntimePackageStatus.AVAILABLE,
        provider="public",
        package_path=str(package_root),
        helper_path=str(package_root),
        helper_executable=str(package_root / "Contents" / "MacOS" / "NexusWebUIRuntime"),
        platform="macos",
        arch="arm64",
        runtime_version="1.0",
        web_protocol=web_protocol,
        bridge_abi=3,
        build_kind="test",
        data_root="/tmp/nexus-data",
        message="available",
    )


def _runtime_package(
    *,
    web_protocol: int | None = 2,
    platform: str | None = "macos",
    data_root: str | None = "/tmp/nexus-data",
) -> WebRuntimePackageInfo:
    return WebRuntimePackageInfo(
        status=WebRuntimePackageStatus.AVAILABLE,
        provider="test",
        package_path="/tmp/nexus-package",
        helper_path="/tmp/nexus-package/helper",
        helper_executable="/tmp/nexus-package/helper/NexusWebHelper",
        platform=platform,
        arch="arm64",
        runtime_version="1.0",
        web_protocol=web_protocol,
        bridge_abi=3,
        build_kind="test",
        data_root=data_root,
        message="available",
    )


def _usage_lease_paths(
    monkeypatch: MonkeyPatch, tmp_path: Path
) -> tuple[public_runtime.PublicRuntimePackageLayout, WebRuntimePackageInfo]:
    package = _public_store_package(monkeypatch, tmp_path)
    layout = public_runtime_layout("macos", "arm64")
    return layout, package
