"""Unit tests for host/resource_io/buffer.py."""

from __future__ import annotations

import pytest

from nexus_web.contracts.json import JSONValue
from nexus_web.host.resource_io import buffer as buffer_module
from nexus_web.host.resource_io.buffer import (
    IMPORT_BUFFER_MAX_BATCHES,
    IMPORT_BUFFER_TTL_SECONDS,
    BufferOutcome,
    ImportBufferRegistry,
)
from qa.tests.runtime._resource_fixtures import (
    _resource_operation_binding as _binding,
)
from qa.tests.runtime._resource_fixtures import (
    _resource_session as _session,
)


def test_buffer_import_accepts_up_to_the_batch_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    _spy_diagnostics(monkeypatch)
    registry = ImportBufferRegistry()
    binding = _binding()

    outcomes = [
        registry.buffer_import(binding=binding, payload=_payload(f"import_{index}"))
        for index in range(IMPORT_BUFFER_MAX_BATCHES)
    ]

    assert all(outcome == BufferOutcome(buffered=True) for outcome in outcomes)


def test_buffer_import_rejects_the_ninth_batch_and_records_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded = _spy_diagnostics(monkeypatch)
    registry = ImportBufferRegistry()
    binding = _binding()
    for index in range(IMPORT_BUFFER_MAX_BATCHES):
        registry.buffer_import(binding=binding, payload=_payload(f"import_{index}"))

    outcome = registry.buffer_import(binding=binding, payload=_payload("import_overflow"))

    assert outcome == BufferOutcome(buffered=False)
    assert ("import_overflow", "failed", "import_buffer_full") in recorded


def test_flush_imports_returns_batches_in_order_and_clears_the_buffer() -> None:
    registry = ImportBufferRegistry()
    binding = _binding()
    registry.buffer_import(binding=binding, payload=_payload("import_1"))
    registry.buffer_import(binding=binding, payload=_payload("import_2"))
    registry.buffer_import(binding=binding, payload=_payload("import_3"))

    flushed = registry.flush_imports(binding=binding)

    assert [_import_id(item) for item in flushed] == ["import_1", "import_2", "import_3"]
    assert registry.flush_imports(binding=binding) == ()


def test_batch_expires_after_ttl_and_is_dropped_with_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded = _spy_diagnostics(monkeypatch)
    current = [0.0]
    registry = ImportBufferRegistry(clock=lambda: current[0])
    binding = _binding()
    registry.buffer_import(binding=binding, payload=_payload("import_stale"), now=current[0])

    current[0] = IMPORT_BUFFER_TTL_SECONDS + 1.0
    flushed = registry.flush_imports(binding=binding, now=current[0])

    assert flushed == ()
    assert ("import_stale", "failed", "import_buffer_expired") in recorded


def test_batch_within_ttl_is_not_dropped() -> None:
    current = [0.0]
    registry = ImportBufferRegistry(clock=lambda: current[0])
    binding = _binding()
    registry.buffer_import(binding=binding, payload=_payload("import_fresh"), now=current[0])

    current[0] = IMPORT_BUFFER_TTL_SECONDS - 1.0
    flushed = registry.flush_imports(binding=binding, now=current[0])

    assert [_import_id(item) for item in flushed] == ["import_fresh"]


def test_expired_batch_frees_capacity_on_next_buffer_import(monkeypatch: pytest.MonkeyPatch) -> None:
    _spy_diagnostics(monkeypatch)
    current = [0.0]
    registry = ImportBufferRegistry(clock=lambda: current[0])
    binding = _binding()
    for index in range(IMPORT_BUFFER_MAX_BATCHES):
        registry.buffer_import(binding=binding, payload=_payload(f"import_{index}"), now=current[0])

    current[0] = IMPORT_BUFFER_TTL_SECONDS + 1.0
    outcome = registry.buffer_import(binding=binding, payload=_payload("import_after_expiry"), now=current[0])

    assert outcome == BufferOutcome(buffered=True)


def test_discard_session_clears_every_document_of_that_session() -> None:
    registry = ImportBufferRegistry()
    doc_a = _binding(session_id="session-shared", document_id="document-a")
    doc_b = _binding(session_id="session-shared", document_id="document-b")
    other_session = _binding(session_id="session-other")
    registry.buffer_import(binding=doc_a, payload=_payload("import_a"))
    registry.buffer_import(binding=doc_b, payload=_payload("import_b"))
    registry.buffer_import(binding=other_session, payload=_payload("import_c"))

    removed = registry.discard_session(session=_session(session_id="session-shared"))

    assert removed == 2
    assert len(registry.flush_imports(binding=other_session)) == 1


def _spy_diagnostics(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str | None]]:
    recorded: list[tuple[str, str, str | None]] = []

    def fake_record(*, trace_id: str, stage: str, detail: str | None = None) -> None:
        recorded.append((trace_id, stage, detail))

    monkeypatch.setattr(buffer_module, "record_import_stage", fake_record)
    return recorded


def _payload(import_id: str) -> JSONValue:
    return {"importId": import_id, "source": "drop", "files": [], "rejected": []}


def _import_id(payload: JSONValue) -> JSONValue:
    assert isinstance(payload, dict)
    return payload["importId"]
