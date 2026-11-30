"""State and action bridge owned by Texture Studio."""

from __future__ import annotations

from typing import cast

from ...shared._web_protocols import (
    DemoWebUIBridgeLike,
    DemoWebUIBridgeMeshResourceLike,
)
from . import logic

_ACTION_PLUGIN_CALL_PERMISSION = "nexus_web.action.plugin.call"
_RESOURCE_WRITE_PERMISSION = "nexus_web.resource.write"


def configure(bridge: DemoWebUIBridgeLike) -> None:
    mesh_resource = _mesh_resource_callback(bridge)
    bridge.state(
        logic.SOURCE_STATE_KEY,
        logic.snapshot_source_image,
        shape="item",
        fields={
            "id": {"type": "string"},
            "targetId": {"type": "string"},
            "name": {"type": "string"},
            "width": {"type": "integer"},
            "height": {"type": "integer"},
            "colorspace": {"type": "string"},
            "sourceNodeId": {"type": "string"},
            "nodeTreeId": {"type": "string"},
            "materialId": {"type": "string"},
            "status": {"type": "string"},
            "reason": {"type": "string"},
            "resourceRef": {"type": "object", "nullable": True},
            "byteLength": {"type": "number"},
            "hdrResourceRef": {"type": "object", "nullable": True},
            "hdrByteLength": {"type": "number"},
            "hdrName": {"type": "string"},
            "hdrSource": {"type": "string"},
        },
        default_fields=(
            "id",
            "targetId",
            "name",
            "width",
            "height",
            "colorspace",
            "sourceNodeId",
            "nodeTreeId",
            "materialId",
            "status",
            "reason",
            "resourceRef",
            "byteLength",
            "hdrResourceRef",
            "hdrByteLength",
            "hdrName",
            "hdrSource",
        ),
    )
    bridge.state(
        logic.MESH_STATE_KEY,
        logic.snapshot_mesh_state,
        shape="item",
        fields={
            "id": {"type": "string"},
            "status": {"type": "string"},
            "reason": {"type": "string"},
            "objectName": {"type": "string"},
            "objectType": {"type": "string"},
            "resourceRef": {"type": "object", "nullable": True},
            "byteLength": {"type": "number"},
            "triangleCount": {"type": "integer"},
            "loopCount": {"type": "integer"},
            "vertexCount": {"type": "integer"},
            "uvLayerName": {"type": "string"},
            "revision": {"type": "integer"},
        },
        default_fields=(
            "id",
            "status",
            "reason",
            "objectName",
            "objectType",
            "resourceRef",
            "byteLength",
            "triangleCount",
            "loopCount",
            "vertexCount",
            "uvLayerName",
            "revision",
        ),
    )
    bridge.action(
        logic.SAVE_ACTION_NAME,
        logic.handle_save_map,
        permissions=(_ACTION_PLUGIN_CALL_PERMISSION, _RESOURCE_WRITE_PERMISSION),
        state_guard_keys=(logic.SOURCE_STATE_KEY,),
    )
    bridge.action(
        logic.PUBLISH_MESH_ACTION_NAME,
        logic.handle_publish_mesh,
        invalidates=(logic.MESH_STATE_KEY,),
    )
    logic.bind_bridge_callbacks(bridge.state.invalidate, bridge.resource.image, mesh_resource)


def unbind() -> None:
    logic.bind_bridge_callbacks(None, None, None)


def _mesh_resource_callback(bridge: DemoWebUIBridgeLike) -> logic.ResourceMeshCallback | None:
    resource = bridge.resource
    if not callable(getattr(resource, "mesh", None)):
        return None
    return cast(logic.ResourceMeshCallback, cast(DemoWebUIBridgeMeshResourceLike, resource).mesh)


__all__ = ["configure", "unbind"]
