"""First-person roam mode for Voxel World.

The bridge entry points (``schedule_enter`` / ``request_exit``) manage one
module-level session: entering schedules a one-shot timer that invokes the
modal walk operator on the largest 3D viewport, so WASD / Space / mouse input
is captured by Blender itself and the web panel never needs keyboard focus.
Left mouse digs the block under the crosshair (hold to keep digging): the
pure physics in ``physics`` keeps a session copy of the world's excavations,
and ``actions.apply_excavation`` commits each excavation by rebuilding just
the touched terrain tiles or flora object. This module feeds input, writes the
viewport camera, and handles cleanup. Camera transforms use the terrain root's
Blender ``matrix_world`` via ``examples.shared._blender`` so rotated, scaled,
and parented terrains keep crosshair, movement, and exit framing aligned.

Camera basis: collision and DDA raycasting remain in voxel space. The voxel eye
position is mapped through ``root.matrix_world`` and the sightline through its
3x3 linear part, then orthonormalized against the transformed local up axis to
form the viewport quaternion.

bpy and mathutils are only reached through ``examples.shared._blender``; this
module is import-safe without Blender.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from typing import Any, Protocol, cast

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
_EXCAVATE_INTERVAL_SECONDS = 0.31
_ROAM_EXPOSURE_OFFSET = -0.28
_MIN_AXIS_SCALE = 1e-6
_MIN_NORMALIZED_DET = 1e-6

_WalkEmit = Callable[[str, object], None]

_walk_emit: _WalkEmit | None = None
_session: dict[str, object] | None = None


class _WalkOperatorState(Protocol):
    """Per-invocation attributes stored on the modal operator instance."""

    preview: _actions.PreviewSettings
    session: dict[str, object]
    timer: object | None
    overlay_handle: _blender.View3DRoamOverlayHandle | None
    area: object
    region: object
    window: object
    pressed: set[str]
    prev_time: float
    last_warp: tuple[int, int] | None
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
    terrain = _actions.last_terrain()
    if terrain is None:
        return {"phase": _PHASE_IDLE, "status": "no_world"}
    if _actions.build_in_progress():
        # Tiles only become individually rebuildable once the stream placed
        # them all; digging mid-growth would leave stale visuals behind.
        return {"phase": _PHASE_IDLE, "status": "building"}
    source, root = terrain
    if _validated_world_matrix(root) is None or _blender.load_mathutils_module() is None:
        return {"phase": _PHASE_IDLE, "status": "invalid_transform"}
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
        "root": root,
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
    if restore_scene:
        preview = active_preview()
        if preview is not None:
            preview.restore()
        _actions.scene_preview.restore()
    if session is None:
        return {"phase": _PHASE_IDLE, "status": "not_active"}
    if session.get("phase") != _PHASE_EXITING:
        session["phase"] = _PHASE_EXITING
        _emit_walk_state(_PHASE_EXITING, "requested")
    return {"phase": _PHASE_EXITING, "status": "exit_requested"}


def active_preview() -> _actions.PreviewSettings | None:
    return _session.get("preview") if _session is not None else None


def _view_pose(region: object) -> tuple | None:
    # Blender vectors are live views into RNA; keep independent scalar values.
    try:
        return tuple(region.view_location), tuple(region.view_rotation), region.view_distance
    except (ReferenceError, RuntimeError):
        return None


def _set_view_pose(region: object, pose: tuple) -> None:
    region.view_location, region.view_rotation, region.view_distance = pose


def pause_for_save() -> None:
    session = _session
    preview = active_preview()
    if session is None or preview is None or "running_pose" in session:
        return
    region, original = session["entry_view"]
    running = _view_pose(region)
    preview.pause()
    if running is None:
        return
    try:
        _set_view_pose(region, original)
        session["running_pose"] = running, _view_pose(region)
    except (ReferenceError, RuntimeError):
        pass


def resume_after_save() -> None:
    session = _session
    preview = active_preview()
    if session is None or preview is None:
        return
    region, _original = session["entry_view"]
    paused = session.pop("running_pose", None)
    unchanged = paused is not None and paused[1] is not None and _view_pose(region) == paused[1]
    preview.resume()
    if unchanged:
        try:
            _set_view_pose(region, paused[0])
        except (ReferenceError, RuntimeError):
            pass


def abandon_for_file_load() -> None:
    """Drop references that cannot survive Blender replacing the current file."""

    global _session  # noqa: PLW0603 - the old file's session is no longer usable.
    preview = active_preview()
    if preview is not None:
        preview.restore()
    _session = None
    _actions.scene_preview.restore()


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
    _session = None
    _emit_walk_state(_PHASE_IDLE, reason)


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
    if _actions.last_world() is not session["source"]:
        _abort_enter("terrain_changed")
        return
    if _validated_world_matrix(session["root"]) is None or _blender.load_mathutils_module() is None:
        _abort_enter("invalid_transform")
        return
    target = _blender.find_largest_view3d_target(bpy)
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
    entry_pose = _view_pose(region_3d)
    if entry_pose is None:
        return {"CANCELLED"}
    session["entry_view"] = region_3d, entry_pose
    op.preview = _actions.PreviewSettings()
    try:
        op.preview.set(space, "clip_start", _CLIP_START)
        op.preview.set(region_3d, "view_perspective", "PERSP")
    except RuntimeError:
        op.preview.restore()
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
        op.preview.restore()
        return {"CANCELLED"}
    try:
        timer = event_timer_add(_TICK_SECONDS, window=window)
    except (RuntimeError, TypeError):
        _blender.remove_view3d_roam_overlay(overlay_handle)
        op.preview.restore()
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
        op.preview.restore()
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
    session["preview"] = op.preview
    op.lmb_held = False
    op.dig_cooldown = 0.0
    try:
        if not _apply_camera(op, session):
            raise RuntimeError("invalid_transform")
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
        _finish_operator(op, context, session, reason="session_lost", restore=False)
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
            if not _apply_camera(op, session):
                _finish_operator(
                    op,
                    context,
                    session,
                    reason="invalid_transform",
                    restore=_operator_area_valid(op),
                )
                return {"CANCELLED"}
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
                if not _apply_camera(op, session):
                    _finish_operator(
                        op,
                        context,
                        session,
                        reason="invalid_transform",
                        restore=_operator_area_valid(op),
                    )
                    return {"CANCELLED"}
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
    op.preview.restore()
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
        if session is not None:
            # Seamless exit: keep the rendered frame, only move the orbit
            # pivot forward so regular navigation feels normal afterwards.
            world = cast(TerrainCollision, session["world"])
            player = cast(RoverState, session["player"])
            pose = _camera_pose(world, player, session["root"])
            if pose is not None:
                (world_x, world_y, world_z), (forward_x, forward_y, forward_z), view_quat = pose
                region_3d.view_rotation = view_quat
                region_3d.view_location = (
                    world_x + forward_x * _EXIT_VIEW_DISTANCE,
                    world_y + forward_y * _EXIT_VIEW_DISTANCE,
                    world_z + forward_z * _EXIT_VIEW_DISTANCE,
                )
                region_3d.view_distance = _EXIT_VIEW_DISTANCE
            elif "entry_view" in session:
                _entry_region, original_pose = session["entry_view"]
                _set_view_pose(region_3d, original_pose)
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


def _apply_camera(op: _WalkOperatorState, session: dict[str, object]) -> bool:
    spaces = getattr(op.area, "spaces", None)
    space = getattr(spaces, "active", None)
    region_3d = getattr(space, "region_3d", None)
    if region_3d is None:
        return False
    world = cast(TerrainCollision, session["world"])
    player = cast(RoverState, session["player"])
    pose = _camera_pose(world, player, session["root"])
    if pose is None:
        return False
    (world_x, world_y, world_z), (forward_x, forward_y, forward_z), view_quat = pose
    region_3d.view_rotation = view_quat
    region_3d.view_location = (
        world_x + forward_x * _VIEW_DISTANCE,
        world_y + forward_y * _VIEW_DISTANCE,
        world_z + forward_z * _VIEW_DISTANCE,
    )
    region_3d.view_distance = _VIEW_DISTANCE
    return True


def _validated_world_matrix(root: object) -> tuple[Any, Any] | None:
    """Return ``(matrix_world, linear_3x3)`` when the terrain root is non-degenerate."""

    try:
        matrix = root.matrix_world.copy()
    except (AttributeError, ReferenceError, RuntimeError):
        return None
    try:
        if not all(math.isfinite(float(value)) for row in matrix for value in row):
            return None
        linear = matrix.to_3x3()
        norms = tuple(float(linear.col[axis].length) for axis in range(3))
        if any(not math.isfinite(norm) or norm <= _MIN_AXIS_SCALE for norm in norms):
            return None
        det = abs(float(linear.determinant()))
        if not math.isfinite(det) or det <= _MIN_NORMALIZED_DET * norms[0] * norms[1] * norms[2]:
            return None
    except (AttributeError, IndexError, ReferenceError, RuntimeError, TypeError, ValueError):
        return None
    return matrix, linear


def _camera_pose(
    world: TerrainCollision,
    player: RoverState,
    root: object,
) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float, float]] | None:
    """Map voxel eye and sightline through ``root.matrix_world`` to an orthonormal camera pose."""

    mathutils = _blender.load_mathutils_module()
    if mathutils is None:
        return None
    validated = _validated_world_matrix(root)
    if validated is None:
        return None
    matrix, linear = validated
    vector_cls = mathutils.Vector
    matrix_cls = mathutils.Matrix

    half = world.size / 2.0
    eye_x, eye_y, eye_z = physics.eye_point(player)
    eye_world = matrix @ vector_cls((eye_x - half, eye_z - half, eye_y))

    dir_x, dir_y, dir_z = physics.view_direction(player.yaw, player.pitch)
    forward_raw = linear @ vector_cls((dir_x, dir_z, dir_y))
    forward_length = float(forward_raw.length)
    if not math.isfinite(forward_length) or forward_length <= _MIN_AXIS_SCALE:
        return None
    forward = forward_raw / forward_length

    up_ref = linear @ vector_cls((0.0, 0.0, 1.0))
    right_raw = forward.cross(up_ref)
    right_length = float(right_raw.length)
    if not math.isfinite(right_length) or right_length <= _MIN_AXIS_SCALE:
        return None
    right = right_raw / right_length
    up = right.cross(forward).normalized()
    back = -forward

    basis = matrix_cls(
        (
            (right.x, up.x, back.x),
            (right.y, up.y, back.y),
            (right.z, up.z, back.z),
        )
    )
    quat = basis.to_quaternion()
    return (
        (float(eye_world.x), float(eye_world.y), float(eye_world.z)),
        (float(forward.x), float(forward.y), float(forward.z)),
        (float(quat.w), float(quat.x), float(quat.y), float(quat.z)),
    )


def _tag_area_redraw(area: object) -> None:
    try:
        tag_redraw = getattr(area, "tag_redraw", None)
        if callable(tag_redraw):
            tag_redraw()
    except (ReferenceError, RuntimeError):
        return


# ---------------------------------------------------------------------------
# Temporary rendering and viewport changes while roaming.
# ---------------------------------------------------------------------------


def _enter_viewport_chrome(op: _WalkOperatorState) -> None:
    bpy = _blender.load_bpy_module()
    if bpy is not None:
        scene = bpy.context.scene
        view = scene.view_settings
        op.preview.set(view, "exposure", view.exposure + _ROAM_EXPOSURE_OFFSET)
        _actions.enable_eevee(scene.render, op.preview)
    space = op.area.spaces.active
    op.preview.set(space.shading, "type", "RENDERED")
    op.preview.set(space.overlay, "show_overlays", False)
    op.preview.set(space, "show_region_ui", False)
