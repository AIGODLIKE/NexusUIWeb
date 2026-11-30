from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.runtime.webui.action import resource_scope
from nexus_web.runtime.webui.protocol_base import WebUIErrorCode, WebUIProtocolError
from nexus_web.runtime.webui.resource import (
    manifest,
    upload_ledger,
)
from nexus_web.runtime.webui.resource.ledger import (
    WebResourceLedger,
    binding_from_session,
)
from nexus_web.runtime.webui.resource.types import WebResourceUploadRecord
from qa.tests.runtime.webui.resource._webui_resource_fixtures import (
    _ledger,
    _session,
)


def test_ledger_upload_tickets_are_schema_isolated_and_count_pending_budget(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_upload_budget"))
    ledger = _ledger(tmp_path)
    monkeypatch.setattr(upload_ledger, "RESOURCE_UPLOAD_MAX_BYTES", 10)
    monkeypatch.setattr(upload_ledger, "RESOURCE_UPLOAD_DOCUMENT_MAX_BYTES", 8)

    first = ledger.issue_upload(binding=binding, byte_length=4, mime="image/png")
    second = ledger.issue_upload(binding=binding, byte_length=4, mime="image/png")

    assert first.resource_id != second.resource_id
    first_payload = json.loads(first.manifest_path.read_text(encoding="utf-8"))
    assert first_payload["direction"] == "upload"
    assert first_payload["state"] == "pending"
    assert "resource" not in first_payload
    with pytest.raises(WebSessionError) as oversized:
        ledger.issue_upload(binding=binding, byte_length=11, mime="image/png")
    with pytest.raises(WebSessionError) as total:
        ledger.issue_upload(binding=binding, byte_length=1, mime="image/png")

    assert oversized.value.code is WebSessionErrorCode.RESOURCE_BUDGET_EXCEEDED
    assert total.value.code is WebSessionErrorCode.RESOURCE_BUDGET_EXCEEDED


def test_upload_manifest_validation_rejects_tampered_limits(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_upload_manifest_limits"))
    ledger = _ledger(tmp_path)
    monkeypatch.setattr(manifest, "RESOURCE_UPLOAD_MAX_BYTES", 4)
    issue = ledger.issue_upload(binding=binding, byte_length=4, mime="image/png")
    payload = json.loads(issue.manifest_path.read_text(encoding="utf-8"))
    payload["byteLength"] = 5
    issue.manifest_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(WebSessionError) as exc:
        ledger.read_upload_manifest_for_token(issue.token)

    assert exc.value.code is WebSessionErrorCode.CORRUPT


def test_expired_upload_tickets_release_pending_document_budget(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    now = 1000.0

    def clock() -> float:
        return now

    binding = binding_from_session(_session(plugin_id="plugin.resource_upload_expired_budget"))
    ledger = _ledger(tmp_path, clock=clock)
    monkeypatch.setattr(upload_ledger, "RESOURCE_UPLOAD_MAX_BYTES", 4)
    monkeypatch.setattr(upload_ledger, "RESOURCE_UPLOAD_DOCUMENT_MAX_BYTES", 4)
    expired = ledger.issue_upload(binding=binding, byte_length=4, mime="image/png", ttl_seconds=1.0)
    now = 1002.0

    fresh = ledger.issue_upload(binding=binding, byte_length=4, mime="image/png")

    assert fresh.resource_id != expired.resource_id


def test_action_resource_scope_takes_uploaded_file_once_and_cleans(tmp_path: Path) -> None:
    session = _session(plugin_id="plugin.resource_take", client_key="client.resource_take")
    binding = binding_from_session(session)
    ledger = _ledger(tmp_path)
    issue = ledger.issue_upload(binding=binding, byte_length=7, mime="image/png")
    issue.data_path.write_bytes(b"PNGDATA")
    issue.manifest_path.unlink()
    scope = resource_scope.WebUIActionResourceScope(
        plugin_id=session.plugin_id,
        client_key=session.client_key,
        session_id=session.session_id,
        document_id=cast(str, session.document_id),
        surface_id=session.surface_id,
        browser_state_key=session.browser_state_key,
        connection_epoch=session.connection_epoch,
        window_key=session.window_key,
        allow_take=True,
        ledger=ledger,
    )

    taken = scope.take(issue.resource_id)

    assert taken.resource_id == issue.resource_id
    assert taken.path.suffix == ".png"
    assert taken.path.read_bytes() == b"PNGDATA"
    assert taken.mime == "image/png"
    assert taken.byte_length == 7
    with pytest.raises(WebUIProtocolError) as repeated:
        scope.take(issue.resource_id)
    assert repeated.value.code is WebUIErrorCode.RESOURCE_NOT_AVAILABLE
    assert issue.data_path.exists()
    scope.cleanup()
    assert not taken.path.exists()
    assert not issue.data_path.exists()
    with pytest.raises(WebUIProtocolError) as closed:
        scope.take(issue.resource_id)
    assert closed.value.code is WebUIErrorCode.SESSION_CLOSED


def test_action_resource_scope_returns_image_extension_link_and_cleans_both(tmp_path: Path) -> None:
    session = _session(plugin_id="plugin.resource_take_link", client_key="client.resource_take_link")
    binding = binding_from_session(session)
    ledger = _ledger(tmp_path)
    issue = ledger.issue_upload(binding=binding, byte_length=7, mime="image/png")
    issue.data_path.write_bytes(b"PNGDATA")
    issue.manifest_path.unlink()
    scope = resource_scope.WebUIActionResourceScope(
        plugin_id=session.plugin_id,
        client_key=session.client_key,
        session_id=session.session_id,
        document_id=cast(str, session.document_id),
        surface_id=session.surface_id,
        browser_state_key=session.browser_state_key,
        connection_epoch=session.connection_epoch,
        window_key=session.window_key,
        allow_take=True,
        ledger=ledger,
    )

    taken = scope.take(issue.resource_id)

    assert taken.path != issue.data_path
    assert taken.path.suffix == ".png"
    assert taken.path.read_bytes() == b"PNGDATA"
    assert issue.data_path.exists()
    scope.cleanup()
    assert not taken.path.exists()
    assert not issue.data_path.exists()


def test_action_resource_scope_denies_take_without_write_permission(tmp_path: Path) -> None:
    session = _session(plugin_id="plugin.resource_take_permission", client_key="client.resource_take_permission")
    binding = binding_from_session(session)
    ledger = _ledger(tmp_path)
    issue = ledger.issue_upload(binding=binding, byte_length=7, mime="image/png")
    issue.data_path.write_bytes(b"PNGDATA")
    issue.manifest_path.unlink()
    scope = resource_scope.WebUIActionResourceScope(
        plugin_id=session.plugin_id,
        client_key=session.client_key,
        session_id=session.session_id,
        document_id=cast(str, session.document_id),
        surface_id=session.surface_id,
        browser_state_key=session.browser_state_key,
        connection_epoch=session.connection_epoch,
        window_key=session.window_key,
        ledger=ledger,
    )

    with pytest.raises(WebUIProtocolError) as exc_info:
        scope.take(issue.resource_id)

    assert exc_info.value.code is WebUIErrorCode.PERMISSION_DENIED
    assert issue.data_path.exists()


def test_take_uploaded_resource_rejects_cross_window_resource_id_reuse(tmp_path: Path) -> None:
    binding = binding_from_session(
        _session(plugin_id="plugin.resource_cross_window", client_key="client.resource_cross_window")
    )
    ledger = _ledger(tmp_path)
    issue = ledger.issue_upload(binding=binding, byte_length=7, mime="image/png")
    issue.data_path.write_bytes(b"PNGDATA")
    issue.manifest_path.unlink()
    other_window_binding = replace(binding, window_key="secondary")

    with pytest.raises(WebUIProtocolError) as exc_info:
        resource_scope.take_uploaded_resource(
            ledger=ledger,
            binding=other_window_binding,
            resource_id=issue.resource_id,
        )

    assert exc_info.value.code is WebUIErrorCode.RESOURCE_NOT_AVAILABLE
    assert issue.data_path.exists()


def test_take_uploaded_resource_rejects_pending_or_mismatched_file(tmp_path: Path) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_take_reject"))
    ledger = _ledger(tmp_path)
    pending = ledger.issue_upload(binding=binding, byte_length=4, mime="image/png")

    with pytest.raises(WebUIProtocolError) as pending_exc:
        resource_scope.take_uploaded_resource(
            ledger=ledger,
            binding=binding,
            resource_id=pending.resource_id,
        )

    assert pending_exc.value.code is WebUIErrorCode.RESOURCE_NOT_AVAILABLE
    assert pending.manifest_path.exists()
    mismatch = ledger.issue_upload(binding=binding, byte_length=4, mime="image/png")
    mismatch.manifest_path.unlink()
    mismatch.data_path.write_bytes(b"bad")
    with pytest.raises(WebUIProtocolError) as mismatch_exc:
        resource_scope.take_uploaded_resource(
            ledger=ledger,
            binding=binding,
            resource_id=mismatch.resource_id,
        )

    assert mismatch_exc.value.code is WebUIErrorCode.RESOURCE_NOT_AVAILABLE
    assert not mismatch.data_path.exists()
    directory = ledger.issue_upload(binding=binding, byte_length=4, mime="image/png")
    directory.manifest_path.unlink()
    directory.data_path.mkdir()
    with pytest.raises(WebUIProtocolError) as directory_exc:
        resource_scope.take_uploaded_resource(
            ledger=ledger,
            binding=binding,
            resource_id=directory.resource_id,
        )

    assert directory_exc.value.code is WebUIErrorCode.RESOURCE_NOT_AVAILABLE


def test_take_uploaded_resource_hides_data_stat_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_take_stat_failure"))
    ledger = _ledger(tmp_path)
    issue = ledger.issue_upload(binding=binding, byte_length=4, mime="image/png")
    issue.manifest_path.unlink()
    issue.data_path.write_bytes(b"data")
    original_stat = Path.stat

    def failing_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == issue.data_path:
            raise OSError("stat failed")
        return original_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", failing_stat)

    with pytest.raises(WebUIProtocolError) as exc_info:
        resource_scope.take_uploaded_resource(
            ledger=ledger,
            binding=binding,
            resource_id=issue.resource_id,
        )

    assert exc_info.value.code is WebUIErrorCode.RESOURCE_NOT_AVAILABLE


def test_unavailable_upload_retains_record_when_file_cleanup_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_take_cleanup_failure"))
    ledger = _ledger(tmp_path)
    issue = ledger.issue_upload(binding=binding, byte_length=4, mime="image/png")
    issue.manifest_path.unlink()
    issue.data_path.write_bytes(b"bad")
    original_delete = WebResourceLedger._delete_upload_record_files
    failed_once = False

    def delete_upload_record_files(self: WebResourceLedger, record: WebResourceUploadRecord) -> None:
        nonlocal failed_once
        if self is ledger and not failed_once:
            failed_once = True
            raise OSError("upload data is temporarily locked")
        original_delete(self, record)

    monkeypatch.setattr(WebResourceLedger, "_delete_upload_record_files", delete_upload_record_files)

    with pytest.raises(WebUIProtocolError) as first_exc:
        resource_scope.take_uploaded_resource(
            ledger=ledger,
            binding=binding,
            resource_id=issue.resource_id,
        )

    assert first_exc.value.code is WebUIErrorCode.RESOURCE_NOT_AVAILABLE
    resource_key_value = manifest.resource_key(binding=binding, resource_id=issue.resource_id)
    assert ledger._stored_record(resource_key_value) is not None
    assert issue.data_path.exists()

    with pytest.raises(WebUIProtocolError) as second_exc:
        resource_scope.take_uploaded_resource(
            ledger=ledger,
            binding=binding,
            resource_id=issue.resource_id,
        )

    assert second_exc.value.code is WebUIErrorCode.RESOURCE_NOT_AVAILABLE
    assert ledger._stored_record(resource_key_value) is None
    assert not issue.data_path.exists()
