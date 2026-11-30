"""Structural Web runtime protocols for the examples panel."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal, Protocol

__all__ = (
    "AvailabilityLike",
    "BlockerLike",
    "ContractsModuleLike",
    "DemoWebPluginLike",
    "DemoWebUIBridgeLike",
    "DemoWebUIBridgeMeshResourceLike",
    "DiagnosticLike",
    "HelperInfoLike",
    "PixelSizeFactoryLike",
    "PixelSizeLike",
    "ProgressLike",
    "RectFactoryLike",
    "RectLike",
    "RuntimeInfoLike",
    "RuntimePackageLike",
    "SessionInfoLike",
    "SessionSummaryLike",
    "SlotInfoLike",
    "SourceInfoLike",
    "SurfaceDrawDiagnosticsSnapshotLike",
    "SurfaceDrawSessionDiagnosticsLike",
    "WebHostPlacementRectFactoryLike",
    "WebPackageLike",
    "WebRuntimePanelAdapterLike",
    "WebWindowPlacementResultLike",
    "WebWindowSpecLike",
    "WindowPlacementModuleLike",
)


class BlockerLike(Protocol):
    code: str
    message: str


class DiagnosticLike(Protocol):
    code: str
    message: str
    severity: str


class ProgressLike(Protocol):
    code: str
    message: str


class AvailabilityLike(Protocol):
    available: bool
    status: str
    reason: str
    blockers: tuple[BlockerLike, ...]
    diagnostics: tuple[DiagnosticLike, ...]
    progress: tuple[ProgressLike, ...]


class RuntimeInfoLike(Protocol):
    runtime_id: str
    process_id: int
    platform: str
    arch: str
    platform_supported: bool
    process_token: str | None
    helper_pool_status: str | None


class RuntimePackageLike(Protocol):
    status: str
    provider: str
    runtime_version: str | None
    message: str


class HelperInfoLike(Protocol):
    status: str
    pid: int | None
    executable: str | None
    message: str


class SlotInfoLike(Protocol):
    slot_id: int | None
    status: str
    message: str


class SourceInfoLike(Protocol):
    value: str


class RectLike(Protocol):
    x: int
    y: int
    width: int
    height: int


class PixelSizeLike(Protocol):
    width: int
    height: int


class WebWindowPlacementResultLike(Protocol):
    x: float
    y: float


class WebHostPlacementRectFactoryLike(Protocol):
    def __call__(self, x: float, y: float, width: float, height: float) -> object: ...


class WindowPlacementModuleLike(Protocol):
    WebHostPlacementRect: WebHostPlacementRectFactoryLike

    def resolve_web_window_placement(
        self,
        *,
        container_rect: object,
        window_size: tuple[float, float],
        placement: object,
    ) -> WebWindowPlacementResultLike: ...


class SessionInfoLike(Protocol):
    session_id: str
    plugin_id: str
    client_key: str
    source: SourceInfoLike
    status: str
    slot: SlotInfoLike
    rect: RectLike
    css_viewport_size: PixelSizeLike
    pixel_size: PixelSizeLike
    scale_factor: float
    message: str
    error_code: str | None
    debug_name: str | None
    window_key: str | None


class WebPackageLike(Protocol):
    def bind(self, plugin_id: str, *, root: object | None = None, client_key: str | None = None) -> object: ...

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

    def open_window(self, **kwargs: object) -> object: ...

    def open_window_targets(self, **kwargs: object) -> object: ...

    def close_window(self, **kwargs: object) -> object: ...

    def close_windows(self, **kwargs: object) -> object: ...


class DemoWebPluginLike(Protocol):
    client_key: str
    disposed: bool

    def bridge(self) -> object: ...

    def close_window(self, window_key: str) -> object: ...

    def dispose(self) -> None: ...


class DemoWebUIBridgeStateLike(Protocol):
    def __call__(
        self,
        key: str,
        handler: Callable[[object, object], object] | None = None,
        *,
        shape: str = "item",
        fields: object | None = None,
        default_fields: tuple[str, ...] = (),
        sensitivity: Literal["safe_metadata", "user_content"] = "safe_metadata",
    ) -> object: ...

    def invalidate(self, key: str) -> None: ...


class DemoWebUIBridgeEventLike(Protocol):
    def emit(self, name: str, payload: object = None) -> None: ...


class DemoWebUIBridgeResourceLike(Protocol):
    def image(
        self,
        key: str,
        *,
        mime: str = "application/octet-stream",
        data: bytes | bytearray | memoryview | None = None,
        path: object | None = None,
        image: object | None = None,
    ) -> dict[str, object]: ...


class DemoWebUIBridgeMeshResourceLike(DemoWebUIBridgeResourceLike, Protocol):
    def mesh(
        self,
        key: str,
        *,
        object: object | None = None,
        mesh: object | None = None,
        depsgraph: object | None = None,
        object_matrix: object | None = None,
        max_triangles: int = 500_000,
        window_key: str | None = None,
        ttl_seconds: float | None = None,
    ) -> dict[str, object]: ...


class DemoWebUIBridgeLike(Protocol):
    state: DemoWebUIBridgeStateLike
    event: DemoWebUIBridgeEventLike
    resource: DemoWebUIBridgeResourceLike

    def action(
        self,
        name: str,
        handler: Callable[[object, object], object] | None = None,
        *,
        invalidates: tuple[str, ...] = (),
        permissions: tuple[str, ...] = (),
        state_guard_keys: tuple[str, ...] = (),
    ) -> object: ...

    def dispose(self) -> None: ...


class SessionSummaryLike(Protocol):
    @property
    def sessions(self) -> tuple[SessionInfoLike, ...]: ...

    @property
    def max_slots(self) -> int: ...

    @property
    def active_count(self) -> int: ...

    @property
    def occupied_slots(self) -> int: ...

    @property
    def message(self) -> str: ...


class SurfaceDrawSessionDiagnosticsLike(Protocol):
    session_id: str
    fps: float | None
    fresh_frame_fps: float | None
    frame_count: int
    failure_count: int
    p95_frame_interval_ms: float | None
    max_frame_interval_ms: float | None
    display_refresh_hz: float | None
    last_surface_size: tuple[int, int] | None
    last_texture_size: tuple[int, int] | None
    last_draw_rect: tuple[int, int, int, int] | None
    last_viewport: tuple[int, int, int, int] | None
    last_frame_at: float | None
    last_failure_status: int | None
    last_failure_receive_status: int | None
    last_failure_import_status: int | None
    last_failure_draw_status: int | None
    last_failure_category: str | None
    last_failure_message: str | None
    stale: bool


class SurfaceDrawDiagnosticsSnapshotLike(Protocol):
    sessions: tuple[SurfaceDrawSessionDiagnosticsLike, ...]
    latest_session_id: str | None


class WebRuntimePanelAdapterLike(Protocol):
    def require_web_runtime_available(self) -> object: ...

    def probe_web_runtime_availability(self) -> AvailabilityLike: ...

    def refresh_web_runtime_availability(self) -> AvailabilityLike: ...

    def remember_selected_pdb_dir(self, path: str) -> str: ...

    def clear_selected_pdb_dir(self) -> bool: ...

    def clear_blender_symbol_resolution_state(self) -> None: ...

    def resolve_current_blender_symbols(self, *, force: bool = True) -> object: ...

    def get_latest_web_error(self) -> str | None: ...

    def get_helper_status(self) -> HelperInfoLike: ...

    def start_helper(self) -> HelperInfoLike: ...

    def stop_helper(self) -> object: ...

    def teardown(self) -> object: ...

    def yield_web_input_to_blender(self) -> None: ...

    def set_visible_session_scale_multiplier(self, session_id: str, multiplier: float) -> None: ...

    def set_visible_session_position(self, session_id: str, *, x: int, y: int) -> SessionInfoLike: ...

    def close_session(self, session_id: str) -> SessionInfoLike: ...

    def get_session_summary(self) -> SessionSummaryLike: ...

    def draw_visible_sessions(self) -> object: ...

    def get_draw_diagnostics(self) -> SurfaceDrawDiagnosticsSnapshotLike: ...

    def window_exists(self, *, plugin_id: str, window_key: str) -> bool: ...


class WebUINoticeLike(Protocol):
    code: str
    severity: str
    title: str
    message: str
    retryable: bool


class WebUIModuleLike(Protocol):
    def web_runtime_notice(self) -> WebUINoticeLike | None: ...

    def draw_ui_message(
        self,
        layout: object,
        message: str,
        *,
        code: str = "ui_message",
        severity: str = "info",
        title: str = "",
        width: int = 72,
        max_lines: int | None = None,
        boxed: bool = True,
    ) -> bool: ...


class RectFactoryLike(Protocol):
    def __call__(self, *, x: int, y: int, width: int, height: int) -> object: ...


class PixelSizeFactoryLike(Protocol):
    def __call__(self, *, width: int, height: int) -> object: ...


class WebWindowSpecLike(Protocol):
    app: object
    title: str | None
    size: object
    placement: object | None
    browser_state: object | None
    transparent: bool | None
    debug_label: str | None


class ContractsModuleLike(Protocol):
    WebLocalApp: Callable[..., object]
    WebWindowSpec: Callable[..., WebWindowSpecLike]
    WebWindowRect: RectFactoryLike
    WebViewportSize: PixelSizeFactoryLike
    WebBackingPixelSize: PixelSizeFactoryLike
