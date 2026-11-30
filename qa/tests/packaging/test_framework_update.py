"""Interrupt a real, complete file-set delivery, including originally absent files."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from nexus_web.build_scripts.delivery import framework_update as update
from nexus_web.build_scripts.generators.provider_build import check_build, generate_build
from qa.tests.packaging.test_provider_build import source_tree as _source_fixture

source_tree = _source_fixture


@pytest.fixture
def candidate(source_tree: Path, tmp_path: Path) -> tuple[Path, Path, tuple[str, ...]]:
    generate_build(source_tree)
    target = tmp_path / "target"
    shutil.copytree(source_tree, target)
    (source_tree / "nexus_web/payload.py").write_text("VALUE = 2\n", encoding="utf-8", newline="\n")
    proof = source_tree / "nexus_web/bundles/macos/arm64/bridge.build-proof.json"
    proof.write_text('{"artifact":"new"}\n', encoding="utf-8", newline="\n")
    manifest = source_tree / "blender_manifest.toml"
    manifest.write_text(
        manifest.read_text().replace(
            "paths = [", 'paths = [\n"nexus_web/bundles/macos/arm64/bridge.build-proof.json",'
        ),
        encoding="utf-8",
        newline="\n",
    )
    generate_build(source_tree)
    paths = (
        "nexus_web/payload.py",
        "nexus_web/bundles/macos/arm64/bridge.build-proof.json",
        "blender_manifest.toml",
        "nexus_web/identity/_provider_build.py",
    )
    return source_tree, target, paths


class _Crash(BaseException):
    pass


@pytest.mark.parametrize(
    "phase",
    [
        "prepared",
        "replaced:blender_manifest.toml",
        "replaced:nexus_web/payload.py",
        "replaced:nexus_web/identity/_provider_build.py",
        "verifying",
        "confirmed",
    ],
)
def test_interrupted_delivery_recovers_complete_identity(
    candidate: tuple[Path, Path, tuple[str, ...]], phase: str
) -> None:
    source, target, paths = candidate
    old = {name: (target / name).read_bytes() if (target / name).exists() else None for name in paths}

    old_identity, _ = check_build(target)

    def crash(value: str) -> None:
        if value == phase:
            raise _Crash()

    with pytest.raises(_Crash):
        update.publish_framework_update(
            source=source, target=target, paths=paths, assert_idle=lambda: None, confirm=lambda: None, checkpoint=crash
        )
    assert (target / update._STATE / "state.json").exists()
    update.recover_framework_update(target, assert_idle=lambda: None)
    for name, content in old.items():
        if phase == "confirmed":
            assert (target / name).read_bytes() == (source / name).read_bytes()
        elif content is None:
            assert not (target / name).exists()
        else:
            assert (target / name).read_bytes() == content
    assert check_build(target)[0] == (check_build(source)[0] if phase == "confirmed" else old_identity)
    assert not (target / update._STATE).exists()


def test_confirmation_failure_rolls_back_source_and_proof(candidate: tuple[Path, Path, tuple[str, ...]]) -> None:
    source, target, paths = candidate
    before = check_build(target)[0]

    def fail() -> None:
        raise RuntimeError("first frame failed")

    with pytest.raises(RuntimeError, match="first frame"):
        update.publish_framework_update(
            source=source, target=target, paths=paths, assert_idle=lambda: None, confirm=fail
        )
    assert check_build(target)[0] == before
    assert not (target / paths[1]).exists()


def test_unregistered_edit_is_not_overwritten(candidate: tuple[Path, Path, tuple[str, ...]]) -> None:
    source, target, paths = candidate

    def crash(phase: str) -> None:
        if phase == "prepared":
            raise _Crash()

    with pytest.raises(_Crash):
        update.publish_framework_update(
            source=source, target=target, paths=paths, assert_idle=lambda: None, confirm=lambda: None, checkpoint=crash
        )
    other = target / "nexus_web/page.js"
    other.write_text("user edit")
    with pytest.raises(ValueError, match="Unregistered"):
        update.recover_framework_update(target, assert_idle=lambda: None)
    assert other.read_text() == "user edit"
    assert (target / update._STATE / "state.json").exists()


@pytest.mark.parametrize("confirmed", [False, True])
def test_cleanup_interruption_resumes_without_deleted_backups(
    candidate: tuple[Path, Path, tuple[str, ...]], monkeypatch: pytest.MonkeyPatch, confirmed: bool
) -> None:
    source, target, paths = candidate
    expected = check_build(source if confirmed else target)[0]
    cleanup = update._cleanup

    def interrupted_cleanup(root: Path) -> None:
        shutil.rmtree(root / update._STATE / "old")
        raise _Crash()

    def confirm() -> None:
        if not confirmed:
            raise RuntimeError("confirmation failed")

    monkeypatch.setattr(update, "_cleanup", interrupted_cleanup)
    with pytest.raises(_Crash):
        update.publish_framework_update(
            source=source, target=target, paths=paths, assert_idle=lambda: None, confirm=confirm
        )
    monkeypatch.setattr(update, "_cleanup", cleanup)
    update.recover_framework_update(target, assert_idle=lambda: None)
    assert check_build(target)[0] == expected
    assert not (target / update._STATE).exists()


def test_damaged_backup_rejects_delivery_before_any_active_file_changes(
    candidate: tuple[Path, Path, tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target, paths = candidate
    original = update._replace_service_file
    before = {name: (target / name).read_bytes() if (target / name).exists() else None for name in paths}

    def corrupt_backup(origin: Path, destination: Path) -> None:
        original(origin, destination)
        if destination == target / update._STATE / "old/nexus_web/payload.py":
            destination.write_bytes(b"damaged backup")

    monkeypatch.setattr(update, "_replace_service_file", corrupt_backup)
    with pytest.raises(ValueError, match="snapshot"):
        update.publish_framework_update(
            source=source, target=target, paths=paths, assert_idle=lambda: None, confirm=lambda: None
        )
    assert {name: (target / name).read_bytes() if (target / name).exists() else None for name in paths} == before


@pytest.mark.parametrize("recover", [False, True])
def test_framework_maintenance_cannot_race_a_runtime_transaction(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, recover: bool
) -> None:
    from nexus_web.runtime.availability.package import install
    from nexus_web.runtime.availability.package.install_model import PublicRuntimeInstallError
    from nexus_web.runtime.availability.package.ownership import own_runtime_transaction
    from qa.tests.runtime._runtime_fixtures import _isolated_public_runtime_layout

    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)

    def selected_layout(_platform: str, _arch: str) -> install.PublicRuntimePackageLayout:
        return layout

    monkeypatch.setattr(install, "public_runtime_layout", selected_layout)
    with own_runtime_transaction(layout), pytest.raises(PublicRuntimeInstallError, match="Another coordinator"):
        update.deliver_macos_framework(tmp_path / "source", tmp_path / "target", ("payload.py",), recover=recover)
    assert not (tmp_path / "target").exists()


@pytest.mark.parametrize("recover", [False, True])
def test_windows_framework_maintenance_uses_runtime_ownership(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, recover: bool
) -> None:
    from nexus_web.build_scripts.windows import framework_delivery
    from nexus_web.runtime.availability.package.install_model import PublicRuntimeInstallError
    from nexus_web.runtime.availability.package.ownership import own_runtime_transaction
    from nexus_web.runtime.availability.package.public_runtime import PublicRuntimePackageLayout
    from qa.tests.runtime._runtime_fixtures import _isolated_public_runtime_layout

    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)

    def selected_layout(_platform: str, _arch: str) -> PublicRuntimePackageLayout:
        return layout

    monkeypatch.setattr(framework_delivery, "public_runtime_layout", selected_layout)
    with own_runtime_transaction(layout), pytest.raises(PublicRuntimeInstallError, match="Another coordinator"):
        framework_delivery.deliver_windows_framework(
            tmp_path / "source", tmp_path / "target", ("payload.py",), recover=recover
        )
    assert not (tmp_path / "target").exists()


def test_recovery_restores_recorded_version_after_git_history_advances(
    candidate: tuple[Path, Path, tuple[str, ...]],
) -> None:
    from qa.tests.packaging.test_provider_build import _commit, _git

    source, target, paths = candidate
    old = {name: (target / name).read_bytes() if (target / name).exists() else None for name in paths}
    _commit(source)

    def pulled_update(phase: str) -> None:
        if phase == "verifying":
            _git(target, "fetch", str(source), "HEAD")
            _git(target, "update-ref", "HEAD", "FETCH_HEAD")
            raise _Crash()

    with pytest.raises(_Crash):
        update.publish_framework_update(
            source=source,
            target=target,
            paths=paths,
            assert_idle=lambda: None,
            confirm=lambda: None,
            checkpoint=pulled_update,
        )
    update.recover_framework_update(target, assert_idle=lambda: None)
    assert {name: (target / name).read_bytes() if (target / name).exists() else None for name in paths} == old
    assert not (target / update._STATE).exists()
