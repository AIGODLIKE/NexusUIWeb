from __future__ import annotations

__all__ = [
    "_fake_node_area",
    "_fake_region",
    "_fake_view3d_area",
    "_fake_window",
    "_FakeBpyEnvironment",
    "_FakeContext",
    "_FakeCursorKernel32",
    "_FakeCursorUser32",
    "_FakeDisplayUser32",
    "_FakeDrawBpyEnvironment",
    "_FakeGpuState",
    "_FakeWindow",
    "_fps_gate_refresh_hz",
    "_OperatorWithModal",
    "_paint",
    "_reset_event_operator_globals",
    "_unit_display_scale",
]

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from types import ModuleType, SimpleNamespace
from typing import Protocol, cast

import pytest

from nexus_web.backend.input.pointer import windows as backend_cursor_windows
from nexus_web.backend.viewport.display import windows as backend_display_windows
from qa.tests.runtime._runtime_test_state import reset_event_operator_state


class _FakeOperatorBase:
    pass


def _unit_display_scale(*, window_pointer: int) -> float:
    del window_pointer
    return 1.0


class _OperatorWithInvoke(Protocol):
    def invoke(self, context: object, event: object) -> set[str]: ...


class _OperatorWithModal(Protocol):
    def modal(self, context: object, event: object) -> set[str]: ...


class _FakeUtils:
    def __init__(self) -> None:
        self.registered: list[type[object]] = []
        self.unregistered: list[type[object]] = []
        self.active: set[type[object]] = set()

    def register_class(self, cls: type[object]) -> None:
        self.registered.append(cls)
        self.active.add(cls)

    def is_registered_class(self, cls: type[object]) -> bool:
        return cls in self.active

    def unregister_class(self, cls: type[object]) -> None:
        self.unregistered.append(cls)
        self.active.remove(cls)


class _FakeWindowManager:
    def __init__(self, windows: list[object]) -> None:
        self.windows = windows
        self.modal_instances: list[object] = []
        self.timers: list[object] = []
        self.removed_timers: list[object] = []

    def modal_handler_add(self, instance: object) -> None:
        self.modal_instances.append(instance)

    def event_timer_add(self, time_step: float, *, window: object | None) -> object:
        timer = SimpleNamespace(time_step=time_step, window=window)
        self.timers.append(timer)
        return timer

    def event_timer_remove(self, timer: object) -> None:
        self.removed_timers.append(timer)


class _FakeGpuState:
    def __init__(self, *, blend: str = "NONE") -> None:
        self._blend = blend
        self.calls: list[tuple[str, str]] = []

    def blend_get(self) -> str:
        self.calls.append(("get", self._blend))
        return self._blend

    def blend_set(self, blend: str) -> None:
        self.calls.append(("set", blend))
        self._blend = blend


class _FakeWindow:
    def __init__(self, pointer: int) -> None:
        self._pointer = pointer
        self.screen = object()

    def as_pointer(self) -> int:
        return self._pointer


class _FakeContext:
    def __init__(self, *, has_window: bool = True) -> None:
        window = _FakeWindow(10) if has_window else None
        self.window: object = window
        self.window_manager = _FakeWindowManager([] if window is None else [window])

    @contextmanager
    def temp_override(self, *, window: object, screen: object) -> Iterator[object]:
        del screen
        previous = self.window
        self.window = window
        try:
            yield self
        finally:
            self.window = previous


class _FakeNexusOps:
    def __init__(
        self,
        *,
        utils: _FakeUtils,
        context: _FakeContext,
        fail_start: bool = False,
        fail_start_message: str = "start failed",
    ) -> None:
        self._utils = utils
        self._context = context
        self.fail_start = fail_start
        self.fail_start_message = fail_start_message
        self.started = 0

    def host_events(self, invoke: str) -> set[str]:
        if invoke != "INVOKE_DEFAULT":
            return {"CANCELLED"}
        if self.fail_start:
            raise RuntimeError(self.fail_start_message)
        self.started += 1
        operator_class = self._utils.registered[-1]
        operator = cast(_OperatorWithInvoke, operator_class())
        return operator.invoke(self._context, object())


class _FakeBpyEnvironment:
    def __init__(
        self,
        *,
        fail_start: bool = False,
        fail_start_message: str = "start failed",
        has_window: bool = True,
    ) -> None:
        self.module = ModuleType("bpy")
        self.utils = _FakeUtils()
        self.context = _FakeContext(has_window=has_window)
        self.ops = _FakeNexusOps(
            utils=self.utils,
            context=self.context,
            fail_start=fail_start,
            fail_start_message=fail_start_message,
        )
        self.module.__dict__["context"] = self.context
        self.module.__dict__["types"] = SimpleNamespace(Operator=_FakeOperatorBase)
        self.module.__dict__["utils"] = self.utils
        self.module.__dict__["ops"] = SimpleNamespace(nexus_web=self.ops)


class _CtypesByref(Protocol):
    _obj: object


class _MutableValue(Protocol):
    value: int


class _WinFunction:
    argtypes: object
    restype: object

    def __init__(self, callback: Callable[..., int]) -> None:
        self._callback = callback
        self.argtypes = None
        self.restype = None

    def __call__(self, *args: object) -> int:
        return self._callback(*args)


class _FakeDisplayUser32:
    EnumDisplayDevicesW: _WinFunction
    EnumDisplaySettingsW: _WinFunction

    def __init__(self, devices: tuple[tuple[str, int, int | None], ...]) -> None:
        self._devices = devices
        self.settings_calls: list[tuple[str, int]] = []
        self.EnumDisplayDevicesW = _WinFunction(self._enum_display_devices)
        self.EnumDisplaySettingsW = _WinFunction(self._enum_display_settings)

    def _enum_display_devices(self, _device: object, index: object, display_ptr: object, _flags: object) -> int:
        device_index = int(cast(int, index))
        if device_index >= len(self._devices):
            return 0
        device_name, state_flags, _refresh_hz = self._devices[device_index]
        display = cast(backend_display_windows._DisplayDeviceW, cast(_CtypesByref, display_ptr)._obj)
        display.DeviceName = device_name
        display.StateFlags = state_flags
        return 1

    def _enum_display_settings(self, device_name: object, mode: object, dev_mode_ptr: object) -> int:
        name = str(cast(str, device_name))
        self.settings_calls.append((name, int(cast(int, mode))))
        refresh_by_name = {device_name: refresh_hz for device_name, _flags, refresh_hz in self._devices}
        refresh_hz = refresh_by_name.get(name)
        if refresh_hz is None:
            return 0
        dev_mode = cast(backend_display_windows._DevModeW, cast(_CtypesByref, dev_mode_ptr)._obj)
        dev_mode.dmDisplayFrequency = refresh_hz
        return 1


class _FakeCursorUser32:
    GetForegroundWindow: _WinFunction
    WindowFromPoint: _WinFunction
    GetAncestor: _WinFunction
    GetWindowThreadProcessId: _WinFunction
    IsWindow: _WinFunction
    GetClientRect: _WinFunction
    GetCursorPos: _WinFunction
    ScreenToClient: _WinFunction
    GetAsyncKeyState: _WinFunction
    GetSystemMetrics: _WinFunction

    def __init__(
        self,
        *,
        hwnd: int = 100,
        process_id: int = 200,
        client_height: int = 600,
        pressed_virtual_keys: tuple[int, ...] = (),
        swapped_buttons: bool = False,
        thread_id: int = 300,
    ) -> None:
        self.hwnd = hwnd
        self.process_id = process_id
        self.client_height = client_height
        self.pressed_virtual_keys = frozenset(pressed_virtual_keys)
        self.swapped_buttons = swapped_buttons
        self.thread_id = thread_id
        self.GetForegroundWindow = _WinFunction(lambda: hwnd)
        self.WindowFromPoint = _WinFunction(self._window_from_point)
        self.GetAncestor = _WinFunction(self._get_ancestor)
        self.GetWindowThreadProcessId = _WinFunction(self._get_window_thread_process_id)
        self.IsWindow = _WinFunction(self._is_window)
        self.GetClientRect = _WinFunction(self._get_client_rect)
        self.GetCursorPos = _WinFunction(self._get_cursor_pos)
        self.ScreenToClient = _WinFunction(self._screen_to_client)
        self.GetAsyncKeyState = _WinFunction(self._get_async_key_state)
        self.GetSystemMetrics = _WinFunction(self._get_system_metrics)

    def _get_async_key_state(self, virtual_key: object) -> int:
        return 0x8000 if int(cast(int, virtual_key)) in self.pressed_virtual_keys else 0

    def _window_from_point(self, _point: object) -> int:
        return self.hwnd + 1

    def _get_ancestor(self, _window: object, _flags: object) -> int:
        return self.hwnd

    def _get_system_metrics(self, metric: object) -> int:
        return int(self.swapped_buttons and int(cast(int, metric)) == 23)

    def _get_window_thread_process_id(self, _hwnd: object, pid_ptr: object) -> int:
        cast(_MutableValue, cast(_CtypesByref, pid_ptr)._obj).value = self.process_id
        return self.thread_id

    def _is_window(self, _hwnd: object) -> int:
        return 1

    def _get_client_rect(self, _hwnd: object, rect_ptr: object) -> int:
        rect = cast(backend_cursor_windows.RECT, cast(_CtypesByref, rect_ptr)._obj)
        rect.left = 0
        rect.top = 0
        rect.right = 800
        rect.bottom = self.client_height
        return 1

    def _get_cursor_pos(self, point_ptr: object) -> int:
        point = cast(backend_cursor_windows.POINT, cast(_CtypesByref, point_ptr)._obj)
        point.x = 500
        point.y = 300
        return 1

    def _screen_to_client(self, _hwnd: object, point_ptr: object) -> int:
        point = cast(backend_cursor_windows.POINT, cast(_CtypesByref, point_ptr)._obj)
        point.x = 120
        point.y = 30
        return 1


class _FakeCursorKernel32:
    GetCurrentProcessId: _WinFunction
    GetCurrentThreadId: _WinFunction

    def __init__(self, *, process_id: int = 200, thread_id: int = 300) -> None:
        self.GetCurrentProcessId = _WinFunction(lambda: process_id)
        self.GetCurrentThreadId = _WinFunction(lambda: thread_id)


def _reset_event_operator_globals(monkeypatch: pytest.MonkeyPatch) -> None:
    del monkeypatch
    reset_event_operator_state()


def _fps_gate_refresh_hz(*, window_pointer: int | None = None) -> float:
    del window_pointer
    return 144.0


def _fake_region(region_type: str, x: int, y: int, width: int, height: int) -> object:
    return SimpleNamespace(type=region_type, x=x, y=y, width=width, height=height)


def _fake_view3d_area(regions: list[object], *, area_pointer: int = 2) -> object:
    return SimpleNamespace(type="VIEW_3D", as_pointer=lambda: area_pointer, regions=regions)


def _fake_node_area(
    *,
    area_pointer: int,
    tree_type: str,
    regions: list[object] | None = None,
) -> object:
    return SimpleNamespace(
        type="NODE_EDITOR",
        as_pointer=lambda: area_pointer,
        regions=[_fake_region("WINDOW", 0, 0, 800, 600)] if regions is None else regions,
        spaces=SimpleNamespace(active=SimpleNamespace(type="NODE_EDITOR", tree_type=tree_type)),
    )


def _fake_window(*, window_pointer: int, areas: tuple[object, ...], fullscreen: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        as_pointer=lambda: window_pointer,
        screen=SimpleNamespace(areas=areas, show_fullscreen=fullscreen),
    )


class _FakeDrawSpace:
    """Minimal ``bpy.types.SpaceView3D`` stand-in tracking registered handlers."""

    def __init__(self) -> None:
        self.handlers: dict[str, Callable[..., None]] = {}
        self._next = 0

    def draw_handler_add(
        self,
        callback: Callable[..., None],
        args: tuple[object, ...],
        region_type: str,
        draw_type: str,
    ) -> str:
        del args, region_type, draw_type
        self._next += 1
        handle = f"handle-{self._next}"
        self.handlers[handle] = callback
        return handle

    def draw_handler_remove(self, handle: str, region_type: str) -> None:
        del region_type
        self.handlers.pop(handle, None)


class _FakeDrawBpyEnvironment:
    """Fake ``bpy`` faithfully modelling the draw-handler generation namespace."""

    def __init__(self) -> None:
        self.module = ModuleType("bpy")
        self.space = _FakeDrawSpace()
        self.driver_namespace: dict[str, object] = {}
        self.module.__dict__["types"] = SimpleNamespace(SpaceView3D=self.space)
        self.module.__dict__["app"] = SimpleNamespace(driver_namespace=self.driver_namespace)


def _paint(space: _FakeDrawSpace, handles: dict[str, object]) -> None:
    handle = handles["VIEW_3D"]
    assert isinstance(handle, str)
    space.handlers[handle]()
