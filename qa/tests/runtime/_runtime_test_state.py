"""QA-owned reset helpers for process-shared runtime state."""

from __future__ import annotations

from nexus_web.backend.input import event_operator
from nexus_web.cef import secret_keys
from nexus_web.host.draw_loop import get_web_host_draw_loop_state
from nexus_web.host.draw_loop import scheduler as pump_scheduler
from nexus_web.host.lifecycle import get_web_host_lifecycle_state
from nexus_web.host.lifecycle.warmup import WebHostRuntimeWarmupOptions, get_web_host_runtime_warmup_state
from nexus_web.host.window import (
    area_lifecycle,
    auto_reload,
    display_refresh,
    display_scale,
    layer_coordination,
)


def reset_draw_loop_state() -> None:
    state = get_web_host_draw_loop_state()
    state.draw_handlers = {}
    state.draw_callback = None
    state.timer_registered = False
    state.timer_callback = None
    state.backend = None
    state.runtime = None
    state.registry = None
    state.downloader = None
    state.animation_redraw_leases.clear()
    state.frame_ready_by_session.clear()
    state.last_consumed_frame_sequence_by_session.clear()
    state.helper_epoch_by_session.clear()
    pump_scheduler.reset_pump_scheduler_state(state)


def reset_area_lifecycle_state() -> None:
    state = area_lifecycle.get_web_host_area_lifecycle_state()
    state.registry = None
    state.space_pointers_by_area.clear()
    state.space_pointers_by_record.clear()
    state.record_identity_by_key.clear()
    state.suspended_record_keys.clear()
    state.fullscreen_window_pointers = frozenset()
    state.live_area_keys = frozenset()


def reset_lifecycle_state() -> None:
    state = get_web_host_lifecycle_state()
    state.load_pre_handler = None
    state.load_post_handler = None
    state.load_post_fail_handler = None
    state.exit_pre_handler = None
    state.backend = None
    state.runtime = None
    state.registry = None
    state.shutdown_in_progress = False
    state.last_result = None


def reset_warmup_state() -> None:
    state = get_web_host_runtime_warmup_state()
    state.owner_id = None
    state.options = WebHostRuntimeWarmupOptions()
    state.backend = None
    state.timer_callback = None
    state.timer_registered = False
    state.attempts_remaining = 0
    state.policy_installed = False
    state.manual_stop_seen = False
    state.last_result = None


def reset_layer_coordination_state() -> None:
    state = layer_coordination._layer_state()
    state["ordering_dirty"] = False
    state["reasserting"] = False


def reset_auto_reload_state() -> None:
    state = auto_reload._process_auto_reload_state
    for root_state in tuple(state.roots.values()):
        auto_reload.close_web_auto_reload_root_scan(root_state)
    state.timer_registered = False
    state.timer_callback = None
    state.roots.clear()
    state.windows.clear()
    state.next_root_index = 0


def reset_display_refresh_state() -> None:
    state = display_refresh._process_display_refresh_state
    state.timer_registered = False
    state.timer_callback = None
    state.pending.clear()
    state.pending_geometry.clear()
    state.applied_geometry.clear()


def reset_display_scale_state() -> None:
    state = display_scale._process_display_scale_state
    state.timer_registered = False
    state.timer_callback = None
    state.pending.clear()
    state.multipliers.clear()


def reset_event_operator_state() -> None:
    state = event_operator._runtime()
    state["operator_class"] = None
    state["owner_token"] = None
    state["enabled"] = False
    state["callback"] = None
    state["timer_predicate"] = None
    state["windows"] = {}
    event_operator._local_event_operator_class = None


def reset_host_frame_master_key() -> None:
    with secret_keys._host_frame_master_key_lock:
        secret_keys._host_frame_master_key = None
