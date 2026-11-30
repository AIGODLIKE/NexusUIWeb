"""Composite runtime adapter for the development panel."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Protocol, cast

from ._web_protocols import (
    AvailabilityLike,
    HelperInfoLike,
    SessionInfoLike,
    SessionSummaryLike,
    SurfaceDrawDiagnosticsSnapshotLike,
)


class _AvailabilityProbeModuleLike(Protocol):
    def require_web_runtime_available(self) -> object: ...

    def probe_web_runtime_availability(self) -> AvailabilityLike: ...

    def refresh_web_runtime_availability(self) -> AvailabilityLike: ...


class _ProviderHookLike(Protocol):
    def call(self, operation: str, payload: object = ()) -> object: ...


class _ProviderModuleLike(Protocol):
    def get_current_provider(self) -> _ProviderHookLike | None: ...

    def require_current_provider(self) -> _ProviderHookLike: ...


class _PlatformLayoutLike(Protocol):
    platform_name: str


class _PreflightModuleLike(Protocol):
    def current_platform(self) -> _PlatformLayoutLike | None: ...


def _module_with_attrs(module_name: str, required_attrs: tuple[str, ...]) -> ModuleType:
    module = import_module(module_name)
    missing = tuple(name for name in required_attrs if not hasattr(module, name))
    if missing:
        names = ", ".join(missing)
        raise ImportError(f"{module_name} is missing required attribute(s): {names}")
    return module


@dataclass(frozen=True, slots=True)
class _SymbolResolutionNotApplicable:
    status: str = "not_applicable"
    source: str = "none"
    message: str = "Blender symbol resolution is only required on Windows."


@dataclass(frozen=True, slots=True)
class WebRuntimePanelAdapter:
    """Panel-facing adapter that composes availability, gateway, host, and native actions."""

    web_package_name: str

    def require_web_runtime_available(self) -> object:
        return self._availability_probe_module().require_web_runtime_available()

    def probe_web_runtime_availability(self) -> AvailabilityLike:
        return self._availability_probe_module().probe_web_runtime_availability()

    def refresh_web_runtime_availability(self) -> AvailabilityLike:
        return self._availability_probe_module().refresh_web_runtime_availability()

    def remember_selected_pdb_dir(self, path: str) -> str:
        if not self._is_windows():
            return str(Path(path).expanduser())
        result = self._provider_call("windows_symbols_remember_pdb_dir", {"path": path})
        if not isinstance(result, str):
            raise RuntimeError("Nexus Web provider returned an invalid PDB directory.")
        return result

    def clear_selected_pdb_dir(self) -> bool:
        if not self._is_windows():
            return False
        result = self._provider_call("windows_symbols_clear_pdb_dir")
        if type(result) is not bool:
            raise RuntimeError("Nexus Web provider returned an invalid PDB directory cleanup result.")
        return result

    def clear_blender_symbol_resolution_state(self) -> None:
        if not self._is_windows():
            return
        self._provider_call_none("windows_symbols_clear_state")

    def resolve_current_blender_symbols(self, *, force: bool = True) -> object:
        if not self._is_windows():
            return _SymbolResolutionNotApplicable()
        self._provider_call_none("windows_symbols_resolve", {"force": force})
        return None

    def get_helper_status(self) -> HelperInfoLike:
        return cast(HelperInfoLike, self._provider_call("helper_status"))

    def start_helper(self) -> HelperInfoLike:
        return cast(HelperInfoLike, self._provider_call("helper_start"))

    def stop_helper(self) -> object:
        return self._provider_call("helper_stop")

    def teardown(self) -> HelperInfoLike:
        return cast(HelperInfoLike, self._provider_call("helper_teardown"))

    def yield_web_input_to_blender(self) -> None:
        """Release Web keyboard, pointer, IME, and cursor ownership."""

        self._provider_call_none("host_input_release")

    def get_latest_web_error(self) -> str | None:
        provider = self._provider_module().get_current_provider()
        if provider is None:
            return None
        result = provider.call("diagnostics_latest_error")
        if result is not None and not isinstance(result, str):
            raise RuntimeError("Nexus Web provider returned an invalid latest error.")
        return result

    def set_visible_session_scale_multiplier(self, session_id: str, multiplier: float) -> None:
        self._provider_call_none(
            "runtime_session_set_scale_multiplier", {"session_id": session_id, "multiplier": multiplier}
        )

    def set_visible_session_position(self, session_id: str, *, x: int, y: int) -> SessionInfoLike:
        return cast(
            SessionInfoLike,
            self._provider_call(
                "runtime_session_set_position",
                {"session_id": session_id, "manual_position": (float(x), float(y))},
            ),
        )

    def close_session(self, session_id: str) -> SessionInfoLike:
        return cast(SessionInfoLike, self._provider_call("runtime_session_close", {"session_id": session_id}))

    def get_session_summary(self) -> SessionSummaryLike:
        return cast(SessionSummaryLike, self._provider_call("runtime_session_summary"))

    def draw_visible_sessions(self) -> object:
        return self._provider_call("runtime_draw")

    def get_draw_diagnostics(self) -> SurfaceDrawDiagnosticsSnapshotLike:
        return cast(SurfaceDrawDiagnosticsSnapshotLike, self._provider_call("runtime_draw_diagnostics"))

    def window_exists(self, *, plugin_id: str, window_key: str) -> bool:
        result = self._provider_call(
            "window_exists",
            {"plugin_id": plugin_id, "window_key": window_key},
        )
        if not isinstance(result, bool):
            raise RuntimeError("Nexus Web provider returned an invalid window presence result.")
        return result

    def _availability_probe_module(self) -> _AvailabilityProbeModuleLike:
        return cast(
            _AvailabilityProbeModuleLike,
            _module_with_attrs(
                f"{self.web_package_name}.availability",
                (
                    "require_web_runtime_available",
                    "probe_web_runtime_availability",
                    "refresh_web_runtime_availability",
                ),
            ),
        )

    def _provider_module(self) -> _ProviderModuleLike:
        return cast(
            _ProviderModuleLike,
            _module_with_attrs(
                f"{self.web_package_name}.provider",
                ("get_current_provider", "require_current_provider"),
            ),
        )

    def _provider_call(self, operation: str, payload: object = ()) -> object:
        return self._provider_module().require_current_provider().call(operation, payload)

    def _provider_call_none(self, operation: str, payload: object = ()) -> None:
        result = self._provider_call(operation, payload)
        if result is not None:
            raise RuntimeError(f"Nexus Web provider returned an invalid {operation} result.")

    def _preflight_module(self) -> _PreflightModuleLike:
        return cast(
            _PreflightModuleLike,
            _module_with_attrs(
                f"{self.web_package_name}.runtime.availability.checks.preflight",
                ("current_platform",),
            ),
        )

    def _is_windows(self) -> bool:
        layout = self._preflight_module().current_platform()
        return layout is not None and getattr(layout, "platform_name", None) == "windows"


__all__ = [
    "WebRuntimePanelAdapter",
]
