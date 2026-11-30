# pyright: reportUnusedFunction=false
"""Unit tests for runtime/webui/resource/dispatch.py's Resource IO dispatch."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import cast

import pytest

from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect
from nexus_web.runtime.webui.protocol import WebUIResourceIORequest
from nexus_web.runtime.webui.protocol_base import WebUIErrorCode
from nexus_web.runtime.webui.resource.dispatch import dispatch_webui_resource_io
from nexus_web.runtime.webui.resource.io_wire import (
    WebUIResourceIOOutcome,
    discard_resource_io_wire_handler,
    register_resource_io_wire_handler,
    resource_io_error,
    resource_io_success,
)


@dataclass(slots=True)
class _RecordingHandler:
    outcome: WebUIResourceIOOutcome
    calls: list[str] = field(default_factory=list[str])

    def pick_files(self, *, session: WebSessionInfo, request: WebUIResourceIORequest) -> WebUIResourceIOOutcome:
        self.calls.append("pick_files")
        return self.outcome

    def import_directory(self, *, session: WebSessionInfo, request: WebUIResourceIORequest) -> WebUIResourceIOOutcome:
        self.calls.append("import_directory")
        return self.outcome

    def pick_save_target(self, *, session: WebSessionInfo, request: WebUIResourceIORequest) -> WebUIResourceIOOutcome:
        self.calls.append("pick_save_target")
        return self.outcome

    def pick_save_directory(
        self, *, session: WebSessionInfo, request: WebUIResourceIORequest
    ) -> WebUIResourceIOOutcome:
        self.calls.append("pick_save_directory")
        return self.outcome

    def commit_save_resource(
        self, *, session: WebSessionInfo, request: WebUIResourceIORequest
    ) -> WebUIResourceIOOutcome:
        self.calls.append("commit_save_resource")
        return self.outcome

    def commit_save_resources(
        self, *, session: WebSessionInfo, request: WebUIResourceIORequest
    ) -> WebUIResourceIOOutcome:
        self.calls.append("commit_save_resources")
        return self.outcome

    def cancel_operation(self, *, session: WebSessionInfo, request: WebUIResourceIORequest) -> WebUIResourceIOOutcome:
        self.calls.append("cancel_operation")
        return self.outcome

    def report_import(self, *, session: WebSessionInfo, request: WebUIResourceIORequest) -> WebUIResourceIOOutcome:
        self.calls.append("report_import")
        return self.outcome


@pytest.fixture(autouse=True)
# INTENTIONAL_KEEP: The cleanup fixture stays local to this handler owner.
def _clear_handler_registry() -> Iterator[None]:
    discard_resource_io_wire_handler()
    yield
    discard_resource_io_wire_handler()


def test_missing_handler_returns_unsupported_feature() -> None:
    session = _session()

    response = dispatch_webui_resource_io(session=session, request=_request(session, "resource.pickFiles")).response

    assert response.error is not None
    assert response.error["code"] == WebUIErrorCode.UNSUPPORTED_FEATURE.value


@pytest.mark.parametrize(
    ("method", "expected_call"),
    [
        ("resource.pickFiles", "pick_files"),
        ("resource.importDirectory", "import_directory"),
        ("resource.pickSaveTarget", "pick_save_target"),
        ("resource.pickSaveDirectory", "pick_save_directory"),
        ("resource.commitSaveResource", "commit_save_resource"),
        ("resource.commitSaveResources", "commit_save_resources"),
        ("resource.cancelOperation", "cancel_operation"),
        ("resource.reportImport", "report_import"),
    ],
)
def test_dispatch_routes_each_method_to_the_matching_handler_call(method: str, expected_call: str) -> None:
    handler = _RecordingHandler(outcome=resource_io_success({"ok": True}))
    register_resource_io_wire_handler(handler)
    session = _session()

    response = dispatch_webui_resource_io(session=session, request=_request(session, method)).response

    assert handler.calls == [expected_call]
    assert response.error is None
    assert response.result == {"ok": True}


def test_dispatch_translates_a_handler_error_outcome_into_an_error_response() -> None:
    handler = _RecordingHandler(outcome=resource_io_error(WebUIErrorCode.SOURCE_NOT_ALLOWED, "nope"))
    register_resource_io_wire_handler(handler)
    session = _session()

    response = dispatch_webui_resource_io(session=session, request=_request(session, "resource.pickFiles")).response

    assert response.error is not None
    assert response.error["code"] == WebUIErrorCode.SOURCE_NOT_ALLOWED.value
    assert response.error["message"] == "nope"


def test_stale_document_is_rejected_before_reaching_the_handler() -> None:
    handler = _RecordingHandler(outcome=resource_io_success({"ok": True}))
    register_resource_io_wire_handler(handler)
    session = _session()
    stale_request = _request(session, "resource.pickFiles", document_id="document-stale")

    response = dispatch_webui_resource_io(session=session, request=stale_request).response

    assert handler.calls == []
    assert response.error is not None
    assert response.error["code"] == WebUIErrorCode.SESSION_CLOSED.value


def _request(session: WebSessionInfo, method: str, *, document_id: str | None = None) -> WebUIResourceIORequest:
    return WebUIResourceIORequest(
        request_id="request-1",
        session_id=session.session_id,
        document_id=document_id or cast(str, session.document_id),
        method=method,
        operation_id="op_1" if method == "resource.cancelOperation" else None,
    )


def _session() -> WebSessionInfo:
    return WebSessionInfo(
        session_id="session.resource_io_dispatch",
        plugin_id="plugin.resource_io_dispatch",
        client_key="client.resource_io_dispatch",
        helper_key="helper.resource_io_dispatch",
        browser_state_key="runtime/default",
        surface_id="surface.resource_io_dispatch",
        source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        status=WebSessionStatus.RUNNING,
        slot=WebSlotInfo(slot_id=1, status=WebSlotStatus.RUNNING, message="running"),
        rect=WebWindowRect(x=0, y=0, width=16, height=16),
        css_viewport_size=WebViewportSize(width=16, height=16),
        pixel_size=WebBackingPixelSize(width=16, height=16),
        scale_factor=1.0,
        browser_id=1,
        document_id="document.resource_io_dispatch",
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
