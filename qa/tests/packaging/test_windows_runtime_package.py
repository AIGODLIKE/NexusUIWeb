from __future__ import annotations

import hashlib
import json
import tempfile
import zipfile
from pathlib import Path

import pytest

from nexus_web.build_scripts._shared.repo import REPO_ROOT
from nexus_web.build_scripts._shared.runtime_inputs import input_digest, input_files, repository_paths
from nexus_web.build_scripts._shared.runtime_licenses import (
    PROJECT_APACHE_FILENAME,
    PROJECT_GPL_FILENAME,
    PROJECT_NOTICE_FILENAME,
)
from nexus_web.build_scripts.windows import package_runtime
from nexus_web.build_scripts.windows.package_runtime import (
    WindowsRuntimePackagingError,
    _copy_helper_tree,
    main,
    sync_windows_runtime_metadata,
    validate_windows_runtime_zip,
)
from nexus_web.identity.runtime import WEB_VERSION_TEXT, WINDOWS_RUNTIME_DIR_NAME
from nexus_web.runtime.availability.package.file_operations import sha256_file
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL, write_runtime_release
from nexus_web.runtime.availability.package.windows import (
    WINDOWS_HELPER_EXE_NAME,
    WINDOWS_RUNTIME_ARCH,
    WINDOWS_RUNTIME_COMPONENTS_FILE,
    WINDOWS_RUNTIME_DXC_LICENSE_FILE,
    WINDOWS_RUNTIME_DXC_NOTICES_FILE,
    WINDOWS_RUNTIME_HASH_CHECK_ENTRIES,
    WINDOWS_RUNTIME_IDENTITY_FILENAME,
    WINDOWS_RUNTIME_KIND,
    WINDOWS_RUNTIME_NOTICE_FILE,
    WINDOWS_RUNTIME_PLATFORM,
    WINDOWS_RUNTIME_REQUIRED_ENTRIES,
    WindowsRuntimeIdentityError,
    WindowsRuntimeIdentityExpectation,
    create_windows_runtime_identity_payload,
    expected_windows_runtime_identity,
    load_windows_runtime_identity,
    parse_windows_runtime_identity_payload,
    validate_windows_runtime_package,
    validate_windows_runtime_package_deep,
)
from nexus_web.runtime.availability.package.windows_build_proof import (
    WINDOWS_BUILD_PROOF_FILENAME,
    windows_build_id,
)

pytestmark = pytest.mark.usefixtures("runtime_source_archives", "windows_component_manifest")

_IDENTITY_FIXTURE_RELEASE_VERSION = "9.9.9"
_LEGACY_LEGAL_FILES = (
    ("nexus_web/LICENSE", PROJECT_APACHE_FILENAME),
    ("nexus_web/cef/packaging/licenses/WINDOWS_PROJECT_NOTICE.txt", PROJECT_NOTICE_FILENAME),
    ("nexus_web/cef/packaging/licenses/WINDOWS_THIRD_PARTY_NOTICES.txt", WINDOWS_RUNTIME_NOTICE_FILE),
    ("nexus_web/cef/packaging/licenses/DIRECTX_SHADER_COMPILER_LICENSE.txt", WINDOWS_RUNTIME_DXC_LICENSE_FILE),
    (
        "nexus_web/cef/packaging/licenses/DIRECTX_SHADER_COMPILER_THIRD_PARTY_NOTICES.txt",
        WINDOWS_RUNTIME_DXC_NOTICES_FILE,
    ),
    ("nexus_web/cef/packaging/windows/runtime_components.json", WINDOWS_RUNTIME_COMPONENTS_FILE),
)
_GODWINMIX_LICENSE_DIR = "nexus_web/cef/packaging/licenses/godwinmix"
_REPOSITORY_LEGAL_FILES = (
    ("nexus_web/LICENSE", PROJECT_APACHE_FILENAME),
    (f"{_GODWINMIX_LICENSE_DIR}/WINDOWS_PROJECT_NOTICE.txt", PROJECT_NOTICE_FILENAME),
    *(
        (f"{_GODWINMIX_LICENSE_DIR}/{name}", name)
        for name in (
            WINDOWS_RUNTIME_NOTICE_FILE,
            WINDOWS_RUNTIME_DXC_LICENSE_FILE,
            WINDOWS_RUNTIME_DXC_NOTICES_FILE,
            WINDOWS_RUNTIME_COMPONENTS_FILE,
            "GODWINMIX_CEF_NOTICE_zh.md",
            "GODWINMIX_CEF_NOTICE_en.md",
        )
    ),
)


def _write_repository_legal_files(license_dir: Path, *, godwinmix: bool = True) -> None:
    license_dir.mkdir(parents=True, exist_ok=True)
    from nexus_web.build_scripts._shared import runtime_licenses

    for archive in runtime_licenses.third_party_archives(REPO_ROOT / "CEF/upstream", "windows", godwinmix=godwinmix):
        (license_dir / archive.name).write_bytes(archive.read_bytes())
    for source, filename in _REPOSITORY_LEGAL_FILES if godwinmix else _LEGACY_LEGAL_FILES:
        (license_dir / filename).write_bytes((REPO_ROOT / source).read_bytes())


def _skip_component_validation(*, cef_root: Path, package_root: Path, license_dir: Path) -> None:
    del cef_root, package_root, license_dir


def _write_required_windows_runtime_files(package_root: Path) -> None:
    for relative_path in WINDOWS_RUNTIME_REQUIRED_ENTRIES:
        path = package_root / relative_path
        if relative_path == "locales":
            path.mkdir(parents=True, exist_ok=True)
            (path / "en-US.pak").write_bytes(b"locale")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(relative_path.encode("utf-8"))
    _write_build_proof(package_root)


def _write_build_proof(
    package_root: Path,
    *,
    source_identity: str = "abc123+sha256:" + "a" * 64,
    built_at_utc: str = "2026-06-16T00:00:00Z",
    framework_version: str = "0.2.0",
) -> Path:
    helper_sha256 = sha256_file(package_root / WINDOWS_HELPER_EXE_NAME)
    helper_library_sha256 = sha256_file(package_root / "NexusWebUIRuntime.dll")
    external_inputs_sha256 = "b" * 64
    native_inputs_sha256 = input_digest(input_files(REPO_ROOT, "windows", "native", repository_paths(REPO_ROOT)))
    payload = {
        "arch": "x64",
        "build_id": windows_build_id(
            source_identity=source_identity,
            source_manifest_sha256="d" * 64,
            native_inputs_sha256=native_inputs_sha256,
            framework_version=framework_version,
            external_inputs_sha256=external_inputs_sha256,
            helper_sha256=helper_sha256,
            helper_library_sha256=helper_library_sha256,
            config="Release",
            built_at_utc=built_at_utc,
        ),
        "built_at_utc": built_at_utc,
        "cef_input_identity": expected_windows_runtime_identity().cef_version + "+sha256:" + "c" * 64,
        "config": "Release",
        "external_inputs_sha256": external_inputs_sha256,
        "helper_sha256": helper_sha256,
        "helper_library_sha256": helper_library_sha256,
        "platform": "windows",
        "schema_version": 3,
        "native_inputs_sha256": native_inputs_sha256,
        "framework_version": framework_version,
        "source_identity": source_identity,
        "source_manifest_sha256": "d" * 64,
    }
    path = package_root / WINDOWS_BUILD_PROOF_FILENAME
    path.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _expectation() -> WindowsRuntimeIdentityExpectation:
    return WindowsRuntimeIdentityExpectation(
        cef_version="144.0.0-test",
        chromium_version="144.0.0-test",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=6,
    )


def _runtime_file_hashes(package_root: Path) -> dict[str, str]:
    return {
        relative_path: sha256_file(package_root / relative_path) for relative_path in WINDOWS_RUNTIME_HASH_CHECK_ENTRIES
    }


def _all_runtime_file_hashes(package_root: Path) -> dict[str, str]:
    return {
        path.relative_to(package_root).as_posix(): sha256_file(path)
        for path in package_root.rglob("*")
        if path.is_file() and path.name != WINDOWS_RUNTIME_IDENTITY_FILENAME
    }


def _write_runtime_zip(
    zip_path: Path,
    *,
    extra_paths: tuple[str, ...] = (),
    wrong_root: bool = False,
    prefix: str | None = None,
    include_project_license: bool = True,
    include_project_notice: bool = True,
    project_notice_content: bytes | None = None,
    legal_overrides: dict[str, bytes] | None = None,
    component_overrides: dict[str, bytes] | None = None,
    framework_version: str = WEB_VERSION_TEXT,
) -> None:
    if prefix is None:
        prefix = "wrong/root/" if wrong_root else f"{WINDOWS_RUNTIME_DIR_NAME}/"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp_dir:
        package_root = Path(temp_dir) / WINDOWS_RUNTIME_DIR_NAME
        _write_required_windows_runtime_files(package_root)
        for filename, content in (component_overrides or {}).items():
            (package_root / filename).write_bytes(content)
        _write_build_proof(package_root, framework_version=framework_version)
        write_runtime_release(package_root, "windows")
        _write_repository_legal_files(package_root / "licenses")
        if not include_project_license:
            (package_root / "licenses" / PROJECT_APACHE_FILENAME).unlink()
        if not include_project_notice:
            (package_root / "licenses" / PROJECT_NOTICE_FILENAME).unlink()
        elif project_notice_content is not None:
            (package_root / "licenses" / PROJECT_NOTICE_FILENAME).write_bytes(project_notice_content)
        for filename, content in (legal_overrides or {}).items():
            (package_root / "licenses" / filename).write_bytes(content)
        payload = create_windows_runtime_identity_payload(
            nexus_web_ui_version=framework_version,
            file_sha256=_all_runtime_file_hashes(package_root),
            built_from_commit="abc123+sha256:" + "a" * 64,
            built_at_utc="2026-06-16T00:00:00Z",
        )
        (package_root / WINDOWS_RUNTIME_IDENTITY_FILENAME).write_text(json.dumps(payload), encoding="utf-8")
        with zipfile.ZipFile(zip_path, "w") as archive:
            for path in package_root.rglob("*"):
                if path.is_file():
                    archive.write(path, prefix + path.relative_to(package_root).as_posix())
            for relative_path in extra_paths:
                archive.writestr(f"{prefix}{relative_path}", b"forbidden")


def test_windows_runtime_identity_and_explicit_hash_check(tmp_path: Path) -> None:
    package_root = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    _write_required_windows_runtime_files(package_root)
    file_hashes = _runtime_file_hashes(package_root)
    payload = create_windows_runtime_identity_payload(
        nexus_web_ui_version=_IDENTITY_FIXTURE_RELEASE_VERSION,
        file_sha256=file_hashes,
        built_from_commit="abc123",
        built_at_utc="2026-06-16T00:00:00Z",
        expectation=_expectation(),
    )

    identity = parse_windows_runtime_identity_payload(payload, _expectation())
    validate_windows_runtime_package(package_root, identity, verify_hashes=True)

    assert identity.kind == WINDOWS_RUNTIME_KIND
    assert identity.platform == WINDOWS_RUNTIME_PLATFORM
    assert identity.arch == WINDOWS_RUNTIME_ARCH
    assert dict(identity.file_sha256) == file_hashes

    (package_root / WINDOWS_HELPER_EXE_NAME).write_bytes(b"changed")
    with pytest.raises(WindowsRuntimeIdentityError, match="hash mismatch"):
        validate_windows_runtime_package(package_root, identity, verify_hashes=True)


def test_windows_runtime_identity_requires_hashes_for_key_entries(tmp_path: Path) -> None:
    package_root = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    _write_required_windows_runtime_files(package_root)
    payload = create_windows_runtime_identity_payload(
        nexus_web_ui_version=_IDENTITY_FIXTURE_RELEASE_VERSION,
        file_sha256={},
        built_from_commit="abc123",
        built_at_utc="2026-06-16T00:00:00Z",
        expectation=_expectation(),
    )

    with pytest.raises(WindowsRuntimeIdentityError, match="missing sha256"):
        parse_windows_runtime_identity_payload(payload, _expectation())


def test_windows_runtime_deep_validation_covers_every_file(tmp_path: Path) -> None:
    package_root = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    _write_required_windows_runtime_files(package_root)
    payload = create_windows_runtime_identity_payload(
        nexus_web_ui_version=_IDENTITY_FIXTURE_RELEASE_VERSION,
        file_sha256=_all_runtime_file_hashes(package_root),
        built_from_commit="abc123",
        built_at_utc="2026-06-16T00:00:00Z",
        expectation=_expectation(),
    )
    identity = parse_windows_runtime_identity_payload(payload, _expectation())

    validate_windows_runtime_package_deep(package_root, identity)

    (package_root / "chrome_elf.dll").write_bytes(b"tampered")
    with pytest.raises(WindowsRuntimeIdentityError, match="hash mismatch: chrome_elf.dll"):
        validate_windows_runtime_package_deep(package_root, identity)


def test_windows_runtime_deep_validation_rejects_unhashed_and_missing_files(tmp_path: Path) -> None:
    package_root = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    _write_required_windows_runtime_files(package_root)
    payload = create_windows_runtime_identity_payload(
        nexus_web_ui_version=_IDENTITY_FIXTURE_RELEASE_VERSION,
        file_sha256=_all_runtime_file_hashes(package_root),
        built_from_commit="abc123",
        built_at_utc="2026-06-16T00:00:00Z",
        expectation=_expectation(),
    )
    identity = parse_windows_runtime_identity_payload(payload, _expectation())

    extra = package_root / "untracked.dll"
    extra.write_bytes(b"extra")
    with pytest.raises(WindowsRuntimeIdentityError, match="unhashed file: untracked.dll"):
        validate_windows_runtime_package_deep(package_root, identity)
    extra.unlink()

    (package_root / "locales" / "en-US.pak").unlink()
    with pytest.raises(WindowsRuntimeIdentityError, match="missing hashed file: locales/en-US.pak"):
        validate_windows_runtime_package_deep(package_root, identity)


def test_windows_runtime_zip_requires_public_root_and_rejects_debug_payloads(tmp_path: Path) -> None:
    valid_zip = tmp_path / "valid.zip"
    wrong_root_zip = tmp_path / "wrong-root.zip"
    legacy_root_zip = tmp_path / "legacy-root.zip"
    pdb_zip = tmp_path / "pdb.zip"
    log_zip = tmp_path / "log.zip"
    missing_project_license_zip = tmp_path / "missing-project-license.zip"
    missing_project_notice_zip = tmp_path / "missing-project-notice.zip"
    empty_project_notice_zip = tmp_path / "empty-project-notice.zip"

    _write_runtime_zip(valid_zip)
    _write_runtime_zip(wrong_root_zip, wrong_root=True)
    _write_runtime_zip(legacy_root_zip, prefix=f"CEF/Win/{WINDOWS_RUNTIME_DIR_NAME}/")
    _write_runtime_zip(pdb_zip, extra_paths=("debug/runtime.pdb",))
    _write_runtime_zip(log_zip, extra_paths=("logs/runtime.log",))
    _write_runtime_zip(missing_project_license_zip, include_project_license=False)
    _write_runtime_zip(missing_project_notice_zip, include_project_notice=False)
    _write_runtime_zip(empty_project_notice_zip, project_notice_content=b"")

    validate_windows_runtime_zip(valid_zip)
    with pytest.raises(WindowsRuntimePackagingError, match="ZIP 根目录错误"):
        validate_windows_runtime_zip(wrong_root_zip)
    with pytest.raises(WindowsRuntimePackagingError, match="ZIP 根目录错误"):
        validate_windows_runtime_zip(legacy_root_zip)
    with pytest.raises(WindowsRuntimePackagingError, match="包含开发产物"):
        validate_windows_runtime_zip(pdb_zip)
    with pytest.raises(WindowsRuntimePackagingError, match="包含开发产物"):
        validate_windows_runtime_zip(log_zip)
    with pytest.raises(WindowsRuntimePackagingError, match=PROJECT_APACHE_FILENAME):
        validate_windows_runtime_zip(missing_project_license_zip)
    with pytest.raises(WindowsRuntimePackagingError, match=PROJECT_NOTICE_FILENAME):
        validate_windows_runtime_zip(missing_project_notice_zip)
    with pytest.raises(WindowsRuntimePackagingError, match="法律文件为空"):
        validate_windows_runtime_zip(empty_project_notice_zip)


def test_windows_runtime_zip_rejects_extra_project_gpl(tmp_path: Path) -> None:
    archive = tmp_path / "extra-project-license.zip"
    _write_runtime_zip(archive, legal_overrides={PROJECT_GPL_FILENAME: (REPO_ROOT / "COPYING").read_bytes()})
    with pytest.raises(WindowsRuntimePackagingError, match="Unexpected project GPL license"):
        validate_windows_runtime_zip(archive)


def test_windows_runtime_copy_excludes_cef_runtime_data_dirs(tmp_path: Path) -> None:
    helper_dir = tmp_path / "helper"
    staging_root = tmp_path / "staging"
    keep_path = helper_dir / "locales" / "en-US.pak"
    runtime_data_paths = (
        helper_dir / "cache" / "Cookies",
        helper_dir / "GPUCache" / "data.bin",
        helper_dir / "Code Cache" / "js" / "index",
        helper_dir / "blob_storage" / "blob.bin",
        helper_dir / "Local Storage" / "leveldb" / "000003.log.keep",
        helper_dir / "Session Storage" / "000003.log.keep",
        helper_dir / "downloads" / "runtime.zip",
        helper_dir / "profile" / "Preferences",
        helper_dir / "crash_dumps" / "pending" / "dump.txt",
        helper_dir / "browser_state" / "plugin" / "cache" / "data.bin",
        helper_dir / "logs" / "runtime.txt",
    )
    keep_path.parent.mkdir(parents=True)
    keep_path.write_bytes(b"locale")
    for path in runtime_data_paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"runtime data")

    assert _copy_helper_tree(helper_dir, staging_root) == 1
    assert (staging_root / "locales" / "en-US.pak").is_file()
    assert not [path for path in staging_root.rglob("*") if path.is_file() and path.name != "en-US.pak"]


def test_windows_runtime_zip_rejects_runtime_data_dirs(tmp_path: Path) -> None:
    cache_zip = tmp_path / "cache.zip"

    _write_runtime_zip(cache_zip, extra_paths=("cache/Cookies",))

    with pytest.raises(WindowsRuntimePackagingError, match="包含运行时数据目录"):
        validate_windows_runtime_zip(cache_zip)


@pytest.mark.parametrize("framework_release", ("0.2.0", "0.3.0"))
def test_windows_runtime_metadata_sync_writes_identity_and_licenses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    framework_release: str,
) -> None:
    helper_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    cef_root = tmp_path / "cef_windows_x64"
    _write_required_windows_runtime_files(helper_dir)
    original_proof = (helper_dir / WINDOWS_BUILD_PROOF_FILENAME).read_bytes()
    (helper_dir / "licenses" / PROJECT_GPL_FILENAME).write_bytes((REPO_ROOT / "COPYING").read_bytes())
    old_archive = helper_dir / "licenses" / "ffmpeg.tar.gz"
    old_archive.write_bytes(old_archive.name.encode())
    monkeypatch.setattr(package_runtime, "_release_version_text", lambda: framework_release)
    (helper_dir / "licenses" / "LICENSE.txt").write_text("stale license", encoding="utf-8")
    (helper_dir / "licenses" / "CREDITS.html").write_text("stale credits", encoding="utf-8")
    (cef_root / "LICENSE.txt").parent.mkdir(parents=True)
    (cef_root / "LICENSE.txt").write_text("cef license", encoding="utf-8")
    (cef_root / "CREDITS.html").write_text("cef credits", encoding="utf-8")
    monkeypatch.setattr(package_runtime, "validate_windows_runtime_components", _skip_component_validation)

    result = sync_windows_runtime_metadata(
        helper_dir=helper_dir,
        cef_root=cef_root,
        check_dependencies=False,
    )

    assert result.identity_path == helper_dir / WINDOWS_RUNTIME_IDENTITY_FILENAME
    assert result.identity_path.is_file()
    assert (helper_dir / "licenses" / "LICENSE.txt").read_text(encoding="utf-8") == "cef license"
    assert (helper_dir / "licenses" / "CREDITS.html").read_text(encoding="utf-8") == "cef credits"
    assert not (helper_dir / "licenses" / PROJECT_GPL_FILENAME).exists()
    assert not old_archive.exists()
    for source, filename in _REPOSITORY_LEGAL_FILES:
        assert (helper_dir / "licenses" / filename).read_bytes() == (REPO_ROOT / source).read_bytes()
    identity = load_windows_runtime_identity(result.identity_path)
    validate_windows_runtime_package(helper_dir, identity, verify_hashes=True)
    assert identity.nexus_web_ui_version == "0.2.0"
    assert identity.built_from_commit == "abc123+sha256:" + "a" * 64
    assert (helper_dir / WINDOWS_BUILD_PROOF_FILENAME).read_bytes() == original_proof

    original_identity = result.identity_path.read_bytes()
    output = package_runtime.build_windows_runtime_package(
        helper_dir=helper_dir,
        cef_root=cef_root,
        output_path=tmp_path / "runtime.zip",
        check_dependencies=False,
        update_helper_dir=False,
    )
    validate_windows_runtime_zip(output.zip_path, source_identity=identity)
    assert result.identity_path.read_bytes() == original_identity
    assert (helper_dir / WINDOWS_BUILD_PROOF_FILENAME).read_bytes() == original_proof


def test_windows_runtime_metadata_only_cli_rejects_zip_options(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    helper_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    cef_root = tmp_path / "cef_windows_x64"
    _write_required_windows_runtime_files(helper_dir)
    (cef_root / "LICENSE.txt").parent.mkdir(parents=True)
    (cef_root / "LICENSE.txt").write_text("cef license", encoding="utf-8")
    (cef_root / "CREDITS.html").write_text("cef credits", encoding="utf-8")
    monkeypatch.setattr(package_runtime, "validate_windows_runtime_components", _skip_component_validation)

    status = main(
        [
            "--metadata-only",
            "--helper-dir",
            str(helper_dir),
            "--cef-root",
            str(cef_root),
            "--skip-dependency-check",
        ]
    )
    assert status == 0
    assert (helper_dir / WINDOWS_RUNTIME_IDENTITY_FILENAME).is_file()
    assert (
        main(
            [
                "--metadata-only",
                "--helper-dir",
                str(helper_dir),
                "--cef-root",
                str(cef_root),
                "--output",
                str(tmp_path / "runtime.zip"),
            ]
        )
        == 1
    )
    assert (
        main(
            [
                "--metadata-only",
                "--helper-dir",
                str(helper_dir),
                "--cef-root",
                str(cef_root),
                "--no-update-helper-dir",
            ]
        )
        == 1
    )


def test_windows_runtime_metadata_rejects_missing_or_stale_build_proof(tmp_path: Path) -> None:
    helper_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    cef_root = tmp_path / "cef_windows_x64"
    _write_required_windows_runtime_files(helper_dir)
    (cef_root / "LICENSE.txt").parent.mkdir(parents=True)
    (cef_root / "LICENSE.txt").write_text("cef license", encoding="utf-8")
    (cef_root / "CREDITS.html").write_text("cef credits", encoding="utf-8")
    proof_path = helper_dir / WINDOWS_BUILD_PROOF_FILENAME
    proof_path.unlink()

    with pytest.raises(WindowsRuntimePackagingError, match="Cannot read Windows build proof"):
        sync_windows_runtime_metadata(helper_dir=helper_dir, cef_root=cef_root, check_dependencies=False)

    _write_build_proof(helper_dir)
    (helper_dir / WINDOWS_HELPER_EXE_NAME).write_bytes(b"old helper replaced after proof")
    with pytest.raises(WindowsRuntimePackagingError, match="does not match the Helper"):
        sync_windows_runtime_metadata(helper_dir=helper_dir, cef_root=cef_root, check_dependencies=False)


def test_windows_zip_rejects_rewritten_original_framework_version(tmp_path: Path) -> None:
    archive_path = tmp_path / "runtime.zip"
    _write_runtime_zip(archive_path)
    validate_windows_runtime_zip(archive_path)
    with zipfile.ZipFile(archive_path) as archive:
        entries = {info.filename: archive.read(info) for info in archive.infolist()}
    identity_name = WINDOWS_RUNTIME_DIR_NAME + "/" + WINDOWS_RUNTIME_IDENTITY_FILENAME
    identity = json.loads(entries[identity_name])
    identity["nexus_web_ui_version"] = "9.9.9"
    entries[identity_name] = json.dumps(identity).encode()
    with zipfile.ZipFile(archive_path, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    with pytest.raises(WindowsRuntimePackagingError, match="platform validation"):
        validate_windows_runtime_zip(archive_path)


@pytest.mark.parametrize(
    "change", ["payload", "proof", "identity", "destination", "broken", "legal_directory", "valid", "valid_nested"]
)
def test_windows_package_accepts_only_verified_zip_and_preserves_failed_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    helper_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    cef_root = tmp_path / "cef_windows_x64"
    _write_required_windows_runtime_files(helper_dir)
    cef_root.mkdir()
    (cef_root / "LICENSE.txt").write_text("cef license", encoding="utf-8")
    (cef_root / "CREDITS.html").write_text("cef credits", encoding="utf-8")
    monkeypatch.setattr(package_runtime, "validate_windows_runtime_components", _skip_component_validation)
    before = _all_runtime_file_hashes(helper_dir)
    output_root = helper_dir if change == "valid_nested" else tmp_path
    output = output_root / "delivery" / "runtime.zip"
    original_write = package_runtime._write_zip

    def write_changed_zip(package_root: Path, zip_path: Path) -> None:
        original_write(package_root, zip_path)
        if change == "destination":
            output.write_bytes(b"existing delivery")
            return
        if change.startswith("valid"):
            return
        if change == "broken":
            zip_path.write_bytes(b"broken ZIP")
            return
        with zipfile.ZipFile(zip_path) as archive:
            entries = {info.filename: archive.read(info) for info in archive.infolist()}
        prefix = WINDOWS_RUNTIME_DIR_NAME + "/"
        identity_name = prefix + WINDOWS_RUNTIME_IDENTITY_FILENAME
        identity = json.loads(entries[identity_name])
        if change == "payload":
            entries[prefix + "chrome_elf.dll"] = b"changed after directory validation"
        elif change == "proof":
            proof_name = prefix + WINDOWS_BUILD_PROOF_FILENAME
            entries[proof_name] = b"{}"
            identity["file_sha256"][WINDOWS_BUILD_PROOF_FILENAME] = hashlib.sha256(b"{}").hexdigest()
        elif change == "legal_directory":
            legal_name = prefix + "licenses/" + PROJECT_NOTICE_FILENAME
            entries[legal_name + "/nested.txt"] = entries.pop(legal_name)
        else:
            identity["nexus_web_ui_version"] = "9.9.9"
        entries[identity_name] = json.dumps(identity).encode()
        with zipfile.ZipFile(zip_path, "w") as archive:
            for name, content in entries.items():
                archive.writestr(name, content)

    monkeypatch.setattr(package_runtime, "_write_zip", write_changed_zip)
    if change.startswith("valid"):
        result = package_runtime.build_windows_runtime_package(
            helper_dir=helper_dir, cef_root=cef_root, output_path=output, check_dependencies=False
        )
        assert result.zip_sha256 == sha256_file(output)
        assert result.identity_path is not None and result.identity_path.is_file()
        validate_windows_runtime_zip(output)
        with zipfile.ZipFile(output) as archive:
            assert not any("/delivery/" in name for name in archive.namelist())
        with pytest.raises(WindowsRuntimePackagingError, match="已存在"):
            package_runtime.build_windows_runtime_package(
                helper_dir=helper_dir, cef_root=cef_root, output_path=output, check_dependencies=False
            )
        assert sha256_file(output) == result.zip_sha256
    else:
        with pytest.raises(WindowsRuntimePackagingError, match="ZIP"):
            package_runtime.build_windows_runtime_package(
                helper_dir=helper_dir, cef_root=cef_root, output_path=output, check_dependencies=False
            )
        if change == "destination":
            assert output.read_bytes() == b"existing delivery"
        else:
            assert not output.exists()
        assert _all_runtime_file_hashes(helper_dir) == before
        assert not (helper_dir / WINDOWS_RUNTIME_IDENTITY_FILENAME).exists()
    assert list(output.parent.iterdir()) == ([output] if change.startswith("valid") or change == "destination" else [])


@pytest.mark.parametrize("filename", ("LICENSE.txt", "CREDITS.html"))
def test_cef_legal_source_changes_require_repackaging_without_rebuilding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filename: str
) -> None:
    helper_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    _write_required_windows_runtime_files(helper_dir)
    helper_bytes = (helper_dir / WINDOWS_HELPER_EXE_NAME).read_bytes()
    proof_bytes = (helper_dir / WINDOWS_BUILD_PROOF_FILENAME).read_bytes()
    cef_root = tmp_path / "cef"
    cef_root.mkdir()
    for name in ("LICENSE.txt", "CREDITS.html"):
        (cef_root / name).write_bytes(name.encode())
    monkeypatch.setattr(package_runtime, "validate_windows_runtime_components", _skip_component_validation)
    original = package_runtime.build_windows_runtime_package(
        helper_dir=helper_dir,
        cef_root=cef_root,
        output_path=tmp_path / "original.zip",
        check_dependencies=False,
        update_helper_dir=False,
    )
    validate_windows_runtime_zip(original.zip_path, cef_root=cef_root)

    changed_content = b"updated legal source"
    (cef_root / filename).write_bytes(changed_content)
    with pytest.raises(WindowsRuntimePackagingError, match="repackage the runtime"):
        validate_windows_runtime_zip(original.zip_path, cef_root=cef_root)
    # An archive without an external CEF source still validates its own bytes.
    validate_windows_runtime_zip(original.zip_path)
    assert sha256_file(original.zip_path) == original.zip_sha256

    repackaged = package_runtime.build_windows_runtime_package(
        helper_dir=helper_dir,
        cef_root=cef_root,
        output_path=tmp_path / "repackaged.zip",
        check_dependencies=False,
        update_helper_dir=False,
    )
    validate_windows_runtime_zip(repackaged.zip_path, cef_root=cef_root)
    with zipfile.ZipFile(repackaged.zip_path) as archive:
        prefix = WINDOWS_RUNTIME_DIR_NAME + "/"
        assert archive.read(prefix + "licenses/" + filename) == changed_content
        assert archive.read(prefix + WINDOWS_HELPER_EXE_NAME) == helper_bytes
        assert archive.read(prefix + WINDOWS_BUILD_PROOF_FILENAME) == proof_bytes
    assert repackaged.build_id == original.build_id
    assert (helper_dir / WINDOWS_HELPER_EXE_NAME).read_bytes() == helper_bytes
    assert (helper_dir / WINDOWS_BUILD_PROOF_FILENAME).read_bytes() == proof_bytes


def test_original_runtime_installs_and_is_discovered_without_payload_hashing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus_web.contracts.availability import WebRuntimePackageStatus
    from nexus_web.runtime.availability.package import discovery, public_runtime, usage, windows, windows_build_proof
    from nexus_web.runtime.availability.package.install import (
        PublicRuntimeInstallHooks,
        install_public_runtime_package,
        native_layout_for_public_runtime,
        public_runtime_layout,
        validate_staged_public_runtime_package,
    )

    archive_path = tmp_path / "original.zip"
    _write_runtime_zip(archive_path, framework_version="0.1.0")
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(tmp_path / "source")
    source = tmp_path / "source" / WINDOWS_RUNTIME_DIR_NAME
    original_proof = (source / WINDOWS_BUILD_PROOF_FILENAME).read_bytes()
    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path / "user")
    monkeypatch.setattr(discovery, "ensure_runtime_data_root", lambda: tmp_path / "data")
    monkeypatch.setattr(usage, "runtime_data_root", lambda: tmp_path / "data")
    native = native_layout_for_public_runtime("windows", "x64")
    layout = public_runtime_layout("windows", "x64")
    result = install_public_runtime_package(
        layout=layout,
        source_package_root=source,
        runtime_version="0.2.1",
        hooks=PublicRuntimeInstallHooks(
            validate_staged_package=lambda root: validate_staged_public_runtime_package(
                native_layout=native,
                package_root=root,
            )
        ),
    )
    assert (result.package_root / WINDOWS_BUILD_PROOF_FILENAME).read_bytes() == original_proof

    def forbid_hash(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("startup must not hash payloads")

    monkeypatch.setattr(windows, "_sha256_file", forbid_hash)
    monkeypatch.setattr(windows_build_proof, "sha256_file", forbid_hash)
    assert discovery.check_runtime_package(tmp_path, native).info.status == WebRuntimePackageStatus.AVAILABLE
    identity_path = result.package_root / WINDOWS_RUNTIME_IDENTITY_FILENAME
    identity = json.loads(identity_path.read_text(encoding="utf-8"))
    assert identity["nexus_web_ui_version"] == "0.1.0"
    identity["nexus_web_ui_version"] = "0.3.0"
    identity_path.write_text(json.dumps(identity), encoding="utf-8")
    assert discovery.check_runtime_package(tmp_path, native).info.status == WebRuntimePackageStatus.CORRUPT
