"""Shared builders used across runtime test domains."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import pytest

from nexus_web.cef.args import HelperLaunchConfig
from nexus_web.contracts.availability import WebRuntimePackageInfo, WebRuntimePackageStatus
from nexus_web.contracts.json import JSONValue, stable_json_file_text
from nexus_web.contracts.session import WebFrameDrawResult
from nexus_web.identity.paths import WebBrowserStateDataPaths, WebHelperDataPaths
from nexus_web.runtime.availability.package import install as public_install
from nexus_web.runtime.availability.package import public_runtime
from nexus_web.runtime.availability.package.file_operations import sha256_file
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL

__all__ = [
    "_MACOS_TOP_ROOT",
    "_WINDOWS_TOP_ROOT",
    "_artifact_for",
    "_available_runtime_package",
    "_config",
    "_controller",
    "_draw_result",
    "_FakeHandle",
    "_FakeServices",
    "_helper_paths",
    "_ignore_thread_cancel",
    "_ignore_windows_handle",
    "_isolated_public_runtime_layout",
    "_job_manager",
    "_macos_zip",
    "_record_pipe_writes",
    "_RecordedLaunch",
    "_RecordingLauncher",
    "_repair_archive",
    "_windows_zip",
    "_write_macos_app",
    "_write_job",
    "_write_windows_runtime",
    "_zip_tree",
]


def _helper_paths(root: Path) -> WebHelperDataPaths:
    paths = WebHelperDataPaths(
        root=root,
        control_dir=root / "control",
        state_dir=root / "state",
        logs_dir=root / "logs",
        crash_dumps_dir=root / "crash_dumps",
        cef_root_dir=root / "cef_root",
    )
    for directory in (
        paths.root,
        paths.control_dir,
        paths.state_dir,
        paths.logs_dir,
        paths.crash_dumps_dir,
        paths.cef_root_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    return paths


def _config(
    helper_paths: WebHelperDataPaths,
    *,
    requires_control_ack: bool = False,
    control_key: bytes = b"",
    key_section_handle: int | None = None,
    control_event_handle: int | None = None,
    control_pipe_read_handle: int | None = None,
    upstream_handle: int | None = None,
    process_token: str | None = None,
) -> HelperLaunchConfig:
    return HelperLaunchConfig(
        runtime_id="runtime.main",
        executable=helper_paths.root / "helper",
        package_path=helper_paths.root / "package",
        helper_paths=helper_paths,
        browser_state_paths=WebBrowserStateDataPaths(
            browser_state_key="runtime/default",
            cef_cache_path=helper_paths.cef_root_dir / "browser_state" / "runtime" / "default",
        ),
        host_process_id=123,
        helper_key="helper.main",
        requires_control_ack=requires_control_ack,
        control_key=control_key,
        key_section_handle=key_section_handle,
        control_event_handle=control_event_handle,
        control_pipe_read_handle=control_pipe_read_handle,
        upstream_handle=upstream_handle,
        process_token=process_token,
    )


def _ignore_thread_cancel(_thread_id: int | None) -> None:
    return


def _ignore_windows_handle(_handle: int) -> None:
    return


def _record_pipe_writes(writes: list[bytes]) -> Callable[[int, bytes], None]:
    def _write(_handle: int, payload: bytes, *, progress: Callable[[], None] | None = None) -> None:
        writes.append(payload)
        if progress is not None:
            progress()

    return _write


def _available_runtime_package(tmp_path: Path) -> WebRuntimePackageInfo:
    return WebRuntimePackageInfo(
        status=WebRuntimePackageStatus.AVAILABLE,
        provider="test",
        package_path=str(tmp_path),
        helper_path=str(tmp_path),
        helper_executable=str(tmp_path / "helper"),
        platform="test",
        arch="test",
        runtime_version="test",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=8,
        build_kind="runtime",
        data_root=str(tmp_path),
        message="available",
    )


def _isolated_public_runtime_layout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> public_runtime.PublicRuntimePackageLayout:
    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path / "home")
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(tmp_path / "data"))
    return public_install.public_runtime_layout("macos", "arm64")


# INTENTIONAL_LOCAL_COPY: These rootless test modules keep draw fixtures beside
# their consumers; sharing them would depend on pytest's mutable import paths.
def _draw_result() -> WebFrameDrawResult:
    return WebFrameDrawResult(
        ok=True,
        status=0,
        receive_status=0,
        import_status=0,
        draw_status=0,
        native_surface_id=1,
        surface_width=100,
        surface_height=80,
        texture_ptr=10,
        metal_texture_ptr=0,
        viewport=(0, 0, 100, 80),
        message="drawn",
    )


import hashlib
import json
import os
import plistlib
import stat
import zipfile
from dataclasses import dataclass

from nexus_web.runtime.availability.package import macos as macos_package
from nexus_web.runtime.availability.package import windows as windows_package
from nexus_web.runtime.availability.package.windows_build_proof import (
    WINDOWS_BUILD_PROOF_FILENAME,
    windows_build_id,
)
from nexus_web.runtime_downloader.transfer import RemoteArtifact

_MACOS_TOP_ROOT = "NexusWebUIRuntime.app"
_WINDOWS_TOP_ROOT = "nexus_web_ui_runtime"


def _write_executable(path: Path, payload: bytes = b"runtime") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    path.chmod(0o755)


def _write_macos_build_proofs(app: Path, payload: dict[str, JSONValue]) -> None:
    from nexus_web.build_scripts._shared.runtime_inputs import input_digest
    from nexus_web.runtime.availability.package.macos_build_proof import (
        NATIVE_PROOF_FILENAME,
        PACKAGE_PROOF_FILENAME,
        native_build_id,
        proof_path,
    )

    source = "a" * 40 + "+sha256:" + "b" * 64
    payload["built_from_commit"] = source
    native: dict[str, JSONValue] = {
        "schema_version": 1,
        "platform": "macos",
        "arch": "arm64",
        "target": "runtime",
        "config": str(payload["build_kind"]).capitalize(),
        "build_id": "",
        "source_identity": source,
        "source_manifest_sha256": "b" * 64,
        "framework_version": payload["nexus_web_ui_version"],
        "native_inputs_sha256": "a" * 64,
        "external_inputs_sha256": input_digest(()),
        "built_at_utc": payload["built_at_utc"],
        "cef_version": payload["cef_version"],
        "chromium_version": payload["chromium_version"],
        "web_protocol": payload["web_protocol"],
        "bridge_abi": payload["bridge_abi"],
        "artifacts_before_signing": {
            "/".join(parts): sha256_file(app.joinpath(*parts))
            for parts in (*macos_package.MACOS_REQUIRED_EXECUTABLES, macos_package.MACOS_CEF_FRAMEWORK_EXECUTABLE)
        },
    }
    native["build_id"] = native_build_id(native)
    bridge: dict[str, JSONValue] = {
        **native,
        "target": "bridge",
        "config": "bridge",
        "artifacts_before_signing": {"libnexus_web_bridge_macos_arm64.dylib": "d" * 64},
    }
    bridge["build_id"] = native_build_id(bridge)
    package: dict[str, JSONValue] = {
        "schema_version": 2,
        "platform": "macos",
        "arch": "arm64",
        "native_build_id": native["build_id"],
        "bridge_build_proof": bridge,
        "package_inputs_sha256": "b" * 64,
        "external_materials_sha256": input_digest(()),
        "verification_inputs_sha256": "c" * 64,
        "signing_identity": "D" * 40,
    }
    for name, value in ((NATIVE_PROOF_FILENAME, native), (PACKAGE_PROOF_FILENAME, package)):
        path = proof_path(app, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(stable_json_file_text(value), encoding="utf-8")


def _write_macos_app(app: Path, *, nexus_web_ui_version: str = "0.1.0", protocol: int = CURRENT_WEB_PROTOCOL) -> None:
    app.mkdir(parents=True)
    info_plist = app.joinpath(*macos_package.MACOS_INFO_PLIST)
    info_plist.parent.mkdir(parents=True, exist_ok=True)
    info_plist.write_bytes(
        plistlib.dumps(
            {
                "CFBundleIdentifier": macos_package.MACOS_RUNTIME_BUNDLE_IDENTIFIER,
                "CFBundleIconFile": "nexus-web-macos-icon.icns",
                "CFBundleName": macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME,
                macos_package.MACOS_WEB_PROTOCOL_PLIST_KEY: protocol,
            }
        )
    )
    icon = app.joinpath(*macos_package.MACOS_RUNTIME_ICON_RELATIVE_PATH)
    icon.parent.mkdir(parents=True, exist_ok=True)
    icon.write_bytes(b"icns")
    for parts in macos_package.MACOS_REQUIRED_EXECUTABLES:
        _write_executable(app.joinpath(*parts))
    framework = app.joinpath(*macos_package.MACOS_CEF_FRAMEWORK)
    framework.mkdir(parents=True, exist_ok=True)
    _write_executable(app.joinpath(*macos_package.MACOS_CEF_FRAMEWORK_EXECUTABLE), b"\xfe\xed\xfa\xcf")
    for relative in macos_package.MACOS_RUNTIME_REQUIRED_ENTRIES:
        path = app / Path(relative)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(relative.encode("utf-8"))
    expected = macos_package.expected_macos_runtime_identity()
    expectation = macos_package.MacOSRuntimeIdentityExpectation(
        cef_version=expected.cef_version,
        chromium_version=expected.chromium_version,
        web_protocol=protocol,
        bridge_abi=expected.bridge_abi,
    )
    file_hashes = {
        relative: sha256_file(app / Path(relative)) for relative in macos_package.MACOS_RUNTIME_HASH_CHECK_ENTRIES
    }
    payload = macos_package.create_macos_runtime_identity_payload(
        nexus_web_ui_version=nexus_web_ui_version,
        runtime_version="local-debug",
        build_kind="debug",
        file_sha256=file_hashes,
        built_from_commit="abc123",
        built_at_utc="2026-06-30T08:00:00Z",
        expectation=expectation,
    )
    _write_macos_build_proofs(app, payload)
    card = macos_package.macos_runtime_identity_path(app)
    card.parent.mkdir(parents=True, exist_ok=True)
    card.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.symlink("Chromium Embedded Framework.framework", app / "Contents" / "Frameworks" / "CEFLink")


def _write_windows_runtime(root: Path, *, nexus_web_ui_version: str = "0.1.0") -> None:
    for relative in windows_package.WINDOWS_RUNTIME_REQUIRED_ENTRIES:
        path = root / Path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(relative.encode("utf-8"))
    source_identity = "abc123+sha256:" + "a" * 64
    helper_sha256 = sha256_file(root / windows_package.WINDOWS_HELPER_EXE_NAME)
    helper_library_sha256 = sha256_file(root / windows_package.WINDOWS_HELPER_DLL_NAME)
    external_inputs_sha256 = "b" * 64
    root.joinpath(WINDOWS_BUILD_PROOF_FILENAME).write_text(
        json.dumps(
            {
                "arch": "x64",
                "build_id": windows_build_id(
                    source_identity=source_identity,
                    source_manifest_sha256="d" * 64,
                    native_inputs_sha256="a" * 64,
                    framework_version=nexus_web_ui_version,
                    external_inputs_sha256=external_inputs_sha256,
                    helper_sha256=helper_sha256,
                    helper_library_sha256=helper_library_sha256,
                    config="Release",
                    built_at_utc="2026-06-30T08:00:00Z",
                ),
                "built_at_utc": "2026-06-30T08:00:00Z",
                "cef_input_identity": windows_package.expected_windows_runtime_identity().cef_version
                + "+sha256:"
                + "c" * 64,
                "config": "Release",
                "external_inputs_sha256": external_inputs_sha256,
                "helper_sha256": helper_sha256,
                "helper_library_sha256": helper_library_sha256,
                "platform": "windows",
                "schema_version": 3,
                "native_inputs_sha256": "a" * 64,
                "framework_version": nexus_web_ui_version,
                "source_identity": source_identity,
                "source_manifest_sha256": "d" * 64,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    file_hashes = {
        path.relative_to(root).as_posix(): sha256_file(path) for path in sorted(root.rglob("*")) if path.is_file()
    }
    payload = windows_package.create_windows_runtime_identity_payload(
        nexus_web_ui_version=nexus_web_ui_version,
        file_sha256=file_hashes,
        built_from_commit=source_identity,
        built_at_utc="2026-06-30T08:00:00Z",
    )
    root.joinpath(windows_package.WINDOWS_RUNTIME_IDENTITY_FILENAME).write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _repair_archive(
    parent: Path,
    layout: public_runtime.PublicRuntimePackageLayout,
    version: str | None,
    *,
    card_encoding: str = "utf-8",
) -> Path:
    from nexus_web.runtime.availability.package.metadata import runtime_release_relative_path

    root = parent / layout.package_leaf_name
    if layout.platform_name == "macos":
        _write_macos_app(root, protocol=macos_package.CURRENT_WEB_PROTOCOL)
        card = macos_package.macos_runtime_identity_path(root)
    else:
        _write_windows_runtime(root)
        card = windows_package.runtime_identity_path(root)
    if version is not None:
        relative = runtime_release_relative_path(layout.platform_name)
        (root / relative).write_text(json.dumps({"schema_version": 1, "version": version}), encoding="utf-8")
        payload = json.loads(card.read_bytes())
        payload["file_sha256"][relative.as_posix()] = sha256_file(root / relative)
        if layout.platform_name == "windows":
            payload["file_sha256"] = {
                name.replace("/", "\\"): digest for name, digest in payload["file_sha256"].items()
            }
        card.write_text(json.dumps(payload), encoding=card_encoding)
    archive = parent / "runtime.zip"
    _zip_tree(root, root.name, archive)
    return archive


def _zip_tree(source: Path, top_root: str, zip_path: Path, *, stored_member: str | None = None) -> None:
    with zipfile.ZipFile(zip_path, "w") as archive:
        for path in sorted(source.rglob("*")):
            relative = path.relative_to(source).as_posix()
            arcname = f"{top_root}/{relative}"
            if path.is_symlink():
                info = zipfile.ZipInfo(arcname)
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(info, os.readlink(path), compress_type=zipfile.ZIP_STORED)
                continue
            if path.is_dir():
                continue
            compress = (
                zipfile.ZIP_STORED if stored_member is not None and relative == stored_member else zipfile.ZIP_DEFLATED
            )
            mode = 0o755 if os.access(path, os.X_OK) else 0o644
            info = zipfile.ZipInfo(arcname)
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = compress
            archive.writestr(info, path.read_bytes(), compress_type=compress)


def _macos_zip(tmp_path: Path, *, nexus_web_ui_version: str = "0.1.0", protocol: int = CURRENT_WEB_PROTOCOL) -> Path:
    app = tmp_path / f"src-{nexus_web_ui_version}-{protocol}" / _MACOS_TOP_ROOT
    _write_macos_app(app, nexus_web_ui_version=nexus_web_ui_version, protocol=protocol)
    zip_path = tmp_path / f"runtime-{nexus_web_ui_version}-{protocol}.zip"
    _zip_tree(app, _MACOS_TOP_ROOT, zip_path)
    return zip_path


def _windows_zip(tmp_path: Path, *, nexus_web_ui_version: str = "0.1.0") -> Path:
    root = tmp_path / "src" / _WINDOWS_TOP_ROOT
    _write_windows_runtime(root, nexus_web_ui_version=nexus_web_ui_version)
    zip_path = tmp_path / f"runtime-win-{nexus_web_ui_version}.zip"
    _zip_tree(root, _WINDOWS_TOP_ROOT, zip_path)
    return zip_path


def _artifact_for(zip_path: Path, *, nexus_web_ui_version: str = "0.1.0", platform: str = "macos") -> RemoteArtifact:
    body = zip_path.read_bytes()
    with zipfile.ZipFile(zip_path) as archive:
        declared = sum(info.file_size for info in archive.infolist())
    arch = "arm64" if platform == "macos" else "x64"
    expected = (
        macos_package.expected_macos_runtime_identity()
        if platform == "macos"
        else windows_package.expected_windows_runtime_identity()
    )
    return RemoteArtifact(
        artifact_id=f"nexus-runtime-{platform}-{arch}-0.1.0",
        platform=platform,
        arch=arch,
        cef_version=expected.cef_version,
        chromium_version=expected.chromium_version,
        web_protocol=expected.web_protocol,
        bridge_abi=expected.bridge_abi,
        runtime_revision=1,
        nexus_web_ui_version=nexus_web_ui_version,
        url="https://packages.test/runtime.zip",
        size_bytes=len(body),
        unpacked_size_bytes=declared,
        sha256=hashlib.sha256(body).hexdigest(),
    )


from nexus_web.runtime_downloader import controller as downloader_controller
from nexus_web.runtime_downloader import model
from nexus_web.runtime_downloader.controller import DownloaderController
from nexus_web.runtime_downloader.job_manager import DownloaderJobManager
from nexus_web.runtime_downloader.job_runtime import DownloaderPanelFrame, DownloaderStoragePaths


def _write_job(jobs_root: Path, request: model.JobRequest) -> model.JobPaths:
    paths = model.job_paths_for(jobs_root, request.job_id)
    model.write_job_request(paths.request_path, request)
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.NONE))
    return paths


class _FakeServices:
    def __init__(self) -> None:
        self.sessions_active = False
        self.runtime_available = False
        self.runtime_in_use = False
        self.stopped_helper = 0
        self.stopped_broker = 0
        self.activated_broker = 0
        self.invalidated = 0
        self.started_helper = 0
        self.start_helper_ok = True
        self.helper_pid: int | None = 4242
        self.helper_executable: str | None = None
        self.stop_broker_ok = True
        self.activate_broker_ok = True
        self.active_bindings = True
        self.blocker_codes: tuple[str, ...] = ("runtime_package_missing",)
        self.panel_trigger: downloader_controller.DownloaderTrigger | None = downloader_controller.DownloaderTrigger(
            123, 456
        )
        self.panel_interaction_ready = True
        self.panel_interaction_windows: list[int] = []
        self.valid_panel_areas: set[tuple[int, int]] | None = None
        self.online_allowed = True
        self.online_override = False
        self.manifest: str | None = "https://example.test/manifest.json"
        self.reported_errors: list[str] = []
        self.frame: DownloaderPanelFrame | None = DownloaderPanelFrame(scale=1.0)
        self.use_chinese = False
        self.text_width_factor = 0.5

    def has_active_web_sessions(self) -> bool:
        return self.sessions_active

    def public_runtime_available(self) -> bool:
        return self.runtime_available

    def runtime_package_in_use(self) -> bool:
        return self.runtime_in_use

    def stop_helper(self) -> None:
        self.stopped_helper += 1

    def stop_frame_broker(self) -> bool:
        self.stopped_broker += 1
        return self.stop_broker_ok

    def activate_frame_broker(self) -> bool:
        self.activated_broker += 1
        return self.activate_broker_ok

    def invalidate_availability_cache(self) -> None:
        self.invalidated += 1

    def macos_execution_denied(self, app: Path) -> bool:
        return False

    def start_helper(self) -> bool:
        self.started_helper += 1
        return self.start_helper_ok

    def snapshot_frame_broker(self, transaction_id: str) -> None:
        return None

    def restore_frame_broker(self, transaction_id: str) -> None:
        return None

    def poll_update_confirmation(self, job_id: str, pid: int) -> bool:
        return True

    def close_update_confirmation(self) -> None:
        pass

    def helper_process_identity(self) -> tuple[int | None, str | None]:
        return self.helper_pid, self.helper_executable

    def runtime_package_blocker_codes(self) -> tuple[str, ...]:
        return self.blocker_codes

    def has_active_plugin_bindings(self) -> bool:
        return self.active_bindings

    def preferred_panel_trigger(self) -> downloader_controller.DownloaderTrigger | None:
        return self.panel_trigger

    def ensure_panel_interaction(self, window_pointer: int) -> bool:
        self.panel_interaction_windows.append(window_pointer)
        return self.panel_interaction_ready

    def online_state(self) -> downloader_controller.DownloaderOnlineState:
        return downloader_controller.DownloaderOnlineState(
            allowed=self.online_allowed, override_forced=self.online_override
        )

    def manifest_url(self) -> str | None:
        return self.manifest

    def provider_generation(self) -> tuple[str, int]:
        return ("nexus_web", 1)

    def report_error(self, message: str) -> None:
        self.reported_errors.append(message)

    def panel_frame(self, window_pointer: int, area_pointer: int) -> DownloaderPanelFrame | None:
        if self.valid_panel_areas is not None and (window_pointer, area_pointer) not in self.valid_panel_areas:
            return None
        return self.frame

    def panel_uses_chinese(self) -> bool:
        return self.use_chinese

    def measure_panel_text(self, text: str, size: int) -> float:
        del size
        return len(text) * self.text_width_factor


@dataclass(slots=True)
class _FakeHandle:
    pid: int = 4242
    exit_code: int | None = None
    killed: bool = False

    def poll(self) -> int | None:
        return self.exit_code

    def kill(self) -> None:
        self.killed = True
        self.exit_code = -9

    def wait(self, timeout_seconds: float) -> int | None:
        del timeout_seconds
        return self.exit_code


@dataclass(frozen=True, slots=True)
class _RecordedLaunch:
    argv: tuple[str, ...]
    job_dir: Path
    stderr_path: Path


class _RecordingLauncher:
    def __init__(self) -> None:
        self.launches: list[_RecordedLaunch] = []
        self.handle = _FakeHandle()

    def launch(self, argv: tuple[str, ...], *, job_dir: Path, stderr_path: Path) -> downloader_controller.WorkerHandle:
        self.launches.append(_RecordedLaunch(argv, job_dir, stderr_path))
        return self.handle


def _fixture_identity() -> model.RuntimeCompatibilityIdentity:
    return model.RuntimeCompatibilityIdentity(
        platform="macos",
        arch="arm64",
        cef_version="cef-1",
        chromium_version="chr-1",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=1,
    )


def _controller(
    tmp_path: Path,
    launcher: downloader_controller.WorkerLauncher,
    services: _FakeServices | None = None,
    *,
    identity: model.HostRequirement | None = None,
    clock: Callable[[], float] = time.time,
    monotonic: Callable[[], float] = time.monotonic,
) -> DownloaderController:
    import sys

    return DownloaderController(
        storage=DownloaderStoragePaths(
            jobs_root=tmp_path / "jobs",
            cache_root=tmp_path / "cache",
        ),
        identity=_fixture_identity() if identity is None else identity,
        python_launch=(sys.executable,),
        launcher=launcher,
        services=_FakeServices() if services is None else services,
        clock=clock,
        monotonic=monotonic,
    )


def _job_manager(
    tmp_path: Path,
    launcher: downloader_controller.WorkerLauncher,
    *,
    identity: model.RuntimeCompatibilityIdentity | None = None,
    clock: Callable[[], float] = time.time,
    monotonic: Callable[[], float] = time.monotonic,
) -> DownloaderJobManager:
    import sys

    return DownloaderJobManager(
        jobs_root=tmp_path / "jobs",
        identity=_fixture_identity() if identity is None else identity,
        python_launch=(sys.executable,),
        launcher=launcher,
        clock=clock,
        monotonic=monotonic,
    )
