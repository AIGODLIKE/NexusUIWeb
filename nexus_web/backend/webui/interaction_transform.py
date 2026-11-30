"""Blender backend port for WebUI transform interaction previews."""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol, cast

from ...runtime.webui.interaction.transform_backend import (
    InteractionTransformBaseline,
    InteractionTransformCommitResult,
    InteractionTransformPreviewError,
    InteractionTransformPreviewValue,
    InteractionTransformTargetSpec,
    TransformTimerCallback,
)
from ...runtime.webui.protocol_base import WebUIErrorCode, WebUIProtocolError
from ..environment import require_bpy_module
from ..registry import (
    is_blender_class_registered,
    is_timer_registered,
    register_blender_class,
    register_timer,
    unregister_blender_class,
)
from ..viewport.display import current_web_frame_rate
from .state.common import iter_collection_items, object_id_session_uid, session_uid

_WRITE_ERROR_EXCEPTIONS: tuple[type[Exception], ...] = (ReferenceError, RuntimeError, TypeError, ValueError)
_VECTOR_READ_EXCEPTIONS: tuple[type[Exception], ...] = (
    ReferenceError,
    RuntimeError,
    TypeError,
    ValueError,
    IndexError,
)
_UNDO_OPERATOR_IDNAME = "nexus_web.interaction_transform_undo_marker"
_UNDO_OPERATOR_LABEL = "Nexus Web Transform"
_undo_operator_class: type[object] | None = None
_undo_operator_registered = False
_PREVIEW_SMOOTHING_TAU_SECONDS = 0.0


@dataclass(frozen=True, slots=True)
class _TransformWriteResult:
    errors: tuple[InteractionTransformPreviewError, ...]
    wrote_any: bool


class _IndexableVector(Protocol):
    def __len__(self) -> int: ...

    def __getitem__(self, index: int) -> object: ...


class BlenderInteractionTransformBackend:
    """Apply transform previews through Blender RNA on the main-thread timer."""

    def read_baselines(
        self,
        targets: tuple[InteractionTransformTargetSpec, ...],
    ) -> tuple[InteractionTransformBaseline, ...]:
        bpy = _require_bpy_for_interaction()
        objects_by_uid = _objects_by_session_uid(bpy)
        baselines: list[InteractionTransformBaseline] = []
        for target in targets:
            obj = _object_by_id(objects_by_uid, target.target_id)
            if obj is None:
                raise WebUIProtocolError(WebUIErrorCode.STATE_NOT_FOUND, "WebUI interaction target is not available.")
            baselines.append(
                InteractionTransformBaseline(
                    target_id=target.target_id,
                    property_path=target.property_path,
                    value=_read_vector3(obj, target.property_path),
                )
            )
        return tuple(baselines)

    def apply_preview_values(
        self,
        values: tuple[InteractionTransformPreviewValue, ...],
    ) -> tuple[InteractionTransformPreviewError, ...]:
        return _apply_transform_values(values).errors

    def commit_transform_values(
        self,
        values: tuple[InteractionTransformPreviewValue, ...],
        *,
        undo_label: str,
    ) -> InteractionTransformCommitResult:
        result = _apply_transform_values(values)
        undo_error_code: str | None = None
        if result.wrote_any:
            undo_error_code = _push_undo_step(undo_label)
        return InteractionTransformCommitResult(
            errors=result.errors,
            undo_pushed=result.wrote_any and undo_error_code is None,
            undo_error_code=undo_error_code,
        )

    def restore_transform_values(
        self,
        values: tuple[InteractionTransformPreviewValue, ...],
    ) -> tuple[InteractionTransformPreviewError, ...]:
        return _apply_transform_values(values).errors

    def ensure_preview_timer(self, callback: TransformTimerCallback, *, first_interval: float) -> None:
        try:
            if is_timer_registered(callback):
                return
        except RuntimeError:
            pass
        register_timer(callback, first_interval=first_interval, persistent=True)

    def is_preview_timer_registered(self, callback: TransformTimerCallback) -> bool:
        try:
            return is_timer_registered(callback)
        except RuntimeError:
            return False

    def preview_interval_seconds(self) -> float:
        frame_rate = max(1, current_web_frame_rate())
        return 1.0 / float(frame_rate)

    def preview_smoothing_tau_seconds(self) -> float:
        return _preview_smoothing_tau_seconds()


def _preview_smoothing_tau_seconds() -> float:
    return _PREVIEW_SMOOTHING_TAU_SECONDS


def _apply_transform_values(
    values: tuple[InteractionTransformPreviewValue, ...],
) -> _TransformWriteResult:
    if not values:
        return _TransformWriteResult(errors=(), wrote_any=False)
    try:
        bpy = _require_bpy_for_interaction()
    except WebUIProtocolError as exc:
        return _TransformWriteResult(
            errors=tuple(_write_error(value, exc.code) for value in values),
            wrote_any=False,
        )
    errors: list[InteractionTransformPreviewError] = []
    wrote_any = False
    objects_by_uid = _objects_by_session_uid(bpy)
    for value in values:
        obj = _object_by_id(objects_by_uid, value.target_id)
        if obj is None:
            errors.append(_write_error(value, WebUIErrorCode.STATE_NOT_FOUND))
            continue
        try:
            setattr(obj, value.property_path, value.value)
        except _WRITE_ERROR_EXCEPTIONS:
            errors.append(_write_error(value, WebUIErrorCode.PROVIDER_FAILED))
            continue
        wrote_any = True
    if wrote_any:
        _tag_view3d_redraw(bpy)
    return _TransformWriteResult(errors=tuple(errors), wrote_any=wrote_any)


def _require_bpy_for_interaction() -> object:
    try:
        return require_bpy_module()
    except RuntimeError as exc:
        raise WebUIProtocolError(
            WebUIErrorCode.BRIDGE_NOT_READY,
            "WebUI interaction transform backend is not ready.",
        ) from exc


def _objects_by_session_uid(bpy: object) -> dict[int, object]:
    objects = getattr(getattr(bpy, "data", None), "objects", ())
    indexed: dict[int, object] = {}
    for obj in iter_collection_items(objects):
        uid = session_uid(obj)
        if uid is not None:
            indexed[uid] = obj
    return indexed


def _object_by_id(objects_by_uid: dict[int, object], object_id: str) -> object | None:
    wanted_uid = object_id_session_uid(object_id)
    if wanted_uid is None:
        raise WebUIProtocolError(WebUIErrorCode.INVALID_PARAMS, "WebUI interaction target id is invalid.")
    return objects_by_uid.get(wanted_uid)


def _read_vector3(obj: object, property_path: str) -> tuple[float, float, float]:
    value = getattr(obj, property_path, None)
    values = _vector_items(value)
    if len(values) != 3:
        raise WebUIProtocolError(WebUIErrorCode.INVALID_PARAMS, "WebUI interaction transform value is unavailable.")
    components: list[float] = []
    for item in values:
        if isinstance(item, bool) or not isinstance(item, int | float):
            raise WebUIProtocolError(WebUIErrorCode.INVALID_PARAMS, "WebUI interaction transform value is unavailable.")
        components.append(float(item))
    return (components[0], components[1], components[2])


def _vector_items(value: object) -> list[object]:
    try:
        if isinstance(value, Iterable):
            iterable = cast(Iterable[object], value)
            return list(iterable)
        if hasattr(value, "__len__") and hasattr(value, "__getitem__"):
            sequence = cast(_IndexableVector, value)
            return [sequence[index] for index in range(len(sequence))]
    except _VECTOR_READ_EXCEPTIONS as exc:
        raise WebUIProtocolError(
            WebUIErrorCode.INVALID_PARAMS,
            "WebUI interaction transform value is unavailable.",
        ) from exc
    raise WebUIProtocolError(WebUIErrorCode.INVALID_PARAMS, "WebUI interaction transform value is unavailable.")


def _push_undo_step(message: str) -> str | None:
    try:
        bpy = _require_bpy_for_interaction()
    except WebUIProtocolError as exc:
        return exc.code.value
    undo_push = getattr(getattr(getattr(bpy, "ops", None), "ed", None), "undo_push", None)
    if callable(undo_push):
        try:
            undo_push(message=message)
            return None
        except _WRITE_ERROR_EXCEPTIONS:
            pass
    if _push_undo_step_with_operator(bpy):
        return None
    return WebUIErrorCode.PROVIDER_FAILED.value


def _push_undo_step_with_operator(bpy: object) -> bool:
    operator = _ensure_undo_operator(bpy)
    if not callable(operator):
        return False
    context = getattr(bpy, "context", None)
    temp_override = getattr(context, "temp_override", None)
    try:
        if callable(temp_override):
            override_context = cast(AbstractContextManager[object], temp_override())
            with override_context:
                result = operator()
        else:
            result = operator()
    except _WRITE_ERROR_EXCEPTIONS:
        return False
    return _operator_finished(result)


def _ensure_undo_operator(bpy: object) -> object | None:
    operator = _undo_operator(bpy)
    if callable(operator):
        return operator
    if not register_interaction_transform_undo_operator():
        return None
    return _undo_operator(bpy)


def _undo_operator(bpy: object) -> object | None:
    return getattr(getattr(getattr(bpy, "ops", None), "nexus_web", None), "interaction_transform_undo_marker", None)


def _operator_finished(result: object) -> bool:
    if result is None:
        return True
    if isinstance(result, set):
        return "FINISHED" in result
    return True


def register_interaction_transform_undo_operator() -> bool:
    global _undo_operator_class
    global _undo_operator_registered
    try:
        bpy = _require_bpy_for_interaction()
    except WebUIProtocolError:
        return False
    if callable(_undo_operator(bpy)):
        return True
    if _undo_operator_class is None:
        operator_base = getattr(getattr(bpy, "types", None), "Operator", None)
        if not isinstance(operator_base, type):
            return False

        def execute(self: object, context: object) -> set[str]:
            del self, context
            return {"FINISHED"}

        _undo_operator_class = type(
            "NEXUS_WEB_OT_interaction_transform_undo_marker",
            (operator_base,),
            {
                "bl_idname": _UNDO_OPERATOR_IDNAME,
                "bl_label": _UNDO_OPERATOR_LABEL,
                "bl_options": {"UNDO", "INTERNAL"},
                "execute": execute,
            },
        )
    try:
        register_blender_class(_undo_operator_class)
    except _WRITE_ERROR_EXCEPTIONS:
        try:
            _undo_operator_registered = is_blender_class_registered(_undo_operator_class)
        except _WRITE_ERROR_EXCEPTIONS:
            _undo_operator_registered = False
        return _undo_operator_registered and callable(_undo_operator(bpy))
    _undo_operator_registered = True
    return callable(_undo_operator(bpy))


def unregister_interaction_transform_undo_operator() -> None:
    global _undo_operator_class
    global _undo_operator_registered

    operator_class = _undo_operator_class
    if operator_class is None or not _undo_operator_registered:
        return
    try:
        unregister_blender_class(operator_class)
    except _WRITE_ERROR_EXCEPTIONS as exc:
        try:
            still_registered = is_blender_class_registered(operator_class)
        except _WRITE_ERROR_EXCEPTIONS:
            still_registered = True
        if still_registered:
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError("Blender interaction undo operator cleanup failed.") from exc
    _undo_operator_registered = False
    _undo_operator_class = None


def _write_error(
    value: InteractionTransformPreviewValue,
    code: WebUIErrorCode,
) -> InteractionTransformPreviewError:
    return InteractionTransformPreviewError(
        target_id=value.target_id,
        property_path=value.property_path,
        code=code.value,
    )


def _tag_view3d_redraw(bpy: object) -> None:
    context = getattr(bpy, "context", None)
    window_manager = getattr(context, "window_manager", None)
    window_managers = (window_manager,) if window_manager is not None else _data_window_managers(bpy)
    for manager in window_managers:
        for window in iter_collection_items(getattr(manager, "windows", ())):
            screen = getattr(window, "screen", None)
            for area in iter_collection_items(getattr(screen, "areas", ())):
                if getattr(area, "type", None) != "VIEW_3D":
                    continue
                tag_redraw = getattr(area, "tag_redraw", None)
                if callable(tag_redraw):
                    tag_redraw()


def _data_window_managers(bpy: object) -> tuple[object, ...]:
    data = getattr(bpy, "data", None)
    return tuple(iter_collection_items(getattr(data, "window_managers", ())))


__all__ = [
    "BlenderInteractionTransformBackend",
    "register_interaction_transform_undo_operator",
    "unregister_interaction_transform_undo_operator",
]
