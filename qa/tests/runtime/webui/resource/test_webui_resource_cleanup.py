from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.runtime.source import resource_resolver
from nexus_web.runtime.webui.resource import (
    issue as resource_issue_module,
)
from nexus_web.runtime.webui.resource import (
    ledger as ledger_module,
)
from nexus_web.runtime.webui.resource.ledger import (
    binding_from_session,
)
from qa.tests.runtime.webui.resource._webui_resource_fixtures import (
    _ledger,
    _session,
)


def test_expired_resources_do_not_count_against_document_budget(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    now = 1000.0

    def clock() -> float:
        return now

    binding = binding_from_session(_session(plugin_id="plugin.resource_expired_budget"))
    ledger = _ledger(tmp_path, clock=clock)
    monkeypatch.setattr(ledger_module, "RESOURCE_MAX_BYTES", 10)
    monkeypatch.setattr(ledger_module, "RESOURCE_DOCUMENT_MAX_BYTES", 4)
    ledger.register_bytes(
        binding=binding,
        resource_id="expired",
        kind="blob",
        mime="application/octet-stream",
        data=b"1234",
        ttl_seconds=1.0,
    )
    now = 1002.0

    issue = ledger.register_bytes(
        binding=binding,
        resource_id="fresh",
        kind="blob",
        mime="application/octet-stream",
        data=b"5678",
    )

    assert issue.ref.byte_length == 4


def test_session_cleanup_revokes_all_owned_manifests(tmp_path: Path) -> None:
    session = _session(plugin_id="plugin.resource_cleanup", client_key="client.resource_cleanup")
    ledger = _ledger(tmp_path)
    first = ledger.register_bytes(
        binding=binding_from_session(session),
        resource_id="first",
        kind="blob",
        mime="application/octet-stream",
        data=b"first",
    )
    second = ledger.register_bytes(
        binding=binding_from_session(session),
        resource_id="second",
        kind="blob",
        mime="application/octet-stream",
        data=b"second",
    )

    assert ledger.discard_session(session=session) == 2

    assert not first.manifest_path.exists()
    assert not first.data_path.exists()
    assert not second.manifest_path.exists()
    assert not second.data_path.exists()


def test_revoke_resource_retains_record_until_file_cleanup_succeeds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _session(plugin_id="plugin.resource_retry", client_key="client.resource_retry")
    ledger = _ledger(tmp_path)
    binding = binding_from_session(session)
    issue = ledger.register_bytes(
        binding=binding,
        resource_id="retry",
        kind="blob",
        mime="application/octet-stream",
        data=b"retry",
    )
    original_unlink = ledger_module.unlink_if_present
    failed_once = False

    def unlink_if_present(path: Path) -> None:
        nonlocal failed_once
        if not failed_once:
            failed_once = True
            raise OSError("resource file is temporarily locked")
        original_unlink(path)

    monkeypatch.setattr(ledger_module, "unlink_if_present", unlink_if_present)

    with pytest.raises(OSError, match="temporarily locked"):
        ledger.revoke_resource(binding=binding, resource_id="retry")

    assert ledger.stored_ref(binding=binding, resource_id="retry") == issue.ref
    assert ledger.revoke_resource(binding=binding, resource_id="retry") is True
    assert ledger.stored_ref(binding=binding, resource_id="retry") is None
    assert not issue.manifest_path.exists()
    assert not issue.data_path.exists()


def test_session_cleanup_continues_after_one_resource_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _session(plugin_id="plugin.resource_retry", client_key="client.resource_retry")
    ledger = _ledger(tmp_path)
    binding = binding_from_session(session)
    first = ledger.register_bytes(
        binding=binding,
        resource_id="first",
        kind="blob",
        mime="application/octet-stream",
        data=b"first",
    )
    second = ledger.register_bytes(
        binding=binding,
        resource_id="second",
        kind="blob",
        mime="application/octet-stream",
        data=b"second",
    )
    original_unlink = ledger_module.unlink_if_present
    failed_once = False

    def unlink_if_present(path: Path) -> None:
        nonlocal failed_once
        if path == first.manifest_path and not failed_once:
            failed_once = True
            raise OSError("first resource is temporarily locked")
        original_unlink(path)

    monkeypatch.setattr(ledger_module, "unlink_if_present", unlink_if_present)

    with pytest.raises(OSError, match="temporarily locked"):
        ledger.discard_session(session=session)

    assert ledger.stored_ref(binding=binding, resource_id="first") == first.ref
    assert ledger.stored_ref(binding=binding, resource_id="second") is None
    assert not second.manifest_path.exists()
    assert not second.data_path.exists()
    assert ledger.discard_session(session=session) == 1
    assert ledger.stored_ref(binding=binding, resource_id="first") is None


def test_grooming_removes_expired_manifests_and_orphan_files(tmp_path: Path) -> None:
    now = 1000.0

    def clock() -> float:
        return now

    session = _session(plugin_id="plugin.resource_groom", client_key="client.resource_groom")
    ledger = _ledger(tmp_path, clock=clock)
    issue = ledger.register_bytes(
        binding=binding_from_session(session),
        resource_id="expiring",
        kind="blob",
        mime="application/octet-stream",
        data=b"expired",
        ttl_seconds=1.0,
    )
    orphan = ledger.data_dir / "res_orphan.bin"
    orphan.write_bytes(b"orphan")
    os.utime(orphan, (now - 10.0, now - 10.0))
    temp = ledger.tmp_dir / "leftover.tmp"
    temp.write_bytes(b"tmp")
    os.utime(temp, (now - 10.0, now - 10.0))
    now = 1002.0

    report = ledger.groom(orphan_min_age_seconds=0)

    assert report.expired_manifests_removed == 1
    assert report.orphan_data_files_removed == 1
    assert report.temp_files_removed == 1
    assert not issue.manifest_path.exists()
    assert not issue.data_path.exists()
    assert not orphan.exists()
    assert not temp.exists()


@pytest.mark.parametrize(
    "payload",
    (
        pytest.param(b"\xff\xfe\xfa", id="invalid-utf8"),
        pytest.param(b"{", id="malformed-json"),
        pytest.param(("[" * 2000 + "]" * 2000).encode("ascii"), id="excessive-json-nesting"),
        pytest.param(b"9" * 5000, id="oversized-json-integer"),
    ),
)
def test_grooming_removes_unreadable_manifest(payload: bytes, tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    ledger._ensure_directories()
    manifest_path = ledger.manifest_dir / f"{'a' * 64}.json"
    manifest_path.write_bytes(payload)

    report = ledger.groom()

    assert report.manifests_scanned == 1
    assert report.invalid_manifests_removed == 1
    assert not manifest_path.exists()


def test_grooming_ignores_manifest_removed_before_read(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    ledger = _ledger(tmp_path)
    ledger._ensure_directories()
    manifest_path = ledger.manifest_dir / f"{'b' * 64}.json"
    manifest_path.write_text("{}", encoding="utf-8")
    original_read_text = Path.read_text

    def remove_before_read(
        path: Path,
        encoding: str | None = None,
        errors: str | None = None,
    ) -> str:
        if path == manifest_path:
            path.unlink()
        return original_read_text(path, encoding=encoding, errors=errors)

    monkeypatch.setattr(Path, "read_text", remove_before_read)

    report = ledger.groom()

    assert report.manifests_scanned == 1
    assert report.invalid_manifests_removed == 0
    assert not manifest_path.exists()


def test_grooming_rejects_manifest_data_filename_escape(tmp_path: Path) -> None:
    now = 1000.0

    def clock() -> float:
        return now

    ledger = _ledger(tmp_path, clock=clock)
    issue = ledger.register_bytes(
        binding=binding_from_session(_session(plugin_id="plugin.resource_manifest_escape")),
        resource_id="expiring",
        kind="blob",
        mime="application/octet-stream",
        data=b"expired",
        ttl_seconds=1.0,
    )
    outside = ledger.cache_root / "outside.txt"
    outside.write_bytes(b"keep")
    payload = json.loads(issue.manifest_path.read_text(encoding="utf-8"))
    payload["dataFileName"] = "../outside.txt"
    payload["expiresAtUnix"] = 1.0
    issue.manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    now = 1002.0

    report = ledger.groom(orphan_min_age_seconds=0)

    assert report.invalid_manifests_removed == 1
    assert outside.read_bytes() == b"keep"


def test_invalid_token_is_reported_as_missing_resource(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)

    with pytest.raises(WebSessionError) as exc:
        ledger.manifest_path_for_token("not-a-valid-resource-token")

    assert exc.value.code is WebSessionErrorCode.LOCAL_RESOURCE_MISSING


def test_manifest_publish_failure_cleans_published_data_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    ledger = _ledger(tmp_path)

    def fail_manifest_write(*_args: object, **_kwargs: object) -> None:
        raise OSError("manifest write failed")

    monkeypatch.setattr(resource_issue_module, "write_manifest_file", fail_manifest_write)

    with pytest.raises(OSError, match="manifest write failed"):
        ledger.register_bytes(
            binding=binding_from_session(_session(plugin_id="plugin.resource_publish_failure")),
            resource_id="blob",
            kind="blob",
            mime="application/octet-stream",
            data=b"payload",
        )

    assert tuple(ledger.data_dir.glob("res_*.bin")) == ()


def test_reserved_resource_roots_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(WebSessionError) as resource_exc:
        resource_resolver.register_web_resource_root(
            client_key="client.reserved",
            plugin_id="plugin.reserved",
            root_id="resource",
            root_path=tmp_path,
        )
    with pytest.raises(WebSessionError) as upload_exc:
        resource_resolver.register_web_resource_root(
            client_key="client.reserved",
            plugin_id="plugin.reserved",
            root_id="upload",
            root_path=tmp_path,
        )
    with pytest.raises(WebSessionError) as resource_case_exc:
        resource_resolver.register_web_resource_root(
            client_key="client.reserved",
            plugin_id="plugin.reserved",
            root_id="Resource",
            root_path=tmp_path,
        )
    with pytest.raises(WebSessionError) as upload_case_exc:
        resource_resolver.register_web_resource_root(
            client_key="client.reserved",
            plugin_id="plugin.reserved",
            root_id="Upload",
            root_path=tmp_path,
        )

    assert resource_exc.value.code is WebSessionErrorCode.INVALID_RESOURCE_ROOT
    assert upload_exc.value.code is WebSessionErrorCode.INVALID_RESOURCE_ROOT
    assert resource_case_exc.value.code is WebSessionErrorCode.INVALID_RESOURCE_ROOT
    assert upload_case_exc.value.code is WebSessionErrorCode.INVALID_RESOURCE_ROOT
