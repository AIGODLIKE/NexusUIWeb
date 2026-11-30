# pyright: reportUnusedFunction=false
"""Unit tests for runtime/webui/resource/io_wire.py."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

import pytest

from nexus_web.contracts.session import WebSessionInfo
from nexus_web.runtime.webui.protocol import WebUIResourceIORequest
from nexus_web.runtime.webui.protocol_base import WebUIErrorCode
from nexus_web.runtime.webui.resource.io_wire import (
    ResourceIOWireHandler,
    WebUIResourceIOOutcome,
    discard_resource_io_wire_handler,
    get_resource_io_wire_handler,
    register_resource_io_wire_handler,
    resource_io_error,
    resource_io_success,
)


@dataclass(slots=True)
class _FakeResourceIOWireHandler:
    calls: list[str] = field(default_factory=list[str])

    def pick_files(self, *, session: WebSessionInfo, request: WebUIResourceIORequest) -> WebUIResourceIOOutcome:
        self.calls.append("pick_files")
        return resource_io_success({"operationId": "op_fake"})

    def import_directory(self, *, session: WebSessionInfo, request: WebUIResourceIORequest) -> WebUIResourceIOOutcome:
        self.calls.append("import_directory")
        return resource_io_success({"operationId": "op_fake"})

    def pick_save_target(self, *, session: WebSessionInfo, request: WebUIResourceIORequest) -> WebUIResourceIOOutcome:
        self.calls.append("pick_save_target")
        return resource_io_success({"operationId": "op_fake"})

    def pick_save_directory(
        self, *, session: WebSessionInfo, request: WebUIResourceIORequest
    ) -> WebUIResourceIOOutcome:
        self.calls.append("pick_save_directory")
        return resource_io_success({"operationId": "op_fake"})

    def commit_save_resource(
        self, *, session: WebSessionInfo, request: WebUIResourceIORequest
    ) -> WebUIResourceIOOutcome:
        self.calls.append("commit_save_resource")
        return resource_io_success({"operationId": "op_fake"})

    def commit_save_resources(
        self, *, session: WebSessionInfo, request: WebUIResourceIORequest
    ) -> WebUIResourceIOOutcome:
        self.calls.append("commit_save_resources")
        return resource_io_success({"operationId": "op_fake"})

    def cancel_operation(self, *, session: WebSessionInfo, request: WebUIResourceIORequest) -> WebUIResourceIOOutcome:
        self.calls.append("cancel_operation")
        return resource_io_success({"cancelled": True})

    def report_import(self, *, session: WebSessionInfo, request: WebUIResourceIORequest) -> WebUIResourceIOOutcome:
        self.calls.append("report_import")
        return resource_io_success({"recorded": True})


@pytest.fixture(autouse=True)
# INTENTIONAL_KEEP: The cleanup fixture stays local to this handler owner.
def _clear_handler_registry() -> Iterator[None]:
    discard_resource_io_wire_handler()
    yield
    discard_resource_io_wire_handler()


def test_get_returns_none_when_nothing_installed() -> None:
    assert get_resource_io_wire_handler() is None


def test_register_then_get_returns_the_installed_handler() -> None:
    handler = _FakeResourceIOWireHandler()

    register_resource_io_wire_handler(handler)

    assert get_resource_io_wire_handler() is handler


def test_register_is_idempotent_and_overwrites_the_previous_handler() -> None:
    first = _FakeResourceIOWireHandler()
    second = _FakeResourceIOWireHandler()

    register_resource_io_wire_handler(first)
    register_resource_io_wire_handler(second)

    assert get_resource_io_wire_handler() is second


def test_discard_removes_the_installed_handler() -> None:
    register_resource_io_wire_handler(_FakeResourceIOWireHandler())

    discard_resource_io_wire_handler()

    assert get_resource_io_wire_handler() is None


def test_discard_is_idempotent_when_nothing_is_installed() -> None:
    discard_resource_io_wire_handler()
    discard_resource_io_wire_handler()

    assert get_resource_io_wire_handler() is None


def test_fake_handler_satisfies_the_runtime_checkable_protocol() -> None:
    handler: ResourceIOWireHandler = _FakeResourceIOWireHandler()

    assert isinstance(handler, ResourceIOWireHandler)


def test_resource_io_success_builds_a_result_only_outcome() -> None:
    outcome = resource_io_success({"ok": True})

    assert outcome.result == {"ok": True}
    assert outcome.error_code is None
    assert outcome.error_message is None


def test_resource_io_error_builds_an_error_only_outcome() -> None:
    outcome = resource_io_error(WebUIErrorCode.SOURCE_NOT_ALLOWED, "nope")

    assert outcome.result is None
    assert outcome.error_code is WebUIErrorCode.SOURCE_NOT_ALLOWED
    assert outcome.error_message == "nope"
