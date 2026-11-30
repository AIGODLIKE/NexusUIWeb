from __future__ import annotations

import pytest

import nexus_web.sharing.cross_host as sharing_cross_host
from nexus_web.host import (
    clear_web_window_records,
    reset_web_host_pointer_state,
)
from nexus_web.host.input.events import pointer_adapter as host_events
from nexus_web.host.window import layer_coordination as host_layer_coordination
from nexus_web.runtime.helper import host_policy as helper_policy
from nexus_web.runtime.source.resource_resolver import clear_web_resource_roots
from nexus_web.sharing.cross_host import set_cross_host_value
from qa.tests.runtime._runtime_test_state import (
    reset_area_lifecycle_state,
    reset_auto_reload_state,
    reset_display_refresh_state,
    reset_display_scale_state,
    reset_draw_loop_state,
    reset_layer_coordination_state,
    reset_lifecycle_state,
    reset_warmup_state,
)

_TEST_DRIVER_NAMESPACE: dict[str, object] = {}


@pytest.fixture(autouse=True)
def clear_host_test_state(monkeypatch: pytest.MonkeyPatch) -> None:
    _TEST_DRIVER_NAMESPACE.clear()
    monkeypatch.setattr(sharing_cross_host, "driver_namespace", lambda: _TEST_DRIVER_NAMESPACE)
    # Owner-state tables outlive a single test, so lifecycle and warmup slots
    # keep returning the same instance. Reset their fields in place so tests
    # still start from clean process-owned state.
    reset_lifecycle_state()
    reset_area_lifecycle_state()
    reset_warmup_state()
    # Warmup/file-load tests publish into the same owner-state slot; drop those
    # entries so policy reads in later tests stay isolated too.
    helper_policy._host_web_runtime_policies().clear()
    clear_web_window_records()
    reset_web_host_pointer_state()
    # Display watchers keep process-level timer bookkeeping; reset them so an
    # ensure call in one test cannot leak into the next.
    reset_display_refresh_state()
    reset_display_scale_state()
    reset_auto_reload_state()
    # The draw-loop state shares the same owner-state slot; reset it so
    # a test that registers the loop without an explicit state= cannot leak the
    # fake backend/runtime into a later test.
    reset_draw_loop_state()
    host_events.clear_pointer_button_sample_cache()
    reset_layer_coordination_state()
    set_cross_host_value(host_layer_coordination.VIEWPORT_LAYER_TOP_KEY, None)
    set_cross_host_value(host_layer_coordination.WEB_REASSERT_KEY, None)
    set_cross_host_value(host_layer_coordination.CORE_REASSERT_KEY, None)
    clear_web_resource_roots()
