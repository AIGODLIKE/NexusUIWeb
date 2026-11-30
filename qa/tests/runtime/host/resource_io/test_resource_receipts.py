"""Unit tests for host/resource_io/receipts.py."""

from __future__ import annotations

from pathlib import Path

import pytest

from nexus_web.host.resource_io import receipts as receipts_module
from nexus_web.host.resource_io.errors import ResourceReceiptKind
from nexus_web.host.resource_io.receipts import FunctionalReceipt, apply_receipts
from nexus_web.runtime.webui.resource.import_lease import ImportLeaseRegistry
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger
from nexus_web.runtime.webui.resource.types import WebResourceBinding
from qa.tests.runtime._resource_fixtures import _web_resource_binding as _binding


def test_resource_loaded_receipt_releases_eager_items(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _spy_diagnostics(monkeypatch)
    binding = _binding()
    lease = _lease(tmp_path, binding, items=(("item_1", "external.a"), ("item_2", "external.b")), import_id="import_1")
    monkeypatch.setattr(receipts_module, "get_import_lease_registry", lambda: lease)
    receipt = FunctionalReceipt(
        import_id="import_1",
        trace_id="import_1",
        receipt=ResourceReceiptKind.RESOURCE_LOADED,
        item_ids=("item_1", "item_2"),
        ok=True,
        message=None,
        error=None,
    )

    apply_receipts(binding=binding, receipts=(receipt,))

    assert lease.describe(item_id="item_1") is None
    assert lease.describe(item_id="item_2") is None


def test_resource_loaded_receipt_releases_eager_item_and_keeps_lazy_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded = _spy_diagnostics(monkeypatch)
    binding = _binding()
    lease = _lease(
        tmp_path,
        binding,
        items=(("item_1", "external.a"),),
        import_id="import_1",
        kind="binary",
    )
    lease.ledger.register_bytes(
        binding=binding,
        resource_id="external.b",
        kind="text",
        mime="text/plain",
        data=b"text",
    )
    lease.register_import_lease(binding=binding, import_id="import_1", items=(("item_2", "external.b"),))
    monkeypatch.setattr(receipts_module, "get_import_lease_registry", lambda: lease)
    receipt = FunctionalReceipt(
        import_id="import_1",
        trace_id="import_1",
        receipt=ResourceReceiptKind.RESOURCE_LOADED,
        item_ids=("item_1", "item_2"),
        ok=True,
        message=None,
        error=None,
    )

    apply_receipts(binding=binding, receipts=(receipt,))

    assert lease.describe(item_id="item_1") is not None
    assert lease.describe(item_id="item_2") is None
    assert lease.ledger.current_ref(binding=binding, resource_id="external.a") is not None
    assert lease.ledger.current_ref(binding=binding, resource_id="external.b") is None
    assert not any(detail == "cross_import_item_reference" for _trace, _stage, detail in recorded)


def test_released_receipt_releases_its_items(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _spy_diagnostics(monkeypatch)
    binding = _binding()
    lease = _lease(
        tmp_path,
        binding,
        items=(("item_1", "external.a"),),
        import_id="import_1",
        kind="binary",
    )
    monkeypatch.setattr(receipts_module, "get_import_lease_registry", lambda: lease)
    receipt = FunctionalReceipt(
        import_id="import_1",
        trace_id="import_1",
        receipt=ResourceReceiptKind.RELEASED,
        item_ids=("item_1",),
        ok=True,
        message=None,
        error=None,
    )

    apply_receipts(binding=binding, receipts=(receipt,))

    assert lease.describe(item_id="item_1") is None


def test_failed_receipt_releases_its_items_and_records_a_failure_diagnostic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded = _spy_diagnostics(monkeypatch)
    binding = _binding()
    lease = _lease(
        tmp_path,
        binding,
        items=(("item_1", "external.a"),),
        import_id="import_1",
        kind="binary",
    )
    monkeypatch.setattr(receipts_module, "get_import_lease_registry", lambda: lease)
    receipt = FunctionalReceipt(
        import_id="import_1",
        trace_id="trace_1",
        receipt=ResourceReceiptKind.FAILED,
        item_ids=("item_1",),
        ok=False,
        message=None,
        error="adapter_not_found",
    )

    apply_receipts(binding=binding, receipts=(receipt,))

    assert lease.describe(item_id="item_1") is None
    assert ("trace_1", "failed", "adapter_not_found") in recorded


def test_failed_receipt_falls_back_to_message_when_error_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded = _spy_diagnostics(monkeypatch)
    binding = _binding()
    lease = _lease(tmp_path, binding, items=(("item_1", "external.a"),), import_id="import_1")
    monkeypatch.setattr(receipts_module, "get_import_lease_registry", lambda: lease)
    receipt = FunctionalReceipt(
        import_id="import_1",
        trace_id="trace_1",
        receipt=ResourceReceiptKind.FAILED,
        item_ids=("item_1",),
        ok=False,
        message="decode failed",
        error=None,
    )

    apply_receipts(binding=binding, receipts=(receipt,))

    assert ("trace_1", "failed", "decode failed") in recorded


def test_item_ids_outside_the_receipts_own_import_are_ignored_and_diagnosed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded = _spy_diagnostics(monkeypatch)
    binding = _binding()
    lease = _lease(tmp_path, binding, items=(("item_1", "external.a"),), import_id="import_1")
    lease.register_import_lease(binding=binding, import_id="import_other", items=(("item_foreign", "external.c"),))
    monkeypatch.setattr(receipts_module, "get_import_lease_registry", lambda: lease)
    receipt = FunctionalReceipt(
        import_id="import_1",
        trace_id="trace_1",
        receipt=ResourceReceiptKind.RESOURCE_LOADED,
        item_ids=("item_1", "item_foreign"),
        ok=True,
        message=None,
        error=None,
    )

    apply_receipts(binding=binding, receipts=(receipt,))

    assert lease.describe(item_id="item_1") is None
    # The cross-referenced item still belongs to import_other and is untouched.
    assert lease.describe(item_id="item_foreign") is not None
    assert ("trace_1", "failed", "cross_import_item_reference") in recorded


def test_batch_of_receipts_from_different_imports_each_release_their_own_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _spy_diagnostics(monkeypatch)
    binding = _binding()
    lease = _lease(tmp_path, binding, items=(("item_1", "external.a"),), import_id="import_1")
    lease.register_import_lease(binding=binding, import_id="import_2", items=(("item_2", "external.b"),))
    monkeypatch.setattr(receipts_module, "get_import_lease_registry", lambda: lease)
    receipt_a = FunctionalReceipt(
        import_id="import_1",
        trace_id="trace_1",
        receipt=ResourceReceiptKind.RESOURCE_LOADED,
        item_ids=("item_1",),
        ok=True,
        message=None,
        error=None,
    )
    receipt_b = FunctionalReceipt(
        import_id="import_2",
        trace_id="trace_2",
        receipt=ResourceReceiptKind.RESOURCE_LOADED,
        item_ids=("item_2",),
        ok=True,
        message=None,
        error=None,
    )

    apply_receipts(binding=binding, receipts=(receipt_a, receipt_b))

    assert lease.describe(item_id="item_1") is None
    assert lease.describe(item_id="item_2") is None


def _lease(
    tmp_path: Path,
    binding: WebResourceBinding,
    *,
    items: tuple[tuple[str, str], ...],
    import_id: str,
    kind: str = "text",
) -> ImportLeaseRegistry:
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    mime = "application/octet-stream" if kind == "binary" else "text/plain"
    for _item_id, resource_id in items:
        ledger.register_bytes(binding=binding, resource_id=resource_id, kind=kind, mime=mime, data=b"x")
    registry = ImportLeaseRegistry(ledger=ledger)
    registry.register_import_lease(binding=binding, import_id=import_id, items=items)
    return registry


def _spy_diagnostics(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str | None]]:
    recorded: list[tuple[str, str, str | None]] = []

    def fake_record(*, trace_id: str, stage: str, detail: str | None = None) -> None:
        recorded.append((trace_id, stage, detail))

    monkeypatch.setattr(receipts_module, "record_import_stage", fake_record)
    return recorded
