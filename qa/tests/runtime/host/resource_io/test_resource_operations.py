"""Unit tests for the unified Resource IO operation state machine."""

from __future__ import annotations

import pytest

from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect
from nexus_web.host.resource_io.operations import (
    OperationCleanupHandle,
    OperationStart,
    ResourceOperationBinding,
    ResourceOperationRegistry,
)
from qa.tests.runtime._resource_fixtures import _resource_operation_binding as _binding


def test_start_operation_records_identity_and_modal_ownership() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()

    start = registry.start_operation(binding=binding, kind="pick_files", modal=True)

    assert isinstance(start, OperationStart)
    assert start.operation_id is not None and start.operation_id.startswith("op_")
    assert registry.active_modal_operation() == start.operation_id
    snapshot = registry.describe_operation(start.operation_id)
    assert snapshot is not None
    assert snapshot.state == "awaiting_result"
    assert snapshot.backend_pending is True
    assert snapshot.modal_owned is True


def test_second_modal_operation_is_busy_across_documents() -> None:
    registry = ResourceOperationRegistry()
    first = registry.start_operation(binding=_binding(plugin_id="plugin.a"), kind="pick_files", modal=True)

    second = registry.start_operation(binding=_binding(plugin_id="plugin.b"), kind="pick_save_target", modal=True)

    assert second == OperationStart(operation_id=None, busy=True)
    assert registry.active_modal_operation() == first.operation_id


def test_abort_start_releases_modal_when_backend_never_opened() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(binding=binding, kind="pick_files", modal=True)
    assert start.operation_id is not None

    assert registry.abort_operation_start(operation_id=start.operation_id, binding=binding) is True
    assert registry.active_modal_operation() is None
    assert registry.describe_operation(start.operation_id) is None


def test_page_cancel_keeps_modal_tombstone_until_real_dialog_callback() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(binding=binding, kind="pick_files", modal=True)
    assert start.operation_id is not None

    assert registry.cancel_operation(operation_id=start.operation_id, binding=binding) is True

    snapshot = registry.describe_operation(start.operation_id)
    assert snapshot is not None
    assert snapshot.state == "client_cancelled"
    assert snapshot.backend_pending is True
    assert registry.active_modal_operation() == start.operation_id
    assert registry.start_operation(binding=_binding(document_id="other"), kind="pick_files", modal=True).busy is True
    assert registry.discard_session(session=_session()) == 0
    assert registry.discard_all() == 0

    assert (
        registry.record_backend_result(
            operation_id=start.operation_id,
            result={"status": "completed", "paths": ["/tmp/late.png"]},
        )
        is True
    )
    assert registry.active_modal_operation() is None
    assert registry.describe_operation(start.operation_id) is None


def test_session_stale_keeps_modal_tombstone_until_callback() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(binding=binding, kind="pick_files", modal=True)
    assert start.operation_id is not None

    assert registry.discard_session(session=_session()) == 1
    snapshot = registry.describe_operation(start.operation_id)
    assert snapshot is not None and snapshot.state == "stale"
    assert registry.active_modal_operation() == start.operation_id

    registry.record_backend_result(operation_id=start.operation_id, result={"status": "cancelled", "paths": []})
    assert registry.active_modal_operation() is None
    assert registry.describe_operation(start.operation_id) is None


def test_native_dialog_callback_releases_modal_before_page_delivery() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(binding=binding, kind="pick_files", modal=True)
    assert start.operation_id is not None

    assert (
        registry.record_backend_result(
            operation_id=start.operation_id,
            result={"status": "cancelled", "paths": []},
        )
        is True
    )

    snapshot = registry.describe_operation(start.operation_id)
    assert snapshot is not None
    assert snapshot.state == "delivery_pending"
    assert snapshot.raw_result_recorded is True
    assert snapshot.backend_pending is False
    assert registry.active_modal_operation() is None


def test_async_page_result_finishes_non_modal_backend_responsibility() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(
        binding=binding,
        kind="commit_save",
        modal=False,
        backend_pending=True,
    )
    assert start.operation_id is not None
    snapshot = registry.describe_operation(start.operation_id)
    assert snapshot is not None
    assert snapshot.backend_pending is True
    assert snapshot.modal_owned is False

    assert (
        registry.record_async_page_result(
            operation_id=start.operation_id,
            binding=binding,
            result={"ok": True},
        )
        is True
    )

    snapshot = registry.describe_operation(start.operation_id)
    assert snapshot is not None
    assert snapshot.backend_pending is False
    assert snapshot.state == "delivery_pending"
    assert snapshot.page_result_ready is True


def test_cancelled_async_operation_keeps_tombstone_until_task_finishes() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(
        binding=binding,
        kind="commit_save",
        modal=False,
        backend_pending=True,
    )
    assert start.operation_id is not None
    cleaned: list[str] = []
    assert registry.add_cleanup_handle(
        operation_id=start.operation_id,
        binding=binding,
        handle=OperationCleanupHandle(cleanup=lambda: cleaned.append("cleanup")),
    )

    assert registry.cancel_operation(operation_id=start.operation_id, binding=binding) is True
    snapshot = registry.describe_operation(start.operation_id)
    assert snapshot is not None
    assert snapshot.state == "client_cancelled"
    assert snapshot.backend_pending is True
    assert cleaned == ["cleanup"]

    assert (
        registry.record_async_page_result(
            operation_id=start.operation_id,
            binding=binding,
            result={"cancelled": True},
        )
        is True
    )
    assert registry.describe_operation(start.operation_id) is None
    assert cleaned == ["cleanup"]


def test_delivery_is_accepted_once_without_running_operation_cleanup() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(binding=binding, kind="commit_save", modal=False, backend_pending=True)
    assert start.operation_id is not None
    cleaned: list[str] = []
    registry.add_cleanup_handle(
        operation_id=start.operation_id,
        binding=binding,
        handle=OperationCleanupHandle(cleanup=lambda: cleaned.append("cleanup")),
    )
    registry.record_async_page_result(operation_id=start.operation_id, binding=binding, result={"ok": True})

    assert registry.mark_delivered(operation_id=start.operation_id, binding=binding) is True
    assert cleaned == []
    assert registry.describe_operation(start.operation_id) is None
    assert registry.mark_delivered(operation_id=start.operation_id, binding=binding) is False


def test_three_real_write_failures_terminalize_and_cleanup_once() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(binding=binding, kind="commit_save", modal=False, backend_pending=True)
    assert start.operation_id is not None
    cleaned: list[str] = []
    registry.add_cleanup_handle(
        operation_id=start.operation_id,
        binding=binding,
        handle=OperationCleanupHandle(cleanup=lambda: cleaned.append("cleanup")),
    )
    registry.record_async_page_result(operation_id=start.operation_id, binding=binding, result={"ok": False})

    assert registry.record_delivery_write_failure(operation_id=start.operation_id, binding=binding) is False
    assert registry.record_delivery_write_failure(operation_id=start.operation_id, binding=binding) is False
    assert registry.record_delivery_write_failure(operation_id=start.operation_id, binding=binding) is True

    assert cleaned == ["cleanup"]
    assert registry.describe_operation(start.operation_id) is None
    assert registry.record_delivery_write_failure(operation_id=start.operation_id, binding=binding) is False


def test_cancel_cleanup_failure_remains_retryable() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(binding=binding, kind="commit_save", modal=False)
    assert start.operation_id is not None
    attempts: list[str] = []

    def cleanup() -> None:
        attempts.append("cleanup")
        if len(attempts) == 1:
            raise OSError("cleanup temporarily unavailable")

    registry.add_cleanup_handle(
        operation_id=start.operation_id,
        binding=binding,
        handle=OperationCleanupHandle(cleanup=cleanup),
    )

    with pytest.raises(RuntimeError, match="operation cleanup failed"):
        registry.cancel_operation(operation_id=start.operation_id, binding=binding)

    failed = registry.describe_operation(start.operation_id)
    assert failed is not None
    assert failed.state == "client_cancelled"
    assert failed.cleanup_state == "failed"
    assert failed.cleanup_handle_count == 1
    assert registry.cancel_operation(operation_id=start.operation_id, binding=binding) is True
    assert attempts == ["cleanup", "cleanup"]
    assert registry.describe_operation(start.operation_id) is None


def test_delivery_failure_cleanup_can_retry_through_same_terminal_entry() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(binding=binding, kind="commit_save", modal=False, backend_pending=True)
    assert start.operation_id is not None
    attempts = 0

    def cleanup() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("cleanup failed once")

    registry.add_cleanup_handle(
        operation_id=start.operation_id,
        binding=binding,
        handle=OperationCleanupHandle(cleanup=cleanup),
    )
    registry.record_async_page_result(operation_id=start.operation_id, binding=binding, result={"ok": False})

    with pytest.raises(RuntimeError, match="cleanup failed once"):
        registry.mark_delivery_failed(operation_id=start.operation_id, binding=binding)

    assert registry.mark_delivery_failed(operation_id=start.operation_id, binding=binding) is True
    assert attempts == 2
    assert registry.describe_operation(start.operation_id) is None


def test_exhausted_write_cleanup_failure_remains_retryable() -> None:
    registry = ResourceOperationRegistry()
    binding = _binding()
    start = registry.start_operation(binding=binding, kind="commit_save", modal=False, backend_pending=True)
    assert start.operation_id is not None
    attempts = 0

    def cleanup() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("cleanup failed once")

    registry.add_cleanup_handle(
        operation_id=start.operation_id,
        binding=binding,
        handle=OperationCleanupHandle(cleanup=cleanup),
    )
    registry.record_async_page_result(operation_id=start.operation_id, binding=binding, result={"ok": False})

    assert registry.record_delivery_write_failure(operation_id=start.operation_id, binding=binding) is False
    assert registry.record_delivery_write_failure(operation_id=start.operation_id, binding=binding) is False
    with pytest.raises(RuntimeError, match="operation cleanup failed"):
        registry.record_delivery_write_failure(operation_id=start.operation_id, binding=binding)

    failed = registry.describe_operation(start.operation_id)
    assert failed is not None and failed.delivery_attempts == 3
    assert registry.record_delivery_write_failure(operation_id=start.operation_id, binding=binding) is True
    assert attempts == 2
    assert registry.describe_operation(start.operation_id) is None


def test_discard_all_continues_after_cleanup_failure_and_retries_residual() -> None:
    registry = ResourceOperationRegistry()
    first_binding = _binding(document_id="document.first")
    second_binding = _binding(document_id="document.second")
    first = registry.start_operation(binding=first_binding, kind="commit_save", modal=False)
    second = registry.start_operation(binding=second_binding, kind="commit_save", modal=False)
    assert first.operation_id is not None and second.operation_id is not None
    attempts: list[str] = []

    def first_cleanup() -> None:
        attempts.append("first")
        if attempts.count("first") == 1:
            raise RuntimeError("first cleanup failed")

    registry.add_cleanup_handle(
        operation_id=first.operation_id,
        binding=first_binding,
        handle=OperationCleanupHandle(cleanup=first_cleanup),
    )
    registry.add_cleanup_handle(
        operation_id=second.operation_id,
        binding=second_binding,
        handle=OperationCleanupHandle(cleanup=lambda: attempts.append("second")),
    )

    with pytest.raises(RuntimeError, match="first cleanup failed"):
        registry.discard_all()

    first_failed = registry.describe_operation(first.operation_id)
    assert first_failed is not None and first_failed.cleanup_state == "failed"
    assert registry.describe_operation(second.operation_id) is None
    assert attempts == ["first", "second"]
    assert registry.discard_all() == 0
    assert attempts == ["first", "second", "first"]
    assert registry.describe_operation(first.operation_id) is None


def test_cancel_checks_binding_and_unknown_ids_have_no_side_effect() -> None:
    registry = ResourceOperationRegistry()
    owner = _binding()
    intruder = _binding(session_id="session.intruder")
    start = registry.start_operation(binding=owner, kind="commit_save", modal=False)
    assert start.operation_id is not None

    assert registry.cancel_operation(operation_id=start.operation_id, binding=intruder) is False
    assert registry.describe_operation(start.operation_id) is not None
    assert registry.cancel_operation(operation_id="op_unknown", binding=owner) is False
    assert registry.cancel_operation(operation_id=start.operation_id, binding=owner) is True
    assert registry.describe_operation(start.operation_id) is None


def test_resource_operation_binding_from_session_requires_document() -> None:
    with pytest.raises(WebSessionError) as exc_info:
        ResourceOperationBinding.from_session(_session(document_id=None))

    assert exc_info.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST


def test_resource_operation_binding_from_session_copies_identity_fields() -> None:
    session = _session(document_id="document-42", window_key="popup", connection_epoch=3)

    assert ResourceOperationBinding.from_session(session) == ResourceOperationBinding(
        plugin_id=session.plugin_id,
        client_key=session.client_key,
        session_id=session.session_id,
        document_id="document-42",
        window_key="popup",
        connection_epoch=3,
    )


def _session(
    *,
    plugin_id: str = "plugin.resource_io",
    client_key: str = "client.resource_io",
    session_id: str = "session.resource_io",
    document_id: str | None = "document.resource_io",
    window_key: str | None = "main",
    connection_epoch: int = 1,
) -> WebSessionInfo:
    return WebSessionInfo(
        session_id=session_id,
        plugin_id=plugin_id,
        client_key=client_key,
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
        document_id=document_id,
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
        window_key=window_key,
        connection_epoch=connection_epoch,
    )
