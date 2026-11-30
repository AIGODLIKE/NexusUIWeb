from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus_web.build_scripts._shared.runtime_inputs import is_native_input
from nexus_web.build_scripts.windows import build_identity, build_proof, defender, runtime_transaction
from nexus_web.build_scripts.windows.build_identity import (
    WindowsExternalInputIdentity,
    WindowsExternalInputRoots,
    WindowsSourceIdentity,
)
from nexus_web.build_scripts.windows.build_proof import (
    create_windows_build_proof,
    validate_windows_build_proof_for_publication,
)
from nexus_web.build_scripts.windows.runtime_transaction import (
    WindowsPublishStage,
    WindowsPublishTargets,
)
from nexus_web.identity.runtime import DATA_DIR_ENV_NAME, HOME_ENV_NAME, WEB_VERSION_TEXT
from nexus_web.native.abi import supported_bridge_abi
from nexus_web.runtime.availability.package import install as public_install
from nexus_web.runtime.availability.package import origin as runtime_origin
from nexus_web.runtime.availability.package import public_runtime
from nexus_web.runtime.availability.package.install_model import PublicRuntimeInstallError
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime.availability.package.windows import WindowsRuntimeIdentity
from nexus_web.runtime.availability.package.windows_build_proof import WindowsBuildProofError

_CHECKPOINTS = (
    "runtime_published",
    "bridge_committed",
    "bridge_manifest_committed",
    "bridge_proof_committed",
    "resolver_committed",
    "current_committed",
    "identity_verified",
)


def test_defender_selects_latest_platform_by_numeric_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    platform = tmp_path / "Microsoft" / "Windows Defender" / "Platform"
    older = platform / "4.18.9.0" / "MpCmdRun.exe"
    latest = platform / "4.18.10.0" / "MpCmdRun.exe"
    _write_text(older, "older")
    _write_text(latest, "latest")
    monkeypatch.setenv("ProgramData", str(tmp_path))
    monkeypatch.delenv("ProgramFiles", raising=False)

    assert defender._windows_defender_executable() == latest.resolve()


def test_defender_scan_uses_custom_file_scan_without_remediation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    scanner = tmp_path / "MpCmdRun.exe"
    target = tmp_path / "resolver.exe"
    scanner.write_bytes(b"scanner")
    target.write_bytes(b"resolver")
    observed: dict[str, object] = {}

    def run(command: tuple[str, ...], **kwargs: object) -> subprocess.CompletedProcess[str]:
        observed["command"] = command
        observed["kwargs"] = kwargs
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(defender, "_windows_defender_executable", lambda: scanner)
    monkeypatch.setattr(defender.subprocess, "run", run)
    monkeypatch.chdir(tmp_path)

    defender.scan_resolver_with_windows_defender(Path("resolver.exe"))

    assert observed["command"] == (
        str(scanner),
        "-Scan",
        "-ScanType",
        "3",
        "-File",
        str(target.resolve()),
        "-DisableRemediation",
    )
    kwargs = observed["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["timeout"] == 600


@pytest.mark.parametrize(
    ("result", "match"),
    (
        (subprocess.CompletedProcess(("scanner",), 2, "failed", ""), "failed"),
        (subprocess.TimeoutExpired(("scanner",), 600), "could not complete"),
    ),
)
def test_defender_failure_is_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    result: subprocess.CompletedProcess[str] | subprocess.TimeoutExpired,
    match: str,
) -> None:
    scanner = tmp_path / "MpCmdRun.exe"
    scanner.write_bytes(b"scanner")
    monkeypatch.setattr(defender, "_windows_defender_executable", lambda: scanner)

    def run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if isinstance(result, subprocess.TimeoutExpired):
            raise result
        return result

    monkeypatch.setattr(defender.subprocess, "run", run)

    with pytest.raises(PublicRuntimeInstallError, match=match):
        defender.update_windows_defender_signatures()


def _source_identity() -> WindowsSourceIdentity:
    return WindowsSourceIdentity(
        framework_version="0.2.0",
        base_commit="a" * 40,
        content_sha256="b" * 64,
        native_inputs_sha256="b" * 64,
        files=(("nexus_web/source.cc", "c" * 64),),
    )


def _external_inputs(tmp_path: Path) -> tuple[WindowsExternalInputIdentity, ...]:
    return (
        WindowsExternalInputIdentity(
            name="test-sdk",
            root=tmp_path / "external",
            version="1.0",
            content_sha256="d" * 64,
            files=(("input.h", "e" * 64),),
        ),
    )


def _identity(source_identity: WindowsSourceIdentity) -> WindowsRuntimeIdentity:
    return WindowsRuntimeIdentity(
        schema_version=1,
        status="ready",
        kind="windows_nexus_web_ui_runtime",
        platform="windows",
        arch="x64",
        nexus_web_ui_version=WEB_VERSION_TEXT,
        cef_version="test",
        chromium_version="test",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=supported_bridge_abi("windows", "x64"),
        helper_executable="NexusWebUIRuntime.exe",
        required_entries=(),
        file_sha256=(),
        built_from_commit=source_identity.label,
        built_at_utc="2026-07-18T00:00:00Z",
    )


def _layout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> public_runtime.PublicRuntimePackageLayout:
    monkeypatch.setenv(HOME_ENV_NAME, str(tmp_path / "public"))
    monkeypatch.setenv(DATA_DIR_ENV_NAME, str(tmp_path / "data"))
    return public_install.public_runtime_layout("windows", "x64")


def _write_old_current(layout: public_runtime.PublicRuntimePackageLayout, package_id: str) -> None:
    layout.package_root(package_id).mkdir(parents=True)
    public_runtime.write_ready_sentinel(layout, package_id)
    public_runtime.write_current_pointer(layout, package_id)


def _stage(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    runtime_root = tmp_path / "stage" / "runtime"
    runtime_root.mkdir(parents=True)
    (runtime_root / "payload.bin").write_bytes(b"new-runtime")
    (runtime_root / "nexus_web_ui_runtime.json").write_text(
        json.dumps(
            {
                "status": "ready",
                "file_sha256": {"payload.bin": runtime_transaction.sha256_file(runtime_root / "payload.bin")},
            }
        ),
        encoding="utf-8",
    )
    bridge = tmp_path / "stage" / "bridge" / "nexus_web_bridge_windows_x64.dll"
    bridge.parent.mkdir(parents=True)
    bridge.write_bytes(b"new-bridge")
    bridge_manifest = bridge.parent / "bridge.json"
    bridge_manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "status": "ready",
                "platform": "windows",
                "arch": "x64",
                "bridge_filename": bridge.name,
                "bridge_abi": supported_bridge_abi("windows", "x64"),
                "sha256": runtime_transaction.sha256_file(bridge),
            }
        ),
        encoding="utf-8",
    )
    from hashlib import sha256

    from nexus_web.build_scripts._shared.runtime_inputs import freeze_runtime_inputs, input_digest
    from nexus_web.contracts.json import JSONValue, stable_json_file_text
    from qa.tests._paths import REPO_ROOT

    proof: dict[str, JSONValue] = {
        "schema_version": 1,
        "platform": "windows",
        "arch": "x64",
        "target": "bridge",
        "config": "Release",
        "source_identity": "a" * 40 + "+sha256:" + "b" * 64,
        "source_manifest_sha256": "b" * 64,
        "framework_version": "0.2.0",
        "external_inputs": dict.fromkeys(("msvc", "windows-sdk", "vulkan"), "d" * 64),
        "bridge_abi": supported_bridge_abi("windows", "x64"),
        "artifacts": {bridge.name: runtime_transaction.sha256_file(bridge)},
        "native_inputs_sha256": input_digest(freeze_runtime_inputs(REPO_ROOT, "windows", target="bridge").native),
    }
    proof["build_id"] = "windows-x64-" + sha256(stable_json_file_text(proof).encode()).hexdigest()[:24]
    (bridge.parent / "bridge.build-proof.json").write_text(stable_json_file_text(proof))
    resolver = tmp_path / "stage" / "resolver" / "blender_symbol_extractor.exe"
    resolver.parent.mkdir(parents=True)
    resolver.write_bytes(b"new-resolver")
    return runtime_root, bridge, bridge_manifest, resolver


def _publish_stage(tmp_path: Path) -> WindowsPublishStage:
    runtime_root, bridge, bridge_manifest, resolver = _stage(tmp_path)
    return WindowsPublishStage(
        runtime_root=runtime_root,
        bridge=bridge,
        bridge_manifest=bridge_manifest,
        resolver=resolver,
    )


def _targets(tmp_path: Path, *, existing: bool = True) -> WindowsPublishTargets:
    root = tmp_path / "active"
    targets = WindowsPublishTargets(
        bridge=root / "bridge" / "nexus_web_bridge_windows_x64.dll",
        bridge_manifest=root / "bridge" / "bridge.json",
        resolver=root / "resolver" / "blender_symbol_extractor.exe",
    )
    if existing:
        for label, path in (
            ("bridge", targets.bridge),
            ("manifest", targets.bridge_manifest),
            ("proof", targets.bridge.parent / "bridge.build-proof.json"),
            ("resolver", targets.resolver),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"old-{label}".encode())
    return targets


def _patch_validation(monkeypatch: pytest.MonkeyPatch, source_identity: WindowsSourceIdentity) -> None:
    identity = _identity(source_identity)

    def fake_validate_staged_public_runtime_package(**_kwargs: object) -> bool:
        return True

    def fake_load_windows_runtime_identity(_path: Path) -> WindowsRuntimeIdentity:
        return identity

    def fake_validate_windows_runtime_package_deep(*_args: object, **_kwargs: object) -> None:
        return None

    def accept_defender_scan(_path: Path) -> None:
        return None

    monkeypatch.setattr(
        runtime_transaction,
        "validate_staged_public_runtime_package",
        fake_validate_staged_public_runtime_package,
    )
    monkeypatch.setattr(
        runtime_transaction,
        "load_windows_runtime_identity",
        fake_load_windows_runtime_identity,
    )
    monkeypatch.setattr(
        runtime_origin,
        "load_windows_runtime_identity",
        fake_load_windows_runtime_identity,
    )
    monkeypatch.setattr(
        runtime_transaction,
        "validate_windows_runtime_package_deep",
        fake_validate_windows_runtime_package_deep,
    )

    def fake_validate_runtime_build_proof(_root: Path) -> SimpleNamespace:
        return SimpleNamespace(
            source_identity=source_identity.label,
            source_manifest_sha256="1" * 64,
            external_inputs_sha256="2" * 64,
            built_at_utc=identity.built_at_utc,
        )

    def fake_validate_publication_build_proof(
        _root: Path,
        *,
        source_identity: WindowsSourceIdentity,
        external_inputs: tuple[WindowsExternalInputIdentity, ...],
        built_at_utc: str,
    ) -> SimpleNamespace:
        del external_inputs
        return SimpleNamespace(source_identity=source_identity.label, built_at_utc=built_at_utc)

    monkeypatch.setattr(
        runtime_transaction,
        "validate_windows_runtime_build_proof",
        fake_validate_runtime_build_proof,
    )
    monkeypatch.setattr(
        runtime_transaction,
        "validate_windows_build_proof_for_publication",
        fake_validate_publication_build_proof,
    )
    monkeypatch.setattr(runtime_transaction, "_update_windows_defender_signatures", lambda: None)
    monkeypatch.setattr(runtime_transaction, "_scan_resolver_with_windows_defender", accept_defender_scan)


def _old_target_bytes(targets: WindowsPublishTargets) -> dict[str, bytes]:
    return {
        "bridge": targets.bridge.read_bytes(),
        "manifest": targets.bridge_manifest.read_bytes(),
        "proof": (targets.bridge.parent / "bridge.build-proof.json").read_bytes(),
        "resolver": targets.resolver.read_bytes(),
    }


@pytest.mark.parametrize("checkpoint", _CHECKPOINTS)
def test_windows_publish_failure_restores_every_old_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    checkpoint: str,
) -> None:
    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    old_package_id = "nexus-web-ui-runtime-windows-x64-old"
    _write_old_current(layout, old_package_id)
    old_current = layout.current_pointer_path.read_bytes()
    old_root = layout.package_root(old_package_id)
    old_payload = old_root / "payload.bin"
    old_payload.write_bytes(b"old-runtime")
    old_identity = runtime_transaction.runtime_identity_path(old_root)
    old_identity_bytes = json.dumps(
        {"file_sha256": {old_payload.name: runtime_transaction.sha256_file(old_payload)}}
    ).encode()
    old_identity.write_bytes(old_identity_bytes)
    stage = _publish_stage(tmp_path)
    targets = _targets(tmp_path)
    old_targets = _old_target_bytes(targets)

    def fail_at(observed: str) -> None:
        if observed == checkpoint:
            raise OSError(f"injected failure at {checkpoint}")

    with pytest.raises(PublicRuntimeInstallError, match="previous identity was restored"):
        runtime_transaction.publish_windows_runtime_transaction(
            config="Release",
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            layout=layout,
            stage=stage,
            targets=targets,
            rollback_parent=tmp_path / "rollback",
            checkpoint_hook=fail_at,
            verify_processes_stopped=False,
        )

    assert layout.current_pointer_path.read_bytes() == old_current
    assert old_payload.read_bytes() == b"old-runtime"
    assert old_identity.read_bytes() == old_identity_bytes
    assert _old_target_bytes(targets) == old_targets
    assert not tuple(layout.versions_dir.glob("nexus-web-ui-runtime-windows-x64-local-release-*"))


def test_windows_publish_success_commits_current_last_and_cleans_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    old_package_id = "nexus-web-ui-runtime-windows-x64-old"
    _write_old_current(layout, old_package_id)
    stage = _publish_stage(tmp_path)
    targets = _targets(tmp_path)
    checkpoints: list[str] = []
    scanned: list[Path] = []
    monkeypatch.setattr(runtime_transaction, "_scan_resolver_with_windows_defender", scanned.append)

    result = runtime_transaction.publish_windows_runtime_transaction(
        config="Release",
        source_identity=source_identity,
        external_inputs=_external_inputs(tmp_path),
        native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
        layout=layout,
        stage=stage,
        targets=targets,
        rollback_parent=tmp_path / "rollback",
        checkpoint_hook=checkpoints.append,
        verify_processes_stopped=False,
    )

    assert public_runtime.read_current_pointer(layout).package_id == result.package_id
    assert targets.bridge.read_bytes() == stage.bridge.read_bytes()
    assert targets.bridge_manifest.read_bytes() == stage.bridge_manifest.read_bytes()
    assert targets.resolver.read_bytes() == stage.resolver.read_bytes()
    assert checkpoints == list(_CHECKPOINTS)
    assert len(scanned) == 2
    assert not scanned[0].exists()
    assert scanned[1] == targets.resolver
    assert not result.rollback_root.exists()
    assert not (tmp_path / "rollback/active.json").exists()
    assert result.package_root.joinpath("payload.bin").read_bytes() == b"new-runtime"
    assert not layout.version_dir(old_package_id).exists()
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(result.package_id),)


def test_windows_publish_rolls_back_when_final_defender_scan_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    old_package_id = "nexus-web-ui-runtime-windows-x64-old"
    _write_old_current(layout, old_package_id)
    old_current = layout.current_pointer_path.read_bytes()
    stage = _publish_stage(tmp_path)
    targets = _targets(tmp_path)
    old_targets = _old_target_bytes(targets)
    scan_count = 0

    def fail_final_scan(_path: Path) -> None:
        nonlocal scan_count
        scan_count += 1
        if scan_count == 2:
            raise PublicRuntimeInstallError("injected Defender detection")

    monkeypatch.setattr(runtime_transaction, "_scan_resolver_with_windows_defender", fail_final_scan)

    with pytest.raises(PublicRuntimeInstallError, match="previous identity was restored"):
        runtime_transaction.publish_windows_runtime_transaction(
            config="Release",
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            layout=layout,
            stage=stage,
            targets=targets,
            rollback_parent=tmp_path / "rollback",
            verify_processes_stopped=False,
        )

    assert scan_count == 2
    assert layout.current_pointer_path.read_bytes() == old_current
    assert _old_target_bytes(targets) == old_targets


def test_windows_publish_rollback_restores_originally_missing_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    stage = _publish_stage(tmp_path)
    targets = _targets(tmp_path, existing=False)

    def fail_after_resolver(checkpoint: str) -> None:
        if checkpoint == "resolver_committed":
            raise OSError("injected missing-target rollback")

    with pytest.raises(PublicRuntimeInstallError):
        runtime_transaction.publish_windows_runtime_transaction(
            config="Release",
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            layout=layout,
            stage=stage,
            targets=targets,
            rollback_parent=tmp_path / "rollback",
            checkpoint_hook=fail_after_resolver,
            verify_processes_stopped=False,
        )

    assert not targets.bridge.exists()
    assert not targets.bridge_manifest.exists()
    assert not (targets.bridge.parent / "bridge.build-proof.json").exists()
    assert not targets.resolver.exists()
    assert not layout.current_pointer_path.exists()


@pytest.mark.parametrize("restore_label", ("bridge", "bridge_proof"))
def test_windows_publish_preserves_complete_new_identity_when_active_restore_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    restore_label: str,
) -> None:
    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    old_package_id = "nexus-web-ui-runtime-windows-x64-old"
    _write_old_current(layout, old_package_id)
    stage = _publish_stage(tmp_path)
    targets = _targets(tmp_path)
    original_restore = runtime_transaction._restore_file_snapshot
    proof = targets.bridge.parent / "bridge.build-proof.json"
    failed_target = proof if restore_label == "bridge_proof" else targets.bridge

    def fail_active_restore(snapshot: runtime_transaction._FileSnapshot) -> None:
        if snapshot.target == failed_target:
            raise OSError("injected active file restore failure")
        original_restore(snapshot)

    monkeypatch.setattr(runtime_transaction, "_restore_file_snapshot", fail_active_restore)

    def fail_after_current(checkpoint: str) -> None:
        if checkpoint == "current_committed":
            raise OSError("injected publish failure")

    with pytest.raises(PublicRuntimeInstallError, match=f"rollback also failed: restore {restore_label}:"):
        runtime_transaction.publish_windows_runtime_transaction(
            config="Release",
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            layout=layout,
            stage=stage,
            targets=targets,
            rollback_parent=tmp_path / "rollback",
            checkpoint_hook=fail_after_current,
            verify_processes_stopped=False,
        )

    current_package_id = public_runtime.read_current_pointer(layout).package_id
    assert current_package_id != old_package_id
    assert layout.version_dir(current_package_id).is_dir()
    assert targets.bridge.read_bytes() == stage.bridge.read_bytes()
    assert targets.bridge_manifest.read_bytes() == stage.bridge_manifest.read_bytes()
    assert proof.read_bytes() == (stage.bridge.parent / proof.name).read_bytes()
    assert targets.resolver.read_bytes() == stage.resolver.read_bytes()


def test_windows_publish_preserves_current_runtime_when_current_restore_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    _write_old_current(layout, "nexus-web-ui-runtime-windows-x64-old")
    stage = _publish_stage(tmp_path)
    targets = _targets(tmp_path)
    original_restore = runtime_transaction._restore_file_snapshot

    def fail_current_restore(snapshot: runtime_transaction._FileSnapshot) -> None:
        if snapshot.target == layout.current_pointer_path:
            raise OSError("injected current restore failure")
        original_restore(snapshot)

    monkeypatch.setattr(runtime_transaction, "_restore_file_snapshot", fail_current_restore)

    def fail_after_current(checkpoint: str) -> None:
        if checkpoint == "current_committed":
            raise OSError("injected publish failure")

    with pytest.raises(PublicRuntimeInstallError, match="complete new identity was preserved"):
        runtime_transaction.publish_windows_runtime_transaction(
            config="Release",
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            layout=layout,
            stage=stage,
            targets=targets,
            rollback_parent=tmp_path / "rollback",
            checkpoint_hook=fail_after_current,
            verify_processes_stopped=False,
        )

    current_package_id = public_runtime.read_current_pointer(layout).package_id
    assert current_package_id != "nexus-web-ui-runtime-windows-x64-old"
    assert layout.version_dir(current_package_id).is_dir()
    assert targets.bridge.read_bytes() == stage.bridge.read_bytes()
    assert targets.bridge_manifest.read_bytes() == stage.bridge_manifest.read_bytes()
    assert targets.resolver.read_bytes() == stage.resolver.read_bytes()


def test_windows_publish_commits_frozen_stage_after_original_stage_changes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    stage = _publish_stage(tmp_path)
    targets = _targets(tmp_path)
    expected = {
        "bridge": stage.bridge.read_bytes(),
        "bridge_manifest": stage.bridge_manifest.read_bytes(),
        "resolver": stage.resolver.read_bytes(),
    }

    def mutate_original_stage(checkpoint: str) -> None:
        if checkpoint == "runtime_published":
            for path in (stage.bridge, stage.bridge_manifest, stage.resolver):
                path.write_bytes(b"tampered-after-freeze")

    result = runtime_transaction.publish_windows_runtime_transaction(
        config="Release",
        source_identity=source_identity,
        external_inputs=_external_inputs(tmp_path),
        native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
        layout=layout,
        stage=stage,
        targets=targets,
        rollback_parent=tmp_path / "rollback",
        checkpoint_hook=mutate_original_stage,
        verify_processes_stopped=False,
    )

    assert public_runtime.read_current_pointer(layout).package_id == result.package_id
    assert targets.bridge.read_bytes() == expected["bridge"]
    assert targets.bridge_manifest.read_bytes() == expected["bridge_manifest"]
    assert targets.resolver.read_bytes() == expected["resolver"]


def test_source_identity_changes_with_path_or_content(tmp_path: Path) -> None:
    (tmp_path / "nexus_web/cef/helper_src/common").mkdir(parents=True)
    first = tmp_path / "nexus_web/cef/helper_src/common/first.cc"
    second = tmp_path / "nexus_web/cef/helper_src/common/second.cc"
    first.write_text("one", encoding="utf-8")
    second.write_text("two", encoding="utf-8")

    identity = build_identity._identity_from_relative_paths(
        tmp_path,
        base_commit="a" * 40,
        framework_version="0.2.0",
        relative_paths=("nexus_web/cef/helper_src/common/first.cc", "nexus_web/cef/helper_src/common/second.cc"),
    )
    second.write_text("changed", encoding="utf-8")
    changed_content = build_identity._identity_from_relative_paths(
        tmp_path,
        base_commit="a" * 40,
        framework_version="0.2.0",
        relative_paths=("nexus_web/cef/helper_src/common/first.cc", "nexus_web/cef/helper_src/common/second.cc"),
    )
    renamed = tmp_path / "nexus_web/cef/helper_src/common/renamed.cc"
    renamed.write_text("changed", encoding="utf-8")
    changed_path = build_identity._identity_from_relative_paths(
        tmp_path,
        base_commit="a" * 40,
        framework_version="0.2.0",
        relative_paths=("nexus_web/cef/helper_src/common/first.cc", "nexus_web/cef/helper_src/common/renamed.cc"),
    )

    assert identity.content_sha256 != changed_content.content_sha256
    assert changed_content.content_sha256 != changed_path.content_sha256


def test_source_identity_is_independent_of_input_order(tmp_path: Path) -> None:
    (tmp_path / "nexus_web/cef/helper_src/common").mkdir(parents=True)
    (tmp_path / "nexus_web/cef/helper_src/common/first.cc").write_text("one", encoding="utf-8")
    (tmp_path / "nexus_web/cef/helper_src/common/second.cc").write_text("two", encoding="utf-8")

    forward = build_identity._identity_from_relative_paths(
        tmp_path,
        base_commit="a" * 40,
        framework_version="0.2.0",
        relative_paths=("nexus_web/cef/helper_src/common/first.cc", "nexus_web/cef/helper_src/common/second.cc"),
    )
    reverse = build_identity._identity_from_relative_paths(
        tmp_path,
        base_commit="a" * 40,
        framework_version="0.2.0",
        relative_paths=("nexus_web/cef/helper_src/common/second.cc", "nexus_web/cef/helper_src/common/first.cc"),
    )

    assert forward == reverse


def test_frozen_manifest_hashes_match_the_exact_persisted_files(tmp_path: Path) -> None:
    source_identity = _source_identity()
    external_inputs = _external_inputs(tmp_path)
    source_manifest = tmp_path / "source_identity.json"
    external_manifest = tmp_path / "external_inputs.json"

    build_identity.write_windows_source_identity(source_manifest, source_identity)
    build_identity.write_windows_external_input_identities(external_manifest, external_inputs)

    assert build_identity.windows_source_identity_manifest_sha256(source_identity) == runtime_transaction.sha256_file(
        source_manifest
    )
    assert build_identity.windows_external_inputs_manifest_sha256(external_inputs) == runtime_transaction.sha256_file(
        external_manifest
    )


def test_build_proof_binds_helper_and_frozen_manifests(tmp_path: Path) -> None:
    source_identity = _source_identity()
    external_inputs = (
        WindowsExternalInputIdentity(
            name="cef",
            root=tmp_path / "cef",
            version="cef-test",
            content_sha256="d" * 64,
            files=(("libcef.dll", "e" * 64),),
        ),
    )
    source_manifest = tmp_path / "source_identity.json"
    external_manifest = tmp_path / "external_inputs.json"
    helper = tmp_path / "NexusWebUIRuntime.exe"
    proof_path = tmp_path / "nexus_web_ui_runtime_build_proof.json"
    build_identity.write_windows_source_identity(source_manifest, source_identity)
    build_identity.write_windows_external_input_identities(external_manifest, external_inputs)
    helper.write_bytes(b"built-helper")
    helper.with_suffix(".dll").write_bytes(b"built-helper-library")

    proof = create_windows_build_proof(
        helper_path=helper,
        source_identity_path=source_manifest,
        external_inputs_path=external_manifest,
        config="Release",
        output_path=proof_path,
        built_at_utc="2026-08-03T00:00:00Z",
    )

    assert proof.source_identity == source_identity.label
    assert proof.source_manifest_sha256 == runtime_transaction.sha256_file(source_manifest)
    assert proof.external_inputs_sha256 == runtime_transaction.sha256_file(external_manifest)
    assert proof.helper_sha256 == runtime_transaction.sha256_file(helper)
    assert proof.helper_library_sha256 == runtime_transaction.sha256_file(helper.with_suffix(".dll"))
    assert proof.cef_input_identity == "cef-test+sha256:" + "d" * 64
    helper.with_suffix(".dll").write_bytes(b"tampered-helper-library")
    with pytest.raises(WindowsBuildProofError, match="Helper library"):
        runtime_transaction.validate_windows_runtime_build_proof(tmp_path)
    helper.with_suffix(".dll").write_bytes(b"built-helper-library")

    validate_windows_build_proof_for_publication(
        tmp_path,
        source_identity=source_identity,
        external_inputs=external_inputs,
        built_at_utc="2026-08-03T00:00:00Z",
    )
    changed_external_inputs = (
        WindowsExternalInputIdentity(
            name="cef",
            root=tmp_path / "cef",
            version="cef-test",
            content_sha256="f" * 64,
            files=(("libcef.dll", "e" * 64),),
        ),
    )
    with pytest.raises(WindowsBuildProofError, match="external inputs"):
        validate_windows_build_proof_for_publication(
            tmp_path,
            source_identity=source_identity,
            external_inputs=changed_external_inputs,
            built_at_utc="2026-08-03T00:00:00Z",
        )


def test_build_proof_cli_starts_outside_the_repository(tmp_path: Path) -> None:
    completed = subprocess.run(
        (sys.executable, str(Path(build_proof.__file__)), "--help"),
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    assert "--source-identity" in completed.stdout


def test_windows_build_id_changes_when_rebuild_time_changes(tmp_path: Path) -> None:
    source_identity = _source_identity()
    external_inputs = (
        WindowsExternalInputIdentity(
            name="cef",
            root=tmp_path / "cef",
            version="cef-test",
            content_sha256="d" * 64,
            files=(("libcef.dll", "e" * 64),),
        ),
    )
    source_manifest = tmp_path / "source_identity.json"
    external_manifest = tmp_path / "external_inputs.json"
    helper = tmp_path / "NexusWebUIRuntime.exe"
    build_identity.write_windows_source_identity(source_manifest, source_identity)
    build_identity.write_windows_external_input_identities(external_manifest, external_inputs)
    helper.write_bytes(b"built-helper")
    helper.with_suffix(".dll").write_bytes(b"built-helper-library")

    first = create_windows_build_proof(
        helper_path=helper,
        source_identity_path=source_manifest,
        external_inputs_path=external_manifest,
        config="Release",
        output_path=tmp_path / "first.json",
        built_at_utc="2026-08-03T00:00:00Z",
    )
    second = create_windows_build_proof(
        helper_path=helper,
        source_identity_path=source_manifest,
        external_inputs_path=external_manifest,
        config="Release",
        output_path=tmp_path / "second.json",
        built_at_utc="2026-08-03T00:00:01Z",
    )

    assert first.build_id != second.build_id


def test_windows_external_inputs_record_paths_versions_and_detect_drift(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cef_root = tmp_path / "cef"
    _write_text(cef_root / "CMakeLists.txt", "cef")
    _write_text(cef_root / "LICENSE.txt", "license")
    _write_text(cef_root / "CREDITS.html", "credits")
    _write_text(cef_root / "cmake" / "cef.cmake", "cmake")
    cef_version_header = cef_root / "include" / "cef_version.h"
    _write_text(cef_version_header, '#define CEF_VERSION "144.0.25"\n')
    _write_text(cef_root / "libcef_dll" / "wrapper.cc", "wrapper")
    _write_text(cef_root / "Release" / "libcef.lib", "cef-lib")
    _write_text(cef_root / "Release" / "bootstrap.exe", "cef-bootstrap")
    _write_text(cef_root / "Resources" / "icudtl.dat", "resources")

    vulkan_sdk = tmp_path / "1.4.350.0"
    vulkan_header = vulkan_sdk / "Include" / "vulkan" / "vulkan.h"
    _write_text(vulkan_header, "vulkan")
    video_header = vulkan_sdk / "Include" / "vk_video" / "vulkan_video_codec_h264std.h"
    _write_text(video_header, "video-header")
    _write_text(vulkan_sdk / "Lib" / "vulkan-1.lib", "vulkan-lib")

    vs_root = tmp_path / "Microsoft Visual Studio" / "2022" / "Community"
    msvc_root = vs_root / "VC" / "Tools" / "MSVC" / "14.44.35207"
    _write_text(vs_root / "VC" / "Auxiliary" / "Build" / "vcvars64.bat", "vcvars")
    _write_text(msvc_root / "bin" / "Hostx64" / "x64" / "cl.exe", "cl")
    _write_text(msvc_root / "bin" / "Hostx64" / "x64" / "link.exe", "link")
    compiler_dll = msvc_root / "bin" / "Hostx64" / "x64" / "c1xx.dll"
    _write_text(compiler_dll, "compiler-dll")
    _write_text(msvc_root / "include" / "vcruntime.h", "msvc-header")
    _write_text(msvc_root / "lib" / "x64" / "libcmt.lib", "msvc-lib")
    _write_text(
        vs_root / "Common7" / "IDE" / "CommonExtensions" / "Microsoft" / "CMake" / "Ninja" / "ninja.exe",
        "ninja",
    )

    windows_sdk = tmp_path / "Windows Kits" / "10"
    windows_sdk_version = "10.0.26100.0"
    _write_text(windows_sdk / "bin" / windows_sdk_version / "x64" / "rc.exe", "rc")
    resource_compiler_dll = windows_sdk / "bin" / windows_sdk_version / "x64" / "rcdll.dll"
    _write_text(resource_compiler_dll, "resource-compiler-dll")
    _write_text(windows_sdk / "Include" / windows_sdk_version / "um" / "windows.h", "sdk-header")
    _write_text(windows_sdk / "Lib" / windows_sdk_version / "um" / "x64" / "kernel32.lib", "sdk-lib")
    _write_text(windows_sdk / "Lib" / windows_sdk_version / "ucrt" / "x64" / "libucrt.lib", "ucrt-lib")

    cmake = tmp_path / "CMake" / "bin" / "cmake.exe"
    _write_text(cmake, "cmake")
    cmake_module = tmp_path / "CMake" / "share" / "cmake-4.1" / "Modules" / "CMakeCInformation.cmake"
    _write_text(cmake_module, "cmake-module")
    monkeypatch.setenv("VCToolsInstallDir", str(msvc_root))
    monkeypatch.setenv("WindowsSdkDir", str(windows_sdk))
    monkeypatch.setenv("WindowsSDKVersion", windows_sdk_version + "\\")

    def select_test_tool(name: str) -> Path:
        assert name == "cmake.exe"
        return cmake

    monkeypatch.setattr(build_identity, "_selected_tool", select_test_tool)

    roots = WindowsExternalInputRoots(
        config="Release",
        cef_root=cef_root,
        vulkan_sdk=vulkan_sdk,
        vs_root=vs_root,
    )
    with pytest.raises(PublicRuntimeInstallError, match="does not match the pinned runtime version"):
        build_identity.freeze_windows_external_inputs(roots)
    pinned_cef_version = build_identity.load_cef_build_config(build_identity.WINDOWS_CEF_PLATFORM_KEY).cef_version
    cef_version_header.write_text(f'#define CEF_VERSION "{pinned_cef_version}"\n', encoding="utf-8")
    identities = build_identity.freeze_windows_external_inputs(roots)

    assert tuple(identity.name for identity in identities) == ("cef", "vulkan", "msvc", "windows-sdk", "cmake", "ninja")
    assert identities[0].version == pinned_cef_version
    assert identities[0].root == cef_root.resolve()
    assert identities[1].version == "1.4.350.0"
    assert identities[2].version == "14.44.35207"
    assert identities[3].version == windows_sdk_version

    for path, original in (
        (compiler_dll, "compiler-dll"),
        (resource_compiler_dll, "resource-compiler-dll"),
        (cmake_module, "cmake-module"),
        (video_header, "video-header"),
    ):
        path.write_text("changed", encoding="utf-8")
        with pytest.raises(PublicRuntimeInstallError, match="external inputs changed"):
            build_identity.assert_windows_external_inputs_unchanged(roots, identities)
        path.write_text(original, encoding="utf-8")

    vulkan_header.write_text("changed", encoding="utf-8")
    with pytest.raises(PublicRuntimeInstallError, match="external inputs changed"):
        build_identity.assert_windows_external_inputs_unchanged(roots, identities)


def test_windows_source_identity_filter_covers_product_sources_but_not_binaries() -> None:
    assert not is_native_input("windows", "nexus_web/contracts/json.py")
    assert not is_native_input("windows", "nexus_web/cef/protocol.py")
    assert not is_native_input("windows", "nexus_web/__init__.py")
    assert is_native_input("windows", "assets/brand/nexus-web-icon.ico")
    assert not is_native_input("windows", "nexus_web/bundles/windows/x64/bridge.json")
    assert not is_native_input("windows", "nexus_web/native/symbols/blender_pdb_resolver/blender_symbol_extractor.exe")


def test_publish_stage_rejects_manifest_for_another_platform(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    runtime_root, bridge, manifest, resolver = _stage(tmp_path)
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "status": "ready",
                "platform": "macos",
                "arch": "arm64",
                "bridge_filename": "libnexus_web_bridge_macos_arm64.dylib",
                "bridge_abi": supported_bridge_abi("macos", "arm64"),
                "sha256": runtime_transaction.sha256_file(bridge),
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(PublicRuntimeInstallError, match="Windows x64"):
        runtime_transaction.validate_windows_publish_stage(
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            runtime_root=runtime_root,
            bridge=bridge,
            bridge_manifest=manifest,
            resolver=resolver,
        )


@pytest.mark.parametrize("message", ("frozen source manifest", "frozen external inputs"))
def test_publish_stage_rejects_build_proof_detached_from_frozen_manifests(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    message: str,
) -> None:
    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)

    def reject_detached_proof(
        _root: Path,
        *,
        source_identity: WindowsSourceIdentity,
        external_inputs: tuple[WindowsExternalInputIdentity, ...],
        built_at_utc: str,
    ) -> None:
        del source_identity, external_inputs, built_at_utc
        raise WindowsBuildProofError(message)

    monkeypatch.setattr(
        runtime_transaction,
        "validate_windows_build_proof_for_publication",
        reject_detached_proof,
    )
    runtime_root, bridge, manifest, resolver = _stage(tmp_path)

    with pytest.raises(PublicRuntimeInstallError, match=message):
        runtime_transaction.validate_windows_publish_stage(
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            runtime_root=runtime_root,
            bridge=bridge,
            bridge_manifest=manifest,
            resolver=resolver,
        )


def test_runtime_process_check_rejects_active_blender(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=("tasklist.exe",),
            returncode=0,
            stdout='"Blender.exe","123","Console","1","1,024 K"\n',
            stderr="",
        )

    from nexus_web.build_scripts.windows import process_check

    monkeypatch.setattr(process_check.subprocess, "run", fake_run)

    with pytest.raises(PublicRuntimeInstallError, match="blender.exe"):
        runtime_transaction.assert_windows_runtime_processes_stopped()


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("fail_confirmation", (False, True))
def test_combined_delivery_keeps_old_runtime_until_confirmation_and_restores_framework(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fail_confirmation: bool
) -> None:
    from nexus_web.build_scripts.delivery import framework_update
    from nexus_web.build_scripts.generators import provider_build
    from nexus_web.build_scripts.windows.runtime_transaction import WindowsFrameworkDelivery

    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    old_package_id = "nexus-web-ui-runtime-windows-x64-old"
    _write_old_current(layout, old_package_id)
    source, destination = tmp_path / "candidate", tmp_path / "checkout"
    name = "nexus_web/identity/_provider_build.py"
    _write_text(source / name, "new-framework")
    _write_text(destination / name, "old-framework")

    def accept_identity(root: Path) -> None:
        return None

    monkeypatch.setattr(framework_update, "_content_identity", accept_identity)
    monkeypatch.setattr(provider_build, "check_build", accept_identity)

    def inventory(root: Path, extra: tuple[str, ...]) -> dict[str, str]:
        return {name: (root / name).read_text()}

    monkeypatch.setattr(framework_update, "_inventory", inventory)
    stage = _publish_stage(tmp_path)
    targets = _targets(tmp_path)
    previous = _old_target_bytes(targets)
    confirmed: list[Path] = []

    def confirm(runtime: Path) -> None:
        from nexus_web.runtime.availability.package.file_lock import SystemFileLock
        from nexus_web.runtime.availability.package.ownership import own_runtime_transaction

        with SystemFileLock(layout.lock_path):
            pass
        with pytest.raises(PublicRuntimeInstallError, match="Another coordinator"):
            with own_runtime_transaction(layout):
                pytest.fail("A second installer acquired the maintenance transaction")
        assert (destination / name).read_text() == "new-framework"
        assert not layout.version_dir(old_package_id).exists()
        assert len(tuple((layout.root / "rollback").glob("*/" + old_package_id))) == 1
        assert public_runtime.resolve_current_runtime_package(layout).status.value == "available"
        assert targets.resolver.read_bytes() == stage.resolver.read_bytes()
        confirmed.append(runtime)
        if fail_confirmation:
            raise PublicRuntimeInstallError("confirmation failed")

    from dataclasses import replace

    stage = replace(stage, framework=WindowsFrameworkDelivery(source, destination, (name,)), confirm_runtime=confirm)

    def publish() -> runtime_transaction.WindowsPublishResult:
        return runtime_transaction.publish_windows_runtime_transaction(
            config="Release",
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            layout=layout,
            stage=stage,
            targets=targets,
            rollback_parent=tmp_path / "rollback",
            verify_processes_stopped=False,
        )

    if fail_confirmation:
        with pytest.raises(PublicRuntimeInstallError, match="previous identity was restored"):
            publish()
        assert (destination / name).read_text() == "old-framework"
        assert _old_target_bytes(targets) == previous
        assert public_runtime.read_current_pointer(layout).package_id == old_package_id
        assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(old_package_id),)
    else:
        result = publish()
        assert (destination / name).read_text() == "new-framework"
        assert confirmed == [result.package_root]
        assert not layout.version_dir(old_package_id).exists()
    assert confirmed and not (tmp_path / "rollback/active.json").exists()
    assert not any((layout.root / "rollback").iterdir())


def test_confirmed_cleanup_interruption_resumes_without_rolling_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from nexus_web.build_scripts.windows import runtime_recovery

    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    _write_old_current(layout, "nexus-web-ui-runtime-windows-x64-old")
    stage, targets = _publish_stage(tmp_path), _targets(tmp_path)

    def fail_cleanup(**kwargs: object) -> None:
        raise OSError("cleanup interrupted")

    monkeypatch.setattr(runtime_transaction, "remove_inactive_runtime_versions", fail_cleanup)
    with pytest.raises(OSError, match="cleanup interrupted"):
        runtime_transaction.publish_windows_runtime_transaction(
            config="Release",
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            layout=layout,
            stage=stage,
            targets=targets,
            rollback_parent=tmp_path / "rollback",
            verify_processes_stopped=False,
        )
    selected = public_runtime.read_current_pointer(layout).package_id
    assert selected != "nexus-web-ui-runtime-windows-x64-old"
    monkeypatch.setattr(runtime_recovery, "assert_windows_runtime_processes_stopped", lambda: None)
    runtime_recovery.recover_windows_runtime_transaction(layout=layout, rollback_parent=tmp_path / "rollback")
    assert public_runtime.read_current_pointer(layout).package_id == selected
    assert targets.resolver.read_bytes() == stage.resolver.read_bytes()
    assert not (tmp_path / "rollback/active.json").exists()
    assert len(tuple(layout.versions_dir.iterdir())) == 1


@pytest.mark.parametrize("after_stash", (False, True))
@pytest.mark.parametrize("changed_target", (False, True))
def test_unconfirmed_interruption_recovers_the_original_pointer_and_artifacts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, after_stash: bool, changed_target: bool
) -> None:
    from dataclasses import replace

    from nexus_web.build_scripts.windows import runtime_recovery

    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    old_id = "nexus-web-ui-runtime-windows-x64-old"
    _write_old_current(layout, old_id)
    stage, targets = _publish_stage(tmp_path), _targets(tmp_path)
    previous = _old_target_bytes(targets)

    def interrupted(checkpoint: str) -> None:
        if checkpoint == "current_committed" and not after_stash:
            raise KeyboardInterrupt("simulated process termination")

    def interrupted_confirmation(runtime: Path) -> None:
        raise KeyboardInterrupt("simulated process termination after old runtime was retained")

    if after_stash:
        stage = replace(stage, confirm_runtime=interrupted_confirmation)

    def process_died(**kwargs: object) -> list[str]:
        return []

    monkeypatch.setattr(runtime_transaction, "_rollback_transaction", process_died)
    with pytest.raises(KeyboardInterrupt):
        runtime_transaction.publish_windows_runtime_transaction(
            config="Release",
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            layout=layout,
            stage=stage,
            targets=targets,
            rollback_parent=tmp_path / "rollback",
            verify_processes_stopped=False,
            checkpoint_hook=interrupted,
        )
    assert public_runtime.read_current_pointer(layout).package_id != old_id
    assert layout.version_dir(old_id).is_dir() is not after_stash
    monkeypatch.setattr(runtime_recovery, "assert_windows_runtime_processes_stopped", lambda: None)
    if changed_target:
        candidate = targets.resolver.read_bytes()
        targets.resolver.write_bytes(b"independent change")
        with pytest.raises(PublicRuntimeInstallError, match="independently modified"):
            runtime_recovery.recover_windows_runtime_transaction(layout=layout, rollback_parent=tmp_path / "rollback")
        assert layout.version_dir(old_id).is_dir() is not after_stash
        targets.resolver.write_bytes(candidate)
    runtime_recovery.recover_windows_runtime_transaction(layout=layout, rollback_parent=tmp_path / "rollback")
    assert public_runtime.read_current_pointer(layout).package_id == old_id
    assert _old_target_bytes(targets) == previous
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(old_id),)
    assert not (tmp_path / "rollback/active.json").exists()


def test_retained_runtime_cleanup_interruption_keeps_new_selection_and_resumes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from dataclasses import replace

    from nexus_web.build_scripts.windows import runtime_recovery
    from nexus_web.runtime.availability.package.cleanup_snapshot import write_cleanup_snapshot
    from nexus_web.runtime.availability.package.inventory import assert_owned_runtime_version

    source_identity = _source_identity()
    _patch_validation(monkeypatch, source_identity)
    layout = _layout(monkeypatch, tmp_path)
    _write_old_current(layout, "nexus-web-ui-runtime-windows-x64-old")

    def confirm(_runtime: Path) -> None:
        return None

    stage = replace(_publish_stage(tmp_path), confirm_runtime=confirm)
    targets = _targets(tmp_path)
    original = runtime_recovery.remove_owned_runtime_version

    def partial_cleanup(layout: public_runtime.PublicRuntimePackageLayout, path: Path) -> None:
        write_cleanup_snapshot(layout, path, assert_owned_runtime_version(layout, path))
        (path / "ready.json").unlink()
        raise OSError("retained cleanup interrupted")

    monkeypatch.setattr(runtime_recovery, "remove_owned_runtime_version", partial_cleanup)
    with pytest.raises(OSError, match="retained cleanup interrupted"):
        runtime_transaction.publish_windows_runtime_transaction(
            config="Release",
            source_identity=source_identity,
            external_inputs=_external_inputs(tmp_path),
            native_layout=public_install.native_layout_for_public_runtime("windows", "x64"),
            layout=layout,
            stage=stage,
            targets=targets,
            rollback_parent=tmp_path / "rollback",
            verify_processes_stopped=False,
        )
    selected = public_runtime.read_current_pointer(layout).package_id
    assert public_runtime.resolve_current_runtime_package(layout).status.value == "available"
    monkeypatch.setattr(runtime_recovery, "remove_owned_runtime_version", original)
    monkeypatch.setattr(runtime_recovery, "assert_windows_runtime_processes_stopped", lambda: None)
    runtime_recovery.recover_windows_runtime_transaction(layout=layout, rollback_parent=tmp_path / "rollback")
    assert public_runtime.read_current_pointer(layout).package_id == selected
    assert not any((layout.root / "rollback").iterdir())
    assert not (tmp_path / "rollback/active.json").exists()
