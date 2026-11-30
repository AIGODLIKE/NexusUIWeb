from __future__ import annotations

from collections.abc import Iterator
from typing import cast

import pytest

from nexus_web.contracts.errors import WebRuntimeUnavailableError
from nexus_web.host.session_port import BlenderWebSessionHostPort
from nexus_web.identity.resolution import shared_namespace
from nexus_web.runtime import manager as runtime_manager
from nexus_web.runtime.session.host_port import (
    WEB_SESSION_HOST_PORT_ABI,
    existing_web_session_host_port,
    install_web_session_host_port,
    require_web_session_host_port,
    uninstall_web_session_host_port,
)
from nexus_web.sharing.store import process_execution_table, shared_slot_key


def _port_slot_key() -> str:
    return shared_slot_key(shared_namespace("runtime"), "session_host_port")


@pytest.fixture(autouse=True)
def clear_session_host_port_slot() -> Iterator[None]:
    table = process_execution_table()
    table.pop(_port_slot_key(), None)
    yield
    table.pop(_port_slot_key(), None)


def test_session_host_port_install_duplicate_token_and_final_uninstall() -> None:
    first = BlenderWebSessionHostPort()
    second = BlenderWebSessionHostPort()

    assert install_web_session_host_port(first) is first
    assert install_web_session_host_port(first) is first
    assert existing_web_session_host_port() is first
    with pytest.raises(RuntimeError, match="already installed"):
        install_web_session_host_port(second)
    with pytest.raises(RuntimeError, match="cleanup token"):
        uninstall_web_session_host_port(second)
    assert existing_web_session_host_port() is first

    uninstall_web_session_host_port(first)
    assert existing_web_session_host_port() is None


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    (
        ("marker", "foreign.marker"),
        ("owner_id", "foreign.owner"),
        ("service_epoch", 99),
        ("state_kind", "foreign.state"),
        ("state_abi", WEB_SESSION_HOST_PORT_ABI + 1),
    ),
)
def test_session_host_port_rejects_binding_identity_mismatch(
    field: str,
    invalid_value: object,
) -> None:
    install_web_session_host_port(BlenderWebSessionHostPort())
    record = cast(dict[str, object], process_execution_table()[_port_slot_key()])
    record[field] = invalid_value

    with pytest.raises(WebRuntimeUnavailableError, match="Host port is unavailable"):
        require_web_session_host_port()


def test_web_runtime_missing_port_fails_before_helper_pool_side_effect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_helper_pool(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("helper pool must not be touched without a Host port")

    monkeypatch.setattr(runtime_manager, "get_process_helper_pool", unexpected_helper_pool)

    with pytest.raises(WebRuntimeUnavailableError, match="Host port is not installed"):
        runtime_manager.WebRuntime.create()
