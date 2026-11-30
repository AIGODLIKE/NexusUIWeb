"""Internal facade for Texture Studio logic."""

from .mesh import handle_publish_mesh, snapshot_mesh_state
from .source import set_context_source, snapshot_source_image
from .state import (
    MESH_STATE_KEY,
    PUBLISH_MESH_ACTION_NAME,
    SAVE_ACTION_NAME,
    SOURCE_STATE_KEY,
    ResourceImageCallback,
    ResourceMeshCallback,
    bind_bridge_callbacks,
    invalidate_mesh_state,
    invalidate_source_state,
)
from .writeback import handle_save_map

__all__ = [
    "MESH_STATE_KEY",
    "PUBLISH_MESH_ACTION_NAME",
    "ResourceImageCallback",
    "ResourceMeshCallback",
    "SAVE_ACTION_NAME",
    "SOURCE_STATE_KEY",
    "bind_bridge_callbacks",
    "handle_publish_mesh",
    "handle_save_map",
    "invalidate_mesh_state",
    "invalidate_source_state",
    "set_context_source",
    "snapshot_mesh_state",
    "snapshot_source_image",
]
