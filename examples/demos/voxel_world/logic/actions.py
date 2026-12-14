"""Lazy Blender construction for the neutral Voxel World demonstration."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Final

from ....shared import _blender
from . import textures, worldgen

_OWNER: Final = "voxel_world"
_OWNER_KEY: Final = "nexus_web_examples_owner"
_ROLE_KEY: Final = "nexus_web_examples_role"
_OBJECTS_KEY: Final = "nexus_web_generated_objects"
_MESHES_KEY: Final = "nexus_web_generated_meshes"
_LIGHTS_KEY: Final = "nexus_web_generated_lights"
_MATERIALS_KEY: Final = "nexus_web_generated_materials"
_IMAGES_KEY: Final = "nexus_web_generated_images"
_WORLD_KEY: Final = "nexus_web_generated_worlds"
_REGISTRY_KEYS: Final = (_OBJECTS_KEY, _MESHES_KEY, _LIGHTS_KEY, _MATERIALS_KEY, _IMAGES_KEY, _WORLD_KEY)
_COLLECTION_KEY: Final = "nexus_web_generated_collection"
_TILE_EDGE: Final = 32
BLOCK_SCALE: Final = 0.1
_ROOT_NAME: Final = "Voxel World Root"
_COLLECTION_NAME: Final = "Voxel World"


@dataclass(slots=True)
class _TerrainRecord:
    scene_uid: int
    target: str
    world: dict[str, object]
    removed_cells: set[tuple[int, int, int]] = field(default_factory=set)


_terrains: dict[str, _TerrainRecord] = {}
_generation_token = 0
_building = False
_partial_collection: object | None = None
_generation_notify: Callable[[str], None] | None = None


class PreviewSettings:
    """Keep reversible Blender properties out of saved projects."""

    def __init__(self) -> None:
        self._active: list[tuple[object, str, object, object]] = []
        self._paused: list[tuple[object, str, object, object]] = []

    def set(self, target: object, name: str, value: object) -> None:
        before = getattr(target, name)
        if before != value:
            setattr(target, name, value)
            self._active.append((target, name, before, getattr(target, name)))

    @staticmethod
    def _reverse(source: list, destination: list) -> None:
        while source:
            target, name, restore, expected = source.pop()
            try:
                if getattr(target, name) == expected:
                    setattr(target, name, restore)
                    destination.append((target, name, expected, restore))
            except (AttributeError, ReferenceError, RuntimeError, TypeError):
                continue  # The user may have deleted a data-block or closed a viewport.

    def pause(self) -> None:
        self._reverse(self._active, self._paused)

    def resume(self) -> None:
        self._reverse(self._paused, self._active)

    def restore(self) -> None:
        self.pause()
        self._paused.clear()


class _ViewportPreviewSettings:
    """Track reversible overrides on shared 3D viewports independently from scenes."""

    def __init__(self) -> None:
        self._active: list[tuple[object, str, object, object]] = []
        self._paused: list[tuple[object, str, object, object]] = []

    def apply(
        self,
        target: object,
        name: str,
        value: object,
    ) -> tuple[str, int, tuple[object, str, object, object] | None, object] | None:
        current = getattr(target, name)
        for index, (entry_target, entry_name, before, expected) in enumerate(self._active):
            try:
                same_target = entry_target == target
            except (ReferenceError, RuntimeError):
                continue
            if not same_target or entry_name != name:
                continue
            if current == value and expected == value:
                return None
            if current != value:
                setattr(target, name, value)
            updated_before = before if current == expected else current
            previous = (entry_target, entry_name, before, expected)
            self._active[index] = (target, name, updated_before, getattr(target, name))
            return ("replace", index, previous, current)
        if current == value:
            return None
        setattr(target, name, value)
        self._active.append((target, name, current, getattr(target, name)))
        return ("append", len(self._active) - 1, None, current)

    def rollback(
        self,
        changes: list[tuple[str, int, tuple[object, str, object, object] | None, object]],
    ) -> None:
        while changes:
            kind, index, previous, previous_value = changes.pop()
            if kind == "append" and index < len(self._active):
                target, name, _restore, expected = self._active.pop(index)
                try:
                    if getattr(target, name) == expected:
                        setattr(target, name, previous_value)
                except (AttributeError, ReferenceError, RuntimeError, TypeError):
                    pass
            elif kind == "replace" and previous is not None and index < len(self._active):
                target, name, _restore, expected = self._active[index]
                self._active[index] = previous
                try:
                    if getattr(target, name) == expected:
                        setattr(target, name, previous_value)
                except (AttributeError, ReferenceError, RuntimeError, TypeError):
                    pass

    def pause(self) -> None:
        PreviewSettings._reverse(self._active, self._paused)

    def resume(self) -> None:
        PreviewSettings._reverse(self._paused, self._active)

    def restore(self) -> None:
        self.pause()
        self._paused.clear()


class ScenePreviewManager:
    """Keep per-scene preview overrides separate from shared 3D viewport overrides."""

    def __init__(self) -> None:
        self._scenes: dict[int, PreviewSettings] = {}
        self._viewports = _ViewportPreviewSettings()

    def prepare_scene(self, scene_uid: int) -> PreviewSettings | None:
        previous = self._scenes.get(scene_uid)
        if previous is not None:
            previous.pause()
        return previous

    def commit_scene(self, scene_uid: int, preview: PreviewSettings) -> None:
        self._scenes[scene_uid] = preview

    def apply_viewport(
        self,
        target: object,
        name: str,
        value: object,
    ) -> tuple[str, int, tuple[object, str, object, object] | None, object] | None:
        return self._viewports.apply(target, name, value)

    def rollback_viewports(
        self,
        changes: list[tuple[str, int, tuple[object, str, object, object] | None, object]],
    ) -> None:
        self._viewports.rollback(changes)

    def prune_scenes(self, live_scene_uids: set[int]) -> None:
        for scene_uid in [uid for uid in self._scenes if uid not in live_scene_uids]:
            self._scenes.pop(scene_uid, None)

    def pause(self) -> None:
        for preview in self._scenes.values():
            preview.pause()
        self._viewports.pause()

    def resume(self) -> None:
        for preview in self._scenes.values():
            preview.resume()
        self._viewports.resume()

    def restore(self) -> None:
        for preview in self._scenes.values():
            preview.restore()
        self._scenes.clear()
        self._viewports.restore()


scene_preview = ScenePreviewManager()


def _prune_stale_state(bpy: object) -> None:
    live_scenes = {scene.session_uid: scene for scene in bpy.data.scenes}
    scene_preview.prune_scenes(set(live_scenes))
    stale_targets: list[str] = []
    for target, record in _terrains.items():
        scene = live_scenes.get(record.scene_uid)
        if scene is None:
            stale_targets.append(target)
            continue
        collection = _editable_collection(bpy, scene)
        if _terrain_target(scene, collection) != target:
            stale_targets.append(target)
    for target in stale_targets:
        _terrains.pop(target, None)


def _current_terrain(bpy: object) -> tuple[object, object, _TerrainRecord] | None:
    _prune_stale_state(bpy)
    scene = bpy.context.scene
    collection = _editable_collection(bpy, scene)
    target = _terrain_target(scene, collection)
    if collection is None or target is None:
        return None
    record = _terrains.get(target)
    if record is None:
        return None
    return scene, collection, record


def last_terrain() -> tuple[dict[str, object], object] | None:
    """Return the finished world and its registered root in the current scene."""

    bpy = _blender.load_bpy_module()
    if bpy is None:
        return None
    current = _current_terrain(bpy)
    if current is None:
        return None
    _scene, collection, record = current
    root = collection.get(_OBJECTS_KEY, {}).get("root")
    return None if root is None else (record.world, root)


def last_world() -> dict[str, object] | None:
    terrain = last_terrain()
    return terrain[0] if terrain is not None else None


def excavated_cells() -> frozenset[tuple[int, int, int]]:
    """Snapshot the current scene world's successfully rebuilt excavations."""

    bpy = _blender.load_bpy_module()
    if bpy is None:
        return frozenset()
    current = _current_terrain(bpy)
    if current is None:
        return frozenset()
    return frozenset(current[2].removed_cells)


def build_in_progress() -> bool:
    """Tell the UI whether one progressively scheduled build is still active."""

    return _building


def cancel_generation(status: str = "cancelled") -> None:
    """Invalidate the active timer and remove only an incomplete demo build."""

    global _generation_token, _building, _partial_collection, _generation_notify
    if not _building:
        return
    notify, _generation_notify = _generation_notify, None
    _generation_token += 1
    _building = False
    collection, _partial_collection = _partial_collection, None
    bpy = _blender.load_bpy_module()
    if bpy is not None and _is_owned(collection):
        _discard_collection(bpy, collection)
    if notify is not None:
        notify(status)


def abandon_for_file_load() -> None:
    """Drop all references owned by the file Blender is about to replace."""

    cancel_generation()
    scene_preview.restore()
    _terrains.clear()


def _tag(data: object, role: str) -> None:
    data[_OWNER_KEY] = _OWNER
    data[_ROLE_KEY] = role


def _is_owned(data: object) -> bool:
    try:
        return data.get(_OWNER_KEY) == _OWNER
    except (AttributeError, ReferenceError, RuntimeError, TypeError):
        return False


def _number(value: object, default: float | int, low: float, high: float, *, integral: bool) -> float | int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    bounded = min(high, max(low, float(value)))
    return int(bounded) if integral else bounded


def _sanitize(payload: dict[str, object]) -> dict[str, float | int | bool]:
    """Turn untrusted bridge input into the exact generator parameter model."""

    values: dict[str, float | int | bool] = dict(worldgen.DEFAULT_PARAMS)
    numeric_limits: dict[str, tuple[float, float, bool]] = {
        "seed": (1.0, 2_147_483_646.0, True),
        "extent_idx": (0.0, float(len(worldgen.EXTENTS) - 1), True),
        "waterline": (6.0, 48.0, True),
        "min_height": (0.0, 80.0, True),
        "max_height": (16.0, 160.0, True),
        "relief": (0.15, 1.0, False),
        "roughness": (0.0, 1.0, False),
        "broadness": (0.2, 1.0, False),
        "step_bias": (0.0, 0.75, False),
        "plant_density": (0.0, 0.8, False),
        "tree_spacing": (2.0, 16.0, True),
        "tree_broad": (0.0, 120.0, True),
        "tree_spire": (0.0, 120.0, True),
        "tree_red": (0.0, 120.0, True),
        "tree_violet": (0.0, 120.0, True),
        "tree_gold": (0.0, 120.0, True),
        "tree_teal": (0.0, 120.0, True),
    }
    for key, (low, high, integral) in numeric_limits.items():
        values[key] = _number(payload.get(key), values[key], low, high, integral=integral)
    for key in ("show_water", "show_plants"):
        candidate = payload.get(key)
        if isinstance(candidate, bool):
            values[key] = candidate
    minimum = int(values["min_height"])
    values["max_height"] = max(minimum + 8, int(values["max_height"]))
    return values


def _safe_roam_exit() -> None:
    """Ask the sibling roaming controller to restore itself before rebuilding."""

    from . import roam

    roam.request_exit()


def _editable_collection(bpy: object, scene: object) -> object | None:
    collection = scene.get(_COLLECTION_KEY)
    if not _is_owned(collection) or scene.collection.children.get(collection.name) != collection:
        return None
    if collection.users > 2 and any(
        collection in other.collection.children_recursive for other in bpy.data.scenes if other != scene
    ):
        return None
    return collection


def _terrain_target(scene: object, collection: object | None) -> str | None:
    if collection is None:
        return None
    root = collection.get(_OBJECTS_KEY, {}).get("root")
    return f"{scene.session_uid}:{collection.session_uid}:{getattr(root, 'session_uid', 0)}"


def _discard_collection(bpy: object, collection: object) -> None:
    registry = _registry(collection)
    _set_registry(collection, {})
    _remove_registered(bpy, collection, registry)
    if not collection.objects and not collection.children and collection.users == 0:
        bpy.data.collections.remove(collection)


def _remember(collection: object, group: str, slot: str, data: object) -> None:
    if group not in collection:
        collection[group] = {}
    collection[group][slot] = data


def _register_object(collection: object, obj: object, slot: str) -> None:
    collection.objects.link(obj)
    _remember(collection, _OBJECTS_KEY, slot, obj)


def _registry(collection: object) -> dict[str, dict]:
    return {key: dict(collection[key]) for key in _REGISTRY_KEYS if key in collection}


def _set_registry(collection: object, registry: dict[str, dict]) -> None:
    for key in _REGISTRY_KEYS:
        if key in registry:
            collection[key] = registry[key]
        elif key in collection:
            del collection[key]


def _remove_registered(bpy: object, collection: object, registry: dict[str, dict]) -> None:
    for obj in registry.get(_OBJECTS_KEY, {}).values():
        if obj is not None:
            _remove_owned_object(bpy, collection, obj)
    # Release material references before images. Copies can still use either.
    for group, blocks in (
        (_MESHES_KEY, bpy.data.meshes),
        (_LIGHTS_KEY, bpy.data.lights),
        (_MATERIALS_KEY, bpy.data.materials),
        (_IMAGES_KEY, bpy.data.images),
        (_WORLD_KEY, bpy.data.worlds),
    ):
        for item in registry.get(group, {}).values():
            if item is not None and item.users == 0:
                blocks.remove(item)


def _replace_registered(previous: object, candidate: object) -> dict[str, dict]:
    # Keep the collection itself, its external users and anything the user added.
    original = _registry(previous)
    replacement = _registry(candidate)
    linked = []
    try:
        for obj in replacement[_OBJECTS_KEY].values():
            previous.objects.link(obj)
            linked.append(obj)
        _set_registry(previous, replacement)
    except Exception:
        _set_registry(previous, original)
        for obj in reversed(linked):
            previous.objects.unlink(obj)
        raise
    return original


def _remove_owned_object(bpy: object, collection: object, obj: object) -> None:
    if collection.objects.get(obj.name) != obj:
        return
    if len(obj.users_collection) > 1:
        collection.objects.unlink(obj)
        return
    # Copies may still be parented to a generated object. Keep their world transform.
    for child in obj.children:
        transform = child.matrix_world.copy()
        child.parent = None
        child.matrix_world = transform
    bpy.data.objects.remove(obj, do_unlink=True)


def _node_by_type(nodes: object, bl_idname: str) -> object | None:
    for node in nodes:
        if getattr(node, "bl_idname", None) == bl_idname:
            return node
    return None


def _socket_by_identifier(sockets: object, identifier: str) -> object | None:
    for socket in sockets:
        if getattr(socket, "identifier", None) == identifier:
            return socket
    return None


def enable_eevee(render: object, preview: PreviewSettings) -> None:
    candidates = {item.identifier for item in render.bl_rna.properties["engine"].enum_items}
    preview.set(render, "engine", "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in candidates else "BLENDER_EEVEE")


def _configure_scene(
    bpy: object,
    scene: object,
    collection: object,
    preview: PreviewSettings,
    viewport_changes: list[tuple[str, int, tuple[object, str, object, object] | None, object]],
) -> None:
    enable_eevee(scene.render, preview)
    preview.set(scene.render, "film_transparent", False)
    for window in bpy.context.window_manager.windows:
        if window.scene != scene:
            continue
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                for space in area.spaces:
                    if space.type == "VIEW_3D":
                        change = scene_preview.apply_viewport(space.shading, "type", "MATERIAL")
                        if change is not None:
                            viewport_changes.append(change)
    for light in scene.objects:
        if light.type == "LIGHT" and not _is_owned(light) and len(light.users_scene) == 1:
            preview.set(light, "hide_viewport", True)
            preview.set(light, "hide_render", True)

    world = bpy.data.worlds.new("Voxel World Sky")
    _remember(collection, _WORLD_KEY, "sky", world)
    _tag(world, "world")
    world.use_nodes = True
    background = _node_by_type(world.node_tree.nodes, "ShaderNodeBackground")
    if background is not None:
        color = _socket_by_identifier(background.inputs, "Color")
        strength = _socket_by_identifier(background.inputs, "Strength")
        if color is not None:
            color.default_value = (0.38, 0.58, 0.92, 1.0)
        if strength is not None:
            strength.default_value = 0.85
    preview.set(scene, "world", world)


def _image_for_texture(
    bpy: object, collection: object, key: str, texture: tuple[int, int, tuple[float, ...]]
) -> object:
    width, height, pixels = texture
    image = bpy.data.images.new(f"Voxel World {key}", width=width, height=height, alpha=True)
    _remember(collection, _IMAGES_KEY, key, image)
    image.pixels.foreach_set(pixels)
    image.pack()
    return image


def _material_for_texture(bpy: object, collection: object, key: str, image: object) -> object:
    material = bpy.data.materials.new(f"Voxel World {key}")
    _remember(collection, _MATERIALS_KEY, key, material)
    material.use_nodes = True
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    texture_node = nodes.new("ShaderNodeTexImage")
    texture_node.name = "Voxel World Texture"
    texture_node.image = image
    texture_node.interpolation = "Closest"
    texture_node.extension = "REPEAT"
    principled = _node_by_type(nodes, "ShaderNodeBsdfPrincipled")
    if principled is not None:
        base_color = _socket_by_identifier(principled.inputs, "Base Color")
        color_output = _socket_by_identifier(texture_node.outputs, "Color")
        if base_color is not None and color_output is not None:
            for link in tuple(base_color.links):
                links.remove(link)
            links.new(color_output, base_color)
        if key == "water":
            alpha = _socket_by_identifier(principled.inputs, "Alpha")
            roughness = _socket_by_identifier(principled.inputs, "Roughness")
            if alpha is not None:
                alpha.default_value = 0.62
            if roughness is not None:
                roughness.default_value = 0.22
            material.surface_render_method = "DITHERED"
    return material


def _new_root(bpy: object, collection: object) -> object:
    root = bpy.data.objects.new(_ROOT_NAME, None)
    root.empty_display_type = "CUBE"
    root.scale = (BLOCK_SCALE, BLOCK_SCALE, BLOCK_SCALE)
    _tag(root, "root")
    _register_object(collection, root, "root")
    return root


def _append_quad(
    vertices: list[tuple[float, float, float]],
    faces: list[tuple[int, int, int, int]],
    corners: tuple[
        tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]
    ],
) -> None:
    start = len(vertices)
    vertices.extend((x, z, y) for x, y, z in corners)
    faces.append((start, start + 1, start + 2, start + 3))


def _append_cube(
    vertices: list[tuple[float, float, float]],
    faces: list[tuple[int, int, int, int]],
    material_ids: list[int],
    x: float,
    y: float,
    z: float,
    side: int,
    top: int,
    bottom: int,
) -> None:
    _append_quad(vertices, faces, ((x, y, z), (x, y, z + 1), (x + 1, y, z + 1), (x + 1, y, z)))
    material_ids.append(bottom)
    _append_quad(vertices, faces, ((x, y + 1, z), (x + 1, y + 1, z), (x + 1, y + 1, z + 1), (x, y + 1, z + 1)))
    material_ids.append(top)
    _append_quad(vertices, faces, ((x + 1, y, z), (x + 1, y + 1, z), (x, y + 1, z), (x, y, z)))
    _append_quad(vertices, faces, ((x + 1, y, z + 1), (x + 1, y + 1, z + 1), (x + 1, y + 1, z), (x + 1, y, z)))
    _append_quad(vertices, faces, ((x, y, z + 1), (x, y + 1, z + 1), (x + 1, y + 1, z + 1), (x + 1, y, z + 1)))
    _append_quad(vertices, faces, ((x, y, z), (x, y + 1, z), (x, y + 1, z + 1), (x, y, z + 1)))
    material_ids.extend((side, side, side, side))


def _quad_uvs(coordinates: Sequence[Sequence[float]]) -> tuple[tuple[float, float], ...]:
    xs = tuple(float(coordinate[0]) for coordinate in coordinates)
    ys = tuple(float(coordinate[1]) for coordinate in coordinates)
    zs = tuple(float(coordinate[2]) for coordinate in coordinates)
    if max(zs) - min(zs) > 1e-6:
        horizontal = xs if max(xs) - min(xs) > max(ys) - min(ys) else ys
        origin_u, origin_v = min(horizontal), min(zs)
        return tuple((value - origin_u, z - origin_v) for value, z in zip(horizontal, zs))
    origin_u, origin_v = min(xs), min(ys)
    return tuple((x - origin_u, y - origin_v) for x, y in zip(xs, ys))


def _assign_quad_uvs(mesh: object) -> None:
    """Map one texture tile to each unit square, including merged cliff strips."""

    layer = mesh.uv_layers.new(name="Voxel World UV")
    for polygon in mesh.polygons:
        coordinates = [mesh.vertices[index].co for index in polygon.vertices]
        for offset, uv in enumerate(_quad_uvs(coordinates)):
            layer.data[polygon.loop_start + offset].uv = uv


def _world_int(world: dict[str, object], key: str) -> int:
    value = world[key]
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0


def _elevation(world: dict[str, object], x: int, z: int) -> int:
    size = _world_int(world, "size")
    if not 0 <= x < size or not 0 <= z < size:
        return -1
    elevations = world["elevations"]
    return int(elevations[z * size + x])


def _material_keys(kind: str) -> tuple[str, str]:
    if kind == "meadow":
        return "meadow_top", "meadow_side"
    if kind == "frost":
        return "frost", "frost_side"
    return kind, kind


def _side_key_at_depth(y: int, height: int, surface_side: str) -> str:
    depth = height - y
    if depth == 0:
        return surface_side
    if depth <= 3:
        return "silt" if surface_side == "silt" else "soil"
    if depth <= 10:
        return "stone"
    return "deep"


def _removed_terrain_by_column(
    world: dict[str, object],
    x0: int,
    x1: int,
    z0: int,
    z1: int,
    removed_cells: frozenset[tuple[int, int, int]] | set[tuple[int, int, int]],
) -> dict[tuple[int, int], frozenset[int]]:
    grouped: dict[tuple[int, int], set[int]] = {}
    for x, y, z in removed_cells:
        if x0 - 1 <= x <= x1 and z0 - 1 <= z <= z1 and 0 <= y <= _elevation(world, x, z):
            grouped.setdefault((x, z), set()).add(y)
    return {column: frozenset(ys) for column, ys in grouped.items()}


def _append_terrain_side(
    vertices: list[tuple[float, float, float]],
    faces: list[tuple[int, int, int, int]],
    material_ids: list[int],
    material_index: dict[str, int],
    corners: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ],
    ys: set[int],
    height: int,
    side_key: str,
) -> None:
    ordered = sorted(ys)
    for y in ordered:
        low, high = float(y), float(y + 1)
        band = tuple((vx, low if vy == 0.0 else high, vz) for vx, vy, vz in corners)
        _append_quad(vertices, faces, band)
        material_ids.append(material_index[_side_key_at_depth(y, height, side_key)])


def _tile_mesh(
    world: dict[str, object],
    tile_x: int,
    tile_z: int,
    materials: dict[str, object],
    removed_cells: frozenset[tuple[int, int, int]] | set[tuple[int, int, int]] = frozenset(),
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int, int]], list[int], list[object]]:
    size = _world_int(world, "size")
    x0, z0 = tile_x * _TILE_EDGE, tile_z * _TILE_EDGE
    x1, z1 = min(size, x0 + _TILE_EDGE), min(size, z0 + _TILE_EDGE)
    vertices: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int, int]] = []
    material_ids: list[int] = []
    material_order = tuple(materials)
    material_index = {key: index for index, key in enumerate(material_order)}
    kinds = world["surface_kinds"]
    center = size * 0.5
    removed_by_column = _removed_terrain_by_column(world, x0, x1, z0, z1, removed_cells)
    for z in range(z0, z1):
        for x in range(x0, x1):
            height = _elevation(world, x, z)
            kind = str(kinds[z * size + x])
            top_key, side_key = _material_keys(kind)
            px, pz = x - center, z - center
            removed = removed_by_column.get((x, z), frozenset())
            top_cells = ({height} if height not in removed else set()) | {
                removed_y - 1 for removed_y in removed if removed_y > 0 and removed_y - 1 not in removed
            }
            for y in sorted(top_cells):
                top = float(y + 1)
                _append_quad(
                    vertices, faces, ((px, top, pz), (px + 1, top, pz), (px + 1, top, pz + 1), (px, top, pz + 1))
                )
                exposed_top_key = top_key if y == height else _side_key_at_depth(y, height, side_key)
                material_ids.append(material_index[exposed_top_key])
            for removed_y in sorted(removed):
                ceiling = removed_y + 1
                if ceiling > height or ceiling in removed:
                    continue
                bottom = float(ceiling)
                _append_quad(
                    vertices,
                    faces,
                    ((px, bottom, pz), (px, bottom, pz + 1), (px + 1, bottom, pz + 1), (px + 1, bottom, pz)),
                )
                material_ids.append(material_index[_side_key_at_depth(ceiling, height, side_key)])
            for dx, dz, corners in (
                (-1, 0, ((px, 0.0, pz), (px, 1.0, pz), (px, 1.0, pz + 1), (px, 0.0, pz + 1))),
                (1, 0, ((px + 1, 0.0, pz + 1), (px + 1, 1.0, pz + 1), (px + 1, 1.0, pz), (px + 1, 0.0, pz))),
                (0, -1, ((px + 1, 0.0, pz), (px + 1, 1.0, pz), (px, 1.0, pz), (px, 0.0, pz))),
                (0, 1, ((px, 0.0, pz + 1), (px, 1.0, pz + 1), (px + 1, 1.0, pz + 1), (px + 1, 0.0, pz + 1))),
            ):
                neighbor_height = _elevation(world, x + dx, z + dz)
                visible = {y for y in range(max(0, neighbor_height + 1), height + 1) if y not in removed}
                visible.update(
                    y
                    for y in removed_by_column.get((x + dx, z + dz), frozenset())
                    if 0 <= y <= height and y not in removed
                )
                _append_terrain_side(vertices, faces, material_ids, material_index, corners, visible, height, side_key)
    flora = world["flora_cells"]
    for cell in flora:
        x, y, z, kind = cell
        if not (x0 <= x < x1 and z0 <= z < z1) or (x, y, z) in removed_cells:
            continue
        if y <= _elevation(world, x, z):
            continue
        px, pz = x - center, z - center
        if kind == "trunk":
            _append_cube(
                vertices,
                faces,
                material_ids,
                px,
                float(y),
                pz,
                material_index["stem_side"],
                material_index["stem_end"],
                material_index["stem_end"],
            )
        elif kind == "trunk_dark":
            _append_cube(
                vertices,
                faces,
                material_ids,
                px,
                float(y),
                pz,
                material_index["trunk_dark_side"],
                material_index["trunk_dark_end"],
                material_index["trunk_dark_end"],
            )
        else:
            material = material_index["stem_side" if kind == "branch" else str(kind)]
            _append_cube(vertices, faces, material_ids, px, float(y), pz, material, material, material)
    return vertices, faces, material_ids, [materials[key] for key in material_order]


def _replace_tile(
    bpy: object,
    collection: object,
    root: object,
    world: dict[str, object],
    materials: dict[str, object],
    tile_x: int,
    tile_z: int,
    removed_cells: frozenset[tuple[int, int, int]] | set[tuple[int, int, int]] = frozenset(),
) -> None:
    slot = f"tile_{tile_x}_{tile_z}"
    old = collection[_OBJECTS_KEY].get(slot)
    old_mesh = collection.get(_MESHES_KEY, {}).get(slot)
    vertices, faces, material_ids, material_order = _tile_mesh(world, tile_x, tile_z, materials, removed_cells)
    mesh = bpy.data.meshes.new(f"Voxel World Tile {tile_x}-{tile_z}")
    try:
        mesh.from_pydata(vertices, [], faces)
        _assign_quad_uvs(mesh)
        for material in material_order:
            mesh.materials.append(material)
        for polygon, material_id in zip(mesh.polygons, material_ids):
            polygon.material_index = material_id
        mesh.update()

        if old is not None and old.users_collection == (collection,):
            old.data = mesh
            if old.data != mesh:
                raise RuntimeError("Blender did not replace the terrain mesh")
        else:
            # A tile moved or linked elsewhere keeps its geometry outside this collection.
            obj = bpy.data.objects.new(f"Voxel World Tile {tile_x}-{tile_z}", mesh)
            _tag(obj, "terrain_tile")
            obj.parent = root
            _register_object(collection, obj, slot)
            if old is not None:
                _remove_owned_object(bpy, collection, old)
        _remember(collection, _MESHES_KEY, slot, mesh)
    finally:
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    if old_mesh is not None and old_mesh.users == 0:
        bpy.data.meshes.remove(old_mesh)


def _make_water(bpy: object, collection: object, root: object, world: dict[str, object], material: object) -> None:
    if not bool(world["show_water"]):
        return
    size = _world_int(world, "size")
    center = size * 0.5
    height = float(_world_int(world, "waterline")) + 1.015
    mesh = bpy.data.meshes.new("Voxel World Water Mesh")
    _remember(collection, _MESHES_KEY, "water", mesh)
    mesh.from_pydata(
        [(-center, -center, height), (center, -center, height), (center, center, height), (-center, center, height)],
        [],
        [(0, 1, 2, 3)],
    )
    _assign_quad_uvs(mesh)
    mesh.materials.append(material)
    obj = bpy.data.objects.new("Voxel World Water", mesh)
    _tag(obj, "water")
    obj.parent = root
    _register_object(collection, obj, "water")


def _make_sun(bpy: object, collection: object, root: object) -> None:
    light_data = bpy.data.lights.new("Voxel World Sun", "SUN")
    _remember(collection, _LIGHTS_KEY, "sun", light_data)
    light_data.energy = 2.6
    light_data.angle = 0.12
    light = bpy.data.objects.new("Voxel World Sun", light_data)
    _tag(light, "light")
    light.rotation_euler = (0.55, -0.35, 0.45)
    light.parent = root
    _register_object(collection, light, "light")


def _tile_tasks(world: dict[str, object]) -> list[tuple[int, int]]:
    count = (_world_int(world, "size") + _TILE_EDGE - 1) // _TILE_EDGE
    return [(x, z) for z in range(count) for x in range(count)]


def schedule_generate(payload: dict[str, object], notify: Callable[[str], None]) -> dict[str, object]:
    """Build off-scene and replace only the terrain the user confirmed."""

    global _generation_token, _building, _generation_notify
    bpy = _blender.load_bpy_module()
    if bpy is None:
        return {"status": "unavailable"}
    if _building:
        return {"status": "busy"}
    scene = bpy.context.scene
    previous = _editable_collection(bpy, scene)
    target = _terrain_target(scene, previous)
    if target is not None:
        if payload.get("replaceTarget") != target:
            return {"status": "confirmation_required", "target": target}
    elif "replaceTarget" in payload:
        return {"status": "target_changed"}

    world = worldgen.generate_world(_sanitize(payload))
    _safe_roam_exit()
    texture_tasks = list(textures.build_texture_set(_world_int(world, "seed")).items())
    tile_tasks = _tile_tasks(world)
    materials: dict[str, object] = {}
    collection = None
    root = None
    _generation_token += 1
    token = _generation_token
    _building = True
    _generation_notify = notify

    def build_next() -> float | None:
        global _building, _generation_notify, _partial_collection
        nonlocal collection, root
        if token != _generation_token:
            return None
        try:
            if bpy.context.scene != scene or _terrain_target(scene, _editable_collection(bpy, scene)) != target:
                cancel_generation("target_changed")
                return None
            if collection is None:
                collection = bpy.data.collections.new(_COLLECTION_NAME)
                _partial_collection = collection
                _tag(collection, "collection")
                root = _new_root(bpy, collection)
                return 0.01
            if texture_tasks:
                key, texture = texture_tasks.pop(0)
                image = _image_for_texture(bpy, collection, key, texture)
                materials[key] = _material_for_texture(bpy, collection, key, image)
                return 0.01
            if tile_tasks:
                tile_x, tile_z = tile_tasks.pop(0)
                _replace_tile(bpy, collection, root, world, materials, tile_x, tile_z)
                return 0.01
            _make_sun(bpy, collection, root)
            _make_water(bpy, collection, root, world, materials["water"])
            scene_uid = scene.session_uid
            preview = PreviewSettings()
            previous_scene_preview = scene_preview.prepare_scene(scene_uid)
            viewport_changes: list[tuple[str, int, tuple[object, str, object, object] | None, object]] = []
            try:
                _configure_scene(bpy, scene, collection, preview, viewport_changes)
                if previous is None:
                    scene.collection.children.link(collection)
                    scene[_COLLECTION_KEY] = collection
                else:
                    retired = _replace_registered(previous, collection)
            except Exception:
                if scene.collection.children.get(collection.name) == collection:
                    scene.collection.children.unlink(collection)
                scene_preview.rollback_viewports(viewport_changes)
                preview.restore()
                if previous_scene_preview is not None:
                    previous_scene_preview.resume()
                raise
            scene_preview.commit_scene(scene_uid, preview)
            _prune_stale_state(bpy)
            for old_target in [key for key, item in _terrains.items() if item.scene_uid == scene_uid]:
                _terrains.pop(old_target, None)
            committed_target = _terrain_target(scene, collection if previous is None else previous)
            if committed_target is not None:
                _terrains[committed_target] = _TerrainRecord(
                    scene_uid=scene_uid,
                    target=committed_target,
                    world=world,
                )
            _partial_collection = None
            _building = False
            _generation_notify = None
        except Exception:
            cancel_generation("failed")
            return None

        if previous is not None:
            try:
                bpy.data.collections.remove(collection)
                _remove_registered(bpy, previous, retired)
            except (ReferenceError, RuntimeError, TypeError):
                notify("cleanup_failed")
                return None
        notify("finished")
        return None

    try:
        bpy.app.timers.register(build_next, first_interval=0.0)
    except (AttributeError, RuntimeError, TypeError, ValueError):
        cancel_generation()
        return {"status": "timer_registration_failed"}
    return {"status": "scheduled", "size": world["size"], "flora_count": world["flora_count"]}


def _cell_coordinates(world: dict[str, object], cell: object) -> tuple[int, int, int] | None:
    try:
        raw_x, raw_y, raw_z = cell
    except (TypeError, ValueError):
        return None
    if any(isinstance(value, bool) or not isinstance(value, int | float) for value in (raw_x, raw_y, raw_z)):
        return None
    x, y, z = int(raw_x), int(raw_y), int(raw_z)
    size = _world_int(world, "size")
    if not 0 <= x < size or not 0 <= z < size:
        return None
    return x, y, z


def _rebuild_excavated_tiles(
    bpy: object,
    collection: object,
    record: _TerrainRecord,
    x: int,
    z: int,
) -> bool:
    root = collection[_OBJECTS_KEY]["root"]
    materials = dict(collection.get(_MATERIALS_KEY, {}))
    if not materials or any(material is None for material in materials.values()):
        return False
    tile_x, tile_z = x // _TILE_EDGE, z // _TILE_EDGE
    targets = {(tile_x, tile_z)}
    if x % _TILE_EDGE == 0:
        targets.add((tile_x - 1, tile_z))
    if x % _TILE_EDGE == _TILE_EDGE - 1:
        targets.add((tile_x + 1, tile_z))
    if z % _TILE_EDGE == 0:
        targets.add((tile_x, tile_z - 1))
    if z % _TILE_EDGE == _TILE_EDGE - 1:
        targets.add((tile_x, tile_z + 1))
    maximum = (_world_int(record.world, "size") - 1) // _TILE_EDGE
    for rebuild_x, rebuild_z in sorted(targets):
        if 0 <= rebuild_x <= maximum and 0 <= rebuild_z <= maximum:
            _replace_tile(bpy, collection, root, record.world, materials, rebuild_x, rebuild_z, record.removed_cells)
    return True


def apply_excavation(source_world: object, removed_cells: object, cell: object) -> bool:
    """Remove one selected terrain layer and replace only its impacted mesh tiles."""

    bpy = _blender.load_bpy_module()
    if bpy is None or not isinstance(source_world, dict):
        return False
    current = _current_terrain(bpy)
    if current is None:
        return False
    _scene, collection, record = current
    if source_world is not record.world:
        return False
    if not isinstance(removed_cells, set) or not all(
        isinstance(item, tuple)
        and len(item) == 3
        and all(isinstance(value, int) and not isinstance(value, bool) for value in item)
        for item in removed_cells
    ):
        return False
    coordinates = _cell_coordinates(source_world, cell)
    if coordinates is None:
        return False
    x, y, z = coordinates
    elevation = _elevation(source_world, x, z)
    flora = {(flora_x, flora_y, flora_z) for flora_x, flora_y, flora_z, _kind in source_world["flora_cells"]}
    if (y < 0 or y > elevation) and (x, y, z) not in flora:
        return False
    previous_removed = set(record.removed_cells)
    record.removed_cells = set(removed_cells)
    try:
        if _rebuild_excavated_tiles(bpy, collection, record, x, z):
            return True
    except (AttributeError, KeyError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    record.removed_cells = previous_removed
    try:
        _rebuild_excavated_tiles(bpy, collection, record, x, z)
    except (AttributeError, KeyError, ReferenceError, RuntimeError, TypeError, ValueError):
        pass
    return False
