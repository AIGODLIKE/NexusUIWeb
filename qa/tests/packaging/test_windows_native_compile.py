from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web.build_scripts.windows import helper_resource_smoke, helper_smoke, verify_native_compile
from nexus_web.build_scripts.windows.helper_resource_smoke import (
    bind_windows_helper_resource_smoke,
    prepare_windows_helper_resource_smoke,
    wait_windows_helper_trusted_context,
)
from nexus_web.native.abi import BRIDGE_MANIFEST_FILENAME
from nexus_web.runtime.helper.upstream import UPSTREAM_CHANNEL_WEBUI, HostUpstreamChannel


def test_windows_native_compile_steps_write_to_cache_and_do_not_install() -> None:
    cache_root = verify_native_compile._DEFAULT_CACHE_ROOT
    cef_root = cache_root / "inputs" / "cef"
    vulkan_sdk = cache_root / "inputs" / "vulkan"
    vs_root = cache_root / "inputs" / "vs"

    helper_step, bridge_step, resolver_step = verify_native_compile._compile_steps(
        selected_helper=True,
        selected_bridge=True,
        selected_resolver=True,
        cache_root=cache_root,
        cef_root=cef_root,
        vulkan_sdk=vulkan_sdk,
        vs_root=vs_root,
        config="Release",
    )

    assert helper_step.name == "windows-cef-helper"
    assert helper_step.expected_outputs == (cache_root / "helper" / "build" / "Release" / "NexusWebUIRuntime.exe",)
    assert "-BuildRoot" in helper_step.command
    assert _path_argument(helper_step.command, "-BuildRoot") == cache_root / "helper" / "build"
    assert _path_argument(helper_step.command, "-InstallRoot") == cache_root / "helper" / "install"
    assert _path_argument(helper_step.command, "-ResultRoot") == cache_root / "helper" / "results"
    assert "-NoInstall" in helper_step.command
    assert "-SkipSmoke" in helper_step.command
    assert "-CheckContracts" in helper_step.command

    assert bridge_step.name == "windows-native-bridge"
    assert bridge_step.expected_outputs == (
        cache_root / "bridge" / "output" / "nexus_web_bridge_windows_x64.dll",
        cache_root / "bridge" / "output" / BRIDGE_MANIFEST_FILENAME,
    )
    assert _path_argument(bridge_step.command, "-BuildRoot") == cache_root / "bridge" / "build"
    assert _path_argument(bridge_step.command, "-OutputRoot") == cache_root / "bridge" / "output"

    assert resolver_step.name == "windows-pdb-resolver"
    assert resolver_step.expected_outputs == (
        cache_root / "pdb_resolver" / "blender_symbol_extractor.exe",
        cache_root / "pdb_resolver" / "build_proof.json",
    )
    assert _path_argument(resolver_step.command, "--cache-root") == cache_root / "pdb_resolver" / "build"
    assert (
        _path_argument(resolver_step.command, "--output")
        == cache_root / "pdb_resolver" / "blender_symbol_extractor.exe"
    )
    assert _path_argument(resolver_step.command, "--proof") == cache_root / "pdb_resolver" / "build_proof.json"

    for step in (helper_step, bridge_step, resolver_step):
        for output in step.expected_outputs:
            assert output.is_relative_to(cache_root)


def test_windows_bridge_only_compile_checks_generated_native_contracts() -> None:
    cache_root = verify_native_compile._DEFAULT_CACHE_ROOT

    contract_step, bridge_step = verify_native_compile._compile_steps(
        selected_helper=False,
        selected_bridge=True,
        selected_resolver=False,
        cache_root=cache_root,
        cef_root=cache_root / "cef",
        vulkan_sdk=cache_root / "vulkan",
        vs_root=cache_root / "vs",
        config="Release",
    )

    assert contract_step.name == "windows-native-contracts"
    assert contract_step.command == (
        sys.executable,
        str(verify_native_compile._GENERATORS_ROOT / "native_contracts.py"),
        "--check",
    )
    assert contract_step.expected_outputs == ()
    assert bridge_step.name == "windows-native-bridge"


def test_windows_native_compile_steps_do_not_replace_formal_artifacts() -> None:
    cache_root = verify_native_compile._DEFAULT_CACHE_ROOT
    steps = verify_native_compile._compile_steps(
        selected_helper=True,
        selected_bridge=True,
        selected_resolver=True,
        cache_root=cache_root,
        cef_root=cache_root / "cef",
        vulkan_sdk=cache_root / "vulkan",
        vs_root=cache_root / "vs",
        config="Release",
    )
    formal_paths = (
        verify_native_compile._WEB_ROOT / "bundles" / "windows" / "x64",
        verify_native_compile._PDB_RESOLVER_ROOT / "blender_symbol_extractor.exe",
        verify_native_compile._REPO_ROOT / "CEF" / "Win" / "nexus_web_ui_runtime",
    )

    command_text = "\n".join(" ".join(step.command) for step in steps)
    for formal_path in formal_paths:
        assert str(formal_path) not in command_text
        for step in steps:
            assert all(output != formal_path for output in step.expected_outputs)


@pytest.mark.parametrize(
    ("cef_directory", "cache_directory", "message"),
    (
        ("cef", "outside", "process cache must be inside"),
        ("runtime", "runtime/profile", "browser cache must be outside"),
        (".", "runtime/profile", "browser cache must be outside"),
    ),
)
def test_windows_smoke_rejects_invalid_cache_before_creating_resources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cef_directory: str,
    cache_directory: str,
    message: str,
) -> None:
    def unexpected_open(resource_base: Path) -> None:
        pytest.fail("Invalid smoke paths reached resource preparation.")

    monkeypatch.setattr(helper_smoke, "_open_smoke_control", unexpected_open)
    with pytest.raises(RuntimeError, match=message):
        helper_smoke.run_smoke(
            installed_exe=tmp_path / "runtime/NexusWebUIRuntime.exe",
            result_root=tmp_path / "result",
            cef_root=tmp_path / cef_directory,
            cache_root=tmp_path / cache_directory,
            ack_file=tmp_path / "ack",
            stdout_path=tmp_path / "stdout",
            stderr_path=tmp_path / "stderr",
            resource_base=tmp_path / "resources",
        )
    assert not list(tmp_path.iterdir())


def test_windows_helper_build_checks_generated_sources_and_contracts() -> None:
    build_script = Path("nexus_web/build_scripts/windows/Build-NexusWebUIRuntime.ps1").read_text(encoding="utf-8")
    smoke_script = Path("nexus_web/build_scripts/windows/helper_smoke.py").read_text(encoding="utf-8")
    source = build_script + "\n" + smoke_script
    resource_smoke = Path("nexus_web/build_scripts/windows/helper_resource_smoke.py").read_text(encoding="utf-8")
    resource_smoke_js = Path("nexus_web/build_scripts/windows/templates/helper_resource_smoke.js").read_text(
        encoding="utf-8"
    )

    assert '$SmokeScript = Join-Path $ScriptDir "helper_smoke.py"' in build_script
    assert '"nexus_web.build_scripts.windows.helper_smoke"' in build_script
    assert "@'" not in build_script
    assert '$ContractGenerator = Join-Path $BuildScriptsRoot "generators\\native_contracts.py"' in source
    assert '$EmbeddedSourceGenerator = Join-Path $BuildScriptsRoot "generators\\embedded_sources.py"' in source
    assert "$embeddedOutput = & $Python $EmbeddedSourceGenerator --check 2>&1" in source
    assert '$HelperProtocolGenerator = Join-Path $BuildScriptsRoot "generators\\helper_protocols.py"' in source
    assert "$helperProtocolOutput = & $Python $HelperProtocolGenerator --check 2>&1" in source
    assert "[switch]$CheckContracts" in source
    assert '$contractArgs += "--check"' in source
    assert "$contractOutput = & $Python @contractArgs 2>&1" in source
    assert '$InstallRoot = Join-Path $BuildRoot "install\\nexus_web_ui_runtime"' in source
    assert '$InstallRoot = Join-Path $LabRoot "nexus_web_ui_runtime"' not in source
    assert '$SmokeCacheRoot = Join-Path $SmokeCefRoot "process_cache"' in source
    assert '$SmokeCacheRoot = Join-Path $SmokeCefRoot "browser_state\\runtime\\default"' not in source
    assert 'if "Cannot create profile at path" in stderr_text:' in source
    assert 'Join-Path $env:VSINSTALLDIR "Common7\\IDE\\CommonExtensions\\Microsoft\\CMake\\Ninja\\ninja.exe"' in source
    assert "format_create_surface_command" in source
    assert "surface=HelperSurfaceLaunch(" in source
    assert "frame_channel=HelperFrameChannel(" in source
    assert "frame_transport='windows_shared_memory'" not in source
    assert "format_quit_command" in source
    assert "prepare_windows_helper_resource_smoke(resource_base)" in source
    assert "resource_root_path=str(resources.page_root)" in source
    assert "bind_windows_helper_resource_smoke(" in source
    assert "windows_helper_resource_smoke_script(resources)" in source
    assert "verify_windows_helper_resource_smoke(resources)" in source
    assert "--nexus-web-ui-resource-cache-dir={resources.root}" in source
    assert "publish_resource_data" in resource_smoke
    assert "await reader.cancel();" in resource_smoke_js
    assert "window.__nexusModuleSmoke === 'module-chunk-ok'" in resource_smoke_js
    assert "for (let index = 0; index < 6; ++index)" in resource_smoke_js
    assert "text.startsWith('NEXUS_RESOURCE_SMOKE\\n')" in resource_smoke_js
    assert "text.startsWith('NEXUS_RESOURCE_SMOKE\\\\n')" not in resource_smoke_js
    assert "if (replay.status !== 404)" in resource_smoke_js
    assert "marker upload failed" in resource_smoke_js
    assert "await fetch(completionUploadUrl" in resource_smoke_js
    assert "resource smoke completion marker not received" in resource_smoke
    assert "resource smoke second upload payload mismatch" in resource_smoke
    assert "resource smoke leaked a temporary file" in resource_smoke
    assert 'if not _wait_text(helper_log, "frame_handoff: published", 30000):' in source
    assert "time.sleep(1.0)" not in source
    helper_events = Path("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime_events.cc").read_text(
        encoding="utf-8"
    )
    assert 'AppendTextFile(options_.result_dir + L"\\\\nexus_web_ui_runtime.log"' in helper_events
    assert '"frame_handoff: published\\n"' in helper_events
    assert "create_control_pipe" in source
    assert "create_control_wakeup_event" in source
    assert "signal_control_wakeup_event(control.control_wakeup_handle)" in source
    assert "create_inheritable_key_section" in source
    assert "sign_control_line" in source
    assert "--nexus-web-ui-control-handle={control.read_handle}" in source
    assert "--nexus-web-ui-control-wakeup-handle={control.control_wakeup_handle}" in source
    assert "--nexus-web-ui-key-handle={control.key_handle}" in source
    assert "--nexus-web-ui-upstream-handle={control.upstream_handle}" in source
    assert "create_host_upstream_channel()" in source
    assert "wait_windows_helper_trusted_context(" in source
    assert "timeout_ms=15000" in source
    assert "--nexus-web-ui-control-fifo" not in source
    assert "--nexus-web-ui-control-ack-file={ack_file}" in source
    assert "--nexus-web-ui-host-pid={os.getpid()}" in source
    assert "--target-frames" not in source
    assert "--nexus-web-ui-width" not in source
    assert "--nexus-web-ui-height" not in source
    assert "--nexus-web-ui-browser-state-key" not in source
    assert (
        "_send_control_many(control, (javascript_command, format_status_command(sequence=status_sequence)))" in source
    )
    assert "control.next_sequence()" in source
    assert "acknowledge=lambda events: _ack_upstream(control, events)" in source
    assert "status ack not received after WebUI context" in source
    assert "format_webui_interaction_command" not in source


def test_windows_helper_resource_smoke_rebinds_all_manifests_to_renderer_document(
    tmp_path: Path,
) -> None:
    resources = prepare_windows_helper_resource_smoke(tmp_path)
    assert resources.page_url.startswith("http://local-")
    assert resources.page_url.endswith(".localhost/resource_smoke.html")
    assert (resources.page_root / "resource_smoke.css").is_file()
    assert (resources.page_root / "resource_smoke_entry.mjs").is_file()
    assert "resource_smoke_chunk.mjs" in (resources.page_root / "resource_smoke_entry.mjs").read_text(encoding="utf-8")
    assert (resources.page_root / "resource_smoke_chunk.mjs").is_file()
    old_keys = {
        resources.read_record.resource_key,
        resources.first_upload_record.resource_key,
        resources.second_upload_record.resource_key,
        resources.completion_upload_record.resource_key,
    }

    bind_windows_helper_resource_smoke(
        resources,
        session_id="surface.smoke",
        document_id="doc_renderer",
    )

    manifests = (
        resources.read_manifest,
        resources.first_upload_manifest,
        resources.second_upload_manifest,
        resources.completion_upload_manifest,
    )
    for manifest_path in manifests:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert payload["binding"]["sessionId"] == "surface.smoke"
        assert payload["binding"]["documentId"] == "doc_renderer"
        assert payload["resourceKey"] not in old_keys


@pytest.mark.parametrize("outcome", ["completed", "retained", "rolled_back"])
def test_windows_helper_resource_smoke_waits_for_upload_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    resources = prepare_windows_helper_resource_smoke(tmp_path)
    resources.first_upload_data.write_bytes(resources.first_upload_payload)
    resources.second_upload_data.write_bytes(resources.second_upload_payload)
    resources.completion_upload_data.write_bytes(resources.completion_upload_payload)
    resources.first_upload_manifest.unlink()
    resources.second_upload_manifest.unlink()
    now = 0.0

    def advance(seconds: float) -> None:
        nonlocal now
        now += seconds
        if outcome != "retained" and resources.completion_upload_manifest.exists():
            resources.completion_upload_manifest.unlink()
            if outcome == "rolled_back":
                resources.completion_upload_data.unlink()

    monkeypatch.setattr(helper_resource_smoke, "time", SimpleNamespace(monotonic=lambda: now, sleep=advance))
    result = helper_resource_smoke.verify_windows_helper_resource_smoke(resources, timeout_ms=100)
    expected = {
        "completed": None,
        "retained": "resource smoke upload manifest was not consumed",
        "rolled_back": "resource smoke completion marker not received",
    }
    assert result == expected[outcome]
    assert 0 < now <= 0.1


def test_windows_helper_resource_smoke_reads_renderer_context_identity() -> None:
    payload = base64.b64encode(
        json.dumps(
            {
                "sessionId": "surface.smoke",
                "documentId": "doc.renderer",
                "trusted": True,
            }
        ).encode("utf-8")
    )
    upstream = cast(
        HostUpstreamChannel,
        SimpleNamespace(
            drain=lambda max_events=128: (
                SimpleNamespace(
                    logical_channel=UPSTREAM_CHANNEL_WEBUI,
                    surface_id="surface.smoke",
                    kind="context_created",
                    payload=payload,
                ),
            )
        ),
    )

    assert wait_windows_helper_trusted_context(
        upstream,
        "surface.smoke",
        timeout_ms=10,
    ) == ("surface.smoke", "doc.renderer")


def test_windows_native_compile_cache_root_must_stay_under_default_cache(tmp_path: Path) -> None:
    assert verify_native_compile._validate_cache_root(verify_native_compile._DEFAULT_CACHE_ROOT) == 0
    assert verify_native_compile._validate_cache_root(verify_native_compile._DEFAULT_CACHE_ROOT / "nested") == 0

    assert verify_native_compile._validate_cache_root(tmp_path / "outside-cache") == 2


def test_windows_native_compile_clean_rejects_outside_default_cache(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Cache root must stay under"):
        verify_native_compile._clean_cache_root(tmp_path / "outside-cache")


def test_windows_native_compile_resolver_needs_no_path_tools() -> None:
    # The pinned repo-local Zig toolchain builds the resolver; nothing is
    # probed on PATH (zig_resolver_build verifies the toolchain identity).
    assert (
        verify_native_compile._required_tools(
            selected_helper=False,
            selected_bridge=False,
            selected_resolver=True,
        )
        == ()
    )


def test_windows_native_compile_loads_vcvars_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    vs_root = tmp_path / "vs"
    vcvars = vs_root / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
    vcvars.parent.mkdir(parents=True)
    vcvars.write_text("@echo off\n", encoding="utf-8")

    def fake_run(
        command: str,
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        assert command == f'call "{vcvars}" >nul && set'
        return subprocess.CompletedProcess(
            command,
            0,
            stdout="=C:=C:\\ignored\nPATH=C:\\Tools\nPath=C:\\Stale\nINCLUDE=C:\\Include\n",
            stderr="",
        )

    monkeypatch.setattr(verify_native_compile.subprocess, "run", fake_run)

    env = verify_native_compile._load_vcvars_environment(vs_root)

    assert env == {
        "PATH": "C:\\Tools",
        "INCLUDE": "C:\\Include",
    }


def test_windows_native_compile_always_selects_requested_toolchain(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    vs_root = tmp_path / "vs"
    sdk_root = tmp_path / "sdk"
    cl = vs_root / "VC" / "Tools" / "bin" / "cl.exe"
    link = vs_root / "VC" / "Tools" / "bin" / "link.exe"
    rc = sdk_root / "bin" / "rc.exe"
    for path in (cl, link, rc):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    loaded = {
        "VSINSTALLDIR": str(vs_root),
        "WindowsSdkDir": str(sdk_root),
        "PATH": "selected-path",
    }

    def fake_load_vcvars(_root: Path) -> dict[str, str]:
        return loaded

    tools = {"cl.exe": str(cl), "link.exe": str(link), "rc.exe": str(rc)}

    def fake_which(name: str) -> str | None:
        return tools.get(name)

    monkeypatch.setenv("PATH", "stale-toolchain")
    monkeypatch.setattr(
        verify_native_compile,
        "_load_vcvars_environment",
        fake_load_vcvars,
    )
    monkeypatch.setattr(
        verify_native_compile.shutil,
        "which",
        fake_which,
    )

    assert verify_native_compile._ensure_msvc_environment(vs_root)
    assert os.environ["PATH"] == "selected-path"


def test_windows_native_compile_default_vs_root_prefers_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    vs_root = tmp_path / "Visual Studio"
    monkeypatch.setenv("VSINSTALLDIR", str(vs_root))

    assert verify_native_compile._default_vs_root() == vs_root


def test_windows_native_compile_windows_sdk_inputs_are_explicit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sdk_root = tmp_path / "Windows Kits" / "10"
    sdk_version = "10.0.26100.0"
    for relative_path in (
        Path("Include") / sdk_version / "um" / "windows.h",
        Path("Include") / sdk_version / "shared" / "windef.h",
        Path("Lib") / sdk_version / "um" / "x64" / "kernel32.lib",
        Path("Lib") / sdk_version / "ucrt" / "x64" / "libucrt.lib",
    ):
        path = sdk_root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")

    monkeypatch.setenv("WindowsSdkDir", str(sdk_root))
    monkeypatch.setenv("WindowsSDKVersion", sdk_version + "\\")

    assert verify_native_compile._missing_windows_sdk_inputs() == ()

    (sdk_root / "Include" / sdk_version / "um" / "windows.h").unlink()

    assert verify_native_compile._missing_windows_sdk_inputs() == (
        str(sdk_root / "Include" / sdk_version / "um" / "windows.h"),
    )


def test_portable_bridge_proof_uses_lf_and_preserves_original_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib
    import json
    import sys

    from nexus_web.build_scripts.windows import bridge_build_proof
    from nexus_web.contracts.json import JSONValue

    inputs: dict[str, JSONValue] = {
        "schema_version": 1,
        "platform": "windows",
        "arch": "x64",
        "target": "bridge",
        "config": "Release",
        "source_identity": "a" * 40 + "+sha256:" + "b" * 64,
        "source_manifest_sha256": "b" * 64,
        "framework_version": "0.2.0",
        "native_inputs_sha256": "c" * 64,
        "external_inputs": dict.fromkeys(("msvc", "windows-sdk", "vulkan"), "d" * 64),
    }
    binary = tmp_path / "nexus_web_bridge_windows_x64.dll"
    binary.write_bytes(b"\0bridge fixture")
    (tmp_path / "bridge.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "status": "ready",
                "platform": "windows",
                "arch": "x64",
                "bridge_filename": binary.name,
                "bridge_abi": 10,
                "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            }
        ),
        encoding="utf-8",
    )

    def frozen_inputs(_repo: Path, _output: Path, _vulkan: Path) -> dict[str, JSONValue]:
        return inputs.copy()

    monkeypatch.setattr(bridge_build_proof, "freeze_bridge_inputs", frozen_inputs)
    record = tmp_path / "inputs.json"
    for action in ("freeze", "seal"):
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "bridge_build_proof.py",
                action,
                "--output",
                str(tmp_path),
                "--record",
                str(record),
                "--vulkan",
                str(tmp_path),
            ],
        )
        assert bridge_build_proof.main() == 0
    proof = tmp_path / "bridge.build-proof.json"
    assert b"\r" not in record.read_bytes() + proof.read_bytes()
    payload = json.loads(proof.read_text(encoding="utf-8"))
    assert all(payload[key] == value for key, value in inputs.items())
    bridge_build_proof.validate_bridge_delivery(binary, repo_root=tmp_path, check_inputs=False)
    binary.write_bytes(b"\0damaged bridge")
    with pytest.raises(ValueError, match="differ"):
        bridge_build_proof.validate_bridge_delivery(binary, repo_root=tmp_path, check_inputs=False)


# INTENTIONAL_KEEP: This tiny parser keeps the command assertion self-contained.
def _path_argument(command: tuple[str, ...], name: str) -> Path:
    index = command.index(name)
    return Path(command[index + 1])
