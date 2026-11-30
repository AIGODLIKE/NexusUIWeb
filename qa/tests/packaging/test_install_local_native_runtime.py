from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from nexus_web.build_scripts.delivery import install_local_runtime
from nexus_web.build_scripts.windows import zig_resolver_artifact, zig_resolver_build
from nexus_web.build_scripts.windows.build_identity import (
    WindowsExternalInputIdentity,
    WindowsExternalInputRoots,
    WindowsSourceIdentity,
)
from nexus_web.build_scripts.windows.runtime_transaction import WindowsPublishResult
from nexus_web.native.abi import BRIDGE_MANIFEST_FILENAME

_SOURCE_IDENTITY = WindowsSourceIdentity(
    framework_version="0.2.0",
    base_commit="a" * 40,
    content_sha256="b" * 64,
    native_inputs_sha256="b" * 64,
    files=(("nexus_web/example.py", "c" * 64),),
)
_EXTERNAL_INPUTS = (
    WindowsExternalInputIdentity(
        name="test-sdk",
        root=Path("external"),
        version="1.0",
        content_sha256="d" * 64,
        files=(("input.h", "e" * 64),),
    ),
)


@pytest.mark.parametrize("platform", ("darwin", "linux"))
@pytest.mark.parametrize("arguments", (("--prepare-only",), ("--recover-windows",)))
def test_windows_candidate_modes_fail_before_other_platform_installation(
    monkeypatch: pytest.MonkeyPatch, platform: str, arguments: tuple[str, ...]
) -> None:
    monkeypatch.setattr(install_local_runtime.sys, "platform", platform)
    with pytest.raises(SystemExit) as error:
        install_local_runtime.main(list(arguments))
    assert error.value.code == 2


@pytest.mark.parametrize(
    "arguments",
    [
        ["--changed-path", "nexus_web/example.py"],
        ["--framework-source", "candidate"],
        ["--recover-framework", "--framework-source", "candidate"],
        ["--recover-framework", "--changed-path", "nexus_web/example.py"],
    ],
)
def test_incomplete_framework_options_cannot_fall_through_to_runtime_install(arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as error:
        install_local_runtime._parse_args(arguments)
    assert error.value.code == 2


def test_zig_library_tree_identity_binds_paths_and_contents(tmp_path: Path) -> None:
    lib = tmp_path / "lib"
    (lib / "std").mkdir(parents=True)
    first = lib / "std" / "first.zig"
    second = lib / "second.zig"
    first.write_text("first", encoding="utf-8")
    second.write_text("second", encoding="utf-8")

    original = zig_resolver_build._tree_content_identity(lib)
    assert original[0] == 2

    first.write_text("changed", encoding="utf-8")
    assert zig_resolver_build._tree_content_identity(lib) != original


def test_resolver_pe_audit_rejects_truncated_optional_header(tmp_path: Path) -> None:
    executable = tmp_path / "resolver.exe"
    data = bytearray(128)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 64)
    data[64:68] = b"PE\0\0"
    struct.pack_into("<H", data, 68, 0x8664)
    struct.pack_into("<H", data, 84, 0)

    with pytest.raises(zig_resolver_build.ResolverBuildError, match="optional header is truncated"):
        zig_resolver_artifact.pe_section_layout(executable, bytes(data))


def test_formal_resolver_build_rejects_stale_generated_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    def stale_generator(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(("generator",), 1, "stale", "")

    monkeypatch.setattr(
        zig_resolver_build.subprocess,
        "run",
        stale_generator,
    )

    with pytest.raises(zig_resolver_build.ResolverBuildError, match="generated resolver targets are stale"):
        zig_resolver_build._verify_generated_targets()


def test_resolver_build_proof_binds_artifact_source_and_toolchain(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    executable = tmp_path / "blender_symbol_extractor.exe"
    executable.write_bytes(b"resolver artifact")
    toolchain = zig_resolver_build._load_toolchain()
    zig_exe = tmp_path.resolve() / "zig.exe"
    zig_exe.write_bytes(b"test compiler")
    lib = zig_exe.parent / "lib"
    (lib / "std").mkdir(parents=True)
    library_file = lib / "std" / "test.zig"
    library_file.write_bytes(b"test library")
    zig = toolchain["zig"]
    zig["exe_size"] = zig_exe.stat().st_size
    zig["exe_sha256"] = zig_resolver_build._sha256(zig_exe)
    zig["lib_file_count"], zig["lib_content_sha256"] = zig_resolver_build._tree_content_identity(lib)

    def fixture_compiler(_toolchain: object) -> Path:
        return zig_exe

    monkeypatch.setattr(zig_resolver_build, "_load_toolchain", lambda: toolchain)
    monkeypatch.setattr(zig_resolver_build, "_zig_exe", fixture_compiler)
    artifact_hash = zig_resolver_build._sha256(executable)
    proof = {
        "schema_version": 2,
        "artifact": {
            "path": str(executable),
            "sha256": artifact_hash,
            "size": executable.stat().st_size,
        },
        "build": {
            "cpu_baseline": "x86_64_v2",
            "optimize": "ReleaseSafe",
            "target": "x86_64-windows-gnu",
        },
        "imports": sorted(zig_resolver_build._EXPECTED_IMPORT_DLLS),
        "reproducible_builds": {"count": 2, "sha256": artifact_hash},
        "source": zig_resolver_build._resolver_source_identity(),
        "toolchain": {
            "lib_dir": str((zig_exe.parent / "lib").resolve(strict=True)),
            "lib_content_sha256": toolchain["zig"]["lib_content_sha256"],
            "lib_file_count": toolchain["zig"]["lib_file_count"],
            "std_dir": str((zig_exe.parent / "lib" / "std").resolve(strict=True)),
            "zig_exe": str(zig_exe),
            "zig_exe_sha256": toolchain["zig"]["exe_sha256"],
            "zig_version": toolchain["zig"]["version"],
            "zydis": toolchain["zydis"]["files"],
        },
    }
    proof_path = tmp_path / "build_proof.json"
    proof_path.write_text(json.dumps(proof), encoding="utf-8")

    zig_resolver_build.validate_resolver_build_proof(executable, proof_path)

    library_file.write_bytes(b"changed library")
    with pytest.raises(zig_resolver_build.ResolverBuildError, match="does not match the pinned toolchain"):
        zig_resolver_build.validate_resolver_build_proof(executable, proof_path)
    library_file.write_bytes(b"test library")

    executable.write_bytes(b"tampered")
    with pytest.raises(zig_resolver_build.ResolverBuildError, match="does not match the executable"):
        zig_resolver_build.validate_resolver_build_proof(executable, proof_path)


def test_macos_local_install_steps_build_all_artifacts_without_publishing(tmp_path: Path) -> None:
    cef_root = tmp_path / "cef_macos_arm64"

    bridge_step, runtime_step = install_local_runtime._macos_steps(
        config="Debug",
        cef_root=cef_root,
        clean_build=True,
    )

    assert bridge_step.name == "macos-native-bridge"
    assert bridge_step.expected_outputs == (
        install_local_runtime._MACOS_PUBLISH_STAGE_ROOT / "bridge" / "libnexus_web_bridge_macos_arm64.dylib",
    )
    assert "--run" in bridge_step.command
    assert "--output" in bridge_step.command

    assert runtime_step.name == "macos-cef-runtime"
    assert runtime_step.expected_outputs == (
        install_local_runtime._MACOS_HELPER_BUILD_ROOT / "Debug" / "candidate" / "NexusWebUIRuntime.app",
        install_local_runtime._MACOS_HELPER_BUILD_ROOT / "Debug" / "NexusWebUIFrameBroker",
    )
    assert "--no-install" in runtime_step.command
    assert "--output-app" not in runtime_step.command
    assert "--build-dir" in runtime_step.command
    assert _path_argument(runtime_step.command, "--build-dir") == install_local_runtime._MACOS_HELPER_BUILD_ROOT
    assert "--clean" in runtime_step.command
    assert str(install_local_runtime._REPO_ROOT / "CEF" / "Mac" / "NexusWebUIRuntime.app") not in (
        " ".join(runtime_step.command)
    )


def test_windows_local_install_steps_build_every_artifact_without_publishing(tmp_path: Path) -> None:
    cef_root = tmp_path / "cef_windows_x64"
    vulkan_sdk = tmp_path / "vulkan"
    vs_root = tmp_path / "vs"
    run_root = tmp_path / "run"
    publish_root = run_root / "publish"
    helper_root = run_root / "helper" / "install" / "nexus_web_ui_runtime"

    helper_step, bridge_step, resolver_step = install_local_runtime._windows_steps(
        config="Release",
        cef_root=cef_root,
        vulkan_sdk=vulkan_sdk,
        vs_root=vs_root,
        skip_smoke=True,
        run_root=run_root,
        publish_stage_root=publish_root,
        helper_install_root=helper_root,
    )

    assert helper_step.name == "windows-cef-runtime"
    assert helper_step.expected_outputs == (
        helper_root / "NexusWebUIRuntime.exe",
        helper_root / "nexus_web_ui_runtime.json",
        helper_root / "nexus_web_ui_runtime_build_proof.json",
    )
    assert "-NoInstall" not in helper_step.command
    assert "-BuildRoot" in helper_step.command
    assert _path_argument(helper_step.command, "-BuildRoot") == (run_root / "helper" / "build")
    assert _path_argument(helper_step.command, "-InstallRoot") == helper_root
    assert _path_argument(helper_step.command, "-LogRoot") == (run_root / "logs")
    assert _path_argument(helper_step.command, "-ResultRoot") == (run_root / "helper" / "smoke")
    assert _path_argument(helper_step.command, "-Python") == Path(sys.executable)
    assert _path_argument(helper_step.command, "-SourceIdentityPath") == (publish_root / "source_identity.json")
    assert _path_argument(helper_step.command, "-ExternalInputsPath") == (publish_root / "external_inputs.json")
    assert "-SkipSmoke" in helper_step.command
    assert "-VulkanSdk" not in helper_step.command

    assert bridge_step.name == "windows-native-bridge"
    assert bridge_step.expected_outputs == (
        publish_root / "bridge" / "nexus_web_bridge_windows_x64.dll",
        publish_root / "bridge" / BRIDGE_MANIFEST_FILENAME,
    )
    assert _path_argument(bridge_step.command, "-BuildRoot") == (run_root / "bridge" / "build")
    assert _path_argument(bridge_step.command, "-OutputRoot") == (publish_root / "bridge")
    assert _path_argument(bridge_step.command, "-LogRoot") == (run_root / "logs")

    assert resolver_step.name == "windows-pdb-resolver"
    assert resolver_step.expected_outputs == (
        publish_root / "resolver" / "blender_symbol_extractor.exe",
        publish_root / "resolver" / "build_proof.json",
    )
    assert _path_argument(resolver_step.command, "--output") == (
        publish_root / "resolver" / "blender_symbol_extractor.exe"
    )
    assert _path_argument(resolver_step.command, "--proof") == publish_root / "resolver" / "build_proof.json"

    command_text = "\n".join(" ".join(step.command) for step in (helper_step, bridge_step, resolver_step))
    assert str(install_local_runtime._REPO_ROOT / "CEF" / "Win" / "nexus_web_ui_runtime") not in command_text


def test_windows_local_install_can_opt_into_smoke(tmp_path: Path) -> None:
    run_root = tmp_path / "run"
    helper_step, _bridge_step, _resolver_step = install_local_runtime._windows_steps(
        config="Release",
        cef_root=tmp_path / "cef",
        vulkan_sdk=tmp_path / "vulkan",
        vs_root=tmp_path / "vs",
        skip_smoke=False,
        run_root=run_root,
        publish_stage_root=run_root / "publish",
        helper_install_root=run_root / "helper" / "install" / "nexus_web_ui_runtime",
    )

    assert "-SkipSmoke" not in helper_step.command
    assert _path_argument(helper_step.command, "-BuildRoot") == (run_root / "helper" / "build")


def test_windows_staged_executable_validation_runs_full_pdb_extraction(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    blender_exe = tmp_path / "blender.exe"
    blender_pdb = tmp_path / "blender.pdb"
    blender_exe.write_bytes(b"exe without an RSDS record")
    blender_pdb.write_bytes(b"pdb")
    calls: list[tuple[str, tuple[str, ...]]] = []

    def record_validation_command(name: str, command: tuple[str, ...]) -> None:
        calls.append((name, command))

    def accept_build_proof(_exe: Path, _proof: Path) -> None:
        return None

    monkeypatch.setattr(install_local_runtime, "_find_blender_executable", lambda: blender_exe)
    monkeypatch.setattr(zig_resolver_build, "validate_resolver_build_proof", accept_build_proof)
    monkeypatch.setattr(
        install_local_runtime,
        "_run_validation_command",
        record_validation_command,
    )

    install_local_runtime._validate_windows_staged_executables(
        bridge_root=tmp_path / "bridge",
        resolver=tmp_path / "blender_symbol_extractor.exe",
        resolver_proof=tmp_path / "build_proof.json",
    )

    assert len(calls) == 2
    extraction_name, extraction_command = calls[-1]
    assert extraction_name == "staged Windows PDB resolver full extraction"
    assert "--exe" in extraction_command
    assert str(blender_exe) in extraction_command
    assert "--pdb-path" in extraction_command
    assert str(blender_pdb) in extraction_command
    assert "--dia-dll" not in extraction_command
    assert "--validate-pdb" not in extraction_command


def test_windows_helper_build_embeds_explicit_source_identity_in_runtime_metadata() -> None:
    build_script = (install_local_runtime._WINDOWS_BUILD_SCRIPTS_ROOT / "Build-NexusWebUIRuntime.ps1").read_text(
        encoding="utf-8"
    )
    smoke_script = (install_local_runtime._WINDOWS_BUILD_SCRIPTS_ROOT / "helper_smoke.py").read_text(encoding="utf-8")
    source = build_script + "\n" + smoke_script
    cef_app = (
        install_local_runtime._REPO_ROOT / "nexus_web/cef/helper_src/windows/runtime/src/app/cef_app.cc"
    ).read_text(encoding="utf-8")

    assert '[string]$SourceIdentityPath = ""' in source
    assert '[string]$ExternalInputsPath = ""' in source
    assert '"--source-identity", $SourceIdentityPath' in source
    assert '"--external-inputs", $ExternalInputsPath' in source
    assert '"--build-proof", $BuildProof' in source
    assert "--built-from-commit" not in source
    assert "[int]$BuildParallelism = 2" in source
    assert '"--parallel", $BuildParallelism' in source
    assert "orderly_exit_timeout_seconds = 15.0" in source
    assert "helper.wait(timeout=orderly_exit_timeout_seconds)" in source
    assert "seconds after quit ack" in source
    assert "OnBeforeChildProcessLaunch" in cef_app
    assert 'AppendSwitchWithValue("nexus-web-ui-log-dir"' in cef_app


def test_windows_local_install_loads_msvc_environment_before_running_steps(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, str]] = []
    vs_root = tmp_path / "vs"

    def fake_ensure_windows_build_environment(path: Path) -> None:
        calls.append(("env", str(path)))

    def fake_reset_windows_publish_stage(_path: Path) -> None:
        calls.append(("stage", "reset"))

    def fake_windows_steps(**_kwargs: object) -> tuple[install_local_runtime.InstallStep, ...]:
        return (install_local_runtime.InstallStep("windows-cef-runtime", ("cmd",), ()),)

    def fake_run_step(_prefix: str, step: install_local_runtime.InstallStep) -> int:
        calls.append(("step", step.name))
        return 0

    monkeypatch.setattr(
        install_local_runtime,
        "_ensure_windows_build_environment",
        fake_ensure_windows_build_environment,
    )
    monkeypatch.setattr(
        install_local_runtime,
        "_reset_windows_publish_stage",
        fake_reset_windows_publish_stage,
    )
    monkeypatch.setattr(install_local_runtime, "_windows_steps", fake_windows_steps)
    monkeypatch.setattr(install_local_runtime, "_run_step", fake_run_step)

    def fake_freeze_windows_source_identity(_root: Path) -> WindowsSourceIdentity:
        return _SOURCE_IDENTITY

    def fake_freeze_windows_external_inputs(
        _roots: WindowsExternalInputRoots,
    ) -> tuple[WindowsExternalInputIdentity, ...]:
        return _EXTERNAL_INPUTS

    def fake_write_windows_external_input_identities(
        _path: Path,
        _identities: tuple[WindowsExternalInputIdentity, ...],
    ) -> None:
        return None

    def fake_write_windows_source_identity(_path: Path, _identity: WindowsSourceIdentity) -> None:
        return None

    def fake_assert_windows_external_inputs_unchanged(
        _roots: WindowsExternalInputRoots,
        _identities: tuple[WindowsExternalInputIdentity, ...],
    ) -> None:
        return None

    def fake_assert_windows_source_identity_unchanged(_root: Path, _identity: WindowsSourceIdentity) -> None:
        return None

    def fake_validate_windows_staged_executables(**_kwargs: object) -> None:
        return None

    def fake_publish_windows_runtime_transaction(**_kwargs: object) -> WindowsPublishResult:
        return WindowsPublishResult(
            package_id="package-id",
            package_root=tmp_path / "package",
            rollback_root=tmp_path / "rollback",
        )

    monkeypatch.setattr(
        install_local_runtime,
        "freeze_windows_external_inputs",
        fake_freeze_windows_external_inputs,
    )
    monkeypatch.setattr(
        install_local_runtime,
        "write_windows_external_input_identities",
        fake_write_windows_external_input_identities,
    )
    monkeypatch.setattr(
        install_local_runtime,
        "freeze_windows_source_identity",
        fake_freeze_windows_source_identity,
    )
    monkeypatch.setattr(
        install_local_runtime,
        "write_windows_source_identity",
        fake_write_windows_source_identity,
    )
    monkeypatch.setattr(
        install_local_runtime,
        "assert_windows_external_inputs_unchanged",
        fake_assert_windows_external_inputs_unchanged,
    )
    monkeypatch.setattr(
        install_local_runtime,
        "assert_windows_source_identity_unchanged",
        fake_assert_windows_source_identity_unchanged,
    )
    monkeypatch.setattr(
        install_local_runtime,
        "_validate_windows_staged_executables",
        fake_validate_windows_staged_executables,
    )
    monkeypatch.setattr(
        install_local_runtime,
        "publish_windows_runtime_transaction",
        fake_publish_windows_runtime_transaction,
    )

    status = install_local_runtime._install_windows(
        config="Release",
        cef_root=tmp_path / "cef",
        vulkan_sdk=tmp_path / "vulkan",
        vs_root=vs_root,
        clean_build=False,
        skip_smoke=True,
        run_root=tmp_path / "run",
    )

    assert status == 0
    assert calls == [("stage", "reset"), ("env", str(vs_root)), ("step", "windows-cef-runtime")]


def test_windows_publish_stage_is_cleared_without_removing_build_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cache_root = tmp_path / ".cache" / "native_compile" / "windows"
    publish_root = cache_root / "publish"
    build_marker = cache_root / "helper" / "build" / "marker.txt"
    stale_marker = publish_root / "bridge" / "stale.dll"
    build_marker.parent.mkdir(parents=True)
    build_marker.write_text("build-cache", encoding="utf-8")
    stale_marker.parent.mkdir(parents=True)
    stale_marker.write_text("stale", encoding="utf-8")
    monkeypatch.setattr(install_local_runtime, "_REPO_ROOT", tmp_path)
    install_local_runtime._reset_windows_publish_stage(publish_root)

    assert not publish_root.exists()
    assert build_marker.read_text(encoding="utf-8") == "build-cache"


def test_windows_install_runs_use_distinct_private_stage_roots() -> None:
    first = install_local_runtime._new_windows_run_root()
    second = install_local_runtime._new_windows_run_root()

    assert first != second
    assert first.parent == install_local_runtime._WINDOWS_CACHE_ROOT
    assert len(first.name) == 8
    assert all(character in "0123456789abcdef" for character in first.name)
    assert second.parent == first.parent


def test_local_install_cache_cleaning_is_limited_to_native_compile_cache(tmp_path: Path) -> None:
    cache_root = install_local_runtime._REPO_ROOT / ".cache" / "native_compile" / "test"
    marker = cache_root / "marker.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("ok", encoding="utf-8")

    install_local_runtime._clean_cache_root(cache_root)

    assert not cache_root.exists()

    with pytest.raises(ValueError, match="Refusing to clean cache root outside"):
        install_local_runtime._clean_cache_root(tmp_path / "outside-cache")


# INTENTIONAL_KEEP: This tiny parser keeps the command assertion self-contained.
def _path_argument(command: tuple[str, ...], name: str) -> Path:
    index = command.index(name)
    return Path(command[index + 1])
