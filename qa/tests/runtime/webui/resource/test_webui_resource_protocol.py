from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.runtime.webui.protocol import WebUIResourceRequest
from nexus_web.runtime.webui.protocol_base import WebUIErrorCode, WebUIProtocolError
from nexus_web.runtime.webui.resource import (
    dispatch,
    manifest,
)
from nexus_web.runtime.webui.resource import (
    ledger as ledger_module,
)
from nexus_web.runtime.webui.resource.ledger import (
    RESOURCE_TOKEN_LENGTH,
    binding_from_session,
)
from nexus_web.runtime.webui.resource.protocol import parse_resource_ref, resource_ref_to_json
from qa.tests.runtime.webui.resource._webui_resource_fixtures import (
    _ledger,
    _session,
)


def test_resource_ref_requires_nested_shape() -> None:
    ref = parse_resource_ref(
        {
            "resourceId": "image.preview",
            "kind": "image",
            "mime": "image/png",
            "byteLength": 12,
            "revision": 1,
            "width": 2,
            "height": 2,
        }
    )

    assert ref.resource_id == "image.preview"
    assert resource_ref_to_json(ref) == {
        "resourceId": "image.preview",
        "kind": "image",
        "mime": "image/png",
        "byteLength": 12,
        "revision": 1,
        "width": 2,
        "height": 2,
    }
    with pytest.raises(WebUIProtocolError, match="revision"):
        parse_resource_ref(
            {
                "resourceId": "image.preview",
                "kind": "image",
                "mime": "image/png",
                "byteLength": 12,
            }
        )
    with pytest.raises(WebUIProtocolError, match="kind"):
        parse_resource_ref(
            {
                "resourceId": "image.preview",
                "kind": "Image",
                "mime": "image/png",
                "byteLength": 12,
                "revision": 1,
            }
        )
    with pytest.raises(WebUIProtocolError, match="mime"):
        parse_resource_ref(
            {
                "resourceId": "image.preview",
                "kind": "image",
                "mime": "image/ png",
                "byteLength": 12,
                "revision": 1,
            }
        )
    with pytest.raises(WebUIProtocolError, match="optional"):
        parse_resource_ref(
            {
                "resourceId": "image.preview",
                "kind": "image",
                "mime": "image/png",
                "byteLength": 12,
                "revision": 1,
                "__proto__": {},
            }
        )


def test_resource_token_uses_exact_32_random_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    requested: list[int] = []

    def token_bytes(size: int) -> bytes:
        requested.append(size)
        return b"\x11" * size

    monkeypatch.setattr(manifest.secrets, "token_bytes", token_bytes)

    token = ledger_module.new_resource_token()

    assert requested == [32]
    assert len(token) == RESOURCE_TOKEN_LENGTH
    assert "=" not in token
    assert "/" not in token
    assert "+" not in token


def test_resource_info_and_url_wire_dispatch_use_current_document_ledger(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    session = _session(plugin_id="plugin.resource_dispatch", client_key="client.resource_dispatch")
    ledger = _ledger(tmp_path)
    issue = ledger.register_bytes(
        binding=binding_from_session(session),
        resource_id="image.preview",
        kind="image",
        mime="image/png",
        data=b"PNGDATA",
    )
    monkeypatch.setattr(dispatch, "get_web_resource_ledger", lambda: ledger)

    info = dispatch.dispatch_webui_resource(
        session=session,
        request=WebUIResourceRequest(
            request_id="request-resource-info",
            session_id=session.session_id,
            document_id=cast(str, session.document_id),
            method="resource.info",
            resource_id="image.preview",
            resource_ref=None,
        ),
    ).response
    assert info.error is None
    assert info.result == {"resourceRef": resource_ref_to_json(issue.ref)}

    url = dispatch.dispatch_webui_resource(
        session=session,
        request=WebUIResourceRequest(
            request_id="request-resource-url",
            session_id=session.session_id,
            document_id=cast(str, session.document_id),
            method="resource.url",
            resource_id=None,
            resource_ref=issue.ref,
        ),
    ).response
    assert url.error is None
    result = cast(dict[str, object], url.result)
    assert result["resourceRef"] == resource_ref_to_json(issue.ref)
    assert isinstance(result["url"], str)
    assert result["url"].startswith("nexus-web://resource/")
    assert result["expiresAtUnix"] == issue.expires_at_unix


def test_resource_upload_dispatch_mints_one_shot_ticket(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    session = _session(
        plugin_id="plugin.resource_upload",
        client_key="client.resource_upload",
    )
    ledger = _ledger(tmp_path)
    monkeypatch.setattr(dispatch, "get_web_resource_ledger", lambda: ledger)

    response = dispatch.dispatch_webui_resource(
        session=session,
        request=WebUIResourceRequest(
            request_id="request-resource-upload",
            session_id=session.session_id,
            document_id=cast(str, session.document_id),
            method="resource.upload",
            resource_id=None,
            resource_ref=None,
            byte_length=7,
            mime="image/png",
        ),
    ).response

    assert response.error is None
    result = cast(dict[str, object], response.result)
    assert isinstance(result["resourceId"], str)
    assert isinstance(result["uploadUrl"], str)
    upload_url = result["uploadUrl"]
    assert upload_url.startswith("nexus-web://upload/")
    assert result["byteLength"] == 7
    assert result["mime"] == "image/png"
    token = upload_url.removeprefix("nexus-web://upload/")
    manifest = ledger.read_upload_manifest_for_token(token)
    assert manifest["direction"] == "upload"
    assert manifest["state"] == "pending"


def test_resource_upload_dispatch_accepts_trusted_local_document(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    session = _session(
        plugin_id="plugin.resource_upload_trusted_local", client_key="client.resource_upload_trusted_local"
    )
    ledger = _ledger(tmp_path)
    monkeypatch.setattr(dispatch, "get_web_resource_ledger", lambda: ledger)

    response = dispatch.dispatch_webui_resource(
        session=session,
        request=WebUIResourceRequest(
            request_id="request-resource-upload-trusted-local",
            session_id=session.session_id,
            document_id=cast(str, session.document_id),
            method="resource.upload",
            resource_id=None,
            resource_ref=None,
            byte_length=7,
            mime="image/png",
        ),
    ).response

    assert response.error is None
    result = cast(dict[str, object], response.result)
    assert isinstance(result["resourceId"], str)
    assert str(result["uploadUrl"]).startswith("nexus-web://upload/")
    assert result["byteLength"] == 7
    assert result["mime"] == "image/png"
    assert tuple(ledger.manifest_dir.glob("*.json"))


def test_resource_url_dispatch_reports_resync_for_stale_revision(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    session = _session(plugin_id="plugin.resource_resync", client_key="client.resource_resync")
    ledger = _ledger(tmp_path)
    issue = ledger.register_bytes(
        binding=binding_from_session(session),
        resource_id="image.preview",
        kind="image",
        mime="image/png",
        data=b"PNGDATA",
    )
    stale_ref = parse_resource_ref({**resource_ref_to_json(issue.ref), "revision": issue.ref.revision + 1})
    monkeypatch.setattr(dispatch, "get_web_resource_ledger", lambda: ledger)

    response = dispatch.dispatch_webui_resource(
        session=session,
        request=WebUIResourceRequest(
            request_id="request-resource-stale",
            session_id=session.session_id,
            document_id=cast(str, session.document_id),
            method="resource.url",
            resource_id=None,
            resource_ref=stale_ref,
        ),
    ).response

    assert response.error is not None
    assert response.error["code"] == WebUIErrorCode.RESYNC_REQUIRED.value


def test_resource_dispatch_uses_generic_unavailable_error_for_missing_or_ungranted(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    session = _session(plugin_id="plugin.resource_missing", client_key="client.resource_missing")
    ledger = _ledger(tmp_path)
    monkeypatch.setattr(dispatch, "get_web_resource_ledger", lambda: ledger)

    response = dispatch.dispatch_webui_resource(
        session=session,
        request=WebUIResourceRequest(
            request_id="request-resource-missing",
            session_id=session.session_id,
            document_id=cast(str, session.document_id),
            method="resource.info",
            resource_id="missing",
            resource_ref=None,
        ),
    ).response

    assert response.error is not None
    assert response.error["code"] == WebUIErrorCode.RESOURCE_NOT_AVAILABLE.value
    assert response.error["message"] == "Web resource is not available."


def test_ledger_rejects_resource_and_document_byte_budgets(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    session = _session(plugin_id="plugin.resource_budget", client_key="client.resource_budget")
    binding = binding_from_session(session)
    ledger = _ledger(tmp_path)
    monkeypatch.setattr(ledger_module, "RESOURCE_MAX_BYTES", 4)

    with pytest.raises(WebSessionError) as oversized:
        ledger.register_bytes(
            binding=binding,
            resource_id="oversized",
            kind="blob",
            mime="application/octet-stream",
            data=b"12345",
        )

    assert oversized.value.code is WebSessionErrorCode.RESOURCE_BUDGET_EXCEEDED
    monkeypatch.setattr(ledger_module, "RESOURCE_MAX_BYTES", 10)
    monkeypatch.setattr(ledger_module, "RESOURCE_DOCUMENT_MAX_BYTES", 7)
    ledger.register_bytes(
        binding=binding,
        resource_id="first",
        kind="blob",
        mime="application/octet-stream",
        data=b"1234",
    )
    with pytest.raises(WebSessionError) as total:
        ledger.register_bytes(
            binding=binding,
            resource_id="second",
            kind="blob",
            mime="application/octet-stream",
            data=b"5678",
        )

    assert total.value.code is WebSessionErrorCode.RESOURCE_BUDGET_EXCEEDED


@pytest.mark.parametrize(
    ("mime", "current_url", "allowed"),
    [
        ("video/webm", "http://local-" + "1" * 32 + "." + "2" * 32 + ".localhost/index.html", True),
        ("image/png", "http://local-" + "1" * 32 + "." + "2" * 32 + ".localhost/index.html", False),
        ("video/webm", "file:///tmp/index.html", False),
        ("video/webm", "https://example.test/index.html", False),
    ],
)
def test_media_url_retains_authorization_and_expiry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mime: str, current_url: str, allowed: bool
) -> None:
    from dataclasses import replace

    session = replace(_session(plugin_id="plugin.media", client_key="client.media"), current_url=current_url)
    ledger = _ledger(tmp_path)
    issue = ledger.register_bytes(
        binding=binding_from_session(session), resource_id="video", kind="bytes", mime=mime, data=b"video"
    )
    monkeypatch.setattr(dispatch, "get_web_resource_ledger", lambda: ledger)
    request = WebUIResourceRequest(
        request_id="media-url",
        session_id=session.session_id,
        document_id=cast(str, session.document_id),
        method="resource.url",
        resource_id=None,
        resource_ref=issue.ref,
        mode="media",
    )
    response = dispatch.dispatch_webui_resource(session=session, request=request).response
    if not allowed:
        assert response.error is not None
        return
    assert response.error is None
    assert isinstance(response.result, dict)
    assert response.result["url"] == current_url.rsplit("/", 1)[0] + "/.nexus-web/media/" + issue.token
    assert response.result["expiresAtUnix"] == issue.expires_at_unix
    ordinary = dispatch.dispatch_webui_resource(session=session, request=replace(request, mode="default")).response
    assert isinstance(ordinary.result, dict)
    assert ordinary.result["url"] == "nexus-web://resource/" + issue.token
    ledger.revoke_resource(binding=binding_from_session(session), resource_id="video")
    assert dispatch.dispatch_webui_resource(session=session, request=request).response.error is not None


@pytest.mark.parametrize("mode", [None, 1, "other", [], {}])
def test_resource_url_rejects_invalid_modes(mode: object) -> None:
    from nexus_web.contracts.json import JSONValue
    from nexus_web.runtime.webui.protocol import WebUIRequest, parse_resource_request

    envelope = WebUIRequest(
        request_id="mode",
        session_id="session",
        document_id="document",
        channel="resource",
        method="resource.url",
        payload=None,
    )
    payload: JSONValue = {
        "resourceRef": {"resourceId": "video", "kind": "binary", "mime": "video/webm", "byteLength": 1, "revision": 1},
        "mode": cast(JSONValue, mode),
    }
    with pytest.raises(WebUIProtocolError, match="mode"):
        parse_resource_request(payload, envelope)
