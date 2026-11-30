"""Unit tests for runtime/webui/resource/import_lease.py."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from nexus_web.runtime.webui.resource.import_lease import (
    IMPORT_LEASE_TTL_SECONDS,
    ImportLeaseItem,
    ImportLeaseRegistry,
)
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger
from nexus_web.runtime.webui.resource.types import WebResourceBinding
from qa.tests.runtime._resource_fixtures import (
    _resource_session as _session,
)
from qa.tests.runtime._resource_fixtures import (
    _web_resource_binding as _binding,
)


def test_register_import_lease_sets_expiry_600_seconds_out(tmp_path: Path) -> None:
    current = [1_000.0]
    ledger = _ledger(tmp_path, clock=lambda: current[0])
    binding = _binding()
    _publish(ledger, binding, "external.a")
    registry = ImportLeaseRegistry(ledger=ledger, clock=lambda: current[0])

    registry.register_import_lease(binding=binding, import_id="import_1", items=(("item_1", "external.a"),))

    assert registry.describe(item_id="item_1") == ImportLeaseItem(
        item_id="item_1", resource_id="external.a", expires_at_unix=1_000.0 + IMPORT_LEASE_TTL_SECONDS
    )


def test_registered_item_is_not_released_before_ttl(tmp_path: Path) -> None:
    current = [0.0]
    ledger = _ledger(tmp_path, clock=lambda: current[0])
    binding = _binding()
    _publish(ledger, binding, "external.a")
    registry = ImportLeaseRegistry(ledger=ledger, clock=lambda: current[0])
    registry.register_import_lease(binding=binding, import_id="import_1", items=(("item_1", "external.a"),))

    current[0] = IMPORT_LEASE_TTL_SECONDS - 1.0
    registry.sweep_expired_leases()

    assert registry.describe(item_id="item_1") is not None
    assert ledger.current_ref(binding=binding, resource_id="external.a") is not None


def test_sweep_expired_leases_backstop_releases_expired_items(tmp_path: Path) -> None:
    current = [0.0]
    ledger = _ledger(tmp_path, clock=lambda: current[0])
    binding = _binding()
    _publish(ledger, binding, "external.a")
    _publish(ledger, binding, "external.b")
    registry = ImportLeaseRegistry(ledger=ledger, clock=lambda: current[0])
    registry.register_import_lease(
        binding=binding, import_id="import_1", items=(("item_1", "external.a"), ("item_2", "external.b"))
    )

    current[0] = IMPORT_LEASE_TTL_SECONDS + 1.0
    registry.sweep_expired_leases()

    assert ledger.current_ref(binding=binding, resource_id="external.a") is None
    assert ledger.current_ref(binding=binding, resource_id="external.b") is None
    # Swept items are gone from the lease registry itself too.
    assert registry.describe(item_id="item_1") is None


def test_release_import_items_releases_each_item(tmp_path: Path) -> None:
    current = [0.0]
    ledger = _ledger(tmp_path, clock=lambda: current[0])
    binding = _binding()
    _publish(ledger, binding, "external.a")
    _publish(ledger, binding, "external.b")
    registry = ImportLeaseRegistry(ledger=ledger, clock=lambda: current[0])
    registry.register_import_lease(
        binding=binding, import_id="import_1", items=(("item_1", "external.a"), ("item_2", "external.b"))
    )

    released = registry.release_import_items(binding=binding, import_id="import_1", item_ids=("item_1", "item_2"))

    assert released == 2
    assert ledger.current_ref(binding=binding, resource_id="external.a") is None
    assert ledger.current_ref(binding=binding, resource_id="external.b") is None
    assert registry.describe(item_id="item_1") is None
    assert registry.describe(item_id="item_2") is None


def test_one_already_missing_item_does_not_block_release_of_the_rest(tmp_path: Path) -> None:
    current = [0.0]
    ledger = _ledger(tmp_path, clock=lambda: current[0])
    binding = _binding()
    _publish(ledger, binding, "external.a")
    _publish(ledger, binding, "external.b")
    registry = ImportLeaseRegistry(ledger=ledger, clock=lambda: current[0])
    registry.register_import_lease(
        binding=binding, import_id="import_1", items=(("item_1", "external.a"), ("item_2", "external.b"))
    )
    # Simulate item_1's underlying resource having already gone missing
    # out-of-band (revoke_resource will report False for it, but that must
    # not stop item_2 from still being released).
    ledger.revoke_resource(binding=binding, resource_id="external.a")

    released = registry.release_import_items(binding=binding, import_id="import_1", item_ids=("item_1", "item_2"))

    assert released == 2
    assert ledger.current_ref(binding=binding, resource_id="external.b") is None
    assert registry.describe(item_id="item_1") is None
    assert registry.describe(item_id="item_2") is None


def test_release_import_items_ignores_unknown_item_ids(tmp_path: Path) -> None:
    current = [0.0]
    ledger = _ledger(tmp_path, clock=lambda: current[0])
    binding = _binding()
    registry = ImportLeaseRegistry(ledger=ledger, clock=lambda: current[0])

    released = registry.release_import_items(binding=binding, import_id="import_1", item_ids=("item_missing",))

    assert released == 0


def test_release_import_items_counts_duplicate_item_once(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, clock=lambda: 0.0)
    binding = _binding()
    _publish(ledger, binding, "external.a")
    registry = ImportLeaseRegistry(ledger=ledger, clock=lambda: 0.0)
    registry.register_import_lease(
        binding=binding,
        import_id="import_1",
        items=(("item_1", "external.a"),),
    )

    released = registry.release_import_items(
        binding=binding,
        import_id="import_1",
        item_ids=("item_1", "item_1"),
    )

    assert released == 1
    assert registry.describe(item_id="item_1") is None


def test_duplicate_item_does_not_retry_failed_cleanup_in_same_batch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger = _ledger(tmp_path, clock=lambda: 0.0)
    binding = _binding()
    _publish(ledger, binding, "external.a")
    registry = ImportLeaseRegistry(ledger=ledger, clock=lambda: 0.0)
    registry.register_import_lease(
        binding=binding,
        import_id="import_1",
        items=(("item_1", "external.a"),),
    )
    original_revoke = ledger.revoke_resource
    attempts = 0

    def revoke_resource(*, binding: WebResourceBinding, resource_id: str) -> bool:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("manifest is temporarily locked")
        return original_revoke(binding=binding, resource_id=resource_id)

    monkeypatch.setattr(ledger, "revoke_resource", revoke_resource)

    with pytest.raises(OSError, match="temporarily locked"):
        registry.release_import_items(
            binding=binding,
            import_id="import_1",
            item_ids=("item_1", "item_1"),
        )

    assert attempts == 1
    assert registry.describe(item_id="item_1") is not None
    assert registry.release_import_items(binding=binding, import_id="import_1", item_ids=("item_1",)) == 1
    assert attempts == 2
    assert registry.describe(item_id="item_1") is None


def test_release_import_items_keeps_failed_item_and_continues_batch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger = _ledger(tmp_path, clock=lambda: 0.0)
    binding = _binding()
    _publish(ledger, binding, "external.a")
    _publish(ledger, binding, "external.b")
    registry = ImportLeaseRegistry(ledger=ledger, clock=lambda: 0.0)
    registry.register_import_lease(
        binding=binding,
        import_id="import_1",
        items=(("item_1", "external.a"), ("item_2", "external.b")),
    )
    original_revoke = ledger.revoke_resource
    failed_once = False

    def revoke_resource(*, binding: WebResourceBinding, resource_id: str) -> bool:
        nonlocal failed_once
        if resource_id == "external.a" and not failed_once:
            failed_once = True
            raise OSError("manifest is temporarily locked")
        return original_revoke(binding=binding, resource_id=resource_id)

    monkeypatch.setattr(ledger, "revoke_resource", revoke_resource)

    with pytest.raises(OSError, match="temporarily locked"):
        registry.release_import_items(binding=binding, import_id="import_1", item_ids=("item_1", "item_2"))

    assert registry.describe(item_id="item_1") is not None
    assert registry.describe(item_id="item_2") is None
    assert ledger.stored_ref(binding=binding, resource_id="external.a") is not None
    assert ledger.stored_ref(binding=binding, resource_id="external.b") is None
    assert registry.release_import_items(binding=binding, import_id="import_1", item_ids=("item_1",)) == 1
    assert registry.describe(item_id="item_1") is None


def test_discard_session_releases_every_document_of_that_session(tmp_path: Path) -> None:
    current = [0.0]
    ledger = _ledger(tmp_path, clock=lambda: current[0])
    doc_a = _binding(session_id="session-shared", document_id="document-a")
    doc_b = _binding(session_id="session-shared", document_id="document-b")
    other_session = _binding(session_id="session-other")
    _publish(ledger, doc_a, "external.a")
    _publish(ledger, doc_b, "external.b")
    _publish(ledger, other_session, "external.c")
    registry = ImportLeaseRegistry(ledger=ledger, clock=lambda: current[0])
    registry.register_import_lease(binding=doc_a, import_id="import_1", items=(("item_1", "external.a"),))
    registry.register_import_lease(binding=doc_b, import_id="import_2", items=(("item_2", "external.b"),))
    registry.register_import_lease(binding=other_session, import_id="import_3", items=(("item_3", "external.c"),))

    removed = registry.discard_session(session=_session(session_id="session-shared"))

    assert removed == 2
    assert ledger.current_ref(binding=other_session, resource_id="external.c") is not None


def _ledger(tmp_path: Path, *, clock: Callable[[], float]) -> WebResourceLedger:
    return WebResourceLedger(cache_root=tmp_path / "ledger", store={}, clock=clock)


def _publish(ledger: WebResourceLedger, binding: WebResourceBinding, resource_id: str) -> None:
    # A deliberately generous ledger-side TTL: these tests exercise the lease
    # registry's own expiry bookkeeping, not WebResourceLedger's independent
    # per-record TTL, so the underlying record must outlive every timeline
    # used below regardless of lease expiry.
    ledger.register_bytes(
        binding=binding,
        resource_id=resource_id,
        kind="binary",
        mime="image/png",
        data=b"lease-data",
        ttl_seconds=100_000.0,
    )
