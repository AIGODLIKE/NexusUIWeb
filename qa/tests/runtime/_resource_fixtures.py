"""Shared identity fixtures for Resource IO tests."""

from __future__ import annotations

from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect
from nexus_web.host.resource_io.operations import ResourceOperationBinding
from nexus_web.runtime.webui.resource.types import WebResourceBinding

__all__ = (
    "_resource_operation_binding",
    "_resource_session",
    "_web_resource_binding",
)


def _resource_operation_binding(
    *,
    plugin_id: str = "plugin.resource_io",
    client_key: str = "client.resource_io",
    session_id: str = "session.resource_io",
    document_id: str = "document.resource_io",
    window_key: str | None = "main",
    connection_epoch: int = 1,
) -> ResourceOperationBinding:
    return ResourceOperationBinding(
        plugin_id=plugin_id,
        client_key=client_key,
        session_id=session_id,
        document_id=document_id,
        window_key=window_key,
        connection_epoch=connection_epoch,
    )


def _web_resource_binding(
    *,
    plugin_id: str = "plugin.resource_io",
    client_key: str = "client.resource_io",
    window_key: str | None = "main",
    session_id: str = "session.resource_io",
    document_id: str = "document.resource_io",
    surface_id: str = "surface.resource_io",
    browser_state_key: str = "runtime/default",
    connection_epoch: int = 1,
) -> WebResourceBinding:
    return WebResourceBinding(
        plugin_id=plugin_id,
        client_key=client_key,
        window_key=window_key,
        session_id=session_id,
        document_id=document_id,
        surface_id=surface_id,
        browser_state_key=browser_state_key,
        connection_epoch=connection_epoch,
    )


def _resource_session(*, session_id: str) -> WebSessionInfo:
    return WebSessionInfo(
        session_id=session_id,
        plugin_id="plugin.resource_io",
        client_key="client.resource_io",
        helper_key="helper.resource_io",
        browser_state_key="runtime/default",
        surface_id="surface.resource_io",
        source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        status=WebSessionStatus.RUNNING,
        slot=WebSlotInfo(slot_id=1, status=WebSlotStatus.RUNNING, message="running"),
        rect=WebWindowRect(x=0, y=0, width=16, height=16),
        css_viewport_size=WebViewportSize(width=16, height=16),
        pixel_size=WebBackingPixelSize(width=16, height=16),
        scale_factor=1.0,
        browser_id=1,
        document_id="document.resource_io",
        current_url="file:///tmp/index.html",
        title=None,
        can_go_back=False,
        can_go_forward=False,
        loading=False,
        hidden=False,
        debug_name=None,
        created_at_monotonic=0.0,
        updated_at_monotonic=0.0,
        error_code=None,
        message="running",
        window_key="main",
        connection_epoch=1,
    )
