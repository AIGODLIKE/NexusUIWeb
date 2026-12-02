from __future__ import annotations

import json
import os
import plistlib
import stat
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from nexus_web.build_scripts.delivery.install_local_runtime import _write_bridge_manifest
from nexus_web.build_scripts.macos import bridge_delivery
from nexus_web.build_scripts.macos import runtime_transaction as transaction
from nexus_web.native.abi import expected_bridge_filename, supported_bridge_abi
from nexus_web.native.platforms import NativeBridgePlatform
from nexus_web.runtime.availability.package import public_runtime
from nexus_web.runtime.availability.package.file_lock import SystemFileLock
from nexus_web.runtime.availability.package.file_operations import sha256_file
from nexus_web.runtime.availability.package.install_model import PublicRuntimeInstallError
from nexus_web.runtime.availability.package.macos_build_proof import load_package_build_proof
from nexus_web.runtime.helper import frame_broker_service as service
from nexus_web.runtime_downloader import compatible_update as updates
from qa.tests.runtime._runtime_fixtures import _isolated_public_runtime_layout, _write_macos_app


@pytest.mark.parametrize(
    ("process", "check_broker", "blocked"),
    [
        ("NexusWebUIFrameBroker", True, True),
        ("NexusWebUIFrameBroker", False, False),
        ("Blender", False, True),
        ("NexusWebUIRuntime", False, True),
    ],
)
def test_framework_switch_allows_only_the_unchanged_broker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, process: str, check_broker: bool, blocked: bool
) -> None:
    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)

    def unused(_layout: public_runtime.PublicRuntimePackageLayout) -> bool:
        return False

    monkeypatch.setattr(transaction, "runtime_package_in_use", unused)
    monkeypatch.setattr(transaction, "legacy_helper_state_in_use", lambda: False)

    def processes(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(("/bin/ps",), 0, process, "")

    monkeypatch.setattr(transaction.subprocess, "run", processes)
    if blocked:
        with pytest.raises(PublicRuntimeInstallError, match="still running"):
            transaction.assert_macos_runtime_idle(layout, check_broker=check_broker)
    else:
        transaction.assert_macos_runtime_idle(layout, check_broker=check_broker)


def test_service_copy_preserves_readonly_file_contents_and_metadata(tmp_path: Path) -> None:
    source, target = tmp_path / "source", tmp_path / "target"
    source.write_bytes(b"original service configuration")
    os.utime(source, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
    source.chmod(stat.S_IREAD)
    try:
        service._replace_service_file(source, target)
        assert target.read_bytes() == source.read_bytes()
        assert target.stat().st_mode == source.stat().st_mode
        assert target.stat().st_mtime_ns == source.stat().st_mtime_ns
    finally:
        source.chmod(stat.S_IREAD | stat.S_IWRITE)
        if target.exists():
            target.chmod(stat.S_IREAD | stat.S_IWRITE)


@dataclass
class _Environment:
    layout: public_runtime.PublicRuntimePackageLayout
    source: Path
    bridge: Path
    manifest: Path
    active: Path
    agent: Path
    loaded: bool
    old_id: str
    pointer: bytes
    old_agent: bytes

    def publish(self, checkpoint: transaction.Checkpoint | None = None) -> Path:
        def confirm(app: Path) -> None:
            # A live usage lease must be obtainable while execution is confirmed.
            with SystemFileLock(self.layout.lock_path):
                assert app == self.layout.package_root(public_runtime.read_current_pointer(self.layout).package_id)
            assert self.loaded
            assert (self.active / self.bridge.name).read_bytes() == self.bridge.read_bytes()
            assert (self.layout.root / "rollback").is_dir()

        return transaction.publish_macos_runtime_transaction(
            config="Release",
            built_app=self.source,
            staged_bridge=self.bridge,
            staged_manifest=self.manifest,
            bridge_root=self.active,
            confirm_runtime=confirm,
            checkpoint_hook=checkpoint,
        )

    def assert_restored(self) -> None:
        assert self.layout.current_pointer_path.read_bytes() == self.pointer
        assert [path.name for path in self.layout.versions_dir.iterdir()] == [self.old_id]
        assert (self.active / self.bridge.name).read_bytes() == b"original bridge"
        assert (self.active / "bridge.json").read_bytes() == b"original manifest"
        assert not (self.active / "bridge.build-proof.json").exists()
        assert self.agent.read_bytes() == self.old_agent
        assert not updates.compatible_update_pending(self.layout)


@pytest.fixture
def environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Environment:
    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    old_id = "nexus-web-ui-runtime-macos-arm64-original"
    _write_macos_app(layout.package_root(old_id))
    public_runtime.write_ready_sentinel(layout, old_id)
    public_runtime.write_current_pointer(layout, old_id)
    source = tmp_path / "candidate" / "NexusWebUIRuntime.app"
    _write_macos_app(source)
    bridge = tmp_path / "staged" / expected_bridge_filename("macos", "arm64")
    bridge.parent.mkdir()
    bridge.write_bytes(b"new bridge")
    manifest = bridge.parent / "bridge.json"
    _write_bridge_manifest(
        manifest_path=manifest, platform_name="macos", arch="arm64", bridge_filename=bridge.name, bridge_path=bridge
    )
    active = tmp_path / "plugin"
    active.mkdir()
    (active / bridge.name).write_bytes(b"original bridge")
    (active / "bridge.json").write_bytes(b"original manifest")
    agent = tmp_path / "agents" / "io.nexuswebui.framebroker.v1.plist"
    agent.parent.mkdir()
    agent.write_bytes(
        plistlib.dumps(
            service.build_frame_broker_launch_agent_plist(
                layout.package_root(old_id) / "Contents/MacOS/NexusWebUIFrameBroker"
            )
        )
    )
    state = _Environment(
        layout,
        source,
        bridge,
        manifest,
        active,
        agent,
        True,
        old_id,
        layout.current_pointer_path.read_bytes(),
        agent.read_bytes(),
    )
    native = NativeBridgePlatform(
        platform_name="macos",
        arch="arm64",
        bridge_abi=supported_bridge_abi("macos", "arm64"),
        bridge_filename=bridge.name,
    )
    proof = load_package_build_proof(source)
    proof = replace(proof, bridge=replace(proof.bridge, artifacts_before_signing=((bridge.name, sha256_file(bridge)),)))

    from nexus_web.runtime.availability.package.macos_build_proof import native_build_id, native_proof_payload

    proof = replace(proof, bridge=replace(proof.bridge, build_id=native_build_id(native_proof_payload(proof.bridge))))
    bridge_delivery.write_bridge_delivery(bridge, proof.bridge, "")

    original_validate = bridge_delivery.validate_bridge_delivery

    def validate_bridge(
        path: Path, *, repo_root: Path, check_inputs: bool = True
    ) -> bridge_delivery.MacOSNativeBuildProof:
        return original_validate(path, repo_root=repo_root, check_inputs=False)

    def validate_candidate(_app: Path) -> None:
        return None

    def ignore(_value: object) -> None:
        return None

    def valid(**_kwargs: object) -> bool:
        return True

    monkeypatch.setattr(bridge_delivery, "validate_bridge_delivery", validate_bridge)
    monkeypatch.setattr(transaction, "_validate_runtime_candidate", validate_candidate)
    monkeypatch.setattr(transaction, "verify_macos_build_signature", ignore)
    monkeypatch.setattr(transaction, "assert_macos_runtime_idle", ignore)
    monkeypatch.setattr(transaction, "validate_staged_public_runtime_package", valid)
    monkeypatch.setattr(transaction, "current_native_bridge_platform", lambda: native)
    monkeypatch.setattr(transaction, "frame_broker_launch_agent_plist_path", lambda: agent)
    monkeypatch.setattr(service, "frame_broker_launch_agent_plist_path", lambda: agent)
    monkeypatch.setattr(service, "is_macos", lambda: True)
    monkeypatch.setattr(service, "_current_user_id", lambda: 501)

    def launchctl(args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        if args[0] == "print":
            return subprocess.CompletedProcess(args, 0 if state.loaded else 1, "", "")
        if args[0] == "bootout":
            state.loaded = False
        elif args[0] == "bootstrap":
            state.loaded = True
        else:
            raise AssertionError(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(service, "_launchctl", launchctl)
    return state


@pytest.mark.parametrize(
    "phase",
    (
        "runtime_published",
        "bridge_committed",
        "bridge_manifest_committed",
        "bridge_proof_committed",
        "service_activated",
        "startup_verified",
    ),
)
@pytest.mark.parametrize("loaded", (True, False))
def test_preconfirmation_failure_restores_package_bridge_pointer_and_service(
    environment: _Environment, phase: str, loaded: bool
) -> None:
    environment.loaded = loaded

    def fail(current: str) -> None:
        if current == phase:
            raise OSError("injected failure")

    with pytest.raises(OSError, match="injected"):
        environment.publish(fail)
    environment.assert_restored()
    assert environment.loaded == loaded


def test_success_confirms_before_cleanup_and_preserves_candidate(environment: _Environment) -> None:
    app = environment.publish()
    assert app.is_dir()
    assert len(list(environment.layout.versions_dir.iterdir())) == 1
    assert not updates.compatible_update_pending(environment.layout)
    assert not (environment.layout.root / "rollback").exists()
    original = environment.source / "Contents/Resources/nexus_web_ui_native_build_proof.json"
    assert (app / original.relative_to(environment.source)).read_bytes() == original.read_bytes()


def test_changed_bridge_proof_during_confirmation_rolls_back(environment: _Environment) -> None:
    def alter_proof(phase: str) -> None:
        if phase == "service_activated":
            (environment.active / "bridge.build-proof.json").write_text("modified proof")

    with pytest.raises(PublicRuntimeInstallError, match="proof changed"):
        environment.publish(alter_proof)
    environment.assert_restored()


class _PowerLoss(BaseException):
    pass


@pytest.mark.parametrize(
    "phase",
    (
        "runtime_published",
        "bridge_committed",
        "bridge_manifest_committed",
        "bridge_proof_committed",
        "service_activated",
        "startup_verified",
    ),
)
def test_crash_recovers_from_durable_marker(environment: _Environment, phase: str) -> None:
    def crash(current: str) -> None:
        if current == phase:
            raise _PowerLoss()

    with pytest.raises(_PowerLoss):
        environment.publish(crash)
    assert updates.recover_pending_compatible_update(environment.layout) is updates.CompatibleUpdateRecovery.ROLLED_BACK
    environment.assert_restored()
    assert environment.loaded


def test_confirmed_cleanup_failure_keeps_new_runtime_and_retries(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = updates._remove_rollback_transaction

    def fail(_layout: public_runtime.PublicRuntimePackageLayout, _transaction_id: str) -> None:
        raise OSError("cleanup denied")

    monkeypatch.setattr(updates, "_remove_rollback_transaction", fail)
    with pytest.raises(PublicRuntimeInstallError, match="1 remaining objects"):
        environment.publish()
    marker = updates.read_compatible_update_marker(environment.layout)
    assert marker is not None and marker.phase == "confirmed"
    new_id = marker.new_package_id
    assert public_runtime.read_current_pointer(environment.layout).package_id == new_id
    assert (environment.active / environment.bridge.name).read_bytes() == b"new bridge"
    monkeypatch.setattr(updates, "_remove_rollback_transaction", original)
    assert updates.recover_pending_compatible_update(environment.layout) is updates.CompatibleUpdateRecovery.CONFIRMED
    assert public_runtime.read_current_pointer(environment.layout).package_id == new_id
    assert not (environment.layout.root / "rollback").exists()


@pytest.mark.parametrize("pointer", (None, b"not JSON\xff", b'{"schema_version":1,"package_id":"missing"}'))
def test_repair_restores_missing_or_invalid_original_pointer(environment: _Environment, pointer: bytes | None) -> None:
    if pointer is None:
        environment.layout.current_pointer_path.unlink()
    else:
        environment.layout.current_pointer_path.write_bytes(pointer)

    def fail(phase: str) -> None:
        if phase == "service_activated":
            raise OSError("injected")

    with pytest.raises(OSError, match="injected"):
        environment.publish(fail)
    if pointer is None:
        assert not environment.layout.current_pointer_path.exists()
    else:
        assert environment.layout.current_pointer_path.read_bytes() == pointer
    assert environment.layout.package_root(environment.old_id).is_dir()


def test_mac_usage_without_explicit_confirmation_does_not_commit(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    def crash(phase: str) -> None:
        if phase == "service_activated":
            raise _PowerLoss()

    with pytest.raises(_PowerLoss):
        environment.publish(crash)

    def in_use(_layout: public_runtime.PublicRuntimePackageLayout) -> bool:
        return True

    monkeypatch.setattr(updates, "runtime_package_in_use", in_use)
    with pytest.raises(PublicRuntimeInstallError, match="explicit startup confirmation"):
        updates.recover_pending_compatible_update(environment.layout)
    marker = updates.read_compatible_update_marker(environment.layout)
    assert marker is not None and marker.phase == "switched"


def test_changed_bridge_manifest_is_rejected_before_switch(environment: _Environment) -> None:
    payload = json.loads(environment.manifest.read_text())
    payload["sha256"] = "f" * 64
    environment.manifest.write_text(json.dumps(payload))
    with pytest.raises(PublicRuntimeInstallError, match="does not match"):
        environment.publish()
    environment.assert_restored()


def test_another_installer_cannot_bypass_pending_confirmation(environment: _Environment) -> None:
    from nexus_web.runtime.availability.package.install import install_public_runtime_package

    def crash(phase: str) -> None:
        if phase == "runtime_published":
            raise _PowerLoss()

    with pytest.raises(_PowerLoss):
        environment.publish(crash)
    pointer = environment.layout.current_pointer_path.read_bytes()
    with pytest.raises(PublicRuntimeInstallError, match="awaits startup"):
        install_public_runtime_package(
            layout=environment.layout, source_package_root=environment.source, runtime_version="other"
        )
    assert environment.layout.current_pointer_path.read_bytes() == pointer
    updates.recover_pending_compatible_update(environment.layout)
    environment.assert_restored()


@pytest.mark.parametrize("operation", ("bootstrap", "bootout"))
def test_service_command_failure_restores_exact_original_state(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    original = service._launchctl
    failed = False

    def fail_once(args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        nonlocal failed
        if args[0] == operation and not failed:
            failed = True
            return subprocess.CompletedProcess(args, 1, "", "injected service failure")
        return original(args)

    monkeypatch.setattr(service, "_launchctl", fail_once)
    with pytest.raises(PublicRuntimeInstallError, match="activation failed"):
        environment.publish()
    environment.assert_restored()
    assert environment.loaded


def test_precommit_service_snapshot_recovery_handles_pointer_snapshot(environment: _Environment) -> None:
    from nexus_web.host.runtime_downloader import WebHostRuntimeDownloaderServices

    job = "0123456789abcdef"
    gateway = WebHostRuntimeDownloaderServices()
    gateway.snapshot_frame_broker(job)
    root = environment.layout.root / "rollback" / job
    updates._snapshot_repair_pointer(environment.layout, root)
    environment.loaded = False
    environment.agent.write_bytes(b"interrupted")
    gateway.restore_frame_broker(job)
    assert environment.agent.read_bytes() == environment.old_agent
    assert environment.loaded
    assert not root.exists()


def test_service_restore_waits_for_asynchronous_bootout(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    snapshot = tmp_path / "service-snapshot"
    service.snapshot_frame_broker_service(snapshot)
    original = service._launchctl
    terminating = False
    pending_prints = 0
    bootstrapped = False

    def launchctl(args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        nonlocal terminating, pending_prints, bootstrapped
        if args[0] == "bootout":
            terminating = True
            pending_prints = 1
            return subprocess.CompletedProcess(args, 0, "", "")
        if args[0] == "print" and terminating:
            if pending_prints:
                pending_prints -= 1
                return subprocess.CompletedProcess(args, 0, "state = SIGTERMed", "")
            terminating = False
            environment.loaded = False
        if args[0] == "bootstrap":
            assert not terminating
            bootstrapped = True
        return original(args)

    monkeypatch.setattr(service, "_launchctl", launchctl)
    service.restore_frame_broker_service(snapshot)
    assert bootstrapped
    assert environment.loaded
    assert environment.agent.read_bytes() == environment.old_agent


def test_cleanup_recovery_tolerates_already_removed_rollback_root(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = updates._remove_rollback_transaction

    def fail_after_removal(layout: public_runtime.PublicRuntimePackageLayout, transaction_id: str) -> None:
        original(layout, transaction_id)
        raise OSError("interrupted after removal")

    monkeypatch.setattr(updates, "_remove_rollback_transaction", fail_after_removal)
    with pytest.raises(PublicRuntimeInstallError, match="0 remaining objects"):
        environment.publish()
    monkeypatch.setattr(updates, "_remove_rollback_transaction", original)
    assert updates.recover_pending_compatible_update(environment.layout) is updates.CompatibleUpdateRecovery.CONFIRMED
    assert not updates.compatible_update_pending(environment.layout)


@pytest.mark.parametrize(
    "pointer",
    (
        None,
        b"original damaged pointer\xff",
        b'{"schema_version":1,"package_id":"nexus-web-ui-runtime-macos-arm64-missing","written_at_unix_ms":1}',
    ),
)
def test_rollback_cleanup_crash_does_not_rewrite_restored_pointer(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch, pointer: bytes | None
) -> None:
    if pointer is None:
        environment.layout.current_pointer_path.unlink()
    else:
        environment.layout.current_pointer_path.write_bytes(pointer)
    original = updates._remove_rollback_transaction

    def crash_after_removal(layout: public_runtime.PublicRuntimePackageLayout, transaction_id: str) -> None:
        original(layout, transaction_id)
        raise _PowerLoss()

    def fail(phase: str) -> None:
        if phase == "service_activated":
            raise OSError("installation failed")

    monkeypatch.setattr(updates, "_remove_rollback_transaction", crash_after_removal)
    with pytest.raises(_PowerLoss):
        environment.publish(fail)
    monkeypatch.setattr(updates, "_remove_rollback_transaction", original)
    updates.recover_pending_compatible_update(environment.layout)
    if pointer is None:
        assert not environment.layout.current_pointer_path.exists()
    else:
        assert environment.layout.current_pointer_path.read_bytes() == pointer


@pytest.mark.parametrize("recorded_rollback", (False, True))
def test_repair_resumes_after_restoring_a_dangling_pointer(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, recorded_rollback: bool
) -> None:
    layout = environment.layout
    layout.version_dir(environment.old_id).rename(tmp_path / "missing-version")
    write_marker = updates._write_marker

    def interrupt(layout: public_runtime.PublicRuntimePackageLayout, marker: updates.CompatibleUpdateMarker) -> None:
        if marker.phase == "rolled_back":
            if recorded_rollback:
                write_marker(layout, marker)
            raise _PowerLoss()
        write_marker(layout, marker)

    def fail(phase: str) -> None:
        if phase == "service_activated":
            raise OSError("installation failed")

    with monkeypatch.context() as patch:
        patch.setattr(updates, "_write_marker", interrupt)
        with pytest.raises(_PowerLoss):
            environment.publish(fail)
    assert layout.current_pointer_path.read_bytes() == environment.pointer
    assert updates.recover_pending_compatible_update(layout) is updates.CompatibleUpdateRecovery.ROLLED_BACK
    assert layout.current_pointer_path.read_bytes() == environment.pointer
    assert not any(layout.versions_dir.iterdir())
    assert environment.agent.read_bytes() == environment.old_agent
    assert not updates.compatible_update_pending(layout)


def test_staged_validation_rejects_before_moving_original(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    def invalid(**_kwargs: object) -> bool:
        assert environment.layout.version_dir(environment.old_id).is_dir()
        assert environment.layout.current_pointer_path.read_bytes() == environment.pointer
        return False

    monkeypatch.setattr(transaction, "validate_staged_public_runtime_package", invalid)
    with pytest.raises(PublicRuntimeInstallError, match="validation failed"):
        environment.publish()
    environment.assert_restored()


def test_crash_before_publication_removes_failed_staging(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = updates._write_marker

    def crash(layout: public_runtime.PublicRuntimePackageLayout, marker: updates.CompatibleUpdateMarker) -> None:
        original(layout, marker)
        if marker.phase == "old_stashed":
            raise _PowerLoss()

    monkeypatch.setattr(updates, "_write_marker", crash)
    with pytest.raises(_PowerLoss):
        environment.publish()
    monkeypatch.setattr(updates, "_write_marker", original)
    updates.recover_pending_compatible_update(environment.layout)
    environment.assert_restored()
    assert not any(environment.layout.staging_dir.iterdir())


@pytest.mark.parametrize("kind", ("bridge", "manifest", "service"))
def test_symlinked_original_files_are_rejected_before_mutation(environment: _Environment, kind: str) -> None:
    target = (
        environment.agent
        if kind == "service"
        else environment.active / (environment.bridge.name if kind == "bridge" else "bridge.json")
    )
    original = target.read_bytes()
    external = target.with_name(target.name + ".original")
    target.rename(external)
    target.symlink_to(external.name)
    with pytest.raises((OSError, ValueError, RuntimeError), match="symlink|unsafe"):
        environment.publish()
    assert target.is_symlink()
    assert external.read_bytes() == original
    assert environment.layout.current_pointer_path.read_bytes() == environment.pointer


def test_snapshot_storage_never_follows_external_directory_link(environment: _Environment, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (environment.layout.root / "rollback").symlink_to(outside, target_is_directory=True)
    with pytest.raises((OSError, ValueError, RuntimeError)):
        environment.publish()
    assert not any(outside.iterdir())
    assert environment.layout.current_pointer_path.read_bytes() == environment.pointer


def test_cleanup_error_after_marker_removal_does_not_restore_old_runtime(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = updates._remove_marker

    def fail_after_removal(layout: public_runtime.PublicRuntimePackageLayout) -> None:
        original(layout)
        raise OSError("final marker fsync failed")

    monkeypatch.setattr(updates, "_remove_marker", fail_after_removal)
    with pytest.raises(updates.ConfirmedUpdateCleanupError, match="0 remaining objects"):
        environment.publish()
    assert public_runtime.read_current_pointer(environment.layout).package_id != environment.old_id
    assert (environment.active / environment.bridge.name).read_bytes() == b"new bridge"
    assert len(list(environment.layout.versions_dir.iterdir())) == 1
    assert not (environment.layout.root / "rollback").exists()

    marker = updates.read_compatible_update_marker(environment.layout)
    assert marker is not None and marker.phase == "confirmed"
    monkeypatch.setattr(updates, "_remove_marker", original)
    assert updates.recover_pending_compatible_update(environment.layout) is updates.CompatibleUpdateRecovery.CONFIRMED


def test_mac_repair_keeps_a_rewritten_record_for_the_same_installed_version(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = environment.layout
    original_write = updates._write_marker

    def interrupt(layout: public_runtime.PublicRuntimePackageLayout, marker: updates.CompatibleUpdateMarker) -> None:
        original_write(layout, marker)
        if marker.phase == "prepared":
            raise _PowerLoss()

    with monkeypatch.context() as patch:
        patch.setattr(updates, "_write_marker", interrupt)
        with pytest.raises(_PowerLoss):
            environment.publish()
    marker = updates.read_compatible_update_marker(layout)
    assert marker is not None and marker.old_package_id == environment.old_id
    public_runtime.write_current_pointer(layout, environment.old_id, written_at_unix_ms=7)
    rewritten = layout.current_pointer_path.read_bytes()
    with pytest.raises(PublicRuntimeInstallError, match="third current"):
        updates.recover_pending_compatible_update(layout)
    assert layout.current_pointer_path.read_bytes() == rewritten
    assert updates.read_compatible_update_marker(layout) == marker
    assert layout.staging_path(marker.transaction_id).is_dir()


@pytest.mark.parametrize(
    "damage", ("zero", "one", "missing_state", "missing_copy", "wrong_package", "false_absence", "missing_pair")
)
def test_incomplete_or_invalid_pointer_snapshot_preserves_the_pending_switch(
    environment: _Environment, damage: str
) -> None:
    def crash(phase: str) -> None:
        if phase == "service_activated":
            raise _PowerLoss()

    with pytest.raises(_PowerLoss):
        environment.publish(crash)
    marker = updates.read_compatible_update_marker(environment.layout)
    assert marker is not None
    snapshot = updates.rollback_transaction_path(environment.layout, marker.transaction_id)
    state = snapshot / "pointer-state.json"
    if damage == "missing_state":
        state.unlink()
    elif damage == "wrong_package":
        public_runtime.atomic_write_json(
            snapshot / "current-pointer.json", public_runtime.current_pointer_payload("other")
        )
    elif damage in {"missing_copy", "false_absence", "missing_pair"}:
        (snapshot / "current-pointer.json").unlink()
        if damage == "false_absence":
            state.write_text(json.dumps({"existed": False}))
        elif damage == "missing_pair":
            state.unlink()
    else:
        state.write_text(json.dumps({"existed": int(damage == "one")}))
    pointer = environment.layout.current_pointer_path.read_bytes()
    with pytest.raises(PublicRuntimeInstallError, match="snapshot is invalid"):
        updates.recover_pending_compatible_update(environment.layout)
    assert environment.layout.current_pointer_path.read_bytes() == pointer
    assert updates.read_compatible_update_marker(environment.layout) == marker
    assert snapshot.exists()


@pytest.mark.parametrize("commit_started", (True, False))
def test_worker_crash_is_recovered_without_restarting_blender(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, commit_started: bool
) -> None:
    from nexus_web.runtime_downloader import model
    from nexus_web.runtime_downloader.job_runtime import JobSnapshot
    from qa.tests.runtime._runtime_fixtures import _controller, _FakeServices, _RecordingLauncher

    def crash(phase: str) -> None:
        if phase == "service_activated":
            raise _PowerLoss()

    with pytest.raises(_PowerLoss):
        environment.publish(crash)
    marker = updates.read_compatible_update_marker(environment.layout)
    assert marker is not None
    controller = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
    job_id = controller._jobs.create(
        source=model.JobSource.LOCAL, local_zip_path=tmp_path / "runtime.zip", confirm_start=True
    )
    updates.rollback_transaction_path(environment.layout, marker.transaction_id).rename(
        updates.rollback_transaction_path(environment.layout, job_id)
    )
    updates._write_marker(environment.layout, replace(marker, transaction_id=job_id))
    snapshot = replace(
        controller._jobs.snapshot(job_id),
        status=model.TaskStatus.ERROR,
        stage=model.WorkStage.INSTALL,
        error_code=model.ErrorCode.WORKER,
        commit_started=commit_started,
    )

    def stopped_worker(_job: str) -> JobSnapshot:
        return snapshot

    monkeypatch.setattr(controller._jobs, "snapshot", stopped_worker)
    controller.reconcile_worker_exit(job_id)
    environment.assert_restored()


def test_another_host_cannot_recover_a_live_maintainer_confirmation(environment: _Environment) -> None:
    def recover_during_confirmation(phase: str) -> None:
        if phase == "startup_verified":
            with pytest.raises(PublicRuntimeInstallError, match="awaits explicit startup confirmation"):
                updates.recover_pending_compatible_update(environment.layout)
            marker = updates.read_compatible_update_marker(environment.layout)
            assert marker is not None and marker.phase == "switched"

    installed = environment.publish(recover_during_confirmation)
    assert installed.is_dir()
    assert not updates.compatible_update_pending(environment.layout)


def test_confirmed_cleanup_retains_ownership_after_original_seal_is_deleted(
    environment: _Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    app = environment.layout.package_root(environment.old_id)
    resource = app / "Contents/Resources/owned.txt"
    resource.parent.mkdir(exist_ok=True)
    resource.write_bytes(b"original package resource")
    seal = app / "Contents/_CodeSignature/CodeResources"
    seal.parent.mkdir(exist_ok=True)
    seal.write_bytes(plistlib.dumps({"files": {"Resources/owned.txt": b"digest"}}))
    original = shutil.rmtree

    def interrupted(path: Path) -> None:
        old = path if path.name == environment.old_id else path / environment.old_id
        saved_seal = old / environment.layout.package_leaf_name / "Contents/_CodeSignature/CodeResources"
        if saved_seal.is_file():
            saved_seal.unlink()
            raise PermissionError("interrupted old-package cleanup")
        original(path)

    with monkeypatch.context() as interruption:
        interruption.setattr(shutil, "rmtree", interrupted)
        with pytest.raises(updates.ConfirmedUpdateCleanupError):
            environment.publish()
    selected = public_runtime.read_current_pointer(environment.layout).package_id
    assert selected != environment.old_id
    assert updates.recover_pending_compatible_update(environment.layout) is updates.CompatibleUpdateRecovery.CONFIRMED
    assert public_runtime.read_current_pointer(environment.layout).package_id == selected
    assert not updates.compatible_update_pending(environment.layout)
    assert not any(environment.layout.staging_dir.iterdir())
