"""Unit tests for host/resource_io/tickets.py."""

from __future__ import annotations

from pathlib import Path

from nexus_web.host.resource_io.tickets import (
    DestinationTicket,
    DestinationTicketRegistry,
    destination_ticket_to_json,
)
from qa.tests.runtime._resource_fixtures import (
    _resource_operation_binding as _binding,
)
from qa.tests.runtime._resource_fixtures import (
    _resource_session,
)


def test_issue_destination_returns_opaque_id_and_stores_ticket(tmp_path: Path) -> None:
    registry = DestinationTicketRegistry()
    binding = _binding()
    real_path = tmp_path / "export.png"

    destination_id = registry.issue_destination(binding=binding, kind="file", real_path=real_path, operation_id="op_1")

    assert destination_id.startswith("dest_")
    ticket = registry.resolve_destination(destination_id=destination_id, binding=binding)
    assert ticket == DestinationTicket(
        destination_id=destination_id,
        binding=binding,
        kind="file",
        real_path=real_path,
        operation_id="op_1",
    )


def test_resolve_destination_rejects_foreign_binding(tmp_path: Path) -> None:
    registry = DestinationTicketRegistry()
    owner = _binding()
    intruder = _binding(session_id="session-intruder")
    destination_id = registry.issue_destination(
        binding=owner, kind="file", real_path=tmp_path / "a.png", operation_id="op_1"
    )

    assert registry.resolve_destination(destination_id=destination_id, binding=intruder) is None
    assert registry.resolve_destination(destination_id=destination_id, binding=owner) is not None


def test_resolve_destination_unknown_id_returns_none() -> None:
    registry = DestinationTicketRegistry()

    assert registry.resolve_destination(destination_id="dest_unknown", binding=_binding()) is None


def test_take_destination_is_binding_checked_and_one_shot(tmp_path: Path) -> None:
    registry = DestinationTicketRegistry()
    owner = _binding()
    destination_id = registry.issue_destination(
        binding=owner,
        kind="directory",
        real_path=tmp_path,
        operation_id="op_1",
    )

    assert (
        registry.take_destination(
            destination_id=destination_id,
            binding=_binding(session_id="session-intruder"),
        )
        is None
    )
    ticket = registry.take_destination(destination_id=destination_id, binding=owner)

    assert ticket is not None
    assert ticket.destination_id == destination_id
    assert registry.take_destination(destination_id=destination_id, binding=owner) is None
    assert registry.resolve_destination(destination_id=destination_id, binding=owner) is None


def test_discard_session_clears_every_document_of_that_session(tmp_path: Path) -> None:
    registry = DestinationTicketRegistry()
    doc_a = _binding(session_id="session-shared", document_id="document-a")
    doc_b = _binding(session_id="session-shared", document_id="document-b")
    other_session = _binding(session_id="session-other")
    registry.issue_destination(binding=doc_a, kind="file", real_path=tmp_path / "a.png", operation_id="op_1")
    registry.issue_destination(binding=doc_b, kind="file", real_path=tmp_path / "b.png", operation_id="op_2")
    registry.issue_destination(binding=other_session, kind="file", real_path=tmp_path / "c.png", operation_id="op_3")

    removed = registry.discard_session(session=_resource_session(session_id="session-shared"))

    assert removed == 2


def test_destination_ticket_to_json_never_leaks_real_path(tmp_path: Path) -> None:
    registry = DestinationTicketRegistry()
    binding = _binding()
    secret_path = tmp_path / "very" / "secret" / "location.png"
    destination_id = registry.issue_destination(
        binding=binding, kind="file", real_path=secret_path, operation_id="op_1"
    )
    ticket = registry.resolve_destination(destination_id=destination_id, binding=binding)
    assert ticket is not None

    payload = destination_ticket_to_json(ticket)

    assert payload == {"destinationId": destination_id, "kind": "file"}
    assert "real_path" not in payload
    assert "realPath" not in payload
    assert str(secret_path) not in payload.values()
