from __future__ import annotations

import ctypes
import threading
from collections.abc import Iterator
from ctypes import wintypes
from typing import cast

import pytest
from typing_extensions import override

from nexus_web.runtime.input import windows_native_window
from nexus_web.runtime.input.ime.platform.protocols import IMEBindContext, IMECompositionRect, IMETextDocumentSnapshot
from nexus_web.runtime.input.ime.platform.windows import service as win_service
from nexus_web.runtime.input.ime.platform.windows import tsf_bridge as win_tsf_bridge
from nexus_web.runtime.input.ime.platform.windows.positioning import (
    WindowsIMEClientRect,
    WindowsIMEGeometrySnapshot,
    WindowsIMEScreenRect,
)


class _FakeHook:
    def __init__(self, *, install_result: bool = True) -> None:
        self.hwnd: int | None = None
        self._install_result = install_result
        self.uninstall_calls = 0

    def install(self, *, hwnd: int, on_message: object) -> bool:
        del on_message
        if not self._install_result:
            return False
        self.hwnd = hwnd
        return True

    def is_target_valid(self) -> bool:
        return True

    def uninstall(self) -> None:
        self.uninstall_calls += 1
        self.hwnd = None


class _FakeTSF:
    is_composing = False
    is_transient_ascii_deferred = False
    has_transient_ascii_preedit = False
    has_pending_teardown = False

    def __init__(self) -> None:
        self.updates: list[tuple[int, tuple[int, int, int, int] | None, tuple[int, int, int, int] | None, object]] = []
        self.invalidate_calls = 0
        self.shutdown_calls = 0
        self.finalize_calls = 0

    def finalize_transient_ascii_preedit(self) -> bool:
        self.finalize_calls += 1
        was_deferred = self.is_transient_ascii_deferred
        self.is_transient_ascii_deferred = False
        self.is_composing = False
        self.has_transient_ascii_preedit = False
        return was_deferred

    def update_layout(
        self,
        *,
        hwnd: int,
        view_screen_rect: tuple[int, int, int, int] | None,
        text_screen_rect: tuple[int, int, int, int] | None,
        document: object,
        range_rect_provider: object,
    ) -> object:
        del range_rect_provider
        self.updates.append((hwnd, view_screen_rect, text_screen_rect, document))

        class _Status:
            is_ok = True
            is_layout_cached = False

        return _Status()

    def invalidate_layout_cache(self) -> None:
        self.invalidate_calls += 1

    def shutdown(self) -> None:
        self.shutdown_calls += 1


@pytest.fixture(autouse=True)
def enable_windows_platform_guards(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(win_service, "IS_WINDOWS", True)
    monkeypatch.setattr(win_tsf_bridge, "IS_WINDOWS", True)
    windows_native_window.clear_windows_native_windows()
    yield
    windows_native_window.clear_windows_native_windows()


def _new_test_service(*, hook: _FakeHook, tsf: _FakeTSF) -> win_service.WindowsIMEService:
    service = object.__new__(win_service.WindowsIMEService)
    service._binding = win_service.WindowsBindingState()
    service._space_keys = win_service.SpaceKeyOwnership()
    service._enter_keys = win_service.EnterKeyOwnership()
    service._hook = cast(win_service.HookRuntime, hook)
    service._tsf_runtime = cast(win_service.TSFLayoutBridge, tsf)
    service._imm32 = None
    service._active = False
    service._binding_context = None
    service._imm32_composing = False
    service._system_caret_hwnd = None
    service._system_caret_size = None
    service._system_caret_active = False
    service._state_lock = threading.RLock()
    service._atexit_registered = True
    service._initialized = True
    return service


@pytest.mark.parametrize("released_before_host", [False, True])
def test_space_ownership_survives_commit_and_native_release(released_before_host: bool) -> None:
    keys = win_service.SpaceKeyOwnership()
    keys.observe(pressed=True, repeat=False, owned=True)
    # Composition has ended before Blender handles the confirming press.
    keys.observe(pressed=True, repeat=True, owned=False)
    if released_before_host:
        keys.observe(pressed=False, repeat=False, owned=False)
    assert keys.consume(pressed=True) is True
    assert keys.consume(pressed=True) is True
    if not released_before_host:
        keys.observe(pressed=False, repeat=False, owned=False)
    assert keys.consume(pressed=False) is True
    keys.observe(pressed=True, repeat=False, owned=False)
    assert keys.consume(pressed=True) is False
    keys.observe(pressed=False, repeat=False, owned=False)
    assert keys.consume(pressed=False) is False


def test_space_ownership_survives_host_release_before_native_release() -> None:
    keys = win_service.SpaceKeyOwnership()
    keys.observe(pressed=True, repeat=False, owned=True)
    assert keys.consume(pressed=True) is True
    assert keys.consume(pressed=False) is True
    # Native TSF OnKeyTraceUp can arrive after Blender has already dispatched RELEASE.
    keys.observe(pressed=False, repeat=False, owned=False)
    keys.observe(pressed=True, repeat=False, owned=True)
    keys.observe(pressed=False, repeat=False, owned=False)
    assert keys.consume(pressed=True) is True
    assert keys.consume(pressed=False) is True


def test_space_queued_cycles_keep_ordinary_spaces_and_allow_blender_repeat_coalescing() -> None:
    keys = win_service.SpaceKeyOwnership()
    for owned in (True, False, True, False):
        keys.observe(pressed=True, repeat=False, owned=owned)
        for _ in range(8):
            keys.observe(pressed=True, repeat=True, owned=not owned)
        keys.observe(pressed=False, repeat=False, owned=False)
    for owned in (True, False, True, False):
        assert keys.consume(pressed=True) is owned
        assert keys.consume(pressed=True) is owned
        assert keys.consume(pressed=False) is owned


@pytest.mark.parametrize("repeat_seen", [False, True])
def test_space_hold_entering_focus_does_not_poison_next_confirmation(repeat_seen: bool) -> None:
    keys = win_service.SpaceKeyOwnership()
    if repeat_seen:
        keys.observe(pressed=True, repeat=True, owned=True)
        assert keys.consume(pressed=True) is None
    keys.observe(pressed=False, repeat=False, owned=False)
    assert keys.consume(pressed=False) is None
    keys.observe(pressed=True, repeat=False, owned=True)
    assert keys.consume(pressed=True) is True
    keys.observe(pressed=False, repeat=False, owned=False)
    assert keys.consume(pressed=False) is True


def test_space_focus_reset_discards_pending_cycles_and_unmatched_events() -> None:
    keys = win_service.SpaceKeyOwnership()
    keys.observe(pressed=True, repeat=False, owned=True)
    keys.observe(pressed=False, repeat=False, owned=False)
    keys.clear()
    # A cancellation/mouse commit does not itself produce a key observation.
    keys.observe(pressed=True, repeat=False, owned=False)
    assert keys.consume(pressed=True) is False
    keys.observe(pressed=False, repeat=False, owned=False)
    assert keys.consume(pressed=False) is False
    # An impossible ordering must not reuse later observations as earlier keys.
    assert keys.consume(pressed=True) is None
    keys.observe(pressed=True, repeat=False, owned=True)
    assert keys.consume(pressed=True) is None
    keys.clear()
    keys.observe(pressed=True, repeat=False, owned=True)
    assert keys.consume(pressed=True) is True


@pytest.mark.parametrize("owned", [False, True])
def test_space_unmatched_host_release_cannot_lend_previous_ownership(owned: bool) -> None:
    keys = win_service.SpaceKeyOwnership()
    keys.observe(pressed=True, repeat=False, owned=owned)
    keys.observe(pressed=False, repeat=False, owned=False)
    assert keys.consume(pressed=False) is None
    keys.observe(pressed=True, repeat=False, owned=not owned)
    assert keys.consume(pressed=True) is None


def test_shutdown_retains_service_until_owner_thread_finishes_tsf_teardown(monkeypatch: pytest.MonkeyPatch) -> None:
    tsf = _FakeTSF()
    tsf.has_pending_teardown = True
    service = _new_test_service(hook=_FakeHook(), tsf=tsf)
    unregistered: list[object] = []
    monkeypatch.setattr(win_service.atexit, "unregister", unregistered.append)
    service.shutdown()
    assert service._initialized
    assert service._atexit_registered
    assert service._tsf_runtime is cast(win_service.TSFLayoutBridge, tsf)
    assert unregistered == []
    tsf.has_pending_teardown = False
    service.shutdown()
    assert not service._initialized
    assert not service._atexit_registered
    assert unregistered == [service.shutdown]


def test_shutdown_releases_hook_and_atexit_owner_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    unregistered: list[object] = []

    def unregister(callback: object) -> None:
        unregistered.append(callback)

    monkeypatch.setattr(win_service.atexit, "unregister", unregister)
    hook = _FakeHook()
    tsf = _FakeTSF()
    service = _new_test_service(hook=hook, tsf=tsf)

    service.shutdown()

    assert hook.uninstall_calls == 1
    assert tsf.shutdown_calls == 1
    assert service._atexit_registered is False
    assert service._initialized is False
    assert unregistered == [service.shutdown]


def test_shutdown_failure_keeps_service_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    unregistered: list[object] = []

    class FailOnceHook(_FakeHook):
        fail_once = True

        @override
        def uninstall(self) -> None:
            super().uninstall()
            if self.fail_once:
                self.fail_once = False
                raise RuntimeError("hook uninstall failed")

    def unregister(callback: object) -> None:
        unregistered.append(callback)

    def report(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(win_service.atexit, "unregister", unregister)
    monkeypatch.setattr(win_service, "report_exception", report)
    hook = FailOnceHook()
    tsf = _FakeTSF()
    service = _new_test_service(hook=hook, tsf=tsf)

    with pytest.raises(RuntimeError, match="hook uninstall failed"):
        service.shutdown()

    assert service._initialized is True
    assert service._atexit_registered is True
    assert unregistered == []
    service.shutdown()
    assert hook.uninstall_calls == 2
    assert tsf.shutdown_calls == 1
    assert service._initialized is False
    assert unregistered == [service.shutdown]


def test_prepare_bind_context_preserves_verified_foreground_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    def accept_hwnd(_hwnd: int) -> bool:
        return True

    windows_native_window.remember_windows_native_window(window_pointer=100, hwnd=500)
    monkeypatch.setattr(win_service, "is_current_process_window", accept_hwnd)
    monkeypatch.setattr(win_service, "resolve_current_process_foreground_hwnd", lambda: 500)

    win_service.prepare_bind_context(area_key=(100, 200))

    assert (
        windows_native_window.resolve_windows_native_window(
            window_pointer=100,
            validate=lambda _hwnd: True,
        )
        == 500
    )


def test_bind_context_does_not_fallback_to_blender_pointer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(win_service, "resolve_current_process_foreground_hwnd", lambda: None)

    service = object.__new__(win_service.WindowsIMEService)

    assert service._resolve_bind_context_hwnd(IMEBindContext(area_key=(100, 200))) is None
    assert (
        windows_native_window.resolve_windows_native_window(
            window_pointer=100,
            validate=lambda _hwnd: True,
        )
        is None
    )


def test_bind_context_does_not_recover_from_stale_prepared_hwnd(monkeypatch: pytest.MonkeyPatch) -> None:
    def reject_hwnd(hwnd: int) -> bool:
        del hwnd
        return False

    windows_native_window.remember_windows_native_window(window_pointer=100, hwnd=500)
    monkeypatch.setattr(win_service, "is_current_process_window", reject_hwnd)
    monkeypatch.setattr(win_service, "resolve_current_process_foreground_hwnd", lambda: 600)

    service = object.__new__(win_service.WindowsIMEService)

    assert service._resolve_bind_context_hwnd(IMEBindContext(area_key=(100, 200))) is None
    assert (
        windows_native_window.resolve_windows_native_window(
            window_pointer=100,
            validate=lambda _hwnd: True,
        )
        is None
    )


def test_bind_primes_tsf_focus_before_first_caret_rect(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve_screen_rect(hwnd: int) -> tuple[int, int, int, int]:
        del hwnd
        return (1, 2, 300, 400)

    def resolve_hwnd(self: win_service.WindowsIMEService, context: IMEBindContext) -> int:
        del self, context
        return 500

    monkeypatch.setattr(win_service, "resolve_window_screen_rect", resolve_screen_rect)
    monkeypatch.setattr(win_service.WindowsIMEService, "_resolve_bind_context_hwnd", resolve_hwnd)

    fake_hook = _FakeHook()
    fake_tsf = _FakeTSF()
    service = _new_test_service(hook=fake_hook, tsf=fake_tsf)

    widget = object()

    def on_result(text: str) -> None:
        del text

    bound = service.bind(widget, on_result, bind_context=IMEBindContext(area_key=(100, 200)))

    assert bound is True
    assert fake_hook.hwnd == 500
    assert fake_tsf.updates == [(500, (1, 2, 300, 400), None, None)]


def test_set_composition_rect_does_not_use_caret_rect_as_view_rect(monkeypatch: pytest.MonkeyPatch) -> None:
    geometry = WindowsIMEGeometrySnapshot(
        client_rect=WindowsIMEClientRect(
            anchor_x=5,
            anchor_y=6,
            anchor_right=6,
            anchor_bottom=18,
            left=5,
            top=6,
            right=6,
            bottom=18,
        ),
        screen_rect=WindowsIMEScreenRect(left=50, top=60, right=51, bottom=72),
    )

    def resolve_geometry(rect: IMECompositionRect, *, hwnd: int) -> WindowsIMEGeometrySnapshot:
        del rect, hwnd
        return geometry

    def missing_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
        del hwnd
        return None

    monkeypatch.setattr(win_service, "resolve_geometry_snapshot", resolve_geometry)
    monkeypatch.setattr(win_service, "resolve_window_screen_rect", missing_window_rect)
    monkeypatch.setattr(win_service, "get_user32", lambda: None)

    fake_hook = _FakeHook()
    fake_hook.hwnd = 500
    fake_tsf = _FakeTSF()
    service = _new_test_service(hook=fake_hook, tsf=fake_tsf)
    service._active = True
    widget = object()
    service._binding.bind(widget)

    applied = service.set_composition_rect(
        IMECompositionRect(region_x=0, region_y=0, x=1.0, y=2.0, width=1.0, height=12.0),
        owner=widget,
    )

    assert applied is True
    assert fake_tsf.updates == [(500, None, (50, 60, 51, 72), None)]


def test_set_composition_rect_uses_surface_rect_as_tsf_view_rect(monkeypatch: pytest.MonkeyPatch) -> None:
    geometry = WindowsIMEGeometrySnapshot(
        client_rect=WindowsIMEClientRect(
            anchor_x=5,
            anchor_y=6,
            anchor_right=6,
            anchor_bottom=18,
            left=5,
            top=6,
            right=6,
            bottom=18,
        ),
        screen_rect=WindowsIMEScreenRect(left=50, top=60, right=51, bottom=72),
        surface_screen_rect=WindowsIMEScreenRect(left=100, top=120, right=400, bottom=320),
    )

    def resolve_geometry(rect: IMECompositionRect, *, hwnd: int) -> WindowsIMEGeometrySnapshot:
        del rect, hwnd
        return geometry

    def fail_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
        del hwnd
        raise AssertionError("surface rect should make hwnd client rect fallback unnecessary")

    monkeypatch.setattr(win_service, "resolve_geometry_snapshot", resolve_geometry)
    monkeypatch.setattr(win_service, "resolve_window_screen_rect", fail_window_rect)
    monkeypatch.setattr(win_service, "get_user32", lambda: None)

    fake_hook = _FakeHook()
    fake_hook.hwnd = 500
    fake_tsf = _FakeTSF()
    service = _new_test_service(hook=fake_hook, tsf=fake_tsf)
    service._active = True
    widget = object()
    service._binding.bind(widget)

    applied = service.set_composition_rect(
        IMECompositionRect(region_x=0, region_y=0, x=1.0, y=2.0, width=1.0, height=12.0),
        owner=widget,
    )

    assert applied is True
    assert fake_tsf.updates == [(500, (100, 120, 400, 320), (50, 60, 51, 72), None)]


def test_imm32_candidate_position_is_sent_before_exclusion_rects() -> None:
    class _FakeImm32:
        def __init__(self) -> None:
            self.candidate_calls: list[tuple[int, int, tuple[int, int], tuple[int, int, int, int]]] = []
            self.composition_calls: list[tuple[int, tuple[int, int]]] = []
            self.release_calls: list[tuple[int, object]] = []
            self.context = object()

        def ImmGetContext(self, hwnd: int) -> object:
            assert hwnd == 500
            return self.context

        def ImmReleaseContext(self, hwnd: int, context: object) -> bool:
            self.release_calls.append((hwnd, context))
            return True

        def ImmSetCandidateWindow(self, context: object, form_pointer: object) -> bool:
            assert context is self.context
            form = ctypes.cast(cast(ctypes.c_void_p, form_pointer), ctypes.POINTER(win_service.CANDIDATEFORM)).contents
            self.candidate_calls.append(
                (
                    int(form.dwIndex),
                    int(form.dwStyle),
                    (int(form.ptCurrentPos.x), int(form.ptCurrentPos.y)),
                    (int(form.rcArea.left), int(form.rcArea.top), int(form.rcArea.right), int(form.rcArea.bottom)),
                )
            )
            return True

        def ImmSetCompositionWindow(self, context: object, form_pointer: object) -> bool:
            assert context is self.context
            form = ctypes.cast(
                cast(ctypes.c_void_p, form_pointer), ctypes.POINTER(win_service.COMPOSITIONFORM)
            ).contents
            self.composition_calls.append((int(form.dwStyle), (int(form.ptCurrentPos.x), int(form.ptCurrentPos.y))))
            return True

    fake_hook = _FakeHook()
    fake_tsf = _FakeTSF()
    service = _new_test_service(hook=fake_hook, tsf=fake_tsf)
    fake_imm32 = _FakeImm32()
    service._imm32 = cast(ctypes.CDLL, fake_imm32)
    geometry = WindowsIMEGeometrySnapshot(
        client_rect=WindowsIMEClientRect(
            anchor_x=5,
            anchor_y=6,
            anchor_right=6,
            anchor_bottom=18,
            left=5,
            top=6,
            right=6,
            bottom=18,
        ),
        screen_rect=WindowsIMEScreenRect(left=50, top=60, right=51, bottom=72),
    )

    service._sync_imm32_candidate_window(hwnd=500, geometry=geometry)

    assert fake_imm32.candidate_calls[0] == (0, win_service.CFS_CANDIDATEPOS, (15, 6), (5, 6, 6, 18))
    assert fake_imm32.candidate_calls[1:] == [
        (0, win_service.CFS_EXCLUDE, (15, 6), (5, 6, 6, 18)),
        (1, win_service.CFS_EXCLUDE, (15, 6), (5, 6, 6, 18)),
        (2, win_service.CFS_EXCLUDE, (15, 6), (5, 6, 6, 18)),
        (3, win_service.CFS_EXCLUDE, (15, 6), (5, 6, 6, 18)),
    ]
    assert fake_imm32.composition_calls == [(win_service.CFS_FORCE_POSITION, (15, 6))]
    assert fake_imm32.release_calls == [(500, fake_imm32.context)]


def test_imm32_candidate_context_is_released_when_sync_fails() -> None:
    class _FakeImm32:
        def __init__(self) -> None:
            self.context = object()
            self.release_calls: list[tuple[int, object]] = []

        def ImmGetContext(self, hwnd: int) -> object:
            assert hwnd == 500
            return self.context

        def ImmReleaseContext(self, hwnd: int, context: object) -> bool:
            self.release_calls.append((hwnd, context))
            return True

        def ImmSetCandidateWindow(self, context: object, form_pointer: object) -> bool:
            del form_pointer
            assert context is self.context
            raise RuntimeError("candidate sync failed")

        def ImmSetCompositionWindow(self, context: object, form_pointer: object) -> bool:
            del context, form_pointer
            raise AssertionError("composition form should not run after candidate failure")

    fake_hook = _FakeHook()
    fake_tsf = _FakeTSF()
    service = _new_test_service(hook=fake_hook, tsf=fake_tsf)
    fake_imm32 = _FakeImm32()
    service._imm32 = cast(ctypes.CDLL, fake_imm32)
    geometry = WindowsIMEGeometrySnapshot(
        client_rect=WindowsIMEClientRect(
            anchor_x=5,
            anchor_y=6,
            anchor_right=6,
            anchor_bottom=18,
            left=5,
            top=6,
            right=6,
            bottom=18,
        ),
        screen_rect=WindowsIMEScreenRect(left=50, top=60, right=51, bottom=72),
    )

    service._sync_imm32_candidate_window(hwnd=500, geometry=geometry)

    assert fake_imm32.release_calls == [(500, fake_imm32.context)]


def test_imm32_candidate_sync_skips_when_context_is_missing() -> None:
    class _FakeImm32:
        def __init__(self) -> None:
            self.release_calls: list[tuple[int, object]] = []

        def ImmGetContext(self, hwnd: int) -> None:
            assert hwnd == 500
            return None

        def ImmReleaseContext(self, hwnd: int, context: object) -> bool:
            self.release_calls.append((hwnd, context))
            return True

        def ImmSetCandidateWindow(self, context: object, form_pointer: object) -> bool:
            del context, form_pointer
            raise AssertionError("candidate form should not run without a context")

        def ImmSetCompositionWindow(self, context: object, form_pointer: object) -> bool:
            del context, form_pointer
            raise AssertionError("composition form should not run without a context")

    service = _new_test_service(hook=_FakeHook(), tsf=_FakeTSF())
    fake_imm32 = _FakeImm32()
    service._imm32 = cast(ctypes.CDLL, fake_imm32)
    geometry = WindowsIMEGeometrySnapshot(
        client_rect=WindowsIMEClientRect(
            anchor_x=5,
            anchor_y=6,
            anchor_right=6,
            anchor_bottom=18,
            left=5,
            top=6,
            right=6,
            bottom=18,
        ),
        screen_rect=WindowsIMEScreenRect(left=50, top=60, right=51, bottom=72),
    )

    service._sync_imm32_candidate_window(hwnd=500, geometry=geometry)

    assert fake_imm32.release_calls == []


def test_unbind_cancels_platform_ime_composition_by_default() -> None:
    class _FakeImm32:
        def __init__(self) -> None:
            self.context = object()
            self.notify_calls: list[tuple[int, int, int]] = []

        def ImmGetContext(self, hwnd: int) -> object:
            assert hwnd == 500
            return self.context

        def ImmReleaseContext(self, hwnd: int, context: object) -> bool:
            assert hwnd == 500
            assert context is self.context
            return True

        def ImmNotifyIME(self, context: object, action: int, index: int, value: int) -> bool:
            assert context is self.context
            self.notify_calls.append((action, index, value))
            return True

    fake_hook = _FakeHook()
    fake_hook.hwnd = 500
    service = _new_test_service(hook=fake_hook, tsf=_FakeTSF())
    fake_imm32 = _FakeImm32()
    service._imm32 = cast(ctypes.CDLL, fake_imm32)

    service._release_platform_ime_composition(disposition="cancel")

    assert fake_imm32.notify_calls == [
        (win_service.NI_COMPOSITIONSTR, win_service.CPS_CANCEL, 0),
        (win_service.NI_CLOSECANDIDATE, 0, 0),
    ]


def test_explicit_complete_platform_ime_composition_uses_complete() -> None:
    class _FakeImm32:
        def __init__(self) -> None:
            self.context = object()
            self.notify_calls: list[tuple[int, int, int]] = []

        def ImmGetContext(self, hwnd: int) -> object:
            assert hwnd == 500
            return self.context

        def ImmReleaseContext(self, hwnd: int, context: object) -> bool:
            assert hwnd == 500
            assert context is self.context
            return True

        def ImmNotifyIME(self, context: object, action: int, index: int, value: int) -> bool:
            assert context is self.context
            self.notify_calls.append((action, index, value))
            return True

    fake_hook = _FakeHook()
    fake_hook.hwnd = 500
    service = _new_test_service(hook=fake_hook, tsf=_FakeTSF())
    fake_imm32 = _FakeImm32()
    service._imm32 = cast(ctypes.CDLL, fake_imm32)

    service._release_platform_ime_composition(disposition="complete")

    assert fake_imm32.notify_calls == [
        (win_service.NI_COMPOSITIONSTR, win_service.CPS_COMPLETE, 0),
        (win_service.NI_CLOSECANDIDATE, 0, 0),
    ]


def test_imm32_composition_release_context_survives_notify_failure() -> None:
    class _FakeImm32:
        def __init__(self) -> None:
            self.context = object()
            self.release_calls: list[tuple[int, object]] = []

        def ImmGetContext(self, hwnd: int) -> object:
            assert hwnd == 500
            return self.context

        def ImmReleaseContext(self, hwnd: int, context: object) -> bool:
            self.release_calls.append((hwnd, context))
            return True

        def ImmNotifyIME(self, context: object, action: int, index: int, value: int) -> bool:
            del action, index, value
            assert context is self.context
            raise RuntimeError("notify failed")

    fake_hook = _FakeHook()
    fake_hook.hwnd = 500
    service = _new_test_service(hook=fake_hook, tsf=_FakeTSF())
    fake_imm32 = _FakeImm32()
    service._imm32 = cast(ctypes.CDLL, fake_imm32)

    service._release_platform_ime_composition(disposition="cancel")

    assert fake_imm32.release_calls == [(500, fake_imm32.context)]


def test_tsf_shutdown_releases_transient_ascii_preedit_state() -> None:
    bridge = win_service.TSFLayoutBridge()
    bridge._transient_ascii_preedit_active = True
    bridge._composition.activate()
    bridge._layout.snapshot = IMETextDocumentSnapshot(
        text="ce",
        selection_start=2,
        selection_end=2,
        composition_start=0,
        composition_end=2,
    )

    assert bridge.has_transient_ascii_preedit is True

    bridge.shutdown()

    assert bridge.has_transient_ascii_preedit is False


def test_system_caret_uses_shared_candidate_offset(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeKernel32:
        def GetCurrentThreadId(self) -> int:
            return 700

    class _FakeUser32:
        def __init__(self) -> None:
            self.create_calls: list[tuple[int, int, int]] = []
            self.pos_calls: list[tuple[int, int]] = []

        def GetWindowThreadProcessId(self, hwnd: int, process_id: object | None) -> int:
            del process_id
            assert hwnd == 500
            return 700

        def CreateCaret(self, hwnd: int, bitmap: ctypes.c_void_p | None, width: int, height: int) -> bool:
            del bitmap
            self.create_calls.append((hwnd, width, height))
            return True

        def SetCaretPos(self, x: int, y: int) -> bool:
            self.pos_calls.append((x, y))
            return True

    fake_user32 = _FakeUser32()
    monkeypatch.setattr(win_service, "get_user32", lambda: fake_user32)
    monkeypatch.setattr(win_service, "get_kernel32", lambda: _FakeKernel32())
    service = _new_test_service(hook=_FakeHook(), tsf=_FakeTSF())

    service._sync_system_caret(
        hwnd=500,
        client_rect=WindowsIMEClientRect(
            anchor_x=5,
            anchor_y=6,
            anchor_right=9,
            anchor_bottom=18,
            left=5,
            top=6,
            right=9,
            bottom=18,
        ),
    )

    assert fake_user32.create_calls == [(500, 4, 12)]
    assert fake_user32.pos_calls == [(15, 6)]


def test_bind_hook_install_failure_clears_binding_context(monkeypatch: pytest.MonkeyPatch) -> None:
    def accept_hwnd(hwnd: int) -> bool:
        del hwnd
        return True

    windows_native_window.remember_windows_native_window(window_pointer=100, hwnd=500)
    monkeypatch.setattr(win_service, "is_current_process_window", accept_hwnd)

    fake_hook = _FakeHook(install_result=False)
    fake_tsf = _FakeTSF()
    service = _new_test_service(hook=fake_hook, tsf=fake_tsf)

    def on_result(text: str) -> None:
        del text

    bound = service.bind(object(), on_result, bind_context=IMEBindContext(area_key=(100, 200)))

    assert bound is False
    assert service._active is False
    assert service._binding_context is None
    assert service._binding.get_widget() is None
    assert (
        windows_native_window.resolve_windows_native_window(
            window_pointer=100,
            validate=lambda _hwnd: True,
        )
        is None
    )
    assert fake_hook.uninstall_calls == 1
    assert fake_tsf.shutdown_calls == 1


def test_hook_message_finalizes_deferred_ascii_on_mode_switch_and_raw_char() -> None:
    class _FakeImm32:
        def __init__(self, *, is_open: bool, conversion: int) -> None:
            self.is_open = is_open
            self.conversion = conversion
            self.context = object()

        def ImmGetContext(self, hwnd: int) -> object:
            assert hwnd == 500
            return self.context

        def ImmReleaseContext(self, hwnd: int, context: object) -> bool:
            assert hwnd == 500
            assert context is self.context
            return True

        def ImmGetOpenStatus(self, context: object) -> bool:
            assert context is self.context
            return self.is_open

        def ImmGetConversionStatus(self, context: object, conv_ref: object, sent_ref: object) -> bool:
            assert context is self.context
            conv = cast(wintypes.DWORD | None, getattr(conv_ref, "_obj", None))
            sent = cast(wintypes.DWORD | None, getattr(sent_ref, "_obj", None))
            assert conv is not None and sent is not None
            conv.value = self.conversion
            sent.value = 0
            return True

    from nexus_web.runtime.input.ime.platform.windows.platform_api import (
        IMN_SETCONVERSIONMODE,
        WM_CHAR,
        WM_IME_NOTIFY,
        WM_INPUTLANGCHANGE,
    )

    tsf = _FakeTSF()
    service = _new_test_service(hook=_FakeHook(), tsf=tsf)
    fake_imm = _FakeImm32(is_open=True, conversion=1)
    service._imm32 = cast(ctypes.CDLL, fake_imm)

    tsf.is_transient_ascii_deferred = True
    service._on_hook_message(500, WM_CHAR, ord("d"), 0)
    assert tsf.finalize_calls == 0

    service._active = True
    service._on_hook_message(500, WM_IME_NOTIFY, IMN_SETCONVERSIONMODE, 0)
    assert tsf.finalize_calls == 0

    fake_imm.conversion = 0
    service._on_hook_message(500, WM_IME_NOTIFY, IMN_SETCONVERSIONMODE, 0)
    assert tsf.finalize_calls == 1

    tsf.is_transient_ascii_deferred = True
    service._on_hook_message(500, WM_INPUTLANGCHANGE, 0, 0)
    assert tsf.finalize_calls == 2

    tsf.is_transient_ascii_deferred = True
    service._on_hook_message(500, WM_CHAR, ord("d"), 0)
    assert tsf.finalize_calls == 3


def test_enter_key_ownership_tracks_main_and_numpad_independently(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(win_service, "resolve_current_process_foreground_hwnd", lambda: 500)
    hook = _FakeHook()
    hook.hwnd = 500
    tsf = _FakeTSF()
    service = _new_test_service(hook=hook, tsf=tsf)
    widget = object()
    service._binding.bind(widget)
    service._active = True

    tsf.is_composing = True
    service._observe_key_trace(0x0D, True, 0)
    tsf.is_composing = False
    service._observe_key_trace(0x0D, False, 0)
    service._observe_key_trace(0x0D, True, 1 << 24)
    service._observe_key_trace(0x0D, False, 1 << 24)

    assert service.consume_enter_key(owner=widget, pressed=True, numpad=False) is True
    assert service.consume_enter_key(owner=widget, pressed=False, numpad=False) is True
    assert service.consume_enter_key(owner=widget, pressed=True, numpad=True) is False
    assert service.consume_enter_key(owner=widget, pressed=False, numpad=True) is False
