from __future__ import annotations

import ctypes

import pytest

import nexus_web.runtime.input.ime.platform.macos.native_window_registry as registry


def test_field_editor_probe_skips_objects_without_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def _is_nstextview(_view: ctypes.c_void_p) -> bool:
        return True

    def _responds_to_selector(_view: ctypes.c_void_p, _selector: str) -> bool:
        return False

    monkeypatch.setattr(registry, "_is_nstextview", _is_nstextview)
    monkeypatch.setattr(registry, "_responds_to_selector", _responds_to_selector)

    def _msg0_bool(_view: ctypes.c_void_p, _selector: str) -> bool:
        calls.append(_selector)
        raise AssertionError("isFieldEditor must not be called")

    monkeypatch.setattr(registry, "_msg0_bool", _msg0_bool)

    assert registry._is_field_editor(ctypes.c_void_p(123)) is False
    assert calls == []


def test_field_editor_probe_reads_selector_only_when_supported(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def _is_nstextview(_view: ctypes.c_void_p) -> bool:
        return True

    def _responds_to_selector(_view: ctypes.c_void_p, _selector: str) -> bool:
        return True

    monkeypatch.setattr(registry, "_is_nstextview", _is_nstextview)
    monkeypatch.setattr(registry, "_responds_to_selector", _responds_to_selector)

    def _msg0_bool(_view: ctypes.c_void_p, selector: str) -> bool:
        calls.append(selector)
        return True

    monkeypatch.setattr(registry, "_msg0_bool", _msg0_bool)

    assert registry._is_field_editor(ctypes.c_void_p(123)) is True
    assert calls == ["isFieldEditor"]


def test_native_view_payload_must_match_its_window_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "_native_views", lambda: {11: (12, 21, 22, 23)})

    with pytest.raises(RuntimeError, match="identity"):
        registry.resolve_native_view(11)


@pytest.mark.parametrize("window_pointer", (0, -1, True))
def test_native_view_resolve_rejects_invalid_window_pointer(window_pointer: int) -> None:
    assert registry.resolve_native_view(window_pointer) is None


def test_observe_keeps_valid_cached_window_instead_of_reselecting_key_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    views = {11: (11, 21, 22, 23)}
    snapshot = registry.MacOSNativeViewSnapshot(11, 21, 22, 24)

    def refresh_snapshot(
        _snapshot: registry.MacOSNativeViewSnapshot,
    ) -> registry.MacOSNativeViewSnapshot:
        return snapshot

    monkeypatch.setattr(registry, "IS_MACOS", True)
    monkeypatch.setattr(registry, "_native_views", lambda: views)
    monkeypatch.setattr(registry, "_refresh_snapshot", refresh_snapshot)
    monkeypatch.setattr(
        registry,
        "get_blender_window",
        lambda: (_ for _ in ()).throw(AssertionError("valid cache must not reselect keyWindow")),
    )

    assert registry.observe_current_native_window(blender_window_ptr=11)
    assert views[11] == (11, 21, 22, 24)


def test_native_window_binding_rejects_one_live_ns_window_for_two_blender_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    views = {11: (11, 21, 22, 23)}
    existing = registry.MacOSNativeViewSnapshot(11, 21, 22, 23)
    candidate = registry.MacOSNativeViewSnapshot(12, 21, 22, 24)

    def refresh_snapshot(
        _snapshot: registry.MacOSNativeViewSnapshot,
    ) -> registry.MacOSNativeViewSnapshot:
        return existing

    monkeypatch.setattr(registry, "_native_views", lambda: views)
    monkeypatch.setattr(registry, "_refresh_snapshot", refresh_snapshot)

    assert registry._native_window_bound_elsewhere(candidate) is True
    assert views == {11: (11, 21, 22, 23)}


def test_coordinate_window_resolution_does_not_refresh_cached_ime_view(monkeypatch: pytest.MonkeyPatch) -> None:
    views = {11: (11, 21, 22, 23)}
    checked_windows: list[int | None] = []

    def window_visible(window: ctypes.c_void_p) -> bool:
        checked_windows.append(window.value)
        return True

    def unexpected_observation(*, blender_window_ptr: int) -> bool:
        raise AssertionError(f"Cached coordinate lookup must not refresh IME views: {blender_window_ptr}")

    monkeypatch.setattr(registry, "IS_MACOS", True)
    monkeypatch.setattr(registry, "_native_views", lambda: views)
    monkeypatch.setattr(registry, "_is_window_visible", window_visible)
    monkeypatch.setattr(registry, "observe_current_native_window", unexpected_observation)

    assert registry.resolve_native_window(11) == 21
    assert registry.resolve_native_window(11) == 21
    assert checked_windows == [21, 21]


def test_coordinate_window_resolution_observes_only_an_unbound_window(monkeypatch: pytest.MonkeyPatch) -> None:
    views: dict[int, object] = {}
    observations: list[int] = []

    def observe(*, blender_window_ptr: int) -> bool:
        observations.append(blender_window_ptr)
        views[blender_window_ptr] = (blender_window_ptr, 21, 22, 23)
        return True

    def window_visible(_window: ctypes.c_void_p) -> bool:
        return True

    monkeypatch.setattr(registry, "IS_MACOS", True)
    monkeypatch.setattr(registry, "_native_views", lambda: views)
    monkeypatch.setattr(registry, "observe_current_native_window", observe)
    monkeypatch.setattr(registry, "_is_window_visible", window_visible)

    assert registry.resolve_native_window(11) == 21
    assert registry.resolve_native_window(11) == 21
    assert observations == [11]


def test_coordinate_window_resolution_discards_hidden_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    views = {11: (11, 21, 22, 23)}

    def window_visible(_window: ctypes.c_void_p) -> bool:
        return False

    monkeypatch.setattr(registry, "IS_MACOS", True)
    monkeypatch.setattr(registry, "_native_views", lambda: views)
    monkeypatch.setattr(registry, "_is_window_visible", window_visible)

    assert registry.resolve_native_window(11) is None
    assert views == {}


@pytest.mark.parametrize("window_pointer", (0, -1, True))
def test_coordinate_window_resolution_rejects_invalid_window_pointer(
    monkeypatch: pytest.MonkeyPatch, window_pointer: int
) -> None:
    monkeypatch.setattr(registry, "IS_MACOS", True)

    assert registry.resolve_native_window(window_pointer) is None
