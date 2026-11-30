from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from nexus_web.contracts.availability import (
    WebHelperProcessInfo,
    WebHelperStatus,
)
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.session import (
    WebFrameDrawResult,
    WebSessionInfo,
    WebSessionRequest,
    WebSessionStatus,
    WebSlotInfo,
    WebSlotStatus,
)
from nexus_web.contracts.types import WebKeyModifiers, WebSurfaceScreenGeometry
from nexus_web.contracts.window import (
    WebBackingPixelSize,
    WebViewportSize,
    WebWindowRect,
)
from nexus_web.host import (
    WebHostAreaKey,
    WebHostIMECandidateRect,
    WebHostKeyboardDispatchResult,
)
from nexus_web.host.input.events.backend import WebHostEventCallback
from nexus_web.host.input.pointer.blender_events import WebHostEventAreaPoint
from nexus_web.host.window.area_lifecycle import (
    WebHostAreaLifecycleSnapshot,
    WebHostWindowLifecycleSnapshot,
)
from nexus_web.runtime.helper.frame_ready import HelperFrameReady
from nexus_web.runtime.input.ime.commands import (
    WebIMECommand,
    WebIMEViewportRect,
    WebIMEViewportRectSource,
)
from nexus_web.runtime.input.keyboard import WebKeyboardCommand, WebKeyboardInputKind
from nexus_web.runtime.input.protocol import (
    WebPointerInputCommand,
)


class _FakeVisibleRuntime:
    def __init__(self) -> None:
        self.requests: list[WebSessionRequest] = []
        self.closed_session_ids: list[str] = []
        self._session_requests: dict[str, WebSessionRequest] = {}

    def create_visible_session(self, request: WebSessionRequest) -> WebSessionInfo:
        self.requests.append(request)
        info = WebSessionInfo(
            session_id="session-main",
            plugin_id=request.plugin_id,
            client_key=request.client_key,
            helper_key="shared-helper",
            browser_state_key=request.browser_state_key or "plugin/plugin.host",
            surface_id="surface-main",
            source=request.source,
            status=WebSessionStatus.WAITING_FIRST_FRAME,
            slot=WebSlotInfo(
                slot_id=7,
                status=WebSlotStatus.RUNNING,
                message="slot running",
            ),
            rect=request.rect,
            css_viewport_size=request.css_viewport_size,
            pixel_size=request.pixel_size,
            scale_factor=request.scale_factor,
            browser_id=None,
            document_id="document-main",
            current_url=request.source.value,
            title=None,
            can_go_back=False,
            can_go_forward=False,
            loading=True,
            hidden=False,
            debug_name=request.debug_name,
            created_at_monotonic=1.0,
            updated_at_monotonic=1.0,
            error_code=None,
            message="waiting for first frame",
            window_key=request.window_key,
            interaction=request.interaction,
        )
        self._session_requests[info.session_id] = request
        return info

    def close_session(self, session_id: str) -> WebSessionInfo:
        self.closed_session_ids.append(session_id)
        return _session_from_request(
            self._session_requests[session_id],
            session_id=session_id,
            status=WebSessionStatus.CLOSED,
        )


class _FakeLoopRuntime:
    def __init__(self, sessions: tuple[WebSessionInfo, ...]) -> None:
        self.sessions = sessions
        self.draw_calls = 0
        self.draw_session_calls: list[tuple[str, ...] | None] = []
        self.draw_display_refresh_calls: list[float | None] = []
        self.pump_calls: list[str] = []
        self.fail_pump_session_ids: set[str] = set()
        self.closed_session_ids: list[str] = []
        self.fail_close_session_ids: set[str] = set()
        self.teardown_calls = 0
        self.prepare_for_file_switch_calls = 0
        self.lifecycle_events: list[str] = []
        self.prepare_for_file_switch_result = WebHelperProcessInfo(
            status=WebHelperStatus.RUNNING,
            pid=100,
            executable=None,
            working_dir=None,
            data_root=None,
            started_at_monotonic=1.0,
            last_exit_code=None,
            restart_count=0,
            message="file switch prepared",
        )
        self.pointer_commands: list[tuple[str, WebPointerInputCommand]] = []
        self.keyboard_commands: list[tuple[str, WebKeyboardCommand]] = []
        self.ime_commands: list[tuple[str, WebIMECommand]] = []
        self.ime_probe_calls: list[str] = []
        self.ime_rects: dict[str, WebIMEViewportRect] = {}
        self.ime_rects_by_source: dict[tuple[str, WebIMEViewportRectSource], WebIMEViewportRect] = {}
        self.next_ime_probe_rects: dict[str, WebIMEViewportRect] = {}
        self.geometry_updates: list[tuple[str, WebWindowRect]] = []
        self.surface_geometry_updates: list[tuple[str, WebSurfaceScreenGeometry]] = []
        self.fail_geometry_session_ids: set[str] = set()
        self.fail_draw = False
        self.draw_results: tuple[WebFrameDrawResult, ...] | None = None
        self.draw_session_results: tuple[tuple[str, WebFrameDrawResult], ...] | None = None
        self.pump_message_count = 2
        self.next_flush_delay: float | None = None
        self.draw_event_log: list[str] | None = None
        self.frame_ready_by_session: dict[str, HelperFrameReady] = {}
        self.lifecycle_draw_needed = False
        self.lifecycle_draw_advances = 0

    def needs_lifecycle_draw_context(self) -> bool:
        return self.lifecycle_draw_needed

    def advance_lifecycle_in_draw_context(self) -> None:
        self.lifecycle_draw_advances += 1

    def close_session(self, session_id: str) -> WebSessionInfo:
        self.lifecycle_events.append(f"close:{session_id}")
        self.closed_session_ids.append(session_id)
        if session_id in self.fail_close_session_ids:
            raise WebSessionError(WebSessionErrorCode.WEB_WINDOW_DISPOSE_FAILED, "close failed")
        session = {item.session_id: item for item in self.sessions}.get(session_id)
        if session is None:
            raise WebSessionError("target_session_not_found", "session missing")
        closed = replace(session, status=WebSessionStatus.CLOSED, message="closed")
        self.sessions = tuple(closed if item.session_id == session_id else item for item in self.sessions)
        return closed

    def teardown(self) -> WebHelperProcessInfo:
        self.lifecycle_events.append("teardown")
        self.teardown_calls += 1
        return WebHelperProcessInfo(
            status=WebHelperStatus.STOPPED,
            pid=None,
            executable=None,
            working_dir=None,
            data_root=None,
            started_at_monotonic=None,
            last_exit_code=None,
            restart_count=0,
            message="teardown",
        )

    def prepare_for_file_switch(self) -> WebHelperProcessInfo:
        self.lifecycle_events.append("prepare_for_file_switch")
        self.prepare_for_file_switch_calls += 1
        for session in tuple(self.sessions):
            if session.status not in {WebSessionStatus.CLOSED, WebSessionStatus.ERROR}:
                self.close_session(session.session_id)
        return self.prepare_for_file_switch_result

    def dispatch_pointer_input(
        self,
        session_id: str,
        command: WebPointerInputCommand,
    ) -> WebHelperProcessInfo:
        self.pointer_commands.append((session_id, command))
        return WebHelperProcessInfo(
            status=WebHelperStatus.RUNNING,
            pid=100,
            executable=None,
            working_dir=None,
            data_root=None,
            started_at_monotonic=1.0,
            last_exit_code=None,
            restart_count=0,
            message="pointer dispatched",
        )

    def dispatch_keyboard_input(
        self,
        session_id: str,
        command: WebKeyboardCommand,
    ) -> WebHelperProcessInfo:
        self.keyboard_commands.append((session_id, command))
        return WebHelperProcessInfo(
            status=WebHelperStatus.RUNNING,
            pid=100,
            executable=None,
            working_dir=None,
            data_root=None,
            started_at_monotonic=1.0,
            last_exit_code=None,
            restart_count=0,
            message="keyboard dispatched",
        )

    def dispatch_ime_input(
        self,
        session_id: str,
        command: WebIMECommand,
    ) -> WebHelperProcessInfo:
        self.ime_commands.append((session_id, command))
        return WebHelperProcessInfo(
            status=WebHelperStatus.RUNNING,
            pid=100,
            executable=None,
            working_dir=None,
            data_root=None,
            started_at_monotonic=1.0,
            last_exit_code=None,
            restart_count=0,
            message="ime dispatched",
        )

    def read_ime_viewport_rect(
        self,
        session_id: str,
        *,
        source_preference: tuple[WebIMEViewportRectSource, ...] = (),
    ) -> WebIMEViewportRect | None:
        if source_preference:
            for source in source_preference:
                rect = self.ime_rects_by_source.get((session_id, source))
                if rect is not None:
                    return rect
        rect = self.ime_rects.get(session_id)
        if rect is None:
            return None
        if source_preference and rect.source not in source_preference:
            return None
        return rect

    def request_ime_viewport_rect_probe(self, session_id: str) -> WebHelperProcessInfo:
        self.ime_probe_calls.append(session_id)
        next_rect = self.next_ime_probe_rects.get(session_id)
        if next_rect is not None:
            self.ime_rects[session_id] = next_rect
            self.ime_rects_by_source[(session_id, next_rect.source)] = next_rect
        return WebHelperProcessInfo(
            status=WebHelperStatus.RUNNING,
            pid=100,
            executable=None,
            working_dir=None,
            data_root=None,
            started_at_monotonic=1.0,
            last_exit_code=None,
            restart_count=0,
            message="ime probe requested",
        )

    def update_visible_session_geometry(
        self,
        session_id: str,
        *,
        rect: WebWindowRect,
        css_viewport_size: WebViewportSize,
        pixel_size: WebBackingPixelSize,
        scale_factor: float,
    ) -> WebSessionInfo:
        self.geometry_updates.append((session_id, rect))
        if session_id in self.fail_geometry_session_ids:
            raise WebSessionError("geometry_update_failed", "geometry update failed")
        session = {item.session_id: item for item in self.sessions}.get(session_id)
        if session is None:
            raise WebSessionError("target_session_not_found", "session missing")
        updated = replace(
            session,
            rect=rect,
            css_viewport_size=css_viewport_size,
            pixel_size=pixel_size,
            scale_factor=scale_factor,
        )
        self.sessions = tuple(updated if item.session_id == session_id else item for item in self.sessions)
        return updated

    def resize_visible_session_geometry(
        self,
        session_id: str,
        *,
        rect: WebWindowRect,
        css_viewport_size: WebViewportSize,
        pixel_size: WebBackingPixelSize,
        scale_factor: float,
        resize_direction: tuple[int, int] = (0, 0),
    ) -> WebSessionInfo:
        return self.update_visible_session_geometry(
            session_id, rect=rect, css_viewport_size=css_viewport_size, pixel_size=pixel_size, scale_factor=scale_factor
        )

    def visible_resize_pending(self, session_id: str) -> bool:
        return False

    def sync_visible_session_surface_geometry(
        self,
        session_id: str,
        geometry: WebSurfaceScreenGeometry,
    ) -> WebHelperProcessInfo:
        self.surface_geometry_updates.append((session_id, geometry))
        return WebHelperProcessInfo(
            status=WebHelperStatus.RUNNING,
            pid=100,
            executable=None,
            working_dir=None,
            data_root=None,
            started_at_monotonic=1.0,
            last_exit_code=None,
            restart_count=0,
            message="surface geometry synced",
        )

    def draw_visible_session_results(
        self,
        *,
        session_ids: tuple[str, ...] | None = None,
        display_refresh_hz: float | None = None,
    ) -> tuple[tuple[str, WebFrameDrawResult], ...]:
        self.draw_calls += 1
        self.draw_session_calls.append(session_ids)
        self.draw_display_refresh_calls.append(display_refresh_hz)
        if self.draw_event_log is not None:
            self.draw_event_log.append("draw")
        if self.fail_draw:
            raise WebSessionError(WebSessionErrorCode.UNKNOWN_DRAW_FAILURE, "draw failed")
        if self.draw_session_results is not None:
            return self.draw_session_results
        result_session_ids = (
            tuple(session.session_id for session in self.sessions) if session_ids is None else session_ids
        )
        if self.draw_results is not None:
            return tuple(zip(result_session_ids, self.draw_results, strict=False))
        if session_ids is None:
            return tuple((session_id, _draw_result()) for session_id in result_session_ids)
        return tuple((session_id, _draw_result()) for session_id in session_ids)

    def pump_webui_messages(self, session_id: str) -> int:
        self.pump_calls.append(session_id)
        if self.draw_event_log is not None:
            self.draw_event_log.append("pump")
        if session_id in self.fail_pump_session_ids:
            raise WebSessionError(WebSessionErrorCode.FRAME_RECEIVE_FAILED, "pump failed")
        return self.pump_message_count

    def take_frame_ready(self, session_id: str) -> HelperFrameReady | None:
        return self.frame_ready_by_session.pop(session_id, None)

    def next_webui_flush_delay(self) -> float | None:
        return self.next_flush_delay

    def list_sessions(self) -> tuple[WebSessionInfo, ...]:
        return self.sessions

    def list_active_sessions(self) -> tuple[WebSessionInfo, ...]:
        return tuple(
            session
            for session in self.sessions
            if session.status not in {WebSessionStatus.CLOSED, WebSessionStatus.ERROR}
        )

    def get_session(self, session_id: str) -> WebSessionInfo | None:
        return {session.session_id: session for session in self.sessions}.get(session_id)


class _FakeLoopBackend:
    def __init__(self, *, area_key: WebHostAreaKey | None = None) -> None:
        self.area_key = area_key
        self.live_area_keys: tuple[WebHostAreaKey, ...] = () if area_key is None else (area_key,)
        self.fullscreen_window_pointers: set[int] = set()
        self.area_space_pointers: dict[WebHostAreaKey, tuple[int, ...]] = {}
        self.draw_callbacks: list[Callable[[], object]] = []
        self.timer_callbacks: list[Callable[[], float | None]] = []
        self.timer_first_intervals: list[float] = []
        self.timer_persistent_flags: list[bool] = []
        self.removed_handlers: list[object] = []
        self.redraw_count = 0
        self.redraw_area_key_calls: list[tuple[WebHostAreaKey, ...] | None] = []
        self.app_handlers: dict[str, list[Callable[..., None]]] = {}
        self.app_handler_persistent: dict[str, list[bool]] = {}
        self.app_handler_events: list[str] = []
        self.blend_event_log: list[str] = []
        self.display_refresh_hz: float | None = None
        self.fail_timer_query = False
        self.fail_draw_registration = False
        self.fail_timer_registration = False
        self.fail_redraw = False
        self.fail_app_handler_append: str | None = None
        self.fail_app_handler_remove: str | None = None

    def add_bindable_draw_handlers(
        self,
        callback: Callable[[], object],
        args: Sequence[object] = (),
        *,
        region_type: str = "WINDOW",
        draw_type: str = "POST_PIXEL",
    ) -> dict[str, object]:
        del args, region_type, draw_type
        if self.fail_draw_registration:
            raise RuntimeError("draw registration failed")
        self.draw_callbacks.append(callback)
        return {"VIEW_3D": "draw-handler"}

    def raise_bindable_draw_handlers(
        self,
        callback: Callable[[], object],
        previous_handles: dict[str, object],
        args: Sequence[object] = (),
        *,
        region_type: str = "WINDOW",
        draw_type: str = "POST_PIXEL",
    ) -> dict[str, object]:
        del args, region_type, draw_type
        if self.fail_draw_registration:
            raise RuntimeError("draw registration failed")
        self.draw_callbacks.append(callback)
        self.removed_handlers.append(previous_handles)
        return {"VIEW_3D": "draw-handler"}

    def remove_bindable_draw_handlers(self, handles: dict[str, object], *, region_type: str = "WINDOW") -> None:
        del region_type
        self.removed_handlers.append(handles)

    def register_timer(
        self,
        callback: Callable[[], float | None],
        *,
        first_interval: float = 0.0,
        persistent: bool = False,
    ) -> object:
        if self.fail_timer_registration:
            raise RuntimeError("timer registration failed")
        self.timer_callbacks.append(callback)
        self.timer_first_intervals.append(first_interval)
        self.timer_persistent_flags.append(persistent)
        return callback

    def unregister_timer(self, callback: Callable[[], float | None]) -> None:
        index = self.timer_callbacks.index(callback)
        self.timer_callbacks.pop(index)
        self.timer_first_intervals.pop(index)
        self.timer_persistent_flags.pop(index)

    def is_timer_registered(self, callback: Callable[[], float | None]) -> bool:
        if self.fail_timer_query:
            raise RuntimeError("timer registry unavailable")
        return callback in self.timer_callbacks

    def tag_bindable_redraw(self, area_keys: tuple[WebHostAreaKey, ...] | None = None, *, force: bool = False) -> bool:
        del force
        if self.fail_redraw:
            raise RuntimeError("redraw failed")
        self.redraw_area_key_calls.append(area_keys)
        self.redraw_count += 1
        return True

    def run_with_alpha_blend(
        self,
        callback: Callable[[], tuple[tuple[str, WebFrameDrawResult], ...]],
    ) -> tuple[tuple[str, WebFrameDrawResult], ...]:
        self.blend_event_log.append("blend-enter")
        try:
            return callback()
        finally:
            self.blend_event_log.append("blend-exit")

    def current_context_area_key(self) -> WebHostAreaKey | None:
        return self.area_key

    def current_context_area_space_pointers(self) -> tuple[int, ...]:
        if self.area_key is None:
            return ()
        return self.area_space_pointers.get(self.area_key, (self.area_key.area_pointer,))

    def list_bindable_area_keys(self) -> tuple[WebHostAreaKey, ...]:
        return self.live_area_keys

    def list_window_area_lifecycle_snapshots(self) -> tuple[WebHostWindowLifecycleSnapshot, ...]:
        areas_by_window: dict[int, list[WebHostAreaLifecycleSnapshot]] = {}
        for area_key in self.live_area_keys:
            areas_by_window.setdefault(area_key.window_pointer, []).append(
                WebHostAreaLifecycleSnapshot(
                    area_key=area_key,
                    space_pointers=self.area_space_pointers.get(area_key, (area_key.area_pointer,)),
                )
            )
        window_pointers = set(areas_by_window).union(self.fullscreen_window_pointers)
        return tuple(
            WebHostWindowLifecycleSnapshot(
                window_pointer=window_pointer,
                fullscreen=window_pointer in self.fullscreen_window_pointers,
                areas=tuple(areas_by_window.get(window_pointer, ())),
            )
            for window_pointer in sorted(window_pointers)
        )

    def current_display_refresh_hz(self, *, area_key: WebHostAreaKey | None = None) -> float | None:
        del area_key
        return self.display_refresh_hz

    def append_app_handler(
        self,
        handler_name: str,
        callback: Callable[..., None],
        *,
        persistent: bool = False,
    ) -> Callable[..., None] | None:
        self.app_handler_events.append(f"append:{handler_name}")
        if self.fail_app_handler_append == handler_name:
            raise RuntimeError(f"append failed: {handler_name}")
        self.app_handlers.setdefault(handler_name, []).append(callback)
        self.app_handler_persistent.setdefault(handler_name, []).append(persistent)
        return callback

    def remove_app_handler(self, handler_name: str, callback: Callable[..., None]) -> None:
        self.app_handler_events.append(f"remove:{handler_name}")
        if self.fail_app_handler_remove == handler_name:
            raise RuntimeError(f"remove failed: {handler_name}")
        index = self.app_handlers.get(handler_name, []).index(callback)
        self.app_handlers.get(handler_name, []).pop(index)
        self.app_handler_persistent.get(handler_name, []).pop(index)


@dataclass(slots=True)
class _FakeWebInputEvent:
    raw_type: str
    raw_value: str
    key: str
    unicode: str
    modifiers: WebKeyModifiers
    is_key_press: bool
    has_shift: bool
    has_ctrl: bool
    has_alt: bool
    has_primary_shortcut_modifier: bool


def _text_input_event(text: str) -> _FakeWebInputEvent:
    return _key_event("", unicode=text, raw_type="TEXTINPUT", is_key_press=False)


def _key_event(
    key: str,
    *,
    unicode: str = "",
    raw_type: str | None = None,
    is_key_press: bool = True,
    ctrl: bool = False,
    shift: bool = False,
    alt: bool = False,
    oskey: bool = False,
) -> _FakeWebInputEvent:
    modifiers: list[str] = []
    if shift:
        modifiers.append("SHIFT")
    if ctrl:
        modifiers.append("CTRL")
    if alt:
        modifiers.append("ALT")
    if oskey:
        modifiers.append("OSKEY")
    return _FakeWebInputEvent(
        raw_type=key if raw_type is None else raw_type,
        raw_value="PRESS" if is_key_press else "RELEASE",
        key=key,
        unicode=unicode,
        modifiers=tuple(modifiers),
        is_key_press=is_key_press,
        has_shift=shift,
        has_ctrl=ctrl,
        has_alt=alt,
        has_primary_shortcut_modifier=ctrl or oskey,
    )


def _keyboard_payloads(
    *results: WebHostKeyboardDispatchResult,
) -> tuple[tuple[WebKeyboardInputKind, str], ...]:
    payloads: list[tuple[WebKeyboardInputKind, str]] = []
    for result in results:
        assert result.command is not None
        payloads.append((result.command.kind, result.command.payload))
    return tuple(payloads)


def _require_candidate(candidate: WebHostIMECandidateRect | None) -> WebHostIMECandidateRect:
    assert candidate is not None
    return candidate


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


def _session_from_request(
    request: WebSessionRequest,
    *,
    session_id: str = "session-main",
    status: WebSessionStatus = WebSessionStatus.WAITING_FIRST_FRAME,
    error_code: WebSessionErrorCode | None = None,
) -> WebSessionInfo:
    return WebSessionInfo(
        session_id=session_id,
        plugin_id=request.plugin_id,
        client_key=request.client_key,
        helper_key="shared-helper",
        browser_state_key=request.browser_state_key or "plugin/plugin.host",
        surface_id=f"surface-{session_id}",
        source=request.source,
        status=status,
        slot=WebSlotInfo(
            slot_id=7,
            status=WebSlotStatus.RUNNING,
            message="slot running",
        ),
        rect=request.rect,
        css_viewport_size=request.css_viewport_size,
        pixel_size=request.pixel_size,
        scale_factor=request.scale_factor,
        browser_id=None,
        document_id=f"document-{session_id}",
        current_url=request.source.value,
        title=None,
        can_go_back=False,
        can_go_forward=False,
        loading=True,
        hidden=False,
        debug_name=request.debug_name,
        created_at_monotonic=1.0,
        updated_at_monotonic=1.0,
        error_code=error_code,
        message="waiting for first frame",
        window_key=request.window_key,
        interaction=request.interaction,
    )


__all__ = (
    "_FakeEventBackend",
    "_FakeLoopBackend",
    "_FakeLoopRuntime",
    "_FakeVisibleRuntime",
    "_key_event",
    "_keyboard_payloads",
    "_require_candidate",
    "_session_from_request",
    "_text_input_event",
)


class _FakeEventBackend:
    def __init__(
        self,
        *,
        over_blocking_panel: bool = False,
        cursor_area_point: WebHostEventAreaPoint | None = None,
        drop_install_error: RuntimeError | None = None,
        drop_uninstall_error: RuntimeError | None = None,
        event_area_key: WebHostAreaKey | None = None,
        previous_area_key: WebHostAreaKey | None = None,
        previous_over_blocking_panel: bool = False,
        owner_local_point: tuple[float, float] | None = None,
        event_area_point_missing: bool = False,
        pressed_pointer_buttons: int | None = None,
    ) -> None:
        self._over_blocking_panel = over_blocking_panel
        self._cursor_area_point = cursor_area_point
        self._drop_install_error = drop_install_error
        self._drop_uninstall_error = drop_uninstall_error
        self._event_area_key = event_area_key or WebHostAreaKey(window_pointer=10, area_pointer=20)
        self._previous_area_key = previous_area_key
        self._previous_over_blocking_panel = previous_over_blocking_panel
        self._owner_local_point = owner_local_point
        self._event_area_point_missing = event_area_point_missing
        self._pressed_pointer_buttons = pressed_pointer_buttons
        self.event_operator_installs = 0
        self.event_operator_uninstalls = 0
        self.drop_installs = 0
        self.drop_uninstalls = 0
        self.redraw_requests: list[WebHostAreaKey] = []

    def install_event_operator(self, callback: WebHostEventCallback) -> bool:
        del callback
        self.event_operator_installs += 1
        return True

    def ensure_event_operator(self, window_pointer: int) -> bool:
        return window_pointer > 0

    def uninstall_event_operator(self) -> None:
        self.event_operator_uninstalls += 1
        return None

    def install_external_file_drop_handler(self) -> bool:
        self.drop_installs += 1
        if self._drop_install_error is not None:
            raise self._drop_install_error
        return True

    def uninstall_external_file_drop_handler(self) -> None:
        self.drop_uninstalls += 1
        if self._drop_uninstall_error is not None:
            raise self._drop_uninstall_error
        return None

    def area_point_from_event(self, context: object, event: object) -> WebHostEventAreaPoint | None:
        del context, event
        if self._event_area_point_missing:
            return None
        return WebHostEventAreaPoint(
            area_key=self._event_area_key,
            x=101.0,
            y=202.0,
            over_blocking_panel=self._over_blocking_panel,
            previous_area_key=self._previous_area_key,
            previous_over_blocking_panel=self._previous_over_blocking_panel,
            window_x=111.0,
            window_y=222.0,
        )

    def current_cursor_area_point(self, context: object) -> WebHostEventAreaPoint | None:
        del context
        return self._cursor_area_point

    def current_pressed_pointer_buttons(self, context: object) -> int | None:
        del context
        return self._pressed_pointer_buttons

    def clear_pointer_window_context(self, context: object) -> None:
        del context

    def request_area_redraw(self, area_key: WebHostAreaKey) -> None:
        self.redraw_requests.append(area_key)

    def area_local_point(
        self,
        context: object,
        *,
        area_key: WebHostAreaKey,
        window_x: float,
        window_y: float,
    ) -> tuple[float, float] | None:
        del context, area_key
        if self._owner_local_point is not None:
            return self._owner_local_point
        return (window_x, window_y)
