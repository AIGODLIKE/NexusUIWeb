"""Mesh publication for the Texture Studio preview."""

from __future__ import annotations

from collections.abc import Mapping

from ....shared import _blender
from . import state

_BLENDER_OBJECT_ERRORS = (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError)


def snapshot_mesh_state(query: object, context: object) -> dict[str, object]:
    del query, context
    return {"item": state.mesh_item()}


def handle_publish_mesh(payload: object, context: object) -> dict[str, object]:
    mesh_resource = state.resource_mesh()
    if mesh_resource is None:
        return state.set_mesh_item(_mesh_error_item("bridge_unavailable", state.message("host.meshBridgeNotReady")))

    bpy = _blender.load_bpy_module()
    if bpy is None:
        return state.set_mesh_item(_mesh_error_item("bpy_unavailable", state.message("host.notInBlender")))

    active_object = _active_object_from_bpy(bpy)
    if active_object is None:
        return state.set_mesh_item(_mesh_error_item("no_active_object", state.message("host.noActiveObject")))
    object_type = _object_type(active_object)
    if object_type != "MESH":
        return state.set_mesh_item(_mesh_error_item("not_mesh", state.message("host.notMesh"), active_object))

    try:
        resource_ref = mesh_resource(
            "texture-studio.active-mesh",
            object=active_object,
            max_triangles=_max_triangles_from_payload(payload),
            window_key=_window_key_from_context(context),
        )
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError) as exc:
        return state.set_mesh_item(
            _mesh_error_item(
                "publish_failed",
                str(exc) or state.message("host.meshPublishFailed"),
                active_object,
            )
        )

    mesh_meta = _dict_value(resource_ref, "meshMeta")
    return state.set_mesh_item(
        {
            "id": _string_value(resource_ref, "resourceId", "texture-studio.active-mesh"),
            "status": "ready",
            "reason": "",
            "objectName": _object_name(active_object),
            "objectType": object_type,
            "resourceRef": resource_ref,
            "byteLength": _number_value(resource_ref, "byteLength"),
            "triangleCount": _number_value(mesh_meta, "triangleCount"),
            "loopCount": _number_value(mesh_meta, "loopCount"),
            "vertexCount": _number_value(mesh_meta, "vertexCount"),
            "uvLayerName": _string_value(mesh_meta, "uvLayerName", ""),
            "revision": state.next_mesh_revision(),
        }
    )


def _mesh_error_item(status: str, reason: str, active_object: object | None = None) -> dict[str, object]:
    return {
        "id": f"texture-studio-mesh.{status}",
        "status": status,
        "reason": reason,
        "objectName": _object_name(active_object),
        "objectType": _object_type(active_object),
        "resourceRef": None,
        "byteLength": 0,
        "triangleCount": 0,
        "loopCount": 0,
        "vertexCount": 0,
        "uvLayerName": "",
        "revision": state.next_mesh_revision(),
    }


def _active_object_from_bpy(bpy: object) -> object | None:
    try:
        context = getattr(bpy, "context", None)
        active = getattr(context, "active_object", None)
        if active is not None:
            return active
        view_layer = getattr(context, "view_layer", None)
        objects = getattr(view_layer, "objects", None)
        return getattr(objects, "active", None)
    except _BLENDER_OBJECT_ERRORS:
        return None


def _object_name(active_object: object | None) -> str:
    if active_object is None:
        return ""
    try:
        name = getattr(active_object, "name", "")
    except _BLENDER_OBJECT_ERRORS:
        return ""
    return name if isinstance(name, str) else ""


def _object_type(active_object: object | None) -> str:
    if active_object is None:
        return ""
    try:
        object_type = getattr(active_object, "type", "")
    except _BLENDER_OBJECT_ERRORS:
        return ""
    return object_type if isinstance(object_type, str) else ""


def _max_triangles_from_payload(payload: object) -> int:
    if not isinstance(payload, Mapping):
        return state.DEFAULT_MAX_TRIANGLES
    value = payload.get("maxTriangles")
    if isinstance(value, bool) or not isinstance(value, int):
        return state.DEFAULT_MAX_TRIANGLES
    return value if value > 0 else state.DEFAULT_MAX_TRIANGLES


def _window_key_from_context(context: object) -> str | None:
    try:
        window_key = getattr(context, "window_key", None)
    except (AttributeError, ReferenceError, RuntimeError, TypeError):
        return None
    return window_key if isinstance(window_key, str) and window_key else None


def _dict_value(source: dict[str, object], key: str) -> dict[str, object]:
    value = source.get(key)
    return value if isinstance(value, dict) else {}


def _number_value(source: dict[str, object], key: str) -> int:
    value = source.get(key)
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return 0


def _string_value(source: dict[str, object], key: str, default: str) -> str:
    value = source.get(key)
    return value if isinstance(value, str) else default


__all__ = ["handle_publish_mesh", "snapshot_mesh_state"]
