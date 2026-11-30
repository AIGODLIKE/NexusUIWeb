from __future__ import annotations

import sys
from collections.abc import Iterator
from types import ModuleType
from typing import cast

import pytest

from nexus_web.provider import registry as provider_registry
from nexus_web.provider.transition import reset_transition
from nexus_web.sharing import (
    activate_client_lease,
    claim_client_lease,
    get_owner_capability,
    list_client_leases,
    list_plugin_presence_records,
    list_provider_records,
    process_anchor,
    process_control_table,
    process_execution_table,
    process_infrastructure_table,
    publish_owner_capability,
    revoke_owner_capabilities,
    setdefault_process_infrastructure,
)
from nexus_web.sharing import cross_host as sharing_cross_host
from nexus_web.sharing.cross_host import get_cross_host_value, set_cross_host_value

_ANCHOR_NAME = "_nexus_web_process_anchor_v1"


@pytest.fixture(autouse=True)
def restore_anchor_tables() -> Iterator[None]:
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


def _active_registry(*, owner_id: str = "nexus_web", service_epoch: int = 1) -> dict[str, object]:
    registry = provider_registry._new_registry()
    registry["candidates"] = {owner_id: {}}
    registry["active_owner_id"] = owner_id
    registry["service_epoch"] = service_epoch
    process_control_table()["provider_registry_v2"] = registry
    return registry


def test_process_anchor_is_one_fixed_neutral_module() -> None:
    first = process_anchor()
    second = process_anchor()

    assert first is second
    assert sys.modules[_ANCHOR_NAME] is first
    assert isinstance(first, ModuleType)
    assert first.__nexus_web_process_anchor__ == "nexus_web.process_anchor"
    assert first.schema_version == 1
    assert isinstance(first.control_plane, dict)
    assert isinstance(first.execution_state, dict)


def test_process_anchor_rejects_foreign_same_name_without_overwrite() -> None:
    original = sys.modules[_ANCHOR_NAME]
    foreign = ModuleType(_ANCHOR_NAME)
    sys.modules[_ANCHOR_NAME] = foreign
    try:
        with pytest.raises(RuntimeError, match="marker is invalid"):
            process_anchor()
        assert sys.modules[_ANCHOR_NAME] is foreign
    finally:
        sys.modules[_ANCHOR_NAME] = original


def test_cross_host_protocol_has_no_module_local_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable() -> dict[str, object]:
        raise RuntimeError("Blender driver namespace unavailable")

    monkeypatch.setattr(sharing_cross_host, "driver_namespace", unavailable)
    with pytest.raises(RuntimeError, match="driver namespace unavailable"):
        get_cross_host_value("nexus_viewport_cohost.test")
    with pytest.raises(RuntimeError, match="driver namespace unavailable"):
        set_cross_host_value("nexus_viewport_cohost.test", "web")


def test_control_plane_and_leases_survive_a_driver_namespace_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    driver_values: dict[str, object] = {}
    monkeypatch.setattr(sharing_cross_host, "driver_namespace", lambda: driver_values)
    registry = _active_registry()
    lease = claim_client_lease(
        plugin_id="plugin.file",
        client_key="client.file",
        normalized_root=None,
        provider_owner_id="nexus_web",
        service_epoch=1,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)
    set_cross_host_value("nexus_viewport_cohost.layer_top", "web")

    driver_values.clear()

    assert process_control_table()["provider_registry_v2"] is registry
    assert len(list_client_leases()) == 1
    assert list_client_leases()[0].client_instance_id == lease.client_instance_id
    assert get_cross_host_value("nexus_viewport_cohost.layer_top") is None


def test_owner_runtime_state_is_recreated_for_a_new_service_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus_web.host.lifecycle import runtime as host_lifecycle
    from nexus_web.host.lifecycle import warmup as host_warmup
    from nexus_web.runtime.helper import pool as helper_pool

    monkeypatch.setattr(helper_pool, "_process_helper_pool", None)
    registry = _active_registry(service_epoch=1)

    first_lifecycle = host_lifecycle.get_web_host_lifecycle_state()
    first_warmup = host_warmup.get_web_host_runtime_warmup_state()
    first_pool = helper_pool.get_process_helper_pool(runtime_id="runtime_first")

    process_execution_table().clear()
    registry["service_epoch"] = 2

    assert host_lifecycle.get_web_host_lifecycle_state() is not first_lifecycle
    assert host_warmup.get_web_host_runtime_warmup_state() is not first_warmup
    assert helper_pool.get_process_helper_pool(runtime_id="runtime_second") is not first_pool


def test_provider_and_plugin_records_are_read_only_projections() -> None:
    registry = _active_registry()
    registry["candidates"] = {
        "nexus_web": {
            "owner_id": "nexus_web",
            "publisher_id": "nexus_web.provider",
            "runtime_root": "nexus_web",
            "priority": 4,
        }
    }
    lease = claim_client_lease(
        plugin_id="plugin.records",
        client_key="client.records",
        normalized_root=None,
        provider_owner_id="nexus_web",
        service_epoch=1,
    )
    activate_client_lease(scope_key=lease.scope_key, client_instance_id=lease.client_instance_id)

    assert list_provider_records()[0].owner_id == "nexus_web"
    assert list_plugin_presence_records()[0].plugin_id == "plugin.records"
    assert "providers" not in process_control_table()
    assert "cleanup" not in process_control_table()


def test_process_infrastructure_is_setdefault_and_identity_stable() -> None:
    first = object()
    second = object()

    assert (
        setdefault_process_infrastructure(
            namespace="nexus_web.test.infrastructure",
            name="keepalive",
            infrastructure_kind="test.keepalive",
            infrastructure_abi=1,
            factory=lambda: first,
        )
        is first
    )
    assert (
        setdefault_process_infrastructure(
            namespace="nexus_web.test.infrastructure",
            name="keepalive",
            infrastructure_kind="test.keepalive",
            infrastructure_abi=1,
            factory=lambda: second,
        )
        is first
    )
    with pytest.raises(RuntimeError, match="identity mismatch"):
        setdefault_process_infrastructure(
            namespace="nexus_web.test.infrastructure",
            name="keepalive",
            infrastructure_kind="test.keepalive",
            infrastructure_abi=2,
            factory=object,
        )


def test_owner_neutral_capability_resolves_only_committed_generation() -> None:
    registry = _active_registry(service_epoch=3)

    def capability() -> str:
        return "active"

    publish_owner_capability(
        namespace="nexus_web.test.infrastructure",
        name="callback",
        capability_abi=1,
        capability=capability,
    )
    assert (
        get_owner_capability(
            namespace="nexus_web.test.infrastructure",
            name="callback",
            capability_abi=1,
        )
        is capability
    )
    registry["transition_state"] = "quiescing"
    assert (
        get_owner_capability(
            namespace="nexus_web.test.infrastructure",
            name="callback",
            capability_abi=1,
        )
        is None
    )


def test_macos_ime_trampoline_resolves_each_committed_generation() -> None:
    from nexus_web.runtime.input.ime.platform.macos import _tic_runtime

    registry = _active_registry(service_epoch=3)
    first_session = object()
    second_session = object()
    publish_owner_capability(
        namespace="nexus_web.runtime.input.ime.platform.macos.text_input_client",
        name="active_session",
        capability_abi=1,
        capability=lambda: first_session,
    )

    assert _tic_runtime._active_session_or_none() is first_session
    registry["service_epoch"] = 4
    assert _tic_runtime._active_session_or_none() is None
    registry["service_epoch"] = 3
    registry["transition_state"] = "quiescing"
    registry["transition_token"] = "transition_test"
    registry["transition_old_owner_id"] = "nexus_web"
    registry["transition_next_owner_id"] = "nexus_web"
    registry["tentative_service_epoch"] = 4
    revoke_owner_capabilities(
        owner_id="nexus_web",
        service_epoch=3,
        transition_token="transition_test",
    )
    registry["service_epoch"] = 4
    reset_transition(registry)
    publish_owner_capability(
        namespace="nexus_web.runtime.input.ime.platform.macos.text_input_client",
        name="active_session",
        capability_abi=1,
        capability=lambda: second_session,
    )
    assert _tic_runtime._active_session_or_none() is second_session


def test_anchor_tables_contain_only_string_keys() -> None:
    for table in (
        process_control_table(),
        process_execution_table(),
        process_infrastructure_table(),
        cast(dict[str, object], process_anchor().shared_objects),
    ):
        assert all(isinstance(key, str) for key in table)
