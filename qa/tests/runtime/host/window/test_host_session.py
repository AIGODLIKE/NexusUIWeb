from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

import pytest
from typing_extensions import override

from nexus_web import web
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.session import (
    WebSessionInfo,
    WebSessionRequest,
    WebSessionStatus,
    WebSlotStatus,
)
from nexus_web.contracts.window import (
    WebWindowRect,
    WebWindowSpec,
)
from nexus_web.host import (
    WebHostAreaKey,
    WebHostDrawLoopState,
    WebHostPlacementRect,
    WebHostPointerState,
    WebWindowRegistry,
    close_web_window,
    open_web_window_session,
    plan_web_window_session,
)
from nexus_web.host.input.cleanup import WebHostInputDependencies
from nexus_web.host.input.pointer import PointerPressTransaction, PointerSequenceOwner, PointerSequenceOwnerKind
from nexus_web.host.window import visible_session as host_visible_session
from nexus_web.runtime.input.protocol import WEB_POINTER_BUTTON_LEFT, WebPointerInputKind
from nexus_web.runtime.source.resource_resolver import list_web_resource_roots
from qa.tests.runtime.host._host_fakes import (
    _FakeLoopBackend,
    _FakeLoopRuntime,
    _FakeVisibleRuntime,
    _session_from_request,
)


def test_open_web_window_session_creates_visible_session_and_binds_record(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    spec = WebWindowSpec(
        app=web.local_app("index.html"),
        size=web.window_size((100, 80)),
        placement=web.window_placement("top_right", margin=(20, 20), stick=True),
        browser_state=web.browser_state("window"),
    )
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="main",
        spec=spec,
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    runtime = _FakeVisibleRuntime()

    result = open_web_window_session(
        plan,
        registry=registry,
        runtime=runtime,
        container_rect=WebHostPlacementRect(0.0, 0.0, 500.0, 400.0),
        register_loop=False,
    )

    assert runtime.requests[0].rect == WebWindowRect(x=380, y=300, width=100, height=80)
    assert result.session.session_id == "session-main"
    assert result.session.slot.status == WebSlotStatus.RUNNING
    assert result.session.status == WebSessionStatus.WAITING_FIRST_FRAME
    assert result.placement is not None
    assert result.placement.stick is True
    record = registry.get(plugin_id="plugin.host", window_key="main")
    assert record is not None
    assert record.rect == WebWindowRect(x=380, y=300, width=100, height=80)
    assert record.session_id == "session-main"
    assert record.surface_id == "surface-main"


@pytest.mark.parametrize(
    ("resizable", "overflow", "toolbar_width", "origin_x", "expected_xy"),
    [
        (True, None, 0, 0, (24, 24)),
        (True, "shift", 0, 0, (24, 24)),
        (True, None, 56, 0, (80, 24)),
        (True, "shift", 56, 500, (180, 24)),
        (True, "none", 56, 0, (0, 0)),
        (False, None, 56, 0, (0, 0)),
    ],
)
def test_open_leaves_scaled_clearance_only_for_resizable_windows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    resizable: bool,
    overflow: Literal["shift", "none"] | None,
    toolbar_width: int,
    origin_x: int,
    expected_xy: tuple[int, int],
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area = SimpleNamespace(
        regions=(
            SimpleNamespace(type="WINDOW", x=10, y=20, width=500, height=400),
            SimpleNamespace(type="TOOLS", x=10, y=20, width=toolbar_width, height=360),
            SimpleNamespace(type="UI", x=414, y=20, width=95 if toolbar_width else 1, height=360),
        )
    )

    def bindable_area(_context: object, *, window_pointer: int, area_pointer: int) -> object:
        assert (window_pointer, area_pointer) == (10, 20)
        return area

    monkeypatch.setattr("nexus_web.backend.viewport.area.find_bindable_area_by_key", bindable_area)
    size = web.window_size((100, 80), resizable=resizable)
    placement = None if overflow is None else web.window_position(origin_x, 0, overflow=overflow)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="main",
        spec=web.window(web.local_app("index.html"), size=size, placement=placement),
        default_root=tmp_path,
        area_key=WebHostAreaKey(window_pointer=10, area_pointer=20),
        display_scale=2.0,
    )
    runtime = _FakeVisibleRuntime()
    result = open_web_window_session(
        replace(plan, resize_policy=size),
        registry=WebWindowRegistry(),
        runtime=runtime,
        container_rect=WebHostPlacementRect(0, 0, 500, 400),
        register_loop=False,
    )

    expected = WebWindowRect(*expected_xy, 200, 160)
    assert result.record.rect == result.session.rect == runtime.requests[0].rect == expected


def test_formal_open_rejects_missing_target_window_before_side_effects(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="missing-area",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    runtime = _FakeVisibleRuntime()

    with pytest.raises(WebSessionError) as exc:
        open_web_window_session(plan, registry=registry, runtime=runtime)

    assert exc.value.code == WebSessionErrorCode.INVALID_WEB_WINDOW_AREA_KEY
    assert runtime.requests == []
    assert registry.list_records() == ()


@pytest.mark.parametrize("failed_stage", ("event", "draw", "layer"))
@pytest.mark.parametrize("preexisting_loop", (False, True))
def test_formal_open_rolls_back_each_required_input_stage(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failed_stage: str,
    preexisting_loop: bool,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key=f"fail-{failed_stage}",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=WebHostAreaKey(window_pointer=10, area_pointer=20),
    )
    registry = WebWindowRegistry()
    runtime = _FakeVisibleRuntime()
    loop_state = WebHostDrawLoopState()
    if preexisting_loop:
        loop_state.draw_handlers = {"VIEW_3D": object()}

    def ensure_event_bridge(_window_pointer: int) -> bool:
        return failed_stage != "event"

    monkeypatch.setattr(host_visible_session, "ensure_web_host_event_bridge_for_window", ensure_event_bridge)

    def register_draw_loop(**_kwargs: object) -> None:
        if failed_stage == "draw":
            raise RuntimeError("draw failed")

    monkeypatch.setattr(host_visible_session, "register_web_host_draw_loop", register_draw_loop)
    monkeypatch.setattr(
        host_visible_session,
        "ensure_web_layer_on_top",
        lambda: SimpleNamespace(success=failed_stage != "layer"),
    )
    cleanup_requests: list[bool] = []

    def record_runtime_reconciliation(
        _registry: WebWindowRegistry,
        *,
        unregister_loop: bool,
        **_kwargs: object,
    ) -> None:
        cleanup_requests.append(unregister_loop)

    monkeypatch.setattr(
        host_visible_session,
        "reconcile_web_host_runtime_records",
        record_runtime_reconciliation,
    )

    with pytest.raises((RuntimeError, WebSessionError)):
        open_web_window_session(plan, registry=registry, runtime=runtime, loop_state=loop_state)

    assert runtime.closed_session_ids == ["session-main"]
    assert registry.list_records() == ()
    # Reconciliation always asks the lifecycle layer to remove an idle loop;
    # that layer checks the rolled-back registry and preserves it when another
    # visible session still exists.
    assert cleanup_requests == [True]


@pytest.mark.parametrize("failed_stage", ("binding", "event"))
@pytest.mark.parametrize("close_fails", (False, True))
@pytest.mark.parametrize("replace_existing", (False, True))
def test_failed_open_keeps_session_and_source_until_rollback_close_succeeds(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failed_stage: str,
    close_fails: bool,
    replace_existing: bool,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="rollback-close",
        spec=web.window(web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    if replace_existing:
        previous_plan = plan_web_window_session(
            plugin_id="plugin.host",
            client_key="client.host",
            window_key="rollback-close",
            spec=web.window(web.local_app("index.html"), size=web.window_size((100, 80))),
            default_root=tmp_path,
            root_id="previous-root",
            area_key=area_key,
        )
        open_web_window_session(previous_plan, registry=registry, runtime=_FakeVisibleRuntime(), register_loop=False)
        registry.bind_session(
            plugin_id="plugin.host", window_key="rollback-close", session_id="session-old", surface_id="surface-old"
        )
    open_error = WebSessionError(WebSessionErrorCode.WEB_WINDOW_OPEN_FAILED, f"{failed_stage} failed")

    def fail_open_stage(*_args: object, **_kwargs: object) -> None:
        raise open_error

    monkeypatch.setattr(
        host_visible_session,
        "_sync_opened_record_geometry" if failed_stage == "binding" else "_ensure_open_runtime_ready",
        fail_open_stage,
    )

    def skip_reconciliation(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(host_visible_session, "reconcile_web_host_runtime_records", skip_reconciliation)

    class _RollbackRuntime(_FakeVisibleRuntime):
        @override
        def close_session(self, session_id: str) -> WebSessionInfo:
            if session_id == "session-old":
                self.closed_session_ids.append(session_id)
                return _session_from_request(
                    plan.session_request, session_id=session_id, status=WebSessionStatus.CLOSED
                )
            if close_fails:
                self.closed_session_ids.append(session_id)
                raise WebSessionError(WebSessionErrorCode.WEB_WINDOW_DISPOSE_FAILED, "transient close failure")
            return super().close_session(session_id)

    runtime = _RollbackRuntime()
    with pytest.raises(WebSessionError) as exc:
        open_web_window_session(plan, registry=registry, runtime=runtime, replace_existing=replace_existing)

    assert exc.value is open_error
    assert runtime.closed_session_ids == (["session-old"] if replace_existing else []) + ["session-main"]
    if not close_fails:
        assert registry.list_records() == ()
        assert list_web_resource_roots() == ()
        return
    assert "transient close failure" in "\n".join(getattr(exc.value, "__notes__", ()))
    retained = registry.get(plugin_id="plugin.host", window_key="rollback-close")
    assert retained is not None
    assert (retained.session_id, retained.surface_id) == ("session-main", "surface-main")
    assert [root.root_id for root in list_web_resource_roots()] == [retained.source.resource_root_id]

    retry_runtime = _FakeLoopRuntime((_session_from_request(runtime.requests[0], session_id="session-main"),))
    result = close_web_window(
        plugin_id="plugin.host",
        window_key="rollback-close",
        registry=registry,
        runtime=retry_runtime,
        loop_backend=_FakeLoopBackend(area_key=area_key),
        draw_loop_state=WebHostDrawLoopState(runtime=retry_runtime),
    )

    assert result.closed_session_ids == ("session-main",)
    assert registry.list_records() == ()
    assert list_web_resource_roots() == ()


def test_open_web_window_session_preserves_terminal_session_error_code(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="terminal-error",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    downloader_notifications: list[str] = []
    monkeypatch.setattr(
        host_visible_session,
        "_notify_runtime_package_required_after_open_failure",
        lambda: downloader_notifications.append("required"),
    )

    class _TerminalRuntime:
        def __init__(self) -> None:
            self.requests: list[WebSessionRequest] = []

        def create_visible_session(self, request: WebSessionRequest) -> WebSessionInfo:
            self.requests.append(request)
            session: WebSessionInfo = _session_from_request(
                request,
                status=WebSessionStatus.ERROR,
                error_code=WebSessionErrorCode.PACKAGE_PATH_MISSING,
            )
            return session

        def close_session(self, session_id: str) -> WebSessionInfo:
            raise AssertionError(f"unexpected close: {session_id}")

    with pytest.raises(WebSessionError) as exc:
        open_web_window_session(
            plan,
            registry=registry,
            runtime=_TerminalRuntime(),
            register_loop=False,
        )

    assert exc.value.code is WebSessionErrorCode.PACKAGE_PATH_MISSING
    assert registry.get(plugin_id="plugin.host", window_key="terminal-error") is None
    assert downloader_notifications == ["required"]


def test_open_failure_preserves_original_error_when_downloader_notification_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="notification-error",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )

    class _FailingRuntime:
        def create_visible_session(self, request: WebSessionRequest) -> WebSessionInfo:
            del request
            raise WebSessionError(WebSessionErrorCode.PACKAGE_PATH_MISSING, "runtime package missing")

        def close_session(self, session_id: str) -> WebSessionInfo:
            raise AssertionError(f"unexpected close: {session_id}")

    def fail_downloader_notification() -> None:
        raise ValueError("notification failed")

    monkeypatch.setattr(
        "nexus_web.host.lifecycle.activation.notify_web_host_downloader_runtime_package_required",
        fail_downloader_notification,
    )

    with pytest.raises(WebSessionError) as exc:
        open_web_window_session(
            plan,
            registry=WebWindowRegistry(),
            runtime=_FailingRuntime(),
            register_loop=False,
        )

    assert exc.value.code is WebSessionErrorCode.PACKAGE_PATH_MISSING
    assert str(exc.value) == "runtime package missing"


def test_open_web_window_session_closes_previous_session_before_replace(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    first_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="replace-active",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    replacement_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="replace-active",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((120, 90))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    registry.register(first_plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="replace-active",
        session_id="session-old",
        surface_id="surface-session-old",
    )

    class _ReplacingVisibleRuntime:
        def __init__(self) -> None:
            self.requests: list[WebSessionRequest] = []
            self.closed_session_ids: list[str] = []

        def close_session(self, session_id: str) -> WebSessionInfo:
            self.closed_session_ids.append(session_id)
            session: WebSessionInfo = _session_from_request(
                first_plan.session_request,
                session_id=session_id,
                status=WebSessionStatus.CLOSED,
            )
            return session

        def create_visible_session(self, request: WebSessionRequest) -> WebSessionInfo:
            self.requests.append(request)
            session: WebSessionInfo = _session_from_request(request, session_id="session-main")
            return session

    runtime = _ReplacingVisibleRuntime()
    old_record = registry.get(plugin_id="plugin.host", window_key="replace-active")
    assert old_record is not None
    pointer_runtime = _FakeLoopRuntime((_session_from_request(first_plan.session_request, session_id="session-old"),))
    pointer_state = WebHostPointerState(
        active_owner=PointerSequenceOwner(
            kind=PointerSequenceOwnerKind.WEB,
            session_id="session-old",
            window_key=(old_record.plugin_id, old_record.window_key),
            area_key=old_record.area_key,
        ),
        active_presses={
            WEB_POINTER_BUTTON_LEFT: PointerPressTransaction(
                click_count=1,
                down_x=10.0,
                down_y=10.0,
                web_down_delivered=True,
            )
        },
        hover_session_id="session-old",
        hover_window_key=(old_record.plugin_id, old_record.window_key),
    )

    result = open_web_window_session(
        replacement_plan,
        registry=registry,
        runtime=runtime,
        replace_existing=True,
        register_loop=False,
        input_dependencies=WebHostInputDependencies(
            pointer_runtime=pointer_runtime,
            pointer_state=pointer_state,
        ),
    )

    assert runtime.closed_session_ids == ["session-old"]
    assert [command.kind for _session_id, command in pointer_runtime.pointer_commands] == [
        WebPointerInputKind.UP,
        WebPointerInputKind.LEAVE,
    ]
    assert pointer_state.active_owner is not None
    assert pointer_state.active_owner.kind == PointerSequenceOwnerKind.CONSUMED
    assert result.session.session_id == "session-main"
    assert registry.get(plugin_id="plugin.host", window_key="replace-active") == result.record
