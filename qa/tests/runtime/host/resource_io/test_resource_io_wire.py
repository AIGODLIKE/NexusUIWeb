# pyright: reportUnusedFunction=false
"""Focused tests for the Resource IO host wire and completion queue."""

from __future__ import annotations

import base64
import shutil
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from nexus_web import web
from nexus_web.backend.resource_io import file_dialog as resource_file_dialog_module
from nexus_web.contracts.json import JSONValue
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.contracts.window import (
    WebBackingPixelSize,
    WebResourceIOSpec,
    WebResourceOverwritePolicy,
    WebViewportSize,
    WebWindowRect,
)
from nexus_web.host import get_web_window_registry, plan_web_window_session
from nexus_web.host.resource_io import export as export_module
from nexus_web.host.resource_io import import_ as import_module
from nexus_web.host.resource_io import publish as publish_module
from nexus_web.host.resource_io import receipts as receipts_module
from nexus_web.host.resource_io import save_batch as save_batch_module
from nexus_web.host.resource_io import wire as wire_module
from nexus_web.host.resource_io.errors import ResourceReceiptKind
from nexus_web.host.resource_io.export import SaveNameConflictPolicy
from nexus_web.host.resource_io.operations import ResourceOperationBinding, ResourceOperationRegistry
from nexus_web.host.resource_io.tickets import DestinationTicketRegistry
from nexus_web.host.resource_io.wire import (
    ResourceIOCompletionDrainResult,
    ResourceIOWireHandlerImpl,
    discard_resource_io_session_state,
    drain_resource_io_completions,
    record_operation_backend_result,
)
from nexus_web.runtime.webui.protocol import WebUIResourceIORequest
from nexus_web.runtime.webui.protocol_base import WebUIErrorCode
from nexus_web.runtime.webui.resource import ledger as ledger_module
from nexus_web.runtime.webui.resource.import_lease import ImportLeaseRegistry
from nexus_web.runtime.webui.resource.io_protocol import WebUIImportReceiptRecord, WebUISaveCommitItem
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger, binding_from_session
from nexus_web.runtime.webui.resource.types import WebResourceBinding

_PLUGIN_ID = "plugin.resource_io_wire"
_CLIENT_KEY = "client.resource_io_wire"
_WINDOW_KEY = "main"
_SESSION_ID = "session.resource_io_wire"
_DOCUMENT_ID = "document.resource_io_wire"
_MINIMAL_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@dataclass(slots=True)
class _WireFixture:
    operations: ResourceOperationRegistry
    tickets: DestinationTicketRegistry
    ledger: WebResourceLedger
    import_leases: ImportLeaseRegistry
    handler: ResourceIOWireHandlerImpl
    commit_timers: list[Callable[[], float | None]]


def test_pick_files_allowed_without_resource_io_declaration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    calls = _patch_backend_invoke(monkeypatch)

    outcome = fixture.handler.pick_files(session=_session(), request=_request("resource.pickFiles"))

    assert outcome.error_code is None
    assert isinstance(outcome.result, dict)
    operation_id = outcome.result["operationId"]
    assert isinstance(operation_id, str)
    assert calls == ["pick_files"]
    snapshot = fixture.operations.describe_operation(operation_id)
    assert snapshot is not None and snapshot.kind == "pick_files"


def test_pick_files_forwards_multiple_flag_to_dialog_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    seen: list[bool] = []

    def capture_pick_files(
        *,
        operation_id: str,
        on_complete: Callable[[tuple[str, ...] | None], None],
        filter_glob: str = "",
        initial_directory: str | None = None,
        multiple: bool = True,
    ) -> bool:
        del on_complete, filter_glob, initial_directory
        seen.append(multiple)
        record_operation_backend_result(operation_id=operation_id, result={"status": "cancelled", "paths": []})
        return True

    monkeypatch.setattr(resource_file_dialog_module, "invoke_pick_files", capture_pick_files)
    session = _session()
    fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    fixture.handler.pick_files(session=session, request=_request("resource.pickFiles", multiple=False))

    assert seen == [True, False]


def test_declared_sources_do_not_gate_pick_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=web.resource_io(imports=web.resource_imports(sources=("drop",))))
    _patch_backend_invoke(monkeypatch)

    outcome = fixture.handler.pick_files(session=_session(), request=_request("resource.pickFiles"))

    assert outcome.error_code is None


def test_second_modal_operation_reports_busy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()

    fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    second = fixture.handler.import_directory(session=session, request=_request("resource.importDirectory"))

    assert second.result == {"operationId": None, "busy": True, "code": "operation_busy"}


def test_modal_gate_reopens_on_dialog_callback_before_delivery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    first = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    operation_id = _operation_id(first.result)

    assert (
        record_operation_backend_result(
            operation_id=operation_id,
            result={"status": "cancelled", "paths": []},
        )
        is True
    )
    assert fixture.operations.active_modal_operation() is None

    second = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    assert isinstance(second.result, dict)
    assert second.result.get("busy") is not True


def test_page_cancel_keeps_dialog_busy_until_real_callback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    pick = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    operation_id = _operation_id(pick.result)

    cancelled = fixture.handler.cancel_operation(
        session=session,
        request=_request("resource.cancelOperation", operation_id=operation_id),
    )
    second = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))

    assert cancelled.result == {"cancelled": True}
    assert second.result == {"operationId": None, "busy": True, "code": "operation_busy"}
    snapshot = fixture.operations.describe_operation(operation_id)
    assert snapshot is not None and snapshot.state == "client_cancelled"
    record_operation_backend_result(operation_id=operation_id, result={"status": "cancelled", "paths": []})
    assert fixture.operations.describe_operation(operation_id) is None


def test_pick_backend_failure_aborts_operation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch, pick_files=False)

    outcome = fixture.handler.pick_files(session=_session(), request=_request("resource.pickFiles"))

    assert outcome.error_code is WebUIErrorCode.RESOURCE_NOT_AVAILABLE
    assert fixture.operations.active_modal_operation() is None


@pytest.mark.parametrize("saving", [False, True])
@pytest.mark.parametrize("error_type", [RuntimeError, OSError])
def test_dialog_backend_exception_releases_operation_before_reraising(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    saving: bool,
    error_type: type[Exception],
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    failure = error_type("dialog could not open")

    def fail_backend(**kwargs: object) -> bool:
        del kwargs
        raise failure

    backend_name = "invoke_save_file" if saving else "invoke_pick_files"
    monkeypatch.setattr(resource_file_dialog_module, backend_name, fail_backend)
    handler = fixture.handler.pick_save_target if saving else fixture.handler.pick_files
    request = _request("resource.pickSaveTarget" if saving else "resource.pickFiles")

    with pytest.raises(error_type) as caught:
        handler(session=_session(), request=request)

    assert caught.value is failure
    assert fixture.operations.active_modal_operation() is None
    assert fixture.operations.has_native_responsibilities() is False
    _patch_backend_invoke(monkeypatch)
    retry = handler(session=_session(), request=request)
    assert isinstance(retry.result, dict)
    assert isinstance(retry.result.get("operationId"), str)


def test_pick_save_directory_uses_directory_dialog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=web.resource_io(exports=web.resource_exports()))
    calls = _patch_backend_invoke(monkeypatch)

    outcome = fixture.handler.pick_save_directory(
        session=_session(),
        request=_request("resource.pickSaveDirectory"),
    )

    operation_id = _operation_id(outcome.result)
    assert calls == ["pick_directory"]
    snapshot = fixture.operations.describe_operation(operation_id)
    assert snapshot is not None and snapshot.kind == "pick_save_directory"


def test_dialog_completion_records_before_scheduling_wakeup(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    captured: dict[str, object] = {}

    def record_result(*, operation_id: str, result: JSONValue) -> bool:
        assert operation_id == "op-1"
        assert result == {"status": "completed", "paths": ["/tmp/a.png"]}
        order.append("record")
        return True

    def register_timer(callback: Callable[[], float | None], *, first_interval: float, persistent: bool) -> object:
        assert first_interval == 0.0
        assert persistent is False
        order.append("schedule")
        captured["callback"] = callback
        return object()

    monkeypatch.setattr(wire_module, "record_operation_backend_result", record_result)
    monkeypatch.setattr("nexus_web.backend.registry.register_timer", register_timer)
    monkeypatch.setattr("nexus_web.host.draw_loop.event_pump.pump_web_host_events", lambda: order.append("wake"))

    wire_module._dialog_completion("op-1")(("/tmp/a.png",))

    assert order == ["record", "schedule"]
    fire = captured["callback"]
    assert callable(fire)
    assert fire() is None
    assert order == ["record", "schedule", "wake"]


def test_cancelled_dialog_completion_does_not_schedule_when_result_is_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[tuple[str, JSONValue]] = []

    def record_result(*, operation_id: str, result: JSONValue) -> bool:
        recorded.append((operation_id, result))
        return False

    def unexpected_timer(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("stale dialog completion must not schedule a wakeup")

    monkeypatch.setattr(wire_module, "record_operation_backend_result", record_result)
    monkeypatch.setattr("nexus_web.backend.registry.register_timer", unexpected_timer)

    wire_module._dialog_completion("op-2")(None)

    assert recorded == [
        (
            "op-2",
            {
                "status": "cancelled",
                "code": "cancelled",
                "paths": [],
            },
        )
    ]


def test_dialog_timer_registration_failure_keeps_recorded_result(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[str] = []
    reports: list[str] = []

    def record_result(*, operation_id: str, result: JSONValue) -> bool:
        del result
        recorded.append(operation_id)
        return True

    def failing_register_timer(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("Blender app timers are unavailable")

    def record_report(category: str, exc: BaseException, message: str, *, throttle_key: str | None = None) -> None:
        assert category == "ResourceIO"
        assert throttle_key == "ResourceIO:dialog_schedule"
        del exc
        reports.append(message)

    monkeypatch.setattr(wire_module, "record_operation_backend_result", record_result)
    monkeypatch.setattr(wire_module, "ignore_exception", record_report)
    monkeypatch.setattr("nexus_web.backend.registry.register_timer", failing_register_timer)

    wire_module._dialog_completion("op-3")(("/tmp/a.png",))

    assert recorded == ["op-3"]
    assert reports == ["failed to schedule Resource IO dialog completion wakeup"]


def test_dialog_wakeup_failure_is_reported_without_requeue(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[Callable[[], float | None]] = []
    reports: list[str] = []

    def register_timer(callback: Callable[[], float | None], *, first_interval: float, persistent: bool) -> object:
        del first_interval, persistent
        captured.append(callback)
        return object()

    def failing_wakeup() -> None:
        raise RuntimeError("Host unavailable")

    def record_report(category: str, exc: BaseException, message: str, *, throttle_key: str | None = None) -> None:
        assert category == "ResourceIO"
        assert throttle_key == "ResourceIO:dialog_wakeup"
        del exc
        reports.append(message)

    def record_result(*, operation_id: str, result: JSONValue) -> bool:
        del operation_id, result
        return True

    monkeypatch.setattr(wire_module, "record_operation_backend_result", record_result)
    monkeypatch.setattr(wire_module, "ignore_exception", record_report)
    monkeypatch.setattr("nexus_web.backend.registry.register_timer", register_timer)
    monkeypatch.setattr("nexus_web.host.draw_loop.event_pump.pump_web_host_events", failing_wakeup)

    wire_module._dialog_completion("op-4")(("/tmp/a.png",))

    assert len(captured) == 1
    assert captured[0]() is None
    assert reports == ["failed to wake the Resource IO completion pump"]


def test_pick_files_transforms_once_and_transfers_import_lease_on_delivery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    pick = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    operation_id = _operation_id(pick.result)
    picked_file = tmp_path / "picked.png"
    picked_file.write_bytes(_MINIMAL_PNG_BYTES)

    drain, delivered = _record_and_drain(
        fixture,
        session=session,
        operation_id=operation_id,
        result={"status": "completed", "paths": [str(picked_file)]},
    )

    assert drain.delivered == 1
    result = delivered[0][2]
    assert isinstance(result, dict)
    assert result["source"] == "pick_files"
    files = result["files"]
    assert isinstance(files, list) and len(files) == 1
    item = files[0]
    assert isinstance(item, dict)
    item_id = item["itemId"]
    assert isinstance(item_id, str)
    assert fixture.import_leases.describe(item_id=item_id) is not None
    assert fixture.operations.describe_operation(operation_id) is None


@pytest.mark.parametrize("failed", [(0,), (1,), (2,), (0, 1, 2)])
def test_import_copy_errors_deliver_partial_results_without_republishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed: tuple[int, ...]
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    operation_id = _operation_id(
        fixture.handler.pick_files(session=session, request=_request("resource.pickFiles")).result
    )
    paths = [tmp_path / f"file-{index}.png" for index in range(3)]
    for path in paths:
        path.write_bytes(_MINIMAL_PNG_BYTES)
    copyfile = shutil.copyfile
    attempts: list[Path] = []

    def copy_or_fail(source: Path, destination: Path) -> Path:
        attempts.append(source)
        if paths.index(source) in failed:
            destination.write_bytes(b"incomplete")
            raise PermissionError(f"could not copy {source}")
        return copyfile(source, destination)

    monkeypatch.setattr(shutil, "copyfile", copy_or_fail)
    assert record_operation_backend_result(
        operation_id=operation_id, result={"status": "completed", "paths": [str(path) for path in paths]}
    )
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    assert _drain(session, writes=writes, gateway_status="would_block").delivered == 0
    assert _drain(session, writes=writes).delivered == 1
    assert _drain(session, writes=writes).delivered == 0
    assert attempts == paths
    assert len(writes) == 2 and writes[0] == writes[1]
    result = writes[1][2]
    assert isinstance(result, dict)
    files = result["files"]
    assert isinstance(files, list)
    assert [item["name"] for item in files if isinstance(item, dict)] == [
        path.name for index, path in enumerate(paths) if index not in failed
    ]
    assert result["rejected"] == [
        {"name": paths[index].name, "code": "unreadable", "message": "File could not be imported."} for index in failed
    ]
    assert len(list(fixture.ledger.data_dir.iterdir())) == len(paths) - len(failed)
    assert not list(fixture.ledger.tmp_dir.iterdir())
    assert all(path.read_bytes() == _MINIMAL_PNG_BYTES for path in paths)


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_import_lease_registration_failure_rolls_back_and_never_reprocesses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cleanup_fails: bool
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    operation_id = _operation_id(
        fixture.handler.pick_files(session=session, request=_request("resource.pickFiles")).result
    )
    paths = [tmp_path / "first.png", tmp_path / "second.png"]
    for path in paths:
        path.write_bytes(_MINIMAL_PNG_BYTES)
    register_lease = ImportLeaseRegistry.register_import_lease
    leased_item_ids: list[str] = []

    def fail_second_lease(
        registry: ImportLeaseRegistry,
        *,
        binding: WebResourceBinding,
        import_id: str,
        items: tuple[tuple[str, str], ...],
    ) -> None:
        leased_item_ids.append(items[0][0])
        if len(leased_item_ids) == 2:
            assert len(list(fixture.ledger.data_dir.iterdir())) == 1
            raise RuntimeError("lease registration failed")
        register_lease(registry, binding=binding, import_id=import_id, items=items)

    def fail_unlink(path: Path) -> None:
        raise PermissionError(f"could not clean up {path}")

    monkeypatch.setattr(ImportLeaseRegistry, "register_import_lease", fail_second_lease)
    assert record_operation_backend_result(
        operation_id=operation_id, result={"status": "completed", "paths": [str(path) for path in paths]}
    )
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    if cleanup_fails:
        with monkeypatch.context() as cleanup_patch:
            cleanup_patch.setattr(ledger_module, "unlink_if_present", fail_unlink)
            with pytest.raises(RuntimeError, match="operation cleanup failed"):
                _drain(session, writes=writes)
            failed = fixture.operations.describe_operation(operation_id)
            assert failed is not None and failed.state == "delivery_failed" and failed.cleanup_state == "failed"
            assert fixture.import_leases.describe(item_id=leased_item_ids[0]) is not None
            assert _drain(session, writes=writes).failures == ()
        assert fixture.operations.retry_cleanup(
            operation_id=operation_id, binding=ResourceOperationBinding.from_session(session)
        )
    else:
        result = _drain(session, writes=writes)
        assert len(result.failures) == 1 and not result.failures[0].helper_unhealthy
    assert _drain(session, writes=writes).failures == ()
    assert len(leased_item_ids) == 2 and writes == []
    assert fixture.operations.describe_operation(operation_id) is None
    assert all(fixture.import_leases.describe(item_id=item_id) is None for item_id in leased_item_ids)
    assert not list(fixture.ledger.data_dir.iterdir())
    assert not list(fixture.ledger.manifest_dir.iterdir())
    assert all(path.read_bytes() == _MINIMAL_PNG_BYTES for path in paths)


@pytest.mark.parametrize("invalidate", ["cancel", "stale"])
def test_undelivered_import_is_revoked_when_its_page_no_longer_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalidate: str
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    operation_id = _operation_id(
        fixture.handler.pick_files(session=session, request=_request("resource.pickFiles")).result
    )
    path = tmp_path / "picked.png"
    path.write_bytes(_MINIMAL_PNG_BYTES)
    assert record_operation_backend_result(
        operation_id=operation_id, result={"status": "completed", "paths": [str(path)]}
    )
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    assert _drain(session, writes=writes, gateway_status="would_block").delivered == 0
    assert len(list(fixture.ledger.data_dir.iterdir())) == 1
    if invalidate == "cancel":
        assert fixture.handler.cancel_operation(
            session=session, request=_request("resource.cancelOperation", operation_id=operation_id)
        ).result == {"cancelled": True}
    else:
        assert _drain(replace(session, document_id="new-document"), writes=writes).delivered == 0
    assert _drain(session, writes=writes).delivered == 0
    assert len(writes) == 1 and fixture.operations.describe_operation(operation_id) is None
    assert not list(fixture.ledger.data_dir.iterdir())
    assert not list(fixture.ledger.manifest_dir.iterdir())
    assert path.read_bytes() == _MINIMAL_PNG_BYTES


@pytest.mark.parametrize(
    ("name", "content", "accept", "mime", "kind", "rejection"),
    (
        ("renamed", _MINIMAL_PNG_BYTES, None, "application/octet-stream", "binary", None),
        ("renamed.bin", _MINIMAL_PNG_BYTES, None, "application/octet-stream", "binary", None),
        ("config.json", b'{"enabled": true}', ("application/json",), "application/json", "text", None),
        ("renamed.bin", _MINIMAL_PNG_BYTES, ("image/png",), None, None, "type_not_allowed"),
        ("invalid.png", b"not a PNG", ("image/png",), None, None, "invalid_file"),
    ),
)
def test_pick_files_respects_raw_bytes_and_declared_types(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    content: bytes,
    accept: tuple[str, ...] | None,
    mime: str | None,
    kind: str | None,
    rejection: str | None,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    resource_io = None if accept is None else web.resource_io(imports=web.resource_imports(accept=accept))
    _register_window(tmp_path, resource_io=resource_io)
    _patch_backend_invoke(monkeypatch)
    session = _session()
    pick = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    path = tmp_path / name
    path.write_bytes(content)

    drain, delivered = _record_and_drain(
        fixture,
        session=session,
        operation_id=_operation_id(pick.result),
        result={"status": "completed", "paths": [str(path)]},
    )

    assert drain.delivered == 1
    result = delivered[0][2]
    assert isinstance(result, dict)
    files = result["files"]
    rejected = result["rejected"]
    if rejection is not None:
        assert files == []
        assert isinstance(rejected, list) and len(rejected) == 1
        refusal = rejected[0]
        assert isinstance(refusal, dict) and refusal["code"] == rejection
        assert not tuple(fixture.ledger.data_dir.glob("*"))
        return

    assert rejected == []
    assert isinstance(files, list) and len(files) == 1
    item = files[0]
    assert isinstance(item, dict) and item["mime"] == mime
    ref = item["resourceRef"]
    assert isinstance(ref, dict) and ref["kind"] == kind and ref["mime"] == mime
    resource_id = ref["resourceId"]
    assert isinstance(resource_id, str)
    binding = binding_from_session(session)
    assert fixture.ledger.current_ref(binding=binding, resource_id=resource_id) is not None
    foreign_binding = replace(binding, plugin_id="plugin.other", client_key="client.other")
    assert fixture.ledger.current_ref(binding=foreign_binding, resource_id=resource_id) is None
    assert [file.read_bytes() for file in fixture.ledger.data_dir.iterdir()] == [content]


def test_import_directory_reports_root_permission_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    root = tmp_path / "denied"

    def denied_walk(
        top: str | Path,
        *,
        topdown: bool,
        onerror: Callable[[OSError], None] | None,
        followlinks: bool,
    ) -> Iterator[tuple[str, list[str], list[str]]]:
        assert topdown is True and followlinks is False and onerror is not None
        onerror(PermissionError(13, "Permission denied", str(top)))
        return iter(())

    monkeypatch.setattr(import_module.os, "walk", denied_walk)

    result = _complete_directory_import(fixture, root=root)

    assert result["files"] == []
    assert result["rejected"] == [
        {"name": "denied", "code": "unreadable", "message": "Directory could not be scanned."}
    ]


def test_import_directory_empty_directory_is_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    root = tmp_path / "empty"
    root.mkdir()

    result = _complete_directory_import(fixture, root=root)

    assert result["files"] == []
    assert result["rejected"] == []


def test_import_directory_non_recursive_does_not_descend(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    root = tmp_path / "shallow"
    nested = root / "nested"
    nested.mkdir(parents=True)
    (nested / "hidden.png").write_bytes(_MINIMAL_PNG_BYTES)

    result = _complete_directory_import(fixture, root=root)

    assert result["files"] == []
    assert result["rejected"] == []


def test_import_directory_preserves_files_and_reports_scan_interruption_and_vanished_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    resource_io = web.resource_io(
        imports=web.resource_imports(
            sources=("import_directory",),
            directory_recursive=True,
        )
    )
    _register_window(tmp_path, resource_io=resource_io)
    _patch_backend_invoke(monkeypatch)
    root = tmp_path / "partial"
    sibling = root / "sibling"
    sibling.mkdir(parents=True)
    (root / "good.png").write_bytes(_MINIMAL_PNG_BYTES)
    (sibling / "other.png").write_bytes(_MINIMAL_PNG_BYTES)

    def interrupted_walk(
        top: str | Path,
        *,
        topdown: bool,
        onerror: Callable[[OSError], None] | None,
        followlinks: bool,
    ) -> Iterator[tuple[str, list[str], list[str]]]:
        assert Path(top) == root
        assert topdown is True and followlinks is False and onerror is not None
        yield str(root), ["blocked", "sibling"], ["good.png", "vanished.png"]
        onerror(OSError(5, "I/O error", str(root / "blocked")))
        yield str(sibling), [], ["other.png"]

    monkeypatch.setattr(import_module.os, "walk", interrupted_walk)

    result = _complete_directory_import(fixture, root=root)

    files = result["files"]
    assert isinstance(files, list)
    assert [item["name"] for item in files if isinstance(item, dict)] == ["good.png", "other.png"]
    assert result["rejected"] == [
        {"name": "blocked", "code": "unreadable", "message": "Directory could not be scanned."},
        {"name": "vanished.png", "code": "unreadable", "message": "File is not readable."},
    ]


@pytest.mark.parametrize(("file_count", "expect_limit_rejection"), ((2, False), (3, True)))
def test_import_directory_reports_directory_scan_limit_without_off_by_one(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    file_count: int,
    expect_limit_rejection: bool,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    resource_io = web.resource_io(
        imports=web.resource_imports(
            sources=("import_directory",),
            max_files=8,
            max_directory_files=2,
        )
    )
    _register_window(tmp_path, resource_io=resource_io)
    _patch_backend_invoke(monkeypatch)
    root = tmp_path / "limited"
    root.mkdir()
    for index in range(file_count):
        (root / f"{index}.png").write_bytes(_MINIMAL_PNG_BYTES)

    result = _complete_directory_import(fixture, root=root)

    files = result["files"]
    assert isinstance(files, list) and len(files) == 2
    expected_rejected = (
        [{"name": "limited", "code": "too_many_files", "message": "Directory contains too many files."}]
        if expect_limit_rejection
        else []
    )
    assert result["rejected"] == expected_rejected


def test_dialog_cancel_is_delivered_as_normal_cancelled_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    pick = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    operation_id = _operation_id(pick.result)

    drain, delivered = _record_and_drain(
        fixture,
        session=session,
        operation_id=operation_id,
        result={"status": "cancelled", "paths": []},
    )

    assert drain.delivered == 1
    assert delivered[0][2] == {"cancelled": True}


@pytest.mark.parametrize("overwrite", ["confirm", "rename", "error"])
def test_pick_save_target_issues_opaque_destination_and_cancel_cleans_failed_delivery(
    overwrite: WebResourceOverwritePolicy,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=web.resource_io(exports=web.resource_exports(overwrite=overwrite)))
    _patch_backend_invoke(monkeypatch)
    session = _session()
    pick = fixture.handler.pick_save_target(session=session, request=_request("resource.pickSaveTarget"))
    operation_id = _operation_id(pick.result)
    target = tmp_path / "chosen.png"

    drain, writes = _record_and_drain(
        fixture,
        session=session,
        operation_id=operation_id,
        result={"status": "completed", "paths": [str(target)], "existingFile": True},
        gateway_status="write_failed",
    )
    result = writes[0][2]
    assert isinstance(result, dict)
    destination_ref = result["destinationRef"]
    assert isinstance(destination_ref, dict)
    assert destination_ref["kind"] == "file"
    assert destination_ref.get("existingFileName") == (target.name if overwrite == "confirm" else None)
    assert "realPath" not in destination_ref and str(target) not in destination_ref.values()
    destination_id = destination_ref["destinationId"]
    assert isinstance(destination_id, str)
    assert drain.write_failures == 1

    fixture.handler.cancel_operation(
        session=session,
        request=_request("resource.cancelOperation", operation_id=operation_id),
    )
    assert (
        fixture.tickets.resolve_destination(
            destination_id=destination_id,
            binding=ResourceOperationBinding.from_session(session),
        )
        is None
    )


@pytest.mark.parametrize("directory", [False, True])
@pytest.mark.parametrize("stage", ["delivered", "pending", "uncancelled", "queued", "claimed", "completed", "session"])
def test_save_selection_cancellation_respects_ticket_ownership(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, directory: bool, stage: str
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    _patch_backend_invoke(monkeypatch)
    session = _session()
    target = tmp_path / "chosen.png"
    pick = fixture.handler.pick_save_directory if directory else fixture.handler.pick_save_target
    outcome = pick(
        session=session,
        request=_request("resource.pickSaveDirectory" if directory else "resource.pickSaveTarget"),
    )
    selection_id = _operation_id(outcome.result)
    drain, writes = _record_and_drain(
        fixture,
        session=session,
        operation_id=selection_id,
        result={"status": "completed", "paths": [str(tmp_path if directory else target)]},
        gateway_status="write_failed" if stage == "pending" else "accepted",
    )
    assert drain.delivered == (0 if stage == "pending" else 1)
    if stage != "pending":
        assert fixture.operations.describe_operation(selection_id) is None
    result = writes[0][2]
    assert isinstance(result, dict)
    ref = result["destinationRef"]
    assert isinstance(ref, dict)
    destination_id = ref["destinationId"]
    assert isinstance(destination_id, str)
    resource_id = _publish_upload(fixture.ledger, session, data=b"SAVED", mime="image/png")
    request = _request(
        "resource.commitSaveResource",
        commit_items=(_commit_item(destination_id, resource_id, suggested_name="chosen.png"),),
    )
    commit = None
    if stage in {"queued", "claimed", "completed"}:
        commit = fixture.handler.commit_save_resource(session=session, request=request)
        if stage == "claimed":
            _run_one_commit_timer_tick(fixture)
        elif stage == "completed":
            _run_commit_timers(fixture)
    if stage == "session":
        discard_resource_io_session_state(session=session)
    elif stage != "uncancelled":
        for _ in range(2):
            cancelled = fixture.handler.cancel_operation(
                session=session, request=_request("resource.cancelOperation", operation_id=selection_id)
            )
            assert cancelled.result == {"cancelled": True}
    if stage not in {"queued", "claimed", "completed"}:
        commit = fixture.handler.commit_save_resource(session=session, request=request)
    assert commit is not None
    commit_id = _operation_id(commit.result)
    _run_commit_timers(fixture)
    completions: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    assert _drain(session, writes=completions).delivered == 1
    assert completions[0][1] == commit_id
    saved = completions[0][2]
    assert isinstance(saved, dict)
    if stage in {"uncancelled", "claimed", "completed"}:
        assert saved["ok"] is True
        assert target.read_bytes() == b"SAVED"
    else:
        assert saved["code"] == "destination_not_available"
        assert not target.exists()
    assert (
        fixture.tickets.resolve_destination(
            destination_id=destination_id, binding=ResourceOperationBinding.from_session(session)
        )
        is None
    )


@pytest.mark.parametrize(
    "field", ["plugin_id", "client_key", "session_id", "document_id", "window_key", "connection_epoch"]
)
def test_cancel_delivered_selection_matches_entire_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    _patch_backend_invoke(monkeypatch)
    session = _session()
    pick = fixture.handler.pick_save_target(session=session, request=_request("resource.pickSaveTarget"))
    operation_id = _operation_id(pick.result)
    target = tmp_path / "isolated.png"
    _, writes = _record_and_drain(
        fixture,
        session=session,
        operation_id=operation_id,
        result={"status": "completed", "paths": [str(target)]},
    )
    result = writes[0][2]
    assert isinstance(result, dict)
    ref = result["destinationRef"]
    assert isinstance(ref, dict)
    destination_id = ref["destinationId"]
    assert isinstance(destination_id, str)
    foreign = {
        "plugin_id": replace(session, plugin_id="foreign"),
        "client_key": replace(session, client_key="foreign"),
        "session_id": replace(session, session_id="foreign"),
        "document_id": replace(session, document_id="foreign"),
        "window_key": replace(session, window_key="foreign"),
        "connection_epoch": replace(session, connection_epoch=2),
    }[field]
    for caller, cancelled_id in ((foreign, operation_id), (session, "unknown")):
        cancelled = fixture.handler.cancel_operation(
            session=caller, request=_request("resource.cancelOperation", operation_id=cancelled_id)
        )
        assert cancelled.result == {"cancelled": True}
    resource_id = _publish_upload(fixture.ledger, session, data=b"ISOLATED", mime="image/png")
    assert _finish_save(fixture, (_commit_item(destination_id, resource_id),))[0]["ok"] is True
    assert target.read_bytes() == b"ISOLATED"


def test_stale_document_never_receives_completion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    pick = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    operation_id = _operation_id(pick.result)
    assert (
        record_operation_backend_result(
            operation_id=operation_id,
            result={"status": "cancelled", "paths": []},
        )
        is True
    )
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []

    drain = _drain(
        _session(document_id="document.after_reload"),
        writes=writes,
    )

    assert drain.delivered == 0
    assert writes == []
    assert fixture.operations.describe_operation(operation_id) is None


def test_drain_without_active_document_is_quiet_and_marks_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    pick = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    operation_id = _operation_id(pick.result)
    assert (
        record_operation_backend_result(operation_id=operation_id, result={"status": "cancelled", "paths": []}) is True
    )
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []

    drain = _drain(_session(document_id=None), writes=writes)

    assert drain.delivered == 0
    assert drain.failures == ()
    assert writes == []
    assert fixture.operations.describe_operation(operation_id) is None


def test_drain_without_active_document_and_nothing_pending_is_noop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_wire_registries(monkeypatch, tmp_path)
    drain = _drain(_session(document_id=None), writes=[])

    assert drain.delivered == 0
    assert drain.failures == ()


def test_invalid_dialog_result_releases_modal_and_fails_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    pick = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    operation_id = _operation_id(pick.result)

    drain, writes = _record_and_drain(
        fixture,
        session=session,
        operation_id=operation_id,
        result={"status": "invalid", "paths": []},
    )

    assert fixture.operations.active_modal_operation() is None
    assert len(drain.failures) == 1
    assert writes == []
    assert fixture.operations.describe_operation(operation_id) is None


def test_write_failure_retries_same_transformed_payload_three_times(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io())
    _patch_backend_invoke(monkeypatch)
    session = _session()
    pick = fixture.handler.pick_files(session=session, request=_request("resource.pickFiles"))
    operation_id = _operation_id(pick.result)
    picked_file = tmp_path / "retry.png"
    picked_file.write_bytes(_MINIMAL_PNG_BYTES)
    assert record_operation_backend_result(
        operation_id=operation_id,
        result={"status": "completed", "paths": [str(picked_file)]},
    )
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []

    first = _drain(session, writes=writes, gateway_status="write_failed")
    second = _drain(session, writes=writes, gateway_status="write_failed")
    third = _drain(session, writes=writes, gateway_status="write_failed")

    assert first.failures == () and second.failures == ()
    assert len(third.failures) == 1 and third.failures[0].helper_unhealthy is True
    assert len(writes) == 3
    assert writes[0][2] == writes[1][2] == writes[2][2]
    result = writes[0][2]
    assert isinstance(result, dict)
    files = result["files"]
    assert isinstance(files, list)
    item = files[0]
    assert isinstance(item, dict)
    item_id = item["itemId"]
    assert isinstance(item_id, str)
    assert fixture.import_leases.describe(item_id=item_id) is None


def test_commit_save_queues_completion_instead_of_emitting_in_request_stack(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    session = _session()
    target_path = tmp_path / "export.png"
    destination_id = fixture.tickets.issue_destination(
        binding=ResourceOperationBinding.from_session(session),
        kind="file",
        real_path=target_path,
        operation_id="pick.operation",
    )
    resource_id = _publish_upload(fixture.ledger, session, data=b"PNGDATA", mime="image/png")

    outcome = fixture.handler.commit_save_resource(
        session=session,
        request=_request("resource.commitSaveResource", commit_items=(_commit_item(destination_id, resource_id),)),
    )

    operation_id = _operation_id(outcome.result)
    assert not target_path.exists()
    snapshot = fixture.operations.describe_operation(operation_id)
    assert snapshot is not None
    assert snapshot.state == "awaiting_result"
    assert snapshot.backend_pending is True

    _run_commit_timers(fixture)

    assert target_path.read_bytes() == b"PNGDATA"
    snapshot = fixture.operations.describe_operation(operation_id)
    assert snapshot is not None
    assert snapshot.state == "delivery_pending"
    assert snapshot.backend_pending is False
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    drain = _drain(session, writes=writes)
    assert drain.delivered == 1
    assert writes[0][1] == operation_id
    result = writes[0][2]
    assert isinstance(result, dict)
    assert result["ok"] is True
    assert result["fileName"] == "export.png"
    assert result["byteLength"] == len(b"PNGDATA")


def test_commit_save_resources_plural_returns_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=web.resource_io(exports=web.resource_exports()))
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    destination = fixture.tickets.issue_destination(
        binding=binding,
        kind="directory",
        real_path=tmp_path,
        operation_id="pick.directory",
    )
    resource_a = _publish_upload(fixture.ledger, session, data=b"AAA", mime="image/png")
    resource_b = _publish_upload(fixture.ledger, session, data=b"BB", mime="image/png")

    outcome = fixture.handler.commit_save_resources(
        session=session,
        request=_request(
            "resource.commitSaveResources",
            commit_items=(
                _commit_item(destination, resource_a, suggested_name="a.png"),
                _commit_item(destination, resource_b, suggested_name="b.png"),
            ),
        ),
    )
    _run_commit_timers(fixture)
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    _drain(session, writes=writes)
    results = writes[0][2]

    assert outcome.error_code is None
    assert isinstance(results, list) and len(results) == 2
    byte_lengths = [
        byte_length
        for item in results
        if isinstance(item, dict) and isinstance((byte_length := item.get("byteLength")), int)
    ]
    assert sorted(byte_lengths) == [2, 3]
    assert (tmp_path / "a.png").read_bytes() == b"AAA"
    assert (tmp_path / "b.png").read_bytes() == b"BB"
    assert fixture.tickets.resolve_destination(destination_id=destination, binding=binding) is None


@pytest.mark.parametrize(
    ("accept", "max_file_bytes", "expected_code"),
    [
        (("text/plain",), 68, "type_not_allowed"),
        (("image/png",), 67, "file_too_large"),
        (("image/png",), 68, None),
    ],
)
def test_save_enforces_declared_type_and_file_limit_before_writing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    accept: tuple[str, ...],
    max_file_bytes: int,
    expected_code: str | None,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(
        tmp_path,
        resource_io=web.resource_io(
            exports=web.resource_exports(
                accept=accept,
                max_file_bytes=max_file_bytes,
                max_batch_bytes=68,
            )
        ),
    )
    session = _session()
    target = tmp_path / "chosen.png"
    target.write_bytes(b"ORIGINAL")
    destination = fixture.tickets.issue_destination(
        binding=ResourceOperationBinding.from_session(session),
        kind="file",
        real_path=target,
        operation_id="pick.policy",
    )
    uploaded = _publish_upload(fixture.ledger, session, data=_MINIMAL_PNG_BYTES, mime="image/png")

    result = _finish_save(fixture, (_commit_item(destination, uploaded, on_conflict="overwrite"),))[0]

    assert result["code"] == expected_code
    assert result["ok"] is (expected_code is None)
    assert target.read_bytes() == (_MINIMAL_PNG_BYTES if expected_code is None else b"ORIGINAL")
    assert not list(tmp_path.glob("*.partial"))
    assert not list(fixture.ledger.data_dir.iterdir())
    assert (
        fixture.tickets.resolve_destination(
            destination_id=destination, binding=ResourceOperationBinding.from_session(session)
        )
        is None
    )


@pytest.mark.parametrize("imports_only", [False, True])
def test_save_without_export_declaration_preserves_unrestricted_types(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    imports_only: bool,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=_import_capable_resource_io() if imports_only else None)
    session = _session()
    target = tmp_path / "custom.dat"
    destination = fixture.tickets.issue_destination(
        binding=ResourceOperationBinding.from_session(session),
        kind="file",
        real_path=target,
        operation_id="pick.custom",
    )
    uploaded = _publish_upload(fixture.ledger, session, data=b"CUSTOM", mime="application/x-custom")

    assert _finish_save(fixture, (_commit_item(destination, uploaded),))[0]["ok"] is True
    assert target.read_bytes() == b"CUSTOM"


@pytest.mark.parametrize(
    ("mime", "allowed"),
    [
        ("text/plain", True),
        ("Text/Plain", True),
        ("text/plain;charset=utf-8", True),
        ("Text/Plain ; charset=UTF-8", True),
        ("text/html;charset=utf-8", False),
    ],
)
def test_save_type_policy_matches_mime_essence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mime: str, allowed: bool
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=web.resource_io(exports=web.resource_exports(accept=("text/plain",))))
    session = _session()
    target = tmp_path / "text.txt"
    destination = fixture.tickets.issue_destination(
        binding=ResourceOperationBinding.from_session(session), kind="file", real_path=target, operation_id="pick.text"
    )
    uploaded = _publish_upload(fixture.ledger, session, data=b"plain text", mime=mime)

    result = _finish_save(fixture, (_commit_item(destination, uploaded),))[0]

    assert result["ok"] is allowed
    assert result["code"] == (None if allowed else "type_not_allowed")
    assert target.exists() is allowed
    if allowed:
        assert target.read_bytes() == b"plain text"
    assert not list(fixture.ledger.data_dir.iterdir())


def test_save_policy_lookup_failure_does_not_acquire_backend_responsibility(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    target = tmp_path / "unchanged.png"
    destination = fixture.tickets.issue_destination(
        binding=binding, kind="file", real_path=target, operation_id="pick.lookup"
    )
    uploaded = _publish_upload(fixture.ledger, session, data=_MINIMAL_PNG_BYTES, mime="image/png")

    def fail_window_registry() -> None:
        raise RuntimeError("Nexus Web host window registry slot is invalid.")

    monkeypatch.setattr(wire_module, "get_web_window_registry", fail_window_registry)
    with pytest.raises(RuntimeError, match="window registry slot is invalid"):
        fixture.handler.commit_save_resource(
            session=session,
            request=_request("resource.commitSaveResource", commit_items=(_commit_item(destination, uploaded),)),
        )

    assert not fixture.operations.has_owner_responsibilities()
    assert fixture.commit_timers == []
    assert not target.exists()
    assert fixture.tickets.resolve_destination(destination_id=destination, binding=binding) is not None
    assert len(list(fixture.ledger.data_dir.iterdir())) == 1


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        (None, ("confirm", "overwrite", "rename", "error")),
        ("confirm", ("confirm", "overwrite", "rename", "error")),
        ("overwrite", ("confirm", "overwrite", "rename", "error")),
        ("rename", ("rename", "rename", "rename", "error")),
        ("error", ("error", "error", "error", "error")),
    ],
)
@pytest.mark.parametrize("requested", ["confirm", "overwrite", "rename", "error"])
def test_save_conflict_policy_preserves_window_limits_and_page_refusal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    declared: SaveNameConflictPolicy | None,
    expected: tuple[SaveNameConflictPolicy, ...],
    requested: SaveNameConflictPolicy,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(
        tmp_path,
        resource_io=None if declared is None else web.resource_io(exports=web.resource_exports(overwrite=declared)),
    )
    session = _session()
    target = tmp_path / "chosen.png"
    target.write_bytes(b"ORIGINAL")
    destination = fixture.tickets.issue_destination(
        binding=ResourceOperationBinding.from_session(session),
        kind="file",
        real_path=target,
        operation_id="pick.conflict",
    )
    uploaded = _publish_upload(fixture.ledger, session, data=_MINIMAL_PNG_BYTES, mime="image/png")

    result = _finish_save(fixture, (_commit_item(destination, uploaded, on_conflict=requested),))[0]

    policy = expected[("confirm", "overwrite", "rename", "error").index(requested)]
    assert result["ok"] is (policy in {"overwrite", "rename"})
    assert result["code"] == ("name_conflict" if policy in {"confirm", "error"} else None)
    assert target.read_bytes() == (_MINIMAL_PNG_BYTES if policy == "overwrite" else b"ORIGINAL")
    renamed = tmp_path / "chosen (1).png"
    assert renamed.exists() is (policy == "rename")
    if policy == "rename":
        assert renamed.read_bytes() == _MINIMAL_PNG_BYTES
        assert result["fileName"] == renamed.name
    assert not list(fixture.ledger.data_dir.iterdir())


@pytest.mark.parametrize("separate_destinations", [False, True])
def test_save_batch_budget_spans_items_and_destinations_and_keeps_partial_results(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    separate_destinations: bool,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(
        tmp_path, resource_io=web.resource_io(exports=web.resource_exports(max_file_bytes=100, max_batch_bytes=100))
    )
    monkeypatch.setattr(save_batch_module, "SAVE_COPY_CHUNK_BYTES", 19)
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    directory = (
        None
        if separate_destinations
        else fixture.tickets.issue_destination(
            binding=binding, kind="directory", real_path=tmp_path, operation_id="pick.batch"
        )
    )
    items: list[WebUISaveCommitItem] = []
    payloads = (_MINIMAL_PNG_BYTES, _MINIMAL_PNG_BYTES, b"x" * 32, b"x")
    for index, data in enumerate(payloads):
        destination = (
            fixture.tickets.issue_destination(
                binding=binding,
                kind="file",
                real_path=tmp_path / f"out-{index}.dat",
                operation_id=f"pick.{index}",
            )
            if separate_destinations
            else directory
        )
        assert destination is not None
        uploaded = _publish_upload(fixture.ledger, session, data=data, mime="image/png" if index < 2 else "text/plain")
        items.append(_commit_item(destination, uploaded, suggested_name=f"out-{index}.dat"))

    results = _finish_save(fixture, tuple(items))

    assert [result["code"] for result in results] == [None, "batch_too_large", None, "batch_too_large"]
    assert [result["ok"] for result in results] == [True, False, True, False]
    for index, data in enumerate(payloads):
        target = tmp_path / f"out-{index}.dat"
        assert target.exists() is (index in {0, 2})
        if target.exists():
            assert target.read_bytes() == data
    assert not list(fixture.ledger.data_dir.iterdir())
    assert not list(tmp_path.glob("*.partial"))
    assert all(
        fixture.tickets.resolve_destination(destination_id=item.destination_id, binding=binding) is None
        for item in items
    )


@pytest.mark.parametrize("failure", ["type", "size", "conflict", "write"])
def test_failed_save_does_not_spend_batch_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(
        tmp_path, resource_io=web.resource_io(exports=web.resource_exports(max_file_bytes=68, max_batch_bytes=68))
    )
    session = _session()
    destination = fixture.tickets.issue_destination(
        binding=ResourceOperationBinding.from_session(session),
        kind="directory",
        real_path=tmp_path,
        operation_id="pick.fail",
    )
    first = tmp_path / "first.png"
    if failure == "conflict":
        first.write_bytes(b"ORIGINAL")
    if failure == "write":
        original_write = export_module.IncrementalSaveCommit._write_chunk

        def fail_first_write(commit: export_module.IncrementalSaveCommit, chunk: bytes) -> None:
            if commit.plan.file_name == first.name:
                raise OSError("Test write failure")
            original_write(commit, chunk)

        monkeypatch.setattr(export_module.IncrementalSaveCommit, "_write_chunk", fail_first_write)
    rejected = _publish_upload(
        fixture.ledger,
        session,
        data=b"x" * 69 if failure == "size" else _MINIMAL_PNG_BYTES,
        mime="application/x-custom" if failure == "type" else "image/png",
    )
    accepted = _publish_upload(fixture.ledger, session, data=_MINIMAL_PNG_BYTES, mime="image/png")

    results = _finish_save(
        fixture,
        (
            _commit_item(destination, rejected, suggested_name=first.name),
            _commit_item(destination, accepted, suggested_name="second.png"),
        ),
    )

    assert [result["ok"] for result in results] == [False, True]
    assert (
        results[0]["code"]
        == {"type": "type_not_allowed", "size": "file_too_large", "conflict": "name_conflict", "write": "write_failed"}[
            failure
        ]
    )
    assert (tmp_path / "second.png").read_bytes() == _MINIMAL_PNG_BYTES
    assert first.exists() is (failure == "conflict")
    if failure == "conflict":
        assert first.read_bytes() == b"ORIGINAL"
    assert not list(fixture.ledger.data_dir.iterdir())
    assert not list(tmp_path.glob("*.partial"))


@pytest.mark.parametrize("late_conflict", [False, True])
def test_confirm_retry_uses_fresh_tickets_and_an_independent_batch_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    late_conflict: bool,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(
        tmp_path, resource_io=web.resource_io(exports=web.resource_exports(max_file_bytes=68, max_batch_bytes=68))
    )
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    target = tmp_path / "chosen.png"
    if late_conflict:
        original_write = export_module.IncrementalSaveCommit._write_chunk

        def occupy_during_copy(commit: export_module.IncrementalSaveCommit, chunk: bytes) -> None:
            original_write(commit, chunk)
            if not target.exists():
                target.write_bytes(b"ORIGINAL")

        monkeypatch.setattr(export_module.IncrementalSaveCommit, "_write_chunk", occupy_during_copy)
    else:
        target.write_bytes(b"ORIGINAL")
    for requested in ("confirm", "overwrite", "overwrite"):
        destination = fixture.tickets.issue_destination(
            binding=binding, kind="file", real_path=target, operation_id="pick.retry"
        )
        uploaded = _publish_upload(fixture.ledger, session, data=_MINIMAL_PNG_BYTES, mime="image/png")
        result = _finish_save(fixture, (_commit_item(destination, uploaded, on_conflict=requested),))[0]
        assert result["ok"] is (requested == "overwrite")
        assert target.read_bytes() == (_MINIMAL_PNG_BYTES if requested == "overwrite" else b"ORIGINAL")
        assert fixture.tickets.resolve_destination(destination_id=destination, binding=binding) is None
        assert not list(fixture.ledger.data_dir.iterdir())


def test_commit_save_resources_consumes_file_destination_on_first_item(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    target_path = tmp_path / "single-target.png"
    destination_id = fixture.tickets.issue_destination(
        binding=binding,
        kind="file",
        real_path=target_path,
        operation_id="pick.single-target",
    )
    first_resource = _publish_upload(fixture.ledger, session, data=b"FIRST", mime="image/png")
    second_resource = _publish_upload(fixture.ledger, session, data=b"SECOND", mime="image/png")

    outcome = fixture.handler.commit_save_resources(
        session=session,
        request=_request(
            "resource.commitSaveResources",
            commit_items=(
                _commit_item(destination_id, first_resource, on_conflict="overwrite"),
                _commit_item(destination_id, second_resource, on_conflict="overwrite"),
            ),
        ),
    )
    _run_commit_timers(fixture)
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    assert _drain(session, writes=writes).delivered == 1
    results = writes[0][2]

    assert outcome.error_code is None
    assert target_path.read_bytes() == b"FIRST"
    assert isinstance(results, list)
    assert results == [
        {
            "ok": True,
            "code": None,
            "fileName": "single-target.png",
            "byteLength": 5,
            "message": "saved",
        },
        {
            "ok": False,
            "code": "destination_not_available",
            "fileName": None,
            "byteLength": None,
            "message": "Save destination is not available.",
        },
    ]


@pytest.mark.parametrize("policy_rejection", [False, True])
def test_commit_save_rejection_cleanup_error_still_releases_backend_responsibility(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy_rejection: bool,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(
        tmp_path,
        resource_io=web.resource_io(exports=web.resource_exports(accept=("text/plain",))) if policy_rejection else None,
    )
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    target_path = tmp_path / "conflict.png"
    target_path.write_bytes(b"EXISTING")
    destination_id = fixture.tickets.issue_destination(
        binding=binding,
        kind="file",
        real_path=target_path,
        operation_id="pick.conflict-cleanup",
    )
    resource_id = _publish_upload(fixture.ledger, session, data=b"NEW", mime="image/png")
    reports: list[str] = []

    def fail_unlink(path: Path) -> None:
        raise OSError(f"cannot remove {path}")

    def record_report(category: str, exc: BaseException, message: str, *, throttle_key: str | None = None) -> None:
        assert category == "ResourceIO"
        assert str(tmp_path) in str(exc)
        assert throttle_key == "ResourceIO:save_commit_prepare"
        reports.append(message)

    monkeypatch.setattr(export_module, "unlink_if_present", fail_unlink)
    monkeypatch.setattr(save_batch_module, "report_exception", record_report)
    outcome = fixture.handler.commit_save_resource(
        session=session,
        request=_request("resource.commitSaveResource", commit_items=(_commit_item(destination_id, resource_id),)),
    )
    operation_id = _operation_id(outcome.result)

    _run_commit_timers(fixture)

    snapshot = fixture.operations.describe_operation(operation_id)
    assert snapshot is not None
    assert snapshot.state == "delivery_pending"
    assert snapshot.backend_pending is False
    assert fixture.operations.has_owner_responsibilities() is False
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    assert _drain(session, writes=writes).delivered == 1
    result = writes[0][2]
    assert isinstance(result, dict)
    assert result["ok"] is False
    assert result["code"] == "write_failed"
    message = result["message"]
    assert isinstance(message, str)
    assert message == "Save operation failed."
    assert str(tmp_path) not in message
    assert reports == ["failed to prepare save commit"]
    assert target_path.read_bytes() == b"EXISTING"


def test_unexpected_save_timer_error_aborts_batch_and_releases_backend_responsibility(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    destination_id = fixture.tickets.issue_destination(
        binding=binding,
        kind="file",
        real_path=tmp_path / "unexpected.png",
        operation_id="pick.unexpected",
    )
    resource_id = _publish_upload(fixture.ledger, session, data=b"DATA", mime="image/png")
    reports: list[str] = []

    def fail_reservation() -> DestinationTicketRegistry:
        raise OSError("destination registry failed")

    def record_report(category: str, exc: BaseException, message: str, *, throttle_key: str | None = None) -> None:
        assert category == "ResourceIO"
        assert isinstance(exc, OSError)
        assert throttle_key in {"ResourceIO:save_batch_timer", "ResourceIO:save_batch_completion"}
        reports.append(message)

    monkeypatch.setattr(save_batch_module, "report_exception", record_report)
    outcome = fixture.handler.commit_save_resource(
        session=session,
        request=_request("resource.commitSaveResource", commit_items=(_commit_item(destination_id, resource_id),)),
    )
    operation_id = _operation_id(outcome.result)

    with monkeypatch.context() as unavailable:
        unavailable.setattr(save_batch_module, "get_destination_ticket_registry", fail_reservation)
        _run_one_commit_timer_tick(fixture)
        assert fixture.operations.has_native_responsibilities()
        assert not fixture.operations.pending_deliveries(session=session)
    _run_commit_timers(fixture)

    snapshot = fixture.operations.describe_operation(operation_id)
    assert snapshot is not None
    assert snapshot.state == "delivery_pending"
    assert snapshot.backend_pending is False
    assert fixture.operations.has_owner_responsibilities() is False
    assert reports == ["save batch timer failed", "failed to finish save batch operation"]
    assert fixture.tickets.resolve_destination(destination_id=destination_id, binding=binding) is None
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    assert _drain(session, writes=writes).delivered == 1
    assert writes[0][2] == {
        "ok": False,
        "code": "write_failed",
        "fileName": None,
        "byteLength": None,
        "message": "Save operation failed.",
    }


def test_save_completion_registry_error_retries_while_backend_responsibility_is_pending(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    target_path = tmp_path / "completion-retry.png"
    destination_id = fixture.tickets.issue_destination(
        binding=binding,
        kind="file",
        real_path=target_path,
        operation_id="pick.completion-retry",
    )
    resource_id = _publish_upload(fixture.ledger, session, data=b"DATA", mime="image/png")
    registry_calls = 0
    reports: list[str] = []

    def flaky_registry() -> ResourceOperationRegistry:
        nonlocal registry_calls
        registry_calls += 1
        if registry_calls == 1:
            raise RuntimeError("operation registry unavailable")
        return fixture.operations

    def record_report(category: str, exc: BaseException, message: str, *, throttle_key: str | None = None) -> None:
        assert category == "ResourceIO"
        assert isinstance(exc, RuntimeError)
        assert throttle_key == "ResourceIO:save_batch_completion"
        reports.append(message)

    monkeypatch.setattr(save_batch_module, "get_resource_operation_registry", flaky_registry)
    monkeypatch.setattr(save_batch_module, "report_exception", record_report)
    outcome = fixture.handler.commit_save_resource(
        session=session,
        request=_request("resource.commitSaveResource", commit_items=(_commit_item(destination_id, resource_id),)),
    )
    operation_id = _operation_id(outcome.result)

    _run_one_commit_timer_tick(fixture)
    _run_one_commit_timer_tick(fixture)
    _run_one_commit_timer_tick(fixture)

    pending = fixture.operations.describe_operation(operation_id)
    assert pending is not None
    assert pending.state == "awaiting_result"
    assert pending.backend_pending is True
    assert fixture.operations.has_owner_responsibilities() is True
    assert fixture.commit_timers
    assert reports == ["failed to finish save batch operation"]

    _run_one_commit_timer_tick(fixture)

    completed = fixture.operations.describe_operation(operation_id)
    assert completed is not None
    assert completed.state == "delivery_pending"
    assert completed.backend_pending is False
    assert fixture.operations.has_owner_responsibilities() is False
    assert fixture.commit_timers == []
    assert target_path.read_bytes() == b"DATA"


def test_concurrent_commits_cannot_reuse_one_destination_ticket(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    target_path = tmp_path / "one-shot.png"
    destination_id = fixture.tickets.issue_destination(
        binding=binding,
        kind="file",
        real_path=target_path,
        operation_id="pick.one-shot",
    )
    first_resource = _publish_upload(fixture.ledger, session, data=b"FIRST", mime="image/png")
    second_resource = _publish_upload(fixture.ledger, session, data=b"SECOND", mime="image/png")

    first = fixture.handler.commit_save_resource(
        session=session,
        request=_request(
            "resource.commitSaveResource",
            commit_items=(_commit_item(destination_id, first_resource),),
        ),
    )
    second = fixture.handler.commit_save_resource(
        session=session,
        request=_request(
            "resource.commitSaveResource",
            commit_items=(_commit_item(destination_id, second_resource),),
        ),
    )

    first_operation_id = _operation_id(first.result)
    second_operation_id = _operation_id(second.result)
    _run_commit_timers(fixture)
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    assert _drain(session, writes=writes).delivered == 2
    results = {operation_id: result for _, operation_id, result in writes}

    assert target_path.read_bytes() == b"FIRST"
    assert results[first_operation_id] == {
        "ok": True,
        "code": None,
        "fileName": "one-shot.png",
        "byteLength": 5,
        "message": "saved",
    }
    assert results[second_operation_id] == {
        "ok": False,
        "code": "destination_not_available",
        "fileName": None,
        "byteLength": None,
        "message": "Save destination is not available.",
    }
    assert fixture.tickets.resolve_destination(destination_id=destination_id, binding=binding) is None


@pytest.mark.parametrize("file_switch", [True, False])
def test_cancel_commit_during_copy_finishes_without_another_timer_tick(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    file_switch: bool,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    target_path = tmp_path / "large.bin"
    target_path.write_bytes(b"original")
    destination_id = fixture.tickets.issue_destination(
        binding=binding,
        kind="file",
        real_path=target_path,
        operation_id="pick.large",
    )
    data = b"x" * (save_batch_module.SAVE_COPY_CHUNK_BYTES + 8)
    resource_id = _publish_upload(fixture.ledger, session, data=data, mime="application/octet-stream")
    outcome = fixture.handler.commit_save_resource(
        session=session,
        request=_request(
            "resource.commitSaveResource",
            commit_items=(_commit_item(destination_id, resource_id, on_conflict="overwrite"),),
        ),
    )
    operation_id = _operation_id(outcome.result)

    _run_one_commit_timer_tick(fixture)
    _run_one_commit_timer_tick(fixture)
    assert target_path.read_bytes() == b"original"
    assert len(list(tmp_path.glob("*.partial"))) == 1

    if file_switch:
        fixture.operations.discard_session(session=session)
        fixture.commit_timers.clear()
    else:
        cancelled = fixture.handler.cancel_operation(
            session=session,
            request=_request("resource.cancelOperation", operation_id=operation_id),
        )
        assert cancelled.result == {"cancelled": True}

    assert target_path.read_bytes() == b"original"
    assert not list(tmp_path.glob("*.partial"))
    assert fixture.operations.describe_operation(operation_id) is None
    assert fixture.operations.provider_transition_wakeup_ready()
    assert fixture.tickets.resolve_destination(destination_id=destination_id, binding=binding) is None

    def unexpected_registry() -> ResourceOperationRegistry:
        pytest.fail("A cancelled save timer accessed the provider registry.")

    monkeypatch.setattr(save_batch_module, "get_resource_operation_registry", unexpected_registry)
    _run_commit_timers(fixture)
    assert target_path.read_bytes() == b"original"
    assert not fixture.operations.pending_deliveries(session=session)


@pytest.mark.parametrize("timer_survives", [True, False])
def test_cancel_cleanup_failure_remains_retryable_with_or_without_timer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    timer_survives: bool,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    _register_window(tmp_path, resource_io=None)
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    target_path = tmp_path / "cleanup-retry.bin"
    destination_id = fixture.tickets.issue_destination(
        binding=binding,
        kind="file",
        real_path=target_path,
        operation_id="pick.cleanup-retry",
    )
    resource_id = _publish_upload(
        fixture.ledger,
        session,
        data=b"x" * (save_batch_module.SAVE_COPY_CHUNK_BYTES + 8),
        mime="application/octet-stream",
    )
    outcome = fixture.handler.commit_save_resource(
        session=session,
        request=_request("resource.commitSaveResource", commit_items=(_commit_item(destination_id, resource_id),)),
    )
    operation_id = _operation_id(outcome.result)
    _run_one_commit_timer_tick(fixture)
    _run_one_commit_timer_tick(fixture)
    real_unlink = export_module.unlink_if_present
    reports: list[str] = []

    def fail_unlink(path: Path) -> None:
        raise OSError(f"cannot remove {path.name}")

    def record_report(category: str, exc: BaseException, message: str, *, throttle_key: str | None = None) -> None:
        assert category == "ResourceIO"
        assert isinstance(exc, RuntimeError)
        assert throttle_key == "ResourceIO:cancelled_save_cleanup"
        reports.append(message)

    monkeypatch.setattr(export_module, "unlink_if_present", fail_unlink)
    monkeypatch.setattr(save_batch_module, "report_exception", record_report)

    with pytest.raises(RuntimeError, match="operation cleanup failed"):
        fixture.handler.cancel_operation(
            session=session,
            request=_request("resource.cancelOperation", operation_id=operation_id),
        )

    if timer_survives:
        _run_one_commit_timer_tick(fixture)
    else:
        fixture.commit_timers.clear()
    failed = fixture.operations.describe_operation(operation_id)
    assert failed is not None
    assert failed.state == "client_cancelled"
    assert failed.backend_pending
    assert fixture.operations.has_native_responsibilities()
    assert failed.cleanup_state == "failed"
    assert fixture.operations.has_owner_responsibilities()
    assert reports == (["failed to finish cancelled save cleanup"] if timer_survives else [])
    assert fixture.commit_timers == []

    monkeypatch.setattr(export_module, "unlink_if_present", real_unlink)
    retried = fixture.handler.cancel_operation(
        session=session,
        request=_request("resource.cancelOperation", operation_id=operation_id),
    )

    assert retried.result == {"cancelled": True}
    assert fixture.operations.describe_operation(operation_id) is None
    assert fixture.operations.provider_transition_wakeup_ready()
    assert not target_path.exists()
    assert not list(tmp_path.glob("*.partial"))
    assert fixture.tickets.resolve_destination(destination_id=destination_id, binding=binding) is None


def test_aborted_copy_keeps_its_partial_until_cleanup_succeeds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    target = tmp_path / "existing.bin"
    target.write_bytes(b"original")
    destination = fixture.tickets.issue_destination(
        binding=binding, kind="file", real_path=target, operation_id="pick.abort"
    )
    resource = _publish_upload(fixture.ledger, session, data=b"new", mime="application/octet-stream")
    outcome = fixture.handler.commit_save_resource(
        session=session,
        request=_request(
            "resource.commitSaveResource", commit_items=(_commit_item(destination, resource, on_conflict="overwrite"),)
        ),
    )
    operation_id = _operation_id(outcome.result)
    _run_one_commit_timer_tick(fixture)
    _run_one_commit_timer_tick(fixture)
    (partial,) = tmp_path.glob("*.partial")
    unlink = export_module.unlink_if_present

    def fail_advance(commit: export_module.IncrementalSaveCommit, *, max_bytes: int) -> None:
        raise RuntimeError("copy interrupted")

    def deny_partial_cleanup(path: Path) -> None:
        if path == partial:
            raise PermissionError("partial file is in use")
        unlink(path)

    with monkeypatch.context() as interrupted:
        interrupted.setattr(export_module.IncrementalSaveCommit, "advance", fail_advance)
        interrupted.setattr(export_module, "unlink_if_present", deny_partial_cleanup)
        _run_one_commit_timer_tick(fixture)
        assert partial.exists()
        assert fixture.operations.has_native_responsibilities()
        assert not fixture.operations.pending_deliveries(session=session)
    _run_commit_timers(fixture)
    assert not partial.exists()
    assert target.read_bytes() == b"original"
    assert not fixture.operations.has_owner_responsibilities()
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    assert _drain(session, writes=writes).delivered == 1
    _, delivered_id, result = writes[0]
    assert delivered_id == operation_id and isinstance(result, dict) and result["code"] == "write_failed"


def test_scheduler_failure_releases_backend_and_retains_failed_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    session = _session()
    binding = ResourceOperationBinding.from_session(session)
    target = tmp_path / "never-started.bin"
    destination = fixture.tickets.issue_destination(
        binding=binding, kind="file", real_path=target, operation_id="pick.start"
    )
    request = _request("resource.commitSaveResource", commit_items=(_commit_item(destination, "unused-upload"),))

    def fail_scheduler(callback: Callable[[], float | None]) -> None:
        raise RuntimeError("scheduler unavailable")

    def fail_ticket_access() -> DestinationTicketRegistry:
        raise RuntimeError("tickets unavailable")

    monkeypatch.setattr(wire_module, "_register_commit_timer", fail_scheduler)
    with monkeypatch.context() as unavailable:
        unavailable.setattr(save_batch_module, "get_destination_ticket_registry", fail_ticket_access)
        with pytest.raises(RuntimeError, match="tickets unavailable"):
            fixture.handler.commit_save_resource(session=session, request=request)
    assert not fixture.operations.has_native_responsibilities()
    assert fixture.operations.has_owner_responsibilities()
    fixture.operations.discard_session(session=session)
    assert fixture.operations.provider_transition_wakeup_ready()
    assert fixture.tickets.resolve_destination(destination_id=destination, binding=binding) is None
    assert not target.exists() and not fixture.commit_timers


def test_commit_save_requires_item(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)

    outcome = fixture.handler.commit_save_resource(session=_session(), request=_request("resource.commitSaveResource"))

    assert outcome.error_code is WebUIErrorCode.INVALID_PARAMS


def test_cancel_unknown_or_foreign_operation_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)

    outcome = fixture.handler.cancel_operation(
        session=_session(),
        request=_request("resource.cancelOperation", operation_id="op.unknown"),
    )

    assert outcome.result == {"cancelled": True}


def test_cancel_operation_requires_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)

    outcome = fixture.handler.cancel_operation(session=_session(), request=_request("resource.cancelOperation"))

    assert outcome.error_code is WebUIErrorCode.INVALID_PARAMS


@pytest.mark.parametrize(
    ("kind", "mime", "released"),
    (("text", "text/plain", True), ("binary", "application/octet-stream", False)),
)
def test_report_import_resource_loaded_respects_lazy_binary_lifetime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    mime: str,
    released: bool,
) -> None:
    fixture = _patch_wire_registries(monkeypatch, tmp_path)
    session = _session()
    resource_binding = binding_from_session(session)
    fixture.ledger.register_bytes(
        binding=resource_binding,
        resource_id="external.a",
        kind=kind,
        mime=mime,
        data=b"x",
    )
    fixture.import_leases.register_import_lease(
        binding=resource_binding,
        import_id="import_1",
        items=(("item_1", "external.a"),),
    )
    monkeypatch.setattr(receipts_module, "get_import_lease_registry", lambda: fixture.import_leases)

    outcome = fixture.handler.report_import(
        session=session,
        request=_request(
            "resource.reportImport",
            import_records=(
                WebUIImportReceiptRecord(
                    import_id="import_1",
                    trace_id="import_1",
                    receipt=ResourceReceiptKind.RESOURCE_LOADED.value,
                    item_ids=("item_1",),
                    ok=True,
                    message=None,
                    error=None,
                ),
            ),
        ),
    )

    assert outcome.result == {"recorded": True}
    remaining = fixture.import_leases.describe(item_id="item_1")
    assert (remaining is None) is released


def test_discard_session_calls_each_resource_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _session()
    calls: list[str] = []

    class _CleanupRegistry:
        def __init__(self, label: str) -> None:
            self.label = label

        def discard_session(self, *, session: WebSessionInfo) -> int:
            calls.append(self.label)
            return 0

    monkeypatch.setattr(wire_module, "get_resource_operation_registry", lambda: _CleanupRegistry("operations"))
    monkeypatch.setattr(wire_module, "get_destination_ticket_registry", lambda: _CleanupRegistry("tickets"))
    monkeypatch.setattr(wire_module, "get_import_lease_registry", lambda: _CleanupRegistry("leases"))
    monkeypatch.setattr(wire_module, "get_import_buffer_registry", lambda: _CleanupRegistry("buffer"))

    discard_resource_io_session_state(session=session)

    assert calls == ["operations", "tickets", "leases", "buffer"]


def _patch_wire_registries(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _WireFixture:
    operations = ResourceOperationRegistry()
    tickets = DestinationTicketRegistry()
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    import_leases = ImportLeaseRegistry(ledger=ledger)
    commit_timers: list[Callable[[], float | None]] = []
    monkeypatch.setattr(wire_module, "get_resource_operation_registry", lambda: operations)
    monkeypatch.setattr(wire_module, "get_destination_ticket_registry", lambda: tickets)
    monkeypatch.setattr(wire_module, "get_import_lease_registry", lambda: import_leases)
    monkeypatch.setattr(save_batch_module, "get_resource_operation_registry", lambda: operations)
    monkeypatch.setattr(save_batch_module, "get_destination_ticket_registry", lambda: tickets)
    monkeypatch.setattr(export_module, "get_web_resource_ledger", lambda: ledger)
    monkeypatch.setattr(publish_module, "get_web_resource_ledger", lambda: ledger)
    monkeypatch.setattr(import_module, "get_import_lease_registry", lambda: import_leases)
    monkeypatch.setattr(import_module, "get_resource_operation_registry", lambda: operations)
    monkeypatch.setattr(wire_module, "_register_commit_timer", commit_timers.append)
    return _WireFixture(
        operations=operations,
        tickets=tickets,
        ledger=ledger,
        import_leases=import_leases,
        handler=ResourceIOWireHandlerImpl(),
        commit_timers=commit_timers,
    )


def _run_one_commit_timer_tick(fixture: _WireFixture) -> None:
    assert fixture.commit_timers
    callback = fixture.commit_timers[0]
    if callback() is None:
        fixture.commit_timers.pop(0)


def _run_commit_timers(fixture: _WireFixture) -> None:
    ticks = 0
    while fixture.commit_timers:
        _run_one_commit_timer_tick(fixture)
        ticks += 1
        assert ticks < 100, "commit timer did not finish"


def _record_and_drain(
    fixture: _WireFixture,
    *,
    session: WebSessionInfo,
    operation_id: str,
    result: JSONValue,
    gateway_status: wire_module.CompletionGatewayStatus = "accepted",
) -> tuple[ResourceIOCompletionDrainResult, list[tuple[ResourceOperationBinding, str, JSONValue]]]:
    assert record_operation_backend_result(operation_id=operation_id, result=result) is True
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    drain = _drain(session, writes=writes, gateway_status=gateway_status)
    return drain, writes


def _complete_directory_import(fixture: _WireFixture, *, root: Path) -> dict[str, JSONValue]:
    session = _session()
    pick = fixture.handler.import_directory(session=session, request=_request("resource.importDirectory"))
    operation_id = _operation_id(pick.result)
    drain, delivered = _record_and_drain(
        fixture,
        session=session,
        operation_id=operation_id,
        result={"status": "completed", "paths": [str(root)]},
    )
    assert drain.delivered == 1
    result = delivered[0][2]
    assert isinstance(result, dict)
    return result


def _drain(
    session: WebSessionInfo,
    *,
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]],
    gateway_status: wire_module.CompletionGatewayStatus = "accepted",
) -> ResourceIOCompletionDrainResult:
    def gateway(
        *,
        binding: ResourceOperationBinding,
        operation_id: str,
        result: JSONValue,
    ) -> wire_module.CompletionGatewayStatus:
        writes.append((binding, operation_id, result))
        return gateway_status

    return drain_resource_io_completions(session=session, gateway=gateway)


def _patch_backend_invoke(
    monkeypatch: pytest.MonkeyPatch,
    *,
    pick_files: bool = True,
    pick_directory: bool = True,
    save_file: bool = True,
) -> list[str]:
    calls: list[str] = []

    def fake_pick_files(
        *,
        operation_id: str,
        on_complete: Callable[[tuple[str, ...] | None], None],
        filter_glob: str = "",
        initial_directory: str | None = None,
        multiple: bool = True,
    ) -> bool:
        del operation_id, on_complete, filter_glob, initial_directory, multiple
        calls.append("pick_files")
        return pick_files

    def fake_pick_directory(
        *,
        operation_id: str,
        on_complete: Callable[[tuple[str, ...] | None], None],
        initial_directory: str | None = None,
    ) -> bool:
        del operation_id, on_complete, initial_directory
        calls.append("pick_directory")
        return pick_directory

    def fake_save_file(
        *,
        operation_id: str,
        on_complete: Callable[[tuple[str, ...] | None], None],
        filter_glob: str = "",
        initial_filepath: str | None = None,
    ) -> bool:
        del operation_id, on_complete, filter_glob, initial_filepath
        calls.append("save_file")
        return save_file

    monkeypatch.setattr(resource_file_dialog_module, "invoke_pick_files", fake_pick_files)
    monkeypatch.setattr(resource_file_dialog_module, "invoke_pick_directory", fake_pick_directory)
    monkeypatch.setattr(resource_file_dialog_module, "invoke_save_file", fake_save_file)
    return calls


def _register_window(tmp_path: Path, *, resource_io: WebResourceIOSpec | None) -> None:
    page_path = tmp_path / f"{_WINDOW_KEY}.html"
    page_path.write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id=_PLUGIN_ID,
        client_key=_CLIENT_KEY,
        window_key=_WINDOW_KEY,
        spec=web.window(
            web.local_app(page_path.name),
            size=web.window_size((100, 80)),
            resource_io=resource_io,
        ),
        default_root=tmp_path,
        display_scale=1.0,
    )
    get_web_window_registry().register(plan.record)


def _import_capable_resource_io() -> WebResourceIOSpec:
    return web.resource_io(imports=web.resource_imports(sources=("pick_files", "import_directory")))


def _publish_upload(ledger: WebResourceLedger, session: WebSessionInfo, *, data: bytes, mime: str) -> str:
    binding = binding_from_session(session)
    issue = ledger.issue_upload(binding=binding, byte_length=len(data), mime=mime)
    issue.data_path.write_bytes(data)
    issue.manifest_path.unlink()
    return issue.resource_id


def _commit_item(
    destination_id: str,
    resource_id: str,
    *,
    suggested_name: str | None = None,
    on_conflict: str = "confirm",
) -> WebUISaveCommitItem:
    return WebUISaveCommitItem(
        destination_id=destination_id,
        resource_id=resource_id,
        suggested_name=suggested_name,
        on_conflict=on_conflict,
    )


def _finish_save(fixture: _WireFixture, items: tuple[WebUISaveCommitItem, ...]) -> list[dict[str, JSONValue]]:
    session = _session()
    plural = len(items) > 1
    commit = fixture.handler.commit_save_resources if plural else fixture.handler.commit_save_resource
    outcome = commit(
        session=session,
        request=_request(
            "resource.commitSaveResources" if plural else "resource.commitSaveResource",
            commit_items=items,
        ),
    )
    assert outcome.error_code is None
    operation_id = _operation_id(outcome.result)
    _run_commit_timers(fixture)
    writes: list[tuple[ResourceOperationBinding, str, JSONValue]] = []
    assert _drain(session, writes=writes).delivered == 1
    assert fixture.operations.describe_operation(operation_id) is None
    assert not fixture.operations.has_owner_responsibilities()
    payload = writes[0][2]
    results: list[dict[str, JSONValue]] = []
    for item in payload if isinstance(payload, list) else [payload]:
        assert isinstance(item, dict)
        results.append(item)
    assert len(results) == len(items)
    return results


def _operation_id(result: JSONValue) -> str:
    assert isinstance(result, dict)
    operation_id = result["operationId"]
    assert isinstance(operation_id, str)
    return operation_id


def _request(
    method: str,
    *,
    filter_glob: str = "",
    initial_path: str | None = None,
    multiple: bool = True,
    suggested_name: str | None = None,
    operation_id: str | None = None,
    commit_items: tuple[WebUISaveCommitItem, ...] = (),
    import_records: tuple[WebUIImportReceiptRecord, ...] = (),
) -> WebUIResourceIORequest:
    return WebUIResourceIORequest(
        request_id="request-1",
        session_id=_SESSION_ID,
        document_id=_DOCUMENT_ID,
        method=method,
        filter_glob=filter_glob,
        initial_path=initial_path,
        multiple=multiple,
        suggested_name=suggested_name,
        operation_id=operation_id,
        commit_items=commit_items,
        import_records=import_records,
    )


def _session(*, document_id: str | None = _DOCUMENT_ID) -> WebSessionInfo:
    return WebSessionInfo(
        session_id=_SESSION_ID,
        plugin_id=_PLUGIN_ID,
        client_key=_CLIENT_KEY,
        helper_key="helper.resource_io_wire",
        browser_state_key="runtime/default",
        surface_id="surface.resource_io_wire",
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
        window_key=_WINDOW_KEY,
        connection_epoch=1,
    )
