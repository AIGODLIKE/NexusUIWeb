"""Image-node source selection and HDR discovery for Texture Studio."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from ....shared import _blender
from . import state


@dataclass(frozen=True, slots=True)
class _SourceNodeCandidate:
    node: object
    node_tree: object


def set_context_source(context: object) -> bool:
    """Capture the current Shader Editor image node as the Texture Studio source."""

    state.set_context_metadata(_context_summary(context), _environment_hdr_from_context(context))
    state.reset_mesh_state()
    target = _source_target_from_context(context)
    state.set_source_target(target)
    state.invalidate_source_state()
    return target is not None


def snapshot_source_image(query: object, context: object) -> dict[str, object]:
    """Expose the right-click-selected Blender image as a Web resource."""

    del query, context
    target = state.source_target()
    if target is None:
        summary = state.last_context_summary() or state.message("host.contextUnchecked")
        return {
            "item": _with_hdr_resource(
                _empty_source_item("no_source", state.message("host.noCapturedNode", summary=summary))
            )
        }
    item: dict[str, object] = {
        "id": target.target_id,
        "targetId": target.target_id,
        "name": target.name,
        "width": target.width,
        "height": target.height,
        "colorspace": target.colorspace,
        "sourceNodeId": target.source_node_id,
        "nodeTreeId": target.node_tree_id,
        "materialId": target.material_id,
        "status": "ready",
        "reason": "",
        "resourceRef": None,
        "byteLength": 0,
        "hdrResourceRef": None,
        "hdrByteLength": 0,
        "hdrName": "",
        "hdrSource": "",
    }
    resource_image = state.resource_image()
    if resource_image is None:
        item["status"] = "resource_bridge_unavailable"
        item["reason"] = state.message("host.resourceNotReady")
        return {"item": item}
    try:
        ref = resource_image(target.target_id, image=target.image)
    except (RuntimeError, ValueError, TypeError) as exc:
        item["status"] = "source_unavailable"
        item["reason"] = state.message("host.publishFailed", error=exc)
        return {"item": _with_hdr_resource(item)}
    byte_length = ref.get("byteLength")
    item.update(
        {
            "resourceRef": ref,
            "byteLength": byte_length if isinstance(byte_length, int) and not isinstance(byte_length, bool) else 0,
        }
    )
    return {"item": _with_hdr_resource(item)}


def _with_hdr_resource(item: dict[str, object]) -> dict[str, object]:
    item.setdefault("hdrResourceRef", None)
    item.setdefault("hdrByteLength", 0)
    item.setdefault("hdrName", "")
    item.setdefault("hdrSource", "")
    resource_image = state.resource_image()
    if resource_image is None:
        return item
    target = state.environment_hdr()
    if target is not None and _attach_hdr_resource(item, resource_image=resource_image, target=target):
        return item
    return _with_packaged_hdr(item, resource_image=resource_image)


def _with_packaged_hdr(
    item: dict[str, object],
    *,
    resource_image: state.ResourceImageCallback,
) -> dict[str, object]:
    hdr_path = Path(__file__).resolve().parents[1] / "web" / "public" / "hdr" / "studio_small_09_1k.hdr"
    target = state.HDRResourceTarget(
        path=hdr_path,
        key="texture-studio-hdr:studio-small-09-1k",
        name="studio_small_09_1k.hdr",
        source="default",
    )
    _attach_hdr_resource(item, resource_image=resource_image, target=target)
    return item


def _attach_hdr_resource(
    item: dict[str, object],
    *,
    resource_image: state.ResourceImageCallback,
    target: state.HDRResourceTarget,
) -> bool:
    try:
        ref = resource_image(target.key, mime="image/vnd.radiance", path=target.path)
    except (RuntimeError, ValueError, TypeError):
        return False
    byte_length = ref.get("byteLength")
    item["hdrResourceRef"] = ref
    item["hdrByteLength"] = byte_length if isinstance(byte_length, int) and not isinstance(byte_length, bool) else 0
    item["hdrName"] = target.name
    item["hdrSource"] = target.source
    return True


# INTENTIONAL_KEEP: Manual inspection helper retained for the private demo's
# interactive workflow.
def context_image(context: object) -> object | None:
    target = _source_target_from_context(context)
    return None if target is None else target.image


def current_source_target(target_id: str, *, source_node_id: str, node_tree_id: str) -> state.SourceImageTarget:
    target = state.source_target()
    if target is None:
        raise RuntimeError(state.message("host.targetMissing"))
    if (target.target_id, target.source_node_id, target.node_tree_id) != (target_id, source_node_id, node_tree_id):
        raise RuntimeError(state.message("host.targetChanged"))
    if not _source_target_is_current(target):
        raise RuntimeError(state.message("host.targetInvalid"))
    return target


def _source_target_is_current(target: state.SourceImageTarget) -> bool:
    if not _node_tree_contains_node(target.node_tree, target.source_node):
        return False
    image = _node_image(target.source_node)
    if image is target.image:
        return True
    return image is not None and _image_target_id(image) == target.target_id


def _source_target_from_context(context: object) -> state.SourceImageTarget | None:
    candidate = _source_node_candidate(context)
    if candidate is None:
        return None
    return _source_target_from_node(context, candidate)


def _source_node_candidate(context: object) -> _SourceNodeCandidate | None:
    for node in _active_nodes_from_context(context):
        candidate = _candidate_from_node(context, node)
        if candidate is not None:
            return candidate
    for node in selected_nodes_from_context(context):
        candidate = _candidate_from_node(context, node)
        if candidate is not None:
            return candidate
    for node in _selected_nodes_from_space(context):
        candidate = _candidate_from_node(context, node)
        if candidate is not None:
            return candidate
    return None


def _candidate_from_node(context: object, node: object | None) -> _SourceNodeCandidate | None:
    if _node_image(node) is None:
        return None
    node_tree = _node_tree_for_node(context, cast(object, node))
    if node_tree is None:
        return None
    return _SourceNodeCandidate(node=cast(object, node), node_tree=node_tree)


def _active_nodes_from_context(context: object) -> tuple[object, ...]:
    nodes: list[object] = []
    _append_unique_node(nodes, safe_getattr(context, "active_node"))
    space = safe_getattr(context, "space_data")
    for tree_attr in ("edit_tree", "node_tree"):
        tree = safe_getattr(space, tree_attr)
        tree_nodes = safe_getattr(tree, "nodes")
        _append_unique_node(nodes, safe_getattr(tree_nodes, "active"))
    return tuple(nodes)


def _selected_nodes_from_space(context: object) -> tuple[object, ...]:
    space = safe_getattr(context, "space_data")
    selected: list[object] = []
    for tree_attr in ("edit_tree", "node_tree"):
        tree = safe_getattr(space, tree_attr)
        tree_nodes = safe_getattr(tree, "nodes")
        for node in _iter_nodes(tree_nodes):
            if safe_getattr(node, "select", False):
                _append_unique_node(selected, node)
    return tuple(selected)


def _node_trees_from_context(context: object) -> tuple[object, ...]:
    trees: list[object] = []
    space = safe_getattr(context, "space_data")
    for tree_attr in ("edit_tree", "node_tree"):
        _append_unique_node(trees, safe_getattr(space, tree_attr))
    material = _material_from_context(context)
    _append_unique_node(trees, safe_getattr(material, "node_tree"))
    return tuple(trees)


def _node_tree_for_node(context: object, node: object) -> object | None:
    for tree in _node_trees_from_context(context):
        if _node_tree_contains_node(tree, node):
            return tree
    return None


def _node_tree_contains_node(node_tree: object, node: object) -> bool:
    nodes = safe_getattr(node_tree, "nodes")
    node_id = _rna_target_id("texture-studio-node", node)
    for candidate in _iter_nodes(nodes):
        if candidate is node:
            return True
        if node_id is not None and _rna_target_id("texture-studio-node", candidate) == node_id:
            return True
    return False


def _material_from_context(context: object) -> object | None:
    material = cast(object | None, safe_getattr(context, "material"))
    if material is not None:
        return material
    for object_attr in ("object", "active_object"):
        candidate = cast(object | None, safe_getattr(context, object_attr))
        material = cast(object | None, safe_getattr(candidate, "active_material"))
        if material is not None:
            return material
    return None


def _environment_hdr_from_context(context: object) -> state.HDRResourceTarget | None:
    world = _world_from_context(context)
    node_tree = safe_getattr(world, "node_tree")
    render = safe_getattr(safe_getattr(context, "scene"), "render")
    engine = safe_getattr(render, "engine")
    output_target = {"CYCLES": "CYCLES", "BLENDER_EEVEE": "EEVEE", "BLENDER_EEVEE_NEXT": "EEVEE"}.get(
        str(engine), "ALL"
    )
    candidates = _linked_environment_texture_nodes(node_tree, output_target) or _environment_texture_nodes(node_tree)
    for node in candidates:
        target = _hdr_target_from_environment_node(node)
        if target is not None:
            return target
    return None


def _world_from_context(context: object) -> object | None:
    scene = safe_getattr(context, "scene")
    world = safe_getattr(scene, "world")
    if world is not None:
        return world
    return cast(object | None, safe_getattr(context, "world"))


def _linked_environment_texture_nodes(node_tree: object | None, output_target: str) -> tuple[object, ...]:
    get_output = safe_getattr(node_tree, "get_output_node")
    output = get_output(output_target) if callable(get_output) else None
    if output is None:
        return ()
    result: list[object] = []
    stack: list[tuple[object, tuple[object, ...]]] = [
        (socket, ()) for socket in _linked_outputs(safe_getattr(output, "inputs"))
    ]
    seen: set[tuple[object, tuple[object, ...]]] = set()
    while stack:
        step = stack.pop()
        if step in seen:
            continue
        seen.add(step)
        socket, groups = step
        node = safe_getattr(socket, "node")
        if _is_environment_texture_node(node) and not safe_getattr(node, "mute"):
            result.append(node)
            continue
        inputs, parents = _upstream_inputs(node, socket, groups)
        stack.extend((upstream, parents) for upstream in _linked_outputs(inputs))
    return tuple(result)


def _linked_outputs(inputs: object) -> Iterable[object]:
    for socket in _iter_nodes(inputs):
        for link in _iter_nodes(safe_getattr(socket, "links")):
            if safe_getattr(link, "is_valid", True) and not safe_getattr(link, "is_muted", False):
                yield safe_getattr(link, "from_socket")


def _upstream_inputs(
    node: object, socket: object, groups: tuple[object, ...]
) -> tuple[tuple[object, ...], tuple[object, ...]]:
    if safe_getattr(node, "mute"):
        links = _iter_nodes(safe_getattr(node, "internal_links"))
        return tuple(
            safe_getattr(link, "from_socket") for link in links if safe_getattr(link, "to_socket") == socket
        ), groups

    # Group interfaces share socket identifiers even when their display names change.
    if _is_group_node(node):
        nodes = _iter_nodes(safe_getattr(safe_getattr(node, "node_tree"), "nodes"))
        groups = (*groups, node)
        node = next((n for n in nodes if _is_group_output_node(n) and safe_getattr(n, "is_active_output")), None)
    elif _node_type_name(node) in {"GROUP_INPUT", "NodeGroupInput"} and groups:
        node, groups = groups[-1], groups[:-1]
    else:
        return _iter_nodes(safe_getattr(node, "inputs")), groups
    identifier = safe_getattr(socket, "identifier")
    inputs = _iter_nodes(safe_getattr(node, "inputs"))
    return tuple(inp for inp in inputs if safe_getattr(inp, "identifier") == identifier), groups


def _environment_texture_nodes(node_tree: object | None) -> tuple[object, ...]:
    result: list[object] = []
    _collect_all_environment_nodes(node_tree, result=result, seen_trees=set())
    return tuple(result)


def _collect_all_environment_nodes(
    node_tree: object | None,
    *,
    result: list[object],
    seen_trees: set[object],
) -> None:
    if node_tree is None or node_tree in seen_trees:
        return
    seen_trees.add(node_tree)
    for node in _iter_nodes(safe_getattr(node_tree, "nodes")):
        if _is_environment_texture_node(node):
            result.append(node)
        if _is_group_node(node):
            _collect_all_environment_nodes(safe_getattr(node, "node_tree"), result=result, seen_trees=seen_trees)


def _is_environment_texture_node(node: object) -> bool:
    return _node_type_name(node) in {"TEX_ENVIRONMENT", "ShaderNodeTexEnvironment"}


def _is_group_node(node: object) -> bool:
    return _node_type_name(node) in {"GROUP", "ShaderNodeGroup"}


def _is_group_output_node(node: object) -> bool:
    return _node_type_name(node) in {"GROUP_OUTPUT", "NodeGroupOutput"}


def _node_type_name(node: object) -> str:
    return str(safe_getattr(node, "bl_idname", "") or safe_getattr(node, "type", "") or "")


def _hdr_target_from_environment_node(node: object) -> state.HDRResourceTarget | None:
    image = _node_image(node)
    path = _hdr_image_path(image)
    if path is None:
        return None
    image_id = _rna_target_id("texture-studio-hdr", image)
    return state.HDRResourceTarget(
        path=path,
        key=image_id or "texture-studio-hdr:world",
        name=str(safe_getattr(image, "name", "") or path.name),
        source="blender_world",
    )


def _hdr_image_path(image: object | None) -> Path | None:
    raw = _image_filepath(image)
    if raw is None:
        return None
    resolved = _resolve_blender_path(raw, image=image)
    if resolved is None or resolved.suffix.lower() != ".hdr":
        return None
    return resolved if resolved.is_file() else None


def _image_filepath(image: object | None) -> str | None:
    for attribute in ("filepath", "filepath_raw"):
        raw = safe_getattr(image, attribute)
        if isinstance(raw, str) and raw.strip():
            return raw
    return None


def _resolve_blender_path(raw: str, *, image: object | None) -> Path | None:
    path_text = raw
    bpy = _blender.load_bpy_module()
    blender_path = safe_getattr(bpy, "path")
    abspath = safe_getattr(blender_path, "abspath")
    if callable(abspath):
        try:
            path_text = str(abspath(raw, library=getattr(image, "library", None)))
        except (ReferenceError, RuntimeError, TypeError, ValueError):
            if raw.startswith("//"):
                return None
    elif raw.startswith("//"):
        return None
    try:
        path = Path(path_text)
        if raw.startswith("//") and not path.is_absolute():
            return None
        return path.expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None


def _source_target_from_node(context: object, candidate: _SourceNodeCandidate) -> state.SourceImageTarget | None:
    image = _node_image(candidate.node)
    if image is None:
        return None
    target_id = _image_target_id(image)
    dimensions = _image_dimensions(image)
    if target_id is None or dimensions is None:
        return None
    source_node_id = _rna_target_id("texture-studio-node", candidate.node) or target_id
    node_tree_id = _rna_target_id("texture-studio-tree", candidate.node_tree) or source_node_id
    material_id = _rna_target_id("texture-studio-material", _material_from_context(context)) or ""
    return state.SourceImageTarget(
        image=image,
        source_node=candidate.node,
        node_tree=candidate.node_tree,
        target_id=target_id,
        source_node_id=source_node_id,
        node_tree_id=node_tree_id,
        material_id=material_id,
        name=str(getattr(image, "name", "") or target_id),
        width=dimensions[0],
        height=dimensions[1],
        colorspace=_image_colorspace(image),
    )


def _image_target_id(image: object) -> str | None:
    return _rna_target_id("texture-studio-source", image)


def _rna_target_id(prefix: str, value: object | None) -> str | None:
    if value is None:
        return None
    session_uid = safe_getattr(value, "session_uid")
    if isinstance(session_uid, int) and not isinstance(session_uid, bool) and session_uid > 0:
        return f"{prefix}:{session_uid}"
    as_pointer = safe_getattr(value, "as_pointer")
    if callable(as_pointer):
        try:
            pointer = as_pointer()
        except (ReferenceError, RuntimeError):
            pointer = None
        if isinstance(pointer, int) and not isinstance(pointer, bool) and pointer > 0:
            return f"{prefix}:pointer-{pointer}"
    name = str(safe_getattr(value, "name", "") or "").strip()
    if name:
        return f"{prefix}:name-{name}"
    return None


def node_location(node: object) -> tuple[float, float]:
    # Output nodes have no parent. Compare all nodes in node-tree coordinates.
    location = safe_getattr(node, "location_absolute")
    if location is None:
        location = safe_getattr(node, "location")
    try:
        values = tuple(cast(Iterable[object], location))
    except (ReferenceError, RuntimeError, TypeError):
        return (
            numeric(safe_getattr(location, "x", 0.0), fallback=0.0),
            numeric(safe_getattr(location, "y", 0.0), fallback=0.0),
        )
    if len(values) >= 2:
        return (numeric(values[0], fallback=0.0), numeric(values[1], fallback=0.0))
    return (0.0, 0.0)


def _context_summary(context: object) -> str:
    labels: list[str] = []
    _append_node_label(labels, "active_node", safe_getattr(context, "active_node"))
    space = safe_getattr(context, "space_data")
    for tree_attr in ("edit_tree", "node_tree"):
        tree = safe_getattr(space, tree_attr)
        tree_nodes = safe_getattr(tree, "nodes")
        _append_node_label(labels, f"{tree_attr}.active", safe_getattr(tree_nodes, "active"))
    for node in selected_nodes_from_context(context)[:6]:
        _append_node_label(labels, "selected", node)
    if not labels:
        return state.message("host.noNodes")
    return state.message("host.seenNodes", labels="; ".join(labels[:8]))


def _append_node_label(labels: list[str], source: str, node: object | None) -> None:
    if node is None:
        return
    node_type = str(safe_getattr(node, "bl_idname", "") or safe_getattr(node, "type", "") or type(node).__name__)
    node_name = str(safe_getattr(node, "name", "") or "")
    image_name = str(safe_getattr(safe_getattr(node, "image"), "name", "") or "")
    label = f"{source}={node_type}"
    if node_name:
        label += f"/{node_name}"
    if image_name:
        label += f"/image:{image_name}"
    if label not in labels:
        labels.append(label)


def _image_dimensions(image: object) -> tuple[int, int] | None:
    size = safe_getattr(image, "size")
    try:
        values = tuple(cast(Iterable[object], size))
    except (ReferenceError, RuntimeError, TypeError):
        return None
    if len(values) < 2:
        return None
    width, height = values[:2]
    if not isinstance(width, int) or isinstance(width, bool):
        return None
    if not isinstance(height, int) or isinstance(height, bool):
        return None
    if width <= 0 or height <= 0:
        return None
    return (width, height)


def _image_colorspace(image: object) -> str:
    settings = safe_getattr(image, "colorspace_settings")
    name = safe_getattr(settings, "name", "")
    return name if isinstance(name, str) and name else "unknown"


def _iter_nodes(nodes: object) -> tuple[object, ...]:
    if nodes is None:
        return ()
    try:
        return tuple(cast(Iterable[object], nodes))
    except (ReferenceError, RuntimeError, TypeError):
        return ()


def _append_unique_node(nodes: list[object], node: object | None) -> None:
    if node is not None and not any(existing is node for existing in nodes):
        nodes.append(node)


def _node_image(node: object | None) -> object | None:
    if node is None:
        return None
    return cast(object | None, safe_getattr(node, "image"))


def numeric(value: object, *, fallback: float) -> float:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return fallback


def selected_nodes_from_context(context: object) -> tuple[object, ...]:
    try:
        return tuple(cast(Iterable[object], safe_getattr(context, "selected_nodes", ()) or ()))
    except (ReferenceError, RuntimeError, TypeError):
        return ()


def safe_getattr(value: object | None, name: str, default: object = None) -> object:
    if value is None:
        return default
    try:
        return getattr(value, name, default)
    except (ReferenceError, RuntimeError):
        return default


def _empty_source_item(status: str, reason: str) -> dict[str, object]:
    return {
        "id": "texture-studio-source:none",
        "targetId": "texture-studio-source:none",
        "name": state.message("host.noTexture"),
        "width": 0,
        "height": 0,
        "colorspace": "unknown",
        "sourceNodeId": "",
        "nodeTreeId": "",
        "materialId": "",
        "status": status,
        "reason": reason,
        "resourceRef": None,
        "byteLength": 0,
        "hdrResourceRef": None,
        "hdrByteLength": 0,
    }


__all__ = [
    "context_image",
    "current_source_target",
    "node_location",
    "numeric",
    "safe_getattr",
    "selected_nodes_from_context",
    "set_context_source",
    "snapshot_source_image",
]
