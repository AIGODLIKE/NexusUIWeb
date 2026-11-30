from __future__ import annotations

from dataclasses import replace
from itertools import permutations
from pathlib import Path
from typing import cast

import pytest

from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.session import WebSessionInfo
from nexus_web.runtime.webui.protocol import WebUIResourceRequest, WebUIResponse
from nexus_web.runtime.webui.resource import dispatch
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger, binding_from_session
from nexus_web.runtime.webui.resource.types import RESOURCE_DOCUMENT_MAX_BYTES, RESOURCE_MAX_BYTES, WebResourceIssue
from qa.tests.runtime.webui.resource._webui_resource_fixtures import _ledger, _session


def _publish(ledger: WebResourceLedger, session: WebSessionInfo, name: str) -> WebResourceIssue:
    def writer(path: Path) -> None:
        with path.open("wb") as stream:
            stream.truncate(RESOURCE_MAX_BYTES)

    return ledger.register_data_file(
        binding=binding_from_session(session),
        resource_id=name,
        kind="binary",
        mime="application/octet-stream",
        byte_length=RESOURCE_MAX_BYTES,
        writer=writer,
        ttl_seconds=1,
    )


def _url(session: WebSessionInfo, issue: WebResourceIssue) -> WebUIResponse:
    return dispatch.dispatch_webui_resource(
        session=session,
        request=WebUIResourceRequest(
            request_id="renew-resource",
            session_id=session.session_id,
            document_id=cast(str, session.document_id),
            method="resource.url",
            resource_id=None,
            resource_ref=issue.ref,
        ),
    ).response


def _manifests(ledger: WebResourceLedger) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in ledger.manifest_dir.iterdir()}


@pytest.mark.parametrize("order", tuple(permutations(range(3))))
def test_renewal_capacity_is_enforced_before_mutation_in_every_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, order: tuple[int, ...]
) -> None:
    now = 1000.0
    ledger = _ledger(tmp_path, clock=lambda: now)
    session = _session()
    binding = binding_from_session(session)
    issues = [_publish(ledger, session, name) for name in ("a", "b")]
    now = 1002.0
    issues.append(_publish(ledger, session, "c"))
    monkeypatch.setattr(dispatch, "get_web_resource_ledger", lambda: ledger)
    failures: list[int] = []
    for index in order:
        before_records = ledger._stored_records()
        before_manifests = _manifests(ledger)
        response = _url(session, issues[index])
        if response.error is not None:
            failures.append(index)
            assert response.error["code"] == "resource_not_available"
            assert response.error["message"] == "Web resource is not available."
            assert ledger._stored_records() == before_records
            assert _manifests(ledger) == before_manifests
        else:
            assert isinstance(response.result, dict)
            if index == 2:
                assert response.result["url"] == "nexus-web://resource/" + issues[index].token
        assert ledger._document_total_bytes(binding, excluding_resource_key="") <= RESOURCE_DOCUMENT_MAX_BYTES
        assert set(ledger.data_dir.iterdir()) == {issue.data_path for issue in issues}
        assert all(issue.data_path.stat().st_size == RESOURCE_MAX_BYTES for issue in issues)
        assert not tuple(ledger.tmp_dir.iterdir())
    assert len(failures) == 1
    rejected = issues[failures[0]]
    with pytest.raises(WebSessionError) as exc:
        ledger.signed_url_for_ref(binding=binding, ref=rejected.ref)
    assert exc.value.code is WebSessionErrorCode.RESOURCE_BUDGET_EXCEEDED
    assert ledger.revoke_resource(binding=binding, resource_id="c")
    retry = _url(session, rejected)
    assert retry.error is None
    assert isinstance(retry.result, dict)
    assert retry.result["url"] != "nexus-web://resource/" + rejected.token
    assert not rejected.manifest_path.exists()
    assert rejected.data_path.exists()
    assert ledger._document_total_bytes(binding, excluding_resource_key="") == RESOURCE_DOCUMENT_MAX_BYTES


def test_renewal_capacity_is_document_scoped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    ledger = _ledger(tmp_path, clock=lambda: now)
    session = _session()
    other = replace(session, document_id="other.document")
    first = _publish(ledger, session, "a")
    now = 1002.0
    other_first = _publish(ledger, other, "a")
    _publish(ledger, other, "b")
    monkeypatch.setattr(dispatch, "get_web_resource_ledger", lambda: ledger)
    response = _url(session, first)
    assert response.error is None
    assert ledger._document_total_bytes(binding_from_session(session), excluding_resource_key="") == RESOURCE_MAX_BYTES
    assert (
        ledger._document_total_bytes(binding_from_session(other), excluding_resource_key="")
        == RESOURCE_DOCUMENT_MAX_BYTES
    )
    other_response = _url(other, first)
    assert isinstance(other_response.result, dict)
    assert other_response.result["url"] == "nexus-web://resource/" + other_first.token
    assert isinstance(response.result, dict)
    assert response.result["url"] != other_response.result["url"]


@pytest.mark.parametrize("invalidate", ("replace", "groom"))
def test_renewal_does_not_revive_stale_or_groomed_references(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalidate: str
) -> None:
    now = 1000.0
    ledger = _ledger(tmp_path, clock=lambda: now)
    session = _session()
    first = _publish(ledger, session, "a")
    now = 1002.0
    if invalidate == "replace":
        _publish(ledger, session, "a")
    else:
        assert ledger.groom().expired_manifests_removed == 1
    before_records = ledger._stored_records()
    before_manifests = _manifests(ledger)
    monkeypatch.setattr(dispatch, "get_web_resource_ledger", lambda: ledger)
    response = _url(session, first)
    assert response.error is not None
    assert response.error["code"] == ("resync_required" if invalidate == "replace" else "resource_not_available")
    assert ledger._stored_records() == before_records
    assert _manifests(ledger) == before_manifests
    assert not first.data_path.exists()
    assert not first.manifest_path.exists()
    assert not tuple(ledger.tmp_dir.iterdir())
