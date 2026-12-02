from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web import web
from nexus_web.contracts.session import WebSessionRequest, WebSessionStatus
from nexus_web.contracts.window import WebWindowSpec
from nexus_web.host import (
    WebHostAreaKey,
    WebHostDrawLoopState,
    WebHostKeyboardLedger,
    WebHostLifecycleHookState,
    WebHostLifecycleIntent,
    WebHostLifecycleResult,
    WebHostPointerState,
    WebWindowRegistry,
    close_web_window,
    get_web_host_draw_loop_state,
    hit_test_web_host_pointer,
    open_web_window_session,
    plan_web_window_session,
    register_web_host_draw_loop,
    shutdown_web_host,
    sync_web_host_lifecycle,
    unregister_web_host_draw_loop,
)
from nexus_web.host.draw_loop import boost_web_host_event_pump
from nexus_web.host.input.cleanup import WebHostInputDependencies
from nexus_web.host.input.pointer import PointerPressTransaction, PointerSequenceOwner, PointerSequenceOwnerKind
from nexus_web.host.lifecycle import install_web_host_lifecycle_hooks, uninstall_web_host_lifecycle_hooks
from nexus_web.host.lifecycle import runtime as host_lifecycle
from nexus_web.host.lifecycle import warmup as host_warmup
from nexus_web.host.window.area_lifecycle import visible_web_host_records
from nexus_web.runtime.input.protocol import WEB_POINTER_BUTTON_LEFT, WebPointerInputKind
from nexus_web.runtime.source.resource_resolver import list_web_resource_roots
from nexus_web.sharing import shared_slot_key
from qa.tests.runtime._runtime_fixtures import _controller, _FakeServices, _RecordingLauncher
from qa.tests.runtime.host._host_fakes import (
    _FakeLoopBackend,
    _FakeLoopRuntime,
    _FakeVisibleRuntime,
    _session_from_request,
)


def test_close_web_window_releases_session_record_and_loop(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="close",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    opened = open_web_window_session(
        plan,
        registry=registry,
        runtime=_FakeVisibleRuntime(),
        register_loop=False,
    )
    runtime = _FakeLoopRuntime((opened.session,))
    backend = _FakeLoopBackend(area_key=area_key)
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)

    result = close_web_window(
        plugin_id="plugin.host",
        window_key="close",
        registry=registry,
        runtime=runtime,
        loop_backend=backend,
        draw_loop_state=state,
    )

    assert result.closed_session_ids == ("session-main",)
    assert runtime.closed_session_ids == ["session-main"]
    assert registry.get(plugin_id="plugin.host", window_key="close") is None
    assert state.draw_handlers == {}
    assert state.timer_registered is False
    assert list_web_resource_roots() == ()


def test_close_web_window_removes_unbound_record_and_local_input(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="close-unbound",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    record = registry.register(plan.record)
    pointer_state = WebHostPointerState(
        focused_session_id="session-pending",
        focused_window_key=(record.plugin_id, record.window_key),
    )
    keyboard_ledger = WebHostKeyboardLedger(pressed_keys={"session-pending": frozenset({"a"})})
    runtime = _FakeLoopRuntime(())

    result = close_web_window(
        plugin_id=record.plugin_id,
        window_key=record.window_key,
        registry=registry,
        runtime=runtime,
        input_dependencies=WebHostInputDependencies(
            pointer_state=pointer_state,
            keyboard_ledger=keyboard_ledger,
        ),
    )

    assert result.closed_records == (record,)
    assert result.closed_session_ids == ()
    assert runtime.closed_session_ids == []
    assert registry.list_records() == ()
    assert pointer_state.focused_session_id is None
    assert pointer_state.focused_window_key is None
    assert keyboard_ledger.pressed_keys == {}


@pytest.mark.parametrize("default_runtime", (False, True))
def test_close_web_window_resolves_shared_loop_before_cleanup_only_unregister(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, default_runtime: bool
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="close-with-pending-cleanup",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    opened = open_web_window_session(
        plan,
        registry=registry,
        runtime=_FakeVisibleRuntime(),
        register_loop=False,
    )
    runtime = _FakeLoopRuntime((opened.session,))
    runtime.lifecycle_draw_needed = True
    backend = _FakeLoopBackend(area_key=area_key)
    state = register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry)
    if default_runtime:
        state.runtime = None
        monkeypatch.setattr(host_lifecycle, "GatewayWebHostLoopPort", lambda: runtime)

    close_web_window(
        plugin_id="plugin.host",
        window_key="close-with-pending-cleanup",
        registry=registry,
        runtime=runtime,
        loop_backend=backend,
    )

    assert state.draw_handlers
    assert state.timer_registered is True

    runtime.lifecycle_draw_needed = False
    unregister_web_host_draw_loop(backend=backend)


def test_close_web_window_keeps_record_when_session_close_fails(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="close-fails",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    opened = open_web_window_session(
        plan,
        registry=registry,
        runtime=_FakeVisibleRuntime(),
        register_loop=False,
    )
    runtime = _FakeLoopRuntime((opened.session,))
    runtime.fail_close_session_ids.add("session-main")
    pointer_state = WebHostPointerState(
        active_owner=PointerSequenceOwner(
            kind=PointerSequenceOwnerKind.WEB,
            session_id="session-main",
            window_key=(opened.record.plugin_id, opened.record.window_key),
            area_key=opened.record.area_key,
        ),
        active_presses={
            WEB_POINTER_BUTTON_LEFT: PointerPressTransaction(
                click_count=2,
                down_x=10.0,
                down_y=10.0,
                web_down_delivered=True,
            )
        },
        focused_session_id="session-main",
        focused_window_key=(opened.record.plugin_id, opened.record.window_key),
    )
    keyboard_ledger = WebHostKeyboardLedger(pressed_keys={"session-main": frozenset({"a"})})

    result = close_web_window(
        plugin_id="plugin.host",
        window_key="close-fails",
        registry=registry,
        runtime=runtime,
        input_dependencies=WebHostInputDependencies(
            pointer_runtime=runtime,
            pointer_state=pointer_state,
            keyboard_runtime=runtime,
            keyboard_ledger=keyboard_ledger,
        ),
    )

    assert result.closed_records == ()
    assert result.failed_session_ids == ("session-main",)
    assert [command.kind for _session_id, command in runtime.pointer_commands] == [
        WebPointerInputKind.UP,
        WebPointerInputKind.LEAVE,
    ]
    assert keyboard_ledger.pressed_keys == {}
    assert pointer_state.active_owner is not None
    assert pointer_state.active_owner.kind == PointerSequenceOwnerKind.CONSUMED
    assert pointer_state.focused_session_id is None
    assert registry.get(plugin_id="plugin.host", window_key="close-fails") == replace(
        opened.record,
        session_id="session-main",
        surface_id="surface-main",
    )
    assert list_web_resource_roots() != ()


@pytest.mark.parametrize("hidden", (False, True))
def test_sync_lifecycle_closes_windows_when_area_disappears(tmp_path: Path, hidden: bool) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="area-gone",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="area-gone",
        session_id="session-area-gone",
        surface_id="surface-session-area-gone",
    )
    record = registry.get(plugin_id="plugin.host", window_key="area-gone")
    assert record is not None
    registry.set_hidden(record, hidden)
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-area-gone"),))
    backend = _FakeLoopBackend(area_key=area_key)
    backend.live_area_keys = ()

    result = sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)

    assert result.closed_session_ids == ("session-area-gone",)
    assert runtime.closed_session_ids == ["session-area-gone"]
    assert registry.list_records() == ()


@pytest.mark.parametrize("fullscreen", (False, True))
def test_sync_lifecycle_preserves_hidden_source_until_native_window_closes(tmp_path: Path, fullscreen: bool) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    source_area = WebHostAreaKey(window_pointer=10, area_pointer=20)
    other_area = WebHostAreaKey(window_pointer=10, area_pointer=30)
    surviving_area = WebHostAreaKey(window_pointer=11, area_pointer=40)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="hidden-source",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=source_area,
    )
    registry = WebWindowRegistry()
    opened = open_web_window_session(plan, registry=registry, runtime=_FakeVisibleRuntime(), register_loop=False)
    registry.set_hidden(opened.record, True)
    surviving_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="surviving",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=surviving_area,
    )
    registry.register(surviving_plan.record)
    surviving_record = registry.bind_session(
        plugin_id="plugin.host", window_key="surviving", session_id="session-surviving", surface_id="surface-surviving"
    )
    surviving_session = _session_from_request(surviving_plan.session_request, session_id="session-surviving")
    runtime = _FakeLoopRuntime((opened.session, surviving_session))
    backend = _FakeLoopBackend(area_key=source_area)
    backend.live_area_keys = (source_area, other_area, surviving_area)
    backend.area_space_pointers = {source_area: (101,), other_area: (202,)}
    sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)

    backend.live_area_keys = (other_area, surviving_area)
    backend.fullscreen_window_pointers = {10} if fullscreen else set()
    retained = sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)
    assert retained.closed_records == ()
    assert runtime.closed_session_ids == []
    assert registry.list_records()[0].hidden

    backend.live_area_keys = (source_area, other_area, surviving_area)
    backend.fullscreen_window_pointers.clear()
    registry.set_hidden(registry.list_records()[0], False)
    restored = sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)
    assert restored.closed_records == ()
    assert visible_web_host_records(registry)[0].session_id == opened.session.session_id
    registry.set_hidden(registry.list_records()[0], True)

    backend.live_area_keys = (other_area, surviving_area)
    backend.fullscreen_window_pointers = {10} if fullscreen else set()
    assert sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend).closed_records == ()
    backend.live_area_keys = (surviving_area,)
    backend.fullscreen_window_pointers.clear()
    runtime.fail_close_session_ids.add(opened.session.session_id)
    failed = sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)
    assert failed.failed_session_ids == (opened.session.session_id,)
    assert registry.list_records()[0].hidden
    assert list_web_resource_roots() != ()

    runtime.fail_close_session_ids.clear()
    closed = sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)
    assert closed.closed_session_ids == (opened.session.session_id,)
    assert runtime.closed_session_ids == [opened.session.session_id, opened.session.session_id]
    assert registry.list_records() == (surviving_record,)
    assert visible_web_host_records(registry) == (surviving_record,)
    assert runtime.sessions[1] == surviving_session
    assert list_web_resource_roots() == ()


def test_sync_lifecycle_preserves_sessions_across_full_area_and_restore(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    target_area = WebHostAreaKey(window_pointer=10, area_pointer=20)
    other_area = WebHostAreaKey(window_pointer=10, area_pointer=30)
    separate_window_area = WebHostAreaKey(window_pointer=11, area_pointer=50)
    fullscreen_area = WebHostAreaKey(window_pointer=10, area_pointer=40)
    registry = WebWindowRegistry()
    requests: list[tuple[WebSessionRequest, str]] = []
    for window_key, area_key, session_id in (
        ("target", target_area, "session-target"),
        ("other", other_area, "session-other"),
        ("separate-window", separate_window_area, "session-separate-window"),
    ):
        plan = plan_web_window_session(
            plugin_id="plugin.host",
            client_key="client.host",
            window_key=window_key,
            spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
            default_root=tmp_path,
            area_key=area_key,
        )
        requests.append((plan.session_request, session_id))
        registry.register(plan.record)
        registry.bind_session(
            plugin_id="plugin.host",
            window_key=window_key,
            session_id=session_id,
            surface_id=f"surface-{session_id}",
        )
    runtime = _FakeLoopRuntime(
        tuple(_session_from_request(request, session_id=session_id) for request, session_id in requests)
    )
    dependencies = WebHostInputDependencies(
        pointer_runtime=runtime,
        pointer_state=WebHostPointerState(),
        keyboard_runtime=runtime,
        keyboard_ledger=WebHostKeyboardLedger(),
    )
    backend = _FakeLoopBackend(area_key=target_area)
    backend.live_area_keys = (target_area, other_area, separate_window_area)
    backend.area_space_pointers = {
        target_area: (101,),
        other_area: (202,),
        separate_window_area: (303,),
    }
    sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend, input_dependencies=dependencies)

    backend.area_key = fullscreen_area
    backend.live_area_keys = (fullscreen_area, separate_window_area)
    backend.fullscreen_window_pointers = {10}
    backend.area_space_pointers = {fullscreen_area: (999, 101), separate_window_area: (303,)}
    maximized = sync_web_host_lifecycle(
        registry=registry, runtime=runtime, backend=backend, input_dependencies=dependencies
    )

    assert maximized.closed_session_ids == ()
    maximized_target = registry.get(plugin_id="plugin.host", window_key="target")
    maximized_other = registry.get(plugin_id="plugin.host", window_key="other")
    maximized_separate = registry.get(plugin_id="plugin.host", window_key="separate-window")
    assert maximized_target is not None and maximized_target.area_key == fullscreen_area
    assert maximized_other is not None and maximized_other.area_key == other_area
    assert maximized_separate is not None and maximized_separate.area_key == separate_window_area
    assert [record.window_key for record in visible_web_host_records(registry)] == ["target", "separate-window"]
    assert runtime.closed_session_ids == []

    # Blender may reuse the same temporary Area shell when the user switches
    # directly to maximizing another editor before the normal layout is observed.
    registry.focus(plugin_id="plugin.host", window_key="target")
    backend.area_space_pointers = {fullscreen_area: (999, 202), separate_window_area: (303,)}
    switched = sync_web_host_lifecycle(
        registry=registry, runtime=runtime, backend=backend, input_dependencies=dependencies
    )

    assert switched.closed_session_ids == ()
    switched_target = registry.get(plugin_id="plugin.host", window_key="target")
    switched_other = registry.get(plugin_id="plugin.host", window_key="other")
    assert switched_target is not None and switched_target.area_key == fullscreen_area
    assert switched_other is not None and switched_other.area_key == fullscreen_area
    assert [record.window_key for record in visible_web_host_records(registry)] == [
        "other",
        "separate-window",
    ]
    hit = hit_test_web_host_pointer(
        area_key=fullscreen_area,
        x=10.0,
        y=10.0,
        registry=registry,
        runtime=runtime,
    )
    assert hit is not None and hit.record.window_key == "other"
    assert runtime.closed_session_ids == []

    backend.area_key = target_area
    backend.live_area_keys = (target_area, other_area, separate_window_area)
    backend.fullscreen_window_pointers.clear()
    backend.area_space_pointers = {
        target_area: (101,),
        other_area: (202,),
        separate_window_area: (303,),
    }
    restored = sync_web_host_lifecycle(
        registry=registry, runtime=runtime, backend=backend, input_dependencies=dependencies
    )

    assert restored.closed_session_ids == ()
    restored_target = registry.get(plugin_id="plugin.host", window_key="target")
    assert restored_target is not None and restored_target.area_key == target_area
    assert {record.window_key for record in visible_web_host_records(registry)} == {
        "target",
        "other",
        "separate-window",
    }
    assert {record.session_id for record in registry.list_records()} == {
        "session-target",
        "session-other",
        "session-separate-window",
    }
    assert runtime.closed_session_ids == []


def test_full_area_replacement_uses_the_new_session_area_lineage(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    original_area = WebHostAreaKey(window_pointer=10, area_pointer=20)
    replacement_origin_area = WebHostAreaKey(window_pointer=10, area_pointer=30)
    fullscreen_area = WebHostAreaKey(window_pointer=10, area_pointer=40)
    original_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="replace-during-full-area",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=original_area,
    )
    replacement_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="replace-during-full-area",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=fullscreen_area,
    )
    registry = WebWindowRegistry()
    registry.register(original_plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="replace-during-full-area",
        session_id="session-before-replace",
        surface_id="surface-before-replace",
    )
    runtime = _FakeLoopRuntime(
        (
            _session_from_request(original_plan.session_request, session_id="session-before-replace"),
            _session_from_request(replacement_plan.session_request, session_id="session-after-replace"),
        )
    )
    backend = _FakeLoopBackend(area_key=original_area)
    backend.live_area_keys = (original_area, replacement_origin_area)
    backend.area_space_pointers = {original_area: (101,), replacement_origin_area: (303,)}
    sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)

    backend.area_key = fullscreen_area
    backend.live_area_keys = (fullscreen_area,)
    backend.fullscreen_window_pointers = {10}
    backend.area_space_pointers = {fullscreen_area: (303,)}
    sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)
    assert visible_web_host_records(registry) == ()

    registry.close(plugin_id="plugin.host", window_key="replace-during-full-area")
    registry.register(replacement_plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="replace-during-full-area",
        session_id="session-after-replace",
        surface_id="surface-after-replace",
    )
    sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)

    backend.area_key = replacement_origin_area
    backend.live_area_keys = (original_area, replacement_origin_area)
    backend.fullscreen_window_pointers.clear()
    backend.area_space_pointers = {original_area: (101,), replacement_origin_area: (303,)}
    sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)

    replaced = registry.get(plugin_id="plugin.host", window_key="replace-during-full-area")
    assert replaced is not None and replaced.session_id == "session-after-replace"
    assert replaced.area_key == replacement_origin_area
    assert runtime.closed_session_ids == []


def test_sync_lifecycle_detaches_terminal_sessions_after_helper_crash(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="helper-crash",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="helper-crash",
        session_id="session-helper-crash",
        surface_id="surface-session-helper-crash",
    )
    runtime = _FakeLoopRuntime(
        (
            _session_from_request(
                plan.session_request,
                session_id="session-helper-crash",
                status=WebSessionStatus.ERROR,
            ),
        )
    )
    backend = _FakeLoopBackend(area_key=area_key)

    result = sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)

    assert tuple(record.session_id for record in result.detached_records) == ("session-helper-crash",)
    assert runtime.closed_session_ids == []
    assert registry.list_records() == ()


def test_shutdown_web_host_closes_records_tears_down_runtime_and_unregisters_loop(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="shutdown",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="shutdown",
        session_id="session-shutdown",
        surface_id="surface-session-shutdown",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-shutdown"),))
    backend = _FakeLoopBackend(area_key=area_key)
    draw_state = WebHostDrawLoopState()
    lifecycle_state = WebHostLifecycleHookState()
    pointer_state = WebHostPointerState(
        active_owner=PointerSequenceOwner(
            kind=PointerSequenceOwnerKind.WINDOW_DRAG,
            session_id="session-shutdown",
            window_key=("plugin.host", "shutdown"),
            area_key=area_key,
        ),
        active_presses={
            WEB_POINTER_BUTTON_LEFT: PointerPressTransaction(
                click_count=1,
                down_x=10.0,
                down_y=10.0,
            )
        },
        hover_session_id="session-shutdown",
        hover_window_key=("plugin.host", "shutdown"),
        focused_session_id="session-shutdown",
        focused_window_key=("plugin.host", "shutdown"),
    )
    keyboard_ledger = WebHostKeyboardLedger(pressed_keys={"session-shutdown": frozenset({"a"})})
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=draw_state)

    result = shutdown_web_host(
        reason="extension_unload",
        intent=WebHostLifecycleIntent.EXTENSION_EXIT,
        registry=registry,
        runtime=runtime,
        loop_backend=backend,
        draw_loop_state=draw_state,
        lifecycle_state=lifecycle_state,
        input_dependencies=WebHostInputDependencies(
            pointer_state=pointer_state,
            keyboard_ledger=keyboard_ledger,
        ),
    )

    assert result.closed_session_ids == ("session-shutdown",)
    assert result.teardown_requested is True
    assert result.teardown_failed is False
    assert runtime.teardown_calls == 1
    assert registry.list_records() == ()
    assert pointer_state.active_owner is None
    assert pointer_state.active_presses == {}
    assert pointer_state.hover_session_id is None
    assert pointer_state.focused_session_id is None
    assert keyboard_ledger.pressed_keys == {}
    assert runtime.pointer_commands == []
    assert runtime.keyboard_commands == []
    assert draw_state.draw_handlers == {}
    assert draw_state.timer_registered is False


def test_lifecycle_hooks_close_on_file_load_and_uninstall(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="file-load",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="file-load",
        session_id="session-file-load",
        surface_id="surface-session-file-load",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-file-load"),))
    backend = _FakeLoopBackend(area_key=area_key)
    state = WebHostLifecycleHookState()
    warmup_schedule_flags: list[bool] = []
    services = _FakeServices()
    services.blocker_codes = ()
    loop = get_web_host_draw_loop_state()
    loop.downloader = _controller(tmp_path, _RecordingLauncher(), services)

    def refresh_policy_for_test(*, schedule_start: bool = False) -> object:
        warmup_schedule_flags.append(schedule_start)
        return object()

    monkeypatch.setattr(host_warmup, "refresh_web_host_runtime_policy_after_file_load", refresh_policy_for_test)

    install_web_host_lifecycle_hooks(backend=backend, runtime=runtime, registry=registry, state=state)

    assert len(backend.app_handlers["load_pre"]) == 1
    assert len(backend.app_handlers["load_post"]) == 1
    assert len(backend.app_handlers["load_post_fail"]) == 1
    assert len(backend.app_handlers["exit_pre"]) == 1
    assert backend.app_handler_persistent["load_pre"] == [True]
    assert backend.app_handler_persistent["load_post"] == [True]
    assert backend.app_handler_persistent["load_post_fail"] == [True]
    assert backend.app_handler_persistent["exit_pre"] == [True]
    backend.app_handlers["load_pre"][0]()
    assert runtime.closed_session_ids == ["session-file-load"]
    assert runtime.prepare_for_file_switch_calls == 1
    assert runtime.teardown_calls == 0
    assert runtime.lifecycle_events[:2] == ["prepare_for_file_switch", "close:session-file-load"]
    assert registry.list_records() == ()
    file_switch_result = state.last_result
    assert file_switch_result is not None
    assert file_switch_result.intent == WebHostLifecycleIntent.FILE_SWITCH
    assert file_switch_result.helper_preserved is True

    runtime.lifecycle_draw_needed = True
    backend.app_handlers["load_post"][0]()
    file_post_result = state.last_result
    assert file_post_result is not None
    assert file_post_result.intent == WebHostLifecycleIntent.FILE_SWITCH_POST
    assert warmup_schedule_flags == [False]
    assert loop.timer_callback is not None and loop.draw_callback is not None
    assert loop.timer_callback() is not None
    assert backend.redraw_area_key_calls[-1] is None
    assert runtime.lifecycle_draw_advances == 0
    backend.fail_redraw = True
    assert loop.timer_callback() is not None
    backend.fail_redraw = False
    loop.draw_callback()
    assert runtime.lifecycle_draw_advances == 1
    runtime.lifecycle_draw_needed = False
    assert loop.timer_callback() is None
    assert not loop.draw_handlers

    backend.app_handlers["load_post_fail"][0]()
    file_post_fail_result = state.last_result
    assert file_post_fail_result is not None
    assert file_post_fail_result.intent == WebHostLifecycleIntent.FILE_SWITCH_FAILED
    assert warmup_schedule_flags == [False, False]
    assert not loop.timer_registered

    state.last_result = WebHostLifecycleResult(
        reason="file_load",
        intent=WebHostLifecycleIntent.FILE_SWITCH,
        helper_preserved=False,
        teardown_requested=True,
    )
    services.blocker_codes = ("runtime_package_missing",)
    backend.app_handlers["load_post"][0]()
    assert warmup_schedule_flags == [False, False, True]
    assert loop.timer_registered
    assert loop.downloader.has_active_work()

    backend.app_handlers["exit_pre"][0]()
    assert runtime.teardown_calls == 1

    uninstall_web_host_lifecycle_hooks(backend=backend, state=state)

    assert backend.app_handlers["load_pre"] == []
    assert backend.app_handlers["load_post"] == []
    assert backend.app_handlers["load_post_fail"] == []
    assert backend.app_handlers["exit_pre"] == []


def test_file_load_invalidates_old_pump_callbacks() -> None:
    runtime = _FakeLoopRuntime(())
    runtime.lifecycle_draw_needed = True
    backend = _FakeLoopBackend()
    registry = WebWindowRegistry()
    loop = register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry)
    boost_web_host_event_pump(state=loop)
    old_timer, old_kick = backend.timer_callbacks
    install_web_host_lifecycle_hooks(
        backend=backend, runtime=runtime, registry=registry, state=WebHostLifecycleHookState()
    )
    backend.fail_timer_query = True
    backend.app_handlers["load_pre"][0]()
    backend.fail_timer_query = False
    backend.app_handlers["load_post"][0]()
    boost_web_host_event_pump(state=loop)
    assert loop.timer_callback is not None and loop.timer_callback is not old_timer
    new_kick = loop.pump_kick_callback
    assert new_kick is not None and new_kick is not old_kick
    assert old_timer() is None
    assert old_kick() is None
    assert loop.pump_kick_callback is new_kick
    assert loop.timer_callback() is not None


def test_lifecycle_hook_install_allows_blender_without_exit_pre(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _FakeLoopBackend()
    append_app_handler: Callable[..., Callable[..., None] | None] = backend.append_app_handler

    def append_available_handler(
        handler_name: str,
        callback: Callable[..., None],
        *,
        persistent: bool = False,
    ) -> Callable[..., None] | None:
        if handler_name == "exit_pre":
            backend.app_handler_events.append("append:exit_pre")
            return None
        return append_app_handler(handler_name, callback, persistent=persistent)

    monkeypatch.setattr(backend, "append_app_handler", append_available_handler)
    state = WebHostLifecycleHookState()

    install_web_host_lifecycle_hooks(backend=backend, state=state)

    assert state.load_pre_handler is not None
    assert state.load_post_handler is not None
    assert state.load_post_fail_handler is not None
    assert state.exit_pre_handler is None
    assert backend.app_handlers.get("exit_pre", []) == []

    uninstall_web_host_lifecycle_hooks(backend=backend, state=state)
    assert all(not callbacks for callbacks in backend.app_handlers.values())


@pytest.mark.parametrize(
    ("failing_handler", "expected_events"),
    (
        ("load_pre", ["append:load_pre"]),
        ("load_post", ["append:load_pre", "append:load_post", "remove:load_pre"]),
        (
            "load_post_fail",
            [
                "append:load_pre",
                "append:load_post",
                "append:load_post_fail",
                "remove:load_post",
                "remove:load_pre",
            ],
        ),
        (
            "exit_pre",
            [
                "append:load_pre",
                "append:load_post",
                "append:load_post_fail",
                "append:exit_pre",
                "remove:load_post_fail",
                "remove:load_post",
                "remove:load_pre",
            ],
        ),
    ),
)
def test_lifecycle_hook_install_failure_rolls_back_in_reverse_order(
    failing_handler: str,
    expected_events: list[str],
) -> None:
    backend = _FakeLoopBackend()
    backend.fail_app_handler_append = failing_handler
    state = WebHostLifecycleHookState()

    with pytest.raises(RuntimeError, match=f"append failed: {failing_handler}"):
        install_web_host_lifecycle_hooks(backend=backend, state=state)

    assert backend.app_handler_events == expected_events
    assert all(not callbacks for callbacks in backend.app_handlers.values())


def test_lifecycle_hook_install_keeps_failed_rollback_handler_for_retry() -> None:
    backend = _FakeLoopBackend()
    backend.fail_app_handler_append = "load_post"
    backend.fail_app_handler_remove = "load_pre"
    state = WebHostLifecycleHookState()

    with pytest.raises(RuntimeError, match="append failed: load_post"):
        install_web_host_lifecycle_hooks(backend=backend, state=state)

    assert state.load_pre_handler is not None
    backend.fail_app_handler_remove = None
    uninstall_web_host_lifecycle_hooks(backend=backend, state=state)
    assert state.load_pre_handler is None


def test_lifecycle_state_is_recovered_from_owner_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slots: dict[str, object] = {}

    def owned_state_for_test(
        *,
        namespace: str,
        name: str,
        factory: Callable[[], object],
        **_identity: object,
    ) -> object:
        key = shared_slot_key(namespace, name)
        if key not in slots:
            slots[key] = factory()
        return slots[key]

    monkeypatch.setattr(host_lifecycle, "get_or_create_owned_state", owned_state_for_test)
    backend = _FakeLoopBackend()
    runtime = _FakeLoopRuntime(())
    registry = WebWindowRegistry()

    state = install_web_host_lifecycle_hooks(backend=backend, runtime=runtime, registry=registry)
    assert host_lifecycle.get_web_host_lifecycle_state() is state
    assert slots[shared_slot_key("nexus_web.host", "lifecycle")] is state

    uninstall_web_host_lifecycle_hooks()

    assert backend.app_handlers["load_pre"] == []
    assert backend.app_handlers["load_post"] == []
    assert backend.app_handlers["load_post_fail"] == []
    assert backend.app_handlers["exit_pre"] == []
