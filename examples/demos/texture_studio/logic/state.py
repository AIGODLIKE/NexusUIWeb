"""Single mutable-state owner for Texture Studio."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ....i18n import web as _i18n

SOURCE_STATE_KEY = "plugin.texture_studio.source"
MESH_STATE_KEY = "plugin.texture_studio.mesh"
SAVE_ACTION_NAME = "plugin.texture_studio.save"
PUBLISH_MESH_ACTION_NAME = "plugin.texture_studio.mesh.publish"
DEFAULT_MAX_TRIANGLES = 500_000


class ResourceImageCallback(Protocol):
    def __call__(
        self,
        key: str,
        *,
        mime: str = "application/octet-stream",
        data: bytes | bytearray | memoryview | None = None,
        path: Path | str | None = None,
        image: object | None = None,
    ) -> dict[str, object]: ...


class ResourceMeshCallback(Protocol):
    def __call__(
        self,
        key: str,
        *,
        object: object | None = None,
        mesh: object | None = None,
        depsgraph: object | None = None,
        object_matrix: object | None = None,
        max_triangles: int = DEFAULT_MAX_TRIANGLES,
        window_key: str | None = None,
        ttl_seconds: float | None = None,
    ) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class SourceImageTarget:
    image: object
    source_node: object
    node_tree: object
    target_id: str
    source_node_id: str
    node_tree_id: str
    material_id: str
    name: str
    width: int
    height: int
    colorspace: str
    node_location: tuple[float, float]


@dataclass(frozen=True, slots=True)
class HDRResourceTarget:
    path: Path
    key: str
    name: str
    source: str


_resource_image: ResourceImageCallback | None = None
_resource_mesh: ResourceMeshCallback | None = None
_invalidate_state: object | None = None
_source_target: SourceImageTarget | None = None
_environment_hdr: HDRResourceTarget | None = None
_mesh_item: dict[str, object] = {
    "id": "texture-studio-mesh.empty",
    "status": "empty",
    "reason": "",
    "objectName": "",
    "objectType": "",
    "resourceRef": None,
    "byteLength": 0,
    "triangleCount": 0,
    "loopCount": 0,
    "vertexCount": 0,
    "uvLayerName": "",
    "revision": 0,
}
_mesh_revision = 0
_writeback_counts: dict[str, int] = {}
_last_context_summary: str | None = None


def message(key: str, **values: object) -> str:
    return _i18n.message("texture_studio", key, **values)


def bind_bridge_callbacks(
    invalidate: object | None,
    resource_image_callback: ResourceImageCallback | None,
    resource_mesh_callback: ResourceMeshCallback | None,
) -> None:
    global _invalidate_state, _resource_image, _resource_mesh  # noqa: PLW0603 - demo bridge wiring.
    _invalidate_state = invalidate
    _resource_image = resource_image_callback
    _resource_mesh = resource_mesh_callback


def set_context_metadata(summary: str, environment_hdr: HDRResourceTarget | None) -> None:
    global _environment_hdr, _last_context_summary  # noqa: PLW0603 - selected context state.
    _last_context_summary = summary
    _environment_hdr = environment_hdr


def set_source_target(target: SourceImageTarget | None) -> None:
    global _source_target, _writeback_counts  # noqa: PLW0603 - selected image state.
    _source_target = target
    _writeback_counts = {} if target is None else {target.target_id: 0}


def source_target() -> SourceImageTarget | None:
    return _source_target


def environment_hdr() -> HDRResourceTarget | None:
    return _environment_hdr


def last_context_summary() -> str | None:
    return _last_context_summary


def resource_image() -> ResourceImageCallback | None:
    return _resource_image


def resource_mesh() -> ResourceMeshCallback | None:
    return _resource_mesh


def invalidate_source_state() -> None:
    _invalidate(SOURCE_STATE_KEY)


def invalidate_mesh_state() -> None:
    _invalidate(MESH_STATE_KEY)


def _invalidate(key: str) -> None:
    invalidate = _invalidate_state
    if not callable(invalidate):
        return
    try:
        invalidate(key)
    except RuntimeError:
        return


def mesh_item() -> dict[str, object]:
    return dict(_mesh_item)


def set_mesh_item(item: dict[str, object]) -> dict[str, object]:
    global _mesh_item  # noqa: PLW0603 - latest preview state.
    _mesh_item = item
    invalidate_mesh_state()
    return dict(_mesh_item)


def reset_mesh_state() -> None:
    set_mesh_item(
        {
            "id": "texture-studio-mesh.empty",
            "status": "empty",
            "reason": "",
            "objectName": "",
            "objectType": "",
            "resourceRef": None,
            "byteLength": 0,
            "triangleCount": 0,
            "loopCount": 0,
            "vertexCount": 0,
            "uvLayerName": "",
            "revision": next_mesh_revision(),
        }
    )


def next_mesh_revision() -> int:
    global _mesh_revision  # noqa: PLW0603 - monotonic preview revision.
    _mesh_revision += 1
    return _mesh_revision


def writeback_count(target_id: str) -> int:
    return _writeback_counts.get(target_id, 0)


def record_writeback(target_id: str) -> None:
    _writeback_counts[target_id] = _writeback_counts.get(target_id, 0) + 1


__all__ = [
    "DEFAULT_MAX_TRIANGLES",
    "HDRResourceTarget",
    "MESH_STATE_KEY",
    "PUBLISH_MESH_ACTION_NAME",
    "ResourceImageCallback",
    "ResourceMeshCallback",
    "SAVE_ACTION_NAME",
    "SOURCE_STATE_KEY",
    "SourceImageTarget",
    "bind_bridge_callbacks",
    "environment_hdr",
    "invalidate_mesh_state",
    "invalidate_source_state",
    "last_context_summary",
    "mesh_item",
    "message",
    "next_mesh_revision",
    "record_writeback",
    "reset_mesh_state",
    "resource_image",
    "resource_mesh",
    "set_context_metadata",
    "set_mesh_item",
    "set_source_target",
    "source_target",
    "writeback_count",
]
