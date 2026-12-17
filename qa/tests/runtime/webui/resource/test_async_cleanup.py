from __future__ import annotations

import threading
from pathlib import Path

import pytest

from nexus_web.runtime.webui.resource.async_cleanup import (
    AsyncResourceFileCleaner,
    flush_async_resource_cleanup,
)
from nexus_web.runtime.webui.resource.ledger import binding_from_session
from qa.tests.runtime.webui.resource._webui_resource_fixtures import _ledger, _session


def test_async_discard_revokes_memory_immediately_and_deletes_manifest_before_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _session(plugin_id="plugin.async_cleanup", client_key="client.async_cleanup")
    ledger = _ledger(tmp_path)
    issue = ledger.register_bytes(
        binding=binding_from_session(session),
        resource_id="video",
        kind="binary",
        mime="video/mp4",
        data=b"video-bytes",
    )
    deletion_order: list[str] = []
    gate = threading.Event()

    def tracking_unlink(path: Path) -> None:
        gate.wait(timeout=2.0)
        deletion_order.append(path.suffix)
        path.unlink(missing_ok=True)

    cleaner = AsyncResourceFileCleaner(unlink_fn=tracking_unlink, sleep_fn=lambda _d: None)
    monkeypatch.setattr("nexus_web.runtime.webui.resource.ledger.enqueue_resource_file_deletions", cleaner.enqueue)

    removed = ledger.discard_session(session=session, async_unlink=True)

    # Host in-memory revocation happens immediately without waiting for disk unlink.
    assert removed == 1
    assert ledger.stored_ref(binding=binding_from_session(session), resource_id="video") is None
    assert issue.manifest_path.exists()
    assert issue.data_path.exists()

    gate.set()
    assert cleaner.flush(timeout_seconds=2.0) is True
    assert deletion_order == [".json", ".bin"]
    assert not issue.manifest_path.exists()
    assert not issue.data_path.exists()


def test_async_cleaner_retries_windows_sharing_violation_and_succeeds(tmp_path: Path) -> None:
    target = tmp_path / "locked.json"
    target.write_text("{}", encoding="utf-8")
    attempts = 0
    sleeps: list[float] = []

    def flaky_unlink(path: Path) -> None:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise PermissionError("sharing violation")
        path.unlink()

    cleaner = AsyncResourceFileCleaner(
        unlink_fn=flaky_unlink,
        sleep_fn=sleeps.append,
        retry_delays=(0.05, 0.15, 0.4),
    )
    cleaner.enqueue((target,))
    assert cleaner.flush(timeout_seconds=2.0) is True
    assert attempts == 3
    assert sleeps == [0.05, 0.15]
    assert not target.exists()


def test_async_cleaner_survives_exhausted_lock_without_crashing_worker(tmp_path: Path) -> None:
    locked = tmp_path / "stuck.bin"
    normal = tmp_path / "ok.bin"
    locked.write_bytes(b"1")
    normal.write_bytes(b"2")

    def selective_unlink(path: Path) -> None:
        if path == locked:
            raise PermissionError("still locked")
        path.unlink()

    cleaner = AsyncResourceFileCleaner(
        unlink_fn=selective_unlink,
        sleep_fn=lambda _d: None,
        retry_delays=(0.01, 0.02),
    )
    cleaner.enqueue((locked, normal))
    assert cleaner.flush(timeout_seconds=2.0) is True
    assert locked.exists()
    assert not normal.exists()


def test_async_discard_does_not_race_with_groom(tmp_path: Path) -> None:
    session = _session(plugin_id="plugin.async_groom", client_key="client.async_groom")
    ledger = _ledger(tmp_path)
    issue = ledger.register_bytes(
        binding=binding_from_session(session),
        resource_id="img",
        kind="image",
        mime="image/png",
        data=b"\x89PNG\r\n\x1a\n",
    )

    assert ledger.discard_session(session=session, async_unlink=True) == 1
    report = ledger.groom()
    assert flush_async_resource_cleanup(timeout_seconds=2.0) is True
    assert report.invalid_manifests_removed == 0
    assert not issue.manifest_path.exists()
    assert not issue.data_path.exists()
