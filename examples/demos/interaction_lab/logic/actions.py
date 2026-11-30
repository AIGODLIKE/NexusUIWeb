"""Blender-side commands owned by Interaction Lab."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Protocol, cast

from ....shared import _blender

_demo_object_count = 0
_CREATE_COMMANDS = {
    "create_cube": "Cube",
    "create_sphere": "Sphere",
    "create_text": "Text",
}


class _NamedBlenderDataLike(Protocol):
    name: str


class _BlenderObjectLike(Protocol):
    name: str
    data: object


class _BlenderSceneObjectLike(_BlenderObjectLike, Protocol):
    location: tuple[float, float, float]


class _BlenderTextDataLike(Protocol):
    name: str
    body: str
    align_x: str
    align_y: str
    size: float


class _BlenderMeshDataLike(Protocol):
    name: str

    def from_pydata(
        self,
        vertices: Sequence[tuple[float, float, float]],
        edges: Sequence[tuple[int, int]],
        faces: Sequence[tuple[int, ...]],
    ) -> None: ...

    def update(self) -> None: ...


class _ViewLayerObjectsLike(Protocol):
    active: object


def schedule_command(*, command: str, label: str) -> dict[str, object]:
    """Schedule one Blender object command requested by Interaction Lab."""

    if command not in _CREATE_COMMANDS:
        return {"created": False, "status": "unknown_command"}
    bpy = _blender.load_bpy_module()
    if bpy is None:
        return {"created": False, "status": "bpy_unavailable"}

    object_index = _next_object_index()
    object_name = _demo_object_name(command=command, object_index=object_index)
    location = _demo_object_location(object_index)

    app = getattr(bpy, "app", None)
    timers = getattr(app, "timers", None)
    register = getattr(timers, "register", None)
    if not callable(register):
        return {"created": False, "status": "timer_unavailable"}

    try:
        register(
            _build_create_object_timer(
                command=command,
                label=label,
                object_name=object_name,
                location=location,
            ),
            first_interval=0.0,
        )
    except RuntimeError:
        return {"created": False, "status": "schedule_failed"}
    except TypeError:
        return {"created": False, "status": "schedule_failed"}
    return {
        "created": True,
        "status": "scheduled",
        "objectName": object_name,
    }


def _next_object_index() -> int:
    global _demo_object_count  # noqa: PLW0603 - module-local demo counter.
    _demo_object_count += 1
    return _demo_object_count


def _demo_object_name(*, command: str, object_index: int) -> str:
    base_name = _CREATE_COMMANDS.get(command, "Object")
    return f"Nexus UI Web {base_name} {object_index:02d}"


def _demo_object_location(object_index: int) -> tuple[float, float, float]:
    zero_based = max(0, object_index - 1)
    column = zero_based % 3
    row = zero_based // 3
    return ((float(column) - 1.0) * 2.4, float(row) * 2.0, 0.8)


def _build_create_object_timer(
    *,
    command: str,
    label: str,
    object_name: str,
    location: tuple[float, float, float],
) -> Callable[[], float | None]:
    def _run() -> float | None:
        bpy = _blender.load_bpy_module()
        if bpy is None:
            return None
        created = _create_blender_object(
            bpy=bpy,
            command=command,
            label=label,
            object_name=object_name,
            location=location,
        )
        if created:
            _blender.tag_view3d_redraw(bpy)
        return None

    return _run


def _create_blender_object(
    *,
    bpy: object,
    command: str,
    label: str,
    object_name: str,
    location: tuple[float, float, float],
) -> bool:
    if command == "create_cube":
        if _create_cube_data_object(bpy=bpy, object_name=object_name, location=location):
            return True
        if _call_mesh_operator(bpy, "primitive_cube_add", size=1.2, location=location):
            _rename_active_object(bpy, object_name)
            return True
        return False
    if command == "create_sphere":
        if _create_sphere_data_object(bpy=bpy, object_name=object_name, location=location):
            return True
        if _call_mesh_operator(
            bpy,
            "primitive_uv_sphere_add",
            segments=32,
            ring_count=16,
            radius=0.8,
            location=location,
        ):
            _rename_active_object(bpy, object_name)
            return True
        return False
    if command == "create_text":
        if _create_text_data_object(
            bpy=bpy,
            object_name=object_name,
            label=label,
            location=location,
        ):
            return True
        if _call_object_operator(bpy, "text_add", location=location):
            _configure_active_text_object(bpy=bpy, object_name=object_name, label=label)
            return True
        return False
    return False


def _create_cube_data_object(
    *,
    bpy: object,
    object_name: str,
    location: tuple[float, float, float],
) -> bool:
    half = 0.6
    vertices: Sequence[tuple[float, float, float]] = [
        (-half, -half, -half),
        (half, -half, -half),
        (half, half, -half),
        (-half, half, -half),
        (-half, -half, half),
        (half, -half, half),
        (half, half, half),
        (-half, half, half),
    ]
    faces: Sequence[tuple[int, ...]] = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ]
    return _create_mesh_data_object(
        bpy=bpy,
        object_name=object_name,
        vertices=vertices,
        faces=faces,
        location=location,
    )


def _create_sphere_data_object(
    *,
    bpy: object,
    object_name: str,
    location: tuple[float, float, float],
) -> bool:
    vertices, faces = _uv_sphere_geometry(segments=32, rings=16, radius=0.8)
    return _create_mesh_data_object(
        bpy=bpy,
        object_name=object_name,
        vertices=vertices,
        faces=faces,
        location=location,
    )


def _create_text_data_object(
    *,
    bpy: object,
    object_name: str,
    label: str,
    location: tuple[float, float, float],
) -> bool:
    curve = _new_curve(bpy, f"{object_name} Data")
    if curve is None:
        return False
    _configure_text_data(data=curve, label=label)
    return _create_data_object(
        bpy=bpy,
        object_name=object_name,
        data_block=curve,
        location=location,
    )


def _create_mesh_data_object(
    *,
    bpy: object,
    object_name: str,
    vertices: Sequence[tuple[float, float, float]],
    faces: Sequence[tuple[int, ...]],
    location: tuple[float, float, float],
) -> bool:
    mesh = _new_mesh(bpy, f"{object_name} Data")
    if mesh is None:
        return False
    mesh_data = cast(_BlenderMeshDataLike, mesh)
    try:
        mesh_data.from_pydata(vertices, [], faces)
        mesh_data.update()
    except (RuntimeError, TypeError):
        return False
    return _create_data_object(
        bpy=bpy,
        object_name=object_name,
        data_block=mesh,
        location=location,
    )


def _create_data_object(
    *,
    bpy: object,
    object_name: str,
    data_block: object,
    location: tuple[float, float, float],
) -> bool:
    blender_object = _new_object(bpy, object_name, data_block)
    if blender_object is None:
        return False
    cast(_BlenderSceneObjectLike, blender_object).location = location
    if not _link_object_to_scene(bpy, blender_object):
        return False
    _activate_object(bpy, blender_object)
    return True


def _uv_sphere_geometry(
    *,
    segments: int,
    rings: int,
    radius: float,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]:
    normalized_segments = max(3, segments)
    normalized_rings = max(3, rings)
    vertices: list[tuple[float, float, float]] = [(0.0, 0.0, radius)]
    faces: list[tuple[int, ...]] = []
    for ring_index in range(1, normalized_rings):
        phi = math.pi * float(ring_index) / float(normalized_rings)
        z = radius * math.cos(phi)
        ring_radius = radius * math.sin(phi)
        for segment_index in range(normalized_segments):
            theta = math.tau * float(segment_index) / float(normalized_segments)
            vertices.append(
                (
                    ring_radius * math.cos(theta),
                    ring_radius * math.sin(theta),
                    z,
                )
            )
    bottom_index = len(vertices)
    vertices.append((0.0, 0.0, -radius))

    first_ring = 1
    last_ring = 1 + (normalized_rings - 2) * normalized_segments
    for segment_index in range(normalized_segments):
        next_segment = (segment_index + 1) % normalized_segments
        faces.append((0, first_ring + segment_index, first_ring + next_segment))
        faces.append((bottom_index, last_ring + next_segment, last_ring + segment_index))

    for ring_index in range(normalized_rings - 2):
        current_ring = 1 + ring_index * normalized_segments
        next_ring = current_ring + normalized_segments
        for segment_index in range(normalized_segments):
            next_segment = (segment_index + 1) % normalized_segments
            faces.append(
                (
                    current_ring + segment_index,
                    next_ring + segment_index,
                    next_ring + next_segment,
                    current_ring + next_segment,
                )
            )
    return vertices, faces


def _new_mesh(bpy: object, data_name: str) -> object | None:
    data = getattr(bpy, "data", None)
    meshes = getattr(data, "meshes", None)
    new_mesh = getattr(meshes, "new", None)
    if not callable(new_mesh):
        return None
    try:
        mesh: object = new_mesh(data_name)
        return mesh
    except (RuntimeError, TypeError):
        return None


def _new_curve(bpy: object, data_name: str) -> object | None:
    data = getattr(bpy, "data", None)
    curves = getattr(data, "curves", None)
    new_curve = getattr(curves, "new", None)
    if not callable(new_curve):
        return None
    try:
        curve_by_keyword: object = new_curve(data_name, type="FONT")
        return curve_by_keyword
    except TypeError:
        try:
            curve_by_position: object = new_curve(data_name, "FONT")
            return curve_by_position
        except (RuntimeError, TypeError):
            return None
    except RuntimeError:
        return None


def _new_object(bpy: object, object_name: str, data_block: object) -> object | None:
    data = getattr(bpy, "data", None)
    objects = getattr(data, "objects", None)
    new_object = getattr(objects, "new", None)
    if not callable(new_object):
        return None
    try:
        blender_object: object = new_object(object_name, data_block)
        return blender_object
    except (RuntimeError, TypeError):
        return None


def _link_object_to_scene(bpy: object, blender_object: object) -> bool:
    collection = _current_collection(bpy)
    collection_objects = getattr(collection, "objects", None)
    link = getattr(collection_objects, "link", None)
    if not callable(link):
        return False
    try:
        link(blender_object)
    except (RuntimeError, TypeError):
        return False
    return True


def _current_collection(bpy: object) -> object | None:
    context = getattr(bpy, "context", None)
    collection: object | None = getattr(context, "collection", None)
    if collection is not None:
        return collection
    scene = getattr(context, "scene", None)
    scene_collection: object | None = getattr(scene, "collection", None)
    return scene_collection


def _activate_object(bpy: object, blender_object: object) -> None:
    select_set = getattr(blender_object, "select_set", None)
    if callable(select_set):
        try:
            select_set(True)
        except (RuntimeError, TypeError):
            return
    context = getattr(bpy, "context", None)
    view_layer = getattr(context, "view_layer", None)
    view_layer_objects = getattr(view_layer, "objects", None)
    if view_layer_objects is not None:
        cast(_ViewLayerObjectsLike, view_layer_objects).active = blender_object


def _configure_text_data(*, data: object, label: str) -> None:
    text_data = cast(_BlenderTextDataLike, data)
    text_data.body = f"Nexus UI Web {label}"
    text_data.align_x = "CENTER"
    text_data.align_y = "CENTER"
    text_data.size = 0.65


def _call_mesh_operator(bpy: object, operator_name: str, **kwargs: object) -> bool:
    ops = getattr(bpy, "ops", None)
    mesh_ops = getattr(ops, "mesh", None)
    operator = getattr(mesh_ops, operator_name, None)
    if not callable(operator):
        return False
    try:
        result = operator(**kwargs)
    except RuntimeError:
        return False
    except TypeError:
        return False
    return _operator_finished(result)


def _call_object_operator(bpy: object, operator_name: str, **kwargs: object) -> bool:
    ops = getattr(bpy, "ops", None)
    object_ops = getattr(ops, "object", None)
    operator = getattr(object_ops, operator_name, None)
    if not callable(operator):
        return False
    try:
        result = operator(**kwargs)
    except RuntimeError:
        return False
    except TypeError:
        return False
    return _operator_finished(result)


def _operator_finished(result: object) -> bool:
    return isinstance(result, set) and "FINISHED" in result


def _rename_active_object(bpy: object, object_name: str) -> None:
    active_object = _active_object(bpy)
    if active_object is None:
        return
    blender_object = cast(_BlenderObjectLike, active_object)
    blender_object.name = object_name
    data = blender_object.data
    if data is not None:
        cast(_NamedBlenderDataLike, data).name = f"{object_name} Data"


def _configure_active_text_object(*, bpy: object, object_name: str, label: str) -> None:
    _rename_active_object(bpy, object_name)
    active_object = _active_object(bpy)
    if active_object is None:
        return
    data = getattr(active_object, "data", None)
    if data is None:
        return
    _configure_text_data(data=data, label=label)


def _active_object(bpy: object) -> object | None:
    context = getattr(bpy, "context", None)
    active_object: object | None = getattr(context, "object", None)
    if active_object is not None:
        return active_object
    fallback_object: object | None = getattr(context, "active_object", None)
    return fallback_object
