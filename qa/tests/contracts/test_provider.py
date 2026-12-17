from __future__ import annotations

import importlib
import importlib.util
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from enum import IntEnum
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

from nexus_web import provider, web
from nexus_web.client_context import create_client_context
from nexus_web.contracts.availability import WebRuntimeAvailability, WebRuntimeAvailabilityStatus
from nexus_web.contracts.provider import (
    PROVIDER_CAPABILITY_ABI,
    PROVIDER_ENDPOINT_ABI,
    PROVIDER_HAS_NATIVE_RESPONSIBILITIES_OPERATION,
    PROVIDER_REGISTRY_KEY,
    PROVIDER_TRANSITION_WAKE_ABI,
    PROVIDER_TRANSITION_WAKE_NAME,
    PROVIDER_TRANSITION_WAKE_NAMESPACE,
)
from nexus_web.host.resource_io.operations import (
    ResourceOperationBinding,
    flush_resource_operation_provider_transition,
    get_resource_operation_registry,
    has_pending_native_resource_operations,
)
from nexus_web.identity.provider_build import frozen_identity
from nexus_web.provider import codec as provider_codec
from nexus_web.provider import convergence as provider_convergence
from nexus_web.provider import host_lifecycle, local_endpoint
from nexus_web.provider import registry as provider_registry
from nexus_web.provider.callbacks import (
    create_callback_capability,
    invoke_callback_capability,
    require_callback_capability,
)
from nexus_web.provider.codec import decode_neutral, encode_error, encode_neutral
from nexus_web.provider.hooks import ProviderEndpoint, ProviderEnvelope, ProviderRecoverySnapshot, WebProviderHook
from nexus_web.sharing import (
    activate_client_lease,
    begin_client_dispose,
    claim_client_lease,
    get_client_lease,
    get_or_create_owned_state,
    list_client_leases,
    list_owned_state_metadata,
    list_provider_records,
    mark_client_dispose_failed,
    process_control_table,
    process_execution_table,
    process_infrastructure_table,
    publish_owner_capability,
    release_client_lease,
)
from nexus_web.sharing.owner_state import bind_transition_access
from qa.tests.contracts.provider_legacy import legacy_modules


@dataclass(slots=True)
class _EndpointState:
    owner_id: str
    active_epoch: int | None = None
    activation_failures: int = 0
    deactivation_failures: int = 0
    has_resources: bool = False
    has_native_responsibilities: bool = False
    resource_check_raises: bool = False
    probe_transition_state: bool = False
    calls: list[tuple[str, object]] | None = None
    activations: list[int] | None = None
    deactivations: int = 0
    cleanups: int = 0

    def endpoint(self) -> ProviderEndpoint:
        self.calls = [] if self.calls is None else self.calls
        self.activations = [] if self.activations is None else self.activations
        return ProviderEndpoint(
            endpoint_abi=PROVIDER_ENDPOINT_ABI,
            invoke=self.invoke,
            activate_host=self.activate,
            deactivate_host=self.deactivate,
            cleanup_owner=self.cleanup,
            has_client_resources=self.resources,
        )

    def invoke(self, operation: str, payload: object) -> ProviderEnvelope:
        assert self.calls is not None
        decoded = decode_neutral(payload)
        self.calls.append((operation, decoded))
        if operation == "availability_probe":
            availability = WebRuntimeAvailability(
                available=True,
                status=WebRuntimeAvailabilityStatus.AVAILABLE,
                reason="available",
            )
            return "ok", encode_neutral(availability)
        if operation == PROVIDER_HAS_NATIVE_RESPONSIBILITIES_OPERATION:
            return "ok", encode_neutral(self.has_native_responsibilities)
        if operation == "fail":
            return "error", encode_error(RuntimeError("endpoint failure"))
        return "ok", encode_neutral(decoded)

    def activate(self, service_epoch: int, transition_token: str) -> None:
        assert transition_token.startswith("transition_")
        assert self.activations is not None
        self.activations.append(service_epoch)
        if self.activation_failures:
            self.activation_failures -= 1
            process_execution_table()[f"nexus_web.test.{self.owner_id}"] = {
                "marker": "nexus_web.owned_state",
                "owner_id": self.owner_id,
                "service_epoch": service_epoch,
                "state_kind": "test.provider.residual",
                "state_abi": 1,
                "transition_token": None,
                "value": object(),
            }
            raise RuntimeError(f"{self.owner_id} activation failed")
        self.active_epoch = service_epoch

    def deactivate(self, transition_token: str) -> None:
        assert transition_token.startswith("transition_")
        self.deactivations += 1
        if self.deactivation_failures:
            self.deactivation_failures -= 1
            raise RuntimeError(f"{self.owner_id} deactivation failed")
        self.active_epoch = None

    def cleanup(self, client_instance_id: str | None, transition_token: str | None) -> None:
        del client_instance_id, transition_token
        self.cleanups += 1

    def resources(self) -> bool:
        if self.resource_check_raises:
            raise RuntimeError("Nexus Web execution state belongs to another active provider.")
        if self.probe_transition_state:
            get_or_create_owned_state(
                namespace="nexus_web.test",
                name="transition_resource_probe",
                state_kind="test.provider.transition_probe",
                state_abi=1,
                factory=object,
            )
        return self.has_resources or self.has_native_responsibilities


def _identity_callback(value: object) -> object:
    return value


class _TestIntEnum(IntEnum):
    ONE = 1


def _test_int_enum_type_key(_value_type: type[object]) -> str:
    return "contracts.availability:TestIntEnum"


def _resolve_test_int_enum(_type_key: str) -> type[object]:
    return _TestIntEnum


@pytest.fixture(autouse=True)
def isolated_process_authority() -> Iterator[None]:
    control = process_control_table()
    execution = process_execution_table()
    infrastructure = process_infrastructure_table()
    saved_control = dict(control)
    saved_execution = dict(execution)
    saved_infrastructure = dict(infrastructure)
    control.clear()
    execution.clear()
    infrastructure.clear()
    try:
        yield
    finally:
        control.clear()
        control.update(saved_control)
        execution.clear()
        execution.update(saved_execution)
        infrastructure.clear()
        infrastructure.update(saved_infrastructure)


def _install_endpoint_factory(
    monkeypatch: pytest.MonkeyPatch,
    states: dict[str, _EndpointState],
) -> None:
    def build() -> ProviderEndpoint:
        owner = provider_registry._owner_id_from_package()
        return states.setdefault(owner, _EndpointState(owner)).endpoint()

    monkeypatch.setattr(provider_registry, "build_local_endpoint", build)


def _load_alias_package(alias_parent: str) -> str:
    package_root = Path(provider.__file__).resolve().parents[1]
    alias_root = f"{alias_parent}.nexus_web"
    parent_parts = alias_parent.split(".")
    for depth in range(1, len(parent_parts) + 1):
        parent_name = ".".join(parent_parts[:depth])
        parent = ModuleType(parent_name)
        parent.__path__ = [str(package_root.parent)] if depth == len(parent_parts) else []
        sys.modules[parent_name] = parent
    spec = importlib.util.spec_from_file_location(
        alias_root,
        package_root / "__init__.py",
        submodule_search_locations=[str(package_root)],
    )
    assert spec is not None and spec.loader is not None
    embedded = importlib.util.module_from_spec(spec)
    sys.modules[alias_root] = embedded
    spec.loader.exec_module(embedded)
    return alias_root


def _unload_alias_packages(*alias_parents: str) -> None:
    for module_name in tuple(sys.modules):
        if any(
            module_name == alias_parent or module_name.startswith(f"{alias_parent}.") for alias_parent in alias_parents
        ):
            sys.modules.pop(module_name, None)


def _register_as(
    monkeypatch: pytest.MonkeyPatch,
    states: dict[str, _EndpointState],
    owner_id: str,
    *,
    version: tuple[int, int, int],
) -> ProviderRecoverySnapshot:
    monkeypatch.setattr(
        provider_registry,
        "frozen_identity",
        lambda: replace(frozen_identity(), release_version=".".join(str(part) for part in version)),
    )
    monkeypatch.setattr(provider_registry, "_owner_id_from_package", lambda: owner_id)
    return provider.register(owner_id=owner_id)


def _register_deferred_as(
    monkeypatch: pytest.MonkeyPatch,
    owner_id: str,
    *,
    version: tuple[int, int, int],
) -> ProviderRecoverySnapshot:
    monkeypatch.setattr(
        provider_registry,
        "frozen_identity",
        lambda: replace(frozen_identity(), release_version=".".join(str(part) for part in version)),
    )
    monkeypatch.setattr(provider_registry, "_owner_id_from_package", lambda: owner_id)
    return provider.register_deferred(owner_id=owner_id)


@pytest.mark.parametrize("order", (("old", "new"), ("new", "old")))
def test_cold_start_deferred_candidates_converge_before_any_bind(
    monkeypatch: pytest.MonkeyPatch,
    order: tuple[str, str],
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    versions = {"old": (1, 0, 0), "new": (2, 0, 0)}
    for owner in order:
        snapshot = _register_deferred_as(monkeypatch, owner, version=versions[owner])
        assert snapshot.active_owner_id is None
        assert provider.provider_start_status(owner_id=owner) == "waiting"

    converged = provider.converge(reason="test_cold_start")

    assert converged.active_owner_id == "new"
    assert states["new"].activations == [1]
    assert states["old"].activations == []
    assert provider.provider_start_status(owner_id="old") == "ready"
    assert provider.provider_start_status(owner_id="new") == "ready"


def test_unregister_passive_candidate_skips_active_owned_resource_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "passive", version=(1, 0, 0))
    _register_as(monkeypatch, states, "active", version=(2, 0, 0))
    assert provider.provider_start_status(owner_id="passive") == "ready"
    # The real resource check raises across the owner identity guard; a
    # passive candidate unregister must not consult it at all.
    states["passive"].resource_check_raises = True

    snapshot = provider.unregister(owner_id="passive")

    assert snapshot.active_owner_id == "active"
    assert provider.provider_start_status(owner_id="active") == "ready"


def test_unregister_active_candidate_still_checks_client_resources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "solo", version=(1, 0, 0))
    states["solo"].has_resources = True

    with pytest.raises(RuntimeError, match="left local client resources active"):
        provider.unregister(owner_id="solo")


def test_dynamic_higher_deferred_provider_requires_restart_without_binding_old_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    active = _register_as(monkeypatch, states, "old", version=(1, 0, 0))
    _register_as(monkeypatch, states, "nexus_web", version=(0, 9, 0))
    lease = claim_client_lease(
        plugin_id="plugin.old",
        client_key="client.old",
        normalized_root=None,
        provider_owner_id="old",
        service_epoch=active.service_epoch,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)

    waiting = _register_deferred_as(monkeypatch, "new", version=(2, 0, 0))

    assert waiting.active_owner_id == "old"
    assert provider.provider_start_status(owner_id="new") == "restart_required"
    assert provider.provider_start_status(owner_id="old") == "ready"
    assert states["new"].activations == []


def test_cold_start_convergence_waits_for_two_stable_ticks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_deferred_as(monkeypatch, "old", version=(1, 0, 0))
    _register_deferred_as(monkeypatch, "new", version=(2, 0, 0))
    timers: list[Callable[[], float | None]] = []

    def register_test_timer(callback: Callable[[], float | None], **_kwargs: object) -> None:
        timers.append(callback)

    def test_timer_registered(callback: Callable[[], float | None]) -> bool:
        return callback in timers

    monkeypatch.setattr(
        provider_convergence,
        "register_timer",
        register_test_timer,
    )
    monkeypatch.setattr(provider_convergence, "is_timer_registered", test_timer_registered)
    called: list[str] = []

    assert provider_convergence.defer_until_converged(lambda: called.append("ready"), owner_id="old") is False
    assert len(timers) == 1
    assert timers[0]() == pytest.approx(0.05)
    assert timers[0]() == pytest.approx(0.05)
    assert timers[0]() is None

    assert called == ["ready"]
    assert states["new"].activations == [1]
    assert states["old"].activations == []


def test_new_copy_keeps_an_already_registered_legacy_timer_across_data_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_deferred_as(monkeypatch, "old", version=(1, 0, 0))
    _register_deferred_as(monkeypatch, "new", version=(2, 0, 0))
    _, legacy_timer, _ = legacy_modules()
    state = provider_convergence._state()

    def callback() -> float | None:
        return cast(float | None, legacy_timer._tick(state))

    timers = {callback: False}

    def register_test_timer(timer: Callable[[], float | None], *, first_interval: float, persistent: bool) -> None:
        assert first_interval == 0.0
        assert timer not in timers
        timers[timer] = persistent

    monkeypatch.setattr(provider_convergence, "register_timer", register_test_timer)
    monkeypatch.setattr(provider_convergence, "unregister_timer", timers.pop)
    monkeypatch.setattr(provider_convergence, "is_timer_registered", timers.__contains__)
    state["timer_callback"] = callback
    calls: list[str] = []
    state["callbacks"] = {"old": [lambda: calls.append("old")]}
    assert callback() == pytest.approx(0.05)

    assert provider_convergence.defer_until_converged(lambda: calls.append("new"), owner_id="new") is False
    assert state["elapsed_ticks"] == 1
    for timer, persistent in tuple(timers.items()):
        if not persistent:
            del timers[timer]
    assert tuple(timers) == (callback,)
    assert callback() == pytest.approx(0.05)
    assert callback() is None
    assert calls == ["old", "new"]
    assert states["new"].activations == [1]
    assert states["old"].activations == []


def test_cold_start_cancellation_removes_callback_and_timer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_deferred_as(monkeypatch, "only", version=(1, 0, 0))
    timers: list[Callable[[], float | None]] = []
    removed: list[Callable[[], float | None]] = []

    def register_test_timer(callback: Callable[[], float | None], **_kwargs: object) -> None:
        timers.append(callback)

    def test_timer_registered(callback: Callable[[], float | None]) -> bool:
        return callback in timers

    monkeypatch.setattr(
        provider_convergence,
        "register_timer",
        register_test_timer,
    )
    monkeypatch.setattr(provider_convergence, "is_timer_registered", test_timer_registered)
    monkeypatch.setattr(provider_convergence, "unregister_timer", removed.append)

    provider_convergence.defer_until_converged(lambda: None, owner_id="only")
    provider_convergence.cancel_deferred_start(owner_id="only")

    assert removed == timers


def test_published_provider_operation_vocabulary_is_frozen() -> None:
    assert local_endpoint._PROVIDER_OPERATIONS == frozenset(
        {
            "availability_probe",
            "availability_refresh",
            "browser_client_operation",
            "bridge_action_register",
            "bridge_action_remove",
            "bridge_dispose",
            "bridge_event_emit",
            "bridge_resource_bytes",
            "bridge_resource_file",
            "bridge_resource_image",
            "bridge_resource_mesh",
            "bridge_resource_ref",
            "bridge_state_invalidate",
            "bridge_state_register",
            "bridge_state_remove",
            "client_dispose",
            "client_initialize",
            "client_runtime_required",
            "diagnostics_latest_error",
            "drag_begin",
            "drag_state",
            "drag_cancel",
            "helper_start",
            "helper_status",
            "helper_stop",
            "helper_teardown",
            "host_input_release",
            PROVIDER_HAS_NATIVE_RESPONSIBILITIES_OPERATION,
            "runtime_draw",
            "runtime_draw_diagnostics",
            "runtime_session_close",
            "runtime_session_summary",
            "runtime_session_update_geometry",
            "runtime_session_set_scale_multiplier",
            "runtime_session_set_position",
            "source_clear",
            "source_create",
            "source_plan",
            "window_close",
            "window_close_group",
            "window_exists",
            "window_visibility",
            "window_open",
            "window_open_targets",
            "window_set_layout",
            "windows_symbols_clear_pdb_dir",
            "windows_symbols_clear_state",
            "windows_symbols_remember_pdb_dir",
            "windows_symbols_resolve",
        }
    )


def test_owner_maintenance_capability_is_additive_and_required() -> None:
    current = provider_registry._build_candidate(owner_id="provider.current", runtime_root="nexus_web", priority=0)
    capabilities = cast(tuple[str, ...], current["capability_set"])
    assert "owner_maintenance" in capabilities
    assert provider_registry._is_compatible_candidate(current)

    current["capability_set"] = (*capabilities, "future_additive_capability")
    assert provider_registry._is_compatible_candidate(current)

    legacy = provider_registry._build_candidate(owner_id="provider.legacy", runtime_root="nexus_web", priority=0)
    legacy["capability_set"] = tuple(item for item in capabilities if item != "owner_maintenance")
    assert not provider_registry._is_compatible_candidate(legacy)


def test_new_and_legacy_selectors_choose_newer_release_with_additive_capability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    legacy = provider_registry._build_candidate(owner_id="provider.zzz", runtime_root="legacy", priority=0)
    legacy["release_version"] = "0.1.0"
    legacy.pop("build_format")
    legacy.pop("content_sha256")
    legacy_capabilities = tuple(
        item for item in cast(tuple[str, ...], legacy["capability_set"]) if item != "owner_maintenance"
    )
    legacy["capability_set"] = legacy_capabilities
    current = provider_registry._build_candidate(
        owner_id="provider.aaa",
        runtime_root="current",
        priority=frozen_identity().generation,
    )
    current["release_version"] = "0.1.1"

    legacy_registry, _timer, _transition = legacy_modules()
    monkeypatch.setattr(legacy_registry, "_REQUIRED_CAPABILITIES", frozenset(legacy_capabilities))
    assert provider_registry._select_active_candidate((legacy, current)) is current
    assert legacy_registry._select_active_candidate((legacy, current)) is current


@pytest.mark.parametrize("order", (("legacy", "current"), ("current", "legacy")))
def test_new_and_legacy_selectors_choose_higher_generation_for_equal_release(
    order: tuple[str, str],
) -> None:
    assert frozen_identity().generation > 2
    legacy = provider_registry._build_candidate(
        owner_id="provider.zzz",
        runtime_root="legacy",
        priority=2,
    )
    legacy["release_version"] = "0.1.1"
    legacy.pop("build_format")
    legacy.pop("content_sha256")
    current = provider_registry._build_candidate(
        owner_id="provider.aaa",
        runtime_root="current",
        priority=frozen_identity().generation,
    )
    current["release_version"] = "0.1.1"
    candidates = {"legacy": legacy, "current": current}
    ordered = tuple(candidates[name] for name in order)

    legacy_registry, _timer, _transition = legacy_modules()
    assert provider_registry._select_active_candidate(ordered) is current
    assert legacy_registry._select_active_candidate(ordered) is current


def test_registered_candidate_publishes_compatibility_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)

    provider.register(owner_id="provider.current")

    candidate = provider_registry._candidate_for_owner(provider_registry._registry(), "provider.current")
    assert candidate is not None
    assert candidate["priority"] == frozen_identity().generation


def test_registry_is_single_authority_for_candidates_records_and_epoch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)

    first = _register_as(monkeypatch, states, "provider.alpha", version=(1, 0, 0))
    second = provider.register(owner_id="provider.alpha")

    assert first.active_owner_id == "provider.alpha"
    assert first.service_epoch == 1
    assert second.registry_revision == first.registry_revision
    assert list_provider_records()[0].owner_id == "provider.alpha"
    assert states["provider.alpha"].activations == [1]


def test_registry_rejects_candidate_whose_record_owner_differs_from_its_key() -> None:
    registry = provider_registry._new_registry()
    registry["candidates"] = {
        "provider.key": provider_registry._build_candidate(
            owner_id="provider.payload",
            runtime_root="nexus_web",
            priority=0,
        )
    }
    process_control_table()["provider_registry_v2"] = registry

    with pytest.raises(RuntimeError, match="registry slot is invalid"):
        provider_registry._registry()


def test_registered_owner_cannot_replace_active_endpoint_without_a_new_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = _EndpointState("provider.stable")
    replacement = _EndpointState("provider.stable")
    endpoints = iter((first.endpoint(), replacement.endpoint()))
    monkeypatch.setattr(provider_registry, "build_local_endpoint", lambda: next(endpoints))
    monkeypatch.setattr(
        provider_registry, "frozen_identity", lambda: replace(frozen_identity(), release_version="1.0.0")
    )

    initial = provider.register(owner_id="provider.stable")
    with pytest.raises(RuntimeError, match="different immutable metadata"):
        provider.register(owner_id="provider.stable")

    current = provider.require_current_provider()
    assert current.endpoint.invoke == first.invoke
    assert current.service_epoch == initial.service_epoch == 1
    assert provider.describe_recovery_diagnostics().endswith("availability=available blocked=none")
    assert first.deactivations == 0
    assert replacement.activations == []


def test_active_lease_keeps_higher_version_candidate_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "nexus_web", version=(1, 0, 0))
    lease = claim_client_lease(
        plugin_id="plugin.wait",
        client_key="client.wait",
        normalized_root=None,
        provider_owner_id="nexus_web",
        service_epoch=1,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)

    waiting = _register_as(monkeypatch, states, "provider.new", version=(9, 0, 0))

    assert waiting.active_owner_id == "nexus_web"
    assert states["provider.new"].activations == []
    begin_client_dispose(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    assert release_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id) == "released"

    promoted = provider.maybe_transition(reason="test_last_lease")
    assert promoted.active_owner_id == "provider.new"
    assert promoted.service_epoch == 2
    assert states["provider.new"].activations == [2]


def test_orphaned_lease_from_departed_copy_is_reclaimed_without_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "provider.old", version=(1, 0, 0))
    lease = claim_client_lease(
        plugin_id="plugin.orphan",
        client_key="client.orphan",
        normalized_root=None,
        provider_owner_id="provider.old",
        service_epoch=1,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)

    promoted = _register_as(monkeypatch, states, "provider.new", version=(9, 0, 0))

    assert promoted.active_owner_id == "provider.new"
    assert promoted.service_epoch == 2
    assert list_client_leases() == ()
    assert states["provider.new"].activations == [2]
    assert states["provider.old"].deactivations == 1


def test_stale_blocked_election_escalates_from_cooperative_cleanup_to_fence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "nexus_web", version=(1, 0, 0))
    lease = claim_client_lease(
        plugin_id="plugin.crashed",
        client_key="client.crashed",
        normalized_root=None,
        provider_owner_id="nexus_web",
        service_epoch=1,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    begin_client_dispose(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    mark_client_dispose_failed(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    states["nexus_web"].has_resources = True

    waiting = _register_as(monkeypatch, states, "provider.new", version=(9, 0, 0))
    assert waiting.active_owner_id == "nexus_web"
    assert provider.recover(reason="retry_1").active_owner_id == "nexus_web"
    assert "blocked=" in provider.describe_recovery_diagnostics()

    attempted = provider.recover(reason="retry_2")
    assert attempted.active_owner_id == "nexus_web"
    assert attempted.transition_state == "idle"
    assert list_client_leases() == ()
    assert states["nexus_web"].cleanups == 1
    assert states["nexus_web"].deactivations == 0
    assert states["provider.new"].activations == []

    fenced = provider.recover(reason="retry_3")
    assert fenced.active_owner_id == "provider.new"
    assert fenced.service_epoch == 2
    assert fenced.transition_state == "idle"
    assert states["provider.new"].activations == [2]
    assert states["nexus_web"].deactivations == 0


def test_member_active_lease_keeps_higher_version_candidate_waiting_past_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "nexus_web", version=(1, 0, 0))
    lease = claim_client_lease(
        plugin_id="plugin.live",
        client_key="client.live",
        normalized_root=None,
        provider_owner_id="nexus_web",
        service_epoch=1,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)

    waiting = _register_as(monkeypatch, states, "provider.new", version=(9, 0, 0))
    assert waiting.active_owner_id == "nexus_web"
    provider.recover(reason="retry_1")
    provider.recover(reason="retry_2")
    provider.recover(reason="retry_3")

    assert provider.require_current_provider().owner_id == "nexus_web"
    assert states["provider.new"].activations == []
    current = get_client_lease(lease.scope_key)
    assert current is not None
    assert current.state == "active"


def test_active_owner_without_candidate_is_fenced_and_replaced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "provider.old", version=(1, 0, 0))
    process_execution_table()["nexus_web.test.provider.old"] = {
        "marker": "nexus_web.owned_state",
        "owner_id": "provider.old",
        "service_epoch": 1,
        "state_kind": "test.provider.residual",
        "state_abi": 1,
        "transition_token": None,
        "value": object(),
    }
    provider_registry._candidates(provider_registry._registry()).pop("provider.old")

    promoted = _register_as(monkeypatch, states, "provider.new", version=(2, 0, 0))

    assert promoted.active_owner_id == "provider.new"
    assert promoted.service_epoch == 2
    assert states["provider.new"].activations == [2]
    assert states["provider.old"].deactivations == 0
    assert not any(owner == "provider.old" for _, owner, *_rest in list_owned_state_metadata())


def test_failed_residual_repeated_recovery_failure_is_fenced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "provider.old", version=(1, 0, 0))
    states["provider.new"] = _EndpointState(
        "provider.new",
        activation_failures=1,
        deactivation_failures=8,
    )

    with pytest.raises(RuntimeError, match="activation failed"):
        _register_as(monkeypatch, states, "provider.new", version=(9, 0, 0))

    assert "transition=failed" in provider.describe_recovery_diagnostics()
    assert provider.get_current_provider() is None
    first = provider.recover(reason="retry_1")
    second = provider.recover(reason="retry_2")
    assert first.transition_state == second.transition_state == "failed"
    assert first.active_owner_id is None

    recovered = provider.recover(reason="retry_3")

    assert recovered.active_owner_id == "provider.new"
    assert recovered.service_epoch == 2
    assert recovered.transition_state == "idle"
    assert states["provider.new"].activations == [2, 2]
    assert states["provider.new"].deactivations == 4
    assert not any(owner == "provider.new" for _, owner, *_rest in list_owned_state_metadata())


def test_native_responsibility_keeps_higher_version_waiting_until_callback_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    first = _register_as(monkeypatch, states, "provider.alpha", version=(1, 0, 0))
    states["provider.alpha"].has_native_responsibilities = True

    waiting = _register_as(monkeypatch, states, "provider.beta", version=(2, 0, 0))

    assert first.active_owner_id == waiting.active_owner_id == "provider.alpha"
    assert states["provider.alpha"].deactivations == 0
    states["provider.alpha"].has_native_responsibilities = False

    promoted = provider.maybe_transition(reason="native_responsibility_released")

    assert promoted.active_owner_id == "provider.beta"
    assert states["provider.alpha"].deactivations == 1


def test_transition_resource_check_binds_old_owner_transition_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "nexus_web", version=(1, 0, 0))
    states["nexus_web"].probe_transition_state = True

    promoted = _register_as(monkeypatch, states, "provider.beta", version=(2, 0, 0))

    assert promoted.active_owner_id == "provider.beta"
    assert promoted.service_epoch == 2
    assert states["nexus_web"].deactivations == 1


def test_foreign_coordinator_resumes_handover_in_active_owner_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "nexus_web", version=(1, 0, 0))
    states["nexus_web"].probe_transition_state = True
    resumed: list[str] = []

    def owner_copy() -> str:
        return "nexus_web"

    def caller_copy() -> str:
        return "provider.beta"

    def resume() -> object:
        resumed.append("active-owner")
        with monkeypatch.context() as local:
            local.setattr(host_lifecycle, "_owner_id_from_package", owner_copy)
            return provider_registry.maybe_transition()

    publish_owner_capability(
        namespace=PROVIDER_TRANSITION_WAKE_NAMESPACE,
        name=PROVIDER_TRANSITION_WAKE_NAME,
        capability_abi=PROVIDER_TRANSITION_WAKE_ABI,
        capability=resume,
    )
    monkeypatch.setattr(host_lifecycle, "_owner_id_from_package", caller_copy)
    promoted = _register_as(monkeypatch, states, "provider.beta", version=(2, 0, 0))

    assert resumed == ["active-owner"]
    assert promoted.active_owner_id == "provider.beta"
    assert promoted.service_epoch == 2
    assert states["nexus_web"].deactivations == 1


def test_foreign_explicit_unregister_preserves_its_selected_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus_web.sharing import owner_state

    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "provider.alpha", version=(2, 0, 0))
    _register_as(monkeypatch, states, "provider.beta", version=(1, 0, 0))
    resumed: list[str] = []

    def active_copy() -> str:
        return "provider.alpha"

    def resume() -> object:
        resumed.append("ordinary-election")
        return provider_registry.maybe_transition()

    with monkeypatch.context() as active:
        active.setattr(owner_state, "_caller_owner_id", active_copy)
        publish_owner_capability(
            namespace=PROVIDER_TRANSITION_WAKE_NAMESPACE,
            name=PROVIDER_TRANSITION_WAKE_NAME,
            capability_abi=PROVIDER_TRANSITION_WAKE_ABI,
            capability=resume,
        )
    removed = provider_registry.unregister(owner_id="provider.alpha")

    assert resumed == []
    assert removed.active_owner_id == "provider.beta"
    assert removed.provider_count == 1
    assert states["provider.alpha"].deactivations == 1


def test_unregister_preflight_rejects_live_native_responsibility(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "provider.alpha", version=(1, 0, 0))
    states["provider.alpha"].has_native_responsibilities = True

    with pytest.raises(RuntimeError, match="live native operation"):
        provider.preflight_unregister(owner_id="provider.alpha")

    assert provider.require_current_provider().owner_id == "provider.alpha"


def test_native_result_defers_provider_wakeup_until_host_flush() -> None:
    registry = provider_registry._new_registry()
    registry["candidates"] = {
        "nexus_web": provider_registry._build_candidate(
            owner_id="nexus_web",
            runtime_root="nexus_web",
            priority=0,
        )
    }
    registry["active_owner_id"] = "nexus_web"
    registry["service_epoch"] = 1
    process_control_table()["provider_registry_v2"] = registry
    wakeups: list[str] = []
    publish_owner_capability(
        namespace=PROVIDER_TRANSITION_WAKE_NAMESPACE,
        name=PROVIDER_TRANSITION_WAKE_NAME,
        capability_abi=PROVIDER_TRANSITION_WAKE_ABI,
        capability=lambda: wakeups.append("wake"),
    )
    operations = get_resource_operation_registry()
    binding = ResourceOperationBinding(
        plugin_id="plugin.provider",
        client_key="client.provider",
        session_id="session.provider",
        document_id="document.provider",
        window_key="main",
        connection_epoch=1,
    )
    started = operations.start_operation(binding=binding, kind="pick_files", modal=True)
    assert started.operation_id is not None
    assert has_pending_native_resource_operations() is True
    assert local_endpoint._local_owner_has_native_responsibilities() is True
    assert local_endpoint._local_owner_has_client_resources() is True

    assert (
        operations.record_backend_result(
            operation_id=started.operation_id,
            result={"status": "cancelled", "paths": []},
        )
        is True
    )

    assert wakeups == []
    assert has_pending_native_resource_operations() is False
    assert local_endpoint._local_owner_has_native_responsibilities() is False
    assert flush_resource_operation_provider_transition() is True
    assert wakeups == ["wake"]
    assert flush_resource_operation_provider_transition() is False


def test_native_callback_wakeup_completes_waiting_provider_transition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "nexus_web", version=(1, 0, 0))
    publish_owner_capability(
        namespace=PROVIDER_TRANSITION_WAKE_NAMESPACE,
        name=PROVIDER_TRANSITION_WAKE_NAME,
        capability_abi=PROVIDER_TRANSITION_WAKE_ABI,
        capability=lambda: provider.maybe_transition(reason="native_responsibility_released"),
    )
    operations = get_resource_operation_registry()
    binding = ResourceOperationBinding(
        plugin_id="plugin.provider",
        client_key="client.provider",
        session_id="session.provider",
        document_id="document.provider",
        window_key="main",
        connection_epoch=1,
    )
    started = operations.start_operation(binding=binding, kind="pick_files", modal=True)
    assert started.operation_id is not None
    states["nexus_web"].has_native_responsibilities = True

    waiting = _register_as(monkeypatch, states, "provider.beta", version=(2, 0, 0))

    assert waiting.active_owner_id == "nexus_web"
    assert (
        operations.record_backend_result(
            operation_id=started.operation_id,
            result={"status": "cancelled", "paths": []},
        )
        is True
    )
    states["nexus_web"].has_native_responsibilities = False

    assert flush_resource_operation_provider_transition() is True
    assert provider.require_current_provider().owner_id == "provider.beta"
    assert states["nexus_web"].deactivations == 1
    assert states["provider.beta"].activations == [2]


def test_foreign_lease_preflight_is_side_effect_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    snapshot = _register_as(monkeypatch, states, "provider.active", version=(1, 0, 0))
    lease = claim_client_lease(
        plugin_id="plugin.foreign",
        client_key="client.foreign",
        normalized_root=None,
        provider_owner_id="provider.active",
        service_epoch=snapshot.service_epoch,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    before = provider.describe_recovery_diagnostics(), tuple(list_client_leases())

    with pytest.raises(RuntimeError, match="another package copy"):
        provider.preflight_unregister(owner_id="provider.active")

    assert (provider.describe_recovery_diagnostics(), tuple(list_client_leases())) == before
    assert states["provider.active"].deactivations == 0


def test_extension_exit_allows_unregister_with_foreign_lease(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    snapshot = _register_as(monkeypatch, states, "provider.active", version=(1, 0, 0))
    lease = claim_client_lease(
        plugin_id="plugin.foreign",
        client_key="client.foreign",
        normalized_root=None,
        provider_owner_id="provider.active",
        service_epoch=snapshot.service_epoch,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)

    provider_convergence.mark_extension_exiting()

    provider.preflight_unregister(owner_id="provider.active")
    removed = provider.unregister(owner_id="provider.active")
    assert removed.active_owner_id == "provider.active"
    assert provider.provider_start_status(owner_id="provider.active") == "ready"


def test_failed_target_activation_cleans_tentative_state_and_restores_old_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "provider.old", version=(1, 0, 0))
    states["provider.new"] = _EndpointState("provider.new", activation_failures=1)

    restored = _register_as(monkeypatch, states, "provider.new", version=(9, 0, 0))

    assert restored.active_owner_id == "provider.old"
    assert restored.service_epoch == 2
    assert restored.transition_state == "idle"
    assert states["provider.old"].activations == [1, 2]
    assert not any(owner == "provider.new" for _, owner, *_rest in list_owned_state_metadata())


def test_tentative_cleanup_failure_enters_failed_and_explicit_recover_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, _EndpointState] = {}
    _install_endpoint_factory(monkeypatch, states)
    _register_as(monkeypatch, states, "provider.old", version=(1, 0, 0))
    states["provider.new"] = _EndpointState(
        "provider.new",
        activation_failures=1,
        deactivation_failures=1,
    )

    with pytest.raises(RuntimeError, match="activation failed"):
        _register_as(monkeypatch, states, "provider.new", version=(9, 0, 0))

    assert provider.get_current_provider() is None
    assert "transition=failed" in provider.describe_recovery_diagnostics()
    recovered = provider.recover(reason="test_recover")
    assert recovered.active_owner_id == "provider.new"
    assert recovered.service_epoch == 2
    assert recovered.transition_state == "idle"


def test_owner_state_rejects_kind_abi_and_foreign_owner_without_overwrite() -> None:
    registry = provider_registry._new_registry()
    registry["candidates"] = {"nexus_web": {}}
    registry["active_owner_id"] = "nexus_web"
    registry["service_epoch"] = 4
    process_control_table()["provider_registry_v2"] = registry
    expected = object()

    assert (
        get_or_create_owned_state(
            namespace="nexus_web.test",
            name="slot",
            state_kind="test.slot",
            state_abi=1,
            factory=lambda: expected,
        )
        is expected
    )
    with pytest.raises(RuntimeError, match="identity mismatch"):
        get_or_create_owned_state(
            namespace="nexus_web.test",
            name="slot",
            state_kind="test.other",
            state_abi=2,
            factory=object,
        )
    assert cast(dict[str, object], process_execution_table()["nexus_web.test.slot"])["value"] is expected
    registry["active_owner_id"] = "provider.foreign"
    with pytest.raises(RuntimeError, match="another active provider"):
        get_or_create_owned_state(
            namespace="nexus_web.test",
            name="foreign",
            state_kind="test.foreign",
            state_abi=1,
            factory=object,
        )


def test_transition_owner_state_requires_the_matching_transition_token() -> None:
    registry = provider_registry._new_registry()
    registry["candidates"] = {"nexus_web": {}}
    registry["active_owner_id"] = "nexus_web"
    registry["service_epoch"] = 1
    registry["transition_state"] = "activating"
    registry["transition_token"] = "transition_test"
    registry["transition_next_owner_id"] = "nexus_web"
    registry["tentative_service_epoch"] = 2
    process_control_table()["provider_registry_v2"] = registry

    with pytest.raises(RuntimeError, match="requires the active provider transition token"):
        get_or_create_owned_state(
            namespace="nexus_web.test",
            name="transition_slot",
            state_kind="test.transition",
            state_abi=1,
            factory=object,
        )
    with bind_transition_access("transition_test"):
        created = get_or_create_owned_state(
            namespace="nexus_web.test",
            name="transition_slot",
            state_kind="test.transition",
            state_abi=1,
            factory=object,
        )
    assert created is not None


def test_callback_capability_is_bound_to_one_client_and_callback_role() -> None:
    registry = provider_registry._new_registry()
    registry["candidates"] = {"nexus_web": {}}
    registry["active_owner_id"] = "nexus_web"
    registry["service_epoch"] = 3
    process_control_table()["provider_registry_v2"] = registry
    lease = claim_client_lease(
        plugin_id="plugin.callback",
        client_key="client.callback",
        normalized_root=None,
        provider_owner_id="nexus_web",
        service_epoch=3,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    context = create_client_context(
        plugin_id=lease.plugin_id,
        client_key=lease.client_key,
        service_epoch=lease.service_epoch,
        client_instance_id=lease.client_instance_id,
    )
    capability = create_callback_capability(
        callback_kind="action",
        client_context=context,
        callback=_identity_callback,
    )

    with pytest.raises(RuntimeError, match="identity is invalid"):
        require_callback_capability(
            capability,
            client_instance_id="another-client",
            callback_kind="action",
        )
    with pytest.raises(RuntimeError, match="identity is invalid"):
        require_callback_capability(
            capability,
            client_instance_id=lease.client_instance_id,
            callback_kind="state",
        )
    assert (
        invoke_callback_capability(
            capability,
            "ok",
            client_instance_id=lease.client_instance_id,
            callback_kind="action",
        )
        == "ok"
    )
    begin_client_dispose(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    with pytest.raises(RuntimeError, match="lease is unavailable"):
        invoke_callback_capability(
            capability,
            "stale",
            client_instance_id=lease.client_instance_id,
            callback_kind="action",
        )


@pytest.mark.parametrize(
    "value",
    (
        ("nexus_web.path/v1", "payload"),
        ("nexus_web.list/v1", ("payload",)),
        ("nexus_web.tuple/v1", ("payload",)),
        ("nexus_web.error/v1", "runtime", "message"),
        ("nexus_web.exception/v1", "code", "message"),
        ("nexus_web.enum/v1", "contracts.availability:WebHelperStatus", "running"),
        ("nexus_web.type/v1", "contracts.availability:WebRuntimeAvailability", ()),
    ),
)
def test_neutral_codec_preserves_tuples_that_look_like_internal_records(value: tuple[object, ...]) -> None:
    assert decode_neutral(encode_neutral(value)) == value


def test_neutral_codec_classifies_int_enum_before_integer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(provider_codec, "_type_key", _test_int_enum_type_key)
    monkeypatch.setattr(provider_codec, "_resolve_type", _resolve_test_int_enum)

    encoded = encode_neutral(_TestIntEnum.ONE)

    assert encoded == ("nexus_web.enum/v1", "contracts.availability:TestIntEnum", 1)
    decoded = decode_neutral(encoded)
    assert decoded is _TestIntEnum.ONE


def test_neutral_codec_rejects_legacy_untagged_tuples() -> None:
    with pytest.raises(RuntimeError, match="tuple record is invalid"):
        decode_neutral(("legacy", "tuple"))


def test_lease_token_is_conditional_and_dispose_failure_remains_retryable() -> None:
    registry = provider_registry._new_registry()
    registry["candidates"] = {"nexus_web": {}}
    registry["active_owner_id"] = "nexus_web"
    registry["service_epoch"] = 7
    process_control_table()["provider_registry_v2"] = registry
    lease = claim_client_lease(
        plugin_id="plugin.lease",
        client_key="client.lease",
        normalized_root="/tmp/root",
        provider_owner_id="nexus_web",
        service_epoch=7,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)

    with pytest.raises(RuntimeError, match="token does not own this scope"):
        release_client_lease(scope_key=lease.scope_key, client_instance_id="stale-token")
    begin_client_dispose(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    failed = mark_client_dispose_failed(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    assert failed.state == "dispose_failed"
    assert get_client_lease(lease.scope_key) == failed
    begin_client_dispose(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    assert release_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id) == "released"
    assert (
        release_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
        == "already_released"
    )


def test_provider_hook_round_trips_local_contracts_and_errors() -> None:
    state = _EndpointState("provider.roundtrip")
    hook = WebProviderHook(
        owner_id=state.owner_id,
        publisher_id="nexus_web.provider",
        runtime_root="nexus_web",
        priority=0,
        service_epoch=1,
        release_version="1.0.0",
        web_api_version="web-api/v1",
        web_protocol_version=1,
        capability_abi=PROVIDER_CAPABILITY_ABI,
        capability_set=("window_host",),
        endpoint=state.endpoint(),
    )
    spec = web.window(web.local_app("index.html"), size=web.window_size((320, 200)))

    result = hook.call("echo", {"spec": spec})
    assert isinstance(result, dict)
    assert cast(dict[str, object], result)["spec"] == spec
    with pytest.raises(RuntimeError, match="endpoint failure"):
        hook.call("fail")


def test_local_endpoint_routes_source_plan_create_and_clear(tmp_path: Path) -> None:
    registry = provider_registry._new_registry()
    registry["active_owner_id"] = "nexus_web"
    registry["service_epoch"] = 1
    registry["tentative_service_epoch"] = 1
    process_control_table()[PROVIDER_REGISTRY_KEY] = registry
    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    hook = WebProviderHook(
        owner_id="nexus_web",
        publisher_id="nexus_web.provider",
        runtime_root="nexus_web",
        priority=0,
        service_epoch=0,
        release_version="1.0.0",
        web_api_version="web-api/v1",
        web_protocol_version=1,
        capability_abi=PROVIDER_CAPABILITY_ABI,
        capability_set=("window_source",),
        endpoint=local_endpoint.build_local_endpoint(),
    )
    payload = {
        "plugin_id": "plugin.source",
        "client_key": "client.source",
        "root_id": "assets",
        "app": web.local_app("index.html"),
        "default_root": tmp_path,
    }

    plan = hook.call("source_plan", payload)
    created = hook.call("source_create", {**payload, "plan": plan})
    cleared = hook.call("source_clear", payload)

    assert getattr(plan, "local_root", None) == tmp_path
    assert getattr(created, "resource_root_id", None) == "assets"
    assert cleared is None


def test_owner_maintenance_routes_from_caller_copy_into_provider_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus_web import error_reporter
    from nexus_web.host.input import cleanup as input_cleanup
    from nexus_web.native import symbols

    calls: list[tuple[str, object]] = []
    monkeypatch.setattr(input_cleanup, "deactivate_all_web_host_input", lambda: calls.append(("input", None)))

    def remember_pdb(path: str | Path) -> Path:
        calls.append(("remember", path))
        return Path("/provider/pdb")

    def clear_pdb() -> bool:
        calls.append(("clear_pdb", None))
        return True

    monkeypatch.setattr(symbols, "remember_selected_pdb_dir", remember_pdb)
    monkeypatch.setattr(symbols, "clear_selected_pdb_dir", clear_pdb)
    monkeypatch.setattr(
        symbols,
        "clear_windows_blender_symbol_resolution_state",
        lambda: calls.append(("clear_state", None)),
    )

    def probe(web_root: Path, *, force: bool, manual: bool) -> None:
        calls.append(("resolve", (web_root, force, manual)))

    monkeypatch.setattr(symbols, "probe_windows_blender_symbol_resolution", probe)
    monkeypatch.setattr(error_reporter, "latest_user_facing_error", lambda: "provider error")
    alias_parent = "nexus_web_maintenance_caller"
    alias_root = _load_alias_package(alias_parent)
    try:
        alias_hooks = importlib.import_module(f"{alias_root}.provider.hooks")
        hook = alias_hooks.WebProviderHook(
            owner_id="provider.maintenance",
            publisher_id="nexus_web.provider",
            runtime_root="nexus_web",
            priority=0,
            service_epoch=1,
            release_version="0.1.1",
            web_api_version="web-api/v1",
            web_protocol_version=1,
            capability_abi=PROVIDER_CAPABILITY_ABI,
            capability_set=("owner_maintenance",),
            endpoint=local_endpoint.build_local_endpoint(),
        )

        assert hook.call("host_input_release") is None
        assert hook.call("windows_symbols_remember_pdb_dir", {"path": "/caller/pdb"}) == str(Path("/provider/pdb"))
        assert hook.call("windows_symbols_clear_pdb_dir") is True
        assert hook.call("windows_symbols_clear_state") is None
        assert hook.call("windows_symbols_resolve", {"force": True}) is None
        assert hook.call("diagnostics_latest_error") == "provider error"
        assert calls[:4] == [
            ("input", None),
            ("remember", "/caller/pdb"),
            ("clear_pdb", None),
            ("clear_state", None),
        ]
        resolve_root, resolve_force, resolve_manual = cast(tuple[object, bool, bool], calls[4][1])
        assert resolve_root == Path(local_endpoint.__file__).resolve().parents[1]
        assert resolve_force is True
        assert resolve_manual is True
    finally:
        _unload_alias_packages(alias_parent)


def test_local_endpoint_rejects_invalid_owner_maintenance_payloads() -> None:
    hook = WebProviderHook(
        owner_id="provider.maintenance",
        publisher_id="nexus_web.provider",
        runtime_root="nexus_web",
        priority=0,
        service_epoch=1,
        release_version="0.1.1",
        web_api_version="web-api/v1",
        web_protocol_version=1,
        capability_abi=PROVIDER_CAPABILITY_ABI,
        capability_set=("owner_maintenance",),
        endpoint=local_endpoint.build_local_endpoint(),
    )

    with pytest.raises(RuntimeError, match="host_input_release payload must be empty"):
        hook.call("host_input_release", {})
    with pytest.raises(RuntimeError, match="field is invalid: force"):
        hook.call("windows_symbols_resolve", {"force": 1})


@pytest.mark.parametrize("alias_parent", ("nexus_web_test_copy", "nexus_web_test_copy.nexus_web.addon"))
def test_provider_hook_round_trips_contracts_between_two_package_names(alias_parent: str) -> None:
    try:
        alias_root = _load_alias_package(alias_parent)
        alias_web = importlib.import_module(f"{alias_root}.web")
        alias_hooks = importlib.import_module(f"{alias_root}.provider.hooks")
        state = _EndpointState("provider.active")
        hook = alias_hooks.WebProviderHook(
            owner_id=state.owner_id,
            publisher_id="nexus_web.provider",
            runtime_root="nexus_web",
            priority=0,
            service_epoch=1,
            release_version="1.0.0",
            web_api_version="web-api/v1",
            web_protocol_version=1,
            capability_abi=PROVIDER_CAPABILITY_ABI,
            capability_set=("window_host",),
            endpoint=state.endpoint(),
        )
        alias_spec = alias_web.window(alias_web.local_app("index.html"), size=alias_web.window_size((320, 200)))
        alias_drag = importlib.import_module(f"{alias_root}.contracts.drag")
        drag = alias_drag.WebDragState(
            "drag", "dragging", alias_drag.WebDragTarget(10, 20, "VIEW_3D", 40, 50, region_pointer=7)
        )
        preview = alias_drag.WebDragPreview(Path("preview.png"))
        feedback = alias_drag.WebDragFeedback(False, "occupied", (10.0, 20.0), (0.0, 0.0, 30.0, 40.0))

        result = hook.call("echo", {"spec": alias_spec, "drag": drag, "preview": preview, "feedback": feedback})
        availability = hook.call("availability_probe")

        assert type(cast(dict[str, object], result)["spec"]).__module__.startswith(alias_root)
        assert cast(dict[str, object], result)["drag"] == drag
        assert cast(dict[str, object], result)["preview"] == preview
        assert cast(dict[str, object], result)["feedback"] == feedback
        assert type(availability).__module__.startswith(alias_root)
        assert type(availability.status).__module__.startswith(alias_root)
        assert state.calls is not None
        provider_value = cast(dict[str, object], state.calls[0][1])["spec"]
        assert type(provider_value).__module__ == "nexus_web.contracts.window"
    finally:
        _unload_alias_packages(alias_parent.partition(".")[0])


def test_state_provider_schema_round_trips_and_registers_between_two_package_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alias_parents = ("nexus_web_state_copy_a", "nexus_web_state_copy_b")
    alias_a, alias_b = (_load_alias_package(alias_parent) for alias_parent in alias_parents)
    try:
        codec_a = importlib.import_module(f"{alias_a}.provider.codec")
        codec_b = importlib.import_module(f"{alias_b}.provider.codec")
        registry_a = importlib.import_module(f"{alias_a}.runtime.webui.state.registry")
        registry_b = importlib.import_module(f"{alias_b}.runtime.webui.state.registry")
        client_context_b = importlib.import_module(f"{alias_b}.client_context")
        schema_a = registry_a.StateProviderSchema(
            fields={"id": {"type": "string"}},
            default_fields=("id",),
            permissions=(),
        )

        encoded = codec_a.encode_neutral(schema_a)
        assert isinstance(encoded, tuple)
        assert encoded[1] == "runtime.webui.state.registry:StateProviderSchema"
        schema_b = codec_b.decode_neutral(encoded)
        assert type(schema_b).__module__ == f"{alias_b}.runtime.webui.state.registry"

        context = client_context_b.create_client_context(
            plugin_id="plugin.cross_copy_state",
            client_key="client.cross_copy_state",
        )
        local_store: dict[str, object] = {}
        monkeypatch.setattr(registry_b, "_store", lambda: local_store)

        def state_handler(query: object, state_context: object) -> None:
            del query, state_context

        try:
            registered = registry_b.register_state_provider(
                client_context=context,
                key="plugin.cross_copy",
                handler=state_handler,
                schema=schema_b,
            )
            assert registered.handler is state_handler
            described = registry_b.describe_state(
                "plugin.cross_copy",
                plugin_id=context.plugin_id,
                client_key=context.client_key,
            )
            assert len(described["states"]) == 1
        finally:
            registry_b.discard_client_state_providers(scope_key=context.scope_key)
            context.unregister()
    finally:
        _unload_alias_packages(*alias_parents)


def test_old_window_size_payload_uses_disabled_auto_fit_default() -> None:
    from nexus_web.contracts.window import WebWindowSize

    old_payload = (
        "nexus_web.type/v1",
        "contracts.window:WebWindowSize",
        (("initial", ("nexus_web.tuple/v1", (300, 200))), ("minimum", None), ("maximum", None), ("resizable", False)),
    )
    assert decode_neutral(old_payload) == WebWindowSize((300, 200))
    opted_in = WebWindowSize((300, 200), auto_fit=True)
    assert decode_neutral(encode_neutral(opted_in)) == opted_in


def test_side_panel_policy_keeps_default_window_payload_compatible() -> None:
    from nexus_web.contracts.window import WebWindowSize

    default = WebWindowSize((300, 200))
    encoded = cast(tuple[str, str, tuple[tuple[str, object], ...]], encode_neutral(default))
    encoded_fields = dict(encoded[2])
    assert "avoid_side_panels" not in encoded_fields
    assert "fill_area" not in encoded_fields
    assert decode_neutral(encoded) == default
    for avoid in (True, False):
        size = WebWindowSize((300, 200), avoid_side_panels=avoid)
        assert decode_neutral(encode_neutral(size)) == size
    fill = WebWindowSize((1, 1), avoid_side_panels=False, fill_area=True)
    assert decode_neutral(encode_neutral(fill)) == fill
