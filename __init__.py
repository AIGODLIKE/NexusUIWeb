# SPDX-FileCopyrightText: 2026 ACGGIT
# SPDX-License-Identifier: Apache-2.0

"""Blender extension root for Nexus UI Web."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from types import ModuleType
from typing import Protocol, cast


class _PanelModuleLike(Protocol):
    def register(self) -> None: ...

    def unregister(self) -> None: ...

    def has_registration_residual(self) -> bool: ...


class _ProviderModuleLike(Protocol):
    def register(self) -> object: ...

    def register_deferred(self) -> object: ...

    def defer_until_converged(self, callback: Callable[[], None]) -> bool: ...

    def cancel_deferred_start(self) -> None: ...

    def has_registration_residual(self) -> bool: ...

    def preflight_unregister(self) -> None: ...

    def unregister(self) -> object: ...


class _ErrorReporterModuleLike(Protocol):
    def install_web_exception_reporter(self) -> None: ...

    def report_web_registration_cleanup_error(self, exc: RuntimeError, *, action: str) -> None: ...

    def uninstall_web_exception_reporter(self) -> None: ...


@dataclass(slots=True)
class _RootRegistrationToken:
    error_reporter_module: _ErrorReporterModuleLike | None
    provider_module: _ProviderModuleLike | None
    panel_module: _PanelModuleLike | None
    error_reporter_installed: bool = False
    provider_registered: bool = False
    panel_registered: bool = False

    @property
    def cleanup_complete(self) -> bool:
        return not (self.error_reporter_installed or self.provider_registered or self.panel_registered)


_registered = False
_registration_failed = False
_registration_token: _RootRegistrationToken | None = None


def _panel_module_name() -> str:
    addon_package = __package__
    if not addon_package:
        return "examples.panel"
    return f"{addon_package}.examples.panel"


def _provider_module_name() -> str:
    addon_package = __package__
    if not addon_package:
        return "nexus_web.provider"
    return f"{addon_package}.nexus_web.provider"


def _error_reporter_module_name() -> str:
    addon_package = __package__
    if not addon_package:
        return "nexus_web.error_reporter"
    return f"{addon_package}.nexus_web.error_reporter"


def _import_optional_panel_module() -> _PanelModuleLike | None:
    return cast(_PanelModuleLike | None, _import_optional_module(_panel_module_name()))


def _import_optional_provider_module() -> _ProviderModuleLike | None:
    return cast(_ProviderModuleLike | None, _import_optional_module(_provider_module_name()))


def _import_error_reporter_module() -> _ErrorReporterModuleLike | None:
    return cast(
        _ErrorReporterModuleLike | None,
        _import_optional_module(_error_reporter_module_name(), allow_missing_parent=True),
    )


def _import_optional_module(
    module_name: str,
    *,
    allow_missing_parent: bool = False,
) -> ModuleType | None:
    try:
        module = import_module(module_name)
    except ModuleNotFoundError as exc:
        missing = exc.name
        module_missing = missing == module_name
        parent_missing = allow_missing_parent and missing is not None and module_name.startswith(f"{missing}.")
        if module_missing or parent_missing:
            return None
        raise
    return module


def register() -> None:
    """Register the extension through one resumable root transaction."""

    global _registered
    global _registration_failed
    global _registration_token

    if _registered:
        return
    _clear_failed_root_registration()
    token = _new_root_registration_token()
    _registration_token = token
    try:
        _install_root_registration(token)
    except (RuntimeError, ImportError):
        _capture_root_registration_residual(token)
        _rollback_failed_root_registration(token)
        raise
    _registered = True
    _registration_failed = False


def _clear_failed_root_registration() -> None:
    global _registration_failed
    global _registration_token

    token = _registration_token
    if token is None:
        return
    _preflight_root_provider(token)
    cleanup_error = _cleanup_root_registration(token)
    if cleanup_error is not None:
        _report_root_cleanup_error(token, cleanup_error, action="registration residual cleanup")
        raise cleanup_error
    _registration_token = None
    _registration_failed = False


def _new_root_registration_token() -> _RootRegistrationToken:
    return _RootRegistrationToken(
        error_reporter_module=_import_error_reporter_module(),
        provider_module=None,
        panel_module=None,
    )


def _install_root_registration(token: _RootRegistrationToken) -> None:
    reporter = token.error_reporter_module
    if reporter is not None:
        reporter.install_web_exception_reporter()
        token.error_reporter_installed = True
    provider = _import_optional_provider_module()
    token.provider_module = provider
    if provider is not None:
        deferred_register = getattr(provider, "register_deferred", None)
        if callable(deferred_register):
            deferred_register()
        else:
            provider.register()
        token.provider_registered = True
    panel = _import_optional_panel_module()
    token.panel_module = panel
    if panel is not None:
        defer = None if provider is None else getattr(provider, "defer_until_converged", None)
        if callable(defer):
            defer(lambda: _register_deferred_panel(token, panel))
        else:
            panel.register()
            token.panel_registered = True


def _register_deferred_panel(token: _RootRegistrationToken, panel: _PanelModuleLike) -> None:
    global _registered
    global _registration_failed

    try:
        panel.register()
    except (RuntimeError, TypeError, ValueError):
        token.panel_registered = panel.has_registration_residual()
        _registered = False
        _registration_failed = True
        _rollback_failed_root_registration(token)
        raise
    token.panel_registered = True


def _capture_root_registration_residual(token: _RootRegistrationToken) -> None:
    provider = token.provider_module
    if provider is not None and provider.has_registration_residual():
        token.provider_registered = True
    panel = token.panel_module
    if panel is not None and panel.has_registration_residual():
        token.panel_registered = True


def _rollback_failed_root_registration(token: _RootRegistrationToken) -> None:
    global _registration_failed
    global _registration_token

    cleanup_error = _cleanup_root_registration(token)
    if cleanup_error is not None:
        _report_root_cleanup_error(token, cleanup_error, action="registration rollback")
    if token.cleanup_complete:
        _registration_token = None
        _registration_failed = False
        return
    _registration_failed = True


def unregister() -> None:
    """Unregister in dependency order and stop at the first ownership boundary."""

    global _registered
    global _registration_failed
    global _registration_token

    token = _registration_token
    if token is None:
        _registered = False
        _registration_failed = False
        return
    _preflight_root_provider(token)
    cleanup_error = _cleanup_root_registration(token)
    if cleanup_error is not None:
        _report_root_cleanup_error(token, cleanup_error, action="unregister")
        raise cleanup_error
    _registration_token = None
    _registered = False
    _registration_failed = False


def _preflight_root_provider(token: _RootRegistrationToken) -> None:
    provider = token.provider_module
    if token.provider_registered and provider is not None:
        provider.preflight_unregister()


def _cleanup_root_registration(token: _RootRegistrationToken) -> RuntimeError | None:
    for cleanup in (
        _cleanup_root_panel,
        _cleanup_root_provider,
        _cleanup_root_reporter,
    ):
        cleanup_error = cleanup(token)
        if cleanup_error is not None:
            return cleanup_error
    return None


def _cleanup_root_panel(token: _RootRegistrationToken) -> RuntimeError | None:
    panel = token.panel_module
    if not token.panel_registered or panel is None:
        return None
    try:
        panel.unregister()
    except RuntimeError as exc:
        return exc
    token.panel_registered = False
    return None


def _cleanup_root_provider(token: _RootRegistrationToken) -> RuntimeError | None:
    provider = token.provider_module
    if not token.provider_registered or provider is None:
        return None
    try:
        cancel_deferred = getattr(provider, "cancel_deferred_start", None)
        if callable(cancel_deferred):
            cancel_deferred()
        provider.unregister()
    except RuntimeError as exc:
        return exc
    token.provider_registered = False
    return None


def _cleanup_root_reporter(token: _RootRegistrationToken) -> RuntimeError | None:
    reporter = token.error_reporter_module
    if not token.error_reporter_installed or reporter is None:
        return None
    try:
        reporter.uninstall_web_exception_reporter()
    except RuntimeError as exc:
        return exc
    token.error_reporter_installed = False
    return None


def _report_root_cleanup_error(
    token: _RootRegistrationToken,
    error: RuntimeError,
    *,
    action: str,
) -> None:
    reporter = token.error_reporter_module
    if reporter is None or not token.error_reporter_installed:
        return
    reporter.report_web_registration_cleanup_error(error, action=action)


def is_registered() -> bool:
    """Return whether the root transaction is fully committed."""

    return _registered


def registration_failed() -> bool:
    """Return whether a failed registration still owns residual stages."""

    return _registration_failed
