"""Main-process application flow for runtime downloader jobs and panels."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from .controller_contracts import (
    RUNTIME_PACKAGE_REPAIR_BLOCKER_CODES,
    DownloaderError,
    InstallGate,
    JobBusyError,
    JobNotFoundError,
    RuntimeServiceGateway,
)
from .download_cache import artifact_download_cache_present, clear_artifact_download_cache
from .install_orchestration import InstallOrchestrator
from .job_manager import DownloaderJobManager
from .job_runtime import (
    DownloaderOnlineState,
    DownloaderPumpResult,
    DownloaderStoragePaths,
    DownloaderTrigger,
    JobRecoveryScan,
    JobSnapshot,
    PanelEventResult,
    RecoveredJob,
    SubprocessWorkerLauncher,
    WorkerHandle,
    WorkerLauncher,
)
from .model import (
    ErrorCode,
    HostRequirement,
    JobPurpose,
    JobSource,
    RuntimeArtifactTarget,
    TaskStatus,
    WorkStage,
)
from .panel import PanelState, panel_refresh_interval_seconds
from .panel_session import PanelSession
from .recovery import DownloaderRecovery
from .transactions import local_recovery_material
from .update_coordinator import UpdateCoordinator


class DownloaderController:
    """Coordinate downloader use cases for one Blender main-process session."""

    def __init__(
        self,
        *,
        storage: DownloaderStoragePaths,
        identity: HostRequirement,
        python_launch: tuple[str, ...],
        launcher: WorkerLauncher,
        services: RuntimeServiceGateway,
        clock: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cache_root = storage.cache_root
        self._services = services
        self._confirm_start = identity.platform == "macos"
        self._jobs = DownloaderJobManager(
            jobs_root=storage.jobs_root,
            identity=identity,
            python_launch=python_launch,
            launcher=launcher,
            clock=clock,
            monotonic=monotonic,
        )
        self._active_job_id: str | None = None
        self._prompt_pending = False
        self._panel_target_pending = False
        self._startup_prompt_consumed = False
        self._binding_observed = False
        self._prompt_error: tuple[ErrorCode, str] | None = None
        self._prompt_offline_override = False
        self._install_orchestrator = InstallOrchestrator(
            jobs=self._jobs,
            identity=identity,
            services=services,
        )
        self._recovery = DownloaderRecovery(
            jobs=self._jobs,
            install=self._install_orchestrator,
            services=services,
        )
        self._updates = UpdateCoordinator(
            cache_root=self._cache_root,
            identity=identity,
            python_launch=python_launch,
            launcher=launcher,
            services=services,
        )
        self._panel_session = PanelSession(self, services=services, monotonic=monotonic)

    @property
    def active_job_id(self) -> str | None:
        """Return the single active job tracked by this controller."""

        return self._active_job_id

    @property
    def prompt_error(self) -> tuple[ErrorCode, str] | None:
        """Return the last pre-job prompt error (offline or no manifest)."""

        return self._prompt_error

    @property
    def prompt_offline_override(self) -> bool:
        """Return whether the offline prompt comes from a command-line override."""

        return self._prompt_offline_override

    @property
    def update_target(self) -> RuntimeArtifactTarget | None:
        """Return the compatible server target currently offered to the user."""

        return self._updates.target

    def prepare_recovery(self) -> None:
        """Defer disk-job recovery to the first pump after activation commits."""

        self._recovery.prepare()

    def notify_client_bound(self) -> bool:
        """Wake the downloader after a plugin successfully binds to Nexus Web."""

        if not self._services.has_active_plugin_bindings():
            return False
        self._binding_observed = True
        self._panel_target_pending = True
        if self._updates.start_if_ready(
            binding_observed=self._binding_observed,
            active_job_id=self._active_job_id,
        ):
            self._panel_target_pending = True
        self._panel_session.refresh_for_bindings()
        return self.has_active_work()

    def notify_runtime_package_required(self) -> bool:
        """Re-arm the card after a later event confirms package repair is required."""

        if not self._services.has_active_plugin_bindings() or not self._runtime_package_repair_required():
            return False
        self._binding_observed = True
        self._startup_prompt_consumed = False
        self._panel_target_pending = True
        self._panel_session.reopen_for_runtime_requirement()
        self._panel_session.refresh_for_bindings()
        return self.has_active_work()

    def resume_after_file_load(self) -> bool:
        """Rebind the card on the next pump and finish any interrupted handoff."""

        self._panel_session.clear_area()
        # Even a hidden job whose worker just exited needs a final service handoff.
        return self.notify_runtime_package_required() or self._active_job_id is not None or self.has_active_work()

    def panel_state(self) -> PanelState | None:
        """Return the effective panel view, or None when no card should show."""

        return self._panel_session.state()

    def panel_event(self, *, window_pointer: int, area_pointer: int, x: float, y: float, kind: str) -> PanelEventResult:
        """Handle one mouse event inside the card; returns the consumption result."""

        return self._panel_session.event(window_pointer=window_pointer, area_pointer=area_pointer, x=x, y=y, kind=kind)

    def request_download(self) -> ErrorCode | None:
        """Create the online job and start the worker after the download click."""

        candidate = self._jobs.scan().resume_candidate
        if candidate is not None and candidate.request.source is JobSource.ONLINE:
            if local_recovery_material(candidate.request, self._jobs._paths(candidate.job_id)):
                self._adopt_job(candidate.job_id)
                self._start_worker(candidate.job_id, offline_recovery=not self._services.online_state().allowed)
                self._prompt_error = None
                return None
        online = self._services.online_state()
        if not online.allowed:
            self._prompt_error = (ErrorCode.OFFLINE, "online access is disabled")
            self._prompt_offline_override = online.override_forced
            return ErrorCode.OFFLINE
        manifest_url = self._services.manifest_url()
        if manifest_url is None:
            self._prompt_error = (ErrorCode.NO_PACKAGE, "no runtime manifest URL is configured")
            return ErrorCode.NO_PACKAGE
        return self._begin_request(JobSource.ONLINE, manifest_url=manifest_url)

    def request_local_install(self, zip_path: Path) -> ErrorCode | None:
        """Create the local job and start the worker after a ZIP was chosen."""

        candidate = self._jobs.scan().resume_candidate
        if candidate is not None:
            handoff_rejected = (
                self._install_orchestrator.service_failure_reason(candidate.job_id) == "legacy_runtime_mismatch"
            )
            if candidate.request.local_zip_path == str(zip_path) and not (
                candidate.selection_rejected or handoff_rejected
            ):
                self._adopt_job(candidate.job_id)
                self._start_worker(candidate.job_id, offline_recovery=True)
                self._prompt_error = None
                return None
            if self.active_job_id is None and candidate.failed_before_commit:
                self._adopt_job(candidate.job_id)
        return self._begin_request(JobSource.LOCAL, zip_path=zip_path)

    def request_compatible_update(self) -> ErrorCode | None:
        """Start the immutable target currently displayed by the update card."""

        target = self._updates.target
        if target is None:
            return ErrorCode.NO_PACKAGE
        manifest_url = self._services.manifest_url()
        error = self._updates.check_start(manifest_url)
        if error is not None:
            return error
        assert manifest_url is not None
        error = self._begin_request(JobSource.ONLINE, manifest_url=manifest_url, target=target)
        if error is None:
            self._updates.clear_offer()
        return error

    def _begin_request(
        self,
        source: JobSource,
        *,
        manifest_url: str | None = None,
        zip_path: Path | None = None,
        target: RuntimeArtifactTarget | None = None,
    ) -> ErrorCode | None:
        try:
            superseded = self._superseded_active_job_id()
            job_id = self._jobs.create(
                source=source,
                manifest_url=manifest_url,
                local_zip_path=zip_path,
                supersedes_job_id=superseded,
                purpose=JobPurpose.COMPATIBLE_UPDATE if target is not None else JobPurpose.REPAIR,
                target=target,
                confirm_start=self._confirm_start,
            )
            self._adopt_created_job(job_id, superseded_job_id=superseded)
            self._start_worker(job_id)
        except JobBusyError as exc:
            if self.active_job_id is None and not self._services.has_active_web_sessions():
                self._services.stop_helper()
            self._prompt_error = (ErrorCode.IN_USE, str(exc))
            return ErrorCode.IN_USE
        self._prompt_error = None
        self._prompt_offline_override = False
        return None

    def dismiss_compatible_update(self) -> None:
        """Suppress this check key until the next Blender process."""

        self._updates.dismiss()
        self._panel_session.refresh_for_bindings()

    def download_cache_present(self) -> bool:
        """Return whether the runtime downloader currently has cached files."""

        return artifact_download_cache_present(self._cache_root)

    def clear_download_cache(self) -> bool:
        """Clear the runtime-download cache when no worker is using it."""

        try:
            self._jobs.assert_no_running_jobs()
            return clear_artifact_download_cache(self._cache_root)
        except (DownloaderError, OSError) as exc:
            self._services.report_error(f"runtime download cache cleanup failed: {exc}")
            return False

    def pump(self) -> DownloaderPumpResult:
        """Poll the active job, finish service handoffs, and report timer needs."""

        recovered_job_id = self._recovery.pump(active_job_id=self._active_job_id)
        if recovered_job_id is not None and self._active_job_id is None:
            self._adopt_job(recovered_job_id)
        if self._updates.pump(
            binding_observed=self._binding_observed,
            active_job_id=self._active_job_id,
        ):
            self._panel_target_pending = True
        self._panel_session.refresh_for_bindings()
        job_id = self._active_job_id
        if job_id is None:
            return DownloaderPumpResult(
                keep_timer=self.has_active_work(),
                interval_seconds=0.5,
            )
        try:
            snapshot = self._job_snapshot(job_id)
        except JobNotFoundError:
            self._active_job_id = None
            self._panel_session.refresh_for_bindings()
            return DownloaderPumpResult(keep_timer=self.has_active_work(), interval_seconds=0.5)
        self._pump_active_job(job_id, snapshot)
        interval_seconds = panel_refresh_interval_seconds(
            drawing=self._panel_session.drawing,
            worker_alive=snapshot.worker_alive,
            status=snapshot.status,
            stage=snapshot.stage,
            total_bytes=snapshot.total_bytes,
        )
        return DownloaderPumpResult(
            keep_timer=self.has_active_work(),
            interval_seconds=interval_seconds,
        )

    def _pump_active_job(self, job_id: str, snapshot: JobSnapshot) -> None:
        if snapshot.worker_alive:
            if snapshot.status is TaskStatus.WAITING and snapshot.stage is WorkStage.NONE:
                self.allow_install_when_ready(job_id)
            return
        if snapshot.status is TaskStatus.DONE:
            self.finalize_service_start(job_id)
            return
        self.reconcile_worker_exit(job_id)
        if snapshot.error_code is ErrorCode.TARGET_CHANGED and snapshot.source is JobSource.ONLINE:
            self._restart_changed_update_job(job_id)
            return
        if snapshot.status is TaskStatus.WAITING and snapshot.stage is WorkStage.START:
            self.finalize_service_start(job_id)

    def has_active_work(self) -> bool:
        """Return whether the downloader still needs the draw loop or timer."""

        if self._recovery.has_work:
            return True
        if self._panel_target_pending:
            return True
        if self._updates.has_active_work:
            return True
        if self._prompt_pending and self._panel_session.visible:
            return True
        job_id = self._active_job_id
        if job_id is None:
            return False
        try:
            snapshot = self._job_snapshot(job_id)
        except JobNotFoundError:
            return False
        return (
            snapshot.worker_alive
            or snapshot.status in (TaskStatus.WAITING, TaskStatus.DONE)
            or self._panel_session.visible
        )

    def stop_for_host_deactivation(self) -> None:
        try:
            self._stop_for_host_deactivation()
        finally:
            self._install_orchestrator.release_transaction()

    def _stop_for_host_deactivation(self) -> None:
        """Pause or stop the active worker following the deactivation ladder."""

        self._updates.stop()
        job_id = self._active_job_id
        if job_id is None:
            return
        if self._install_orchestrator.has_unconfirmed_start(job_id):
            self._cancel_unconfirmed_start()
            return
        try:
            snapshot = self._job_snapshot(job_id)
        except JobNotFoundError:
            return
        if not snapshot.worker_alive:
            return
        if snapshot.commit_started:
            self._jobs.wait_for_exit(job_id, timeout_seconds=15.0)
            return
        if snapshot.status is TaskStatus.RUNNING and snapshot.stage is WorkStage.DOWNLOAD:
            self._jobs.pause(job_id)
        else:
            self._jobs.stop_before_install(job_id)
        if not self._jobs.wait_for_exit(job_id, timeout_seconds=2.0):
            self._jobs.force_stop(job_id)

    def allow_install_when_ready(self, job_id: str) -> InstallGate:
        """Authorize install after session/occupancy checks and local service stops."""

        return self._install_orchestrator.allow_install_when_ready(job_id)

    def waiting_for_runtime_release(self, job_id: str) -> bool:
        """Return whether install is genuinely blocked by a live runtime user."""

        return self._install_orchestrator.waiting_for_runtime_release(job_id)

    def finalize_service_start(self, job_id: str, *, retry: bool = False) -> bool:
        """Refresh availability, activate platform services, and start the helper."""

        started = self._install_orchestrator.finalize_service_start(job_id, retry=retry)
        if started and self._active_job_id == job_id:
            self._active_job_id = None
        return started

    def _cancel_unconfirmed_start(self) -> None:
        job_id = self._active_job_id
        if job_id is None or not self._install_orchestrator.has_unconfirmed_start(job_id):
            return
        self._install_orchestrator.abandon_job(job_id)
        self._jobs.discard(job_id)
        self._active_job_id = None

    def reconcile_worker_exit(self, job_id: str) -> None:
        """Restore the temporarily stopped frame broker when the install never committed."""

        self._install_orchestrator.reconcile_worker_exit(job_id)

    def _restart_changed_update_job(self, job_id: str) -> None:
        """Discard a stale target and check the current manifest again."""

        request = self._jobs.read_request(job_id)
        self._install_orchestrator.abandon_job(job_id)
        self._jobs.discard(job_id)
        if self._active_job_id == job_id:
            self._active_job_id = None
        if request.purpose is JobPurpose.REPAIR:
            self._prompt_error = (ErrorCode.TARGET_CHANGED, "The previously accepted component is no longer available")
            self._prompt_pending = True
            return
        self._updates.restart_for_changed_target(
            binding_observed=self._binding_observed,
            active_job_id=self._active_job_id,
        )

    def _adopt_job(self, job_id: str) -> None:
        self._active_job_id = job_id
        self._prompt_pending = False

    def _adopt_created_job(self, job_id: str, *, superseded_job_id: str | None) -> None:
        if superseded_job_id is not None:
            self._install_orchestrator.abandon_job(superseded_job_id)
            self._jobs.discard(superseded_job_id)
        self._adopt_job(job_id)

    def _job_snapshot(self, job_id: str) -> JobSnapshot:
        snapshot = self._jobs.snapshot(job_id)
        service_failure = self._install_orchestrator.service_failure(job_id)
        if service_failure is None:
            return snapshot
        reason = self._install_orchestrator.service_failure_reason(job_id)
        code = ErrorCode.INSTALL if snapshot.error_code is ErrorCode.INSTALL else ErrorCode.START
        if reason == "legacy_runtime_mismatch" and not snapshot.commit_started:
            code = ErrorCode.INCOMPATIBLE
        return replace(
            snapshot,
            status=TaskStatus.ERROR,
            error_code=code,
            error_message=service_failure,
            failure_reason=reason,
        )

    def _start_worker(self, job_id: str, *, offline_recovery: bool = False) -> None:
        self._jobs.start(job_id, offline_recovery=offline_recovery)
        self._install_orchestrator.clear_service_failure(job_id)

    def _pause_active_job(self) -> bool:
        job_id = self._active_job_id
        return False if job_id is None else self._jobs.pause(job_id)

    def _resume_active_job(self) -> bool:
        job_id = self._active_job_id
        if job_id is None:
            return False
        self._start_worker(job_id, offline_recovery=not self._services.online_state().allowed)
        return True

    def _retry_active_job(self) -> bool:
        job_id = self._active_job_id
        if job_id is None:
            if self._prompt_error is None:
                return False
            self.request_download()
            return True
        snapshot = self._job_snapshot(job_id)
        if snapshot.error_code is ErrorCode.START:
            self.finalize_service_start(job_id, retry=True)
            return True
        if snapshot.error_code is None:
            return False
        if self._repair_source_changed(snapshot):
            self._restart_changed_update_job(job_id)
            return True
        if self._confirm_start and snapshot.error_code is ErrorCode.INSTALL and not snapshot.worker_alive:
            self._install_orchestrator.abandon_job(job_id)
        self._start_worker(job_id, offline_recovery=not self._services.online_state().allowed)
        return True

    def _repair_source_changed(self, snapshot: JobSnapshot) -> bool:
        if (
            snapshot.worker_alive
            or snapshot.commit_started
            or snapshot.error_code not in (ErrorCode.OFFLINE, ErrorCode.NO_PACKAGE)
        ):
            return False
        request = self._jobs.read_request(snapshot.job_id)
        return (
            request.purpose is JobPurpose.REPAIR
            and request.source is JobSource.ONLINE
            and self._services.online_state().allowed
            and self._services.manifest_url() != request.manifest_url
        )

    def _runtime_package_repair_required(self) -> bool:
        blockers = self._services.runtime_package_blocker_codes()
        return any(code in RUNTIME_PACKAGE_REPAIR_BLOCKER_CODES for code in blockers)

    def _superseded_active_job_id(self) -> str | None:
        job_id = self._active_job_id
        if job_id is None:
            return None
        try:
            snapshot = self._job_snapshot(job_id)
        except JobNotFoundError:
            self._active_job_id = None
            return None
        if snapshot.worker_alive or snapshot.commit_started:
            raise JobBusyError(f"the active downloader job is still running: {job_id}")
        return job_id


__all__ = [
    "DownloaderController",
    "DownloaderError",
    "DownloaderOnlineState",
    "DownloaderPumpResult",
    "DownloaderTrigger",
    "InstallGate",
    "JobBusyError",
    "JobNotFoundError",
    "JobRecoveryScan",
    "JobSnapshot",
    "RecoveredJob",
    "RuntimeServiceGateway",
    "SubprocessWorkerLauncher",
    "WorkerHandle",
    "WorkerLauncher",
]
