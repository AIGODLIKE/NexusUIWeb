"""Unit tests for host/resource_io/export.py."""

from __future__ import annotations

import errno
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect
from nexus_web.host.resource_io import export as export_module
from nexus_web.host.resource_io.errors import ResourceIOOperationCode
from nexus_web.host.resource_io.export import (
    IncrementalSaveCommit,
    SaveCommitPlan,
    SaveNameConflictPolicy,
    discard_plan_source,
    plan_save_commit_with_ticket,
)
from nexus_web.host.resource_io.operations import ResourceOperationBinding
from nexus_web.host.resource_io.tickets import DestinationKind, DestinationTicketRegistry
from nexus_web.runtime.webui.protocol_base import WebUIErrorCode, WebUIProtocolError
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger, binding_from_session


@dataclass(slots=True)
class _Fixture:
    session: WebSessionInfo
    ledger: WebResourceLedger
    tickets: DestinationTicketRegistry
    resource_id: str
    destination_id: str
    real_path: Path
    data: bytes


def test_plan_save_commit_keeps_a_selected_name_without_extension(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export", existing=False)

    plan = _plan(fixture, suggested_name="suggested.png")

    assert plan.file_name == "export"
    assert plan.target_real_path == fixture.real_path


@pytest.mark.parametrize("policy,existing", [("overwrite", True), ("error", False), ("error", True)])
def test_long_selected_save_name_protects_the_truncated_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: SaveNameConflictPolicy, existing: bool
) -> None:
    prefix = "a" * 128
    target_name = f"{prefix}-chosen.png"
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name=target_name, existing=existing)
    decoy = fixture.real_path.with_name(f"{prefix}.png")
    decoy.write_bytes(b"unrelated-file")

    plan = _plan(fixture, on_conflict=policy)

    assert plan.target_real_path == fixture.real_path
    assert plan.file_name == target_name
    if policy == "error" and existing:
        assert plan.blocked_by_conflict
        discard_plan_source(plan)
        assert fixture.real_path.read_bytes() == b"pre-existing-content"
    else:
        result = _finish_commit(plan)
        assert result.ok
        assert result.written_path == fixture.real_path
        assert fixture.real_path.read_bytes() == fixture.data
    assert decoy.read_bytes() == b"unrelated-file"


def test_plan_save_commit_keeps_the_extension_the_user_typed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/jpeg", target_name="export.jpeg", existing=False)

    plan = _plan(fixture)

    assert plan.file_name == "export.jpeg"


def test_plan_save_commit_keeps_a_conflicting_extension(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Zero-limit: the save-dialog name wins even when its extension does not
    match the content mime; export never rejects on file type."""

    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.txt", existing=False)

    plan = _plan(fixture)

    assert plan.file_name == "export.txt"
    assert plan.target_real_path == fixture.real_path.parent / "export.txt"


def test_plan_save_commit_confirm_policy_pauses_on_conflict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=True)

    plan = _plan(fixture, on_conflict="confirm")

    assert plan.name_conflict is True
    assert plan.needs_confirmation is True
    assert plan.blocked_by_conflict is False
    with pytest.raises(WebSessionError) as exc_info:
        IncrementalSaveCommit(plan)
    assert exc_info.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST


def test_plan_save_commit_treats_a_dangling_symlink_as_an_occupied_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=False)
    missing = fixture.real_path.with_name("missing.png")
    try:
        fixture.real_path.symlink_to(missing)
    except OSError as exc:
        pytest.skip(f"symlink unavailable on this filesystem: {exc}")

    plan = _plan(fixture)

    assert plan.name_conflict and plan.needs_confirmation
    assert fixture.real_path.is_symlink()
    assert not missing.exists()
    discard_plan_source(plan)


def test_plan_save_commit_overwrite_policy_writes_over_the_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=True)

    plan = _plan(fixture, on_conflict="overwrite")
    assert plan.needs_confirmation is False
    assert plan.blocked_by_conflict is False
    assert plan.target_real_path == fixture.real_path

    result = _finish_commit(plan)

    assert result.ok is True
    assert fixture.real_path.read_bytes() == fixture.data


def test_plan_save_commit_rename_policy_picks_a_free_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=True)
    original_content = fixture.real_path.read_bytes()

    plan = _plan(fixture, on_conflict="rename")
    assert plan.target_real_path == fixture.real_path.with_name("export (1).png")

    result = _finish_commit(plan)

    assert result.ok is True
    assert fixture.real_path.read_bytes() == original_content
    assert fixture.real_path.with_name("export (1).png").read_bytes() == fixture.data


@pytest.mark.parametrize("existing", [True, False], ids=["planning", "publish-race"])
@pytest.mark.parametrize("long_suffix", [False, True], ids=["long-stem", "long-suffix"])
def test_rename_still_saves_when_the_selected_name_is_at_the_component_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool, long_suffix: bool
) -> None:
    if long_suffix:
        stem, suffix = "x", "." + "a" * 253
        fitted_stem, fitted_suffix = stem, suffix[:-4]
    else:
        stem, suffix = "a" * 251, ".png"
        fitted_stem, fitted_suffix = stem[:-4], suffix
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name=f"{stem}{suffix}", existing=existing)
    first_candidate = fixture.real_path.with_name(f"{fitted_stem} (1){fitted_suffix}")
    first_candidate.write_bytes(b"unrelated-file")
    plan = _plan(fixture, on_conflict="rename")
    commit = IncrementalSaveCommit(plan)
    assert commit.advance(max_bytes=4) is None
    if not existing:
        fixture.real_path.write_bytes(b"pre-existing-content")

    result = commit.advance(max_bytes=len(fixture.data))
    assert result is None
    result = commit.advance(max_bytes=4)

    assert result is not None and result.ok
    expected_path = fixture.real_path.with_name(f"{fitted_stem} (2){fitted_suffix}")
    assert result.written_path == expected_path
    assert expected_path.read_bytes() == fixture.data
    assert fixture.real_path.read_bytes() == b"pre-existing-content"
    assert first_candidate.read_bytes() == b"unrelated-file"
    assert not list(fixture.real_path.parent.glob("*.partial"))


def test_plan_save_commit_error_policy_blocks_without_writing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=True)

    plan = _plan(fixture, on_conflict="error")

    assert plan.blocked_by_conflict is True
    with pytest.raises(WebSessionError):
        IncrementalSaveCommit(plan)


def test_incremental_save_writes_via_temp_file_then_atomic_replace_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=False)
    plan = _plan(fixture)
    source_path = plan.source_data_path

    result = _finish_commit(plan)

    assert result.ok is True
    assert result.written_path == fixture.real_path
    assert result.byte_length == len(fixture.data)
    assert fixture.real_path.read_bytes() == fixture.data
    # No leftover partial/temp files in the target directory.
    assert not list(fixture.real_path.parent.glob("*.partial"))
    # The taken upload source is cleaned up once committed.
    assert not source_path.exists()
    # The batch took exclusive ownership before planning.
    assert (
        fixture.tickets.resolve_destination(
            destination_id=fixture.destination_id, binding=ResourceOperationBinding.from_session(fixture.session)
        )
        is None
    )


def test_incremental_save_copies_only_one_bounded_chunk_per_advance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=False)
    plan = _plan(fixture)
    commit = IncrementalSaveCommit(plan)

    assert commit.advance(max_bytes=4) is None
    partials = list(fixture.real_path.parent.glob("*.partial"))
    assert len(partials) == 1
    assert partials[0].stat().st_size == 4
    assert not fixture.real_path.exists()

    result = None
    while result is None:
        result = commit.advance(max_bytes=4)

    assert result.ok is True
    assert fixture.real_path.read_bytes() == fixture.data
    assert (
        fixture.tickets.resolve_destination(
            destination_id=fixture.destination_id,
            binding=ResourceOperationBinding.from_session(fixture.session),
        )
        is None
    )


def test_incremental_save_cleans_up_temp_file_on_write_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=False)
    plan = _plan(fixture)
    # Corrupt the expected byte length so the post-copy size check fails,
    # exercising the write-failure cleanup path without relying on
    # platform-specific filesystem permission tricks.
    corrupted_plan = replace(plan, byte_length=999_999)

    result = _finish_commit(corrupted_plan)

    assert result.ok is False
    assert result.operation_code is ResourceIOOperationCode.WRITE_FAILED
    assert not fixture.real_path.exists()
    assert not list(fixture.real_path.parent.glob("*.partial"))


@pytest.mark.parametrize("persistent", [False, True], ids=("transient", "persistent"))
def test_incremental_save_reports_the_published_file_if_temp_cleanup_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, persistent: bool
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=False)
    plan = _plan(fixture, on_conflict="error")
    unlink = export_module.unlink_if_present
    reports: list[str] = []
    cleanup_attempts = 0

    def deny_temp_cleanup(path: Path) -> None:
        nonlocal cleanup_attempts
        if path.suffix == ".partial":
            cleanup_attempts += 1
            if cleanup_attempts == 1 or persistent:
                raise PermissionError("temporary file cleanup denied")
        unlink(path)

    def report(category: str, error: BaseException, message: str, *, throttle_key: str | None = None) -> None:
        assert isinstance(error, PermissionError)
        reports.append(message)

    monkeypatch.setattr(export_module, "unlink_if_present", deny_temp_cleanup)
    monkeypatch.setattr(export_module, "report_exception", report)
    commit = IncrementalSaveCommit(plan)
    assert commit.advance(max_bytes=len(fixture.data)) is None

    result = commit.advance(max_bytes=len(fixture.data))

    assert result is not None and result.ok
    assert result.written_path == fixture.real_path
    assert result.byte_length == len(fixture.data)
    assert fixture.real_path.read_bytes() == fixture.data
    assert not plan.source_data_path.exists()
    assert commit.advance(max_bytes=4) is result
    assert cleanup_attempts == 2
    assert len(list(fixture.real_path.parent.glob("*.partial"))) == int(persistent)
    assert reports == (["saved file, but temporary file cleanup failed"] if persistent else [])


def _fixed_token_hex(size: int) -> str:
    return "00" * size


@pytest.mark.parametrize("attempt_write", [False, True])
def test_incremental_save_preserves_an_unowned_temporary_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, attempt_write: bool
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=False)
    plan = _plan(fixture)
    monkeypatch.setattr(export_module.secrets, "token_hex", _fixed_token_hex)
    occupied = fixture.real_path.with_name(".nexus-save-0000000000000000.partial")
    occupied.write_bytes(b"other operation")
    commit = IncrementalSaveCommit(plan)

    if attempt_write:
        result = commit.advance(max_bytes=4)
        assert result is not None and result.operation_code is ResourceIOOperationCode.WRITE_FAILED
    else:
        commit.cancel()

    assert occupied.read_bytes() == b"other operation"
    assert not fixture.real_path.exists()
    assert not plan.source_data_path.exists()


def test_incremental_save_keeps_the_selected_name_out_of_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = ".nexus-save-0000000000000000.partial"
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name=name, existing=True)
    plan = _plan(fixture, on_conflict="overwrite")
    monkeypatch.setattr(export_module.secrets, "token_hex", _fixed_token_hex)
    commit = IncrementalSaveCommit(plan)

    assert commit.advance(max_bytes=4) is None
    assert fixture.real_path.read_bytes() == b"pre-existing-content"
    commit.cancel()

    assert fixture.real_path.read_bytes() == b"pre-existing-content"
    assert list(fixture.real_path.parent.glob("*.partial")) == [fixture.real_path]
    assert not plan.source_data_path.exists()


@pytest.mark.parametrize("fail_write", [False, True])
def test_incremental_save_with_multibyte_target_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_write: bool
) -> None:
    # macOS accepts this 234-unit UTF-16 name, while filesystems with a
    # 255-byte component limit require a shorter UTF-8 name.
    target_name = "😀" * (115 if sys.platform == "darwin" else 60) + ".png"
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name=target_name, existing=True)
    plan = _plan(fixture, on_conflict="overwrite")
    commit = IncrementalSaveCommit(replace(plan, byte_length=plan.byte_length + 1) if fail_write else plan)

    assert commit.advance(max_bytes=4) is None
    assert len(list(fixture.real_path.parent.glob("*.partial"))) == 1
    assert fixture.real_path.read_bytes() == b"pre-existing-content"

    result = commit.advance(max_bytes=len(fixture.data))
    assert result is None
    result = commit.advance(max_bytes=4)
    assert result is not None
    assert result.ok is (not fail_write)
    assert result.operation_code == (ResourceIOOperationCode.WRITE_FAILED if fail_write else None)
    assert result.written_path == (None if fail_write else fixture.real_path)
    assert fixture.real_path.read_bytes() == (b"pre-existing-content" if fail_write else fixture.data)
    assert not plan.source_data_path.exists()
    assert not list(fixture.real_path.parent.glob("*.partial"))


@pytest.mark.skipif(sys.platform not in {"win32", "darwin"}, reason="Platform exclusive rename required.")
@pytest.mark.parametrize("occupied", [False, True])
def test_save_without_hard_links_preserves_concurrent_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, occupied: bool
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="output.png", existing=False)
    plan = _plan(fixture)
    if occupied:
        fixture.real_path.write_bytes(b"concurrent file")

    def unsupported_link(_staged: Path, _target: Path) -> None:
        raise OSError(errno.ENOTSUP, "Hard links unavailable")

    monkeypatch.setattr(export_module.os, "link", unsupported_link)
    result = _finish_commit(plan)
    assert result.ok is not occupied
    assert result.operation_code == ("name_conflict" if occupied else None)
    assert fixture.real_path.read_bytes() == (b"concurrent file" if occupied else fixture.data)
    assert not list(fixture.real_path.parent.glob("*.partial"))


def test_incremental_save_reports_internal_path_without_exposing_it_to_the_page(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=False)
    plan = _plan(fixture)
    reports: list[str] = []

    def fail_replace(source: Path, target: Path) -> None:
        del source
        raise OSError(f"cannot replace {target}")

    def record_report(category: str, exc: BaseException, message: str, *, throttle_key: str | None = None) -> None:
        assert category == "ResourceIO"
        assert str(tmp_path) in str(exc)
        assert throttle_key == "ResourceIO:save_commit"
        reports.append(message)

    monkeypatch.setattr(export_module.os, "link", fail_replace)
    monkeypatch.setattr(export_module, "report_exception", record_report)

    result = _finish_commit(plan)

    assert result.ok is False
    assert result.operation_code is ResourceIOOperationCode.WRITE_FAILED
    assert result.message == "Save operation failed."
    assert str(tmp_path) not in result.message
    assert reports == ["save commit failed"]
    assert not fixture.real_path.exists()
    assert not list(fixture.real_path.parent.glob("*.partial"))


@pytest.mark.parametrize(
    "policy,existing",
    [
        ("error", False),
        ("confirm", False),
        ("rename", False),
        ("rename", True),
        ("overwrite", False),
        ("overwrite", True),
    ],
)
def test_incremental_publish_protects_names_taken_during_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: SaveNameConflictPolicy, existing: bool
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=existing)
    plan = _plan(fixture, on_conflict=policy)
    commit = IncrementalSaveCommit(plan)
    assert commit.advance(max_bytes=4) is None
    plan.target_real_path.write_bytes(b"OTHER WRITER")
    result = None
    while result is None:
        result = commit.advance(max_bytes=4)
    assert result.ok is (policy in {"rename", "overwrite"})
    assert plan.target_real_path.read_bytes() == (fixture.data if policy == "overwrite" else b"OTHER WRITER")
    if policy == "rename":
        assert result.written_path is not None
        assert result.written_path != plan.target_real_path
        assert result.written_path.read_bytes() == fixture.data
    if policy in {"error", "confirm"}:
        assert result.operation_code == "name_conflict"
    assert not plan.source_data_path.exists()
    assert not list(fixture.real_path.parent.glob("*.partial"))


def test_plan_save_commit_propagates_resource_not_available_for_missing_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=False)

    with pytest.raises(WebUIProtocolError) as exc_info:
        _plan(fixture, resource_id="external.missing")

    assert exc_info.value.code is WebUIErrorCode.RESOURCE_NOT_AVAILABLE


def test_discard_plan_source_releases_taken_source_for_a_paused_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _setup(tmp_path, monkeypatch, mime="image/png", target_name="export.png", existing=True)
    plan = _plan(fixture)
    assert plan.needs_confirmation is True
    source_path = plan.source_data_path
    assert source_path.exists()

    discard_plan_source(plan)

    assert not source_path.exists()
    assert (
        fixture.tickets.resolve_destination(
            destination_id=fixture.destination_id, binding=ResourceOperationBinding.from_session(fixture.session)
        )
        is None
    )


def test_directory_destination_requires_a_suggested_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _setup(
        tmp_path,
        monkeypatch,
        mime="application/json",
        target_name="ignored",
        existing=False,
        destination_kind="directory",
    )

    with pytest.raises(WebSessionError) as exc_info:
        _plan(fixture)

    assert exc_info.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST


def test_directory_destination_uses_the_suggested_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _setup(
        tmp_path,
        monkeypatch,
        mime="application/json",
        target_name="ignored",
        existing=False,
        destination_kind="directory",
    )

    plan = _plan(fixture, suggested_name="report")

    assert plan.target_real_path == fixture.real_path / "report.json"


def _plan(
    fixture: _Fixture,
    *,
    resource_id: str | None = None,
    suggested_name: str | None = None,
    on_conflict: SaveNameConflictPolicy = "confirm",
) -> SaveCommitPlan:
    ticket = fixture.tickets.take_destination(
        destination_id=fixture.destination_id,
        binding=ResourceOperationBinding.from_session(fixture.session),
    )
    assert ticket is not None
    return plan_save_commit_with_ticket(
        session=fixture.session,
        ticket=ticket,
        resource_id=fixture.resource_id if resource_id is None else resource_id,
        suggested_name=suggested_name,
        on_conflict=on_conflict,
    )


def _finish_commit(plan: SaveCommitPlan) -> export_module.SaveResult:
    commit = IncrementalSaveCommit(plan)
    result = None
    while result is None:
        result = commit.advance(max_bytes=4)
    return result


def _setup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    mime: str,
    target_name: str,
    existing: bool,
    destination_kind: DestinationKind = "file",
) -> _Fixture:
    session = _session()
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    tickets = DestinationTicketRegistry()
    monkeypatch.setattr(export_module, "get_web_resource_ledger", lambda: ledger)

    data = b"exported-bytes"
    resource_binding = binding_from_session(session)
    issue = ledger.issue_upload(binding=resource_binding, byte_length=len(data), mime=mime)
    issue.data_path.write_bytes(data)
    issue.manifest_path.unlink()

    operation_binding = ResourceOperationBinding.from_session(session)
    if destination_kind == "directory":
        real_path = tmp_path / "export_dir"
        real_path.mkdir(parents=True, exist_ok=True)
    else:
        real_path = tmp_path / "export_dir" / target_name
        real_path.parent.mkdir(parents=True, exist_ok=True)
        if existing:
            real_path.write_bytes(b"pre-existing-content")
    destination_id = tickets.issue_destination(
        binding=operation_binding,
        kind=destination_kind,
        real_path=real_path,
        operation_id="op_export_test",
    )
    return _Fixture(
        session=session,
        ledger=ledger,
        tickets=tickets,
        resource_id=issue.resource_id,
        destination_id=destination_id,
        real_path=real_path,
        data=data,
    )


def _session() -> WebSessionInfo:
    return WebSessionInfo(
        session_id="session.resource_export",
        plugin_id="plugin.resource_export",
        client_key="client.resource_export",
        helper_key="helper.resource_export",
        browser_state_key="runtime/default",
        surface_id="surface.resource_export",
        source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        status=WebSessionStatus.RUNNING,
        slot=WebSlotInfo(slot_id=1, status=WebSlotStatus.RUNNING, message="running"),
        rect=WebWindowRect(x=0, y=0, width=16, height=16),
        css_viewport_size=WebViewportSize(width=16, height=16),
        pixel_size=WebBackingPixelSize(width=16, height=16),
        scale_factor=1.0,
        browser_id=1,
        document_id="document.resource_export",
        current_url="file:///tmp/index.html",
        title=None,
        can_go_back=False,
        can_go_forward=False,
        loading=False,
        hidden=False,
        debug_name=None,
        created_at_monotonic=0.0,
        updated_at_monotonic=0.0,
        error_code=None,
        message="running",
        window_key="main",
        connection_epoch=1,
    )
