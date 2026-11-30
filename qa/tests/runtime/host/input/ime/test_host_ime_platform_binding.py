from __future__ import annotations

import pytest

from nexus_web.host.input.ime import WebHostIMECandidateRect, WebHostIMEProbeResult
from nexus_web.host.input.ime import platform_binding as host_ime_platform_binding
from nexus_web.runtime.input.ime.commands import WebIMEViewportRect, WebIMEViewportRectSource
from nexus_web.runtime.input.ime.platform import IMECompositionRect


def _install_ime_platform_binding_spies(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[str], list[tuple[str, int | None, int | None]]]:
    committed: list[str] = []
    compositions: list[tuple[str, int | None, int | None]] = []

    def commit_text(text: str) -> object:
        committed.append(text)
        return object()

    def set_composition(
        text: str,
        *,
        selection_from: int | None = None,
        selection_to: int | None = None,
    ) -> object:
        compositions.append((text, selection_from, selection_to))
        return object()

    viewport = WebIMEViewportRect(
        sequence=1,
        x=10.0,
        y=20.0,
        width=30.0,
        height=12.0,
        surface_id="surface-ime",
    )
    candidate = WebHostIMECandidateRect(
        plugin_id="plugin.ime",
        window_key="window-ime",
        session_id="session-ime",
        area_key=None,
        x=10.0,
        y=20.0,
        width=30.0,
        height=12.0,
        viewport_rect=viewport,
    )

    def refresh_rect(
        *,
        request_probe: bool = True,
        source_preference: tuple[object, ...] = (),
        consume_sequence_gate: bool = True,
    ) -> WebHostIMEProbeResult:
        del request_probe, source_preference, consume_sequence_gate
        return WebHostIMEProbeResult(viewport_rect=viewport, candidate_rect=candidate)

    monkeypatch.setattr(host_ime_platform_binding, "commit_web_host_ime_text", commit_text)
    monkeypatch.setattr(host_ime_platform_binding, "set_web_host_ime_composition", set_composition)
    monkeypatch.setattr(host_ime_platform_binding, "refresh_web_host_ime_candidate_rect", refresh_rect)
    return committed, compositions


def test_ime_platform_binding_applies_tsf_composition_ranges(monkeypatch: pytest.MonkeyPatch) -> None:
    _committed, compositions = _install_ime_platform_binding_spies(monkeypatch)
    binding = host_ime_platform_binding.WebHostIMEBinding()

    first = binding.ime_apply_composition(
        text="nihao",
        replace_start=0,
        replace_end=0,
        selection_start=3,
        selection_end=5,
        refresh_ime_position=False,
    )
    second = binding.ime_apply_composition(
        text="好",
        replace_start=1,
        replace_end=4,
        selection_start=2,
        selection_end=2,
        refresh_ime_position=False,
    )

    assert first.text == "nihao"
    assert (first.selection_start, first.selection_end) == (3, 5)
    assert (first.composition_start, first.composition_end) == (0, 5)
    assert second.text == "n好o"
    assert (second.selection_start, second.selection_end) == (2, 2)
    assert (second.composition_start, second.composition_end) == (1, 2)
    assert compositions == [("nihao", 3, 5), ("好", 1, 1)]


def test_ime_platform_binding_replaces_text_range_and_queues_commit_dedup(monkeypatch: pytest.MonkeyPatch) -> None:
    committed, _compositions = _install_ime_platform_binding_spies(monkeypatch)
    binding = host_ime_platform_binding.WebHostIMEBinding()

    binding.ime_apply_composition(
        text="nihao",
        replace_start=0,
        replace_end=0,
        selection_start=5,
        selection_end=5,
        refresh_ime_position=False,
    )
    snapshot = binding.ime_replace_text_range(
        start=0,
        end=5,
        text="你好",
        selection_start=2,
        selection_end=2,
        refresh_ime_position=False,
    )

    assert snapshot.text == "你好"
    assert (snapshot.selection_start, snapshot.selection_end) == (2, 2)
    assert (snapshot.composition_start, snapshot.composition_end) == (-1, -1)
    assert binding.ime_get_text_snapshot() == snapshot
    assert binding.ime_get_range_rect(start=2, end=2) is not None
    assert binding.ime_get_range_rect(start=0, end=1) is None
    assert committed == ["你好"]
    assert binding.consume_deduped_system_textinput("你") is True
    assert binding.consume_deduped_system_textinput("好") is True
    assert binding.consume_deduped_system_textinput("x") is False


def test_ime_platform_binding_commit_dedup_accumulates_before_echo(monkeypatch: pytest.MonkeyPatch) -> None:
    committed, _compositions = _install_ime_platform_binding_spies(monkeypatch)
    binding = host_ime_platform_binding.WebHostIMEBinding()

    binding.on_ime_result("你")
    binding.on_ime_result("好")

    assert committed == ["你", "好"]
    assert binding.consume_deduped_system_textinput("你") is True
    assert binding.consume_deduped_system_textinput("好") is True
    assert binding.consume_deduped_system_textinput("好") is False


def test_ime_platform_binding_commit_dedup_expires_when_echo_never_arrives(monkeypatch: pytest.MonkeyPatch) -> None:
    committed, _compositions = _install_ime_platform_binding_spies(monkeypatch)
    now = 10.0
    monkeypatch.setattr(host_ime_platform_binding.time, "monotonic", lambda: now)
    binding = host_ime_platform_binding.WebHostIMEBinding()

    binding.on_ime_result("你")
    now += host_ime_platform_binding._TEXTINPUT_DEDUP_TTL_S + 0.01

    assert committed == ["你"]
    assert binding.consume_deduped_system_textinput("你") is False


def test_ime_platform_binding_commit_dedup_extends_window_for_consecutive_commits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    committed, _compositions = _install_ime_platform_binding_spies(monkeypatch)
    now = 10.0
    monkeypatch.setattr(host_ime_platform_binding.time, "monotonic", lambda: now)
    binding = host_ime_platform_binding.WebHostIMEBinding()

    binding.on_ime_result("你")
    now += host_ime_platform_binding._TEXTINPUT_DEDUP_TTL_S / 2.0
    binding.on_ime_result("好")

    assert committed == ["你", "好"]
    assert binding.consume_deduped_system_textinput("你") is True
    assert binding.consume_deduped_system_textinput("好") is True


def test_ime_platform_binding_range_rect_only_serves_active_anchor(monkeypatch: pytest.MonkeyPatch) -> None:
    _committed, _compositions = _install_ime_platform_binding_spies(monkeypatch)
    binding = host_ime_platform_binding.WebHostIMEBinding()

    binding.ime_replace_text_range(
        start=0,
        end=0,
        text="abef",
        selection_start=2,
        selection_end=2,
        refresh_ime_position=False,
    )
    binding.ime_apply_composition(
        text="拼音",
        replace_start=2,
        replace_end=2,
        selection_start=4,
        selection_end=4,
        refresh_ime_position=False,
    )
    active_rect = binding.ime_get_range_rect(start=2, end=4)
    adjacent_rect = binding.ime_get_range_rect(start=0, end=2)
    outside_rect = binding.ime_get_range_rect(start=0, end=1)

    assert active_rect is not None
    assert active_rect.x == 10.0
    assert active_rect.width == 30.0
    assert adjacent_rect is None
    assert outside_rect is None


def test_ime_platform_binding_rearms_idle_probe_after_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    committed: list[str] = []
    refresh_calls: list[tuple[bool, tuple[object, ...], bool]] = []

    def commit_text(text: str) -> object:
        committed.append(text)
        return object()

    def refresh_rect(
        *,
        request_probe: bool = True,
        source_preference: tuple[object, ...] = (),
        consume_sequence_gate: bool = True,
    ) -> WebHostIMEProbeResult:
        refresh_calls.append((request_probe, source_preference, consume_sequence_gate))
        return WebHostIMEProbeResult()

    def register_timer(_callback: object, **_kwargs: object) -> object:
        return object()

    monkeypatch.setattr(host_ime_platform_binding, "commit_web_host_ime_text", commit_text)
    monkeypatch.setattr(host_ime_platform_binding, "refresh_web_host_ime_candidate_rect", refresh_rect)
    monkeypatch.setattr("nexus_web.backend.register_timer", register_timer)
    binding = host_ime_platform_binding.WebHostIMEBinding()
    binding._bound_window_ptr = 1

    binding.on_ime_result("测")

    assert committed == ["测"]
    assert refresh_calls == [(True, (), True)]


def test_ime_platform_binding_rearms_idle_probe_after_replace_commit_when_refresh_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    committed: list[str] = []
    refresh_calls: list[tuple[bool, tuple[object, ...], bool]] = []

    def commit_text(text: str) -> object:
        committed.append(text)
        return object()

    def refresh_rect(
        *,
        request_probe: bool = True,
        source_preference: tuple[object, ...] = (),
        consume_sequence_gate: bool = True,
    ) -> WebHostIMEProbeResult:
        refresh_calls.append((request_probe, source_preference, consume_sequence_gate))
        return WebHostIMEProbeResult()

    def register_timer(_callback: object, **_kwargs: object) -> object:
        return object()

    monkeypatch.setattr(host_ime_platform_binding, "commit_web_host_ime_text", commit_text)
    monkeypatch.setattr(host_ime_platform_binding, "refresh_web_host_ime_candidate_rect", refresh_rect)
    monkeypatch.setattr("nexus_web.backend.register_timer", register_timer)
    binding = host_ime_platform_binding.WebHostIMEBinding()
    binding._bound_window_ptr = 1

    binding.ime_replace_text_range(
        start=0,
        end=0,
        text="测",
        selection_start=1,
        selection_end=1,
        refresh_ime_position=False,
    )

    assert committed == ["测"]
    assert refresh_calls == [(True, (), True)]


def test_ime_platform_binding_active_composition_uses_probe_seed_without_consuming_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[object, ...], bool]] = []
    viewport = WebIMEViewportRect(
        sequence=3,
        x=10.0,
        y=20.0,
        width=30.0,
        height=12.0,
        surface_id="surface-ime",
    )
    seed_candidate = WebHostIMECandidateRect(
        plugin_id="plugin.ime",
        window_key="window-ime",
        session_id="session-ime",
        area_key=None,
        x=10.0,
        y=20.0,
        width=30.0,
        height=12.0,
        viewport_rect=viewport,
    )

    def refresh_rect(
        *,
        request_probe: bool = True,
        source_preference: tuple[object, ...] = (),
        consume_sequence_gate: bool = True,
    ) -> WebHostIMEProbeResult:
        del request_probe
        calls.append((source_preference, consume_sequence_gate))
        if source_preference == (host_ime_platform_binding.WebIMEViewportRectSource.PROBE,):
            return WebHostIMEProbeResult(viewport_rect=viewport, candidate_rect=seed_candidate)
        return WebHostIMEProbeResult()

    def set_composition(
        text: str,
        *,
        selection_from: int | None = None,
        selection_to: int | None = None,
    ) -> object:
        del text, selection_from, selection_to
        return object()

    monkeypatch.setattr(host_ime_platform_binding, "refresh_web_host_ime_candidate_rect", refresh_rect)
    monkeypatch.setattr(host_ime_platform_binding, "set_web_host_ime_composition", set_composition)
    binding = host_ime_platform_binding.WebHostIMEBinding()
    binding.on_ime_composition("c")

    rect = binding.ime_get_range_rect(start=0, end=1)

    assert rect is not None
    assert rect.x == 10.0
    assert calls[-2:] == [
        (
            (
                host_ime_platform_binding.WebIMEViewportRectSource.COMPOSITION,
                host_ime_platform_binding.WebIMEViewportRectSource.LEGACY,
            ),
            True,
        ),
        ((host_ime_platform_binding.WebIMEViewportRectSource.PROBE,), False),
    ]


def test_ime_platform_binding_post_commit_probe_seed_masks_first_stale_composition_rect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pushed: list[IMECompositionRect] = []
    composition_x = 120.0
    seed_x = 160.0

    class _FakePlatformIME:
        def set_composition_rect(self, rect: IMECompositionRect, *, owner: object) -> None:
            del owner
            pushed.append(rect)

    def commit_text(_text: str) -> object:
        return object()

    def set_composition(
        _text: str,
        *,
        selection_from: int | None = None,
        selection_to: int | None = None,
    ) -> object:
        del selection_from, selection_to
        return object()

    def candidate_at(x: float, source: WebIMEViewportRectSource) -> WebHostIMECandidateRect:
        height = 13.0 if source == host_ime_platform_binding.WebIMEViewportRectSource.PROBE else 12.0
        viewport = WebIMEViewportRect(
            sequence=1,
            x=x,
            y=20.0,
            width=2.0,
            height=height,
            surface_id="surface-ime",
            source=source,
        )
        return WebHostIMECandidateRect(
            plugin_id="plugin.ime",
            window_key="window-ime",
            session_id="session-ime",
            area_key=None,
            x=x,
            y=20.0,
            width=2.0,
            height=height,
            viewport_rect=viewport,
        )

    def refresh_rect(
        *,
        request_probe: bool = True,
        source_preference: tuple[object, ...] = (),
        consume_sequence_gate: bool = True,
    ) -> WebHostIMEProbeResult:
        del consume_sequence_gate
        if request_probe:
            return WebHostIMEProbeResult()
        if source_preference == (host_ime_platform_binding.WebIMEViewportRectSource.PROBE,):
            candidate = candidate_at(seed_x, host_ime_platform_binding.WebIMEViewportRectSource.PROBE)
            return WebHostIMEProbeResult(viewport_rect=candidate.viewport_rect, candidate_rect=candidate)
        candidate = candidate_at(composition_x, host_ime_platform_binding.WebIMEViewportRectSource.COMPOSITION)
        return WebHostIMEProbeResult(viewport_rect=candidate.viewport_rect, candidate_rect=candidate)

    def register_timer(_callback: object, **_kwargs: object) -> object:
        return object()

    def is_timer_registered(_callback: object) -> bool:
        return False

    def unregister_timer(_callback: object) -> None:
        return None

    monkeypatch.setattr(host_ime_platform_binding, "get_platform_ime", lambda: _FakePlatformIME())
    monkeypatch.setattr(host_ime_platform_binding, "commit_web_host_ime_text", commit_text)
    monkeypatch.setattr(host_ime_platform_binding, "set_web_host_ime_composition", set_composition)
    monkeypatch.setattr(host_ime_platform_binding, "refresh_web_host_ime_candidate_rect", refresh_rect)
    monkeypatch.setattr("nexus_web.backend.register_timer", register_timer)
    monkeypatch.setattr("nexus_web.backend.is_timer_registered", is_timer_registered)
    monkeypatch.setattr("nexus_web.backend.unregister_timer", unregister_timer)
    binding = host_ime_platform_binding.WebHostIMEBinding()
    binding._bound_window_ptr = 1

    binding.on_ime_composition("c")
    binding.on_ime_result("测")
    composition_x = 90.0
    binding.on_ime_composition("s")
    first_new_rect = pushed[-1]
    composition_x = 164.0
    binding.on_ime_composition("sh")
    second_new_rect = pushed[-1]

    assert first_new_rect.x == seed_x
    assert first_new_rect.height == 12.0
    assert second_new_rect.x == 164.0
    assert second_new_rect.height == 12.0


def test_ime_platform_binding_probe_height_cache_only_normalizes_near_matches() -> None:
    binding = host_ime_platform_binding.WebHostIMEBinding()

    def candidate(height: float, source: WebIMEViewportRectSource) -> WebHostIMECandidateRect:
        viewport = WebIMEViewportRect(
            sequence=1,
            x=10.0,
            y=20.0,
            width=2.0,
            height=height,
            surface_id="surface-ime",
            source=source,
        )
        return WebHostIMECandidateRect(
            plugin_id="plugin.ime",
            window_key="window-ime",
            session_id="session-ime",
            area_key=None,
            x=10.0,
            y=20.0,
            width=2.0,
            height=height,
            viewport_rect=viewport,
        )

    reliable = binding._candidate_to_position_rect(candidate(12.0, WebIMEViewportRectSource.COMPOSITION))
    near_probe = binding._candidate_to_position_rect(candidate(13.0, WebIMEViewportRectSource.PROBE))
    far_probe = binding._candidate_to_position_rect(candidate(28.0, WebIMEViewportRectSource.PROBE))

    assert reliable is not None
    assert reliable.height == 12.0
    assert near_probe is not None
    assert near_probe.height == 12.0
    assert far_probe is not None
    assert far_probe.height == 28.0


@pytest.mark.parametrize("text", ("abc", "😀ab", "𠀀ab"))
def test_macos_native_range_edits_real_host_mirror(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    from nexus_web.runtime.input.ime.platform.macos import _tic_document
    from nexus_web.runtime.input.ime.platform.macos.platform_api import NSRange

    _committed, compositions = _install_ime_platform_binding_spies(monkeypatch)
    binding = host_ime_platform_binding.WebHostIMEBinding()
    monkeypatch.setattr(_tic_document, "_active_widget", lambda: binding)
    monkeypatch.setattr(_tic_document, "_active_session_or_none", lambda: None)
    units = len(text.encode("utf-16-le")) // 2
    assert _tic_document._apply_marked_text_via_document(
        text=text, selected_range=NSRange(units, 0), replacement_range=None
    )
    assert compositions[-1] == (text, len(text), len(text))
    assert _tic_document._apply_marked_text_via_document(
        text="X", selected_range=NSRange(1, 0), replacement_range=NSRange(units - 2, 1)
    )
    assert binding.ime_get_text_snapshot().text == text[0] + "X" + text[2:]
    assert compositions[-1] == ("X", 1, 1)
