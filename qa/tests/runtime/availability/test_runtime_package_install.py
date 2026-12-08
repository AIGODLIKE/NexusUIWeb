from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from nexus_web.cef import process_control
from nexus_web.contracts.availability import WebRuntimePackageStatus
from nexus_web.runtime.availability.package import install as public_install
from nexus_web.runtime.availability.package import install_model as public_install_model
from nexus_web.runtime.availability.package import public_runtime, usage
from nexus_web.runtime.availability.package import versions as public_versions
from nexus_web.runtime.availability.package.install import PublicRuntimeInstallHooks
from nexus_web.runtime.availability.package.install_model import (
    InstallPendingMarker,
    PublicRuntimeInstallError,
)


@dataclass(frozen=True, slots=True)
class DiskUsage:
    total: int
    used: int
    free: int


def _layout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> public_runtime.PublicRuntimePackageLayout:
    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path)
    monkeypatch.setattr(usage, "runtime_data_root", lambda: tmp_path / "data")
    return public_install.public_runtime_layout("macos", "arm64")


def _write_source_app(path: Path, payload: bytes = b"runtime") -> None:
    executable = path / "Contents" / "MacOS" / "NexusWebUIRuntime"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(payload)


def _write_current(
    layout: public_runtime.PublicRuntimePackageLayout, package_id: str, payload: bytes = b"old-runtime"
) -> None:
    _write_source_app(layout.package_root(package_id), payload)
    public_runtime.write_ready_sentinel(layout, package_id)
    public_runtime.write_current_pointer(layout, package_id)


def _read_marker(layout: public_runtime.PublicRuntimePackageLayout) -> InstallPendingMarker | None:
    return public_install_model.read_install_pending_marker(layout)


def test_public_runtime_install_uses_staging_then_current_pointer(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    source_app = tmp_path / "build" / "NexusWebUIRuntime.app"
    _write_source_app(source_app)
    old_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T070000Z-old001"
    _write_current(layout, old_package_id)
    layout.versions_dir.joinpath(".DS_Store").write_bytes(b"finder metadata")
    layout.version_dir(old_package_id).joinpath(".DS_Store").write_bytes(b"folder view")

    result = public_install.install_public_runtime_package(
        layout=layout,
        source_package_root=source_app,
        runtime_version="debug",
        package_id="nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-alpha01",
        install_id="install-macos-arm64-20260630T080000Z-alpha01",
        hooks=PublicRuntimeInstallHooks(
            validate_staged_package=lambda package_root: (
                package_root / "Contents" / "MacOS" / "NexusWebUIRuntime"
            ).is_file()
        ),
    )

    assert result.package_root == layout.package_root(result.package_id)
    assert result.package_root.joinpath("Contents", "MacOS", "NexusWebUIRuntime").read_bytes() == b"runtime"
    assert result.ready_path.is_file()
    assert layout.current_pointer_path.is_file()
    assert not result.staging_path.exists()
    assert json.loads(layout.current_pointer_path.read_text(encoding="utf-8"))["package_id"] == result.package_id
    assert not layout.version_dir(old_package_id).exists()
    assert not layout.versions_dir.joinpath(".DS_Store").exists()
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(result.package_id),)
    assert _read_marker(layout) is None


def test_public_install_preserves_old_files_when_process_query_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    old_id = "nexus-web-ui-runtime-macos-arm64-debug-old"
    _write_current(layout, old_id)
    pointer = layout.current_pointer_path.read_bytes()
    old_executable = layout.package_root(old_id) / "Contents" / "MacOS" / "NexusWebUIRuntime"
    source = tmp_path / "source"
    _write_source_app(source)
    state = tmp_path / "data" / "processes" / "scope" / "helpers" / "shared" / "state" / "helper-state.json"
    state.parent.mkdir(parents=True)
    state.write_text(
        json.dumps(
            {
                "runtime_id": "r",
                "helper_pid": os.getpid(),
                "host_pid": os.getpid(),
                "process_token": "old-helper",
                "executable": str(old_executable),
            }
        ),
        encoding="utf-8",
    )

    def unavailable_command(_pid: int) -> None:
        return None

    with monkeypatch.context() as patch:
        patch.setattr(process_control, "_process_command_line", unavailable_command)
        with pytest.raises(PublicRuntimeInstallError) as blocked:
            public_install.install_public_runtime_package(
                layout=layout, runtime_version="new", source_package_root=source
            )
        assert blocked.value.reason == "in_use"
    assert layout.current_pointer_path.read_bytes() == pointer
    assert old_executable.read_bytes() == b"old-runtime"
    assert not layout.install_pending_path.exists()

    # The same live PID now identifies the unrelated test runner; retry is safe.
    result = public_install.install_public_runtime_package(
        layout=layout, runtime_version="new", source_package_root=source
    )
    assert public_runtime.read_current_pointer(layout).package_id == result.package_id
    assert not old_executable.exists()


def test_public_install_rechecks_legacy_state_at_cutover_and_resumes_the_same_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    old_id = "nexus-web-ui-runtime-macos-arm64-debug-old"
    _write_current(layout, old_id)
    old_pointer = layout.current_pointer_path.read_bytes()
    source = tmp_path / "source"
    _write_source_app(source)
    record = tmp_path / "data" / "runtimes" / "late" / "helpers" / "shared" / "state" / "helper-state.json"

    def legacy_started(_candidate: Path) -> None:
        record.parent.mkdir(parents=True)
        record.write_text("{}", encoding="utf-8")

    with pytest.raises(PublicRuntimeInstallError) as blocked:
        public_install.install_public_runtime_package(
            layout=layout,
            runtime_version="new",
            source_package_root=source,
            hooks=PublicRuntimeInstallHooks(prepare_published_package=legacy_started),
        )
    assert blocked.value.reason == "in_use"
    assert layout.current_pointer_path.read_bytes() == old_pointer
    assert (layout.package_root(old_id) / "Contents" / "MacOS" / "NexusWebUIRuntime").read_bytes() == b"old-runtime"
    pending = _read_marker(layout)
    assert pending is not None and pending.phase == "publishing"
    assert layout.ready_path(pending.new_package_id).is_file()
    record.unlink()

    result = public_install.install_public_runtime_package(
        layout=layout, runtime_version="new", source_package_root=source
    )
    assert public_runtime.read_current_pointer(layout).package_id == result.package_id == pending.new_package_id
    assert not layout.version_dir(old_id).exists()
    assert _read_marker(layout) is None


def test_public_runtime_install_runs_published_hook_before_ready_and_current(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    source_app = tmp_path / "build" / "NexusWebUIRuntime.app"
    _write_source_app(source_app)
    package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-alpha01"
    observed_package_roots: list[Path] = []

    def prepare_published(package_root: Path) -> None:
        observed_package_roots.append(package_root)
        assert package_root.is_dir()
        assert not layout.ready_path(package_id).exists()
        assert not layout.current_pointer_path.exists()

    result = public_install.install_public_runtime_package(
        layout=layout,
        source_package_root=source_app,
        runtime_version="debug",
        package_id=package_id,
        install_id="install-macos-arm64-20260630T080000Z-alpha01",
        hooks=PublicRuntimeInstallHooks(prepare_published_package=prepare_published),
    )

    assert observed_package_roots == [result.package_root]
    assert result.ready_path.is_file()
    assert json.loads(layout.current_pointer_path.read_text(encoding="utf-8"))["package_id"] == package_id


def test_public_runtime_install_requires_exactly_one_package_source(tmp_path: Path) -> None:
    layout = public_install.public_runtime_layout("macos", "arm64")

    with pytest.raises(PublicRuntimeInstallError, match="Exactly one"):
        public_install.install_public_runtime_package(layout=layout, runtime_version="debug")


def test_public_runtime_install_publishes_prepared_staging_by_rename(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    transaction_id = "install-macos-arm64-20260630T080000Z-direct01"
    staging_path = layout.staging_path(transaction_id)
    _write_source_app(staging_path / layout.package_leaf_name)
    package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-direct01"

    result = public_install.install_public_runtime_package(
        layout=layout,
        staging_path=staging_path,
        transaction_id=transaction_id,
        runtime_version="debug",
        package_id=package_id,
        hooks=PublicRuntimeInstallHooks(
            validate_staged_package=lambda package_root: (
                package_root / "Contents" / "MacOS" / "NexusWebUIRuntime"
            ).is_file()
        ),
    )

    assert result.package_id == package_id
    assert result.install_id == transaction_id
    assert not staging_path.exists()
    assert result.package_root.joinpath("Contents", "MacOS", "NexusWebUIRuntime").is_file()
    assert public_runtime.read_current_pointer(layout).package_id == package_id
    assert _read_marker(layout) is None


def test_public_runtime_install_rejects_staging_outside_the_public_staging_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    outside = tmp_path / "elsewhere" / "install-macos-arm64-20260630T080000Z-direct01"
    _write_source_app(outside / layout.package_leaf_name)

    with pytest.raises(PublicRuntimeInstallError, match="must live at"):
        public_install.install_public_runtime_package(
            layout=layout,
            staging_path=outside,
            runtime_version="debug",
        )


def test_public_runtime_install_rejects_transaction_id_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    staging_path = layout.staging_path("install-macos-arm64-20260630T080000Z-direct01")
    _write_source_app(staging_path / layout.package_leaf_name)

    with pytest.raises(PublicRuntimeInstallError, match="must match the install transaction id"):
        public_install.install_public_runtime_package(
            layout=layout,
            staging_path=staging_path,
            transaction_id="install-macos-arm64-20260630T080000Z-other001",
            runtime_version="debug",
        )

    assert staging_path.is_dir()
    assert _read_marker(layout) is None


def test_public_runtime_install_failure_keeps_existing_current_pointer(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    source_app = tmp_path / "build" / "NexusWebUIRuntime.app"
    _write_source_app(source_app)
    old_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-old001"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-new001"

    public_install.install_public_runtime_package(
        layout=layout,
        source_package_root=source_app,
        runtime_version="debug",
        package_id=old_package_id,
        install_id="install-macos-arm64-20260630T080000Z-old001",
    )

    with pytest.raises(PublicRuntimeInstallError):
        public_install.install_public_runtime_package(
            layout=layout,
            source_package_root=source_app,
            runtime_version="debug",
            package_id=new_package_id,
            install_id="install-macos-arm64-20260630T080000Z-new001",
            hooks=PublicRuntimeInstallHooks(validate_staged_package=lambda _package_root: False),
        )

    assert json.loads(layout.current_pointer_path.read_text(encoding="utf-8"))["package_id"] == old_package_id
    assert not layout.staging_path("install-macos-arm64-20260630T080000Z-new001").exists()
    assert not layout.version_dir(new_package_id).exists()
    assert _read_marker(layout) is None


def test_public_runtime_install_published_hook_failure_resumes_to_completion(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    source_app = tmp_path / "build" / "NexusWebUIRuntime.app"
    _write_source_app(source_app)
    old_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-old001"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-new001"

    public_install.install_public_runtime_package(
        layout=layout,
        source_package_root=source_app,
        runtime_version="debug",
        package_id=old_package_id,
        install_id="install-macos-arm64-20260630T080000Z-old001",
    )

    def fail_published(_package_root: Path) -> None:
        raise PublicRuntimeInstallError("published hook failed")

    with pytest.raises(PublicRuntimeInstallError, match="published hook failed"):
        public_install.install_public_runtime_package(
            layout=layout,
            source_package_root=source_app,
            runtime_version="debug",
            package_id=new_package_id,
            install_id="install-macos-arm64-20260630T080000Z-new001",
            hooks=PublicRuntimeInstallHooks(prepare_published_package=fail_published),
        )

    pending = _read_marker(layout)
    assert pending is not None
    assert pending.phase == "publishing"
    assert pending.previous_package_id == old_package_id
    assert pending.new_package_id == new_package_id
    assert public_runtime.read_current_pointer(layout).package_id == old_package_id
    assert layout.version_dir(new_package_id).is_dir()
    assert not layout.ready_path(new_package_id).exists()
    assert public_runtime.resolve_current_runtime_package(layout).status.name == "CORRUPT"

    with pytest.raises(PublicRuntimeInstallError, match="different original transaction"):
        public_install.install_public_runtime_package(
            layout=layout,
            source_package_root=source_app,
            runtime_version="debug",
            package_id="nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-other001",
        )
    assert _read_marker(layout) == pending
    resumed = public_install.install_public_runtime_package(
        layout=layout,
        source_package_root=source_app,
        runtime_version="debug",
    )

    assert resumed.package_id == new_package_id
    assert public_runtime.read_current_pointer(layout).package_id == new_package_id
    assert _read_marker(layout) is None
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(new_package_id),)
    assert public_runtime.resolve_current_runtime_package(layout).status.name == "AVAILABLE"


def test_public_runtime_install_keeps_version_when_current_pointer_was_written_before_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    source_app = tmp_path / "build" / "NexusWebUIRuntime.app"
    _write_source_app(source_app)
    old_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-old001"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-new001"

    public_install.install_public_runtime_package(
        layout=layout,
        source_package_root=source_app,
        runtime_version="debug",
        package_id=old_package_id,
        install_id="install-macos-arm64-20260630T080000Z-old001",
    )

    original_write_current_pointer = public_install.write_current_pointer

    def fail_after_current_pointer(
        target_layout: public_runtime.PublicRuntimePackageLayout,
        package_id: str,
    ) -> None:
        original_write_current_pointer(target_layout, package_id)
        raise OSError("current pointer directory fsync failed")

    monkeypatch.setattr(public_install, "write_current_pointer", fail_after_current_pointer)

    with pytest.raises(OSError, match="directory fsync failed"):
        public_install.install_public_runtime_package(
            layout=layout,
            source_package_root=source_app,
            runtime_version="debug",
            package_id=new_package_id,
            install_id="install-macos-arm64-20260630T080000Z-new001",
        )

    assert json.loads(layout.current_pointer_path.read_text(encoding="utf-8"))["package_id"] == new_package_id
    assert layout.version_dir(new_package_id).is_dir()
    assert layout.ready_path(new_package_id).is_file()
    pending = _read_marker(layout)
    assert pending is not None
    assert pending.phase == "publishing"

    monkeypatch.setattr(public_install, "write_current_pointer", original_write_current_pointer)
    resumed = public_install.install_public_runtime_package(
        layout=layout,
        source_package_root=source_app,
        runtime_version="debug",
    )

    assert resumed.package_id == new_package_id
    assert _read_marker(layout) is None
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(new_package_id),)


def test_public_runtime_install_resume_rejects_conflicting_current_pointer(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    previous_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-old001"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-new001"
    other_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-other01"
    _write_current(layout, other_package_id)
    public_install_model.write_install_pending_marker(
        layout,
        InstallPendingMarker(
            transaction_id="install-macos-arm64-20260630T080000Z-resume01",
            previous_package_id=previous_package_id,
            new_package_id=new_package_id,
            phase="publishing",
        ),
    )

    with pytest.raises(PublicRuntimeInstallError, match="recovery conflict"):
        public_install.install_public_runtime_package(
            layout=layout,
            staging_path=layout.staging_path("install-macos-arm64-20260630T080000Z-resume01"),
            runtime_version="debug",
        )

    assert _read_marker(layout) is not None
    assert public_runtime.read_current_pointer(layout).package_id == other_package_id
    assert not layout.version_dir(new_package_id).exists()


def test_public_runtime_install_resume_republishes_from_staging(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    previous_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-old001"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-new001"
    transaction_id = "install-macos-arm64-20260630T080000Z-resume01"
    _write_current(layout, previous_package_id)
    staging_path = layout.staging_path(transaction_id)
    _write_source_app(staging_path / layout.package_leaf_name, b"resumed-runtime")
    public_install_model.write_install_pending_marker(
        layout,
        InstallPendingMarker(
            transaction_id=transaction_id,
            previous_package_id=previous_package_id,
            new_package_id=new_package_id,
            phase="publishing",
        ),
    )

    resumed = public_install.install_public_runtime_package(
        layout=layout,
        staging_path=staging_path,
        runtime_version="debug",
        hooks=PublicRuntimeInstallHooks(
            validate_staged_package=lambda package_root: (
                package_root / "Contents" / "MacOS" / "NexusWebUIRuntime"
            ).is_file()
        ),
    )

    assert resumed.package_id == new_package_id
    assert public_runtime.read_current_pointer(layout).package_id == new_package_id
    assert resumed.package_root.joinpath("Contents", "MacOS", "NexusWebUIRuntime").read_bytes() == b"resumed-runtime"
    assert _read_marker(layout) is None
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(new_package_id),)


def test_public_runtime_install_resume_removes_half_published_version_and_republishes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    previous_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-old001"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-new001"
    transaction_id = "install-macos-arm64-20260630T080000Z-resume01"
    _write_current(layout, previous_package_id)
    staging_path = layout.staging_path(transaction_id)
    _write_source_app(staging_path / layout.package_leaf_name, b"resumed-runtime")
    half_version = layout.version_dir(new_package_id)
    half_version.mkdir(parents=True)
    public_install_model.write_install_pending_marker(
        layout,
        InstallPendingMarker(
            transaction_id=transaction_id,
            previous_package_id=previous_package_id,
            new_package_id=new_package_id,
            phase="publishing",
        ),
    )

    resumed = public_install.install_public_runtime_package(
        layout=layout,
        staging_path=staging_path,
        runtime_version="debug",
        hooks=PublicRuntimeInstallHooks(
            validate_staged_package=lambda package_root: (
                package_root / "Contents" / "MacOS" / "NexusWebUIRuntime"
            ).is_file()
        ),
    )

    assert resumed.package_id == new_package_id
    assert resumed.package_root.joinpath("Contents", "MacOS", "NexusWebUIRuntime").read_bytes() == b"resumed-runtime"
    assert _read_marker(layout) is None


def test_public_runtime_install_resume_rolls_back_when_no_input_remains(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    previous_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-old001"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-new001"
    transaction_id = "install-macos-arm64-20260630T080000Z-resume01"
    _write_current(layout, previous_package_id)
    public_install_model.write_install_pending_marker(
        layout,
        InstallPendingMarker(
            transaction_id=transaction_id,
            previous_package_id=previous_package_id,
            new_package_id=new_package_id,
            phase="publishing",
        ),
    )

    with pytest.raises(PublicRuntimeInstallError, match="retry the install"):
        public_install.install_public_runtime_package(
            layout=layout,
            staging_path=layout.staging_path(transaction_id),
            runtime_version="debug",
        )

    assert _read_marker(layout) is None
    assert public_runtime.read_current_pointer(layout).package_id == previous_package_id
    assert public_runtime.resolve_current_runtime_package(layout).status.name == "AVAILABLE"


def test_public_runtime_install_resume_cleanup_removes_stale_versions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    previous_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-old001"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-new001"
    transaction_id = "install-macos-arm64-20260630T080000Z-resume01"
    _write_current(layout, previous_package_id)
    _write_source_app(layout.package_root(new_package_id), b"new-runtime")
    public_runtime.write_ready_sentinel(layout, new_package_id)
    public_runtime.write_current_pointer(layout, new_package_id)
    public_install_model.write_install_pending_marker(
        layout,
        InstallPendingMarker(
            transaction_id=transaction_id,
            previous_package_id=previous_package_id,
            new_package_id=new_package_id,
            phase="cleanup",
        ),
    )

    record = tmp_path / "data" / "processes" / "restored" / "helpers" / "shared" / "state" / "helper-state.json"

    def legacy_appears_during_verification(_package: Path) -> bool:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text("{}", encoding="utf-8")
        return True

    with pytest.raises(PublicRuntimeInstallError) as blocked:
        public_install.install_public_runtime_package(
            layout=layout,
            staging_path=layout.staging_path(transaction_id),
            runtime_version="debug",
            hooks=PublicRuntimeInstallHooks(validate_staged_package=legacy_appears_during_verification),
        )
    assert blocked.value.reason == "in_use"
    assert layout.package_root(previous_package_id).is_dir()
    assert public_runtime.read_current_pointer(layout).package_id == new_package_id
    assert _read_marker(layout) is not None
    record.unlink()

    resumed = public_install.install_public_runtime_package(
        layout=layout,
        staging_path=layout.staging_path(transaction_id),
        runtime_version="debug",
        hooks=PublicRuntimeInstallHooks(validate_staged_package=lambda _package_root: True),
    )

    assert resumed.package_id == new_package_id
    assert _read_marker(layout) is None
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(new_package_id),)


def test_public_runtime_install_resume_cleanup_never_rolls_back_current(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    previous_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-old001"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-new001"
    transaction_id = "install-macos-arm64-20260630T080000Z-resume01"
    _write_current(layout, previous_package_id)
    public_install_model.write_install_pending_marker(
        layout,
        InstallPendingMarker(
            transaction_id=transaction_id,
            previous_package_id=previous_package_id,
            new_package_id=new_package_id,
            phase="cleanup",
        ),
    )

    with pytest.raises(PublicRuntimeInstallError, match="recovery conflict"):
        public_install.install_public_runtime_package(
            layout=layout,
            staging_path=layout.staging_path(transaction_id),
            runtime_version="debug",
        )

    assert public_runtime.read_current_pointer(layout).package_id == previous_package_id
    assert _read_marker(layout) is not None


def test_install_pending_marker_rejects_unknown_fields_duplicate_keys_and_bad_phase(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    marker_path = layout.install_pending_path
    marker_path.parent.mkdir(parents=True, exist_ok=True)

    marker_path.write_text(
        '{"schema_version": 1, "transaction_id": "install-a", "previous_package_id": null,'
        ' "new_package_id": "pkg-a", "phase": "publishing", "extra": 1}\n',
        encoding="utf-8",
    )
    with pytest.raises(PublicRuntimeInstallError, match="unknown fields"):
        public_install_model.read_install_pending_marker(layout)

    marker_path.write_text(
        '{"schema_version": 1, "schema_version": 1, "transaction_id": "install-a",'
        ' "previous_package_id": null, "new_package_id": "pkg-a", "phase": "publishing"}\n',
        encoding="utf-8",
    )
    with pytest.raises(PublicRuntimeInstallError, match="duplicate field"):
        public_install_model.read_install_pending_marker(layout)

    marker_path.write_text(
        '{"schema_version": 1, "transaction_id": "install-a", "previous_package_id": null,'
        ' "new_package_id": "pkg-a", "phase": "done"}\n',
        encoding="utf-8",
    )
    with pytest.raises(PublicRuntimeInstallError, match="phase is unknown"):
        public_install_model.read_install_pending_marker(layout)

    for malformed in (b"{broken\n", b"\xff", b"[" * 20_000 + b"]" * 20_000):
        marker_path.write_bytes(malformed)
        with pytest.raises(PublicRuntimeInstallError, match="cannot be read"):
            public_install_model.read_install_pending_marker(layout)


def test_public_runtime_does_not_ignore_a_non_file_recovery_marker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    _write_current(layout, "nexus-web-ui-runtime-macos-arm64-debug-20260630T070000Z-old001")
    assert _read_marker(layout) is None
    assert public_runtime.resolve_current_runtime_package(layout).status == WebRuntimePackageStatus.AVAILABLE
    layout.install_pending_path.mkdir()

    assert public_runtime.resolve_current_runtime_package(layout).status == WebRuntimePackageStatus.CORRUPT
    with pytest.raises(PublicRuntimeInstallError, match="not a regular file"):
        _read_marker(layout)


def test_public_runtime_install_rejects_insufficient_disk_space(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    source_app = tmp_path / "build" / "NexusWebUIRuntime.app"
    _write_source_app(source_app, b"x" * 1024)
    usage = DiskUsage(total=4096, used=4095, free=1)

    def fake_disk_usage(_path: Path) -> DiskUsage:
        return usage

    monkeypatch.setattr(public_install.shutil, "disk_usage", fake_disk_usage)

    with pytest.raises(PublicRuntimeInstallError, match="free bytes"):
        public_install.install_public_runtime_package(
            layout=layout,
            source_package_root=source_app,
            runtime_version="debug",
            package_id="nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-alpha01",
            install_id="install-macos-arm64-20260630T080000Z-alpha01",
        )


def test_public_runtime_install_space_estimate_keeps_rollback_margin() -> None:
    assert public_install.required_public_install_space_bytes(0) == 128 * 1024 * 1024
    assert public_install.required_public_install_space_bytes(10) == 128 * 1024 * 1024 + 10


@pytest.mark.skipif(os.name == "nt", reason="symbolic-link size accounting is POSIX-only")
def test_public_runtime_package_size_does_not_double_count_symlink_targets(tmp_path: Path) -> None:
    package_root = tmp_path / "NexusWebUIRuntime.app"
    executable = package_root / "Contents" / "MacOS" / "NexusWebUIRuntime"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"runtime")
    executable.with_name("NexusWebUIRuntimeAlias").symlink_to(executable.name)

    assert public_install._directory_size_bytes(package_root) == len(b"runtime")


def test_unpublished_version_cleanup_failure_is_not_silently_ignored(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-failed01"
    version_dir = layout.version_dir(package_id)
    _write_source_app(layout.package_root(package_id))

    def fail_remove(_path: Path) -> None:
        raise OSError("permission denied")

    monkeypatch.setattr(public_install.shutil, "rmtree", fail_remove)

    with pytest.raises(PublicRuntimeInstallError, match="failed to clean an unpublished runtime version"):
        public_install._remove_unpublished_version_dir(layout, version_dir=version_dir, package_id=package_id)

    assert version_dir.is_dir()


def test_runtime_version_cleanup_rejects_unknown_entry_before_deleting(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    active_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-active01"
    inactive_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T070000Z-inactive"
    _write_current(layout, active_package_id)
    _write_source_app(layout.package_root(inactive_package_id), b"inactive")
    unexpected = layout.versions_dir / "unexpected-entry"
    unexpected.mkdir()

    with pytest.raises(PublicRuntimeInstallError, match="Unexpected entry"):
        public_install.remove_inactive_runtime_versions(layout=layout)

    assert layout.version_dir(active_package_id).is_dir()
    assert layout.version_dir(inactive_package_id).is_dir()
    assert unexpected.is_dir()


def test_runtime_version_cleanup_rejects_missing_active_package_before_deleting(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    active_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-active01"
    inactive_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T070000Z-inactive"
    _write_current(layout, active_package_id)
    shutil.rmtree(layout.package_root(active_package_id))
    _write_source_app(layout.package_root(inactive_package_id), b"inactive")

    with pytest.raises(PublicRuntimeInstallError, match="package root is missing"):
        public_install.remove_inactive_runtime_versions(layout=layout)

    assert layout.version_dir(active_package_id).is_dir()
    assert layout.version_dir(inactive_package_id).is_dir()


def test_public_runtime_install_repairs_corrupt_current_package(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    source_app = tmp_path / "build" / "NexusWebUIRuntime.app"
    _write_source_app(source_app)
    old_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T070000Z-corrupt1"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-repair01"
    _write_current(layout, old_package_id)
    shutil.rmtree(layout.package_root(old_package_id))

    result = public_install.install_public_runtime_package(
        layout=layout,
        source_package_root=source_app,
        runtime_version="debug",
        package_id=new_package_id,
        install_id="install-macos-arm64-20260630T080000Z-repair01",
    )

    assert result.package_id == new_package_id
    assert public_runtime.read_current_pointer(layout).package_id == new_package_id
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(new_package_id),)


def test_public_runtime_install_cleanup_failure_resumes_to_single_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    source_app = tmp_path / "build" / "NexusWebUIRuntime.app"
    _write_source_app(source_app)
    old_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T070000Z-old001"
    new_package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-new001"
    _write_current(layout, old_package_id)
    original_remove = public_versions._remove_runtime_version_directories

    def fail_when_old_version_becomes_inactive(
        inactive_dirs: tuple[Path, ...], *, require_legacy_idle: bool
    ) -> tuple[str, ...]:
        if inactive_dirs:
            raise PublicRuntimeInstallError("injected cleanup failure")
        return original_remove(inactive_dirs, require_legacy_idle=require_legacy_idle)

    monkeypatch.setattr(
        public_versions,
        "_remove_runtime_version_directories",
        fail_when_old_version_becomes_inactive,
    )

    with pytest.raises(PublicRuntimeInstallError, match="injected cleanup failure"):
        public_install.install_public_runtime_package(
            layout=layout,
            source_package_root=source_app,
            runtime_version="debug",
            package_id=new_package_id,
            install_id="install-macos-arm64-20260630T080000Z-new001",
        )

    assert public_runtime.read_current_pointer(layout).package_id == new_package_id
    assert layout.version_dir(new_package_id).is_dir()
    assert layout.version_dir(old_package_id).is_dir()
    pending = _read_marker(layout)
    assert pending is not None
    assert pending.phase == "cleanup"

    monkeypatch.setattr(public_versions, "_remove_runtime_version_directories", original_remove)
    resumed = public_install.install_public_runtime_package(
        layout=layout,
        source_package_root=source_app,
        runtime_version="debug",
    )

    assert resumed.package_id == new_package_id
    assert _read_marker(layout) is None
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(new_package_id),)


def test_public_runtime_layout_rejects_unsupported_platform_combo() -> None:
    with pytest.raises(PublicRuntimeInstallError, match="Unsupported public runtime platform"):
        public_install.public_runtime_layout("macos", "x64")


@pytest.mark.parametrize("obstacle", ("renamed", "prefix", "inside"))
def test_install_preflight_preserves_unknown_contents_before_staging(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, obstacle: str
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    package_id = "nexus-web-ui-runtime-macos-arm64-original"
    _write_current(layout, package_id)
    if obstacle == "renamed":
        unknown = layout.version_dir(package_id).rename(layout.versions_dir / "renamed-original")
    elif obstacle == "prefix":
        unknown = layout.versions_dir / "nexus-web-ui-runtime-macos-arm64-personal"
        unknown.mkdir()
        (unknown / "notes.txt").write_text("keep")
    else:
        unknown = layout.package_root(package_id) / "personal.txt"
        unknown.write_text("keep")
    source = tmp_path / "source.app"
    _write_source_app(source)
    pointer = layout.current_pointer_path.read_bytes()

    def cannot_stage(**_kwargs: object) -> tuple[Path, str]:
        raise AssertionError("preflight must run before staging")

    monkeypatch.setattr(public_install, "stage_runtime_package_source", cannot_stage)
    with pytest.raises(PublicRuntimeInstallError, match="Unexpected entry"):
        public_install.install_public_runtime_package(
            layout=layout, source_package_root=source, runtime_version="local"
        )
    assert unknown.exists()
    assert layout.current_pointer_path.read_bytes() == pointer
    assert _read_marker(layout) is None


@pytest.mark.parametrize("record", ("ready.json", "origin.json", ".DS_Store"))
def test_version_cleanup_preserves_directories_named_as_records(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, record: str
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    old = "nexus-web-ui-runtime-macos-arm64-old"
    current = "nexus-web-ui-runtime-macos-arm64-current"
    _write_current(layout, old)
    if record == "ready.json":
        layout.ready_path(old).unlink()
    notes = layout.version_dir(old) / record / "notes.txt"
    notes.parent.mkdir()
    notes.write_text("user content")
    _write_current(layout, current)
    if record == "ready.json":
        public_install_model.write_install_pending_marker(
            layout, InstallPendingMarker("cleanup-job", old, current, "cleanup")
        )
    with pytest.raises(PublicRuntimeInstallError, match="Unexpected"):
        public_versions.remove_inactive_runtime_versions(layout=layout)
    assert notes.read_text() == "user content"
    assert public_runtime.read_current_pointer(layout).package_id == current


def test_finder_metadata_recreated_during_cleanup_does_not_block_confirmation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    current = "nexus-web-ui-runtime-macos-arm64-current"
    _write_current(layout, current)
    metadata = layout.versions_dir / ".DS_Store"
    metadata.write_bytes(b"before cleanup")
    original = public_versions._remove_runtime_version_metadata

    def finder_refresh(paths: tuple[Path, ...]) -> None:
        original(paths)
        metadata.write_bytes(b"new folder view")

    monkeypatch.setattr(public_versions, "_remove_runtime_version_metadata", finder_refresh)
    assert public_versions.remove_inactive_runtime_versions(layout=layout) == ()
    assert metadata.read_bytes() == b"new folder view"
    assert public_runtime.read_current_pointer(layout).package_id == current


@pytest.mark.parametrize("add_user_file", (False, True))
def test_cleanup_resumes_after_its_original_file_inventory_was_removed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, add_user_file: bool
) -> None:
    import plistlib

    layout = _layout(monkeypatch, tmp_path)
    old = "nexus-web-ui-runtime-macos-arm64-old"
    current = "nexus-web-ui-runtime-macos-arm64-current"
    _write_current(layout, old)
    app = layout.package_root(old)
    resource = app / "Contents/Resources/known.txt"
    resource.parent.mkdir()
    resource.write_bytes(b"owned resource")
    seal = app / "Contents/_CodeSignature/CodeResources"
    seal.parent.mkdir()
    seal.write_bytes(plistlib.dumps({"files": {"Resources/known.txt": b"digest"}}))
    _write_current(layout, current)
    original = shutil.rmtree

    def interrupted(path: Path) -> None:
        if path == layout.version_dir(old):
            seal.unlink()
            raise PermissionError("interrupted after removing original inventory")
        original(path)

    with monkeypatch.context() as interruption:
        interruption.setattr(public_versions.shutil, "rmtree", interrupted)
        with pytest.raises(PublicRuntimeInstallError, match="cleanup failed"):
            public_versions.remove_inactive_runtime_versions(layout=layout)
    user_file = app / "personal.txt"
    (layout.version_dir(old) / ".DS_Store").write_bytes(b"created after the cleanup snapshot")
    current_view = layout.version_dir(current) / ".DS_Store"
    current_view.write_bytes(b"active folder view")
    if add_user_file:
        user_file.write_bytes(b"user content")
        with pytest.raises(PublicRuntimeInstallError):
            public_versions.remove_inactive_runtime_versions(layout=layout)
        assert user_file.read_bytes() == b"user content"
        user_file.unlink()
    public_versions.remove_inactive_runtime_versions(layout=layout)
    assert current_view.read_bytes() == b"active folder view"
    assert not layout.version_dir(old).exists()
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(current),)
    assert not layout.staging_dir.exists() or not any(layout.staging_dir.iterdir())


def test_candidate_flush_does_not_skip_unreadable_directories(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from collections.abc import Callable, Iterator

    from nexus_web.runtime.availability.package import file_operations

    def denied_walk(
        _root: Path, *, onerror: Callable[[OSError], object] | None = None, **_kwargs: object
    ) -> Iterator[tuple[str, list[str], list[str]]]:
        if onerror is not None:
            onerror(PermissionError("cannot enumerate candidate"))
        return iter(())

    monkeypatch.setattr(file_operations.os, "walk", denied_walk)
    with pytest.raises(PermissionError, match="enumerate candidate"):
        file_operations.fsync_tree(tmp_path)


@pytest.mark.skipif(os.name != "nt", reason="Windows runtime executable location limit")
@pytest.mark.parametrize("entry", ("install", "compatible_update", "resume"))
def test_unlaunchable_windows_destination_preserves_original_before_commit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, entry: str
) -> None:
    from nexus_web.runtime_downloader.compatible_update import commit_compatible_update, compatible_update_pending

    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path)
    monkeypatch.setattr(usage, "runtime_data_root", lambda: tmp_path / "data")
    layout = public_install.public_runtime_layout("windows", "x64")
    old_id = "nexus-web-ui-runtime-windows-x64-old"
    old = layout.package_root(old_id)
    old.mkdir(parents=True)
    (old / "NexusWebUIRuntime.exe").write_bytes(b"original")
    public_runtime.write_ready_sentinel(layout, old_id)
    public_runtime.write_current_pointer(layout, old_id)
    pointer = layout.current_pointer_path.read_bytes()
    candidate = "nexus-web-ui-runtime-windows-x64-" + "x" * 90
    staging = layout.staging_path("new-install")
    (staging / layout.package_leaf_name).mkdir(parents=True)
    pending = None
    if entry == "resume":
        layout.package_root(candidate).mkdir(parents=True)
        (layout.package_root(candidate) / "NexusWebUIRuntime.exe").write_bytes(b"candidate")
        pending = InstallPendingMarker("new-install", old_id, candidate, "publishing")
        public_install_model.write_install_pending_marker(layout, pending)
    with pytest.raises(PublicRuntimeInstallError, match="安装位置过长"):
        if entry == "compatible_update":
            commit_compatible_update(
                layout=layout,
                staging_path=staging,
                transaction_id="new-install",
                package_id=candidate,
                install_id="new-install",
                hooks=PublicRuntimeInstallHooks(),
            )
        else:
            public_install.install_public_runtime_package(
                layout=layout,
                staging_path=staging,
                runtime_version="local",
                package_id=candidate,
                install_id="new-install",
            )
    assert layout.current_pointer_path.read_bytes() == pointer
    assert (old / "NexusWebUIRuntime.exe").read_bytes() == b"original"
    assert layout.version_dir(candidate).exists() == (entry == "resume")
    assert _read_marker(layout) == pending
    assert not compatible_update_pending(layout)


def test_windows_sandbox_preparation_failure_preserves_pointer_and_resumes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path)
    monkeypatch.setattr(usage, "runtime_data_root", lambda: tmp_path / "data")
    layout = public_install.public_runtime_layout("windows", "x64")
    source = tmp_path / "build" / layout.package_leaf_name
    source.mkdir(parents=True)
    (source / "NexusWebUIRuntime.exe").write_bytes(b"bootstrap")
    (source / "nexus_web_ui_runtime.json").write_text(
        json.dumps({"file_sha256": {"NexusWebUIRuntime.exe": "fixture"}}), encoding="utf-8"
    )

    def prepared(_root: Path) -> None:
        pass

    monkeypatch.setattr(public_install, "prepare_windows_runtime_sandbox", prepared)
    public_install.install_public_runtime_package(
        layout=layout,
        source_package_root=source,
        runtime_version="test",
        package_id="nexus-web-ui-runtime-windows-x64-old",
    )

    def fail_sandbox(package_root: Path) -> None:
        assert package_root == layout.package_root("nexus-web-ui-runtime-windows-x64-candidate")
        assert not layout.ready_path("nexus-web-ui-runtime-windows-x64-candidate").exists()
        assert public_runtime.read_current_pointer(layout).package_id == "nexus-web-ui-runtime-windows-x64-old"
        raise PublicRuntimeInstallError("sandbox preparation failed")

    monkeypatch.setattr(public_install, "prepare_windows_runtime_sandbox", fail_sandbox)
    with pytest.raises(PublicRuntimeInstallError, match="sandbox preparation failed"):
        public_install.install_public_runtime_package(
            layout=layout,
            source_package_root=source,
            runtime_version="test",
            package_id="nexus-web-ui-runtime-windows-x64-candidate",
        )
    assert public_runtime.read_current_pointer(layout).package_id == "nexus-web-ui-runtime-windows-x64-old"
    assert not layout.ready_path("nexus-web-ui-runtime-windows-x64-candidate").exists()
    calls: list[Path] = []
    monkeypatch.setattr(public_install, "prepare_windows_runtime_sandbox", calls.append)
    resumed = public_install.install_public_runtime_package(
        layout=layout, source_package_root=source, runtime_version="test"
    )
    assert resumed.package_id == "nexus-web-ui-runtime-windows-x64-candidate"
    assert calls == [layout.package_root("nexus-web-ui-runtime-windows-x64-candidate")]
    assert public_runtime.read_current_pointer(layout).package_id == "nexus-web-ui-runtime-windows-x64-candidate"
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir("nexus-web-ui-runtime-windows-x64-candidate"),)
    assert _read_marker(layout) is None
