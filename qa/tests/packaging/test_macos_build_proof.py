"""Keep native provenance immutable across signing, packaging and compatible reuse."""

from __future__ import annotations

import hashlib
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web.build_scripts._shared.runtime_inputs import input_digest
from nexus_web.build_scripts.macos import build_inputs, build_proof
from nexus_web.contracts.json import JSONValue, stable_json_file_text
from nexus_web.runtime.availability.package import macos_build_proof as proof
from nexus_web.runtime.availability.package import macos_identity
from qa.tests.runtime._runtime_fixtures import _write_macos_app


def test_offline_proof_validation_preserves_original_origin_and_time(tmp_path: Path) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    _write_macos_app(app, nexus_web_ui_version="0.1.0")
    identity = macos_identity.load_macos_runtime_identity(macos_identity.macos_runtime_identity_path(app))
    original = proof.proof_path(app).read_bytes()
    native = proof.validate_macos_build_proofs(app, identity)
    assert native.framework_version == "0.1.0"
    assert native.built_at_utc == "2026-06-30T08:00:00Z"
    assert proof.proof_path(app).read_bytes() == original
    assert not any(
        str(tmp_path) in path.read_text()
        for path in (proof.proof_path(app), proof.proof_path(app, proof.PACKAGE_PROOF_FILENAME))
    )


@pytest.mark.parametrize("field", ("source_identity", "built_at_utc", "config", "artifacts_before_signing"))
def test_native_proof_cannot_be_relabelled_after_build(tmp_path: Path, field: str) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    _write_macos_app(app)
    payload = proof.read_proof_object(proof.proof_path(app))
    payload[field] = {} if field == "artifacts_before_signing" else "changed"
    proof.proof_path(app).write_text(stable_json_file_text(payload))
    with pytest.raises(proof.MacOSBuildProofError):
        proof.load_native_build_proof(proof.proof_path(app))


def test_missing_native_and_mismatched_bridge_proofs_are_rejected(tmp_path: Path) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    _write_macos_app(app)
    identity = macos_identity.load_macos_runtime_identity(macos_identity.macos_runtime_identity_path(app))
    package_path = proof.proof_path(app, proof.PACKAGE_PROOF_FILENAME)
    payload = proof.read_proof_object(package_path)
    payload["native_build_id"] = "another-build"
    package_path.write_text(stable_json_file_text(payload))
    with pytest.raises(proof.MacOSBuildProofError, match="does not match"):
        proof.validate_macos_build_proofs(app, identity)
    proof.proof_path(app).unlink()
    with pytest.raises(proof.MacOSBuildProofError, match="Cannot read"):
        proof.validate_macos_build_proofs(app, identity)


def test_raw_artifact_changes_require_an_actual_new_build(tmp_path: Path) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    _write_macos_app(app)
    native = proof.load_native_build_proof(proof.proof_path(app), artifacts_root=app)
    (app / native.artifacts_before_signing[0][0]).write_bytes(b"changed program")
    with pytest.raises(proof.MacOSBuildProofError, match="original build artifact changed"):
        proof.load_native_build_proof(proof.proof_path(app), artifacts_root=app)


@pytest.mark.parametrize("wrong_abi", (False, True))
def test_independent_bridge_retains_its_original_runtime_metadata(tmp_path: Path, wrong_abi: bool) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    _write_macos_app(app)
    identity = macos_identity.load_macos_runtime_identity(macos_identity.macos_runtime_identity_path(app))
    package_path = proof.proof_path(app, proof.PACKAGE_PROOF_FILENAME)
    payload = proof.read_proof_object(package_path)
    original = dict(proof.native_proof_payload(proof.load_package_build_proof(app).bridge))
    original.update(cef_version="140.0.0+g1234567+chromium-140.0.0.0", chromium_version="140.0.0.0", web_protocol=1)
    if wrong_abi:
        original["bridge_abi"] = identity.bridge_abi + 1
    original["build_id"] = proof.native_build_id(original)
    payload["bridge_build_proof"] = original
    package_path.write_text(stable_json_file_text(payload))
    if wrong_abi:
        with pytest.raises(proof.MacOSBuildProofError, match="bridge build proof ABI"):
            proof.validate_macos_build_proofs(app, identity)
    else:
        proof.validate_macos_build_proofs(app, identity)
        assert proof.native_proof_payload(proof.load_package_build_proof(app).bridge) == original


def test_native_reuse_checks_actual_inputs_instead_of_framework_snapshot(tmp_path: Path) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    _write_macos_app(app)
    native = proof.load_native_build_proof(proof.proof_path(app))
    toolchain = build_inputs.MacOSToolchain(
        tmp_path / "cc", tmp_path / "cxx", tmp_path / "sdk", "26", tmp_path / "cmake", tmp_path / "ninja"
    )
    inputs = build_inputs.MacOSBuildInputs(
        toolchain,
        native.native_inputs_sha256,
        "b" * 64,
        "c" * 64,
        (),
        native.config,
        "d" * 40 + "+sha256:" + "e" * 64,
        "e" * 64,
        "9.0.0",
        macos_identity.expected_macos_runtime_identity(),
    )
    build_proof.validate_native_inputs(native, inputs)
    for changed in (
        replace(inputs, native_sha256="f" * 64),
        replace(inputs, external=(("compiler", "f" * 64),)),
        replace(inputs, config="Release"),
    ):
        with pytest.raises(proof.MacOSBuildProofError, match="rebuild required"):
            build_proof.validate_native_inputs(native, changed)


def test_material_and_verifier_changes_have_different_reuse_requirements(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    _write_macos_app(app)
    native = proof.load_native_build_proof(proof.proof_path(app))
    package = proof.load_package_build_proof(app)
    toolchain = build_inputs.MacOSToolchain(tmp_path, tmp_path, tmp_path, "26", tmp_path, tmp_path)

    def frozen(_root: Path, *, config: str, **_kwargs: object) -> build_inputs.MacOSBuildInputs:
        selected = native if config != "bridge" else package.bridge
        return build_inputs.MacOSBuildInputs(
            toolchain,
            selected.native_inputs_sha256,
            package.package_inputs_sha256,
            "f" * 64,
            (),
            config,
            selected.source_identity,
            selected.source_manifest_sha256,
            selected.framework_version,
            macos_identity.expected_macos_runtime_identity(),
        )

    monkeypatch.setattr(build_proof, "selected_macos_toolchain", lambda: toolchain)
    monkeypatch.setattr(build_proof, "freeze_macos_build_inputs", frozen)
    assert package.external_materials_sha256 == input_digest(())
    build_proof.validate_macos_proof_inputs(native, package, repo_root=tmp_path)
    for changed in (
        replace(package, package_inputs_sha256="f" * 64),
        replace(package, external_materials_sha256="f" * 64),
    ):
        with pytest.raises(proof.MacOSBuildProofError, match="materials changed"):
            build_proof.validate_macos_proof_inputs(native, changed, repo_root=tmp_path)

    cef_root = tmp_path / "sdk"
    cef_root.mkdir()
    licenses = app / "Contents/Resources/licenses"
    licenses.mkdir(exist_ok=True)
    for name in ("LICENSE.txt", "CREDITS.html"):
        (cef_root / name).write_bytes(name.encode())
        (licenses / name).write_bytes(name.encode())
    build_proof.validate_macos_proof_source(app, repo_root=tmp_path, cef_root=cef_root)
    for name in ("LICENSE.txt", "CREDITS.html"):
        (licenses / name).write_bytes(b"previous SDK material")
        with pytest.raises(proof.MacOSBuildProofError, match=name):
            build_proof.validate_macos_proof_source(app, repo_root=tmp_path, cef_root=cef_root)
        (licenses / name).write_bytes((cef_root / name).read_bytes())


def test_proof_json_rejects_duplicate_keys_and_unsafe_artifact_paths(tmp_path: Path) -> None:
    with pytest.raises(proof.MacOSBuildProofError, match="duplicate"):
        proof.parse_proof_object('{"schema_version": 1, "schema_version": 1}')
    app = tmp_path / "NexusWebUIRuntime.app"
    _write_macos_app(app)
    payload = proof.read_proof_object(proof.proof_path(app))
    payload["artifacts_before_signing"] = {"../outside": "a" * 64}
    payload["build_id"] = proof.native_build_id(payload)
    with pytest.raises(proof.MacOSBuildProofError, match="artifact path"):
        proof.parse_native_build_proof(payload)


def test_signature_must_match_recorded_public_certificate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    _write_macos_app(app)
    certificate = b"public certificate bytes"
    calls: list[tuple[str, ...]] = []

    def run(command: tuple[str, ...], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        for arg in command:
            if arg.startswith("--extract-certificates="):
                Path(arg.split("=", 1)[1] + "0").write_bytes(certificate)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(proof.subprocess, "run", run)
    with pytest.raises(proof.MacOSBuildProofError, match="certificate does not match"):
        proof.verify_macos_build_signature(app)
    path = proof.proof_path(app, proof.PACKAGE_PROOF_FILENAME)
    payload: dict[str, JSONValue] = proof.read_proof_object(path)
    payload["signing_identity"] = hashlib.sha1(certificate).hexdigest().upper()
    path.write_text(stable_json_file_text(payload))
    proof.verify_macos_build_signature(app)
    assert all(command[0] == "/usr/bin/codesign" for command in calls)
    assert sum("--verify" in command for command in calls) == 2
