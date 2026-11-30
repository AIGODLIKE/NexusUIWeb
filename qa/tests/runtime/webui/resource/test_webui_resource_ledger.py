from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import cast

import pytest

from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.runtime.webui.protocol import WebUIResourceRequest
from nexus_web.runtime.webui.protocol_base import WebUIErrorCode
from nexus_web.runtime.webui.resource import (
    dispatch,
)
from nexus_web.runtime.webui.resource import (
    issue as resource_issue_module,
)
from nexus_web.runtime.webui.resource import (
    ledger as ledger_module,
)
from nexus_web.runtime.webui.resource.ledger import (
    WebResourceLedger,
    binding_from_session,
    resource_token_digest,
)
from qa.tests.runtime.webui.resource._webui_resource_fixtures import (
    _ledger,
    _session,
)


@pytest.mark.parametrize("linked_directory", ("cache", "manifests", "data", "tmp"))
@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink cache guard")
def test_ledger_rejects_symlinked_resource_cache_directories(
    tmp_path: Path,
    linked_directory: str,
) -> None:
    target = tmp_path / "outside"
    target.mkdir()
    cache_root = tmp_path / "resources"
    if linked_directory == "cache":
        cache_root.symlink_to(target, target_is_directory=True)
    else:
        cache_root.mkdir()
        (cache_root / linked_directory).symlink_to(target, target_is_directory=True)
    ledger = WebResourceLedger(cache_root=cache_root, store={})

    with pytest.raises(WebSessionError) as exc:
        ledger._ensure_directories()

    assert exc.value.code is WebSessionErrorCode.CORRUPT


@pytest.mark.parametrize("reparse_directory", ("cache", "manifests", "data", "tmp"))
def test_ledger_rejects_reparse_point_resource_cache_directories(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    reparse_directory: str,
) -> None:
    ledger = _ledger(tmp_path)
    reparse_path = {
        "cache": ledger.cache_root,
        "manifests": ledger.manifest_dir,
        "data": ledger.data_dir,
        "tmp": ledger.tmp_dir,
    }[reparse_directory]
    original_stat = Path.stat

    class _FakeReparseStat:
        st_mode = stat.S_IFDIR | 0o755
        st_file_attributes = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

    def fake_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == reparse_path:
            return cast(os.stat_result, _FakeReparseStat())
        return original_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fake_stat)

    with pytest.raises(WebSessionError) as exc:
        ledger._ensure_directories()

    assert exc.value.code is WebSessionErrorCode.CORRUPT


def test_ledger_publishes_data_then_token_hashed_manifest(tmp_path: Path) -> None:
    session = _session()
    ledger = _ledger(tmp_path)

    issue = ledger.register_bytes(
        binding=binding_from_session(session),
        resource_id="image.preview",
        kind="image",
        mime="image/png",
        data=b"PNGDATA",
        extra={"width": 1, "height": 1},
    )

    assert issue.ref.revision == 1
    assert issue.ref.byte_length == 7
    assert issue.data_path.read_bytes() == b"PNGDATA"
    assert issue.manifest_path.name == f"{resource_token_digest(issue.token)}.json"
    assert issue.token not in issue.manifest_path.read_text(encoding="utf-8")
    assert issue.token not in issue.data_path.name
    payload = json.loads(issue.manifest_path.read_text(encoding="utf-8"))
    assert payload["binding"]["pluginId"] == session.plugin_id
    assert payload["binding"]["sessionId"] == session.session_id
    assert payload["resource"]["resourceId"] == "image.preview"
    assert payload["dataFileName"] == issue.data_path.name


def test_ledger_rejects_extra_fields_that_override_resource_ref_contract(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)

    with pytest.raises(WebSessionError) as exc:
        ledger.register_bytes(
            binding=binding_from_session(_session()),
            resource_id="image.preview",
            kind="image",
            mime="image/png",
            data=b"PNGDATA",
            extra={"byteLength": 999},
        )

    assert exc.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST


def test_ledger_replaces_revision_and_revokes_old_manifest(tmp_path: Path) -> None:
    binding = binding_from_session(_session())
    ledger = _ledger(tmp_path)
    first = ledger.register_bytes(
        binding=binding,
        resource_id="image.preview",
        kind="image",
        mime="image/png",
        data=b"first",
    )
    second = ledger.register_bytes(
        binding=binding,
        resource_id="image.preview",
        kind="image",
        mime="image/png",
        data=b"second",
    )

    assert second.ref.revision == 2
    assert not first.manifest_path.exists()
    assert not first.data_path.exists()
    assert second.manifest_path.exists()
    assert second.data_path.read_bytes() == b"second"


def test_resource_replacement_rolls_back_when_old_cleanup_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_replace_retry"))
    ledger = _ledger(tmp_path)
    first = ledger.register_bytes(
        binding=binding,
        resource_id="image.preview",
        kind="image",
        mime="image/png",
        data=b"first",
    )
    original_unlink = ledger_module.unlink_if_present
    failed_once = False

    def unlink_if_present(path: Path) -> None:
        nonlocal failed_once
        if path == first.manifest_path and not failed_once:
            failed_once = True
            raise OSError("old manifest is temporarily locked")
        original_unlink(path)

    monkeypatch.setattr(ledger_module, "unlink_if_present", unlink_if_present)

    with pytest.raises(OSError, match="temporarily locked"):
        ledger.register_bytes(
            binding=binding,
            resource_id="image.preview",
            kind="image",
            mime="image/png",
            data=b"second",
        )

    assert ledger.stored_ref(binding=binding, resource_id="image.preview") == first.ref
    assert first.manifest_path.exists()
    assert first.data_path.exists()
    assert set(ledger.manifest_dir.iterdir()) == {first.manifest_path}
    assert set(ledger.data_dir.iterdir()) == {first.data_path}

    second = ledger.register_bytes(
        binding=binding,
        resource_id="image.preview",
        kind="image",
        mime="image/png",
        data=b"second",
    )

    assert second.ref.revision == 2
    assert ledger.stored_ref(binding=binding, resource_id="image.preview") == second.ref


def test_ledger_reuses_live_url_and_resigns_expired_token(tmp_path: Path) -> None:
    now = 1000.0

    def clock() -> float:
        return now

    binding = binding_from_session(_session(plugin_id="plugin.resource_resign"))
    ledger = _ledger(tmp_path, clock=clock)
    first = ledger.register_bytes(
        binding=binding,
        resource_id="image.preview",
        kind="image",
        mime="image/png",
        data=b"image",
        ttl_seconds=1.0,
    )

    live = ledger.signed_url_for_ref(binding=binding, ref=first.ref)
    assert live is not None
    assert live.token == first.token

    now = 1002.0
    refreshed = ledger.signed_url_for_ref(binding=binding, ref=first.ref)

    assert refreshed is not None
    assert refreshed.token != first.token
    assert refreshed.ref == first.ref
    assert refreshed.data_path == first.data_path
    assert refreshed.data_path.read_bytes() == b"image"
    assert not first.manifest_path.exists()
    assert refreshed.manifest_path.exists()


def test_missing_resource_data_retains_record_until_manifest_cleanup_succeeds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_missing_data"))
    ledger = _ledger(tmp_path)
    issue = ledger.register_bytes(
        binding=binding,
        resource_id="image.preview",
        kind="image",
        mime="image/png",
        data=b"image",
    )
    issue.data_path.unlink()
    original_unlink = ledger_module.unlink_if_present
    failed_once = False

    def unlink_if_present(path: Path) -> None:
        nonlocal failed_once
        if path == issue.manifest_path and not failed_once:
            failed_once = True
            raise OSError("manifest is temporarily locked")
        original_unlink(path)

    monkeypatch.setattr(ledger_module, "unlink_if_present", unlink_if_present)

    with pytest.raises(OSError, match="temporarily locked"):
        ledger.signed_url_for_ref(binding=binding, ref=issue.ref)

    assert ledger.stored_ref(binding=binding, resource_id="image.preview") == issue.ref
    assert issue.manifest_path.exists()
    assert ledger.signed_url_for_ref(binding=binding, ref=issue.ref) is None
    assert ledger.stored_ref(binding=binding, resource_id="image.preview") is None
    assert not issue.manifest_path.exists()


def test_resource_url_dispatch_hides_resign_write_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    now = 1000.0

    def clock() -> float:
        return now

    session = _session(plugin_id="plugin.resource_resign_failure", client_key="client.resource_resign_failure")
    ledger = _ledger(tmp_path, clock=clock)
    issue = ledger.register_bytes(
        binding=binding_from_session(session),
        resource_id="image.preview",
        kind="image",
        mime="image/png",
        data=b"image",
        ttl_seconds=1.0,
    )

    def fail_manifest_write(*_args: object, **_kwargs: object) -> None:
        raise OSError("manifest write failed")

    now = 1002.0
    monkeypatch.setattr(dispatch, "get_web_resource_ledger", lambda: ledger)
    monkeypatch.setattr(resource_issue_module, "write_manifest_file", fail_manifest_write)

    response = dispatch.dispatch_webui_resource(
        session=session,
        request=WebUIResourceRequest(
            request_id="request-resource-resign-failed",
            session_id=session.session_id,
            document_id=cast(str, session.document_id),
            method="resource.url",
            resource_id=None,
            resource_ref=issue.ref,
        ),
    ).response

    assert response.error is not None
    assert response.error["code"] == WebUIErrorCode.RESOURCE_NOT_AVAILABLE.value
