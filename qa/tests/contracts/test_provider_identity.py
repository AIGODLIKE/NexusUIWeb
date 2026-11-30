from __future__ import annotations

from dataclasses import replace
from typing import cast

import pytest

from nexus_web import app, provider
from nexus_web.identity.build_validation import BuildIdentityError
from nexus_web.identity.provider_build import frozen_identity
from nexus_web.provider import (
    convergence,
    election,
    host_lifecycle,
    identity_guard,
    local_clients,
    registry,
    transition,
)
from nexus_web.provider.election import _select_active_candidate
from nexus_web.public import WebOperationError
from nexus_web.sharing import evict_client_lease, list_client_leases, process_control_table
from qa.tests.contracts._app_fixtures import _use_web_app_state
from qa.tests.contracts.provider_legacy import legacy_modules
from qa.tests.contracts.test_provider import _EndpointState, isolated_process_authority

__all__ = ["isolated_process_authority"]


def _candidate(owner: str, *, generation: int | None = None, fingerprint: str = "a" * 64) -> dict[str, object]:
    candidate = registry._build_candidate(
        owner_id=owner, runtime_root=f"/plugins/{owner}", priority=frozen_identity().generation
    )
    candidate["content_sha256"] = fingerprint
    if generation is not None:
        candidate["priority"] = generation
    candidate["endpoint"] = _EndpointState(owner).endpoint()
    return candidate


def _publish(*candidates: dict[str, object]) -> dict[str, object]:
    state = registry._new_registry()
    state["candidates"] = {cast(str, candidate["owner_id"]): candidate for candidate in candidates}
    process_control_table()[registry._REGISTRY_KEY] = state
    return state


@pytest.mark.parametrize("reverse", [False, True])
def test_highest_content_conflict_is_not_hidden_by_names_or_order(reverse: bool) -> None:
    first, second = _candidate("aaa"), _candidate("zzz", fingerprint="b" * 64)
    with pytest.raises(BuildIdentityError, match="different framework content"):
        _select_active_candidate((second, first) if reverse else (first, second))
    second["content_sha256"] = first["content_sha256"]
    assert _select_active_candidate((second, first) if reverse else (first, second)) is second


@pytest.mark.parametrize(
    "field,value", [("web_protocol_version", 99), ("capability_abi", 99), ("capability_set", ("availability",))]
)
def test_same_identity_incompatible_member_cannot_be_filtered_away(field: str, value: object) -> None:
    first, second = _candidate("first"), _candidate("second")
    second[field] = value
    with pytest.raises(BuildIdentityError, match="inconsistent protocol"):
        _select_active_candidate((first, second))
    second["priority"] = frozen_identity().generation + 1
    assert _select_active_candidate((first, second)) is first


@pytest.mark.parametrize("missing_endpoint", [False, True])
def test_same_identity_endpoint_mismatch_is_not_filtered_away(missing_endpoint: bool) -> None:
    first, second = _candidate("first"), _candidate("second")
    second["endpoint"] = None if missing_endpoint else replace(_EndpointState("second").endpoint(), endpoint_abi=99)
    state = _publish(first, second)
    with pytest.raises(BuildIdentityError, match="endpoint"):
        registry.maybe_transition()
    assert state["active_owner_id"] is None
    assert state["service_epoch"] == 0
    second["priority"] = frozen_identity().generation + 1
    assert _select_active_candidate((first, second)) is first


@pytest.mark.parametrize("new_release", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_every_newer_facade_rejects_binding_to_busy_older_provider(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, new_release: bool, reverse: bool
) -> None:
    _use_web_app_state(monkeypatch, request)
    existing = app.bind("existing-client")
    leases = list_client_leases()
    state = registry._registry()
    state["convergence_state"] = "converged"
    generation = frozen_identity().generation + (not new_release)
    candidates = [_candidate(owner, generation=generation) for owner in ("aaa", "zzz")]
    for candidate in reversed(candidates) if reverse else candidates:
        if new_release:
            candidate["release_version"] = "9.0.0"
        registry._candidates(state)[cast(str, candidate["owner_id"])] = candidate
    monkeypatch.setattr(provider, "require_bind_provider", convergence.require_bind_provider)
    for candidate in candidates:
        owner = cast(str, candidate["owner_id"])
        monkeypatch.setattr(convergence, "_owner_id", lambda owner=owner: owner)
        with pytest.raises(WebOperationError) as caught:
            app.bind("new-" + owner)
        assert "Restart Blender" in str(caught.value.__cause__)
    assert list_client_leases() == leases
    assert state["active_owner_id"] == "nexus_web"
    assert state["service_epoch"] == 1
    assert not existing.disposed


@pytest.mark.parametrize("owner", ["aaa", "zzz"])
def test_equivalent_facade_can_bind_without_restarting_busy_provider(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, owner: str
) -> None:
    _use_web_app_state(monkeypatch, request)
    existing = app.bind("existing-client")
    state = registry._registry()
    state["convergence_state"] = "converged"
    registry._candidates(state)[owner] = _candidate(owner, fingerprint=frozen_identity().fingerprint)
    monkeypatch.setattr(convergence, "_owner_id", lambda: owner)
    monkeypatch.setattr(provider, "require_bind_provider", convergence.require_bind_provider)
    equivalent = app.bind("equivalent-client")
    assert len(list_client_leases()) == 2
    assert state["active_owner_id"] == "nexus_web"
    assert state["service_epoch"] == 1
    equivalent.dispose()
    existing.dispose()
    assert not list_client_leases()


def test_conflicting_lower_history_does_not_block_valid_highest() -> None:
    first, second = _candidate("first"), _candidate("second", fingerprint="b" * 64)
    highest = _candidate("aaa", generation=frozen_identity().generation + 1)
    assert _select_active_candidate((first, highest, second)) is highest


@pytest.mark.parametrize(
    "field,value",
    [
        ("build_format", None),
        ("build_format", True),
        ("build_format", 99),
        ("content_sha256", "a" * 12),
        pytest.param("release_version", "9" * 5000 + ".0.0", id="oversized-release"),
    ],
)
def test_bad_identity_does_not_invalidate_registry_structure(field: str, value: object) -> None:
    candidate = _candidate("broken")
    candidate[field] = value
    state = _publish(candidate)
    assert registry._registry() is state
    with pytest.raises(BuildIdentityError):
        registry.maybe_transition()
    assert registry.unregister(owner_id="broken").provider_count == 0


def test_only_pre_migration_releases_may_omit_content_identity() -> None:
    historical = _candidate("old", generation=2)
    historical["release_version"] = "0.1.1"
    historical.pop("build_format")
    historical.pop("content_sha256")
    assert _select_active_candidate((historical,)) is historical
    _publish(historical)
    assert "unproven legacy content" in registry.describe_recovery_diagnostics()
    historical["release_version"] = "9.0.0"
    with pytest.raises(BuildIdentityError, match="format"):
        _select_active_candidate((historical,))


def test_conflict_is_checked_before_recovery_and_reported_before_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _publish(_candidate("first"), _candidate("second", fingerprint="b" * 64))
    before = dict(state)

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Election conflict must not reclaim or clean anything")

    monkeypatch.setattr(registry, "reclaim_orphaned_leases", forbidden)
    monkeypatch.setattr(registry, "recover_stale_failed_residual", forbidden)
    with pytest.raises(BuildIdentityError):
        registry.maybe_transition()
    with pytest.raises(BuildIdentityError):
        convergence.provider_start_status(owner_id="first")
    assert state == before
    assert "conflict=" in registry.describe_recovery_diagnostics()


def test_non_active_removal_succeeds_with_other_conflicts_and_active_preflight_preserves_service() -> None:
    state = _publish(_candidate("first"), _candidate("second", fingerprint="b" * 64), _candidate("third"))
    assert registry.unregister(owner_id="third").provider_count == 2
    active = _candidate("active", generation=frozen_identity().generation + 1)
    registry._candidates(state)["active"] = active
    state["active_owner_id"] = "active"
    state["service_epoch"] = state["tentative_service_epoch"] = 1
    with pytest.raises(BuildIdentityError):
        registry.preflight_unregister(owner_id="active")
    assert state["active_owner_id"] == "active"
    assert len(registry._candidates(state)) == 3


@pytest.mark.parametrize("outgoing_conflicts", [False, True])
@pytest.mark.parametrize("fail_activation", [False, True])
def test_active_removal_hands_over_to_remaining_new_endpoint(outgoing_conflicts: bool, fail_activation: bool) -> None:
    current = frozen_identity()
    departing = _candidate("departing", generation=current.generation + (not outgoing_conflicts), fingerprint="b" * 64)
    remaining = _candidate("remaining", fingerprint=current.fingerprint)
    old_host = _EndpointState("departing", active_epoch=1)
    new_host = _EndpointState("remaining", activation_failures=int(fail_activation))
    departing["endpoint"] = old_host.endpoint()

    def activate(service_epoch: int, transition_token: str) -> None:
        identity_guard.require_activation_identity("remaining", service_epoch, transition_token)
        new_host.activate(service_epoch, transition_token)

    remaining["endpoint"] = replace(new_host.endpoint(), activate_host=activate)
    state = _publish(departing, remaining)
    state["active_owner_id"] = "departing"
    state["service_epoch"] = state["tentative_service_epoch"] = 1
    if fail_activation:
        with pytest.raises(RuntimeError, match="remaining activation failed"):
            registry.unregister(owner_id="departing")
        assert state["active_owner_id"] == "departing"
        assert old_host.active_epoch == 2
        assert new_host.activations == [2]
        assert len(registry._candidates(state)) == 2
    else:
        assert registry.unregister(owner_id="departing").active_owner_id == "remaining"
        assert old_host.active_epoch is None
        assert new_host.active_epoch == 2
        assert tuple(registry._candidates(state)) == ("remaining",)
    assert state["unregister_batch_owner_id"] is None
    assert state["transition_state"] == "idle"


@pytest.mark.parametrize("old_is_new_format", [False, True])
@pytest.mark.parametrize("fail_restore", [False, True])
def test_old_transaction_hits_real_activation_guard_and_restores_only_previous_owner(
    monkeypatch: pytest.MonkeyPatch, old_is_new_format: bool, fail_restore: bool
) -> None:
    current = frozen_identity()
    old = _candidate("old")
    if old_is_new_format:
        old["content_sha256"] = current.fingerprint
    else:
        old["priority"] = 2
        old.pop("build_format")
        old.pop("content_sha256")
    next_generation = current.generation + 1
    bad = _candidate("zzz", generation=next_generation, fingerprint=current.fingerprint)
    other = _candidate("aaa", generation=next_generation, fingerprint="b" * 64)
    state = _publish(old, bad, other)
    state["active_owner_id"] = "old"
    state["service_epoch"] = 1
    previous = _EndpointState("old", active_epoch=1)
    previous_endpoint = previous.endpoint()
    if old_is_new_format:

        def restore(service_epoch: int, transition_token: str) -> None:
            monkeypatch.setattr(identity_guard, "frozen_identity", lambda: current)
            identity_guard.require_activation_identity("old", service_epoch, transition_token)
            if fail_restore:
                raise RuntimeError("restore failed")
            previous.activate(service_epoch, transition_token)

        old["endpoint"] = replace(previous_endpoint, activate_host=restore)
    else:
        previous.activation_failures = int(fail_restore)
        old["endpoint"] = previous_endpoint
    monkeypatch.setattr(host_lifecycle, "_owner_id_from_package", lambda: "zzz")
    monkeypatch.setattr(identity_guard, "frozen_identity", lambda: replace(current, generation=next_generation))
    bad_state = _EndpointState("zzz")
    bad["endpoint"] = replace(bad_state.endpoint(), activate_host=host_lifecycle.activate_local_host)
    old_registry, _timer, old_transition = legacy_modules()
    assert old_registry._select_active_candidate(tuple(registry._candidates(state).values())) is bad
    old_transition.transition_provider(state, current_owner="old", target=bad)
    assert bad_state.activations == []
    if fail_restore:
        assert state["transition_state"] == "failed"
        assert state["active_owner_id"] is None
        assert state["residual_owner_id"] == "old"
    else:
        assert state["transition_state"] == "idle"
        assert state["active_owner_id"] == "old"
        assert state["service_epoch"] == 2
        assert previous.active_epoch == 2
    with pytest.raises(BuildIdentityError):
        identity_guard.require_activation_identity("old", 2, "wrong-token")


def test_actual_old_timer_cannot_activate_conflicting_new_host(monkeypatch: pytest.MonkeyPatch) -> None:
    current = frozen_identity()
    target = _candidate("zzz", fingerprint=current.fingerprint)
    other = _candidate("aaa", fingerprint="b" * 64)
    target["endpoint"] = replace(_EndpointState("zzz").endpoint(), activate_host=host_lifecycle.activate_local_host)
    state = _publish(target, other)
    monkeypatch.setattr(host_lifecycle, "_owner_id_from_package", lambda: "zzz")
    _old, timer, _transition = legacy_modules()
    timer_state = convergence._new_state()
    timer_state["elapsed_ticks"] = 8
    assert timer._tick(timer_state) is None
    assert state["active_owner_id"] is None
    assert state["transition_state"] == "failed"


def test_historical_rules_do_not_inherit_current_election_requirements(monkeypatch: pytest.MonkeyPatch) -> None:
    candidate = _candidate("historically-compatible")
    monkeypatch.setattr(election, "_WEB_API_VERSION", "future-api")
    monkeypatch.setattr(election, "_WEB_PROTOCOL_VERSION", 99)
    monkeypatch.setattr(election, "_CAPABILITY_ABI", 99)
    monkeypatch.setattr(election, "_REQUIRED_CAPABILITIES", frozenset({"future-capability"}))
    old_registry, _timer, _transition = legacy_modules()
    assert old_registry._select_active_candidate((candidate,)) is candidate
    assert _select_active_candidate((candidate,)) is None


def test_real_endpoint_rejects_new_clients_before_creation_but_cleanup_remains_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current = frozen_identity()
    active = _candidate("nexus_web", fingerprint=current.fingerprint)
    state = _publish(active, _candidate("conflict", fingerprint="b" * 64))
    state["active_owner_id"] = "nexus_web"
    state["convergence_state"] = "converged"
    state["service_epoch"] = state["tentative_service_epoch"] = 1
    monkeypatch.setattr(registry, "_owner_id_from_package", lambda: "nexus_web")
    with pytest.raises(BuildIdentityError):
        local_clients.initialize_provider_client({})
    assert not local_clients.has_provider_clients()
    local_clients.dispose_provider_client("never-created")
    # General committed-provider access must remain usable for existing clients.
    assert registry.require_current_provider().owner_id == "nexus_web"


def test_explicit_recovery_cleans_residue_without_activating_conflicting_target() -> None:
    first, second = _candidate("first"), _candidate("second", fingerprint="b" * 64)
    residual = _EndpointState("first", active_epoch=1)
    first["endpoint"] = residual.endpoint()
    state = _publish(first, second)
    transition._set_transition(state, state="activating", old_owner_id=None, next_owner_id="first", tentative_epoch=1)
    state["transition_state"] = "failed"
    state["residual_owner_id"] = "first"
    state["residual_service_epoch"] = 1
    with pytest.raises(BuildIdentityError):
        registry.recover()
    assert residual.active_epoch is None
    assert state["residual_owner_id"] is None
    assert state["active_owner_id"] is None
    assert state["transition_state"] == "idle"


@pytest.mark.parametrize("reclaimed", [False, True])
def test_bound_client_dispose_succeeds_even_when_followup_election_conflicts(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, reclaimed: bool
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = app.bind("already-bound")
    if reclaimed:
        evict_client_lease(scope_key=list_client_leases()[0].scope_key)
    state = registry._registry()
    registry._candidates(state)["conflict"] = _candidate("conflict", fingerprint="b" * 64)
    monkeypatch.setattr(provider, "maybe_transition", registry.maybe_transition)
    plugin.dispose()
    assert plugin.disposed
    assert not list_client_leases()
    assert not local_clients.has_provider_clients()


def test_old_facade_claim_is_rolled_back_when_real_new_endpoint_rejects_binding(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _use_web_app_state(monkeypatch, request)
    state = registry._registry()
    registry._candidates(state)["conflict"] = _candidate("conflict", fingerprint="b" * 64)
    # The existing facade fixture bypasses new selection like an old facade;
    # the actual endpoint and actual bind failure transaction still execute.
    with pytest.raises(WebOperationError):
        app.bind("rejected")
    assert not list_client_leases()
    assert not local_clients.has_provider_clients()
    assert not app._ACTIVE_APPS
    assert not app._FAILED_BIND_CLEANUPS


def test_new_facade_rejects_conflict_before_claiming_a_lease(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _use_web_app_state(monkeypatch, request)
    state = registry._registry()
    registry._candidates(state)["conflict"] = _candidate("conflict", fingerprint="b" * 64)
    monkeypatch.setattr(provider, "require_bind_provider", convergence.require_bind_provider)
    with pytest.raises(WebOperationError):
        app.bind("rejected-before-claim")
    assert not list_client_leases()
    assert not local_clients.has_provider_clients()
