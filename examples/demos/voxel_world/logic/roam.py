"""First-person roam mode for Voxel World.

The bridge entry points (``schedule_enter`` / ``request_exit``) manage one
module-level session: entering schedules a one-shot timer that invokes the
modal walk operator on the largest 3D viewport, so WASD / Space / mouse input
is captured by Blender itself and the web panel never needs keyboard focus.
Left mouse digs the block under the crosshair (hold to keep digging): the
pure physics in ``physics`` keeps a session copy of the world's excavations,
and ``actions.apply_excavation`` commits each excavation by rebuilding just
the touched terrain tiles or flora object. This module feeds input, writes the
viewport camera, and handles cleanup. Camera math is plain Python (the view quaternion as a 4-tuple)
because examples reaches Blender exclusively through ``examples.shared._blender``
— no direct mathutils import.

Camera basis: with ``yaw == pitch == 0`` the view looks along world +Y with
world +Z up, matching the block axes (block +Z == world +Y, block +Y == world
+Z). ``view_rotation = q_yaw ⊗ q_tilt`` with ``q_yaw`` around world Z and
``q_tilt = 90° + pitch`` around world X, which expands to the 4-tuple in
``_view_quaternion``.

bpy is only reached through the examples adapter (``examples.shared._blender``);
this module is import-safe without Blender.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from typing import Protocol, cast

from ....i18n import native as _i18n
from ....shared import _blender, _surface_adapter
from ....shared._constants import _VOXEL_WORLD_ROAM_OPERATOR_IDNAME
from . import actions as _actions
from . import physics
from .physics import MotionIntent, RoverState, TerrainCollision

_ROAM_STATE_EVENT = "plugin.voxel_world.roam.state"
_PHASE_ENTERING = "entering"
_PHASE_ACTIVE = "active"
_PHASE_EXITING = "exiting"
_PHASE_IDLE = "idle"
_TICK_SECONDS = 1.0 / 60.0
_MOUSE_SENSITIVITY = 0.0024  # radians per pixel of mouse travel
_MAX_MOUSE_DELTA = 500.0  # bigger jumps are cursor-warp artifacts, not intent
_WARP_ECHO_TOLERANCE = 1.5  # px around the warp target that count as echoes
_VIEW_DISTANCE = 0.05
_EXIT_VIEW_DISTANCE = 6.0  # comfortable orbit pivot restored on exit
_CLIP_START = 0.01
_ROOT_SCALE = 0.1
_EXCAVATE_INTERVAL_SECONDS = 0.31
_ROAM_EXPOSURE_OFFSET = -0.28

_WalkEmit = Callable[[str, object], None]

_walk_emit: _WalkEmit | None = None
_session: dict[str, object] | None = None


class _WalkOperatorState(Protocol):
    """Per-invocation attributes stored on the modal operator instance."""

    saved_clip_start: float
    saved_view_perspective: str
    saved_render_scene: object | None
    saved_render_engine: str | None
    saved_eevee_raytracing: bool | None
    saved_exposure: float | None
    saved_shading_type: str | None
    applied_render_engine: str | None
    applied_eevee_raytracing: bool | None
    applied_exposure: float | None
    applied_shading_type: str | None
    session: dict[str, object]
    timer: object | None
    overlay_handle: _blender.View3DRoamOverlayHandle | None
    area: object
    region: object
    window: object
    pressed: set[str]
    prev_time: float
    last_warp: tuple[int, int] | None
    saved_show_overlays: bool
    closed_sidebar: bool
    lmb_held: bool
    dig_cooldown: float


# ---------------------------------------------------------------------------
# Bridge entry points and session state
# ---------------------------------------------------------------------------


def bind_walk_emit(emit: _WalkEmit | None) -> None:
    global _walk_emit  # noqa: PLW0603 - demo module wiring mirrors the bridge lifecycle.
    _walk_emit = emit


def schedule_enter() -> dict[str, object]:
    """Create the walk session and defer the operator invoke to a timer beat."""

    global _session  # noqa: PLW0603 - one walk session per Blender process.
    if _session is not None:
        phase = str(_session.get("phase", _PHASE_EXITING))
        return {
            "phase": phase,
            "status": f"already_{phase}",
        }
    source = _actions.last_world()
    if source is None:
        return {"phase": _PHASE_IDLE, "status": "no_world"}
    if _actions.build_in_progress():
        # Tiles only become individually rebuildable once the stream placed
        # them all; digging mid-growth would leave stale visuals behind.
        return {"phase": _PHASE_IDLE, "status": "building"}
    world = TerrainCollision.from_world(source)
    world.removed_cells.update(_actions.excavated_cells())
    player = RoverState(feet=physics.locate_spawn(world))
    bpy = _blender.load_bpy_module()
    if bpy is None:
        return {"phase": _PHASE_IDLE, "status": "bpy_unavailable"}
    app = getattr(bpy, "app", None)
    timers = getattr(app, "timers", None)
    register = getattr(timers, "register", None)
    if not callable(register):
        return {"phase": _PHASE_IDLE, "status": "timer_unavailable"}
    _session = {
        "world": world,
        "source": source,
        "player": player,
        "phase": _PHASE_ENTERING,
    }
    try:
        register(_invoke_walk_operator, first_interval=0.0)
    except (RuntimeError, TypeError):
        _session = None
        return {"phase": _PHASE_IDLE, "status": "schedule_failed"}
    _emit_walk_state(_PHASE_ENTERING, "requested")
    return {"phase": _PHASE_ENTERING, "status": "entering"}


def request_exit(*, restore_scene: bool = False) -> dict[str, object]:
    """Ask the running operator to finish on its next timer beat."""

    session = _session
    if session is None:
        if restore_scene:
            _actions.restore_scene_state()
        return {"phase": _PHASE_IDLE, "status": "not_active"}
    if restore_scene:
        session["restore_scene_on_exit"] = True
    if session.get("phase") != _PHASE_EXITING:
        session["phase"] = _PHASE_EXITING
        _emit_walk_state(_PHASE_EXITING, "requested")
    return {"phase": _PHASE_EXITING, "status": "exit_requested"}


def abandon_for_file_load() -> None:
    """Drop references that cannot survive Blender replacing the current file."""

    global _session  # noqa: PLW0603 - the old file's session is no longer usable.
    _session = None
    _actions.restore_scene_state()


def _emit_walk_state(phase: str, reason: str) -> None:
    emit = _walk_emit
    if emit is None:
        return
    try:
        emit(_ROAM_STATE_EVENT, {"phase": phase, "reason": reason})
    except (ReferenceError, RuntimeError):
        # The bridge is already disposed (panel closed or addon shutting
        # down); nobody is left to notify.
        return


def _abort_enter(reason: str) -> None:
    global _session  # noqa: PLW0603 - dropping the session that failed to start.
    session = _session
    _session = None
    _emit_walk_state(_PHASE_IDLE, reason)
    if session is not None and bool(session.get("restore_scene_on_exit")):
        _actions.restore_scene_state()


# ---------------------------------------------------------------------------
# Operator invoke (runs once on a timer beat, in the main thread)
# ---------------------------------------------------------------------------


def _invoke_walk_operator() -> None:
    session = _session
    bpy = _blender.load_bpy_module()
    if session is None:
        return
    if bpy is None:
        _abort_enter("bpy_unavailable")
        return
    if session.get("phase") != _PHASE_ENTERING:
        _abort_enter("enter_cancelled")
        return
    target = _find_view3d_target(bpy)
    if target is None:
        _abort_enter("no_viewport")
        return
    window, area, region = target
    ops_root = getattr(bpy, "ops", None)
    ops_group = getattr(ops_root, "nexus_web_ui", None)
    walk_operator = getattr(ops_group, "voxel_world_roam", None)
    context = getattr(bpy, "context", None)
    temp_override = getattr(context, "temp_override", None)
    if not callable(walk_operator) or not callable(temp_override):
        _abort_enter("invoke_unavailable")
        return
    if not _yield_web_input_to_blender():
        _abort_enter("input_handoff_failed")
        return
    result: object = None
    try:
        with temp_override(window=window, area=area, region=region):
            result = walk_operator("INVOKE_DEFAULT")
    except (RuntimeError, TypeError):
        _abort_enter("invoke_failed")
        return
    if (not isinstance(result, set) or "RUNNING_MODAL" not in result) and _session is session:
        _abort_enter("invoke_rejected")


def _yield_web_input_to_blender() -> bool:
    """Release the Web host before Blender's modal walk operator takes input."""

    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        return False
    try:
        runtime_adapter.yield_web_input_to_blender()
    except (ImportError, RuntimeError):
        return False
    return True


def _find_view3d_target(bpy: object) -> tuple[object, object, object] | None:
    """Largest VIEW_3D area across all windows: (window, area, window-region)."""

    return _blender.find_largest_view3d_target(bpy)


# ---------------------------------------------------------------------------
# Modal operator
# ---------------------------------------------------------------------------


def make_operator_class(operator_base: type[object]) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "First-person roam through Voxel World (WASD, Space, mouse, Esc).",
        "bl_idname": _VOXEL_WORLD_ROAM_OPERATOR_IDNAME,
        "bl_label": "Voxel World Roam",
        "invoke": _operator_invoke,
        "modal": _operator_modal,
        "cancel": _operator_cancel,
    }
    return type("NEXUS_WEB_UI_OT_voxel_world_roam", (operator_base,), namespace)


def _restore_failed_invoke_view(
    space: object,
    region_3d: object,
    op: _WalkOperatorState,
) -> None:
    try:
        space.clip_start = op.saved_clip_start
        region_3d.view_perspective = op.saved_view_perspective
    except (RuntimeError, ReferenceError):
        return


def _operator_invoke(self: object, context: object, event: object) -> set[str]:
    del event
    session = _session
    if session is None or session.get("phase") != _PHASE_ENTERING:
        return {"CANCELLED"}
    area = getattr(context, "area", None)
    if getattr(area, "type", None) != "VIEW_3D":
        return {"CANCELLED"}
    region = getattr(context, "region", None)
    window = getattr(context, "window", None)
    window_manager = getattr(context, "window_manager", None)
    spaces = getattr(area, "spaces", None)
    space = getattr(spaces, "active", None)
    region_3d = getattr(space, "region_3d", None)
    event_timer_add = getattr(window_manager, "event_timer_add", None)
    modal_handler_add = getattr(window_manager, "modal_handler_add", None)
    if (
        region is None
        or window is None
        or region_3d is None
        or not callable(event_timer_add)
        or not callable(modal_handler_add)
    ):
        return {"CANCELLED"}
    op = cast(_WalkOperatorState, self)
    op.saved_clip_start = float(getattr(space, "clip_start", _CLIP_START))
    op.saved_view_perspective = str(getattr(region_3d, "view_perspective", "PERSP"))
    try:
        space.clip_start = _CLIP_START
        region_3d.view_perspective = "PERSP"
    except RuntimeError:
        _restore_failed_invoke_view(space, region_3d, op)
        return {"CANCELLED"}
    bpy = _blender.load_bpy_module()
    overlay_handle = (
        None
        if bpy is None
        else _blender.add_view3d_roam_overlay(
            bpy,
            area,
            region,
            exit_label=_i18n.iface("Esc Exit"),
        )
    )
    if overlay_handle is None:
        _restore_failed_invoke_view(space, region_3d, op)
        return {"CANCELLED"}
    try:
        timer = event_timer_add(_TICK_SECONDS, window=window)
    except (RuntimeError, TypeError):
        _blender.remove_view3d_roam_overlay(overlay_handle)
        _restore_failed_invoke_view(space, region_3d, op)
        return {"CANCELLED"}
    try:
        modal_handler_add(self)
    except (RuntimeError, TypeError):
        _blender.remove_view3d_roam_overlay(overlay_handle)
        event_timer_remove = getattr(window_manager, "event_timer_remove", None)
        if callable(event_timer_remove):
            try:
                event_timer_remove(timer)
            except (RuntimeError, ReferenceError):
                pass  # the hosting window died during invoke
        _restore_failed_invoke_view(space, region_3d, op)
        return {"CANCELLED"}
    op.timer = timer
    op.overlay_handle = overlay_handle
    op.session = session
    op.area = area
    op.region = region
    op.window = window
    op.pressed = set()
    op.prev_time = time.perf_counter()
    op.last_warp = None
    op.saved_show_overlays = True
    op.saved_render_scene = None
    op.saved_render_engine = None
    op.saved_eevee_raytracing = None
    op.saved_exposure = None
    op.saved_shading_type = None
    op.applied_render_engine = None
    op.applied_eevee_raytracing = None
    op.applied_exposure = None
    op.applied_shading_type = None
    op.closed_sidebar = False
    op.lmb_held = False
    op.dig_cooldown = 0.0
    try:
        _apply_camera(op, session)
        _warp_cursor_to_center(op)
        cursor_modal_set = getattr(window, "cursor_modal_set", None)
        if callable(cursor_modal_set):
            # The physical pointer still recenters for input, but it must never
            # double as the crosshair: cursor warps are asynchronous to redraw.
            cursor_modal_set("NONE")
    except (RuntimeError, ReferenceError, TypeError, AttributeError):
        _finish_operator(
            op,
            context,
            session,
            reason="invoke_failed",
            restore=_operator_area_valid(op),
        )
        return {"CANCELLED"}
    try:
        _enter_viewport_chrome(op)
    except (ReferenceError, RuntimeError, TypeError, AttributeError):
        # Chrome (EEVEE switch, overlay, sidebar) is cosmetic: it must never
        # block entering the walk mode itself.
        pass
    session["phase"] = _PHASE_ACTIVE
    _emit_walk_state(_PHASE_ACTIVE, "entered")
    _tag_area_redraw(op.area)
    return {"RUNNING_MODAL"}


def _operator_modal(self: object, context: object, event: object) -> set[str]:
    op = cast(_WalkOperatorState, self)
    session = op.session
    if _session is not session:
        _finish_operator(op, context, session, reason="session_lost")
        return {"CANCELLED"}
    event_type = str(getattr(event, "type", ""))
    event_value = str(getattr(event, "value", ""))
    if event_type == "ESC" and event_value == "PRESS":
        _finish_operator(op, context, session, reason="esc")
        return {"FINISHED"}
    if event_type == "WINDOW_DEACTIVATE":
        _finish_operator(
            op,
            context,
            session,
            reason="window_deactivated",
            restore=_operator_area_valid(op),
        )
        return {"CANCELLED"}
    if session.get("phase") == _PHASE_EXITING:
        _finish_operator(op, context, session, reason="requested")
        return {"FINISHED"}
    if session.get("phase") != _PHASE_ACTIVE:
        return {"PASS_THROUGH"}
    if event_type == "TIMER":
        # Blender does not preserve a reliably comparable Python identity for
        # window-manager timers across event wrappers. This operator owns the
        # modal input stream while active, so any timer event is a safe pulse;
        # ``prev_time`` still supplies the real elapsed time to physics.
        if not _operator_area_valid(op):
            _finish_operator(op, context, session, reason="area_lost", restore=False)
            return {"CANCELLED"}
        now = time.perf_counter()
        dt = now - op.prev_time
        op.prev_time = now
        pressed = op.pressed
        move_input = MotionIntent(
            forward=(1.0 if "W" in pressed else 0.0) - (1.0 if "S" in pressed else 0.0),
            sideways=(1.0 if "D" in pressed else 0.0) - (1.0 if "A" in pressed else 0.0),
            jump="SPACE" in pressed,
        )
        world = cast(TerrainCollision, session["world"])
        player = cast(RoverState, session["player"])
        try:
            player = physics.advance(world, player, move_input, dt)
            session["player"] = player
            _apply_camera(op, session)
            _tag_area_redraw(op.area)
            if op.lmb_held:
                op.dig_cooldown -= dt
                if op.dig_cooldown <= 0.0:
                    _try_dig(session)
                    op.dig_cooldown = _EXCAVATE_INTERVAL_SECONDS
        except (RuntimeError, ReferenceError):
            # The viewport died between the validity check and the writes.
            _finish_operator(op, context, session, reason="area_lost", restore=False)
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}
    if event_type in ("W", "A", "S", "D", "SPACE"):
        if event_value in ("PRESS", "DOWN"):
            op.pressed.add(event_type)
        elif event_value == "RELEASE":
            op.pressed.discard(event_type)
        return {"RUNNING_MODAL"}
    if event_type == "LEFTMOUSE":
        if event_value in ("PRESS", "DOWN"):
            op.lmb_held = True
            op.dig_cooldown = _EXCAVATE_INTERVAL_SECONDS
            _try_dig(session)
        elif event_value == "RELEASE":
            op.lmb_held = False
        return {"RUNNING_MODAL"}
    if event_type == "MOUSEMOVE":
        if _handle_mouse(op, event, session):
            try:
                _apply_camera(op, session)
                _tag_area_redraw(op.area)
            except (RuntimeError, ReferenceError):
                _finish_operator(op, context, session, reason="area_lost", restore=False)
                return {"CANCELLED"}
        return {"RUNNING_MODAL"}
    # This modal is an exclusive first-person input mode. In particular, do
    # not let the still-open Web window reacquire keyboard or cursor ownership.
    return {"RUNNING_MODAL"}


def _operator_cancel(self: object, context: object) -> None:
    """Blender aborts the modal externally (file load, addon disable, ...)."""

    op = cast(_WalkOperatorState, self)
    _finish_operator(
        op,
        context,
        op.session,
        reason="cancelled",
        restore=_operator_area_valid(op),
    )


def _finish_operator(
    op: _WalkOperatorState,
    context: object,
    session: dict[str, object] | None,
    *,
    reason: str,
    restore: bool = True,
) -> None:
    global _session  # noqa: PLW0603 - clearing the one walk session.
    owns_session = session is not None and _session is session
    op.pressed.clear()
    op.lmb_held = False
    timer = op.timer
    if timer is not None:
        try:
            window_manager = getattr(context, "window_manager", None)
            event_timer_remove = getattr(window_manager, "event_timer_remove", None)
            if callable(event_timer_remove):
                event_timer_remove(timer)
        except (RuntimeError, ReferenceError):
            pass  # the window hosting the timer is already gone
        op.timer = None
    _blender.remove_view3d_roam_overlay(op.overlay_handle)
    op.overlay_handle = None
    try:
        cursor_modal_restore = getattr(op.window, "cursor_modal_restore", None)
        if callable(cursor_modal_restore):
            cursor_modal_restore()
    except (RuntimeError, ReferenceError):
        pass  # the window is already gone
    if restore:
        _restore_view(op, session)
    _restore_scene_render_settings(op)
    if session is not None and bool(session.get("restore_scene_on_exit")):
        _actions.restore_scene_state()
    if owns_session:
        _session = None
        _emit_walk_state(_PHASE_IDLE, reason)


def _restore_view(op: _WalkOperatorState, session: dict[str, object] | None) -> None:
    try:
        spaces = getattr(op.area, "spaces", None)
        space = getattr(spaces, "active", None)
        region_3d = getattr(space, "region_3d", None)
        if region_3d is None:
            return
        space.clip_start = op.saved_clip_start
        if session is not None:
            # Seamless exit: keep the rendered frame, only move the orbit
            # pivot forward so regular navigation feels normal afterwards.
            world = cast(TerrainCollision, session["world"])
            player = cast(RoverState, session["player"])
            world_x, world_y, world_z = _eye_world(world, player)
            forward_x, forward_y, forward_z = _forward_vector(player.yaw, player.pitch)
            region_3d.view_location = (
                world_x + forward_x * _EXIT_VIEW_DISTANCE,
                world_y + forward_y * _EXIT_VIEW_DISTANCE,
                world_z + forward_z * _EXIT_VIEW_DISTANCE,
            )
            region_3d.view_distance = _EXIT_VIEW_DISTANCE
        region_3d.view_perspective = op.saved_view_perspective
        _restore_viewport_chrome(op)
        _tag_area_redraw(op.area)
    except (RuntimeError, ReferenceError):
        # The viewport died while roaming (area split or closed); nothing
        # is left to restore.
        return


def _operator_area_valid(op: _WalkOperatorState) -> bool:
    try:
        if getattr(op.area, "type", None) != "VIEW_3D":
            return False
        spaces = getattr(op.area, "spaces", None)
        space = getattr(spaces, "active", None)
        return getattr(space, "region_3d", None) is not None
    except (RuntimeError, ReferenceError):
        return False


# ---------------------------------------------------------------------------
# Input and camera helpers
# ---------------------------------------------------------------------------


def _dig_target(session: dict[str, object]) -> tuple[int, int, int] | None:
    """The diggable block under the crosshair right now, or None."""

    world = cast(TerrainCollision, session["world"])
    player = cast(RoverState, session["player"])
    eye_x, eye_y, eye_z = physics.eye_point(player)
    direction = physics.view_direction(player.yaw, player.pitch)
    hit = physics.trace_cells(world, (eye_x, eye_y, eye_z), direction, physics.REACH)
    if hit is None:
        return None
    cell, _face_normal = hit
    if not physics.is_excavatable(world, *cell):
        return None
    return cell


def _try_dig(session: dict[str, object]) -> None:
    """Dig the block under the crosshair: physics first (the removed set, so
    the hole is instantly walkable), then the touched tiles/tree object."""

    cell = _dig_target(session)
    if cell is None:
        return
    world = cast(TerrainCollision, session["world"])
    if not world.remove(*cell):
        return
    if not _actions.apply_excavation(cast(dict[str, object], session["source"]), world.removed_cells, cell):
        world.removed_cells.discard(cell)


def _handle_mouse(op: _WalkOperatorState, event: object, session: dict[str, object]) -> bool:
    center = _region_center(op)
    if center is None:
        return False
    center_x, center_y = center
    mouse_x = float(getattr(event, "mouse_x", center_x))
    mouse_y = float(getattr(event, "mouse_y", center_y))
    last_warp = op.last_warp
    if (
        last_warp is not None
        and abs(mouse_x - last_warp[0]) <= _WARP_ECHO_TOLERANCE
        and abs(mouse_y - last_warp[1]) <= _WARP_ECHO_TOLERANCE
    ):
        # Echo of our own cursor_warp (macOS reports it up to ~1px off the
        # requested pixel); swallowing it breaks the warp->event->warp loop.
        return False
    delta_x = mouse_x - center_x
    delta_y = mouse_y - center_y
    if abs(delta_x) < 1.0 and abs(delta_y) < 1.0:
        # Sub-pixel residue; the physical cursor is not re-warped, so real
        # slow motion still adds up across events.
        return False
    changed = False
    if abs(delta_x) <= _MAX_MOUSE_DELTA and abs(delta_y) <= _MAX_MOUSE_DELTA:
        player = cast(RoverState, session["player"])
        session["player"] = RoverState(
            feet=player.feet,
            yaw=player.yaw - delta_x * _MOUSE_SENSITIVITY,
            pitch=physics.limit_pitch(player.pitch + delta_y * _MOUSE_SENSITIVITY),
            velocity=player.velocity,
            grounded=player.grounded,
        )
        changed = True
    _warp_cursor(op, center_x, center_y)
    return changed


def _region_center(op: _WalkOperatorState) -> tuple[float, float] | None:
    """Region center in window coordinates (what cursor_warp expects)."""

    region = op.region
    try:
        region_x = float(region.x)
        region_y = float(region.y)
        region_width = float(region.width)
        region_height = float(region.height)
    except (TypeError, ReferenceError):
        return None
    return (region_x + region_width / 2.0, region_y + region_height / 2.0)


def _warp_cursor_to_center(op: _WalkOperatorState) -> None:
    center = _region_center(op)
    if center is None:
        return
    _warp_cursor(op, center[0], center[1])


def _warp_cursor(op: _WalkOperatorState, x: float, y: float) -> None:
    cursor_warp = getattr(op.window, "cursor_warp", None)
    if not callable(cursor_warp):
        return
    target = (int(round(x)), int(round(y)))
    try:
        cursor_warp(*target)
    except (RuntimeError, ReferenceError):
        return  # the window is already gone
    op.last_warp = target


def _apply_camera(op: _WalkOperatorState, session: dict[str, object]) -> None:
    spaces = getattr(op.area, "spaces", None)
    space = getattr(spaces, "active", None)
    region_3d = getattr(space, "region_3d", None)
    if region_3d is None:
        return
    world = cast(TerrainCollision, session["world"])
    player = cast(RoverState, session["player"])
    world_x, world_y, world_z = _eye_world(world, player)
    forward_x, forward_y, forward_z = _forward_vector(player.yaw, player.pitch)
    region_3d.view_rotation = _view_quaternion(player.yaw, player.pitch)
    region_3d.view_location = (
        world_x + forward_x * _VIEW_DISTANCE,
        world_y + forward_y * _VIEW_DISTANCE,
        world_z + forward_z * _VIEW_DISTANCE,
    )
    region_3d.view_distance = _VIEW_DISTANCE


def _eye_world(world: TerrainCollision, player: RoverState) -> tuple[float, float, float]:
    """Block-space eye position mapped into Blender world axes."""

    half = world.size / 2.0
    eye_x, eye_y, eye_z = physics.eye_point(player)
    return (
        (eye_x - half) * _ROOT_SCALE,
        (eye_z - half) * _ROOT_SCALE,
        eye_y * _ROOT_SCALE,
    )


def _view_quaternion(yaw: float, pitch: float) -> tuple[float, float, float, float]:
    """q_yaw(Z) ⊗ q_tilt(X) with tilt = 90° + pitch, as (w, x, y, z)."""

    half_yaw = yaw * 0.5
    half_tilt = (math.pi / 2.0 + pitch) * 0.5
    c1 = math.cos(half_yaw)
    s1 = math.sin(half_yaw)
    c2 = math.cos(half_tilt)
    s2 = math.sin(half_tilt)
    return (c1 * c2, c1 * s2, s1 * s2, s1 * c2)


def _forward_vector(yaw: float, pitch: float) -> tuple[float, float, float]:
    """View direction in world axes; horizontal part matches block forward."""

    cos_pitch = math.cos(pitch)
    return (-math.sin(yaw) * cos_pitch, math.cos(yaw) * cos_pitch, math.sin(pitch))


def _tag_area_redraw(area: object) -> None:
    try:
        tag_redraw = getattr(area, "tag_redraw", None)
        if callable(tag_redraw):
            tag_redraw()
    except (ReferenceError, RuntimeError):
        return


# ---------------------------------------------------------------------------
# Viewport chrome: EEVEE + raytracing in, overlay and N sidebar out. Every
# changed setting is restored on exit.
# ---------------------------------------------------------------------------


def _enter_viewport_chrome(op: _WalkOperatorState) -> None:
    bpy = _blender.load_bpy_module()
    if bpy is not None:
        scene = getattr(getattr(bpy, "context", None), "scene", None)
        op.saved_render_scene = scene
        try:
            render = getattr(scene, "render", None)
            engine = getattr(render, "engine", None)
            if isinstance(engine, str):
                op.saved_render_engine = engine
            eevee = getattr(scene, "eevee", None)
            raytracing = getattr(eevee, "use_raytracing", None)
            if isinstance(raytracing, bool):
                op.saved_eevee_raytracing = raytracing
            view_settings = getattr(scene, "view_settings", None)
            exposure = getattr(view_settings, "exposure", None)
            if isinstance(exposure, int | float) and not isinstance(exposure, bool):
                op.saved_exposure = float(exposure)
                try:
                    view_settings.exposure = float(exposure) + _ROAM_EXPOSURE_OFFSET
                except (RuntimeError, TypeError):
                    pass
                applied_exposure = getattr(view_settings, "exposure", None)
                if isinstance(applied_exposure, int | float) and not isinstance(applied_exposure, bool):
                    op.applied_exposure = float(applied_exposure)
            _actions.enable_eevee(bpy)
            applied_engine = getattr(render, "engine", None)
            if isinstance(applied_engine, str):
                op.applied_render_engine = applied_engine
            applied_raytracing = getattr(eevee, "use_raytracing", None)
            if isinstance(applied_raytracing, bool):
                op.applied_eevee_raytracing = applied_raytracing
        except (ReferenceError, RuntimeError, TypeError, AttributeError):
            pass
    spaces = getattr(op.area, "spaces", None)
    space = getattr(spaces, "active", None)
    shading = getattr(space, "shading", None)
    if shading is not None:
        shading_type = getattr(shading, "type", None)
        if isinstance(shading_type, str):
            op.saved_shading_type = shading_type
        try:
            shading.type = "RENDERED"
        except (RuntimeError, TypeError):
            pass  # shading enum rejected; stay in the current mode
        applied_shading_type = getattr(shading, "type", None)
        if isinstance(applied_shading_type, str):
            op.applied_shading_type = applied_shading_type
    overlay = getattr(space, "overlay", None)
    if overlay is not None:
        op.saved_show_overlays = bool(getattr(overlay, "show_overlays", True))
        try:
            overlay.show_overlays = False
        except (RuntimeError, TypeError):
            pass  # overlay toggle unavailable; gizmos just stay visible
    op.closed_sidebar = _toggle_sidebar(op, only_close=True)


def _restore_viewport_chrome(op: _WalkOperatorState) -> None:
    spaces = getattr(op.area, "spaces", None)
    space = getattr(spaces, "active", None)
    overlay = getattr(space, "overlay", None)
    if overlay is not None and getattr(overlay, "show_overlays", None) is False:
        try:
            overlay.show_overlays = op.saved_show_overlays
        except (RuntimeError, TypeError):
            pass
    shading = getattr(space, "shading", None)
    if (
        shading is not None
        and op.saved_shading_type is not None
        and getattr(shading, "type", None) == op.applied_shading_type
    ):
        try:
            shading.type = op.saved_shading_type
        except (RuntimeError, TypeError):
            pass
    if op.closed_sidebar:
        _toggle_sidebar(op, only_close=False)


def _restore_scene_render_settings(op: _WalkOperatorState) -> None:
    scene = op.saved_render_scene
    try:
        view_settings = getattr(scene, "view_settings", None)
        if (
            view_settings is not None
            and op.saved_exposure is not None
            and getattr(view_settings, "exposure", None) == op.applied_exposure
        ):
            view_settings.exposure = op.saved_exposure
    except (ReferenceError, RuntimeError, TypeError, AttributeError):
        pass
    try:
        render = getattr(scene, "render", None)
        if (
            render is not None
            and op.saved_render_engine is not None
            and getattr(render, "engine", None) == op.applied_render_engine
        ):
            render.engine = op.saved_render_engine
    except (ReferenceError, RuntimeError, TypeError, AttributeError):
        pass
    try:
        eevee = getattr(scene, "eevee", None)
        if (
            eevee is not None
            and op.saved_eevee_raytracing is not None
            and getattr(eevee, "use_raytracing", None) == op.applied_eevee_raytracing
        ):
            eevee.use_raytracing = op.saved_eevee_raytracing
    except (ReferenceError, RuntimeError, TypeError, AttributeError):
        pass
    op.saved_render_scene = None
    op.saved_render_engine = None
    op.saved_eevee_raytracing = None
    op.saved_exposure = None


def _toggle_sidebar(op: _WalkOperatorState, *, only_close: bool) -> bool:
    """Toggle the N sidebar in the walk viewport; report whether it flipped.

    ``only_close`` makes it a no-op when the sidebar is already hidden (its
    region collapses to ~1px), so we never reopen a sidebar the user had
    closed themselves.
    """

    bpy = _blender.load_bpy_module()
    if bpy is None:
        return False
    regions = getattr(op.area, "regions", ())
    sidebar = next((r for r in regions if getattr(r, "type", None) == "UI"), None)
    if sidebar is None:
        return False
    sidebar_visible = int(getattr(sidebar, "width", 0)) > 1
    if only_close and not sidebar_visible:
        return False
    if not only_close and sidebar_visible:
        return False  # something already reopened it; leave it alone
    ops_root = getattr(bpy, "ops", None)
    screen_ops = getattr(ops_root, "screen", None)
    # screen.region_toggle flips the visibility of the region in context;
    # view3d.properties (the old N-key operator) no longer exists in 5.x.
    toggle = getattr(screen_ops, "region_toggle", None)
    context = getattr(bpy, "context", None)
    temp_override = getattr(context, "temp_override", None)
    if not callable(toggle) or not callable(temp_override):
        return False
    try:
        with temp_override(window=op.window, area=op.area, region=sidebar):
            toggle()
    except (RuntimeError, TypeError, AttributeError):
        return False
    return True
