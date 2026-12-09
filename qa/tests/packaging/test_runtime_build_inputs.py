"""Exercise reuse through the production freezer and build-proof validator."""

from __future__ import annotations

import hashlib
import json
import os
import py_compile
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web.build_scripts._shared import runtime_inputs
from nexus_web.build_scripts.generators.release_version import write_release_version
from nexus_web.build_scripts.windows import build_identity, build_proof
from nexus_web.runtime.availability.package.file_operations import sha256_file
from nexus_web.runtime.availability.package.windows_build_proof import (
    WindowsBuildProof,
    WindowsBuildProofError,
    load_windows_build_proof,
)

_COMMON = "nexus_web/cef/helper_src/common/"
_BUILD = "nexus_web/build_scripts/"
_METADATA = "nexus_web/runtime/availability/package/metadata.py"
_EXTERNAL_SCRIPT = "nexus_web/runtime/preload_resources/local_app_interaction_defaults.js"
_BRIDGE_SOURCE = "nexus_web/runtime/preload_resources/bridge/webui_bridge_core.js.in"
_BRIDGE_RESOURCE = "nexus_web/runtime/preload_resources/webui_bridge.generated.js"
_PAGE_DATA = "nexus_web/cef/page_data.py"
_READMES = (
    _COMMON + "README.md",
    "nexus_web/cef/helper_src/windows/runtime/README.md",
    "nexus_web/native/src/common/README.md",
)
_REPO_ROOT = Path(__file__).resolve().parents[3]


def test_public_file_lists_invalidate_only_their_platform_checks(tmp_path: Path) -> None:
    maintenance = tmp_path / "发布维护"
    maintenance.mkdir()
    for platform in ("macos", "windows"):
        (maintenance / f"public-files-{platform}.txt").write_text("runtime/data\n")
    before = runtime_inputs.freeze_runtime_inputs(tmp_path, "windows").digests()
    mac = runtime_inputs.freeze_runtime_inputs(tmp_path, "macos").digests()
    (maintenance / "public-files-windows.txt").write_text("runtime/data\nruntime/notice\n")
    after = runtime_inputs.freeze_runtime_inputs(tmp_path, "windows").digests()
    assert before["verification"] != after["verification"]
    assert after == before | {"verification": after["verification"]}
    assert mac == runtime_inputs.freeze_runtime_inputs(tmp_path, "macos").digests()


def test_godwinmix_notices_are_in_the_platform_package_inputs() -> None:
    from qa.tests.packaging.test_windows_runtime_package import _GODWINMIX_LICENSE_DIR, _REPOSITORY_LEGAL_FILES

    windows = {path for path, _ in _REPOSITORY_LEGAL_FILES if path.startswith(_GODWINMIX_LICENSE_DIR + "/")}
    macos = {
        f"{_GODWINMIX_LICENSE_DIR}/{name}"
        for name in ("NEXUS_UI_WEB_NOTICE.txt", "GODWINMIX_CEF_NOTICE_en.md", "GODWINMIX_CEF_NOTICE_zh.md")
    }
    expected_by_platform: dict[runtime_inputs.RuntimePlatform, set[str]] = {"macos": macos, "windows": windows}
    for platform, expected in expected_by_platform.items():
        records = runtime_inputs.freeze_runtime_inputs(_REPO_ROOT, platform)
        assert {path for path, _ in records.package if "/cef/packaging/" in path} == expected
        legacy = {"nexus_web/cef/packaging/licenses/NEXUS_UI_WEB_NOTICE.txt"}
        if platform == "windows":
            from qa.tests.packaging.test_windows_runtime_package import _LEGACY_LEGAL_FILES

            legacy.update(path for path, _ in _LEGACY_LEGAL_FILES if "/cef/packaging/" in path)
        assert {path for path, _ in records.verification if "/cef/packaging/" in path} == legacy


def test_verification_digest_survives_checkout_line_ending_preferences(tmp_path: Path) -> None:
    from qa.tests.packaging.test_provider_build import _git

    paths = tuple(
        name
        for name, _digest in runtime_inputs.freeze_runtime_inputs(_REPO_ROOT, "windows").verification
        if name.startswith("qa/fixtures/")
    )
    assert paths
    source = tmp_path / "source"
    source.mkdir()
    for name in (".gitattributes", *paths):
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((_REPO_ROOT / name).read_bytes())
    _git(source, "init", "-q")
    _git(source, "-c", "core.autocrlf=input", "-c", "core.safecrlf=false", "add", "--", ".gitattributes", *paths)
    digests: list[str] = []
    for setting in ("false", "true"):
        checkout = tmp_path / setting
        checkout.mkdir()
        _git(source, "-c", f"core.autocrlf={setting}", "checkout-index", "--all", f"--prefix={checkout.as_posix()}/")
        inputs = runtime_inputs.freeze_runtime_inputs(checkout, "windows")
        digests.append(runtime_inputs.input_digest(inputs.verification))
    assert digests[0] == digests[1]


def _write_native_generated_outputs(root: Path) -> None:
    script = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from nexus_web.build_scripts.generators import helper_protocols, native_contracts
for path, content in helper_protocols.generated_helper_protocol_outputs().items():
    if path.suffix == '.h':
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode('utf-8'))
native_contracts.write_native_contract_headers()
"""
    with tempfile.TemporaryDirectory(prefix="nexus-input-test-pycache-") as pycache:
        subprocess.run(
            (sys.executable, "-I", "-B", "-X", f"pycache_prefix={pycache}", "-c", script, str(root)),
            check=True,
            capture_output=True,
            timeout=30,
        )


def _create_source_tree(tmp_path: Path) -> Path:
    from qa.tests.packaging.test_windows_runtime_package import _REPOSITORY_LEGAL_FILES

    files = {
        "blender_manifest.toml": 'version = "0.2.0"',
        _COMMON + "runtime/example.cc": "native source",
        "nexus_web/cef/helper_src/windows/runtime/CMakeLists.txt": "add_compile_options(/O2)",
        "nexus_web/cef/helper_src/macos/CMakeLists.txt": "add_compile_options(-O2)",
        _BUILD + "generators/embedded_sources.py": "generator implementation",
        _BUILD + "windows/helper_smoke.py": "checks",
        "nexus_web/runtime/availability/package/windows.py": "package validation",
        "nexus_web/runtime_downloader/prepared_package.py": "extracted package validation",
        "nexus_web/runtime/preload_resources/interaction/native_select.js.in": "interaction source",
        "nexus_web/runtime/preload_resources/webui_interaction.generated.js": "assembled interaction",
        _METADATA: 'CURRENT_WEB_PROTOCOL = 19\nRUNTIME_RELEASE_VERSION = "0.2.1"\nMACOS_RUNTIME_RELEASE_VERSION = "0.2.2"\n',
        "nexus_web/runtime/webui/protocol_base.py": "WEBUI_PROTOCOL_VERSION = 1\n",
        "nexus_web/identity/preload_resources.json": "external resource metadata",
        _EXTERNAL_SCRIPT: "external behavior",
        "nexus_web/runtime/preload_resources/local_page_mime.txt": "local-page MIME data",
        _BRIDGE_SOURCE: "bridge source fragment",
        _BRIDGE_RESOURCE: "assembled bridge installer",
        "nexus_web/runtime/preload.py": "framework behavior",
        "nexus_web/cef/packaging/licenses/NEXUS_UI_WEB_NOTICE.txt": "notice",
        "nexus_web/__init__.py": "",
        **dict.fromkeys(_READMES, "source documentation"),
    }
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    copied = (
        _BUILD + "_shared/repo.py",
        _BUILD + "generators/helper_protocols.py",
        _BUILD + "generators/native_contracts.py",
        _BUILD + "generators/release_version.py",
        _PAGE_DATA,
        "nexus_web/runtime/web_limits.py",
        "nexus_web/native/abi.py",
        "nexus_web/native/bridge_contract.py",
        "nexus_web/native/symbols/contract.py",
        "nexus_web/contracts/json.py",
        "nexus_web/contracts/native_surface.py",
        "nexus_web/identity/cross_copy.py",
        *(source for source, _filename in _REPOSITORY_LEGAL_FILES),
    )
    for name in copied:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((_REPO_ROOT / name).read_bytes())
    page_data = tmp_path / _PAGE_DATA
    page_data.write_text(page_data.read_text().replace("PAGE_DATA_MAX_ITEMS = 16", "PAGE_DATA_MAX_ITEMS = 17"))
    write_release_version(repo_root=tmp_path)
    _write_native_generated_outputs(tmp_path)
    return tmp_path


@pytest.fixture
def source_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _create_source_tree(tmp_path)

    def inventory(root: Path) -> tuple[str, ...]:
        return tuple(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())

    monkeypatch.setattr(runtime_inputs, "repository_paths", inventory)
    monkeypatch.setattr(build_identity, "repository_paths", inventory)
    monkeypatch.setattr(build_proof, "repository_paths", inventory)

    def revision(_root: Path, *_args: str) -> str:
        return "a" * 40

    monkeypatch.setattr(build_identity, "_git_output", revision)
    return tmp_path


def _write_build_proof(
    source_tree: Path, *, native_inputs_sha256: str | None = None
) -> tuple[build_identity.WindowsSourceIdentity, WindowsBuildProof, Path]:
    original = build_identity.freeze_windows_source_identity(source_tree)
    if native_inputs_sha256 is not None:
        original = replace(original, native_inputs_sha256=native_inputs_sha256)
    external = (build_identity.WindowsExternalInputIdentity("cef", source_tree, "test", "b" * 64, ()),)
    source_manifest, external_manifest = source_tree / "source.json", source_tree / "external.json"
    build_identity.write_windows_source_identity(source_manifest, original)
    build_identity.write_windows_external_input_identities(external_manifest, external)
    helper, proof_path = source_tree / "helper.exe", source_tree / "proof.json"
    helper.write_bytes(b"fixed native artifact")
    (helper.parent / "NexusWebUIRuntime.dll").write_bytes(b"fixed native library")
    proof = build_proof.create_windows_build_proof(
        helper_path=helper,
        source_identity_path=source_manifest,
        external_inputs_path=external_manifest,
        config="Release",
        output_path=proof_path,
        built_at_utc="2026-10-10T00:00:00Z",
    )
    return original, proof, proof_path


@pytest.mark.parametrize(
    ("changed", "role"),
    (
        (_EXTERNAL_SCRIPT, "framework"),
        ("nexus_web/runtime/preload_resources/local_page_mime.txt", "framework"),
        (_BRIDGE_SOURCE, "framework"),
        (_BRIDGE_RESOURCE, "framework"),
        ("nexus_web/runtime/webui/protocol_base.py", "framework"),
        ("nexus_web/identity/preload_resources.json", "framework"),
        ("nexus_web/runtime/preload.py", "framework"),
        ("blender_manifest.toml", "framework"),
        (_COMMON + "runtime/example.cc", "native"),
        ("nexus_web/cef/helper_src/windows/runtime/CMakeLists.txt", "native"),
        ("nexus_web/cef/helper_src/macos/CMakeLists.txt", "other_platform"),
        (_BUILD + "generators/embedded_sources.py", "verification"),
        (_BUILD + "generators/release_version.py", "verification"),
        ("nexus_web/runtime/preload_resources/interaction/native_select.js.in", "framework"),
        ("nexus_web/runtime/preload_resources/webui_interaction.generated.js", "framework"),
        (_METADATA, "native"),
        ("nexus_web/cef/packaging/licenses/godwinmix/GODWINMIX_CEF_NOTICE_en.md", "package"),
        ("nexus_web/cef/packaging/licenses/NEXUS_UI_WEB_NOTICE.txt", "verification"),
        (_BUILD + "windows/helper_smoke.py", "verification"),
        ("nexus_web/runtime/availability/package/windows.py", "verification"),
        ("nexus_web/runtime_downloader/prepared_package.py", "verification"),
        *((path, "framework") for path in _READMES),
        (_PAGE_DATA, "framework"),
    ),
)
def test_proof_reuse_uses_native_content_not_framework_provenance(
    source_tree: Path, monkeypatch: pytest.MonkeyPatch, changed: str, role: str
) -> None:
    original = build_identity.freeze_windows_source_identity(source_tree)
    grouped = runtime_inputs.freeze_runtime_inputs(source_tree, "windows").digests()
    external = (build_identity.WindowsExternalInputIdentity("cef", source_tree, "test", "b" * 64, ()),)
    source_manifest, external_manifest = source_tree / "source.json", source_tree / "external.json"
    build_identity.write_windows_source_identity(source_manifest, original)
    build_identity.write_windows_external_input_identities(external_manifest, external)
    helper, proof_path = source_tree / "helper.exe", source_tree / "proof.json"
    helper.write_bytes(b"fixed native artifact")
    (helper.parent / "NexusWebUIRuntime.dll").write_bytes(b"fixed native library")
    proof = build_proof.create_windows_build_proof(
        helper_path=helper,
        source_identity_path=source_manifest,
        external_inputs_path=external_manifest,
        config="Release",
        output_path=proof_path,
        built_at_utc="2026-10-10T00:00:00Z",
    )
    original_proof = proof_path.read_bytes()
    if changed == "blender_manifest.toml":
        (source_tree / changed).write_text('version = "0.3.0"', encoding="utf-8")
        write_release_version(repo_root=source_tree)

        def new_revision(_root: Path, *_args: str) -> str:
            return "f" * 40

        monkeypatch.setattr(build_identity, "_git_output", new_revision)
    else:
        content = (source_tree / changed).read_text(encoding="utf-8")
        (source_tree / changed).write_text(
            content.replace("19", "20")
            if changed == _METADATA
            else content.replace("WEBUI_PROTOCOL_VERSION = 1", "WEBUI_PROTOCOL_VERSION = 2")
            if changed.endswith("/protocol_base.py")
            else content.replace("len(raw) > 128", "len(raw) > 129")
            if changed == _PAGE_DATA
            else content + "\nchanged",
            encoding="utf-8",
        )
        if changed == _METADATA:
            _write_native_generated_outputs(source_tree)
    current = build_identity.freeze_windows_source_identity(source_tree)
    if role == "native":
        with pytest.raises(WindowsBuildProofError, match="native source inputs changed"):
            build_proof.validate_windows_build_proof_source(proof, repo_root=source_tree)
        with pytest.raises(WindowsBuildProofError, match="native source inputs changed"):
            build_proof.validate_windows_build_proof_inputs(proof, source_identity=current, external_inputs=external)
    else:
        build_proof.validate_windows_build_proof_source(proof, repo_root=source_tree)
        build_proof.validate_windows_build_proof_inputs(proof, source_identity=current, external_inputs=external)
        current_groups = runtime_inputs.freeze_runtime_inputs(source_tree, "windows").digests()
        if role in ("package", "verification"):
            assert current_groups[role] != grouped[role]
            other = "verification" if role == "package" else "package"
            assert current_groups[other] == grouped[other]
        else:
            assert current_groups == grouped
        assert current.native_inputs_sha256 == original.native_inputs_sha256
        assert current.content_sha256 != original.content_sha256
    assert proof_path.read_bytes() == original_proof
    assert load_windows_build_proof(proof_path, helper_path=helper) == proof
    assert proof.framework_version == "0.2.0"
    with pytest.raises(WindowsBuildProofError, match="external inputs changed"):
        build_proof.validate_windows_build_proof_inputs(
            proof,
            source_identity=original,
            external_inputs=(replace(external[0], content_sha256="c" * 64),),
        )
    payload = json.loads(original_proof)
    payload["schema_version"] = 1
    proof_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(WindowsBuildProofError, match="schema_version"):
        load_windows_build_proof(proof_path)


def test_target_native_projection_is_checked_before_reusing_original_proof(source_tree: Path) -> None:
    original, proof, proof_path = _write_build_proof(source_tree)
    original_proof = proof_path.read_bytes()
    original_helper = (source_tree / "helper.exe").read_bytes()
    build_proof.validate_windows_build_proof_source(proof, repo_root=source_tree)
    limits_header = source_tree / (_COMMON + "contract/webui_limits.h")
    assert b"kPageDataMaxItems = 17" in limits_header.read_bytes()
    before = limits_header.read_bytes()
    page_data = source_tree / _PAGE_DATA
    page_data.write_text(page_data.read_text().replace("64 * 1024", "65 * 1024"))
    with pytest.raises(WindowsBuildProofError, match="native generated outputs are stale"):
        build_proof.validate_windows_build_proof_source(proof, repo_root=source_tree)
    assert limits_header.read_bytes() == before
    _write_native_generated_outputs(source_tree)
    assert limits_header.read_bytes() != before
    assert b"kPageDataMaxBytes = 66560" in limits_header.read_bytes()
    assert b"kPageDataMaxCommandBytes = 67584" in limits_header.read_bytes()
    current = build_identity.freeze_windows_source_identity(source_tree)
    assert current.native_inputs_sha256 != original.native_inputs_sha256
    with pytest.raises(WindowsBuildProofError, match="native source inputs changed"):
        build_proof.validate_windows_build_proof_source(proof, repo_root=source_tree)
    assert proof_path.read_bytes() == original_proof
    assert (source_tree / "helper.exe").read_bytes() == original_helper
    assert load_windows_build_proof(proof_path, helper_path=source_tree / "helper.exe") == proof


def test_native_projection_check_ignores_old_bytecode_with_same_size_and_mtime(source_tree: Path) -> None:
    _original, proof, _proof_path = _write_build_proof(source_tree)
    page_data = source_tree / _PAGE_DATA
    bytecode_name = py_compile.compile(
        str(page_data), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP
    )
    assert bytecode_name is not None
    bytecode = Path(bytecode_name)
    original_bytecode = bytecode.read_bytes()
    previous = page_data.stat()
    page_data.write_text(page_data.read_text().replace("PAGE_DATA_MAX_ITEMS = 17", "PAGE_DATA_MAX_ITEMS = 18"))
    os.utime(page_data, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    assert page_data.stat().st_size == previous.st_size
    assert page_data.stat().st_mtime_ns == previous.st_mtime_ns
    with pytest.raises(WindowsBuildProofError, match="native generated outputs are stale"):
        build_proof.validate_windows_build_proof_source(proof, repo_root=source_tree)
    assert bytecode.read_bytes() == original_bytecode


def test_old_native_selection_proof_requires_a_real_rebuild(source_tree: Path) -> None:
    current = runtime_inputs.freeze_runtime_inputs(source_tree, "windows")
    old_files = tuple(sorted((*current.native, *((path, sha256_file(source_tree / path)) for path in _READMES))))
    old_digest = runtime_inputs.input_digest(old_files)
    assert old_digest != runtime_inputs.input_digest(current.native)
    _original, proof, proof_path = _write_build_proof(source_tree, native_inputs_sha256=old_digest)
    original_proof = proof_path.read_bytes()
    with pytest.raises(WindowsBuildProofError, match="native source inputs changed"):
        build_proof.validate_windows_build_proof_source(proof, repo_root=source_tree)
    assert proof_path.read_bytes() == original_proof
    assert load_windows_build_proof(proof_path, helper_path=source_tree / "helper.exe") == proof


@pytest.mark.usefixtures("runtime_source_archives", "windows_component_manifest")
@pytest.mark.parametrize("boundary", ("package", "zip"))
def test_windows_packaging_boundaries_reject_stale_target_native_outputs(
    source_tree: Path, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    from nexus_web.build_scripts.windows import package_runtime, runtime_zip
    from qa.tests.packaging import test_windows_runtime_package as fixtures

    monkeypatch.setattr(fixtures, "REPO_ROOT", source_tree)
    monkeypatch.setattr(package_runtime, "_REPO_ROOT", source_tree)
    monkeypatch.setattr(runtime_zip, "REPO_ROOT", source_tree)
    monkeypatch.setattr(package_runtime, "validate_windows_runtime_components", fixtures._skip_component_validation)
    archive = source_tree / "original.zip"
    helper_dir = source_tree / "runtime"
    cef_root = source_tree / "external_cef"
    if boundary == "zip":
        fixtures._write_runtime_zip(archive)
        runtime_zip.validate_windows_runtime_zip(archive)
        original = archive.read_bytes()
    else:
        fixtures._write_required_windows_runtime_files(helper_dir)
        cef_root.mkdir()
        (cef_root / "LICENSE.txt").write_text("CEF license")
        (cef_root / "CREDITS.html").write_text("CEF credits")
        original = (helper_dir / fixtures.WINDOWS_BUILD_PROOF_FILENAME).read_bytes()
    page_data = source_tree / _PAGE_DATA
    page_data.write_text(page_data.read_text().replace("PAGE_DATA_MAX_ITEMS = 17", "PAGE_DATA_MAX_ITEMS = 18"))
    with pytest.raises(package_runtime.WindowsRuntimePackagingError, match="native generated outputs are stale"):
        if boundary == "zip":
            runtime_zip.validate_windows_runtime_zip(archive)
        else:
            package_runtime.sync_windows_runtime_metadata(
                helper_dir=helper_dir, cef_root=cef_root, check_dependencies=False
            )
    saved = archive if boundary == "zip" else helper_dir / fixtures.WINDOWS_BUILD_PROOF_FILENAME
    assert saved.read_bytes() == original


def test_windows_release_projection_preserves_existing_record_representation(source_tree: Path) -> None:
    frozen = runtime_inputs.freeze_runtime_inputs(source_tree, "windows")
    original = b'{"RUNTIME_RELEASE_VERSION": "0.2.1"}'
    assert dict(frozen.package)[_METADATA] == hashlib.sha256(original).hexdigest()


@pytest.mark.parametrize("platform, version", (("windows", "0.2.1"), ("macos", "0.2.2")))
def test_package_version_and_framework_code_do_not_change_compiled_protocol(
    source_tree: Path, platform: runtime_inputs.RuntimePlatform, version: str
) -> None:
    other: runtime_inputs.RuntimePlatform = "macos" if platform == "windows" else "windows"
    before = runtime_inputs.freeze_runtime_inputs(source_tree, platform).digests()
    before_other = runtime_inputs.freeze_runtime_inputs(source_tree, other).digests()
    path = source_tree / _METADATA
    path.write_text(path.read_text().replace(f'"{version}"', '"0.2.3"') + "\ndef framework_only(): pass\n")
    after = runtime_inputs.freeze_runtime_inputs(source_tree, platform).digests()
    after_other = runtime_inputs.freeze_runtime_inputs(source_tree, other).digests()
    assert before["native"] == after["native"]
    assert before["package"] != after["package"]
    assert before_other["native"] == after_other["native"]
    assert before_other["package"] == after_other["package"]
    path.write_text(path.read_text().replace("CURRENT_WEB_PROTOCOL = 19", "CURRENT_WEB_PROTOCOL = dependency()"))
    with pytest.raises(ValueError):
        runtime_inputs.freeze_runtime_inputs(source_tree, platform)


@pytest.mark.parametrize(
    "name,role", (("build_inputs.py", "native"), ("signing.py", "package"), ("runtime_candidate.py", "package"))
)
def test_macos_build_condition_inputs_do_not_change_windows_artifacts(source_tree: Path, name: str, role: str) -> None:
    before_mac = runtime_inputs.freeze_runtime_inputs(source_tree, "macos").digests()
    before_windows = runtime_inputs.freeze_runtime_inputs(source_tree, "windows").digests()
    path = source_tree / _BUILD / "macos" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("macos-specific build behavior\n", encoding="utf-8")
    after_mac = runtime_inputs.freeze_runtime_inputs(source_tree, "macos").digests()
    after_windows = runtime_inputs.freeze_runtime_inputs(source_tree, "windows").digests()
    assert before_mac[role] != after_mac[role]
    assert before_windows["native"] == after_windows["native"]
    assert before_windows["package"] == after_windows["package"]


def test_macos_readme_changes_provenance_without_requiring_native_rebuild(source_tree: Path) -> None:
    path = source_tree / "nexus_web/cef/helper_src/macos/README.md"
    path.write_text("build instructions", encoding="utf-8")
    before = runtime_inputs.freeze_runtime_inputs(source_tree, "macos")
    original = build_identity.freeze_windows_source_identity(source_tree)
    path.write_text("updated build instructions", encoding="utf-8")
    assert runtime_inputs.freeze_runtime_inputs(source_tree, "macos").native == before.native
    changed = build_identity.freeze_windows_source_identity(source_tree)
    assert changed.content_sha256 != original.content_sha256
    assert "nexus_web/cef/helper_src/macos/README.md" in dict(changed.files)


@pytest.mark.parametrize("platform", ["windows", "macos"])
@pytest.mark.parametrize(
    "name,native",
    [
        ("WEBUI_DRAG_RECT_MAX_COUNT", False),
        ("WEBUI_HIT_SHAPE_MAX_COUNT", False),
        ("WEBUI_PATH_POINT_MAX_COUNT", False),
        ("WEBUI_MIME_MAX_LENGTH", True),
        ("WEBUI_MESSAGE_KEY_BYTES", True),
        ("WEBUI_NATIVE_SELECT_MAX_OPTIONS", True),
    ],
)
def test_only_native_consumed_limits_change_native_inputs(
    source_tree: Path, platform: str, name: str, native: bool
) -> None:
    from typing import cast

    path = source_tree / "nexus_web/runtime/web_limits.py"
    names = (
        "WEBUI_DRAG_RECT_MAX_COUNT",
        "WEBUI_HIT_SHAPE_MAX_COUNT",
        "WEBUI_PATH_POINT_MAX_COUNT",
        "WEBUI_MIME_MAX_LENGTH",
        "WEBUI_MESSAGE_KEY_BYTES",
        "WEBUI_NATIVE_SELECT_MAX_OPTIONS",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{value} = 64\n" for value in names), encoding="utf-8")
    _write_native_generated_outputs(source_tree)
    selected = cast(runtime_inputs.RuntimePlatform, platform)
    before = runtime_inputs.freeze_runtime_inputs(source_tree, selected)
    path.write_text(path.read_text().replace(f"{name} = 64", f"{name} = 65"), encoding="utf-8")
    _write_native_generated_outputs(source_tree)
    after = runtime_inputs.freeze_runtime_inputs(source_tree, selected)
    assert (before.native != after.native) == native
    assert before.package == after.package
    assert before.verification == after.verification


@pytest.mark.parametrize("variable", ("CL", "_CL_", "CXX", "CXXFLAGS", "CMAKE_TOOLCHAIN_FILE"))
def test_native_proof_cannot_ignore_environment_compiler_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(variable, "unrecorded compiler option")
    roots = build_identity.WindowsExternalInputRoots("Release", tmp_path, tmp_path, tmp_path)
    with pytest.raises(build_identity.PublicRuntimeInstallError, match="compiler overrides"):
        build_identity.freeze_windows_external_inputs(roots)


def test_resolver_native_inputs_work_without_git(tmp_path: Path) -> None:
    base = "nexus_web/native/symbols/blender_pdb_resolver/zig/"
    for relative in ("src/main.zig", "src/tests.zig", "vendor/zydis/Zydis.c", "vendor/zydis/LICENSE.zydis"):
        path = tmp_path / base / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(relative, encoding="utf-8")
    assert {path for path, _digest in runtime_inputs.resolver_input_files(tmp_path)} == {
        base + "src/main.zig",
        base + "vendor/zydis/Zydis.c",
    }


def test_source_archive_uses_same_native_inputs_but_broken_git_is_not_an_archive(tmp_path: Path) -> None:
    native = _COMMON + "runtime/example.cc"
    for name in (native, _EXTERNAL_SCRIPT, "unrelated.txt"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    selected = runtime_inputs.freeze_runtime_inputs(tmp_path, "windows").native
    assert selected == runtime_inputs.input_files(tmp_path, "windows", "native", (native, _EXTERNAL_SCRIPT))
    (tmp_path / ".git").write_text("gitdir: missing-metadata", encoding="utf-8")
    with pytest.raises(ValueError, match="readable source repository"):
        runtime_inputs.freeze_runtime_inputs(tmp_path, "windows")


@pytest.mark.parametrize("platform", ["macos", "windows"])
@pytest.mark.parametrize(
    "changed, bridge, runtime, package",
    [
        ("nexus_web/native/src/common/nexus_web_page_fault.c", True, False, False),
        ("nexus_web/native/include/nexus_web_page_fault.h", True, True, False),
        ("nexus_web/native/include/nexus_web_bridge.h", True, False, False),
        ("nexus_web/build_scripts/generators/native_contracts.py", False, False, False),
        ("nexus_web/cef/helper_src/common/runtime/example.cc", False, True, False),
        ("nexus_web/cef/packaging/licenses/godwinmix/GODWINMIX_CEF_NOTICE_en.md", False, False, True),
        ("nexus_web/native/src/common/new_dependency.h", True, True, False),
    ],
)
def test_target_inputs_preserve_reader_only_build_boundary(
    source_tree: Path,
    platform: runtime_inputs.RuntimePlatform,
    changed: str,
    bridge: bool,
    runtime: bool,
    package: bool,
) -> None:
    first_bridge = runtime_inputs.freeze_runtime_inputs(source_tree, platform, target="bridge")
    first_runtime = runtime_inputs.freeze_runtime_inputs(source_tree, platform)
    path = source_tree / changed
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((path.read_bytes() if path.exists() else b"") + b"\n/* changed */\n")
    second_bridge = runtime_inputs.freeze_runtime_inputs(source_tree, platform, target="bridge")
    second_runtime = runtime_inputs.freeze_runtime_inputs(source_tree, platform)
    assert (first_bridge.native != second_bridge.native) == bridge
    assert (first_runtime.native != second_runtime.native) == runtime
    assert (first_runtime.package != second_runtime.package) == package


def test_current_bridge_artifacts_are_not_runtime_package_materials(source_tree: Path) -> None:
    before = runtime_inputs.freeze_runtime_inputs(source_tree, "macos")
    bundle = source_tree / "nexus_web/bundles/macos/arm64"
    bundle.mkdir(parents=True)
    for name in ("library.dylib", "bridge.json", "bridge.build-proof.json"):
        (bundle / name).write_text("new independent bridge delivery")
    after = runtime_inputs.freeze_runtime_inputs(source_tree, "macos")
    assert before.native == after.native
    assert before.package == after.package
    assert runtime_inputs.freeze_runtime_inputs(source_tree, "macos", target="bridge").native != before.native


@pytest.mark.parametrize("platform", ["macos", "windows"])
@pytest.mark.parametrize(
    "changed",
    [
        "nexus_web/build_scripts/macos/package_text.py",
        "nexus_web/build_scripts/macos/templates/runtime_installer.command",
        "nexus_web/build_scripts/macos/templates/runtime_installer.py.in",
        "nexus_web/build_scripts/windows/package_text.py",
        "nexus_web/build_scripts/windows/templates/runtime_installer.bat",
        "nexus_web/build_scripts/windows/templates/runtime_installer.ps1",
        "nexus_web/build_scripts/windows/templates/release_guard.ps1",
        "nexus_web/build_scripts/_shared/template_source.py",
    ],
)
def test_standalone_installer_assets_are_not_runtime_package_materials(
    source_tree: Path, platform: runtime_inputs.RuntimePlatform, changed: str
) -> None:
    before = runtime_inputs.freeze_runtime_inputs(source_tree, platform)
    path = source_tree / changed
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("updated standalone installer asset\n", encoding="utf-8")
    after = runtime_inputs.freeze_runtime_inputs(source_tree, platform)
    assert before.native == after.native
    assert before.package == after.package
    expected_verification_changed = (
        platform == "windows" and changed == "nexus_web/build_scripts/_shared/template_source.py"
    )
    assert (before.verification != after.verification) == expected_verification_changed
