"""Builtin Blender WebUI actions that mutate Blender state."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import cast

from ...contracts.json import JSONValue
from ...public import WebStateQuery
from ..environment import require_bpy_module
from .state.common import (
    BLENDER_ACTIVE_OBJECT_STATE_KEY,
    BLENDER_OBJECT_STATE_KEY,
    BLENDER_OBJECTS_STATE_KEY,
    BLENDER_SELECTION_STATE_KEY,
    BlenderWebUIStateError,
    ResolvedBlenderContext,
    active_object,
    filtered_sorted_items,
    iter_context_objects,
    object_from_lookup,
    object_id,
    object_item,
    object_lookup_by_id,
    object_selected,
    query_string,
    query_string_list,
    resolve_blender_context,
)

BLENDER_OBJECT_SELECT_ACTION = "blender.object.select"
BLENDER_OBJECT_DELETE_ACTION = "blender.object.delete"
_OBJECT_ACTION_GUARD_KEYS: tuple[str, ...] = (
    BLENDER_ACTIVE_OBJECT_STATE_KEY,
    BLENDER_OBJECTS_STATE_KEY,
    BLENDER_OBJECT_STATE_KEY,
    BLENDER_SELECTION_STATE_KEY,
)


@dataclass(frozen=True, slots=True)
class BlenderWebUIActionContext:
    """Backend action context translated from the runtime state guard."""

    state_key: str
    canonical_key: str
    query: Mapping[str, JSONValue]
    member_ids: frozenset[str]


@dataclass(frozen=True, slots=True)
class BlenderWebUIActionSpec:
    """Runtime-neutral declaration for one builtin Blender action."""

    name: str
    handler: BlenderWebUIActionHandler
    invalidates: tuple[str, ...]
    allowed_state_keys: tuple[str, ...]


BlenderWebUIActionHandler = Callable[[JSONValue, BlenderWebUIActionContext], JSONValue]


def blender_webui_action_specs() -> tuple[BlenderWebUIActionSpec, ...]:
    """Return the builtin action declarations for host injection."""

    return (
        BlenderWebUIActionSpec(
            name=BLENDER_OBJECT_SELECT_ACTION,
            handler=_select_object_action,
            invalidates=(
                BLENDER_ACTIVE_OBJECT_STATE_KEY,
                BLENDER_OBJECTS_STATE_KEY,
                BLENDER_SELECTION_STATE_KEY,
            ),
            allowed_state_keys=_OBJECT_ACTION_GUARD_KEYS,
        ),
        BlenderWebUIActionSpec(
            name=BLENDER_OBJECT_DELETE_ACTION,
            handler=_delete_object_action,
            invalidates=(
                BLENDER_ACTIVE_OBJECT_STATE_KEY,
                BLENDER_OBJECTS_STATE_KEY,
                BLENDER_OBJECT_STATE_KEY,
                BLENDER_SELECTION_STATE_KEY,
            ),
            allowed_state_keys=_OBJECT_ACTION_GUARD_KEYS,
        ),
    )


def _select_object_action(payload: JSONValue, context: BlenderWebUIActionContext) -> JSONValue:
    _bpy, resolved, obj = _resolve_guarded_object(payload, context)
    for candidate in iter_context_objects(resolved):
        _select_set(candidate, False, resolved=resolved)
    _select_set(obj, True, resolved=resolved)
    _set_active_object(resolved, obj)
    return {"id": object_id(obj), "selected": True}


def _delete_object_action(payload: JSONValue, context: BlenderWebUIActionContext) -> JSONValue:
    bpy, _resolved, obj = _resolve_guarded_object(payload, context)
    data = getattr(bpy, "data", None)
    objects = getattr(data, "objects", None)
    remove = getattr(objects, "remove", None)
    if not callable(remove):
        raise BlenderWebUIStateError("provider_failed", "Blender object deletion is unavailable.")
    try:
        remove(obj, do_unlink=True)
    except ReferenceError as exc:
        raise BlenderWebUIStateError("state_not_found", "Blender object id is not available.") from exc
    except TypeError as exc:
        raise BlenderWebUIStateError("provider_failed", "Blender object deletion requires do_unlink support.") from exc
    return {"id": _payload_object_id(payload), "deleted": True}


def _resolve_guarded_object(
    payload: JSONValue,
    context: BlenderWebUIActionContext,
) -> tuple[object, ResolvedBlenderContext, object]:
    object_id_value = _payload_object_id(payload)
    if object_id_value not in context.member_ids:
        raise BlenderWebUIStateError("resync_required", "Blender object action source snapshot is stale.")
    if not _guard_allows_object_id(object_id_value, context):
        raise BlenderWebUIStateError("resync_required", "Blender object action state guard is stale.")
    bpy = require_bpy_module()
    resolved = resolve_blender_context(bpy, context.query)
    obj = object_from_lookup(object_lookup_by_id(resolved), object_id_value)
    if obj is None:
        raise BlenderWebUIStateError("state_not_found", "Blender object id is not available.")
    if not _object_matches_guard_semantics(obj, object_id_value, context=context, resolved=resolved):
        raise BlenderWebUIStateError("resync_required", "Blender object action state guard is stale.")
    return bpy, resolved, obj


def _payload_object_id(payload: JSONValue) -> str:
    if not isinstance(payload, dict):
        raise BlenderWebUIStateError("invalid_params", "Blender object action payload must be an object.")
    value = payload.get("id")
    if not isinstance(value, str) or not value:
        raise BlenderWebUIStateError("invalid_params", "Blender object action id is required.")
    return value


def _guard_allows_object_id(object_id_value: str, context: BlenderWebUIActionContext) -> bool:
    if context.state_key == BLENDER_OBJECT_STATE_KEY:
        single_id = query_string(context.query, "id")
        if single_id is not None:
            return single_id == object_id_value
        ids = query_string_list(context.query, "ids")
        return ids is not None and object_id_value in ids
    return context.state_key in {
        BLENDER_ACTIVE_OBJECT_STATE_KEY,
        BLENDER_OBJECTS_STATE_KEY,
        BLENDER_SELECTION_STATE_KEY,
    }


def _object_matches_guard_semantics(
    obj: object,
    object_id_value: str,
    *,
    context: BlenderWebUIActionContext,
    resolved: ResolvedBlenderContext,
) -> bool:
    if context.state_key == BLENDER_OBJECT_STATE_KEY:
        return True
    if context.state_key == BLENDER_ACTIVE_OBJECT_STATE_KEY:
        return active_object(resolved.view_layer) is obj
    if context.state_key == BLENDER_SELECTION_STATE_KEY and not object_selected(obj, resolved=resolved):
        return False
    items = [object_item(candidate, resolved=resolved) for candidate in _guard_candidate_objects(context, resolved)]
    query = _query_from_guard(context.query)
    projected = filtered_sorted_items(items, query=query)
    limited = projected if query.limit is None else projected[: query.limit]
    return any(item.get("id") == object_id_value for item in limited)


def _guard_candidate_objects(
    context: BlenderWebUIActionContext, resolved: ResolvedBlenderContext
) -> tuple[object, ...]:
    objects = iter_context_objects(resolved)
    if context.state_key != BLENDER_SELECTION_STATE_KEY:
        return objects
    return tuple(obj for obj in objects if object_selected(obj, resolved=resolved))


def _query_from_guard(raw: Mapping[str, JSONValue]) -> WebStateQuery:
    raw_filter = raw.get("filter")
    filters = cast(dict[str, JSONValue], raw_filter) if isinstance(raw_filter, dict) else {}
    raw_sort = raw.get("sort")
    sort = tuple(cast(list[JSONValue], raw_sort)) if isinstance(raw_sort, list) else ()
    raw_limit = raw.get("limit")
    limit = raw_limit if isinstance(raw_limit, int) and not isinstance(raw_limit, bool) and raw_limit > 0 else None
    return WebStateQuery(
        fields=(),
        filter=MappingProxyType(filters),
        sort=sort,
        limit=limit,
        raw=MappingProxyType(dict(raw)),
    )


def _select_set(obj: object, selected: bool, *, resolved: ResolvedBlenderContext) -> None:
    select_set = getattr(obj, "select_set", None)
    if not callable(select_set):
        raise BlenderWebUIStateError("provider_failed", "Blender object selection is unavailable.")
    try:
        select_set(selected, view_layer=resolved.view_layer)
    except ReferenceError as exc:
        raise BlenderWebUIStateError("state_not_found", "Blender object id is not available.") from exc
    except TypeError as exc:
        raise BlenderWebUIStateError("provider_failed", "Blender object selection requires view-layer lookup.") from exc


def _set_active_object(resolved: ResolvedBlenderContext, obj: object) -> None:
    objects = getattr(resolved.view_layer, "objects", None)
    if objects is None:
        raise BlenderWebUIStateError("provider_failed", "Blender active object target is unavailable.")
    try:
        objects.active = obj
    except AttributeError as exc:
        raise BlenderWebUIStateError("provider_failed", "Blender active object target is unavailable.") from exc


__all__ = [
    "BLENDER_OBJECT_DELETE_ACTION",
    "BLENDER_OBJECT_SELECT_ACTION",
    "BlenderWebUIActionContext",
    "BlenderWebUIActionHandler",
    "BlenderWebUIActionSpec",
    "blender_webui_action_specs",
]
