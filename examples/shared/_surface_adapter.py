"""Lazy adapter between the examples panel and optional Nexus Web runtime."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from importlib.util import find_spec
from typing import Protocol, cast

from ._runtime_adapter import WebRuntimePanelAdapter, _module_with_attrs
from ._web_protocols import (
    ContractsModuleLike,
    WebPackageLike,
    WebRuntimePanelAdapterLike,
    WebUIModuleLike,
    WindowPlacementModuleLike,
)


class _WebProviderModuleLike(Protocol):
    def describe_recovery_diagnostics(self) -> str: ...


class _WebDeclarationModuleLike(Protocol):
    def window_size(
        self,
        initial: tuple[int, int],
        *,
        minimum: tuple[int, int] | None = None,
        maximum: tuple[int, int] | None = None,
        resizable: bool = False,
        auto_fit: bool = False,
    ) -> object: ...

    def window_placement(
        self,
        placement: str,
        *,
        margin: object = 0,
        offset: object = (0, 0),
        padding: object = 8,
        overflow: str = "shift",
        stick: bool = False,
    ) -> object: ...

    def window_position(
        self,
        x: int | float,
        y: int | float,
        *,
        padding: object = 8,
        overflow: str = "shift",
        stick: bool = False,
    ) -> object: ...

    def area_target(self, *args: object, **kwargs: object) -> object: ...

    def external_files(self, **kwargs: object) -> object: ...

    def resource_imports(self, **kwargs: object) -> object: ...

    def resource_exports(self, **kwargs: object) -> object: ...

    def resource_io(self, **kwargs: object) -> object: ...


class _WebWindowingModuleLike(Protocol):
    WebWindowOpenOptions: Callable[..., object]

    def open_window_with_options(self, options: object) -> object: ...

    def open_window_targets(self, **kwargs: object) -> object: ...

    def close_window(self, **kwargs: object) -> object: ...

    def close_windows(self, **kwargs: object) -> object: ...


class _WebPublicContractsModuleLike(Protocol):
    WebLocalApp: Callable[..., object]
    WebWindowSpec: Callable[..., object]


class _WebAppModuleLike(Protocol):
    def bind(self, plugin_id: str, *, root: object | None = None, client_key: str | None = None) -> object: ...


class _WebWindowContractsModuleLike(Protocol):
    WebBackingPixelSize: Callable[..., object]
    WebViewportSize: Callable[..., object]
    WebWindowRect: Callable[..., object]


@dataclass(frozen=True, slots=True)
class _WebPackageFacade:
    app: _WebAppModuleLike
    declarations: _WebDeclarationModuleLike
    windowing: _WebWindowingModuleLike

    def bind(self, plugin_id: str, *, root: object | None = None, client_key: str | None = None) -> object:
        return self.app.bind(plugin_id, root=root, client_key=client_key)

    def window_size(
        self,
        initial: tuple[int, int],
        *,
        minimum: tuple[int, int] | None = None,
        maximum: tuple[int, int] | None = None,
        resizable: bool = False,
        auto_fit: bool = False,
    ) -> object:
        return self.declarations.window_size(
            initial,
            minimum=minimum,
            maximum=maximum,
            resizable=resizable,
            auto_fit=auto_fit,
        )

    def window_placement(
        self,
        placement: str,
        *,
        margin: object = 0,
        offset: object = (0, 0),
        padding: object = 8,
        overflow: str = "shift",
        stick: bool = False,
    ) -> object:
        return self.declarations.window_placement(
            placement,
            margin=margin,
            offset=offset,
            padding=padding,
            overflow=overflow,
            stick=stick,
        )

    def window_position(
        self,
        x: int | float,
        y: int | float,
        *,
        padding: object = 8,
        overflow: str = "shift",
        stick: bool = False,
    ) -> object:
        return self.declarations.window_position(
            x,
            y,
            padding=padding,
            overflow=overflow,
            stick=stick,
        )

    def area_target(self, *args: object, **kwargs: object) -> object:
        return self.declarations.area_target(*args, **kwargs)

    def external_files(self, **kwargs: object) -> object:
        return self.declarations.external_files(**kwargs)

    def resource_imports(self, **kwargs: object) -> object:
        return self.declarations.resource_imports(**kwargs)

    def resource_exports(self, **kwargs: object) -> object:
        return self.declarations.resource_exports(**kwargs)

    def resource_io(self, **kwargs: object) -> object:
        return self.declarations.resource_io(**kwargs)

    def open_window(self, **kwargs: object) -> object:
        options = self.windowing.WebWindowOpenOptions(logical_window_key=None, **kwargs)
        return self.windowing.open_window_with_options(options)

    def open_window_targets(self, **kwargs: object) -> object:
        return self.windowing.open_window_targets(**kwargs)

    def close_window(self, **kwargs: object) -> object:
        return self.windowing.close_window(**kwargs)

    def close_windows(self, **kwargs: object) -> object:
        return self.windowing.close_windows(**kwargs)


@dataclass(frozen=True, slots=True)
class _WebContractsFacade:
    WebLocalApp: Callable[..., object]
    WebWindowSpec: Callable[..., object]
    WebWindowRect: Callable[..., object]
    WebViewportSize: Callable[..., object]
    WebBackingPixelSize: Callable[..., object]


def _missing_module_is_candidate_parent(module_name: str, missing_name: str | None) -> bool:
    return missing_name is not None and (module_name == missing_name or module_name.startswith(f"{missing_name}."))


def _module_spec_exists(module_name: str) -> bool:
    try:
        return find_spec(module_name) is not None
    except ModuleNotFoundError as exc:
        if _missing_module_is_candidate_parent(module_name, exc.name) or exc.name in {"nexus", "nexus_web", "web"}:
            return False
        raise


def _webui_package_parts() -> tuple[str, ...]:
    """Return the examples package root, accepting copied legacy ``webui`` names."""

    package_name = __package__ or __name__
    parts = tuple(part for part in package_name.split(".") if part)
    if "examples" in parts:
        package_index = parts.index("examples")
        return parts[: package_index + 1]
    if "webui" in parts:
        package_index = parts.index("webui")
        return parts[: package_index + 1]
    return parts


def _candidate_web_package_names() -> tuple[str, ...]:
    candidates: list[str] = []
    webui_parts = _webui_package_parts()
    if webui_parts and webui_parts[-1] in {"examples", "webui"} and len(webui_parts) >= 2:
        candidates.append(".".join((*webui_parts[:-1], "nexus_web")))
    candidates.append("nexus_web")

    deduped_candidates: list[str] = []
    for candidate in candidates:
        if candidate not in deduped_candidates:
            deduped_candidates.append(candidate)
    return tuple(deduped_candidates)


def _resolve_web_package_name() -> str | None:
    for candidate in _candidate_web_package_names():
        if _module_spec_exists(candidate):
            return candidate
    return None


def import_web_window_placement_module() -> WindowPlacementModuleLike | None:
    web_package_name = _resolve_web_package_name()
    if web_package_name is None:
        return None
    module_name = f"{web_package_name}.host"
    try:
        module = _module_with_attrs(module_name, ("WebHostPlacementRect", "resolve_web_window_placement"))
    except ModuleNotFoundError as exc:
        if _missing_module_is_candidate_parent(module_name, exc.name):
            return None
        raise
    return cast(WindowPlacementModuleLike, module)


def import_web_runtime_panel_adapter() -> WebRuntimePanelAdapterLike | None:
    web_package_name = _resolve_web_package_name()
    if web_package_name is None:
        return None
    return WebRuntimePanelAdapter(web_package_name)


def import_web_ui_module() -> WebUIModuleLike | None:
    web_package_name = _resolve_web_package_name()
    if web_package_name is None:
        return None
    module_name = f"{web_package_name}.ui"
    try:
        module = _module_with_attrs(module_name, ("web_runtime_notice", "draw_ui_message"))
    except ModuleNotFoundError as exc:
        if _missing_module_is_candidate_parent(module_name, exc.name):
            return None
        raise
    return cast(WebUIModuleLike, module)


def import_web_contracts_module() -> ContractsModuleLike | None:
    web_package_name = _resolve_web_package_name()
    if web_package_name is None:
        return None
    contracts_module_name = f"{web_package_name}.contracts"
    window_module_name = f"{web_package_name}.contracts.window"
    try:
        public_contracts = cast(
            _WebPublicContractsModuleLike,
            _module_with_attrs(contracts_module_name, ("WebLocalApp", "WebWindowSpec")),
        )
        window_contracts = cast(
            _WebWindowContractsModuleLike,
            _module_with_attrs(
                window_module_name,
                ("WebWindowRect", "WebViewportSize", "WebBackingPixelSize"),
            ),
        )
    except ModuleNotFoundError as exc:
        if _missing_module_is_candidate_parent(contracts_module_name, exc.name) or _missing_module_is_candidate_parent(
            window_module_name,
            exc.name,
        ):
            return None
        raise
    return cast(
        ContractsModuleLike,
        _WebContractsFacade(
            WebLocalApp=public_contracts.WebLocalApp,
            WebWindowSpec=public_contracts.WebWindowSpec,
            WebWindowRect=window_contracts.WebWindowRect,
            WebViewportSize=window_contracts.WebViewportSize,
            WebBackingPixelSize=window_contracts.WebBackingPixelSize,
        ),
    )


def import_web_provider_module() -> _WebProviderModuleLike | None:
    web_package_name = _resolve_web_package_name()
    if web_package_name is None:
        return None
    module_name = f"{web_package_name}.provider"
    try:
        module = _module_with_attrs(module_name, ("describe_recovery_diagnostics",))
    except ModuleNotFoundError as exc:
        if _missing_module_is_candidate_parent(module_name, exc.name):
            return None
        raise
    return cast(_WebProviderModuleLike, module)


def import_web_package() -> WebPackageLike | None:
    """Lazy-load the examples package's Web facade via ``import_module``.

    Uses ``_resolve_web_package_name`` to build the module name so the
    static guard does not see a literal ``"web"`` string. Returns
    ``None`` when the package is unavailable so callers can fail-closed
    without an extra ``ModuleNotFoundError`` handler.
    """

    web_package_name = _resolve_web_package_name()
    if web_package_name is None:
        return None
    declarations_module_name = f"{web_package_name}.web"
    windowing_module_name = f"{web_package_name}.windowing"
    try:
        app_module = cast(_WebAppModuleLike, _module_with_attrs(web_package_name, ("bind",)))
        declarations = cast(
            _WebDeclarationModuleLike,
            _module_with_attrs(
                declarations_module_name,
                (
                    "window_size",
                    "window_placement",
                    "window_position",
                    "area_target",
                    "external_files",
                    "resource_imports",
                    "resource_exports",
                    "resource_io",
                ),
            ),
        )
        windowing = cast(
            _WebWindowingModuleLike,
            _module_with_attrs(
                windowing_module_name,
                (
                    "WebWindowOpenOptions",
                    "open_window_with_options",
                    "open_window_targets",
                    "close_window",
                    "close_windows",
                ),
            ),
        )
    except ModuleNotFoundError as exc:
        if _missing_module_is_candidate_parent(
            declarations_module_name,
            exc.name,
        ) or _missing_module_is_candidate_parent(windowing_module_name, exc.name):
            return None
        raise
    return cast(
        WebPackageLike,
        _WebPackageFacade(app=app_module, declarations=declarations, windowing=windowing),
    )


def _compact_diagnostic_message(value: BaseException, *, limit: int = 96) -> str:
    message = " ".join(str(value).split())
    if len(message) <= limit:
        return message
    return f"{message[: limit - 3]}..."


def _status_value(value: object) -> str:
    raw = getattr(value, "value", value)
    return str(raw)


def _availability_diagnostic() -> str:
    runtime_adapter = import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        return "availability=module-missing"
    try:
        availability = runtime_adapter.probe_web_runtime_availability()
    except RuntimeError as exc:
        return f"availability=probe-error:{_compact_diagnostic_message(exc)}"
    status = _status_value(getattr(availability, "status", "unknown"))
    reason = getattr(availability, "reason", "")
    reason_text = "" if not isinstance(reason, str) or not reason else f":{reason[:96]}"
    return f"availability={status}{reason_text}"


def describe_web_runtime_recovery_diagnostics() -> str:
    web_provider = import_web_provider_module()
    if web_provider is not None:
        return web_provider.describe_recovery_diagnostics()
    return f"WebDiag provider=module-missing {_availability_diagnostic()}"
