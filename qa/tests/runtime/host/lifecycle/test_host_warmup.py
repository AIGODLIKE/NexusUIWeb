from __future__ import annotations

from collections.abc import Callable

import pytest

from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
from nexus_web.host.lifecycle import warmup
from nexus_web.runtime.helper import host_policy as policy
from nexus_web.sharing import shared_slot_key


class _WarmupBackend:
    def __init__(self) -> None:
        self.timer_callbacks: list[Callable[[], float | None]] = []
        self.unregistered_callbacks: list[Callable[[], float | None]] = []
        self.fail_register = False
        self.fail_unregister = False

    def register_timer(
        self,
        callback: Callable[[], float | None],
        *,
        first_interval: float = 0.0,
        persistent: bool = False,
    ) -> object:
        del first_interval, persistent
        if self.fail_register:
            raise RuntimeError("timer register failed")
        self.timer_callbacks.append(callback)
        return callback

    def unregister_timer(self, callback: Callable[[], float | None]) -> None:
        if self.fail_unregister:
            raise RuntimeError("timer unregister failed")
        self.unregistered_callbacks.append(callback)
        self.timer_callbacks.remove(callback)

    def is_timer_registered(self, callback: Callable[[], float | None]) -> bool:
        return callback in self.timer_callbacks


def _helper(status: WebHelperStatus, message: str = "") -> WebHelperProcessInfo:
    return WebHelperProcessInfo(
        status=status,
        pid=100 if status == WebHelperStatus.RUNNING else None,
        executable=None,
        working_dir=None,
        data_root=None,
        started_at_monotonic=1.0 if status == WebHelperStatus.RUNNING else None,
        last_exit_code=None,
        restart_count=0,
        message=message,
    )


def test_web_host_warmup_publishes_default_keep_alive_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    store: dict[str, object] = {}
    backend = _WarmupBackend()
    state = warmup.WebHostRuntimeWarmupState()

    def owned_state_for_test(
        *, namespace: str, name: str, factory: Callable[[], object], **_identity: object
    ) -> object:
        del namespace, name, factory
        return store

    monkeypatch.setattr(policy, "get_or_create_owned_state", owned_state_for_test)

    warmup.install_web_host_runtime_warmup(owner_id="owner.warmup", backend=backend, state=state)
    effective = policy.effective_web_runtime_policy()

    assert effective.enabled is True
    assert effective.auto_start_helper is True
    assert effective.keep_helper_alive is True
    assert state.policy_installed is True
    assert state.timer_registered is True
    assert len(backend.timer_callbacks) == 1

    warmup.uninstall_web_host_runtime_warmup(backend=backend, state=state)
    assert policy.effective_web_runtime_policy().enabled is False
    assert state.policy_installed is False


def test_web_host_warmup_timer_starts_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    backend = _WarmupBackend()
    state = warmup.WebHostRuntimeWarmupState()
    started: list[str] = []

    def start_helper_for_test() -> WebHelperProcessInfo:
        started.append("start")
        return _helper(WebHelperStatus.RUNNING, "warm")

    monkeypatch.setattr(warmup, "_start_helper", start_helper_for_test)

    interval: float | None = None
    last_result = None
    try:
        warmup.install_web_host_runtime_warmup(owner_id="owner.warmup", backend=backend, state=state)
        interval = backend.timer_callbacks[0]()
        last_result = state.last_result
    finally:
        warmup.uninstall_web_host_runtime_warmup(backend=backend, state=state)

    assert interval is None
    assert started == ["start"]
    assert state.timer_registered is False
    assert last_result is not None
    assert last_result.reason == "started"
    assert last_result.helper_status == WebHelperStatus.RUNNING


def test_web_host_warmup_finishes_when_runtime_package_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _WarmupBackend()
    state = warmup.WebHostRuntimeWarmupState()
    downloader_notifications: list[str] = []

    monkeypatch.setattr(
        warmup,
        "_start_helper",
        lambda: _helper(WebHelperStatus.START_FAILED, "runtime package required"),
    )
    monkeypatch.setattr(
        warmup,
        "_notify_runtime_package_required",
        lambda: downloader_notifications.append("required"),
    )

    interval: float | None = None
    last_result = None
    try:
        warmup.install_web_host_runtime_warmup(owner_id="owner.warmup", backend=backend, state=state)
        interval = backend.timer_callbacks[0]()
        last_result = state.last_result
    finally:
        warmup.uninstall_web_host_runtime_warmup(backend=backend, state=state)

    assert interval is None
    assert state.timer_registered is False
    assert last_result is not None
    assert last_result.reason == "helper_not_running"
    assert last_result.helper_status == WebHelperStatus.START_FAILED
    assert last_result.message == "runtime package required"
    assert downloader_notifications == ["required"]


@pytest.mark.parametrize(
    ("options", "attempts_remaining", "reason"),
    (
        (warmup.WebHostRuntimeWarmupOptions(enabled=False), 3, "disabled"),
        (warmup.WebHostRuntimeWarmupOptions(auto_start_helper=False), 3, "auto_start_disabled"),
        (warmup.WebHostRuntimeWarmupOptions(), 0, "attempts_exhausted"),
    ),
)
def test_web_host_warmup_attempt_blockers_do_not_start_helper(
    monkeypatch: pytest.MonkeyPatch,
    options: warmup.WebHostRuntimeWarmupOptions,
    attempts_remaining: int,
    reason: str,
) -> None:
    state = warmup.WebHostRuntimeWarmupState(
        owner_id="owner.warmup",
        options=options,
        attempts_remaining=attempts_remaining,
    )
    started: list[str] = []

    def start_helper_for_test() -> WebHelperProcessInfo:
        started.append("start")
        return _helper(WebHelperStatus.RUNNING)

    monkeypatch.setattr(warmup, "_start_helper", start_helper_for_test)

    result, interval = warmup._run_warmup_attempt(state)

    assert interval is None
    assert result.reason == reason
    assert started == []
    assert state.attempts_remaining == attempts_remaining


def test_web_host_warmup_attempt_retries_after_start_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    state = warmup.WebHostRuntimeWarmupState(
        owner_id="owner.warmup",
        options=warmup.WebHostRuntimeWarmupOptions(retry_delay_seconds=0.25),
        attempts_remaining=2,
    )

    def start_helper_for_test() -> WebHelperProcessInfo:
        raise RuntimeError("helper boom")

    monkeypatch.setattr(warmup, "_start_helper", start_helper_for_test)

    result, interval = warmup._run_warmup_attempt(state)

    assert interval == 0.25
    assert result.reason == "start_failed"
    assert result.message == "helper boom"
    assert result.attempts_remaining == 1
    assert state.attempts_remaining == 1


def test_web_host_warmup_attempt_does_not_retry_through_installer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = warmup.WebHostRuntimeWarmupState(
        owner_id="owner.warmup",
        options=warmup.WebHostRuntimeWarmupOptions(retry_delay_seconds=0.5),
        attempts_remaining=2,
    )

    monkeypatch.setattr(
        warmup,
        "_start_helper",
        lambda: _helper(WebHelperStatus.START_FAILED, "runtime package required"),
    )

    result, interval = warmup._run_warmup_attempt(state)

    assert interval is None
    assert result.reason == "helper_not_running"
    assert result.helper_status == WebHelperStatus.START_FAILED
    assert result.attempts_remaining == 1


def test_web_host_warmup_attempt_finishes_when_helper_is_not_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = warmup.WebHostRuntimeWarmupState(owner_id="owner.warmup", attempts_remaining=2)

    monkeypatch.setattr(warmup, "_start_helper", lambda: _helper(WebHelperStatus.START_FAILED, "no helper"))

    result, interval = warmup._run_warmup_attempt(state)

    assert interval is None
    assert result.reason == "helper_not_running"
    assert result.helper_status == WebHelperStatus.START_FAILED
    assert result.message == "no helper"
    assert result.attempts_remaining == 1


def test_web_host_warmup_uninstall_cancels_timer_and_clears_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _WarmupBackend()
    state = warmup.WebHostRuntimeWarmupState()
    policy_calls: list[tuple[str, str]] = []

    def set_policy_for_test(owner_id: str, options: object) -> None:
        del options
        policy_calls.append(("set", owner_id))

    def clear_policy_for_test(owner_id: str) -> None:
        policy_calls.append(("clear", owner_id))

    monkeypatch.setattr(warmup, "set_host_web_runtime_policy", set_policy_for_test)
    monkeypatch.setattr(warmup, "clear_host_web_runtime_policy", clear_policy_for_test)

    warmup.install_web_host_runtime_warmup(owner_id="owner.warmup", backend=backend, state=state)
    callback = backend.timer_callbacks[0]
    warmup.uninstall_web_host_runtime_warmup(backend=backend, state=state)

    assert policy_calls == [("set", "owner.warmup"), ("clear", "owner.warmup")]
    assert backend.unregistered_callbacks == [callback]
    assert state.owner_id is None
    assert state.timer_registered is False
    assert state.policy_installed is False


def test_web_host_warmup_install_failure_rolls_back_published_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _WarmupBackend()
    backend.fail_register = True
    state = warmup.WebHostRuntimeWarmupState()
    policy_calls: list[tuple[str, str]] = []

    def set_policy(owner_id: str, options: object) -> None:
        del options
        policy_calls.append(("set", owner_id))

    def clear_policy(owner_id: str) -> None:
        policy_calls.append(("clear", owner_id))

    monkeypatch.setattr(warmup, "set_host_web_runtime_policy", set_policy)
    monkeypatch.setattr(warmup, "clear_host_web_runtime_policy", clear_policy)

    with pytest.raises(RuntimeError, match="timer register failed"):
        warmup.install_web_host_runtime_warmup(owner_id="owner.warmup", backend=backend, state=state)

    assert policy_calls == [("set", "owner.warmup"), ("clear", "owner.warmup")]
    assert state.owner_id is None
    assert state.policy_installed is False
    assert state.timer_registered is False


def test_web_host_warmup_uninstall_retains_failed_timer_for_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _WarmupBackend()
    state = warmup.WebHostRuntimeWarmupState()

    def set_policy(_owner_id: str, _options: object) -> None:
        return None

    def clear_policy(_owner_id: str) -> None:
        return None

    monkeypatch.setattr(warmup, "set_host_web_runtime_policy", set_policy)
    monkeypatch.setattr(warmup, "clear_host_web_runtime_policy", clear_policy)
    warmup.install_web_host_runtime_warmup(owner_id="owner.warmup", backend=backend, state=state)
    backend.fail_unregister = True

    with pytest.raises(RuntimeError, match="timer unregister failed"):
        warmup.uninstall_web_host_runtime_warmup(backend=backend, state=state)

    assert state.timer_registered is True
    assert state.timer_callback is not None
    backend.fail_unregister = False
    warmup.uninstall_web_host_runtime_warmup(backend=backend, state=state)
    assert state.timer_registered is False
    assert state.owner_id is None


def test_web_host_warmup_state_is_recovered_from_owner_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slots: dict[str, object] = {}
    backend = _WarmupBackend()
    policy_calls: list[tuple[str, str]] = []

    def owned_state_for_test(
        *, namespace: str, name: str, factory: Callable[[], object], **_identity: object
    ) -> object:
        key = shared_slot_key(namespace, name)
        if key not in slots:
            slots[key] = factory()
        return slots[key]

    def set_policy_for_test(owner_id: str, options: object) -> None:
        del options
        policy_calls.append(("set", owner_id))

    def clear_policy_for_test(owner_id: str) -> None:
        policy_calls.append(("clear", owner_id))

    monkeypatch.setattr(warmup, "get_or_create_owned_state", owned_state_for_test)
    monkeypatch.setattr(warmup, "set_host_web_runtime_policy", set_policy_for_test)
    monkeypatch.setattr(warmup, "clear_host_web_runtime_policy", clear_policy_for_test)

    state = warmup.install_web_host_runtime_warmup(owner_id="owner.warmup", backend=backend)
    callback = backend.timer_callbacks[0]
    assert warmup.get_web_host_runtime_warmup_state() is state
    assert slots[shared_slot_key("nexus_web.host", "runtime_warmup")] is state

    warmup.uninstall_web_host_runtime_warmup()

    assert backend.unregistered_callbacks == [callback]
    assert policy_calls == [("set", "owner.warmup"), ("clear", "owner.warmup")]
    assert state.owner_id is None
    assert state.policy_installed is False


def test_web_host_warmup_file_load_refresh_restores_policy_without_start_timer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _WarmupBackend()
    state = warmup.WebHostRuntimeWarmupState(
        owner_id="owner.warmup",
        attempts_remaining=3,
    )
    policy_calls: list[tuple[str, str]] = []

    def set_policy_for_test(owner_id: str, options: object) -> None:
        del options
        policy_calls.append(("set", owner_id))

    monkeypatch.setattr(warmup, "set_host_web_runtime_policy", set_policy_for_test)

    warmup.refresh_web_host_runtime_policy_after_file_load(
        backend=backend,
        state=state,
        schedule_start=False,
    )

    assert policy_calls == [("set", "owner.warmup")]
    assert state.policy_installed is True
    assert state.timer_registered is False
    assert backend.timer_callbacks == []
    assert state.last_result is not None
    assert state.last_result.reason == "policy_refreshed"


def test_web_host_warmup_file_load_refresh_schedules_start_after_fail_closed() -> None:
    backend = _WarmupBackend()
    state = warmup.WebHostRuntimeWarmupState(
        owner_id="owner.warmup",
        attempts_remaining=3,
    )

    warmup.refresh_web_host_runtime_policy_after_file_load(
        backend=backend,
        state=state,
        schedule_start=True,
    )

    assert state.policy_installed is True
    assert state.timer_registered is True
    assert len(backend.timer_callbacks) == 1
    assert state.last_result is not None
    assert state.last_result.reason == "policy_refreshed_start_scheduled"


def test_web_host_warmup_file_load_refresh_refills_attempts_budget() -> None:
    backend = _WarmupBackend()
    state = warmup.WebHostRuntimeWarmupState(
        owner_id="owner.warmup",
        attempts_remaining=0,
    )

    warmup.refresh_web_host_runtime_policy_after_file_load(
        backend=backend,
        state=state,
        schedule_start=True,
    )

    # A post-file-load warmup is a fresh retry burst: an exhausted budget must be
    # refilled so the rescheduled start actually retries, instead of inheriting
    # the previous run's drained leftover.
    assert state.attempts_remaining == warmup.WebHostRuntimeWarmupOptions().max_attempts
    assert state.timer_registered is True


def test_web_host_warmup_manual_stop_blocks_file_load_restart() -> None:
    backend = _WarmupBackend()
    state = warmup.WebHostRuntimeWarmupState(
        owner_id="owner.warmup",
        attempts_remaining=3,
    )

    warmup.mark_web_host_runtime_manual_stop(backend=backend, state=state)
    warmup.refresh_web_host_runtime_policy_after_file_load(
        backend=backend,
        state=state,
        schedule_start=True,
    )

    assert state.manual_stop_seen is True
    assert state.timer_registered is False
    assert backend.timer_callbacks == []
    assert state.last_result is not None
    assert state.last_result.reason == "manual_stop_preserved"
