"""Unit tests for runtime/webui/resource/io_protocol.py and its wiring into protocol.py."""

from __future__ import annotations

import pytest

from nexus_web.contracts.json import JSONValue
from nexus_web.runtime.webui.protocol import (
    WEBUI_REQUEST_METHODS,
    WEBUI_RESOURCE_IO_METHODS,
    WebUIRequest,
    parse_resource_io_request,
    parse_webui_request,
)
from nexus_web.runtime.webui.protocol_base import WebUIProtocolError


def test_all_eight_methods_are_declared() -> None:
    assert sorted(WEBUI_RESOURCE_IO_METHODS) == [
        "resource.cancelOperation",
        "resource.commitSaveResource",
        "resource.commitSaveResources",
        "resource.importDirectory",
        "resource.pickFiles",
        "resource.pickSaveDirectory",
        "resource.pickSaveTarget",
        "resource.reportImport",
    ]


def test_every_resource_io_method_is_in_the_resource_channel_allowlist() -> None:
    for method in WEBUI_RESOURCE_IO_METHODS:
        assert ("resource", method) in WEBUI_REQUEST_METHODS


def test_parse_webui_request_accepts_each_resource_io_method() -> None:
    for method in WEBUI_RESOURCE_IO_METHODS:
        envelope = _envelope_payload(method, _payload_for(method))

        request = parse_webui_request(envelope)

        assert request.method == method
        assert request.channel == "resource"


def test_parse_webui_request_still_rejects_an_unknown_resource_method() -> None:
    with pytest.raises(WebUIProtocolError):
        parse_webui_request(_envelope_payload("resource.bogus", None))


def test_parse_resource_io_request_rejects_a_non_resource_io_method() -> None:
    request = _request("resource.info")

    with pytest.raises(WebUIProtocolError):
        parse_resource_io_request({}, request)


def test_pick_files_parses_filter_glob_initial_path_and_multiple() -> None:
    request = _request("resource.pickFiles")

    parsed = parse_resource_io_request({"filterGlob": "*.png", "initialPath": "/tmp", "multiple": False}, request)

    assert parsed.filter_glob == "*.png"
    assert parsed.initial_path == "/tmp"
    assert parsed.multiple is False

    parsed_multi = parse_resource_io_request({"multiple": True}, request)
    assert parsed_multi.multiple is True


def test_pick_files_defaults_are_empty_string_none_and_multiple_true() -> None:
    request = _request("resource.pickFiles")

    parsed = parse_resource_io_request({}, request)

    assert parsed.filter_glob == ""
    assert parsed.initial_path is None
    assert parsed.multiple is True


@pytest.mark.parametrize("bad_multiple", ["false", "true", 0, 1, None, [], {}])
def test_pick_files_rejects_non_boolean_multiple(bad_multiple: JSONValue) -> None:
    request = _request("resource.pickFiles")

    with pytest.raises(WebUIProtocolError):
        parse_resource_io_request({"multiple": bad_multiple}, request)


def test_import_directory_parses_initial_path() -> None:
    request = _request("resource.importDirectory")

    parsed = parse_resource_io_request({"initialPath": "/tmp/import"}, request)

    assert parsed.initial_path == "/tmp/import"


def test_pick_save_target_parses_filter_glob_initial_path_and_suggested_name() -> None:
    request = _request("resource.pickSaveTarget")

    parsed = parse_resource_io_request(
        {"filterGlob": "*.json", "initialPath": "/tmp", "suggestedName": "export.json"}, request
    )

    assert parsed.filter_glob == "*.json"
    assert parsed.initial_path == "/tmp"
    assert parsed.suggested_name == "export.json"


def test_pick_save_directory_parses_initial_path() -> None:
    request = _request("resource.pickSaveDirectory")

    parsed = parse_resource_io_request({"initialPath": "/tmp/export"}, request)

    assert parsed.initial_path == "/tmp/export"


def test_commit_save_resource_parses_one_item_and_defaults_conflict_policy() -> None:
    request = _request("resource.commitSaveResource")

    parsed = parse_resource_io_request({"destinationId": "dest_1", "resourceId": "external.1"}, request)

    assert len(parsed.commit_items) == 1
    item = parsed.commit_items[0]
    assert item.destination_id == "dest_1"
    assert item.resource_id == "external.1"
    assert item.on_conflict == "confirm"
    assert item.suggested_name is None


def test_commit_save_resource_requires_destination_and_resource_id() -> None:
    request = _request("resource.commitSaveResource")

    with pytest.raises(WebUIProtocolError):
        parse_resource_io_request({"resourceId": "external.1"}, request)
    with pytest.raises(WebUIProtocolError):
        parse_resource_io_request({"destinationId": "dest_1"}, request)


def test_commit_save_resource_rejects_an_invalid_conflict_policy() -> None:
    request = _request("resource.commitSaveResource")

    with pytest.raises(WebUIProtocolError):
        parse_resource_io_request(
            {"destinationId": "dest_1", "resourceId": "external.1", "onConflict": "bogus"}, request
        )


def test_commit_save_resources_parses_multiple_items() -> None:
    request = _request("resource.commitSaveResources")

    parsed = parse_resource_io_request(
        {
            "items": [
                {"destinationId": "dest_1", "resourceId": "external.1", "onConflict": "overwrite"},
                {"destinationId": "dest_2", "resourceId": "external.2"},
            ]
        },
        request,
    )

    assert len(parsed.commit_items) == 2
    assert parsed.commit_items[0].on_conflict == "overwrite"
    assert parsed.commit_items[1].on_conflict == "confirm"


def test_commit_save_resources_rejects_an_empty_items_array() -> None:
    request = _request("resource.commitSaveResources")

    with pytest.raises(WebUIProtocolError):
        parse_resource_io_request({"items": []}, request)


def test_cancel_operation_requires_operation_id() -> None:
    request = _request("resource.cancelOperation")

    with pytest.raises(WebUIProtocolError):
        parse_resource_io_request({}, request)
    parsed = parse_resource_io_request({"operationId": "op_1"}, request)
    assert parsed.operation_id == "op_1"


def test_report_import_parses_multiple_records() -> None:
    request = _request("resource.reportImport")

    parsed = parse_resource_io_request(
        {
            "records": [
                {
                    "importId": "import_1",
                    "traceId": "import_1",
                    "receipt": "resource_loaded",
                    "itemIds": ["item_1", "item_2"],
                    "ok": True,
                },
                {
                    "importId": "import_1",
                    "traceId": "import_1",
                    "receipt": "failed",
                    "itemIds": ["item_3"],
                    "ok": False,
                    "error": "adapter_failed",
                },
            ]
        },
        request,
    )

    assert len(parsed.import_records) == 2
    assert parsed.import_records[0].item_ids == ("item_1", "item_2")
    assert parsed.import_records[0].message is None
    assert parsed.import_records[1].error == "adapter_failed"


def test_report_import_deduplicates_item_ids_in_first_seen_order() -> None:
    request = _request("resource.reportImport")

    parsed = parse_resource_io_request(
        {
            "records": [
                {
                    "importId": "import_1",
                    "traceId": "import_1",
                    "receipt": "resource_loaded",
                    "itemIds": ["item_1", "item_2", "item_1"],
                    "ok": True,
                }
            ]
        },
        request,
    )

    assert parsed.import_records[0].item_ids == ("item_1", "item_2")


def test_report_import_rejects_an_unknown_receipt_kind() -> None:
    request = _request("resource.reportImport")

    with pytest.raises(WebUIProtocolError):
        parse_resource_io_request(
            {"records": [{"importId": "i", "traceId": "i", "receipt": "bogus", "itemIds": ["a"], "ok": True}]},
            request,
        )


def test_report_import_rejects_empty_records_and_empty_item_ids() -> None:
    request = _request("resource.reportImport")

    with pytest.raises(WebUIProtocolError):
        parse_resource_io_request({"records": []}, request)
    with pytest.raises(WebUIProtocolError):
        parse_resource_io_request(
            {"records": [{"importId": "i", "traceId": "i", "receipt": "failed", "itemIds": [], "ok": False}]},
            request,
        )


def _request(method: str) -> WebUIRequest:
    return WebUIRequest(
        request_id="request-1",
        session_id="session-1",
        document_id="document-1",
        channel="resource",
        method=method,
        payload=None,
    )


def _envelope_payload(method: str, payload: JSONValue) -> dict[str, JSONValue]:
    return {
        "protocolVersion": 1,
        "messageType": "request",
        "channel": "resource",
        "method": method,
        "requestId": "request-1",
        "sessionId": "session-1",
        "documentId": "document-1",
        "payload": payload,
    }


def _payload_for(method: str) -> JSONValue:
    if method == "resource.commitSaveResource":
        return {"destinationId": "dest_1", "resourceId": "external.1"}
    if method == "resource.commitSaveResources":
        return {"items": [{"destinationId": "dest_1", "resourceId": "external.1"}]}
    if method == "resource.cancelOperation":
        return {"operationId": "op_1"}
    if method == "resource.reportImport":
        return {
            "records": [
                {
                    "importId": "import_1",
                    "traceId": "import_1",
                    "receipt": "resource_loaded",
                    "itemIds": ["item_1"],
                    "ok": True,
                }
            ]
        }
    return {}
