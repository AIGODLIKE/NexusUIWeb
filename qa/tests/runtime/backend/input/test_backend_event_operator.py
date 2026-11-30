from __future__ import annotations

from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web import backend as blender_backend
from nexus_web.backend import (
    environment as backend_environment,
)
from nexus_web.backend.input import event_operator as backend_event_operator
from qa.tests.runtime.backend._backend_fixtures import (
    _FakeBpyEnvironment,
    _FakeContext,
    _FakeWindow,
    _OperatorWithModal,
    _reset_event_operator_globals,
)


def test_web_host_event_operator_uninstall_cancels_live_modal(monkeypatch: pytest.MonkeyPatch) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)
    calls: list[tuple[object, object]] = []

    def callback(context: object, event: object) -> set[str]:
        calls.append((context, event))
        return {"RUNNING_MODAL"}

    assert blender_backend.install_web_host_event_operator(callback) is True
    assert blender_backend.ensure_web_host_event_operator(10) is True
    assert env.ops.started == 1
    operator = cast(_OperatorWithModal, env.context.window_manager.modal_instances[0])

    assert operator.modal(env.context, object()) == {"RUNNING_MODAL"}
    assert len(calls) == 1

    blender_backend.uninstall_web_host_event_operator()

    assert env.utils.unregistered == env.utils.registered
    assert operator.modal(env.context, object()) == {"CANCELLED"}
    assert len(calls) == 1


def test_web_host_event_operator_retains_failed_class_cleanup_for_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)
    assert blender_backend.install_web_host_event_operator(lambda _context, _event: {"RUNNING_MODAL"}) is True
    operator_class = env.utils.registered[-1]
    unregister_class = env.utils.unregister_class

    def fail_unregister(_cls: type[object]) -> None:
        raise RuntimeError("event class cleanup failed")

    monkeypatch.setattr(env.utils, "unregister_class", fail_unregister)

    with pytest.raises(RuntimeError, match="event class cleanup failed"):
        blender_backend.uninstall_web_host_event_operator()

    runtime = backend_event_operator._runtime()
    assert runtime["operator_class"] is operator_class
    assert runtime["owner_token"] is not None
    assert runtime["enabled"] is False

    monkeypatch.setattr(env.utils, "unregister_class", unregister_class)
    blender_backend.uninstall_web_host_event_operator()

    assert runtime["operator_class"] is None
    assert runtime["owner_token"] is None
    assert env.utils.is_registered_class(operator_class) is False


def test_web_host_event_operator_runs_timer_only_while_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)
    should_run_timer = False

    def callback(_context: object, _event: object) -> set[str]:
        return {"RUNNING_MODAL"}

    def timer_requested(window_pointer: int) -> bool:
        assert window_pointer == 10
        return should_run_timer

    assert (
        backend_event_operator.install_web_host_event_operator(
            callback,
            should_run_timer=timer_requested,
        )
        is True
    )
    assert blender_backend.ensure_web_host_event_operator(10) is True
    operator = cast(_OperatorWithModal, env.context.window_manager.modal_instances[0])
    assert env.context.window_manager.timers == []

    should_run_timer = True
    assert operator.modal(env.context, object()) == {"RUNNING_MODAL"}
    assert len(env.context.window_manager.timers) == 1
    timer = env.context.window_manager.timers[0]
    assert cast(SimpleNamespace, timer).time_step == pytest.approx(1.0 / 144.0)

    should_run_timer = False
    assert operator.modal(env.context, object()) == {"RUNNING_MODAL"}
    assert env.context.window_manager.removed_timers == [timer]


def test_timer_events_without_identity_sample_at_bounded_rate_and_pass_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)
    now = 1.0
    monkeypatch.setattr(backend_event_operator, "monotonic", lambda: now)
    requested = True
    calls: list[object] = []

    def callback(_context: object, event: object) -> set[str]:
        calls.append(event)
        return {"RUNNING_MODAL"}

    assert backend_event_operator.install_web_host_event_operator(callback, should_run_timer=lambda _pointer: requested)
    assert blender_backend.ensure_web_host_event_operator(10)
    operator = cast(_OperatorWithModal, env.context.window_manager.modal_instances[0])
    event = SimpleNamespace(type="TIMER")
    assert operator.modal(env.context, event) == {"PASS_THROUGH"}
    assert calls == [event]
    for _ in range(100):
        assert operator.modal(env.context, event) == {"PASS_THROUGH"}
    assert calls == [event]
    now += 0.007
    assert operator.modal(env.context, event) == {"PASS_THROUGH"}
    assert calls == [event, event]
    now += 0.0069
    assert operator.modal(env.context, event) == {"PASS_THROUGH"}
    assert calls == [event, event, event]
    requested = False
    now += 1.0
    assert operator.modal(env.context, event) == {"PASS_THROUGH"}
    assert calls == [event, event, event]
    assert len(env.context.window_manager.removed_timers) == 1


def test_web_host_event_operator_rolls_back_when_start_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment(fail_start=True)
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)

    assert blender_backend.install_web_host_event_operator(lambda _context, _event: {"RUNNING_MODAL"}) is True
    with pytest.raises(RuntimeError, match="start failed"):
        blender_backend.ensure_web_host_event_operator(10)

    runtime = backend_event_operator._runtime()
    assert env.utils.unregistered == []
    assert runtime["operator_class"] is env.utils.registered[-1]
    assert runtime["windows"][10]["phase"] == "stopped"


def test_web_host_event_operator_defers_when_register_context_has_no_window(monkeypatch: pytest.MonkeyPatch) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment(has_window=False)
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)

    assert blender_backend.install_web_host_event_operator(lambda _context, _event: {"RUNNING_MODAL"}) is True
    assert blender_backend.ensure_web_host_event_operator(10) is False

    assert env.ops.started == 0
    assert env.utils.unregistered == []
    assert backend_event_operator._runtime()["operator_class"] is env.utils.registered[-1]
    assert backend_event_operator._runtime()["enabled"] is True


def test_web_host_event_operator_retries_after_deferred_start(monkeypatch: pytest.MonkeyPatch) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment(has_window=False)
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)

    assert blender_backend.install_web_host_event_operator(lambda _context, _event: {"RUNNING_MODAL"}) is True
    window = _FakeWindow(10)
    env.context.window = window
    env.context.window_manager.windows.append(window)

    assert blender_backend.ensure_web_host_event_operator(10) is True

    assert env.ops.started == 1
    assert len(env.context.window_manager.modal_instances) == 1
    assert backend_event_operator._runtime()["enabled"] is True


def test_bring_web_host_event_operators_to_front_is_noop_when_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)

    assert blender_backend.bring_web_host_event_operators_to_front((10,)) is False
    assert env.context.window_manager.modal_instances == []


def test_bring_web_host_event_operators_to_front_supersedes_old_instance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)
    calls: list[tuple[object, object]] = []

    def callback(context: object, event: object) -> set[str]:
        calls.append((context, event))
        return {"RUNNING_MODAL"}

    assert blender_backend.install_web_host_event_operator(callback) is True
    assert blender_backend.ensure_web_host_event_operator(10) is True
    first = cast(_OperatorWithModal, env.context.window_manager.modal_instances[0])

    assert blender_backend.bring_web_host_event_operators_to_front((10,)) is True
    assert env.ops.started == 2
    assert len(env.context.window_manager.modal_instances) == 2
    second = cast(_OperatorWithModal, env.context.window_manager.modal_instances[1])

    assert first.modal(env.context, object()) == {"CANCELLED"}
    assert second.modal(env.context, object()) == {"RUNNING_MODAL"}
    assert len(calls) == 1


def test_bring_web_host_event_operators_to_front_keeps_generation_when_start_defers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)

    assert blender_backend.install_web_host_event_operator(lambda _context, _event: {"RUNNING_MODAL"}) is True
    assert blender_backend.ensure_web_host_event_operator(10) is True
    first = cast(_OperatorWithModal, env.context.window_manager.modal_instances[0])
    env.context.window = None
    env.context.window_manager.windows.clear()

    assert blender_backend.bring_web_host_event_operators_to_front((10,)) is False
    assert first.modal(env.context, object()) == {"RUNNING_MODAL"}


def test_bring_web_host_event_operators_to_front_rolls_back_generation_when_start_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)

    assert blender_backend.install_web_host_event_operator(lambda _context, _event: {"RUNNING_MODAL"}) is True
    assert blender_backend.ensure_web_host_event_operator(10) is True
    first = cast(_OperatorWithModal, env.context.window_manager.modal_instances[0])
    env.ops.fail_start = True

    with pytest.raises(RuntimeError, match="start failed"):
        blender_backend.bring_web_host_event_operators_to_front((10,))

    # Generation rolled back, so the existing instance is still valid.
    assert first.modal(env.context, object()) == {"RUNNING_MODAL"}


def test_web_host_event_operator_is_idempotent_per_window_and_isolates_generations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    second_window = _FakeWindow(20)
    env.context.window_manager.windows.append(second_window)
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)
    calls: list[int] = []

    def callback(context: object, _event: object) -> set[str]:
        window = cast(_FakeWindow, cast(_FakeContext, context).window)
        calls.append(window.as_pointer())
        return {"RUNNING_MODAL"}

    assert blender_backend.install_web_host_event_operator(callback) is True
    assert blender_backend.ensure_web_host_event_operator(10) is True
    assert blender_backend.ensure_web_host_event_operator(10) is True
    assert blender_backend.ensure_web_host_event_operator(20) is True
    assert env.ops.started == 2
    first_a = cast(_OperatorWithModal, env.context.window_manager.modal_instances[0])
    first_b = cast(_OperatorWithModal, env.context.window_manager.modal_instances[1])

    assert blender_backend.bring_web_host_event_operators_to_front((10,)) is True
    second_a = cast(_OperatorWithModal, env.context.window_manager.modal_instances[2])

    assert first_a.modal(env.context, object()) == {"CANCELLED"}
    env.context.window = second_window
    assert first_b.modal(env.context, object()) == {"RUNNING_MODAL"}
    env.context.window = env.context.window_manager.windows[0]
    assert second_a.modal(env.context, object()) == {"RUNNING_MODAL"}
    assert calls == [20, 10]


def test_web_host_event_operator_resolves_reinstalled_callback_dynamically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)
    calls: list[str] = []

    def old_callback(_context: object, _event: object) -> set[str]:
        calls.append("old")
        return {"RUNNING_MODAL"}

    def new_callback(_context: object, _event: object) -> set[str]:
        calls.append("new")
        return {"RUNNING_MODAL"}

    assert blender_backend.install_web_host_event_operator(old_callback)
    assert blender_backend.ensure_web_host_event_operator(10)
    operator = cast(_OperatorWithModal, env.context.window_manager.modal_instances[0])
    assert operator.modal(env.context, object()) == {"RUNNING_MODAL"}

    assert blender_backend.install_web_host_event_operator(new_callback)
    assert operator.modal(env.context, object()) == {"RUNNING_MODAL"}

    assert calls == ["old", "new"]


def test_web_host_event_operator_rebuilds_stale_registered_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)

    assert blender_backend.install_web_host_event_operator(lambda _context, _event: {"RUNNING_MODAL"})
    stale_class = env.utils.registered[-1]
    runtime = backend_event_operator._runtime()
    runtime["windows"][10] = {
        "generation": 1,
        "phase": "running",
        "starting_generation": None,
    }

    # Simulate another provider generation unregistering the class while this
    # module generation still retains both shared and local references to it.
    env.utils.unregister_class(stale_class)

    assert blender_backend.install_web_host_event_operator(lambda _context, _event: {"RUNNING_MODAL"})

    replacement = env.utils.registered[-1]
    assert replacement is not stale_class
    assert env.utils.is_registered_class(replacement) is True
    assert runtime["operator_class"] is replacement
    assert runtime["windows"] == {}


def test_web_host_event_operator_timer_is_owned_by_one_pointer_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    env.context.window_manager.windows.append(_FakeWindow(20))
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)

    assert blender_backend.install_web_host_event_operator(
        lambda _context, _event: {"RUNNING_MODAL"},
        should_run_timer=lambda pointer: pointer == 10,
    )
    assert blender_backend.ensure_web_host_event_operator(10)
    assert blender_backend.ensure_web_host_event_operator(20)

    assert len(env.context.window_manager.timers) == 1
    assert cast(_FakeWindow, cast(SimpleNamespace, env.context.window_manager.timers[0]).window).as_pointer() == 10


def test_reconcile_web_host_event_operator_windows_retires_closed_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _reset_event_operator_globals(monkeypatch)
    env = _FakeBpyEnvironment()
    second_window = _FakeWindow(20)
    env.context.window_manager.windows.append(second_window)
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)

    assert blender_backend.install_web_host_event_operator(lambda _context, _event: {"RUNNING_MODAL"})
    assert blender_backend.reconcile_web_host_event_operator_windows((10, 20))
    first = cast(_OperatorWithModal, env.context.window_manager.modal_instances[0])
    second = cast(_OperatorWithModal, env.context.window_manager.modal_instances[1])

    assert blender_backend.reconcile_web_host_event_operator_windows((20,))
    assert first.modal(env.context, object()) == {"CANCELLED"}
    assert second.modal(env.context, object()) == {"RUNNING_MODAL"}
    assert blender_backend.web_host_event_operator_window_pointers() == (20,)
