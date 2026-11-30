from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

import nexus_web.area_targets as area_targets
import nexus_web.windowing as windowing
from nexus_web import web
from nexus_web.backend.viewport.area import AreaRegionSnapshot, BlenderAreaCandidateSnapshot
from nexus_web.contracts.errors import WebSessionError
from nexus_web.contracts.session import (
    WebSessionInfo,
    WebSessionRequest,
    WebSessionStatus,
    WebSessionSummary,
    WebSlotInfo,
    WebSlotStatus,
)
from nexus_web.contracts.window import WebAreaScope, WebAreaTarget
from nexus_web.host import (
    WebHostAreaKey,
    WebHostLifecycleResult,
    WebHostPlacementRect,
    WebWindowOpenResult,
    WebWindowRecord,
    WebWindowRegistry,
    clear_web_window_records,
    get_web_window_registry,
)
from nexus_web.host.window.session_plan import WebWindowSessionPlan, plan_web_window_session
from qa.tests.contracts._contract_fixtures import _write_page


class _LocalWindowingProvider:
    def call(self, operation: str, payload: object = ()) -> object:
        data = cast(dict[str, object], payload)
        if operation in {"window_open", "window_open_targets"}:
            from nexus_web.provider.local_endpoint import _dispatch_window

            return _dispatch_window(operation, data)
        routes = {
            "window_open_targets": windowing._open_window_targets_local,
            "window_close": windowing._close_window_local,
            "window_close_group": windowing._close_windows_local,
        }
        if operation == "window_close":
            data = {key: value for key, value in data.items() if key != "client_key"}
        route = cast(Callable[..., object], routes[operation])
        return route(**data)


@pytest.fixture(autouse=True)
def use_local_windowing_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _LocalWindowingProvider()
    monkeypatch.setattr("nexus_web.provider.require_current_provider", lambda: provider)


def _candidate(
    *,
    window_pointer: int,
    area_pointer: int,
    tree_type: str | None,
    is_current: bool = False,
    window_index: int = 0,
    area_index: int = 0,
    area_type: str = "NODE_EDITOR",
    space_type: str = "NODE_EDITOR",
) -> BlenderAreaCandidateSnapshot:
    return BlenderAreaCandidateSnapshot(
        window_pointer=window_pointer,
        area_pointer=area_pointer,
        area_type=area_type,
        space_type=space_type,
        tree_type=tree_type,
        window_region=AreaRegionSnapshot(region_type="WINDOW", x=0, y=0, width=640, height=480),
        is_current=is_current,
        window_index=window_index,
        area_index=area_index,
    )


def _summary(max_slots: int = 8, occupied_slots: int = 0) -> WebSessionSummary:
    return WebSessionSummary(
        sessions=(),
        max_slots=max_slots,
        active_count=occupied_slots,
        occupied_slots=occupied_slots,
        message="summary",
    )


def _session_from_request(request: WebSessionRequest, *, session_id: str = "session-main") -> WebSessionInfo:
    return WebSessionInfo(
        session_id=session_id,
        plugin_id=request.plugin_id,
        client_key=request.client_key,
        helper_key="shared-helper",
        browser_state_key=request.browser_state_key or "plugin/test",
        surface_id=f"surface-{session_id}",
        source=request.source,
        status=WebSessionStatus.RUNNING,
        slot=WebSlotInfo(slot_id=1, status=WebSlotStatus.RUNNING, message="slot running"),
        rect=request.rect,
        css_viewport_size=request.css_viewport_size,
        pixel_size=request.pixel_size,
        scale_factor=request.scale_factor,
        browser_id=1,
        document_id=f"document-{session_id}",
        current_url=request.source.value,
        title="Main",
        can_go_back=False,
        can_go_forward=False,
        loading=False,
        hidden=False,
        debug_name=request.debug_name,
        created_at_monotonic=1.0,
        updated_at_monotonic=2.0,
        error_code=None,
        message="running",
        window_key=request.window_key,
        interaction=request.interaction,
    )


def test_container_rect_defaults_to_explicit_area_region_size(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int]] = []

    def region_size_for_area(*, window_pointer: int, area_pointer: int) -> tuple[int, int]:
        calls.append((window_pointer, area_pointer))
        return (640, 480)

    monkeypatch.setattr(
        "nexus_web.backend.current_window_region_size_for_area",
        region_size_for_area,
    )

    rect = windowing._resolve_container_rect(
        None,
        area_key=WebHostAreaKey(window_pointer=10, area_pointer=20),
    )

    assert calls == [(10, 20)]
    assert rect is not None
    assert (rect.x, rect.y, rect.width, rect.height) == (0.0, 0.0, 640.0, 480.0)


def test_area_key_tuple_validation_uses_session_error() -> None:
    with pytest.raises(WebSessionError, match="positive integer"):
        windowing._resolve_area_key((0, 20))

    with pytest.raises(WebSessionError, match="pair"):
        windowing._resolve_area_key(cast(tuple[int, int], (10, 20, 30)))


def test_open_window_delegates_to_host_opening(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    plan = cast(WebWindowSessionPlan, object())
    result = cast(WebWindowOpenResult, object())
    captured_plan_kwargs: dict[str, object] = {}
    captured_open_args: tuple[object, ...] = ()
    captured_open_kwargs: dict[str, object] = {}

    def plan_session(**kwargs: object) -> WebWindowSessionPlan:
        captured_plan_kwargs.update(kwargs)
        calls.append("plan")
        return plan

    def open_session(*args: object, **kwargs: object) -> WebWindowOpenResult:
        nonlocal captured_open_args
        captured_open_args = args
        captured_open_kwargs.update(kwargs)
        calls.append("open")
        return result

    monkeypatch.setattr("nexus_web.host.plan_web_window_session", plan_session)
    monkeypatch.setattr("nexus_web.host.open_web_window_session", open_session)

    spec = web.window(app=web.local_app("index.html"), size=web.window_size((100, 80)))
    opened = windowing.open_window(
        plugin_id="plugin.test",
        client_key="client.test",
        window_key="main",
        spec=spec,
        area_key=(10, 20),
        container_rect=(0, 0, 640, 480),
    )

    assert opened is result
    assert calls == ["plan", "open"]

    # The plan call must receive the caller identity and the resolved area key.
    assert captured_plan_kwargs["plugin_id"] == "plugin.test"
    assert captured_plan_kwargs["client_key"] == "client.test"
    assert captured_plan_kwargs["window_key"] == "main"
    assert captured_plan_kwargs["spec"] is spec
    assert captured_plan_kwargs["area_key"] == WebHostAreaKey(window_pointer=10, area_pointer=20)

    # The open call must receive the plan object plus the resolved container rect.
    assert captured_open_args == (plan,)
    assert captured_open_kwargs["container_rect"] == WebHostPlacementRect(x=0.0, y=0.0, width=640.0, height=480.0)
    assert captured_open_kwargs["replace_existing"] is False


def test_open_window_targets_filters_same_shader_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidates = (
        _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True, area_index=0),
        _candidate(window_pointer=10, area_pointer=30, tree_type="GeometryNodeTree", area_index=1),
        _candidate(window_pointer=11, area_pointer=40, tree_type="ShaderNodeTree", window_index=1, area_index=0),
    )
    opened_keys: list[str] = []
    browser_state_keys: list[str | None] = []

    def open_session(plan: WebWindowSessionPlan, **_kwargs: object) -> WebWindowOpenResult:
        opened_keys.append(plan.record.window_key)
        browser_state_keys.append(plan.session_request.browser_state_key)
        return WebWindowOpenResult(
            record=plan.record,
            session=_session_from_request(plan.session_request, session_id=f"session-{len(opened_keys)}"),
            placement=None,
        )

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: candidates)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary())
    monkeypatch.setattr("nexus_web.host.open_web_window_session", open_session)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))

    result = windowing.open_window_targets(
        plugin_id="plugin.windowing.target",
        client_key="client.target",
        window_key="main",
        spec=spec,
        target=web.area_target(scope="same_type", tree_type="ShaderNodeTree"),
        default_root=tmp_path,
    )

    assert [item.ok for item in result.instances] == [True, True]
    assert [item.target.tree_type for item in result.instances] == ["ShaderNodeTree", "ShaderNodeTree"]
    assert [item.target_index for item in result.instances] == [0, 1]
    assert opened_keys == [item.window_key for item in result.instances]
    assert opened_keys[0].startswith("main#area-")
    assert opened_keys[1].startswith("main#area-")
    assert opened_keys[0] != opened_keys[1]
    assert browser_state_keys == ["plugin/plugin.windowing.target", "plugin/plugin.windowing.target"]
    clear_web_window_records()


def test_open_window_targets_reports_later_open_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidates = (
        _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True),
        _candidate(window_pointer=11, area_pointer=30, tree_type="ShaderNodeTree", window_index=1),
    )
    opened_keys: list[str] = []

    def open_session(plan: WebWindowSessionPlan, **_kwargs: object) -> WebWindowOpenResult:
        opened_keys.append(plan.record.window_key)
        if len(opened_keys) == 2:
            raise RuntimeError("second target failed")
        return WebWindowOpenResult(
            record=plan.record,
            session=_session_from_request(plan.session_request),
            placement=None,
        )

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: candidates)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary())
    monkeypatch.setattr("nexus_web.host.open_web_window_session", open_session)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))

    result = windowing.open_window_targets(
        plugin_id="plugin.windowing.partial",
        client_key="client.partial",
        window_key="main",
        spec=spec,
        target=web.area_target(scope="same_type", tree_type="ShaderNodeTree"),
        default_root=tmp_path,
    )

    assert [item.ok for item in result.instances] == [True, False]
    assert result.instances[0].action == "opened"
    assert result.instances[0].session is not None
    assert result.instances[1].action is None
    assert isinstance(result.instances[1].error, RuntimeError)
    assert opened_keys == [item.window_key for item in result.instances]
    clear_web_window_records()


def test_open_window_targets_same_type_infers_filters_from_current_area(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidates = (
        _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True, area_index=0),
        _candidate(window_pointer=10, area_pointer=30, tree_type="GeometryNodeTree", area_index=1),
        _candidate(window_pointer=11, area_pointer=40, tree_type="ShaderNodeTree", window_index=1, area_index=0),
    )
    opened_keys: list[str] = []

    def open_session(plan: WebWindowSessionPlan, **_kwargs: object) -> WebWindowOpenResult:
        opened_keys.append(plan.record.window_key)
        return WebWindowOpenResult(
            record=plan.record,
            session=_session_from_request(plan.session_request, session_id=f"session-{len(opened_keys)}"),
            placement=None,
        )

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: candidates)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary())
    monkeypatch.setattr("nexus_web.host.open_web_window_session", open_session)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))

    result = windowing.open_window_targets(
        plugin_id="plugin.windowing.infer",
        client_key="client.infer",
        window_key="main",
        spec=spec,
        target=web.area_target(scope="same_type"),
        default_root=tmp_path,
    )

    assert [item.target.tree_type for item in result.instances] == ["ShaderNodeTree", "ShaderNodeTree"]
    assert len(opened_keys) == 2
    clear_web_window_records()


def test_open_window_targets_current_uses_logical_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidates = (
        _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True),
        _candidate(window_pointer=10, area_pointer=30, tree_type="ShaderNodeTree", area_index=1),
    )
    opened_keys: list[str] = []

    def open_session(plan: WebWindowSessionPlan, **_kwargs: object) -> WebWindowOpenResult:
        opened_keys.append(plan.record.window_key)
        return WebWindowOpenResult(
            record=plan.record,
            session=_session_from_request(plan.session_request),
            placement=None,
        )

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: candidates)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary())
    monkeypatch.setattr("nexus_web.host.open_web_window_session", open_session)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))

    result = windowing.open_window_targets(
        plugin_id="plugin.windowing.current",
        client_key="client.current",
        window_key="main",
        spec=spec,
        target=web.area_target(scope="current"),
        default_root=tmp_path,
    )

    assert len(result.instances) == 1
    assert result.instances[0].window_key == "main"
    assert opened_keys == ["main"]
    clear_web_window_records()


def test_open_window_targets_rejects_direct_invalid_target(tmp_path: Path) -> None:
    _write_page(tmp_path)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))

    with pytest.raises(WebSessionError) as exc:
        windowing.open_window_targets(
            plugin_id="plugin.windowing.invalid_target",
            client_key="client.invalid_target",
            window_key="main",
            spec=spec,
            target=WebAreaTarget(scope=cast(WebAreaScope, "matching")),
            default_root=tmp_path,
        )

    assert exc.value.code == "invalid_web_window_area_key"


def test_open_window_targets_rejects_direct_invalid_target_filter(tmp_path: Path) -> None:
    _write_page(tmp_path)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))

    with pytest.raises(WebSessionError) as exc:
        windowing.open_window_targets(
            plugin_id="plugin.windowing.invalid_target_filter",
            client_key="client.invalid_target_filter",
            window_key="main",
            spec=spec,
            target=WebAreaTarget(area_type=cast(str | None, 123)),
            default_root=tmp_path,
        )

    assert exc.value.code == "invalid_web_window_area_key"


def test_open_window_targets_window_browser_state_is_per_real_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidates = (
        _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True),
        _candidate(window_pointer=11, area_pointer=30, tree_type="ShaderNodeTree", window_index=1),
    )
    browser_state_keys: list[str | None] = []

    def open_session(plan: WebWindowSessionPlan, **_kwargs: object) -> WebWindowOpenResult:
        browser_state_keys.append(plan.session_request.browser_state_key)
        return WebWindowOpenResult(
            record=plan.record,
            session=_session_from_request(plan.session_request, session_id=f"session-{len(browser_state_keys)}"),
            placement=None,
        )

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: candidates)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary())
    monkeypatch.setattr("nexus_web.host.open_web_window_session", open_session)
    spec = web.window(
        web.local_app("index.html"),
        size=web.window_size((100, 80)),
        browser_state=web.browser_state("window"),
    )

    result = windowing.open_window_targets(
        plugin_id="plugin.windowing.browser_state",
        client_key="client.browser_state",
        window_key="main",
        spec=spec,
        target=web.area_target(scope="same_type", tree_type="ShaderNodeTree"),
        default_root=tmp_path,
    )

    assert len(result.instances) == 2
    assert len(set(browser_state_keys)) == 2
    assert all(
        key is not None and key.startswith("window/plugin.windowing.browser_state/main%23area-")
        for key in browser_state_keys
    )
    clear_web_window_records()


def test_open_window_targets_default_plugin_browser_state_is_shared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidates = (
        _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True),
        _candidate(window_pointer=11, area_pointer=30, tree_type="ShaderNodeTree", window_index=1),
    )
    browser_state_keys: list[str | None] = []

    def open_session(plan: WebWindowSessionPlan, **_kwargs: object) -> WebWindowOpenResult:
        browser_state_keys.append(plan.session_request.browser_state_key)
        return WebWindowOpenResult(
            record=plan.record,
            session=_session_from_request(plan.session_request, session_id=f"session-{len(browser_state_keys)}"),
            placement=None,
        )

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: candidates)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary())
    monkeypatch.setattr("nexus_web.host.open_web_window_session", open_session)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))

    result = windowing.open_window_targets(
        plugin_id="plugin.windowing.browser_state_default",
        client_key="client.browser_state_default",
        window_key="main",
        spec=spec,
        target=web.area_target(scope="same_type", tree_type="ShaderNodeTree"),
        default_root=tmp_path,
    )

    assert len(result.instances) == 2
    assert browser_state_keys == [
        "plugin/plugin.windowing.browser_state_default",
        "plugin/plugin.windowing.browser_state_default",
    ]
    clear_web_window_records()


def test_open_window_targets_generated_real_key_uses_area_pointer_fragments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidates = (
        _candidate(window_pointer=16, area_pointer=32, tree_type="ShaderNodeTree", is_current=True),
        _candidate(window_pointer=17, area_pointer=48, tree_type="ShaderNodeTree", window_index=1),
    )
    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: candidates)

    resolved = area_targets.resolve_area_targets(
        logical_window_key="main",
        target=web.area_target(scope="same_type", tree_type="ShaderNodeTree"),
    )

    assert [item.window_key for item in resolved] == ["main#area-10-20", "main#area-11-30"]


def test_open_window_targets_rejects_generated_real_key_collision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidates = (
        _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True),
        _candidate(window_pointer=11, area_pointer=30, tree_type="ShaderNodeTree", window_index=1),
    )

    def duplicate_window_key(*, logical_window_key: str, candidate: object) -> str:
        del candidate
        return f"{logical_window_key}#area-duplicate"

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: candidates)
    monkeypatch.setattr(area_targets, "_area_instance_window_key", duplicate_window_key)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))

    with pytest.raises(WebSessionError) as exc:
        windowing.open_window_targets(
            plugin_id="plugin.windowing.collision",
            client_key="client.collision",
            window_key="main",
            spec=spec,
            target=web.area_target(scope="same_type", tree_type="ShaderNodeTree"),
            default_root=tmp_path,
        )

    assert exc.value.code == "invalid_window_key"
    clear_web_window_records()


@pytest.mark.parametrize("auto_display_scale", [False, True])
def test_open_window_targets_reuse_does_not_open_new_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    auto_display_scale: bool,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidate = _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))
    plan = windowing._plan_window_open(
        windowing.WebWindowOpenOptions(
            plugin_id="plugin.windowing.reuse",
            client_key="client.reuse",
            logical_window_key=None,
            window_key="main",
            spec=spec,
            default_root=tmp_path,
            area_key=WebHostAreaKey(window_pointer=10, area_pointer=20),
            container_rect=WebHostPlacementRect(x=0.0, y=0.0, width=640.0, height=480.0),
        )
    )
    session = _session_from_request(plan.plan.session_request)
    record = replace(
        plan.plan.record,
        session_id=session.session_id,
        surface_id=session.surface_id,
        auto_display_scale=auto_display_scale,
    )
    get_web_window_registry().register(record)

    def fail_open(*_args: object, **_kwargs: object) -> WebWindowOpenResult:
        raise AssertionError("reuse should not create a new visible session")

    def get_session(_session_id: str) -> WebSessionInfo:
        return session

    def ensure_record_ready(_record: WebWindowRecord) -> None:
        return None

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: (candidate,))
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session", get_session)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary())
    monkeypatch.setattr("nexus_web.host.open_web_window_session", fail_open)
    monkeypatch.setattr("nexus_web.host.ensure_web_window_record_ready", ensure_record_ready)

    result = windowing.open_window_targets(
        plugin_id="plugin.windowing.reuse",
        client_key="client.reuse",
        window_key="main",
        spec=spec,
        target=web.area_target(scope="current", existing="reuse"),
        default_root=tmp_path,
    )

    assert len(result.instances) == 1
    assert result.instances[0].ok is True
    assert result.instances[0].action == "reused"
    assert result.instances[0].session is session
    retained = get_web_window_registry().list_records()[0]
    assert retained.auto_display_scale is auto_display_scale
    assert retained.rect == record.rect and retained.scale_factor == record.scale_factor
    clear_web_window_records()


def test_open_window_targets_reuse_requires_matching_area_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidate = _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))
    plan = windowing._plan_window_open(
        windowing.WebWindowOpenOptions(
            plugin_id="plugin.windowing.reuse_area_mismatch",
            client_key="client.reuse_area_mismatch",
            logical_window_key=None,
            window_key="main",
            spec=spec,
            default_root=tmp_path,
        )
    )
    session = _session_from_request(plan.plan.session_request)
    record = replace(plan.plan.record, session_id=session.session_id, surface_id=session.surface_id)
    get_web_window_registry().register(record)

    def fail_get_session(*_args: object, **_kwargs: object) -> WebSessionInfo | None:
        raise AssertionError("area mismatch should fail before session lookup")

    def fail_open(*_args: object, **_kwargs: object) -> WebWindowOpenResult:
        raise AssertionError("area mismatch should fail before visible session creation")

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: (candidate,))
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session", fail_get_session)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary())
    monkeypatch.setattr("nexus_web.host.open_web_window_session", fail_open)

    with pytest.raises(WebSessionError) as exc:
        windowing.open_window_targets(
            plugin_id="plugin.windowing.reuse_area_mismatch",
            client_key="client.reuse_area_mismatch",
            window_key="main",
            spec=spec,
            target=web.area_target(scope="current", existing="reuse"),
            default_root=tmp_path,
        )

    assert exc.value.code == "web_window_already_registered"
    clear_web_window_records()


def test_open_window_targets_reuse_requires_matching_logical_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidate = _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))
    plan = windowing._plan_window_open(
        windowing.WebWindowOpenOptions(
            plugin_id="plugin.windowing.reuse_logical_mismatch",
            client_key="client.reuse_logical_mismatch",
            logical_window_key="other",
            window_key="main",
            spec=spec,
            default_root=tmp_path,
            area_key=WebHostAreaKey(window_pointer=10, area_pointer=20),
            container_rect=WebHostPlacementRect(x=0.0, y=0.0, width=640.0, height=480.0),
        )
    )
    session = _session_from_request(plan.plan.session_request)
    record = replace(plan.plan.record, session_id=session.session_id, surface_id=session.surface_id)
    get_web_window_registry().register(record)

    def fail_get_session(*_args: object, **_kwargs: object) -> WebSessionInfo | None:
        raise AssertionError("logical mismatch should fail before session lookup")

    def fail_open(*_args: object, **_kwargs: object) -> WebWindowOpenResult:
        raise AssertionError("logical mismatch should fail before visible session creation")

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: (candidate,))
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session", fail_get_session)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary())
    monkeypatch.setattr("nexus_web.host.open_web_window_session", fail_open)

    with pytest.raises(WebSessionError) as exc:
        windowing.open_window_targets(
            plugin_id="plugin.windowing.reuse_logical_mismatch",
            client_key="client.reuse_logical_mismatch",
            window_key="main",
            spec=spec,
            target=web.area_target(scope="current", existing="reuse"),
            default_root=tmp_path,
        )

    assert exc.value.code == "web_window_already_registered"
    clear_web_window_records()


def test_open_window_targets_slot_preflight_fails_before_opening(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    candidates = (
        _candidate(window_pointer=10, area_pointer=20, tree_type="ShaderNodeTree", is_current=True),
        _candidate(window_pointer=11, area_pointer=30, tree_type="ShaderNodeTree", window_index=1),
    )
    opened = 0

    def open_session(*_args: object, **_kwargs: object) -> WebWindowOpenResult:
        nonlocal opened
        opened += 1
        raise AssertionError("slot preflight should fail before visible session creation")

    monkeypatch.setattr("nexus_web.backend.list_area_candidates", lambda: candidates)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary(max_slots=1))
    monkeypatch.setattr("nexus_web.host.open_web_window_session", open_session)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))

    with pytest.raises(WebSessionError) as exc:
        windowing.open_window_targets(
            plugin_id="plugin.windowing.slots",
            client_key="client.slots",
            window_key="main",
            spec=spec,
            target=web.area_target(scope="same_type", tree_type="ShaderNodeTree"),
            default_root=tmp_path,
        )

    assert exc.value.code == "slot_limit_reached"
    assert opened == 0
    clear_web_window_records()


def test_close_windows_closes_only_matching_client_logical_group(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))

    records: list[WebWindowRecord] = []
    for client_key, logical_key, window_key, session_id in (
        ("client.group", "main", "main#area-a", "session-a"),
        ("client.group", "main-other", "main#area-b", "session-b"),
        ("client.other", "main", "main#area-other", "session-other"),
    ):
        plan = plan_web_window_session(
            plugin_id="plugin.windowing.close_group",
            client_key=client_key,
            logical_window_key=logical_key,
            window_key=window_key,
            spec=spec,
            default_root=tmp_path,
        )
        record = replace(plan.record, session_id=session_id, surface_id=f"surface-{session_id}")
        records.append(record)
        get_web_window_registry().register(record)

    closed_keys: list[str] = []

    def close_web_window(**kwargs: object) -> WebHostLifecycleResult:
        window_key = str(kwargs["window_key"])
        closed_keys.append(window_key)
        record = get_web_window_registry().get(
            plugin_id=str(kwargs["plugin_id"]),
            window_key=window_key,
        )
        assert record is not None
        return WebHostLifecycleResult(
            reason=str(kwargs.get("reason", "window_close")),
            closed_records=(record,),
            closed_session_ids=(record.session_id or "",),
        )

    monkeypatch.setattr("nexus_web.host.close_web_window", close_web_window)

    result = windowing.close_windows(
        plugin_id="plugin.windowing.close_group",
        client_key="client.group",
        logical_window_key="main",
    )

    assert result.logical_window_key == "main"
    assert [item.window_key for item in result.instances] == ["main#area-a"]
    assert [item.ok for item in result.instances] == [True]
    assert [item.closed for item in result.instances] == [True]
    assert closed_keys == ["main#area-a"]
    assert records[1].window_key not in closed_keys
    assert records[2].window_key not in closed_keys
    clear_web_window_records()


def test_close_windows_reports_empty_group_without_prefix_matching(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    _write_page(tmp_path)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80)))
    plan = plan_web_window_session(
        plugin_id="plugin.windowing.close_empty",
        client_key="client.close_empty",
        logical_window_key="main-extra",
        window_key="main-extra#area-a",
        spec=spec,
        default_root=tmp_path,
    )
    get_web_window_registry().register(replace(plan.record, session_id="session-a", surface_id="surface-a"))

    def fail_close(**_kwargs: object) -> WebHostLifecycleResult:
        raise AssertionError("close_windows must not prefix-match logical keys")

    monkeypatch.setattr("nexus_web.host.close_web_window", fail_close)

    result = windowing.close_windows(
        plugin_id="plugin.windowing.close_empty",
        client_key="client.close_empty",
        logical_window_key="main",
    )

    assert result.logical_window_key == "main"
    assert result.instances == ()
    clear_web_window_records()


@pytest.mark.parametrize("multi_target", [False, True])
def test_open_route_keeps_scale_intent_through_provider_and_reopen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, multi_target: bool
) -> None:
    from nexus_web.host.window import display_scale, visible_session
    from nexus_web.provider import codec, local_endpoint

    _write_page(tmp_path)
    registry = WebWindowRegistry()
    scale_state = display_scale.WebHostDisplayScaleState()
    sessions: dict[str, WebSessionInfo] = {}
    sizes: list[float] = []
    source_scales = {10: 1.6, 11: 1.25}

    class Provider:
        def call(self, operation: str, payload: object = ()) -> object:
            status, result = local_endpoint._invoke_local_provider(operation, codec.encode_neutral(payload))
            assert status == "ok", result
            return codec.decode_neutral(result)

    class Runtime:
        def create_visible_session(self, request: WebSessionRequest) -> WebSessionInfo:
            session = _session_from_request(request, session_id=f"session-{len(sessions)}")
            sessions[session.session_id] = session
            return session

        def close_session(self, session_id: str) -> WebSessionInfo:
            return replace(sessions[session_id], status=WebSessionStatus.CLOSED)

    def open_session(plan: WebWindowSessionPlan, **kwargs: object) -> WebWindowOpenResult:
        sizes.append(plan.session_request.scale_factor)
        return visible_session.open_web_window_session(
            plan,
            registry=registry,
            runtime=Runtime(),
            register_loop=False,
            container_rect=cast(WebHostPlacementRect | None, kwargs.get("container_rect")),
        )

    def no_timer(**_kwargs: object) -> None:
        return None

    def scale_source(*, window_pointer: int | None) -> float:
        assert window_pointer is not None
        return source_scales[window_pointer]

    provider = Provider()
    monkeypatch.setattr("nexus_web.provider.require_current_provider", lambda: provider)
    monkeypatch.setattr("nexus_web.host.get_web_window_registry", lambda: registry)
    monkeypatch.setattr(display_scale, "_process_display_scale_state", scale_state)
    monkeypatch.setattr(display_scale, "ensure_web_host_display_scale_watcher", no_timer)
    monkeypatch.setattr("nexus_web.backend.current_web_window_display_scale", scale_source)
    monkeypatch.setattr("nexus_web.host.open_web_window_session", open_session)
    monkeypatch.setattr(
        "nexus_web.backend.list_area_candidates",
        lambda: (
            _candidate(window_pointer=10, area_pointer=20, tree_type=None, is_current=True),
            _candidate(window_pointer=11, area_pointer=30, tree_type=None, window_index=1),
        ),
    )
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session_summary", lambda: _summary())
    spec = web.window(web.local_app("index.html"), size=web.window_size((300, 200)))
    for multiplier in (1.25, 0.75):
        if multi_target:
            opened = windowing.open_window_targets(
                plugin_id="plugin.scale",
                client_key="client.scale",
                window_key="scale",
                spec=spec,
                target=web.area_target(scope="same_type"),
                default_root=tmp_path,
                display_scale_multiplier=multiplier,
            )
            assert all(item.ok for item in opened.instances)
        else:
            windowing.open_window_with_options(
                windowing.WebWindowOpenOptions(
                    logical_window_key=None,
                    plugin_id="plugin.scale",
                    client_key="client.scale",
                    window_key="scale",
                    spec=spec,
                    default_root=tmp_path,
                    area_key=(10, 20),
                    container_rect=(0, 0, 900, 700),
                    display_scale_multiplier=multiplier,
                )
            )
        records = registry.list_records()
        assert len(records) == (2 if multi_target else 1)
        for record in records:
            assert record.auto_display_scale and record.area_key is not None
            assert record.scale_factor == pytest.approx(source_scales[record.area_key.window_pointer] * multiplier)
            assert record.session_id is not None
            assert scale_state.multipliers[record.session_id] == multiplier
        # The real watcher must see the same target as first-frame planning.
        for now in (0.0, 1.0, 2.0):
            assert (
                display_scale.sync_auto_display_scale_windows(
                    registry=registry,
                    scale_for_window=lambda pointer: source_scales[cast(int, pointer)],
                    geometry_port=display_scale.GatewayWebHostDisplayScaleGeometryPort(),
                    pending=scale_state.pending,
                    multipliers=scale_state.multipliers,
                    now_monotonic=now,
                )
                == 0
            )
        for record in records:
            registry.close(plugin_id=record.plugin_id, window_key=record.window_key)
        display_scale.sync_auto_display_scale_windows(
            registry=registry,
            scale_for_window=lambda _pointer: 1.0,
            geometry_port=display_scale.GatewayWebHostDisplayScaleGeometryPort(),
            pending=scale_state.pending,
            multipliers=scale_state.multipliers,
            now_monotonic=3.0,
        )
        assert not scale_state.pending and not scale_state.multipliers
    assert len(sizes) == (4 if multi_target else 2)


@pytest.mark.parametrize("declared", [False, True])
@pytest.mark.parametrize("intent", [None, False, True])
def test_provider_resize_intent_preserves_legacy_behavior(declared: bool, intent: bool | None) -> None:
    from nexus_web.provider.codec import decode_neutral, encode_neutral
    from nexus_web.provider.local_endpoint import _edge_resize_intent

    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80), resizable=declared))
    payload: dict[str, object] = {"spec": spec}
    if intent is not None:
        payload["edge_resize"] = intent
    decoded = cast(dict[str, object], decode_neutral(encode_neutral(payload)))
    if intent is not None and intent != declared:
        with pytest.raises(WebSessionError):
            _edge_resize_intent(decoded)
    else:
        assert _edge_resize_intent(decoded) is (intent is True)


@pytest.mark.parametrize("intent", [1, "true", None])
def test_provider_resize_intent_requires_boolean(intent: object) -> None:
    from nexus_web.provider.local_endpoint import _edge_resize_intent

    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80), resizable=True))
    with pytest.raises(RuntimeError):
        _edge_resize_intent({"spec": spec, "edge_resize": intent})
