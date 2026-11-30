from __future__ import annotations

from collections.abc import Iterator

import pytest

from nexus_web.contracts.provider import PROVIDER_REGISTRY_KEY
from nexus_web.provider import registry as provider_registry
from nexus_web.sharing import process_control_table, process_execution_table


@pytest.fixture(autouse=True)
def active_owner_state_control_plane() -> Iterator[None]:
    """Run source tests under the same owner control-plane shape as production."""

    control = process_control_table()
    execution = process_execution_table()
    saved_control = dict(control)
    saved_execution = dict(execution)
    control.clear()
    execution.clear()
    registry = provider_registry._new_registry()
    registry["active_owner_id"] = "nexus_web"
    registry["service_epoch"] = 1
    registry["tentative_service_epoch"] = 1
    control[PROVIDER_REGISTRY_KEY] = registry
    try:
        yield
    finally:
        control.clear()
        control.update(saved_control)
        execution.clear()
        execution.update(saved_execution)
