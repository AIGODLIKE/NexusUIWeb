"""Uploaded-image writeback and node creation for Texture Studio."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Protocol, cast

from ....shared import _blender
from . import source, state

_ALLOWED_MAP_TYPES = frozenset(("diffuse", "height", "normal", "metallic", "roughness", "ao", "edge", "combined"))
_NON_COLOR_MAP_TYPES = frozenset(("height", "normal", "metallic", "roughness", "ao", "edge", "combined"))
_NODE_X_GAP = 80.0
_NODE_Y_STEP = 260.0
_NODE_Y_GAP = 20.0


class _TakenResourceLike(Protocol):
    path: Path


class _MutableImageLike(Protocol):
    name: str


class _LayoutNode(Protocol):
    type: str
    width: float
    dimensions: Iterable[float]


class _MutableImageNodeLike(_LayoutNode, Protocol):
    name: str
    label: str
    image: object
    location: tuple[float, float]


class _ColorSettingsLike(Protocol):
    name: str


def handle_save_map(payload: object, context: object) -> dict[str, object]:
    data = _payload_mapping(payload)
    resource_id = _payload_string(data, "resourceId")
    map_type = _payload_map_type(data)
    storage = _payload_string(data, "storage", default="packed")
    if storage != "packed":
        raise ValueError(state.message("host.packedOnly"))

    target_id = _payload_string(data, "targetId")
    target = source.current_source_target(
        target_id,
        source_node_id=_payload_string(data, "sourceNodeId"),
        node_tree_id=_payload_string(data, "nodeTreeId"),
    )
    taken = _take_uploaded_resource(context, resource_id)
    image = _load_packed_image(Path(taken.path), target=target, map_type=map_type)
    try:
        node = _create_image_node(target=target, image=image, map_type=map_type)
    except (AttributeError, OSError, ReferenceError, RuntimeError, TypeError, ValueError):
        _remove_image_safely(image)
        raise

    return {
        "ok": True,
        "mapType": map_type,
        "targetId": target.target_id,
        "imageName": str(getattr(image, "name", "")),
        "nodeName": str(getattr(node, "name", "")),
    }


def _payload_mapping(payload: object) -> Mapping[str, object]:
    if not isinstance(payload, Mapping):
        raise ValueError(state.message("host.invalidPayload"))
    return cast(Mapping[str, object], payload)


def _payload_string(data: Mapping[str, object], key: str, *, default: str | None = None) -> str:
    value = data.get(key, default)
    if isinstance(value, str) and value:
        return value
    raise ValueError(state.message("host.missingPayload", key=key))


def _payload_map_type(data: Mapping[str, object]) -> str:
    map_type = _payload_string(data, "mapType")
    if map_type not in _ALLOWED_MAP_TYPES:
        raise ValueError(state.message("host.unsupportedMap"))
    return map_type


def _take_uploaded_resource(context: object, resource_id: str) -> _TakenResourceLike:
    resource_scope = source.safe_getattr(context, "resource")
    take = source.safe_getattr(resource_scope, "take")
    if not callable(take):
        raise RuntimeError(state.message("host.resourceUnavailable"))
    return cast(_TakenResourceLike, take(resource_id))


def _load_packed_image(path: Path, *, target: state.SourceImageTarget, map_type: str) -> object:
    bpy = _blender.load_bpy_module()
    if bpy is None:
        raise RuntimeError(state.message("host.bpyUnavailable"))
    images = source.safe_getattr(source.safe_getattr(bpy, "data"), "images")
    load = source.safe_getattr(images, "load")
    if not callable(load):
        raise RuntimeError(state.message("host.imageLoadUnavailable"))
    try:
        image = load(str(path), check_existing=False)
    except TypeError:
        image = load(str(path))
    try:
        cast(_MutableImageLike, image).name = _output_image_name(target, map_type)
        _set_image_colorspace(image, map_type)
        pack = source.safe_getattr(image, "pack")
        if not callable(pack):
            raise RuntimeError(state.message("host.imagePackUnavailable"))
        pack()
    except (AttributeError, OSError, ReferenceError, RuntimeError, TypeError, ValueError):
        _remove_image_safely(image)
        raise
    return image


def _create_image_node(*, target: state.SourceImageTarget, image: object, map_type: str) -> object:
    nodes = source.safe_getattr(target.node_tree, "nodes")
    new_node = source.safe_getattr(nodes, "new")
    if not callable(new_node):
        raise RuntimeError(state.message("host.nodeTreeReadonly"))
    try:
        node = new_node(type="ShaderNodeTexImage")
    except TypeError:
        node = new_node("ShaderNodeTexImage")
    node_name = _output_image_name(target, map_type)
    try:
        mutable_node = cast(_MutableImageNodeLike, node)
        mutable_node.name = node_name
        mutable_node.label = node_name
        mutable_node.image = image
        mutable_node.location = _next_node_location(
            cast(_LayoutNode, target.source_node), mutable_node, cast(Iterable[_LayoutNode], nodes)
        )
    except (AttributeError, ReferenceError, RuntimeError, TypeError):
        _remove_node_safely(nodes, node)
        raise
    return node


def _next_node_location(
    source_node: _LayoutNode, new_node: _LayoutNode, nodes: Iterable[_LayoutNode]
) -> tuple[float, float]:
    x, y = source.node_location(source_node)
    x += source_node.width + _NODE_X_GAP
    right = x + new_node.width
    height = _node_height(new_node)
    occupied: list[tuple[float, float]] = []
    for node in nodes:
        if node == new_node:
            continue
        left, top = source.node_location(node)
        if left < right and left + node.width > x:
            occupied.append((top, top - _node_height(node)))
    for top, bottom in sorted(occupied, reverse=True):
        if y > bottom - _NODE_Y_GAP and y - height < top + _NODE_Y_GAP:
            y = min(top - _NODE_Y_STEP, bottom - _NODE_Y_GAP)
    return x, y


def _node_height(node: _LayoutNode) -> float:
    # Drawn dimensions are in display pixels; locations and width use node-tree units.
    width_px, height_px = node.dimensions
    if width_px > 0 and height_px > 0:
        return height_px * node.width / width_px
    # Newly created nodes have no measured bounds. Expanded image controls
    # need more than one standard row even before the editor first draws them.
    return 320.0 if node.type == "TEX_IMAGE" else _NODE_Y_STEP


def _output_image_name(target: state.SourceImageTarget, map_type: str) -> str:
    base = str(target.name or "TextureStudio").strip() or "TextureStudio"
    return f"{base}_{map_type}"


def _set_image_colorspace(image: object, map_type: str) -> None:
    color_space = "Non-Color" if map_type in _NON_COLOR_MAP_TYPES else "sRGB"
    settings = source.safe_getattr(image, "colorspace_settings")
    if settings is None:
        return
    try:
        cast(_ColorSettingsLike, settings).name = color_space
    except (AttributeError, RuntimeError, TypeError):
        return


def _remove_image_safely(image: object) -> None:
    bpy = _blender.load_bpy_module()
    images = source.safe_getattr(source.safe_getattr(bpy, "data"), "images") if bpy is not None else None
    remove = source.safe_getattr(images, "remove")
    if callable(remove):
        try:
            remove(image)
        except (ReferenceError, RuntimeError, TypeError):
            return


def _remove_node_safely(nodes: object, node: object) -> None:
    remove = source.safe_getattr(nodes, "remove")
    if callable(remove):
        try:
            remove(node)
        except (ReferenceError, RuntimeError, TypeError):
            return


__all__ = ["handle_save_map"]
