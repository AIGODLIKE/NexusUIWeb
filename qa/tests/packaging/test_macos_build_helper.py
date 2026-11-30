from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import NoReturn

import pytest

from nexus_web.build_scripts._shared.runtime_inputs import RuntimeInputs, input_files
from nexus_web.build_scripts._shared.runtime_licenses import (
    CEF_LICENSE_FILENAME,
    CHROMIUM_CREDITS_FILENAME,
    PROJECT_APACHE_FILENAME,
    PROJECT_GPL_FILENAME,
    PROJECT_NOTICE_FILENAME,
    RUNTIME_LICENSE_DIR_NAME,
    RuntimeLicensePackagingError,
)
from nexus_web.build_scripts.macos import build_helper, build_inputs, runtime_candidate, signing
from nexus_web.identity.runtime import WEB_VERSION_TEXT
from nexus_web.runtime.availability.package import macos as macos_package


def _unexpected_call(*_args: object, **_kwargs: object) -> NoReturn:
    pytest.fail("This action must not occur in this test.")


def _ignore_call(*_args: object, **_kwargs: object) -> None:
    return None


def _successful_sign(_app: Path) -> bool:
    return True


def _fake_cmake(_options: build_helper._BuildOptions) -> str:
    return "cmake"


def test_build_helper_installs_latest_frame_broker_into_output_app(tmp_path: Path) -> None:
    source_broker = tmp_path / "build" / "Debug" / "NexusWebUIFrameBroker"
    output_app = tmp_path / "NexusWebUIRuntime.app"
    stale_broker = output_app / "Contents" / "MacOS" / "NexusWebUIFrameBroker"
    source_broker.parent.mkdir(parents=True)
    stale_broker.parent.mkdir(parents=True)
    source_broker.write_bytes(b"new broker")
    stale_broker.write_bytes(b"old broker")

    assert build_helper.install_frame_broker(source_broker, output_app)

    assert stale_broker.read_bytes() == b"new broker"
    if os.name != "nt":
        assert stale_broker.stat().st_mode & 0o111


def test_build_helper_rejects_missing_frame_broker(tmp_path: Path) -> None:
    assert not build_helper.install_frame_broker(tmp_path / "missing", tmp_path / "NexusWebUIRuntime.app")


@pytest.mark.usefixtures("runtime_source_archives")
def test_build_helper_installs_complete_runtime_legal_files(tmp_path: Path) -> None:
    cef_root = tmp_path / "cef_macos_arm64"
    app = tmp_path / "NexusWebUIRuntime.app"
    cef_root.mkdir()
    (cef_root / "LICENSE.txt").write_text("cef license", encoding="utf-8")
    (cef_root / "CREDITS.html").write_text("chromium credits", encoding="utf-8")

    license_dir = app / "Contents" / "Resources" / RUNTIME_LICENSE_DIR_NAME
    license_dir.mkdir(parents=True)
    (license_dir / PROJECT_GPL_FILENAME).write_bytes((build_helper._REPO_ROOT / "COPYING").read_bytes())
    build_helper.install_macos_runtime_legal_files(cef_root=cef_root, app=app)

    assert not (license_dir / PROJECT_GPL_FILENAME).exists()
    assert (license_dir / PROJECT_APACHE_FILENAME).read_bytes() == (build_helper._WEB_ROOT / "LICENSE").read_bytes()
    assert (license_dir / PROJECT_NOTICE_FILENAME).read_bytes() == build_helper._PROJECT_NOTICE.read_bytes()
    assert (license_dir / CEF_LICENSE_FILENAME).read_text(encoding="utf-8") == "cef license"
    assert (license_dir / CHROMIUM_CREDITS_FILENAME).read_text(encoding="utf-8") == "chromium credits"


@pytest.mark.usefixtures("runtime_source_archives")
def test_build_helper_rejects_incomplete_runtime_legal_files(tmp_path: Path) -> None:
    cef_root = tmp_path / "cef_macos_arm64"
    cef_root.mkdir()
    (cef_root / "LICENSE.txt").write_text("cef license", encoding="utf-8")

    with pytest.raises(RuntimeLicensePackagingError, match="CREDITS.html"):
        build_helper.install_macos_runtime_legal_files(
            cef_root=cef_root,
            app=tmp_path / "NexusWebUIRuntime.app",
        )


def test_build_helper_writes_macos_runtime_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    from qa.tests.runtime._runtime_fixtures import _write_macos_app

    _write_macos_app(app, nexus_web_ui_version=WEB_VERSION_TEXT)

    identity_path = build_helper.write_macos_runtime_identity(app=app, config="Debug")
    identity = macos_package.load_macos_runtime_identity(identity_path)
    macos_package.validate_macos_runtime_package(app, identity, verify_hashes=True)

    assert identity.platform == "macos"
    assert identity.arch == "arm64"
    assert identity.runtime_version == "local-debug"
    assert identity.build_kind == "debug"
    assert identity.nexus_web_ui_version == WEB_VERSION_TEXT
    assert "+sha256:" in identity.built_from_commit

    (app / Path(macos_package.MACOS_RUNTIME_HASH_CHECK_ENTRIES[0])).write_bytes(b"changed")
    with pytest.raises(macos_package.MacOSRuntimeIdentityError, match="hash mismatch"):
        macos_package.validate_macos_runtime_package(app, identity, verify_hashes=True)
    refreshed_path = build_helper.write_macos_runtime_identity(app=app, config="Debug")
    refreshed = macos_package.load_macos_runtime_identity(refreshed_path)
    macos_package.validate_macos_runtime_package(app, refreshed, verify_hashes=True)
    assert refreshed.built_from_commit == identity.built_from_commit
    assert refreshed.built_at_utc == identity.built_at_utc
    assert refreshed.nexus_web_ui_version == identity.nexus_web_ui_version


@pytest.mark.parametrize("path", ("existing.py", "new.py", "nexus_web/cef/new.cc"))
def test_macos_source_provenance_records_changed_and_new_source(tmp_path: Path, path: str) -> None:
    (tmp_path / "blender_manifest.toml").write_text('version = "0.2.0"\n')
    (tmp_path / "existing.py").write_text("original")
    before = build_inputs.source_provenance(tmp_path)
    for generated in (
        ".cache/native_compile/macos/CMakeCache.txt",
        ".import_linter_cache/graph.json",
        "CEF/Mac/build/helper/build.ninja",
    ):
        cache = tmp_path / generated
        cache.parent.mkdir(parents=True)
        cache.write_text("generated during verification")
    assert build_inputs.source_provenance(tmp_path) == before
    (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / path).write_text("changed source")
    after = build_inputs.source_provenance(tmp_path)
    assert before != after
    assert after[0] == "archive+sha256:" + after[1]


def test_macos_runtime_plists_use_shared_deployment_target() -> None:
    source_root = build_helper._HELPER_SOURCE
    cmake_source = (source_root / "CMakeLists.txt").read_text(encoding="utf-8")
    runtime_plist = (source_root / "mac" / "Info.plist.in").read_text(encoding="utf-8")
    helper_plist = (source_root / "mac" / "helper-Info.plist.in").read_text(encoding="utf-8")

    assert 'set(NEXUS_MACOS_DEPLOYMENT_TARGET "13.0")' in cmake_source
    assert "<string>${NEXUS_MACOS_DEPLOYMENT_TARGET}</string>" in runtime_plist
    assert "<string>${NEXUS_MACOS_DEPLOYMENT_TARGET}</string>" in helper_plist
    assert r'string(REPLACE "\${NEXUS_MACOS_DEPLOYMENT_TARGET}"' in cmake_source


def test_macos_runtime_plists_declare_local_network_usage() -> None:
    source_root = build_helper._HELPER_SOURCE
    runtime_plist = (source_root / "mac" / "Info.plist.in").read_text(encoding="utf-8")
    helper_plist = (source_root / "mac" / "helper-Info.plist.in").read_text(encoding="utf-8")

    for plist in (runtime_plist, helper_plist):
        assert "<key>CFBundleDisplayName</key>" in plist
        assert "<string>Nexus UI Web</string>" in plist
        assert "<key>NSAppTransportSecurity</key>" in plist
        assert "<key>NSAllowsLocalNetworking</key>" in plist
        assert "<key>NSLocalNetworkUsageDescription</key>" in plist
        assert "services on this Mac and the local network" in plist


def test_macos_runtime_bundle_declares_packaged_app_icon() -> None:
    source_root = build_helper._HELPER_SOURCE
    cmake_source = (source_root / "CMakeLists.txt").read_text(encoding="utf-8")
    runtime_plist = (source_root / "mac" / "Info.plist.in").read_text(encoding="utf-8")

    assert "assets/brand/${NEXUS_RUNTIME_ICON_NAME}" in cmake_source
    assert "nexus-web-macos-icon.icns" in cmake_source
    assert "MACOSX_PACKAGE_LOCATION Resources" in cmake_source
    assert "<key>CFBundleIconFile</key>" in runtime_plist
    assert "<string>${MACOSX_BUNDLE_ICON_FILE}</string>" in runtime_plist


def test_macos_runtime_cmake_remaps_local_source_paths() -> None:
    cmake_source = (build_helper._HELPER_SOURCE / "CMakeLists.txt").read_text(encoding="utf-8")

    assert 'get_filename_component(NEXUS_REPO_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../../.." REALPATH)' in cmake_source
    assert 'get_filename_component(NEXUS_CEF_SOURCE_ROOT "${CEF_ROOT}" REALPATH)' in cmake_source
    for flag in ("ffile-prefix-map", "fdebug-prefix-map", "fmacro-prefix-map"):
        assert f'"-{flag}=${{NEXUS_REPO_ROOT}}=nexus-ui-web"' in cmake_source
        assert f'"-{flag}=${{NEXUS_CEF_SOURCE_ROOT}}=cef"' in cmake_source
    assert cmake_source.index("add_compile_options(${NEXUS_LOCAL_PATH_PREFIX_MAP_FLAGS})") < cmake_source.index(
        'add_subdirectory("${CEF_LIBCEF_DLL_WRAPPER_PATH}"'
    )


def test_macos_runtime_cmake_builds_frame_broker_authorization_source() -> None:
    cmake_source = (build_helper._HELPER_SOURCE / "CMakeLists.txt").read_text(encoding="utf-8")
    broker_target_source = cmake_source.split("add_executable(${NEXUS_FRAME_BROKER_TARGET}", maxsplit=1)[1].split(
        ")",
        maxsplit=1,
    )[0]

    assert "NEXUS_FRAME_BROKER_AUTHORIZATION_SOURCE" in cmake_source
    assert "nexus_web_frame_broker_authorization.mm" in cmake_source
    assert "${NEXUS_FRAME_BROKER_AUTHORIZATION_SOURCE}" in broker_target_source


@pytest.mark.parametrize("identity", ("", "-", "  "))
def test_build_helper_rejects_missing_or_adhoc_signing_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    identity: str,
) -> None:
    monkeypatch.setenv(signing.IDENTITY_ENV, identity)
    monkeypatch.setattr(signing.subprocess, "run", _unexpected_call)
    assert not build_helper.sign_runtime_app(tmp_path / "NexusWebUIRuntime.app")


def test_build_helper_uses_explicit_codesign_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, ...]] = []
    digest = "A" * 40

    def fake_run(command: tuple[str, ...], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if command[0] == "security":
            return subprocess.CompletedProcess(command, 0, stdout=f'1) {digest} "Nexus Project"\n', stderr="")
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    def fake_which(name: str) -> str | None:
        return "/usr/bin/codesign" if name == "codesign" else None

    monkeypatch.setenv(signing.IDENTITY_ENV, "Nexus Project")
    monkeypatch.setattr(build_helper.shutil, "which", fake_which)
    monkeypatch.setattr(build_helper.subprocess, "run", fake_run)

    app = tmp_path / "NexusWebUIRuntime.app"
    nested = app / "Contents" / "Frameworks" / "Renderer.app"
    executable = nested / "Contents" / "MacOS" / "Renderer"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"\xcf\xfa\xed\xfe" + b"test executable")
    main = app / "Contents" / "MacOS" / "NexusWebUIRuntime"
    main.parent.mkdir(parents=True)
    main.write_bytes(b"\xcf\xfa\xed\xfe" + b"main executable")
    for bundle, name in ((app, "NexusWebUIRuntime"), (nested, "Renderer")):
        (bundle / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": name}))

    assert build_helper.sign_runtime_app(app)
    signed = calls[:-1]
    assert [call[-1] for call in signed] == [str(nested), str(app)]
    assert all("--deep" not in call and digest in call for call in signed)
    assert all("--preserve-metadata=identifier,entitlements,flags,runtime" in call for call in signed)
    assert calls[-1] == ("/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app))


def test_macos_generated_check_reads_the_target_checkout_without_cached_imports(tmp_path: Path) -> None:
    root = Path(build_helper.__file__).resolve().parents[3]
    shutil.copytree(root / "nexus_web", tmp_path / "nexus_web", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(root / "blender_manifest.toml", tmp_path / "blender_manifest.toml")
    build_inputs.assert_macos_generated_sources_current(tmp_path)
    source = tmp_path / "nexus_web" / "cef" / "page_data.py"
    source.write_text(
        source.read_text(encoding="utf-8").replace("PAGE_DATA_MAX_ITEMS = 16", "PAGE_DATA_MAX_ITEMS = 17"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="stale"):
        build_inputs.assert_macos_generated_sources_current(tmp_path)
    script = "import sys; sys.path.insert(0, sys.argv[1]); from nexus_web.build_scripts.generators.helper_protocols import write_helper_protocol_outputs; write_helper_protocol_outputs()"
    subprocess.run((sys.executable, "-I", "-B", "-c", script, str(tmp_path)), check=True, capture_output=True)
    build_inputs.assert_macos_generated_sources_current(tmp_path)


def test_missing_signing_identity_stops_before_compilation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(signing.IDENTITY_ENV, raising=False)
    monkeypatch.setattr(build_helper, "_validated_cmake", _fake_cmake)
    monkeypatch.setattr(build_helper, "selected_macos_toolchain", lambda: pytest.fail("must reject before compiling"))
    monkeypatch.setattr(build_helper.sys, "platform", "darwin")
    assert build_helper.main(["--no-install"]) == 3


@pytest.mark.usefixtures("runtime_source_archives")
@pytest.mark.parametrize("failure", (None, "signing", "changed-inputs"))
def test_candidate_assembly_preserves_build_origin_and_does_not_publish(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str | None
) -> None:
    from qa.tests.runtime._runtime_fixtures import _write_macos_app

    app = tmp_path / "Debug" / "NexusWebUIRuntime.app"
    _write_macos_app(app)
    original = macos_package.macos_runtime_identity_path(app).read_bytes()
    broker = tmp_path / "broker"
    broker.write_bytes(b"new broker")
    cef = tmp_path / "cef"
    cef.mkdir()
    (cef / "LICENSE.txt").write_text("cef license")
    (cef / "CREDITS.html").write_text("credits")
    tools = build_inputs.MacOSToolchain(
        Path("tool"), Path("tool"), Path("tool"), "test-sdk", Path("cmake"), Path("ninja")
    )
    inputs = build_inputs.MacOSBuildInputs(
        tools,
        "a" * 64,
        "b" * 64,
        "c" * 64,
        (),
        "Debug",
        "a" * 40 + "+sha256:" + "b" * 64,
        "b" * 64,
        WEB_VERSION_TEXT,
        macos_package.expected_macos_runtime_identity(),
    )
    import json
    from typing import cast

    from nexus_web.build_scripts.macos import build_proof
    from nexus_web.contracts.json import JSONValue
    from qa.tests.runtime._runtime_fixtures import _write_macos_build_proofs

    (app / "Contents/MacOS/NexusWebUIFrameBroker").write_bytes(b"new broker")
    payload = cast(dict[str, JSONValue], json.loads(macos_package.macos_runtime_identity_path(app).read_text()))
    _write_macos_build_proofs(app, payload)
    bridge = tmp_path / "libnexus_web_bridge_macos_arm64.dylib"
    bridge.write_bytes(b"bridge")
    bridge_inputs = replace(inputs, config="bridge")
    original_bridge = build_proof.write_native_build_proof(
        path=build_proof.native_proof_file(bridge),
        inputs=bridge_inputs,
        target="bridge",
        artifacts_root=bridge.parent,
        artifacts=(bridge,),
    )

    from nexus_web.build_scripts.macos.bridge_delivery import write_bridge_delivery

    write_bridge_delivery(bridge, original_bridge, "")

    def frozen(*_args: object, **_kwargs: object) -> build_inputs.MacOSBuildInputs:
        return bridge_inputs

    monkeypatch.setattr(build_proof, "freeze_macos_build_inputs", frozen)
    monkeypatch.setattr(runtime_candidate, "require_signing_identity", lambda: "D" * 40)
    monkeypatch.setattr(runtime_candidate, "assert_macos_build_inputs_unchanged", _ignore_call)
    monkeypatch.setattr(build_helper, "sign_runtime_app", _successful_sign)
    monkeypatch.setattr(runtime_candidate, "verify_macos_build_signature", _ignore_call)
    monkeypatch.setattr(build_helper, "_install_public_runtime_app", _unexpected_call)
    candidate = runtime_candidate.assemble_runtime_candidate(
        built_app=app, built_broker=broker, cef_root=cef, inputs=inputs, bridge=bridge
    )
    assert candidate != app
    assert macos_package.macos_runtime_identity_path(candidate).read_bytes() == original
    assert macos_package.macos_runtime_identity_path(app).read_bytes() == original
    assert (candidate / "Contents" / "MacOS" / "NexusWebUIFrameBroker").read_bytes() == b"new broker"
    assert (candidate / "Contents" / "Resources" / build_inputs.BUILD_RECORD_NAME).is_file()
    if failure is not None:
        sentinel = candidate / "previous-success"
        sentinel.write_text("preserve this candidate")
        checks = 0

        def check_inputs(*_args: object, **_kwargs: object) -> None:
            nonlocal checks
            checks += 1
            if failure == "changed-inputs" and checks == 2:
                raise ValueError("inputs changed while signing")

        monkeypatch.setattr(runtime_candidate, "assert_macos_build_inputs_unchanged", check_inputs)
        if failure == "signing":

            def fail_sign(_app: Path) -> bool:
                return False

            monkeypatch.setattr(build_helper, "sign_runtime_app", fail_sign)
        with pytest.raises(ValueError, match="sign|inputs changed"):
            runtime_candidate.assemble_runtime_candidate(
                built_app=app, built_broker=broker, cef_root=cef, inputs=inputs, bridge=bridge
            )
        assert sentinel.read_text() == "preserve this candidate"
    assert not tuple(app.parent.glob("nexus-candidate-*"))


def test_macos_native_reuse_checks_actual_outputs_and_separates_package_changes(tmp_path: Path) -> None:
    tools = build_inputs.MacOSToolchain(Path("tool"), Path("tool"), Path("tool"), "sdk", Path("cmake"), Path("ninja"))
    inputs = build_inputs.MacOSBuildInputs(
        tools,
        "a" * 64,
        "b" * 64,
        "c" * 64,
        (("compiler", "original"),),
        "Debug",
        "a" * 40 + "+sha256:" + "b" * 64,
        "b" * 64,
        WEB_VERSION_TEXT,
        macos_package.expected_macos_runtime_identity(),
    )
    output = tmp_path / "program"
    output.write_bytes(b"compiled output")
    record = tmp_path / "inputs.json"
    build_inputs.write_macos_build_record(record, inputs, (output,))
    assert build_inputs.native_build_is_current(record, inputs, (output,))
    assert build_inputs.native_build_is_current(record, replace(inputs, package_sha256="changed"), (output,))
    assert build_inputs.native_build_is_current(record, replace(inputs, verification_sha256="changed"), (output,))
    assert build_inputs.native_build_is_current(
        record, replace(inputs, external_materials=(("license", "changed"),)), (output,)
    )
    assert not build_inputs.native_build_is_current(record, replace(inputs, native_sha256="changed"), (output,))
    assert not build_inputs.native_build_is_current(
        record, replace(inputs, external=(("compiler", "changed"),)), (output,)
    )
    output.write_bytes(b"different binary")
    assert not build_inputs.native_build_is_current(record, inputs, (output,))


def test_macos_native_reuse_detects_changed_resources_links_and_permissions(tmp_path: Path) -> None:
    tools = build_inputs.MacOSToolchain(Path("tool"), Path("tool"), Path("tool"), "sdk", Path("cmake"), Path("ninja"))
    inputs = build_inputs.MacOSBuildInputs(
        tools,
        "a" * 64,
        "b" * 64,
        "c" * 64,
        (),
        "Debug",
        "a" * 40 + "+sha256:" + "b" * 64,
        "b" * 64,
        WEB_VERSION_TEXT,
        macos_package.expected_macos_runtime_identity(),
    )
    app = tmp_path / "app"
    app.mkdir()
    resource = app / "resource"
    resource.write_bytes(b"original")
    (app / "alias").symlink_to("resource")
    record = tmp_path / "record.json"
    build_inputs.write_macos_build_record(record, inputs, (app,))
    resource.write_bytes(b"different")
    assert not build_inputs.native_build_is_current(record, inputs, (app,))
    resource.write_bytes(b"original")
    assert build_inputs.native_build_is_current(record, inputs, (app,))
    if os.name != "nt":
        resource.chmod(resource.stat().st_mode ^ 0o100)
        assert not build_inputs.native_build_is_current(record, inputs, (app,))
    outside = tmp_path / "outside"
    outside.write_bytes(b"not in the recorded tree")
    (app / "alias").unlink()
    (app / "alias").symlink_to(outside)
    with pytest.raises(ValueError, match="outside its recorded tree"):
        build_inputs.write_macos_build_record(record, inputs, (app,))


@pytest.mark.usefixtures("runtime_source_archives")
def test_reused_native_build_refreshes_nested_bundle_materials_without_rebuilding_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from qa.tests.runtime._runtime_fixtures import _write_macos_app

    build_dir = tmp_path / "build"
    app = build_dir / "Debug/NexusWebUIRuntime.app"
    _write_macos_app(app)
    original = macos_package.load_macos_runtime_identity(macos_package.macos_runtime_identity_path(app))
    cef = tmp_path / "cef"
    cef.mkdir()
    for name in ("LICENSE.txt", "CREDITS.html"):
        (cef / name).write_text(name)
    broker = build_dir / "Debug/NexusWebUIFrameBroker"
    broker.write_bytes(b"broker")
    for name in ("CMakeCache.txt", "build.ninja", "CMakeFiles/rules.ninja"):
        path = build_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    (build_dir / "CMakeCache.txt").write_text(
        f"CMAKE_CACHEFILE_DIR:INTERNAL={build_dir}\nCMAKE_HOME_DIRECTORY:INTERNAL={build_helper._HELPER_SOURCE}\nCEF_ROOT:PATH={cef}\n"
    )
    for parts in macos_package.MACOS_NESTED_HELPER_EXECUTABLES:
        plist = Path(parts[2], "Contents/Info.plist")
        configured = app.parent / plist
        configured.parent.mkdir(parents=True)
        configured.write_bytes(plistlib.dumps({"CFBundleDisplayName": "New material"}))
        (app / "Contents/Frameworks" / plist).write_bytes(plistlib.dumps({"CFBundleDisplayName": "Old material"}))
    tools = build_inputs.MacOSToolchain(Path("tool"), Path("tool"), Path("tool"), "sdk", Path("cmake"), Path("ninja"))
    inputs = build_inputs.MacOSBuildInputs(
        tools,
        "a" * 64,
        "b" * 64,
        "c" * 64,
        (),
        "Debug",
        "a" * 40 + "+sha256:" + "b" * 64,
        "b" * 64,
        WEB_VERSION_TEXT,
        macos_package.expected_macos_runtime_identity(),
    )
    outputs = (
        app,
        broker,
        build_dir / "CMakeCache.txt",
        build_dir / "build.ninja",
        build_dir / "CMakeFiles/rules.ninja",
    )
    build_inputs.write_macos_build_record(build_dir / build_inputs.BUILD_RECORD_NAME, inputs, outputs)
    options = build_helper._build_options(
        build_helper._parse_args(
            ["--build-dir", str(build_dir), "--cef-root", str(cef), "--build-only", "--config", "Debug"]
        )
    )

    def build(**kwargs: object) -> int:
        assert kwargs["clean_first"] is False
        return 0

    monkeypatch.setattr(build_helper, "_build", build)
    monkeypatch.setattr(build_helper, "_configure", _unexpected_call)
    monkeypatch.setattr(build_helper, "assert_macos_build_inputs_unchanged", _ignore_call)
    assert build_helper._run_requested_cmake(options, "cmake", inputs) == 0
    for parts in macos_package.MACOS_NESTED_HELPER_EXECUTABLES:
        nested = app / Path(*parts[:3], "Contents/Info.plist")
        assert plistlib.loads(nested.read_bytes())["CFBundleDisplayName"] == "New material"
        assert app.joinpath(*parts).read_bytes() == b"runtime"
    updated = macos_package.load_macos_runtime_identity(macos_package.macos_runtime_identity_path(app))
    assert updated.built_at_utc == original.built_at_utc
    assert updated.built_from_commit == original.built_from_commit
    assert build_inputs.native_build_is_current(build_dir / build_inputs.BUILD_RECORD_NAME, inputs, outputs)


def test_direct_macos_build_excludes_only_its_own_package_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "blender_manifest.toml").write_text('version = "0.2.0"\n')
    output = tmp_path / "nexus_web/bundles/macos/arm64/bridge.dylib"
    receipt = output.with_suffix(".build-inputs.json")
    sibling = output.with_name("other-material")
    output.parent.mkdir(parents=True)
    output.write_bytes(b"old bridge")
    sibling.write_bytes(b"original sibling")
    modules = tmp_path / "share/cmake-test/Modules"
    modules.mkdir(parents=True)
    tool = tmp_path / "bin/tool"
    tool.parent.mkdir()
    tool.write_bytes(b"tool")
    tools = build_inputs.MacOSToolchain(tool, tool, tmp_path, "sdk", tool, tool)

    def freeze_source(root: Path, _platform: str, *, target: str) -> RuntimeInputs:
        assert target == "bridge"
        paths = tuple(p.relative_to(root).as_posix() for p in output.parent.iterdir())
        return RuntimeInputs((), input_files(root, "macos", "package", paths), ())

    def digest(_path: Path) -> str:
        return "external"

    def tool_output(*_args: str) -> str:
        return str(tool)

    def fresh_generated(_root: Path) -> macos_package.MacOSRuntimeIdentityExpectation:
        return macos_package.expected_macos_runtime_identity()

    monkeypatch.setattr(build_inputs, "assert_macos_generated_sources_current", fresh_generated)
    monkeypatch.setattr(build_inputs, "freeze_runtime_inputs", freeze_source)
    monkeypatch.setattr(build_inputs, "_tree_digest", digest)
    monkeypatch.setattr(build_inputs, "_tool_output", tool_output)
    produced = (output, receipt)
    before = build_inputs.freeze_macos_build_inputs(
        tmp_path, toolchain=tools, config="bridge", produced_outputs=produced
    )
    output.write_bytes(b"newly built bridge")
    receipt.write_text("new receipt")
    after = build_inputs.freeze_macos_build_inputs(
        tmp_path, toolchain=tools, config="bridge", produced_outputs=produced
    )
    assert before == after
    sibling.write_bytes(b"changed sibling")
    assert before != build_inputs.freeze_macos_build_inputs(
        tmp_path, toolchain=tools, config="bridge", produced_outputs=produced
    )


@pytest.mark.parametrize(
    "name",
    (
        "CXX",
        "CXXFLAGS",
        "SDKROOT",
        "CMAKE_TOOLCHAIN_FILE",
        "CPATH",
        "CMAKE_CXX_COMPILER_LAUNCHER",
        "CMAKE_OBJCXX_LINKER_LAUNCHER",
    ),
)
def test_macos_build_rejects_unrecorded_compiler_overrides(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, "unrecorded")
    with pytest.raises(ValueError, match="compiler overrides"):
        build_inputs.selected_macos_toolchain()


@pytest.mark.parametrize("field", ("CMAKE_CACHEFILE_DIR", "CMAKE_HOME_DIRECTORY", "CEF_ROOT"))
def test_macos_native_cache_rejects_other_source_sdk_or_build_locations(tmp_path: Path, field: str) -> None:
    expected = {
        "CMAKE_CACHEFILE_DIR": tmp_path,
        "CMAKE_HOME_DIRECTORY": tmp_path / "source",
        "CEF_ROOT": tmp_path / "sdk",
    }
    cache = tmp_path / "CMakeCache.txt"

    def write_cache(values: dict[str, Path]) -> None:
        cache.write_text("\n".join(f"{name}:PATH={path}" for name, path in values.items()), encoding="utf-8")

    write_cache(expected)
    assert build_inputs.cmake_build_paths_match(tmp_path, tmp_path / "source", tmp_path / "sdk")
    write_cache({**expected, field: tmp_path / "other-location"})
    assert not build_inputs.cmake_build_paths_match(tmp_path, tmp_path / "source", tmp_path / "sdk")


def test_selected_macos_toolchain_preserves_the_cxx_driver_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    compiler = tmp_path / "clang"
    compiler.write_bytes(b"compiler")
    cxx = tmp_path / "clang++"
    cxx.symlink_to(compiler)
    paths = {
        "clang": str(compiler),
        "clang++": str(cxx),
        "--show-sdk-path": str(tmp_path),
        "--show-sdk-version": "test-sdk",
    }

    def tool_output(*args: str) -> str:
        return paths[args[-1]]

    def which(_name: str) -> str:
        return str(compiler)

    monkeypatch.setattr(build_inputs, "_tool_output", tool_output)
    monkeypatch.setattr(build_inputs.shutil, "which", which)
    tools = build_inputs.selected_macos_toolchain()
    assert tools.cxx == cxx
    assert tools.cxx.name == "clang++"


def test_direct_runtime_copy_preserves_the_candidate_without_touching_services(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from nexus_web.runtime.availability.package import macos_build_proof

    source, output = tmp_path / "source.app", tmp_path / "output.app"
    source.mkdir()
    executable = source / "runtime"
    executable.write_bytes(b"sealed")
    executable.chmod(0o755)
    (source / "link").symlink_to("runtime")
    checked: list[Path] = []
    monkeypatch.setattr(macos_build_proof, "verify_macos_build_signature", checked.append)
    monkeypatch.setattr(build_helper.subprocess, "run", _unexpected_call)
    assert build_helper._install_direct_runtime_app(built_app=source, output_app=output) == 0
    assert checked and not checked[0].exists()
    assert (output / "runtime").read_bytes() == b"sealed"
    assert os.readlink(output / "link") == "runtime"
    assert (output / "runtime").stat().st_mode == executable.stat().st_mode
    assert build_helper._install_direct_runtime_app(built_app=source, output_app=output) == 2
    assert (output / "runtime").read_bytes() == b"sealed"


def test_direct_runtime_copy_does_not_publish_an_invalid_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from nexus_web.runtime.availability.package import macos_build_proof

    source, output = tmp_path / "source.app", tmp_path / "output.app"
    source.mkdir()
    (source / "runtime").write_bytes(b"invalid")

    def reject(_path: Path) -> None:
        raise ValueError("signature invalid")

    monkeypatch.setattr(macos_build_proof, "verify_macos_build_signature", reject)
    with pytest.raises(ValueError, match="signature"):
        build_helper._install_direct_runtime_app(built_app=source, output_app=output)
    assert not output.exists()
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize("fail", (False, True))
def test_public_install_never_rewrites_the_selected_bridge_manifest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fail: bool
) -> None:
    from nexus_web.build_scripts.macos import runtime_transaction

    bridge = tmp_path / "selected" / "libnexus_web_bridge_macos_arm64.dylib"
    bridge.parent.mkdir()
    bridge.write_bytes(b"bridge")
    original = bridge.parent / "bridge.json"
    original.write_bytes(b"original metadata")
    prepared: list[Path] = []

    def publish(**kwargs: object) -> Path:
        manifest = kwargs["staged_manifest"]
        assert isinstance(manifest, Path) and manifest.parent != bridge.parent
        assert manifest.is_file()
        prepared.append(manifest)
        if fail:
            raise OSError("injected failure")
        return tmp_path / "installed.app"

    monkeypatch.setattr(runtime_transaction, "publish_macos_runtime_transaction", publish)
    assert build_helper._install_public_runtime_app(
        built_app=tmp_path / "source.app", bridge=bridge, config="Release"
    ) == (3 if fail else 0)
    assert original.read_bytes() == b"original metadata"
    assert prepared and not prepared[0].exists()
