from __future__ import annotations

__all__ = [
    "_assert_public_text_clean",
    "_FakeBlenderImage",
    "_FakeImage",
    "_FakePixels",
    "_hdr_bytes",
    "_install_resource_session",
    "_OpenCall",
    "_register_window_record",
    "_session_from_request",
    "_use_web_app_state",
]

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

import pytest

import nexus_web.app as app_module
import nexus_web.windowing as windowing_module
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.provider import (
    PROVIDER_CAPABILITY_ABI,
    WINDOW_FILL_AREA_CAPABILITY,
    WINDOW_LAYOUT_UPDATE_CAPABILITY,
    WINDOW_SIDE_PANELS_CAPABILITY,
)
from nexus_web.contracts.session import WebSessionInfo, WebSessionRequest, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.window import (
    WebWindowSpec,
)
from nexus_web.host import (
    WebHostLifecycleResult,
    clear_web_window_records,
    get_web_window_registry,
    plan_web_window_session,
)
from nexus_web.provider import host_lifecycle as provider_host_lifecycle
from nexus_web.provider import local_clients, local_endpoint
from nexus_web.provider import registry as provider_registry
from nexus_web.provider.hooks import WebProviderHook
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger
from nexus_web.sharing import process_control_table, process_execution_table
from qa.tests._image_fixtures import _png_bytes
from qa.tests.contracts._contract_fixtures import _window_spec, _write_page

_PUBLIC_OPEN_WINDOW = windowing_module.open_window

_PUBLIC_OPEN_WINDOW_TARGETS = windowing_module.open_window_targets

_PUBLIC_CLOSE_WINDOW = windowing_module.close_window

_PUBLIC_CLOSE_WINDOWS = windowing_module.close_windows


class _AppTestProvider:
    capability_set = (
        "window_host",
        "webui_bridge",
        WINDOW_SIDE_PANELS_CAPABILITY,
        WINDOW_FILL_AREA_CAPABILITY,
        WINDOW_LAYOUT_UPDATE_CAPABILITY,
    )
    owner_id = "nexus_web"
    service_epoch = 1

    def __init__(self) -> None:
        self._inner = WebProviderHook(
            owner_id=self.owner_id,
            publisher_id="nexus_web.provider",
            runtime_root="nexus_web",
            priority=0,
            service_epoch=self.service_epoch,
            release_version="1.0.0",
            web_api_version="web-api/v1",
            web_protocol_version=1,
            capability_abi=PROVIDER_CAPABILITY_ABI,
            capability_set=self.capability_set,
            endpoint=local_endpoint.build_local_endpoint(),
        )

    def call(self, operation: str, payload: object = ()) -> object:
        if operation.startswith("window_"):
            return self._window_call(operation, cast(dict[str, object], payload))
        return self._inner.call(operation, payload)

    def _window_call(self, operation: str, payload: dict[str, object]) -> object:
        routes = {
            "window_open": (windowing_module.open_window, _PUBLIC_OPEN_WINDOW, windowing_module._open_window_local),
            "window_open_targets": (
                windowing_module.open_window_targets,
                _PUBLIC_OPEN_WINDOW_TARGETS,
                windowing_module._open_window_targets_local,
            ),
            "window_close": (windowing_module.close_window, _PUBLIC_CLOSE_WINDOW, windowing_module._close_window_local),
            "window_close_group": (
                windowing_module.close_windows,
                _PUBLIC_CLOSE_WINDOWS,
                windowing_module._close_windows_local,
            ),
        }
        if operation in {"window_open", "window_close"}:
            record = get_web_window_registry().get(
                plugin_id=cast(str, payload["plugin_id"]),
                window_key=cast(str, payload["window_key"]),
            )
            if record is not None and record.client_key != payload["client_key"]:
                raise WebSessionError(
                    WebSessionErrorCode.WEB_WINDOW_CLIENT_MISMATCH,
                    f"WebWindow belongs to another Nexus Web client: {record.plugin_id}/{record.window_key}.",
                )
        current, public_original, local = routes[operation]
        if operation in {"window_open", "window_open_targets"} and current is public_original:
            return local_endpoint._dispatch_window(operation, payload)
        target = cast(Callable[..., object], local if current is public_original else current)
        if operation == "window_close":
            payload = {key: value for key, value in payload.items() if key != "client_key"}
        payload = {key: value for key, value in payload.items() if key != "edge_resize"}
        return target(**payload)


@dataclass(frozen=True, slots=True)
class _OpenCall:
    plugin_id: str
    client_key: str
    window_key: str
    spec: WebWindowSpec
    default_root: Path | str | None
    replace_existing: bool


def _use_web_app_state(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    control = process_control_table()
    execution = process_execution_table()
    saved_control = dict(control)
    saved_execution = dict(execution)
    control.clear()
    execution.clear()
    registry = provider_registry._new_registry()
    registry["candidates"] = {
        "nexus_web": provider_registry._build_candidate(
            owner_id="nexus_web",
            runtime_root="nexus_web",
            priority=provider_registry.frozen_identity().generation,
        )
    }
    registry["active_owner_id"] = "nexus_web"
    registry["service_epoch"] = 1
    registry["tentative_service_epoch"] = 1
    control["provider_registry_v2"] = registry
    monkeypatch.setattr(provider_host_lifecycle, "_local_host_epoch", 1)
    local_clients._provider_client_contexts.clear()
    test_provider = _AppTestProvider()
    monkeypatch.setattr("nexus_web.provider.require_current_provider", lambda: test_provider)
    monkeypatch.setattr("nexus_web.provider.require_bind_provider", lambda: test_provider)
    monkeypatch.setattr("nexus_web.provider.registry.require_current_provider", lambda: test_provider)

    def ignore_transition(**_kwargs: object) -> object:
        return object()

    monkeypatch.setattr("nexus_web.provider.maybe_transition", ignore_transition)
    app_module._ACTIVE_APPS.clear()
    app_module._FAILED_BIND_CLEANUPS.clear()
    clear_web_window_records()

    def cleanup() -> None:
        app_module._ACTIVE_APPS.clear()
        app_module._FAILED_BIND_CLEANUPS.clear()
        local_clients._provider_client_contexts.clear()
        clear_web_window_records()
        control.clear()
        control.update(saved_control)
        execution.clear()
        execution.update(saved_execution)

    request.addfinalizer(cleanup)


def _register_window_record(
    tmp_path: Path,
    *,
    plugin_id: str,
    client_key: str,
    window_key: str,
) -> None:
    _write_page(tmp_path, f"{window_key}.html")
    plan = plan_web_window_session(
        plugin_id=plugin_id,
        client_key=client_key,
        window_key=window_key,
        spec=_window_spec(f"{window_key}.html"),
        default_root=tmp_path,
    )
    get_web_window_registry().register(plan.record)


def _session_from_request(
    request: WebSessionRequest,
    *,
    session_id: str = "session-main",
    document_id: str = "document-main",
    status: WebSessionStatus = WebSessionStatus.RUNNING,
    error_code: WebSessionErrorCode | None = None,
    message: str = "running",
) -> WebSessionInfo:
    return WebSessionInfo(
        session_id=session_id,
        plugin_id=request.plugin_id,
        client_key=request.client_key,
        helper_key="shared-helper",
        browser_state_key=request.browser_state_key or "plugin/test",
        surface_id="surface-main",
        source=request.source,
        status=status,
        slot=WebSlotInfo(slot_id=1, status=WebSlotStatus.RUNNING, message="slot running"),
        rect=request.rect,
        css_viewport_size=request.css_viewport_size,
        pixel_size=request.pixel_size,
        scale_factor=request.scale_factor,
        browser_id=1,
        document_id=document_id,
        current_url=request.source.value,
        title="Main",
        can_go_back=False,
        can_go_forward=True,
        loading=False,
        hidden=False,
        debug_name=request.debug_name,
        created_at_monotonic=1.0,
        updated_at_monotonic=2.0,
        error_code=error_code,
        message=message,
        window_key=request.window_key,
        interaction=request.interaction,
    )


class _FakePixels:
    def __init__(self, values: tuple[float, ...]) -> None:
        self.values = values

    def __len__(self) -> int:
        return len(self.values)

    def foreach_get(self, target: object) -> None:
        writable = cast(_FloatWriteTarget, target)
        for index, value in enumerate(self.values):
            writable[index] = value


@dataclass(frozen=True, slots=True)
class _FakeImage:
    size: tuple[int, int]
    pixels: _FakePixels


@dataclass(frozen=True, slots=True)
class _FakeColorSettings:
    name: str = "sRGB"


@dataclass(frozen=True, slots=True)
class _FakeBlenderImage:
    size: tuple[int, int]
    pixels: _FakePixels
    filepath: str = ""
    colorspace_settings: _FakeColorSettings = _FakeColorSettings()
    export_bytes: bytes = b""

    def save_render(self, path: str, scene: object | None = None) -> None:
        del scene
        payload = self.export_bytes or _png_bytes(width=self.size[0], height=self.size[1])
        Path(path).write_bytes(payload)


class _FloatWriteTarget(Protocol):
    def __setitem__(self, index: int, value: float) -> None: ...


def _hdr_bytes(*, width: int = 2, height: int = 1) -> bytes:
    return f"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y {height} +X {width}\n".encode("ascii")


def _assert_public_text_clean(text: str) -> None:
    normalized = text.lower()
    forbidden = (
        "session-failed",
        "session-main",
        "session_id",
        "surface-main",
        "surface_id",
        "document-main",
        "document_id",
        "slot",
        "helper_key",
        "create_surface",
        "surface_geometry",
        "native bridge",
        "native draw",
        "runtime package candidate",
        "Traceback",
        "/tmp/",
        ".dylib",
    )
    for value in forbidden:
        assert value.lower() not in normalized


def _install_resource_session(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    plugin_id: str,
    client_key: str,
    window_key: str = "main",
    session_id: str = "session-resource",
    document_id: str = "document-resource",
) -> tuple[WebSessionInfo, WebResourceLedger]:
    _write_page(tmp_path, f"{window_key}.html")
    spec = _window_spec(f"{window_key}.html")
    plan = plan_web_window_session(
        plugin_id=plugin_id,
        client_key=client_key,
        window_key=window_key,
        spec=spec,
        default_root=tmp_path,
    )
    registry = get_web_window_registry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id=plugin_id,
        window_key=window_key,
        session_id=session_id,
        surface_id=f"surface-{window_key}",
    )
    session = _session_from_request(plan.session_request, session_id=session_id, document_id=document_id)
    ledger = WebResourceLedger(cache_root=tmp_path / f"resources-{window_key}", store={})

    def get_session(candidate: str) -> WebSessionInfo | None:
        return session if candidate == session_id else None

    def list_active_sessions() -> tuple[WebSessionInfo, ...]:
        return (session,)

    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session", get_session)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.list_active_sessions", list_active_sessions)
    monkeypatch.setattr("nexus_web.runtime.webui.resource.public.get_web_resource_ledger", lambda: ledger)

    def close_window(*, plugin_id: str, window_key: str, reason: str) -> WebHostLifecycleResult:
        closed = get_web_window_registry().close(plugin_id=plugin_id, window_key=window_key)
        return WebHostLifecycleResult(
            reason=reason,
            closed_records=() if closed is None else (closed,),
        )

    monkeypatch.setattr("nexus_web.windowing.close_window", close_window)
    monkeypatch.setattr("nexus_web.windowing._close_window_local", close_window)
    return session, ledger
