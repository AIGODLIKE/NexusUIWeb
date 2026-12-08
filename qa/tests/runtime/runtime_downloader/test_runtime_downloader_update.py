from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import NoReturn

import pytest

from nexus_web.runtime.availability.package import public_runtime
from nexus_web.runtime.availability.package.install import PublicRuntimeInstallHooks
from nexus_web.runtime.availability.package.origin import (
    RuntimeOriginSource,
    RuntimePackageOrigin,
    origin_path,
    read_runtime_origin,
    write_development_runtime_origin,
    write_runtime_origin,
)
from nexus_web.runtime_downloader import compatible_update as compatible_update_module
from nexus_web.runtime_downloader import install as downloader_install_module
from nexus_web.runtime_downloader import model
from nexus_web.runtime_downloader import update_coordinator as update_coordinator_module
from nexus_web.runtime_downloader.compatible_update import (
    ConfirmedUpdateCleanupError,
    compatible_update_confirmation_committed,
    compatible_update_pending,
    confirm_compatible_update,
    recover_pending_compatible_update,
    rollback_compatible_update,
)
from nexus_web.runtime_downloader.install import InstallHooks, run_install_stage
from nexus_web.runtime_downloader.package import PackageArtifactInput, prepare_runtime_package
from nexus_web.runtime_downloader.panel import PanelModel, build_panel_model
from nexus_web.runtime_downloader.prepared_package import PackageError, PackageHooks, PreparedRuntimePackage
from nexus_web.runtime_downloader.transfer import runtime_artifact_target, source_key_for_manifest_url
from nexus_web.runtime_downloader.update_check import (
    UpdateCheckResult,
    make_check_request,
    read_check_request,
    read_check_result,
    write_check_request,
    write_check_result,
)
from qa.tests.runtime._runtime_fixtures import (
    _artifact_for,
    _controller,
    _FakeHandle,
    _FakeServices,
    _macos_zip,
    _repair_archive,
)
from qa.tests.runtime._runtime_fixtures import (
    _isolated_public_runtime_layout as _layout,
)


@pytest.fixture(autouse=True)
def isolated_update_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def runtime_root() -> Path:
        return tmp_path / "installed-runtime"

    monkeypatch.setattr(public_runtime, "user_web_runtime_root", runtime_root)


class _FreshHandleLauncher:
    def __init__(self) -> None:
        self.handles: list[_FakeHandle] = []
        self.job_dirs: list[Path] = []

    def launch(self, argv: tuple[str, ...], *, job_dir: Path, stderr_path: Path) -> _FakeHandle:
        del argv, stderr_path
        handle = _FakeHandle(pid=4200 + len(self.handles))
        self.handles.append(handle)
        self.job_dirs.append(job_dir)
        return handle


class _FailingLauncher:
    def launch(self, argv: tuple[str, ...], *, job_dir: Path, stderr_path: Path) -> _FakeHandle:
        del argv, job_dir, stderr_path
        raise OSError("worker unavailable")


def _accept_codesign(_path: Path) -> None:
    pass


def _fixed_layout(
    layout: public_runtime.PublicRuntimePackageLayout,
) -> Callable[[str, str], public_runtime.PublicRuntimePackageLayout]:
    def resolve(_platform: str, _arch: str) -> public_runtime.PublicRuntimePackageLayout:
        return layout

    return resolve


def _identity() -> model.RuntimeCompatibilityIdentity:
    from nexus_web.runtime.availability.package.macos import expected_macos_runtime_identity

    expected = expected_macos_runtime_identity()
    return model.RuntimeCompatibilityIdentity(
        platform="macos",
        arch="arm64",
        cef_version=expected.cef_version,
        chromium_version=expected.chromium_version,
        web_protocol=expected.web_protocol,
        bridge_abi=expected.bridge_abi,
    )


def _hooks() -> PackageHooks:
    return PackageHooks(check_control=lambda _stage: None, report_stage=lambda _stage: None)


def _install_hooks() -> InstallHooks:
    return InstallHooks(
        check_control=lambda _stage: None,
        report_stage=lambda _stage: None,
        report_lock_wait=lambda: None,
        report_commit_started=lambda: None,
        report_installed=lambda: None,
        sleep=lambda _seconds: None,
        monotonic=lambda: 1.0,
    )


def _online_origin(*, runtime_revision: int = 0) -> RuntimePackageOrigin:
    identity = _identity()
    return RuntimePackageOrigin(
        package_id="installed-online-runtime",
        platform=identity.platform,
        arch=identity.arch,
        cef_version=identity.cef_version,
        chromium_version=identity.chromium_version,
        web_protocol=identity.web_protocol,
        bridge_abi=identity.bridge_abi,
        source=RuntimeOriginSource.ONLINE_ZIP,
        artifact_id="installed-artifact",
        artifact_url="https://packages.test/installed.zip",
        manifest_source_key="b" * 64,
        zip_sha256="f" * 64,
        runtime_revision=runtime_revision,
        installed_at_unix_ms=1,
    )


def _fixed_online_installation(
    *, runtime_revision: int = 0
) -> Callable[[update_coordinator_module.UpdateCoordinator], tuple[None, RuntimePackageOrigin | None]]:
    return _fixed_installation(_online_origin(runtime_revision=runtime_revision))


def _fixed_installation(
    origin: RuntimePackageOrigin | None,
) -> Callable[[update_coordinator_module.UpdateCoordinator], tuple[None, RuntimePackageOrigin | None]]:
    def installed(
        _coordinator: update_coordinator_module.UpdateCoordinator,
    ) -> tuple[None, RuntimePackageOrigin | None]:
        return None, origin

    return installed


def _unversioned_origin(source: RuntimeOriginSource) -> RuntimePackageOrigin:
    return replace(
        _online_origin(),
        source=source,
        artifact_id=None,
        artifact_url=None,
        manifest_source_key=None,
        zip_sha256=None if source is RuntimeOriginSource.DEVELOPMENT else "f" * 64,
        runtime_revision=None,
    )


def _prepare_local(
    layout: public_runtime.PublicRuntimePackageLayout,
    zip_path: Path,
    *,
    job_id: str,
) -> PreparedRuntimePackage:
    return prepare_runtime_package(
        zip_path=zip_path,
        source=model.JobSource.LOCAL,
        layout=layout,
        job_id=job_id,
        identity=_identity(),
        artifact=PackageArtifactInput(),
        hooks=_hooks(),
    )


def _interrupt_mac_repair(
    layout: public_runtime.PublicRuntimePackageLayout, archive: Path, job_id: str
) -> PreparedRuntimePackage:
    class Interrupted(BaseException):
        pass

    def stop() -> None:
        raise Interrupted()

    prepared = _prepare_local(layout, archive, job_id=job_id)
    with pytest.raises(Interrupted):
        run_install_stage(
            layout=layout,
            prepared=prepared,
            transaction_id=job_id,
            confirm_start=True,
            hooks=replace(_install_hooks(), report_commit_started=stop),
        )
    return prepared


def _prepare_online(
    layout: public_runtime.PublicRuntimePackageLayout,
    zip_path: Path,
    *,
    job_id: str,
    runtime_revision: int = 1,
    artifact_id: str | None = None,
    artifact_url: str | None = None,
    nexus_web_ui_version: str = "0.1.1",
) -> tuple[PreparedRuntimePackage, model.RuntimeArtifactTarget]:
    artifact = _artifact_for(zip_path, nexus_web_ui_version=nexus_web_ui_version)
    artifact = replace(
        artifact,
        runtime_revision=runtime_revision,
        artifact_id=artifact.artifact_id if artifact_id is None else artifact_id,
        url=artifact.url if artifact_url is None else artifact_url,
    )
    prepared = prepare_runtime_package(
        zip_path=zip_path,
        source=model.JobSource.ONLINE,
        layout=layout,
        job_id=job_id,
        identity=_identity(),
        artifact=PackageArtifactInput(
            online_artifact=artifact,
            zip_sha256=artifact.sha256,
            manifest_source_key="b" * 64,
        ),
        hooks=_hooks(),
    )
    target = model.RuntimeArtifactTarget(
        artifact_id=artifact.artifact_id,
        platform=artifact.platform,
        arch=artifact.arch,
        cef_version=artifact.cef_version,
        chromium_version=artifact.chromium_version,
        web_protocol=artifact.web_protocol,
        bridge_abi=artifact.bridge_abi,
        runtime_revision=artifact.runtime_revision,
        nexus_web_ui_version=artifact.nexus_web_ui_version,
        url=artifact.url,
        size_bytes=artifact.size_bytes,
        unpacked_size_bytes=artifact.unpacked_size_bytes,
        sha256=artifact.sha256,
    )
    return prepared, target


@pytest.mark.parametrize("origin_source", ("online", "local", "development", "missing"))
def test_manifest_check_offers_locked_target_without_downloading(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    origin_source: str,
) -> None:
    origins = {
        "online": _online_origin(),
        "local": _unversioned_origin(RuntimeOriginSource.LOCAL_ZIP),
        "development": _unversioned_origin(RuntimeOriginSource.DEVELOPMENT),
        "missing": None,
    }
    monkeypatch.setattr(
        update_coordinator_module.UpdateCoordinator,
        "_current_installation",
        _fixed_installation(origins[origin_source]),
    )
    services = _FakeServices()
    services.runtime_available = True
    services.blocker_codes = ()
    launcher = _FreshHandleLauncher()
    controller = _controller(tmp_path, launcher, services, identity=_identity())

    assert controller.notify_client_bound() is True
    assert len(launcher.handles) == 1
    check_dir = launcher.job_dirs[0]
    request = read_check_request(check_dir / "request.json")
    target = model.RuntimeArtifactTarget(
        artifact_id="artifact-1",
        platform=request.identity.platform,
        arch=request.identity.arch,
        cef_version=_identity().cef_version,
        chromium_version=_identity().chromium_version,
        web_protocol=request.identity.web_protocol,
        bridge_abi=request.identity.bridge_abi,
        runtime_revision=1,
        nexus_web_ui_version="0.2.0",
        url="https://packages.test/artifact-1.zip",
        size_bytes=1234,
        unpacked_size_bytes=4567,
        sha256="a" * 64,
    )
    write_check_result(
        check_dir / "result.json",
        UpdateCheckResult(
            owner_id=request.owner_id,
            service_epoch=request.service_epoch,
            identity=request.identity,
            manifest_url=request.manifest_url,
            source_key=request.source_key,
            target=target,
            error=None,
        ),
    )
    launcher.handles[0].exit_code = 0

    controller.pump()

    assert controller.update_target == target
    view = controller.panel_state()
    assert view is not None and view.status is model.TaskStatus.UPDATE_AVAILABLE
    assert view.update_version_unknown is True
    assert len(launcher.handles) == 1
    controller.dismiss_compatible_update()
    assert controller.update_target is None


@pytest.mark.parametrize("forced", [False, True])
def test_update_card_retries_the_displayed_target_after_offline_click(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, forced: bool
) -> None:
    monkeypatch.setattr(update_coordinator_module.UpdateCoordinator, "_current_installation", _fixed_installation(None))
    services = _FakeServices()
    services.runtime_available = True
    services.blocker_codes = ()
    launcher = _FreshHandleLauncher()
    controller = _controller(tmp_path, launcher, services, identity=_identity())
    target = runtime_artifact_target(_artifact_for(_macos_zip(tmp_path)))
    assert services.manifest is not None
    key = (_identity(), source_key_for_manifest_url(services.manifest))
    assert controller._updates.accept_target(target, key=key)
    controller.notify_client_bound()

    def card() -> PanelModel:
        view = controller.panel_state()
        assert view is not None
        return build_panel_model(view, scale=1, chinese=False, measure=services.measure_panel_text)

    def click_update() -> None:
        button = next(item for item in card().buttons if item.key == "update_action")
        x, y, width, height = button.rect
        for kind in ("press", "release"):
            result = controller.panel_event(
                window_pointer=123, area_pointer=456, x=x + width / 2, y=y + height / 2, kind=kind
            )
            assert result.consumed

    services.online_allowed = False
    services.online_override = forced
    click_update()
    message = " ".join(card().status_lines)
    assert ("started offline" if forced else "Blender is offline") in message
    assert controller.update_target == target
    controller.pump()
    assert not launcher.handles and controller.active_job_id is None

    original_source = services.manifest
    services.online_allowed = True
    services.online_override = False
    services.manifest = "https://packages.test/changed.json"
    click_update()
    assert "source" in " ".join(card().status_lines)
    assert not launcher.handles and controller.active_job_id is None
    services.manifest = original_source
    controller.pump()
    assert not launcher.handles and controller.active_job_id is None
    assert "offline" not in " ".join(card().status_lines)
    click_update()
    assert controller.active_job_id is not None and len(launcher.handles) == 1
    request = model.read_job_request(model.job_paths_for(tmp_path / "jobs", controller.active_job_id).request_path)
    assert request.target == target and request.manifest_url == original_source


def test_update_card_forgets_feedback_and_press_when_offer_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(update_coordinator_module.UpdateCoordinator, "_current_installation", _fixed_installation(None))
    services = _FakeServices()
    services.runtime_available = True
    services.blocker_codes = ()
    launcher = _FreshHandleLauncher()
    controller = _controller(tmp_path, launcher, services, identity=_identity())
    first = runtime_artifact_target(_artifact_for(_macos_zip(tmp_path)))
    second = replace(first, runtime_revision=first.runtime_revision + 1, sha256="e" * 64)
    assert services.manifest is not None
    key = (_identity(), source_key_for_manifest_url(services.manifest))
    assert controller._updates.accept_target(first, key=key)
    controller.notify_client_bound()

    def pointer(key: str, kind: str) -> None:
        view = controller.panel_state()
        assert view is not None
        card = build_panel_model(view, scale=1, chinese=False, measure=services.measure_panel_text)
        rect = card.close_rect if key == "close" else next(button.rect for button in card.buttons if button.key == key)
        x, y, width, height = rect
        assert controller.panel_event(
            window_pointer=123, area_pointer=456, x=x + width / 2, y=y + height / 2, kind=kind
        ).consumed

    services.online_allowed = False
    pointer("update_action", "press")
    pointer("update_action", "release")
    pointer("update_action", "press")
    assert controller._updates.accept_target(second, key=key)
    services.online_allowed = True
    pointer("update_action", "release")
    assert not launcher.handles and controller.active_job_id is None
    services.online_allowed = False
    view = controller.panel_state()
    assert view is not None and view.error_code is None
    pointer("update_action", "press")
    pointer("update_action", "release")
    pointer("close", "press")
    pointer("close", "release")
    assert controller.update_target is None
    assert controller._updates.accept_target(second, key=key)
    controller.notify_client_bound()
    view = controller.panel_state()
    assert view is not None and view.error_code is None
    services.manifest = "https://new.test/current.json"
    services.online_allowed = True
    pointer("update_action", "press")
    pointer("update_action", "release")
    controller.pump()
    assert controller.active_job_id is None and controller.update_target is None
    assert len(launcher.handles) == 1
    check = read_check_request(launcher.job_dirs[0] / "request.json")
    assert check.manifest_url == services.manifest


def test_manifest_check_failure_stays_background_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        update_coordinator_module.UpdateCoordinator, "_current_installation", _fixed_online_installation()
    )
    services = _FakeServices()
    services.runtime_available = True
    services.blocker_codes = ()
    launcher = _FreshHandleLauncher()
    controller = _controller(tmp_path, launcher, services)
    controller.notify_client_bound()
    check_dir = launcher.job_dirs[0]
    request = read_check_request(check_dir / "request.json")
    write_check_result(
        check_dir / "result.json",
        UpdateCheckResult(
            owner_id=request.owner_id,
            service_epoch=request.service_epoch,
            identity=request.identity,
            manifest_url=request.manifest_url,
            source_key=request.source_key,
            target=None,
            error="no_package: no matching runtime artifact",
        ),
    )
    launcher.handles[0].exit_code = 1

    controller.pump()

    assert controller.update_target is None
    assert controller.panel_state() is None
    assert services.reported_errors == [
        "runtime compatible update check skipped: no_package: no matching runtime artifact"
    ]


def test_manifest_check_launch_failure_does_not_break_client_binding(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        update_coordinator_module.UpdateCoordinator, "_current_installation", _fixed_online_installation()
    )
    services = _FakeServices()
    services.runtime_available = True
    services.blocker_codes = ()
    controller = _controller(tmp_path, _FailingLauncher(), services)

    assert controller.notify_client_bound() is False
    assert controller.update_target is None
    assert services.reported_errors == ["runtime compatible update check could not start: worker unavailable"]
    assert controller.notify_client_bound() is False
    assert len(services.reported_errors) == 1


@pytest.mark.parametrize("source", (RuntimeOriginSource.LOCAL_ZIP, RuntimeOriginSource.DEVELOPMENT))
@pytest.mark.parametrize("online_allowed", (False, True))
def test_local_and_development_origins_check_updates_when_online(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    source: RuntimeOriginSource,
    online_allowed: bool,
) -> None:
    monkeypatch.setattr(
        update_coordinator_module.UpdateCoordinator,
        "_current_installation",
        _fixed_installation(_unversioned_origin(source)),
    )
    services = _FakeServices()
    services.runtime_available = True
    services.blocker_codes = ()
    services.online_allowed = online_allowed
    launcher = _FreshHandleLauncher()
    controller = _controller(tmp_path, launcher, services, identity=_identity())

    assert controller.notify_client_bound() is online_allowed
    assert len(launcher.handles) == int(online_allowed)
    assert services.reported_errors == []


def test_update_check_schema_requires_a_json_integer(tmp_path: Path) -> None:
    request = make_check_request(
        owner_id="provider",
        service_epoch=1,
        identity=_identity(),
        manifest_url="https://packages.test/current.json",
    )
    request_path = tmp_path / "request.json"
    write_check_request(request_path, request)
    result_path = tmp_path / "result.json"
    write_check_result(
        result_path,
        UpdateCheckResult(
            owner_id=request.owner_id,
            service_epoch=request.service_epoch,
            identity=request.identity,
            manifest_url=request.manifest_url,
            source_key=request.source_key,
            target=None,
            error="no package",
        ),
    )

    for path, reader in ((request_path, read_check_request), (result_path, read_check_result)):
        payload = json.loads(path.read_text(encoding="utf-8"))
        for invalid_schema in (True, 2.0):
            path.write_text(json.dumps(dict(payload, schema_version=invalid_schema)), encoding="utf-8")
            with pytest.raises(ValueError, match="schema_version"):
                reader(path)


@pytest.mark.parametrize("retry_error", [None, model.ErrorCode.NO_PACKAGE, model.ErrorCode.OFFLINE])
def test_changed_accepted_target_is_rechecked_instead_of_downloaded(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    retry_error: model.ErrorCode | None,
) -> None:
    monkeypatch.setattr(
        update_coordinator_module.UpdateCoordinator, "_current_installation", _fixed_online_installation()
    )
    services = _FakeServices()
    services.runtime_available = True
    services.blocker_codes = ()
    launcher = _FreshHandleLauncher()
    controller = _controller(tmp_path, launcher, services)
    controller.notify_client_bound()
    check_dir = launcher.job_dirs[0]
    check_request = read_check_request(check_dir / "request.json")
    assert isinstance(check_request.identity, model.RuntimeCompatibilityIdentity)
    target = model.RuntimeArtifactTarget(
        artifact_id="artifact-1",
        platform=check_request.identity.platform,
        arch=check_request.identity.arch,
        cef_version=check_request.identity.cef_version,
        chromium_version=check_request.identity.chromium_version,
        web_protocol=check_request.identity.web_protocol,
        bridge_abi=check_request.identity.bridge_abi,
        runtime_revision=1,
        nexus_web_ui_version="0.2.0",
        url="https://packages.test/artifact-1.zip",
        size_bytes=1234,
        unpacked_size_bytes=4567,
        sha256="a" * 64,
    )
    write_check_result(
        check_dir / "result.json",
        UpdateCheckResult(
            owner_id=check_request.owner_id,
            service_epoch=check_request.service_epoch,
            identity=check_request.identity,
            manifest_url=check_request.manifest_url,
            source_key=check_request.source_key,
            target=target,
            error=None,
        ),
    )
    launcher.handles[0].exit_code = 0
    controller.pump()
    assert controller.request_compatible_update() is None
    update_job = controller.active_job_id
    assert update_job is not None
    paths = model.job_paths_for(tmp_path / "jobs", update_job)
    request = model.read_job_request(paths.request_path)
    failure = model.JobState(
        sequence=1,
        status=model.TaskStatus.ERROR,
        stage=model.WorkStage.FETCH,
        source=model.JobSource.ONLINE,
        artifact_id=target.artifact_id,
        artifact_url=target.url,
        local_zip_path=None,
        downloaded_bytes=0,
        total_bytes=None,
        speed_bytes_per_second=0.0,
        prepared_dir=None,
        commit_started=False,
        error_code=model.ErrorCode.TARGET_CHANGED,
        error_message="target changed",
    )
    if retry_error is not None:
        model.write_job_state(
            paths.state_path, replace(failure, error_code=retry_error, error_message=retry_error.value), durable=True
        )
        launcher.handles[-1].exit_code = 1
        assert controller._retry_active_job()
        assert controller.active_job_id == update_job
        assert model.read_job_request(paths.request_path) == request

    model.write_job_state(paths.state_path, replace(failure, sequence=2), durable=True)
    launcher.handles[-1].exit_code = 1

    controller.pump()

    assert controller.active_job_id is None
    assert not paths.job_dir.exists()
    assert len(launcher.handles) == (3 if retry_error is None else 4)
    assert read_check_request(launcher.job_dirs[-1] / "request.json").source_key == check_request.source_key


def test_compatible_update_keeps_rollback_until_start_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    old, _old_target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "old"),
        job_id="1111111111111111",
        artifact_id="old-artifact",
        artifact_url="https://packages.test/old.zip",
        nexus_web_ui_version="0.1.0",
    )
    run_install_stage(
        layout=layout,
        prepared=old,
        transaction_id="1111111111111111",
        hooks=_install_hooks(),
    )
    old_package_id = public_runtime.read_current_pointer(layout).package_id
    new, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "new", nexus_web_ui_version="0.1.1"),
        job_id="2222222222222222",
        runtime_revision=2,
    )

    run_install_stage(
        layout=layout,
        prepared=new,
        transaction_id="2222222222222222",
        purpose=model.JobPurpose.COMPATIBLE_UPDATE,
        target=target,
        hooks=_install_hooks(),
    )

    assert public_runtime.read_current_pointer(layout).package_id == new.package_id
    assert compatible_update_pending(layout) is True
    assert not layout.version_dir(old_package_id).exists()
    assert confirm_compatible_update(layout, transaction_id="2222222222222222", expected_target=target) is True
    assert compatible_update_pending(layout) is False
    assert tuple(path.name for path in layout.versions_dir.iterdir()) == (new.package_id,)
    origin = read_runtime_origin(layout, new.package_id)
    assert origin.source is RuntimeOriginSource.ONLINE_ZIP
    assert origin.zip_sha256 == target.sha256
    assert origin.runtime_revision == target.runtime_revision


def test_installed_target_match_includes_release_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    prepared, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "online", nexus_web_ui_version="0.1.1"),
        job_id="abababababababab",
    )
    run_install_stage(
        layout=layout,
        prepared=prepared,
        transaction_id="abababababababab",
        hooks=_install_hooks(),
    )
    package_id = public_runtime.read_current_pointer(layout).package_id

    assert downloader_install_module._target_already_installed(layout, package_id, target) is True
    assert (
        downloader_install_module._target_already_installed(
            layout,
            package_id,
            replace(target, runtime_revision=target.runtime_revision + 1),
        )
        is False
    )
    assert (
        downloader_install_module._target_already_installed(
            layout,
            package_id,
            replace(target, artifact_id="different-artifact"),
        )
        is False
    )


def test_compatible_update_rejects_changed_target_metadata(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    old, _old_target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "old"),
        job_id="6767676767676767",
        artifact_id="old-artifact",
        artifact_url="https://packages.test/old.zip",
        nexus_web_ui_version="0.1.0",
    )
    run_install_stage(
        layout=layout,
        prepared=old,
        transaction_id="6767676767676767",
        hooks=_install_hooks(),
    )
    old_package_id = public_runtime.read_current_pointer(layout).package_id
    new, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "new", nexus_web_ui_version="0.1.1"),
        job_id="7878787878787878",
        runtime_revision=2,
    )

    with pytest.raises(PackageError, match="target no longer matches"):
        run_install_stage(
            layout=layout,
            prepared=new,
            transaction_id="7878787878787878",
            purpose=model.JobPurpose.COMPATIBLE_UPDATE,
            target=replace(target, artifact_id="different-artifact"),
            hooks=_install_hooks(),
        )

    assert public_runtime.read_current_pointer(layout).package_id == old_package_id
    assert compatible_update_pending(layout) is False


@pytest.mark.parametrize("current_revision", (2, 3))
def test_compatible_install_rejects_a_current_online_release_that_is_not_older(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    current_revision: int,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    current, _current_target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "current"),
        job_id="abababababababab",
        artifact_id="current-artifact",
        artifact_url="https://packages.test/current.zip",
        nexus_web_ui_version="0.1.0",
        runtime_revision=current_revision,
    )
    run_install_stage(
        layout=layout,
        prepared=current,
        transaction_id="abababababababab",
        hooks=_install_hooks(),
    )
    candidate, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "candidate", nexus_web_ui_version="0.1.1"),
        job_id="cdcdcdcdcdcdcdcd",
        runtime_revision=2,
    )

    with pytest.raises(PackageError, match="current runtime release no longer accepts"):
        run_install_stage(
            layout=layout,
            prepared=candidate,
            transaction_id="cdcdcdcdcdcdcdcd",
            purpose=model.JobPurpose.COMPATIBLE_UPDATE,
            target=target,
            hooks=_install_hooks(),
        )

    assert public_runtime.read_current_pointer(layout).package_id == current.package_id
    assert tuple(path.name for path in layout.versions_dir.iterdir()) == (current.package_id,)
    assert compatible_update_pending(layout) is False


@pytest.mark.parametrize("origin_state", ("local", "development", "missing", "malformed", "mismatched"))
@pytest.mark.parametrize("confirm", (False, True))
def test_explicit_server_install_from_unversioned_origin_preserves_transaction(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    origin_state: str,
    confirm: bool,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    local = _prepare_local(layout, _macos_zip(tmp_path / "local"), job_id="8989898989898989")
    run_install_stage(
        layout=layout,
        prepared=local,
        transaction_id="8989898989898989",
        hooks=_install_hooks(),
    )
    local_package_id = public_runtime.read_current_pointer(layout).package_id
    path = origin_path(layout, local_package_id)
    if origin_state == "development":
        write_development_runtime_origin(layout, package_id=local_package_id)
    elif origin_state == "missing":
        path.unlink()
    elif origin_state == "malformed":
        path.write_text("{}", encoding="utf-8")
    elif origin_state == "mismatched":
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["cef_version"] = "unexpected-cef"
        path.write_text(json.dumps(payload), encoding="utf-8")
    original_origin = path.read_bytes() if path.exists() else None
    online, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "online", nexus_web_ui_version="0.1.1"),
        job_id="9090909090909090",
    )

    run_install_stage(
        layout=layout,
        prepared=online,
        transaction_id="9090909090909090",
        purpose=model.JobPurpose.COMPATIBLE_UPDATE,
        target=target,
        hooks=_install_hooks(),
    )
    assert public_runtime.read_current_pointer(layout).package_id == online.package_id
    assert compatible_update_pending(layout) is True
    if confirm:
        assert confirm_compatible_update(layout, transaction_id="9090909090909090", expected_target=target) is True
        expected_id = online.package_id
        assert read_runtime_origin(layout, expected_id).source is RuntimeOriginSource.ONLINE_ZIP
        assert downloader_install_module._target_already_installed(layout, expected_id, target) is True
    else:
        assert rollback_compatible_update(layout, transaction_id="9090909090909090") is True
        expected_id = local_package_id
        assert (path.read_bytes() if path.exists() else None) == original_origin
    assert public_runtime.read_current_pointer(layout).package_id == expected_id
    assert tuple(p.name for p in layout.versions_dir.iterdir()) == (expected_id,)
    assert compatible_update_pending(layout) is False


def test_confirmation_cleanup_crash_keeps_new_runtime_and_recovers(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    old, _old_target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "old"),
        job_id="1212121212121212",
        artifact_id="old-artifact",
        artifact_url="https://packages.test/old.zip",
        nexus_web_ui_version="0.1.0",
    )
    run_install_stage(
        layout=layout,
        prepared=old,
        transaction_id="1212121212121212",
        hooks=_install_hooks(),
    )
    new, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "new", nexus_web_ui_version="0.1.1"),
        job_id="2323232323232323",
        runtime_revision=2,
    )
    run_install_stage(
        layout=layout,
        prepared=new,
        transaction_id="2323232323232323",
        purpose=model.JobPurpose.COMPATIBLE_UPDATE,
        target=target,
        hooks=_install_hooks(),
    )

    def fail_marker_cleanup(_layout: public_runtime.PublicRuntimePackageLayout) -> NoReturn:
        raise OSError("simulated cleanup crash")

    with monkeypatch.context() as confirmation_patch:
        confirmation_patch.setattr(
            compatible_update_module,
            "_remove_marker",
            fail_marker_cleanup,
        )
        with pytest.raises(ConfirmedUpdateCleanupError, match="simulated cleanup crash"):
            confirm_compatible_update(
                layout,
                transaction_id="2323232323232323",
                expected_target=target,
            )

    marker = compatible_update_module.read_compatible_update_marker(layout)
    assert marker is not None and marker.phase == "confirmed"
    assert public_runtime.read_current_pointer(layout).package_id == new.package_id
    installed_origin = read_runtime_origin(layout, new.package_id)
    write_runtime_origin(layout, replace(installed_origin, runtime_revision=target.runtime_revision + 1))
    assert not compatible_update_confirmation_committed(
        layout,
        transaction_id="2323232323232323",
        expected_target=target,
    )
    write_runtime_origin(layout, installed_origin)
    assert recover_pending_compatible_update(layout).value == "confirmed"
    assert tuple(path.name for path in layout.versions_dir.iterdir()) == (new.package_id,)
    assert compatible_update_pending(layout) is False


def test_compatible_update_marker_removal_syncs_directory_only_after_delete(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    layout.root.mkdir(parents=True)
    marker_path = compatible_update_module._marker_path(layout)
    marker_path.write_text("{}", encoding="utf-8")
    synced: list[Path] = []
    monkeypatch.setattr(compatible_update_module, "fsync_directory", synced.append)

    compatible_update_module._remove_marker(layout)
    compatible_update_module._remove_marker(layout)

    assert synced == [layout.root]


def test_matching_concurrent_job_can_confirm_the_same_installed_target(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    old, _old_target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "old"),
        job_id="3434343434343434",
        artifact_id="old-artifact",
        artifact_url="https://packages.test/old.zip",
        nexus_web_ui_version="0.1.0",
    )
    run_install_stage(
        layout=layout,
        prepared=old,
        transaction_id="3434343434343434",
        hooks=_install_hooks(),
    )
    new, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "new", nexus_web_ui_version="0.1.1"),
        job_id="4545454545454545",
        runtime_revision=2,
    )
    run_install_stage(
        layout=layout,
        prepared=new,
        transaction_id="4545454545454545",
        purpose=model.JobPurpose.COMPATIBLE_UPDATE,
        target=target,
        hooks=_install_hooks(),
    )

    def fail_marker_cleanup(_layout: public_runtime.PublicRuntimePackageLayout) -> NoReturn:
        raise OSError("simulated concurrent cleanup crash")

    with monkeypatch.context() as confirmation_patch:
        confirmation_patch.setattr(compatible_update_module, "_remove_marker", fail_marker_cleanup)
        with pytest.raises(ConfirmedUpdateCleanupError, match="simulated concurrent cleanup crash"):
            confirm_compatible_update(
                layout,
                transaction_id="5656565656565656",
                expected_target=target,
            )

    assert compatible_update_confirmation_committed(
        layout,
        transaction_id="5656565656565656",
        expected_target=target,
    )
    assert recover_pending_compatible_update(layout).value == "confirmed"
    assert compatible_update_pending(layout) is False
    assert public_runtime.read_current_pointer(layout).package_id == new.package_id


def test_failed_or_interrupted_compatible_update_restores_previous_runtime(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    old, _old_target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "old"),
        job_id="3333333333333333",
        artifact_id="old-artifact",
        artifact_url="https://packages.test/old.zip",
        nexus_web_ui_version="0.1.0",
    )
    run_install_stage(
        layout=layout,
        prepared=old,
        transaction_id="3333333333333333",
        hooks=_install_hooks(),
    )
    old_package_id = public_runtime.read_current_pointer(layout).package_id
    new, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "new", nexus_web_ui_version="0.1.1"),
        job_id="4444444444444444",
        runtime_revision=2,
    )
    run_install_stage(
        layout=layout,
        prepared=new,
        transaction_id="4444444444444444",
        purpose=model.JobPurpose.COMPATIBLE_UPDATE,
        target=target,
        hooks=_install_hooks(),
    )

    assert rollback_compatible_update(layout, transaction_id="4444444444444444") is True
    assert public_runtime.read_current_pointer(layout).package_id == old_package_id
    assert tuple(path.name for path in layout.versions_dir.iterdir()) == (old_package_id,)
    assert compatible_update_pending(layout) is False
    assert recover_pending_compatible_update(layout).value == "none"


def test_interrupted_mac_repair_can_reinstall_the_same_archive(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(downloader_install_module, "_verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    archive = _macos_zip(tmp_path / "local")
    original = _prepare_local(layout, archive, job_id="1111111111111111")
    run_install_stage(layout=layout, prepared=original, transaction_id="1111111111111111", hooks=_install_hooks())
    layout.version_dir(original.package_id).rename(tmp_path / "missing-version")
    previous = layout.current_pointer_path.read_bytes()

    interrupted = _interrupt_mac_repair(layout, archive, "2222222222222222")
    assert recover_pending_compatible_update(layout) is compatible_update_module.CompatibleUpdateRecovery.ROLLED_BACK
    assert layout.current_pointer_path.read_bytes() == previous
    assert not interrupted.staging_path.exists()
    retry_id = "3333333333333333"
    retry = _prepare_local(layout, archive, job_id=retry_id)
    run_install_stage(
        layout=layout, prepared=retry, transaction_id=retry_id, confirm_start=True, hooks=_install_hooks()
    )
    assert confirm_compatible_update(layout, transaction_id=retry_id)
    resolution = public_runtime.resolve_current_runtime_package(layout)
    assert resolution.package_id == retry.package_id and resolution.status.value == "available"
    assert tuple(layout.versions_dir.iterdir()) == (layout.version_dir(retry.package_id),)
    assert not (layout.root / "rollback").exists()
    assert not compatible_update_pending(layout)


@pytest.mark.parametrize("replacement", ("other_version", "same_id_changed_record", "invalid", "removed"))
def test_mac_repair_preserves_a_changed_pointer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, replacement: str
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    public_runtime.atomic_write_json(
        layout.current_pointer_path, {"schema_version": 1, "package_id": "missing-version"}
    )
    original = layout.current_pointer_path.read_bytes()
    job_id = "2222222222222222"
    interrupted = _interrupt_mac_repair(layout, _macos_zip(tmp_path / "local"), job_id)
    marker = compatible_update_module.read_compatible_update_marker(layout)
    assert marker is not None and marker.phase == "prepared"
    pending = layout.install_pending_path.read_bytes()
    if replacement == "other_version":
        public_runtime.atomic_write_json(
            layout.current_pointer_path, {"schema_version": 1, "package_id": "different-version"}
        )
    elif replacement == "same_id_changed_record":
        layout.current_pointer_path.write_bytes(original + b" ")
    elif replacement == "invalid":
        layout.current_pointer_path.write_bytes(b"changed and unreadable")
    else:
        layout.current_pointer_path.unlink()
    changed = layout.current_pointer_path.read_bytes() if layout.current_pointer_path.exists() else None

    with pytest.raises(compatible_update_module.PublicRuntimeInstallError, match="third current"):
        recover_pending_compatible_update(layout)

    assert compatible_update_module.read_compatible_update_marker(layout) == marker
    assert layout.install_pending_path.read_bytes() == pending
    assert interrupted.staging_path.is_dir()
    snapshot = compatible_update_module.rollback_transaction_path(layout, job_id)
    assert (snapshot / "current-pointer.json").read_bytes() == original
    if changed is None:
        assert not layout.current_pointer_path.exists()
    else:
        assert layout.current_pointer_path.read_bytes() == changed


def test_missing_origin_record_does_not_break_runtime_availability(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    prepared = _prepare_local(layout, _macos_zip(tmp_path / "runtime"), job_id="5555555555555555")
    run_install_stage(
        layout=layout,
        prepared=prepared,
        transaction_id="5555555555555555",
        hooks=_install_hooks(),
    )
    package_id = public_runtime.read_current_pointer(layout).package_id
    origin_path(layout, package_id).unlink()

    resolution = public_runtime.resolve_current_runtime_package(layout)

    assert resolution.package_id == package_id
    assert resolution.status.value == "available"


@pytest.mark.parametrize("origin_state", ("mismatched", "missing", "malformed"))
def test_unavailable_origin_does_not_silence_manifest_check(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    origin_state: str,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    prepared, _target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "online", nexus_web_ui_version="0.1.1"),
        job_id="cdcdcdcdcdcdcdcd",
    )
    run_install_stage(
        layout=layout,
        prepared=prepared,
        transaction_id="cdcdcdcdcdcdcdcd",
        hooks=_install_hooks(),
    )
    package_id = public_runtime.read_current_pointer(layout).package_id
    path = origin_path(layout, package_id)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["cef_version"] = "unexpected-cef"
    path.write_text(json.dumps(payload), encoding="utf-8")
    if origin_state == "missing":
        path.unlink()
    elif origin_state == "malformed":
        path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(update_coordinator_module, "public_runtime_layout", _fixed_layout(layout))
    services = _FakeServices()
    services.runtime_available = True
    services.blocker_codes = ()
    launcher = _FreshHandleLauncher()
    controller = _controller(tmp_path, launcher, services, identity=_identity())

    assert controller.notify_client_bound() is True
    assert len(launcher.handles) == 1
    assert controller._updates.accept_target(_target, key=(_identity(), "b" * 64)) is True
    assert controller._updates.version_unknown is True


def test_legacy_online_origin_maps_to_revision_zero(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    prepared, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "legacy-origin", nexus_web_ui_version="0.1.1"),
        job_id="eeeeeeeeeeeeeeee",
    )
    run_install_stage(
        layout=layout,
        prepared=prepared,
        transaction_id="eeeeeeeeeeeeeeee",
        hooks=_install_hooks(),
    )
    package_id = public_runtime.read_current_pointer(layout).package_id
    path = origin_path(layout, package_id)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["schema_version"] = 1
    del payload["runtime_revision"]
    path.write_text(json.dumps(payload), encoding="utf-8")

    origin = read_runtime_origin(layout, package_id)

    assert origin.source is RuntimeOriginSource.ONLINE_ZIP
    assert origin.runtime_revision == 0

    monkeypatch.setattr(update_coordinator_module, "public_runtime_layout", _fixed_layout(layout))
    controller = _controller(tmp_path, _FreshHandleLauncher(), _FakeServices(), identity=_identity())
    assert controller._updates.accept_target(target, key=(_identity(), "c" * 64)) is False

    promoted = read_runtime_origin(layout, package_id)
    assert promoted.runtime_revision == 1
    assert promoted.manifest_source_key == "c" * 64


def test_origin_comparison_skips_same_sha_and_rejects_reused_artifact_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    prepared, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "online", nexus_web_ui_version="0.1.1"),
        job_id="8888888888888888",
    )
    run_install_stage(
        layout=layout,
        prepared=prepared,
        transaction_id="8888888888888888",
        hooks=_install_hooks(),
    )
    monkeypatch.setattr(update_coordinator_module, "public_runtime_layout", _fixed_layout(layout))
    services = _FakeServices()
    controller = _controller(tmp_path, _FreshHandleLauncher(), services, identity=_identity())

    controller._updates.accept_target(target, key=(_identity(), "b" * 64))
    assert controller.update_target is None

    controller._updates.accept_target(
        replace(target, sha256="f" * 64),
        key=(_identity(), "b" * 64),
    )
    assert controller.update_target is None
    assert services.reported_errors == [
        "runtime manifest reused an immutable artifact identity with a different SHA-256"
    ]


def test_same_artifact_cannot_advance_an_established_revision(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        update_coordinator_module.UpdateCoordinator,
        "_current_installation",
        _fixed_online_installation(runtime_revision=1),
    )
    services = _FakeServices()
    controller = _controller(tmp_path, _FreshHandleLauncher(), services, identity=_identity())
    _prepared, target = _prepare_online(
        _layout(monkeypatch, tmp_path),
        _macos_zip(tmp_path / "target", nexus_web_ui_version="0.1.1"),
        job_id="ffffffffffffffff",
    )
    unchanged = replace(
        target,
        artifact_id="installed-artifact",
        url="https://packages.test/installed.zip",
        sha256="f" * 64,
        runtime_revision=2,
    )

    assert controller._updates.accept_target(unchanged, key=(_identity(), "b" * 64)) is False
    assert controller.update_target is None
    assert services.reported_errors == ["runtime manifest advanced the release revision without changing the artifact"]


@pytest.mark.parametrize("same_zip", (False, True))
def test_local_origin_offers_server_package_only_when_zip_differs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    same_zip: bool,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    local_zip = _macos_zip(tmp_path / "local")
    local = _prepare_local(layout, local_zip, job_id="9999999999999999")
    run_install_stage(
        layout=layout,
        prepared=local,
        transaction_id="9999999999999999",
        hooks=_install_hooks(),
    )
    _online, target = _prepare_online(
        layout,
        local_zip if same_zip else _macos_zip(tmp_path / "server", nexus_web_ui_version="0.1.1"),
        job_id="aaaaaaaaaaaaaaaa",
        nexus_web_ui_version="0.1.0" if same_zip else "0.1.1",
    )
    monkeypatch.setattr(update_coordinator_module, "public_runtime_layout", _fixed_layout(layout))
    controller = _controller(tmp_path, _FreshHandleLauncher(), _FakeServices(), identity=_identity())

    assert controller._updates.accept_target(target, key=(_identity(), "b" * 64)) is not same_zip
    if same_zip:
        assert controller.update_target is None
        assert downloader_install_module._target_already_installed(layout, local.package_id, target) is True
        run_install_stage(
            layout=layout,
            prepared=_online,
            transaction_id="aaaaaaaaaaaaaaaa",
            purpose=model.JobPurpose.COMPATIBLE_UPDATE,
            target=target,
            hooks=_install_hooks(),
        )
        assert public_runtime.read_current_pointer(layout).package_id == local.package_id
        assert not _online.staging_path.exists()
        assert compatible_update_pending(layout) is False
        assert read_runtime_origin(layout, local.package_id).source is RuntimeOriginSource.LOCAL_ZIP
    else:
        assert controller.update_target == target
        assert controller._updates.version_unknown is True
        assert public_runtime.read_current_pointer(layout).package_id == local.package_id


def test_development_origin_offers_server_package_without_claiming_newer_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    local = _prepare_local(layout, _macos_zip(tmp_path / "local"), job_id="bbbbbbbbbbbbbbbb")
    run_install_stage(
        layout=layout,
        prepared=local,
        transaction_id="bbbbbbbbbbbbbbbb",
        hooks=_install_hooks(),
    )
    package_id = public_runtime.read_current_pointer(layout).package_id
    write_development_runtime_origin(layout, package_id=package_id)
    path = origin_path(layout, package_id)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["schema_version"] = 1
    del payload["runtime_revision"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    legacy_origin = read_runtime_origin(layout, package_id)
    assert legacy_origin.source is RuntimeOriginSource.DEVELOPMENT
    assert legacy_origin.runtime_revision is None
    _online, target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "server", nexus_web_ui_version="0.1.1"),
        job_id="cccccccccccccccc",
    )
    monkeypatch.setattr(update_coordinator_module, "public_runtime_layout", _fixed_layout(layout))
    controller = _controller(tmp_path, _FreshHandleLauncher(), _FakeServices(), identity=_identity())

    controller._updates.accept_target(target, key=(_identity(), "b" * 64))

    assert controller.update_target == target
    assert controller._updates.version_unknown is True


def test_online_origin_only_offers_strictly_higher_runtime_revision(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        update_coordinator_module.UpdateCoordinator,
        "_current_installation",
        _fixed_online_installation(runtime_revision=4),
    )
    services = _FakeServices()
    controller = _controller(tmp_path, _FreshHandleLauncher(), services, identity=_identity())
    _prepared, target = _prepare_online(
        _layout(monkeypatch, tmp_path),
        _macos_zip(tmp_path / "target", nexus_web_ui_version="0.1.1"),
        job_id="dddddddddddddddd",
    )
    changed = replace(
        target,
        artifact_id="new-artifact",
        url="https://packages.test/new-artifact.zip",
        sha256="e" * 64,
    )

    assert controller._updates.accept_target(replace(changed, runtime_revision=3), key=(_identity(), "b" * 64)) is False
    assert controller._updates.accept_target(replace(changed, runtime_revision=4), key=(_identity(), "b" * 64)) is False
    assert controller._updates.accept_target(replace(changed, runtime_revision=5), key=(_identity(), "b" * 64)) is True

    assert controller.update_target == replace(changed, runtime_revision=5)
    assert services.reported_errors == [
        "runtime manifest attempted to roll back the current release revision",
        "runtime manifest reused a release revision for a different artifact",
    ]


@pytest.mark.parametrize(
    "checkpoint",
    ("after_old_stashed", "after_new_published", "after_pointer_switched", "after_switched_marker"),
)
def test_every_compatible_update_file_crash_point_restores_old_runtime(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    checkpoint: str,
) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._verify_macos_codesign", _accept_codesign)
    layout = _layout(monkeypatch, tmp_path)
    old, _old_target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "old"),
        job_id="6666666666666666",
        artifact_id="old-artifact",
        artifact_url="https://packages.test/old.zip",
        nexus_web_ui_version="0.1.0",
    )
    run_install_stage(
        layout=layout,
        prepared=old,
        transaction_id="6666666666666666",
        hooks=_install_hooks(),
    )
    old_package_id = public_runtime.read_current_pointer(layout).package_id
    new, _target = _prepare_online(
        layout,
        _macos_zip(tmp_path / "new", nexus_web_ui_version="0.1.1"),
        job_id="7777777777777777",
        runtime_revision=2,
    )

    class SimulatedCrash(BaseException):
        pass

    if checkpoint in {"after_old_stashed", "after_switched_marker"}:
        original_write_marker = compatible_update_module._write_marker

        def crash_at_marker(
            marker_layout: public_runtime.PublicRuntimePackageLayout,
            marker: compatible_update_module.CompatibleUpdateMarker,
        ) -> None:
            if checkpoint == "after_old_stashed" and marker.phase == "old_stashed":
                raise SimulatedCrash
            original_write_marker(marker_layout, marker)
            if checkpoint == "after_switched_marker" and marker.phase == "switched":
                raise SimulatedCrash

        monkeypatch.setattr(compatible_update_module, "_write_marker", crash_at_marker)
    elif checkpoint == "after_new_published":
        original_publish = compatible_update_module.publish_prepared_runtime_package

        def crash_after_publish(
            *,
            layout: public_runtime.PublicRuntimePackageLayout,
            staging_path: Path,
            install_id: str,
            package_id: str | None = None,
            runtime_version: str = "local",
            validate_staged_package: Callable[[Path], bool] | None = None,
            prepare_published_package: Callable[[Path], None] | None = None,
            prepare_version_metadata: Callable[[Path], None] | None = None,
            remove_unpublished_on_failure: bool = True,
            remove_staging_on_failure: bool = False,
        ) -> NoReturn:
            original_publish(
                layout=layout,
                staging_path=staging_path,
                install_id=install_id,
                package_id=package_id,
                runtime_version=runtime_version,
                validate_staged_package=validate_staged_package,
                prepare_published_package=prepare_published_package,
                prepare_version_metadata=prepare_version_metadata,
                remove_unpublished_on_failure=remove_unpublished_on_failure,
                remove_staging_on_failure=remove_staging_on_failure,
            )
            raise SimulatedCrash

        monkeypatch.setattr(compatible_update_module, "publish_prepared_runtime_package", crash_after_publish)
    else:
        original_write_pointer = compatible_update_module.write_current_pointer

        def crash_after_pointer(
            pointer_layout: public_runtime.PublicRuntimePackageLayout,
            package_id: str,
        ) -> None:
            original_write_pointer(pointer_layout, package_id)
            if package_id == new.package_id:
                raise SimulatedCrash

        monkeypatch.setattr(compatible_update_module, "write_current_pointer", crash_after_pointer)

    with pytest.raises(SimulatedCrash):
        compatible_update_module.commit_compatible_update(
            layout=layout,
            staging_path=new.staging_path,
            transaction_id="7777777777777777",
            package_id=new.package_id,
            install_id="7777777777777777",
            hooks=PublicRuntimeInstallHooks(),
        )

    assert recover_pending_compatible_update(layout).value == "rolled_back"
    assert public_runtime.read_current_pointer(layout).package_id == old_package_id
    assert tuple(path.name for path in layout.versions_dir.iterdir()) == (old_package_id,)
    assert compatible_update_pending(layout) is False


@pytest.mark.parametrize("source", (RuntimeOriginSource.LOCAL_ZIP, RuntimeOriginSource.ONLINE_ZIP))
@pytest.mark.parametrize(("available", "offered"), (("0.2.0", False), ("0.2.1", False), ("0.2.2", True), (None, False)))
def test_component_release_prevents_downgrade_for_every_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, source: RuntimeOriginSource, available: str | None, offered: bool
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    monkeypatch.setattr(downloader_install_module, "_verify_macos_codesign", _accept_codesign)
    original = _repair_archive(tmp_path / "original", layout, "0.2.1")
    prepared = _prepare_local(layout, original, job_id="0123456789abcdef")
    run_install_stage(layout=layout, prepared=prepared, transaction_id="0123456789abcdef", hooks=_install_hooks())
    origin = read_runtime_origin(layout, prepared.package_id)
    if source is RuntimeOriginSource.ONLINE_ZIP:
        origin = replace(
            _online_origin(runtime_revision=2), package_id=prepared.package_id, zip_sha256=origin.zip_sha256
        )
        write_runtime_origin(layout, origin)
    target = runtime_artifact_target(_artifact_for(_macos_zip(tmp_path / "target")))
    target = replace(target, runtime_revision=3, runtime_release_version=available)
    controller = _controller(tmp_path, _FreshHandleLauncher(), _FakeServices(), identity=_identity())
    assert controller._updates.accept_target(target, key=(_identity(), "b" * 64)) is offered
    assert downloader_install_module._current_accepts_compatible_update(layout, origin.package_id, target) is offered
    if offered:
        assert controller._updates.version_unknown is False


@pytest.mark.parametrize("platform", ("macos", "windows"))
def test_unverified_release_cannot_offer_accept_or_confirm_an_update(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str
) -> None:
    from nexus_web.runtime.availability.package.metadata import runtime_release_relative_path
    from nexus_web.runtime_downloader.selection import installed_runtime_matches_target
    from nexus_web.runtime_downloader.update_model import compatibility_identity
    from qa.tests.runtime._runtime_fixtures import _windows_zip

    _layout(monkeypatch, tmp_path)
    archive = _macos_zip(tmp_path / "target") if platform == "macos" else _windows_zip(tmp_path / "target")
    target = runtime_artifact_target(_artifact_for(archive, platform=platform))
    identity = compatibility_identity(target)
    store = update_coordinator_module.public_runtime_layout(platform, identity.arch)
    monkeypatch.setattr(downloader_install_module, "_verify_macos_codesign", _accept_codesign)
    prepared = prepare_runtime_package(
        zip_path=_repair_archive(tmp_path / "original", store, "0.2.23"),
        source=model.JobSource.LOCAL,
        layout=store,
        job_id="0123456789abcdef",
        identity=identity,
        artifact=PackageArtifactInput(),
        hooks=_hooks(),
    )
    run_install_stage(layout=store, prepared=prepared, transaction_id="0123456789abcdef", hooks=_install_hooks())
    origin = read_runtime_origin(store, prepared.package_id)
    controller = _controller(tmp_path, _FreshHandleLauncher(), _FakeServices(), identity=identity)
    key = (identity, "b" * 64)
    assert controller._updates.accept_target(replace(target, runtime_release_version="0.2.24"), key=key)
    release = store.package_root(prepared.package_id) / runtime_release_relative_path(platform)
    release.write_text('{"schema_version": 1, "version": "0.2.1"}', encoding="utf-8")
    older = replace(target, runtime_release_version="0.2.22")
    assert not controller._updates.accept_target(older, key=key)
    assert controller.update_target is None
    assert not downloader_install_module._current_accepts_compatible_update(store, prepared.package_id, older)
    assert origin.zip_sha256 is not None
    for number in ("0.2.1", None):
        same_zip = replace(target, sha256=origin.zip_sha256, runtime_release_version=number)
        assert not installed_runtime_matches_target(store, origin, same_zip)


@pytest.mark.parametrize("platform", ("macos", "windows"))
def test_usage_lease_never_confirms_an_unfinished_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str
) -> None:
    layout = replace(_layout(monkeypatch, tmp_path), platform_name=platform)
    marker = compatible_update_module.CompatibleUpdateMarker("1212121212121212", "old", "new", "switched")
    compatible_update_module._write_marker(layout, marker)
    original = (layout.root / "update_pending.json").read_bytes()

    def in_use(_layout: public_runtime.PublicRuntimePackageLayout) -> bool:
        return True

    monkeypatch.setattr(compatible_update_module, "runtime_package_in_use", in_use)
    with pytest.raises(compatible_update_module.PublicRuntimeInstallError, match="explicit startup"):
        recover_pending_compatible_update(layout)
    assert (layout.root / "update_pending.json").read_bytes() == original


@pytest.mark.parametrize(
    "field,value", (("old_package_id", "candidate"), ("schema_version", True), ("schema_version", 1.0))
)
def test_inconsistent_recovery_marker_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, field: str, value: str | bool | float
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    marker = compatible_update_module.CompatibleUpdateMarker("2222222222222222", "original", "candidate", "rolled_back")
    compatible_update_module._write_marker(layout, marker)
    path = layout.root / compatible_update_module.UPDATE_PENDING_FILENAME
    payload = json.loads(path.read_text())
    payload[field] = value
    path.write_text(json.dumps(payload))
    with pytest.raises(compatible_update_module.PublicRuntimeInstallError):
        compatible_update_module.read_compatible_update_marker(layout)


def test_rollback_refuses_a_third_current_target_before_mutating(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    third = "nexus-web-ui-runtime-macos-arm64-third"
    layout.package_root(third).mkdir(parents=True)
    public_runtime.write_ready_sentinel(layout, third)
    public_runtime.write_current_pointer(layout, third)
    marker = compatible_update_module.CompatibleUpdateMarker("3434343434343434", "old", "new", "switched")
    compatible_update_module._write_marker(layout, marker)
    original = (layout.root / "update_pending.json").read_bytes()
    with pytest.raises(compatible_update_module.PublicRuntimeInstallError, match="third current"):
        recover_pending_compatible_update(layout)
    assert public_runtime.read_current_pointer(layout).package_id == third
    assert (layout.root / "update_pending.json").read_bytes() == original
