from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from dataclasses import dataclass
from types import ModuleType
from typing import Protocol, cast

import pytest

from qa.tests._paths import REPO_ROOT


class _RootEntryModule(Protocol):
    __package__: str | None

    def is_registered(self) -> bool: ...

    def register(self) -> None: ...

    def registration_failed(self) -> bool: ...

    def unregister(self) -> None: ...


class _ProviderModule:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls
        self.fail_register = False
        self.fail_preflight = False
        self.fail_unregister = False
        self.residual = False

    def register(self) -> object:
        self.calls.append("provider.register")
        if self.fail_register:
            self.residual = True
            raise RuntimeError("provider register failed")
        self.residual = True
        return object()

    def has_registration_residual(self) -> bool:
        return self.residual

    def preflight_unregister(self) -> None:
        self.calls.append("provider.preflight")
        if self.fail_preflight:
            raise RuntimeError("provider preflight failed")

    def unregister(self) -> object:
        self.calls.append("provider.unregister")
        if self.fail_unregister:
            raise RuntimeError("provider unregister failed")
        self.residual = False
        return object()


class _DeferredProviderModule(_ProviderModule):
    def __init__(self, calls: list[str]) -> None:
        super().__init__(calls)
        self.callback: Callable[[], None] | None = None

    def register_deferred(self) -> object:
        return self.register()

    def defer_until_converged(self, callback: Callable[[], None]) -> bool:
        self.calls.append("provider.defer")
        self.callback = callback
        return False

    def cancel_deferred_start(self) -> None:
        self.calls.append("provider.cancel")
        self.callback = None


class _PanelModule:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls
        self.fail_register = False
        self.fail_unregister = False
        self.residual = False

    def register(self) -> None:
        self.calls.append("panel.register")
        if self.fail_register:
            self.residual = True
            raise RuntimeError("panel register failed")
        self.residual = True

    def unregister(self) -> None:
        self.calls.append("panel.unregister")
        if self.fail_unregister:
            raise RuntimeError("panel unregister failed")
        self.residual = False

    def has_registration_residual(self) -> bool:
        return self.residual


class _ErrorReporterModule:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    def install_web_exception_reporter(self) -> None:
        self.calls.append("reporter.install")

    def report_web_registration_cleanup_error(self, exc: RuntimeError, *, action: str) -> None:
        self.calls.append(f"reporter.report:{action}:{exc}")

    def uninstall_web_exception_reporter(self) -> None:
        self.calls.append("reporter.uninstall")


@dataclass(slots=True)
class _RootFixture:
    root: _RootEntryModule
    calls: list[str]
    provider: _ProviderModule
    panel: _PanelModule
    reporter: _ErrorReporterModule


def _load_root_entry() -> ModuleType:
    root_path = REPO_ROOT / "__init__.py"
    module_name = "_nexus_web_root_entry_under_test"
    spec = importlib.util.spec_from_file_location(module_name, root_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Root entry module spec is unavailable.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(module_name, None)
    return module


def _root_fixture(monkeypatch: pytest.MonkeyPatch) -> _RootFixture:
    calls: list[str] = []
    root_module = _load_root_entry()
    root_module.__package__ = "nexus_web_ui_test_root"
    provider = _ProviderModule(calls)
    panel = _PanelModule(calls)
    reporter = _ErrorReporterModule(calls)
    imports: tuple[tuple[str, Callable[[], object]], ...] = (
        ("_import_error_reporter_module", lambda: reporter),
        ("_import_optional_provider_module", lambda: provider),
        ("_import_optional_panel_module", lambda: panel),
    )
    for name, loader in imports:
        monkeypatch.setattr(root_module, name, loader)
    return _RootFixture(
        root=cast(_RootEntryModule, root_module),
        calls=calls,
        provider=provider,
        panel=panel,
        reporter=reporter,
    )


def test_root_entry_uses_provider_owned_host_lifecycle_order(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _root_fixture(monkeypatch)

    fixture.root.register()
    fixture.root.unregister()

    assert fixture.calls == [
        "reporter.install",
        "provider.register",
        "panel.register",
        "provider.preflight",
        "panel.unregister",
        "provider.unregister",
        "reporter.uninstall",
    ]
    assert not fixture.root.is_registered()


def test_deferred_panel_failure_rolls_back_root_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _root_fixture(monkeypatch)
    provider = _DeferredProviderModule(fixture.calls)
    monkeypatch.setattr(cast(ModuleType, fixture.root), "_import_optional_provider_module", lambda: provider)
    fixture.panel.fail_register = True

    fixture.root.register()
    assert fixture.root.is_registered()
    assert provider.callback is not None

    with pytest.raises(RuntimeError, match="panel register failed"):
        provider.callback()

    assert fixture.calls == [
        "reporter.install",
        "provider.register",
        "provider.defer",
        "panel.register",
        "panel.unregister",
        "provider.cancel",
        "provider.unregister",
        "reporter.uninstall",
    ]
    assert not fixture.root.is_registered()
    assert not fixture.root.registration_failed()


def test_provider_preflight_failure_does_not_touch_panel_or_reporter(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _root_fixture(monkeypatch)
    fixture.root.register()
    fixture.calls.clear()
    fixture.provider.fail_preflight = True

    with pytest.raises(RuntimeError, match="preflight failed"):
        fixture.root.unregister()

    assert fixture.calls == ["provider.preflight"]
    assert fixture.root.is_registered()


def test_panel_cleanup_failure_stops_before_provider_and_reporter(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _root_fixture(monkeypatch)
    fixture.root.register()
    fixture.calls.clear()
    fixture.panel.fail_unregister = True

    with pytest.raises(RuntimeError, match="panel unregister failed"):
        fixture.root.unregister()

    assert fixture.calls == [
        "provider.preflight",
        "panel.unregister",
        "reporter.report:unregister:panel unregister failed",
    ]


def test_provider_cleanup_failure_keeps_reporter_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _root_fixture(monkeypatch)
    fixture.root.register()
    fixture.calls.clear()
    fixture.provider.fail_unregister = True

    with pytest.raises(RuntimeError, match="provider unregister failed"):
        fixture.root.unregister()

    assert fixture.calls == [
        "provider.preflight",
        "panel.unregister",
        "provider.unregister",
        "reporter.report:unregister:provider unregister failed",
    ]


def test_failed_provider_register_tracks_and_retries_residual(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _root_fixture(monkeypatch)
    fixture.provider.fail_register = True

    with pytest.raises(RuntimeError, match="provider register failed"):
        fixture.root.register()

    assert fixture.calls == [
        "reporter.install",
        "provider.register",
        "provider.unregister",
        "reporter.uninstall",
    ]
    assert not fixture.root.registration_failed()


def test_panel_register_failure_rolls_back_panel_provider_and_reporter(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = _root_fixture(monkeypatch)
    fixture.panel.fail_register = True

    with pytest.raises(RuntimeError, match="panel register failed"):
        fixture.root.register()

    assert fixture.calls == [
        "reporter.install",
        "provider.register",
        "panel.register",
        "panel.unregister",
        "provider.unregister",
        "reporter.uninstall",
    ]
    assert not fixture.root.registration_failed()


def test_failed_registration_retry_preflights_before_residual_panel_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _root_fixture(monkeypatch)
    fixture.panel.fail_register = True
    fixture.panel.fail_unregister = True

    with pytest.raises(RuntimeError, match="panel register failed"):
        fixture.root.register()
    assert fixture.root.registration_failed()

    fixture.calls.clear()
    fixture.panel.fail_unregister = False
    fixture.provider.fail_preflight = True
    with pytest.raises(RuntimeError, match="preflight failed"):
        fixture.root.register()

    assert fixture.calls == ["provider.preflight"]
    assert fixture.root.registration_failed()
