from __future__ import annotations

from pathlib import Path

import pytest
from typing_extensions import override

from nexus_web import web
from nexus_web.cef.protocol import format_keyboard_command
from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
from nexus_web.contracts.window import (
    WebWindowSpec,
)
from nexus_web.host import (
    WebHostAreaKey,
    WebHostKeyboardLedger,
    WebHostPointerState,
    WebWindowRegistry,
    dispatch_web_host_keyboard_event,
    flush_all_web_host_keyboard_ledgers,
    plan_web_window_session,
)
from nexus_web.host.input.cleanup import (
    clear_web_host_focus,
    invalidate_web_host_record_input,
)
from nexus_web.host.input.ime.platform_binding import WebHostIMEBinding
from nexus_web.runtime.input.ime.platform.windows.service_state import EnterKeyOwnership, SpaceKeyOwnership
from nexus_web.runtime.input.keyboard import WebKeyboardCommand, WebKeyboardInputKind
from qa.tests.runtime.host._host_fakes import (
    _FakeLoopRuntime,
    _key_event,
    _keyboard_payloads,
    _session_from_request,
    _text_input_event,
)


def _focused_keyboard_window(
    tmp_path: Path,
    *,
    window_key: str = "keyboard-ledger",
    session_id: str = "session-keyboard-ledger",
) -> tuple[WebWindowRegistry, _FakeLoopRuntime, WebHostPointerState]:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key=window_key,
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key=window_key,
        session_id=session_id,
        surface_id=f"surface-{session_id}",
    )
    registry.focus(plugin_id="plugin.host", window_key=window_key)
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id=session_id),))
    state = WebHostPointerState(
        focused_session_id=session_id,
        focused_window_key=("plugin.host", window_key),
    )
    return registry, runtime, state


def test_native_space_ownership_routes_delayed_cycles_and_settles_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys = SpaceKeyOwnership()
    binding = WebHostIMEBinding()
    monkeypatch.setattr(binding, "consume_space_key", keys.consume)
    monkeypatch.setattr(binding, "should_block_raw_text_input", lambda: False)
    monkeypatch.setattr("nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding", lambda: binding)
    registry, runtime, state = _focused_keyboard_window(tmp_path)
    ledger = WebHostKeyboardLedger()
    for owned in (True, False, True):
        keys.observe(pressed=True, repeat=False, owned=owned)
        keys.observe(pressed=True, repeat=True, owned=not owned)
        keys.observe(pressed=False, repeat=False, owned=False)
    for owned in (True, False, True):
        for pressed in (True, True, False):
            result = dispatch_web_host_keyboard_event(
                _key_event("SPACE", unicode=" " if pressed else "", is_key_press=pressed),
                registry=registry,
                runtime=runtime,
                state=state,
                ledger=ledger,
            )
            assert result.consumed
        assert not ledger.pressed_keys
        assert not ledger.suppressed_keys
    assert [(command.kind, command.payload) for _, command in runtime.keyboard_commands] == [
        (WebKeyboardInputKind.KEY_DOWN, "space"),
        (WebKeyboardInputKind.KEY_DOWN, "space"),
        (WebKeyboardInputKind.KEY_UP, "space"),
    ]


def test_native_enter_ownership_routes_delayed_cycles_and_settles_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys = EnterKeyOwnership()
    binding = WebHostIMEBinding()
    monkeypatch.setattr(binding, "consume_enter_key", keys.consume)
    monkeypatch.setattr(binding, "should_block_raw_text_input", lambda: False)
    monkeypatch.setattr("nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding", lambda: binding)
    registry, runtime, state = _focused_keyboard_window(tmp_path)
    ledger = WebHostKeyboardLedger()
    keys.observe(pressed=True, repeat=False, owned=True, numpad=False)
    keys.observe(pressed=False, repeat=False, owned=False, numpad=False)
    keys.observe(pressed=True, repeat=False, owned=False, numpad=False)
    keys.observe(pressed=False, repeat=False, owned=False, numpad=False)
    for _cycle in range(2):
        for pressed in (True, False):
            result = dispatch_web_host_keyboard_event(
                _key_event("RET", is_key_press=pressed),
                registry=registry,
                runtime=runtime,
                state=state,
                ledger=ledger,
            )
            assert result.consumed
        assert not ledger.pressed_keys
        assert not ledger.suppressed_keys
    assert [(command.kind, command.payload) for _, command in runtime.keyboard_commands] == [
        (WebKeyboardInputKind.KEY_DOWN, "enter"),
        (WebKeyboardInputKind.KEY_UP, "enter"),
    ]


def test_space_without_windows_capture_preserves_existing_live_composition_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_capture(*, pressed: bool) -> bool | None:
        return None

    binding = WebHostIMEBinding()
    monkeypatch.setattr(binding, "consume_space_key", no_capture)
    monkeypatch.setattr(binding, "should_block_raw_text_input", lambda: False)
    monkeypatch.setattr("nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding", lambda: binding)
    registry, runtime, state = _focused_keyboard_window(tmp_path)
    ledger = WebHostKeyboardLedger(suppressed_keys={"session-keyboard-ledger": frozenset({"space"})})
    dispatch_web_host_keyboard_event(
        _key_event("SPACE"), registry=registry, runtime=runtime, state=state, ledger=ledger
    )
    assert [(command.kind, command.payload) for _, command in runtime.keyboard_commands] == [
        (WebKeyboardInputKind.KEY_DOWN, "space"),
    ]


def test_dispatch_web_host_keyboard_forwards_focused_basic_edit_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("nexus_web.backend.current_clipboard_file_paths", tuple)
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="keyboard",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="keyboard",
        session_id="session-keyboard",
        surface_id="surface-session-keyboard",
    )
    registry.focus(plugin_id="plugin.host", window_key="keyboard")
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-keyboard"),))
    state = WebHostPointerState(
        focused_session_id="session-keyboard",
        focused_window_key=("plugin.host", "keyboard"),
    )

    ledger = WebHostKeyboardLedger()
    text_result = dispatch_web_host_keyboard_event(
        _text_input_event("n"),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    backspace_result = dispatch_web_host_keyboard_event(
        _key_event("BACK_SPACE"),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    arrow_result = dispatch_web_host_keyboard_event(
        _key_event("LEFT_ARROW"),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    copy_result = dispatch_web_host_keyboard_event(
        _key_event("C", ctrl=True),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    paste_result = dispatch_web_host_keyboard_event(
        _key_event("V", ctrl=True),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    # "Serves the whole Blender keymap" is gone under "focused window owns the
    # whole keyboard": a Ctrl combo outside the editor six now routes exactly
    # like any other mapped key instead of being reserved for Blender.
    s_shortcut_result = dispatch_web_host_keyboard_event(
        _key_event("S", ctrl=True),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    no_focus_result = dispatch_web_host_keyboard_event(
        _text_input_event("x"),
        registry=registry,
        runtime=runtime,
        state=WebHostPointerState(),
        ledger=ledger,
    )

    assert _keyboard_payloads(
        text_result, backspace_result, arrow_result, copy_result, paste_result, s_shortcut_result
    ) == (
        (WebKeyboardInputKind.TEXT, "n"),
        (WebKeyboardInputKind.KEY_DOWN, "backspace"),
        (WebKeyboardInputKind.KEY_DOWN, "left"),
        (WebKeyboardInputKind.KEY_DOWN, "c"),
        (WebKeyboardInputKind.KEY_DOWN, "v"),
        (WebKeyboardInputKind.KEY_DOWN, "s"),
    )
    assert [session_id for session_id, _command in runtime.keyboard_commands] == [
        "session-keyboard",
        "session-keyboard",
        "session-keyboard",
        "session-keyboard",
        "session-keyboard",
        "session-keyboard",
    ]
    assert all(
        result.consumed
        for result in (text_result, backspace_result, arrow_result, copy_result, paste_result, s_shortcut_result)
    )
    assert no_focus_result.passed_through is True
    assert no_focus_result.consumed is False


@pytest.mark.parametrize("alias", ["META", "OSKEY"])
@pytest.mark.parametrize(("key", "ctrl", "mask"), [("K", False, 8), ("C", True, 10), ("V", False, 8)])
def test_system_key_alias_survives_press_and_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, alias: str, key: str, ctrl: bool, mask: int
) -> None:
    registry, runtime, state = _focused_keyboard_window(tmp_path)
    ledger = WebHostKeyboardLedger()
    monkeypatch.setattr("nexus_web.backend.current_clipboard_file_paths", lambda: ())
    for pressed in (True, False):
        event = _key_event(key, is_key_press=pressed, ctrl=ctrl, unicode=key.lower() if pressed else "")
        event.modifiers = iter(("CTRL", alias) if ctrl else (alias,))
        result = dispatch_web_host_keyboard_event(event, registry=registry, runtime=runtime, state=state, ledger=ledger)
        assert result.command is not None and result.command.modifiers == mask
    assert [command.kind for _, command in runtime.keyboard_commands] == [
        WebKeyboardInputKind.KEY_DOWN,
        WebKeyboardInputKind.KEY_UP,
    ]


def test_dispatch_web_host_keyboard_letter_press_sends_key_event_then_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A plain letter press reaches the page as ordered key_down and text64.

    key_down carries the shortcut meaning; the following text64 carries its
    character and is converted by the helper to CHAR so keydown preventDefault
    can suppress it. Standalone TEXTINPUT events stay single-shot; actual
    platform IME commits use the separate ime_commit64 command.
    """

    monkeypatch.setattr("nexus_web.backend.current_clipboard_file_paths", tuple)
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="keyboard-letter",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="keyboard-letter",
        session_id="session-keyboard-letter",
        surface_id="surface-session-keyboard-letter",
    )
    registry.focus(plugin_id="plugin.host", window_key="keyboard-letter")
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-keyboard-letter"),))
    state = WebHostPointerState(
        focused_session_id="session-keyboard-letter",
        focused_window_key=("plugin.host", "keyboard-letter"),
    )

    letter_result = dispatch_web_host_keyboard_event(
        _key_event("S", unicode="s"),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    shift_letter_result = dispatch_web_host_keyboard_event(
        _key_event("S", unicode="S", shift=True),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    textinput_result = dispatch_web_host_keyboard_event(
        _text_input_event("n"),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert [(command.kind, command.payload) for _session_id, command in runtime.keyboard_commands] == [
        (WebKeyboardInputKind.KEY_DOWN, "s"),
        (WebKeyboardInputKind.TEXT, "s"),
        (WebKeyboardInputKind.KEY_DOWN, "s"),
        (WebKeyboardInputKind.TEXT, "S"),
        (WebKeyboardInputKind.TEXT, "n"),
    ]
    assert all(result.consumed for result in (letter_result, shift_letter_result, textinput_result))


def test_dispatch_web_host_keyboard_consumes_raw_text_while_ime_composes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _ComposingIMEBinding:
        def consume_space_key(self, *, pressed: bool) -> bool | None:
            del pressed
            return None

        def consume_enter_key(self, *, pressed: bool, numpad: bool = False) -> bool | None:
            del pressed, numpad
            return None

        def consume_deduped_system_textinput(self, char: str) -> bool:
            del char
            return False

        def should_block_raw_text_input(self) -> bool:
            return True

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="keyboard-ime",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="keyboard-ime",
        session_id="session-keyboard-ime",
        surface_id="surface-session-keyboard-ime",
    )
    registry.focus(plugin_id="plugin.host", window_key="keyboard-ime")
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-keyboard-ime"),))
    state = WebHostPointerState(
        focused_session_id="session-keyboard-ime",
        focused_window_key=("plugin.host", "keyboard-ime"),
    )
    ledger = WebHostKeyboardLedger()
    monkeypatch.setattr(
        "nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding",
        lambda: _ComposingIMEBinding(),
    )

    raw_text_result = dispatch_web_host_keyboard_event(
        _key_event("N", unicode="n"),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    raw_space_result = dispatch_web_host_keyboard_event(
        _key_event("SPACE"),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    raw_enter_result = dispatch_web_host_keyboard_event(
        _key_event("RET"),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    raw_digit_result = dispatch_web_host_keyboard_event(
        _key_event("ONE", unicode="1"),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    raw_textinput_result = dispatch_web_host_keyboard_event(
        _text_input_event("c"),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    raw_text_release_result = dispatch_web_host_keyboard_event(
        _key_event("N", is_key_press=False),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    raw_space_release_result = dispatch_web_host_keyboard_event(
        _key_event("SPACE", is_key_press=False),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    raw_enter_release_result = dispatch_web_host_keyboard_event(
        _key_event("RET", is_key_press=False),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    raw_digit_release_result = dispatch_web_host_keyboard_event(
        _key_event("ONE", is_key_press=False),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    backspace_result = dispatch_web_host_keyboard_event(
        _key_event("BACK_SPACE"),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    copy_result = dispatch_web_host_keyboard_event(
        _key_event("C", ctrl=True),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )

    raw_key_results = (
        raw_text_result,
        raw_space_result,
        raw_enter_result,
        raw_digit_result,
        raw_text_release_result,
        raw_space_release_result,
        raw_enter_release_result,
        raw_digit_release_result,
    )
    assert all(result.passed_through is False for result in raw_key_results)
    assert all(result.consumed is True for result in raw_key_results)
    assert raw_textinput_result.passed_through is False
    assert raw_textinput_result.consumed is True
    assert ledger.suppressed_keys == {}
    assert _keyboard_payloads(backspace_result, copy_result) == (
        (WebKeyboardInputKind.KEY_DOWN, "backspace"),
        (WebKeyboardInputKind.KEY_DOWN, "c"),
    )
    assert [session_id for session_id, _command in runtime.keyboard_commands] == [
        "session-keyboard-ime",
        "session-keyboard-ime",
    ]


def test_dispatch_web_host_keyboard_drops_deduped_ime_textinput(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _DedupIMEBinding:
        def consume_deduped_system_textinput(self, char: str) -> bool:
            return char == "你"

        def should_block_raw_text_input(self) -> bool:
            return False

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="keyboard-ime-dedup",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="keyboard-ime-dedup",
        session_id="session-keyboard-ime-dedup",
        surface_id="surface-session-keyboard-ime-dedup",
    )
    registry.focus(plugin_id="plugin.host", window_key="keyboard-ime-dedup")
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-keyboard-ime-dedup"),))
    state = WebHostPointerState(
        focused_session_id="session-keyboard-ime-dedup",
        focused_window_key=("plugin.host", "keyboard-ime-dedup"),
    )
    monkeypatch.setattr(
        "nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding",
        lambda: _DedupIMEBinding(),
    )

    dedup_result = dispatch_web_host_keyboard_event(
        _text_input_event("你"),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    plain_result = dispatch_web_host_keyboard_event(
        _text_input_event("好"),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert dedup_result.passed_through is False
    assert dedup_result.consumed is True
    assert _keyboard_payloads(plain_result) == ((WebKeyboardInputKind.TEXT, "好"),)
    assert [session_id for session_id, _command in runtime.keyboard_commands] == ["session-keyboard-ime-dedup"]


def test_dispatch_web_host_keyboard_release_sends_key_up_when_ledger_has_key(tmp_path: Path) -> None:
    registry, runtime, state = _focused_keyboard_window(tmp_path)
    ledger = WebHostKeyboardLedger()

    press_result = dispatch_web_host_keyboard_event(
        _key_event("A"), registry=registry, runtime=runtime, state=state, ledger=ledger
    )
    release_result = dispatch_web_host_keyboard_event(
        _key_event("A", is_key_press=False), registry=registry, runtime=runtime, state=state, ledger=ledger
    )

    assert [(command.kind, command.payload) for _session_id, command in runtime.keyboard_commands] == [
        (WebKeyboardInputKind.KEY_DOWN, "a"),
        (WebKeyboardInputKind.KEY_UP, "a"),
    ]
    assert press_result.consumed is True
    assert release_result.consumed is True
    assert ledger.pressed_keys.get("session-keyboard-ledger") is None


@pytest.mark.parametrize("raises", (False, True), ids=("stopped", "exception"))
def test_dispatch_web_host_keyboard_failure_is_consumed_after_web_claims_event(
    tmp_path: Path,
    *,
    raises: bool,
) -> None:
    class _FailedKeyboardRuntime(_FakeLoopRuntime):
        @override
        def dispatch_keyboard_input(
            self,
            session_id: str,
            command: WebKeyboardCommand,
        ) -> WebHelperProcessInfo:
            self.keyboard_commands.append((session_id, command))
            if raises:
                raise RuntimeError("keyboard dispatch failed")
            return WebHelperProcessInfo(
                status=WebHelperStatus.STOPPED,
                pid=None,
                executable=None,
                working_dir=None,
                data_root=None,
                started_at_monotonic=None,
                last_exit_code=None,
                restart_count=0,
                message="keyboard stopped",
            )

    registry, base_runtime, state = _focused_keyboard_window(tmp_path)
    runtime = _FailedKeyboardRuntime(base_runtime.sessions)
    ledger = WebHostKeyboardLedger()

    press_result = dispatch_web_host_keyboard_event(
        _key_event("SPACE"),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )
    release_result = dispatch_web_host_keyboard_event(
        _key_event("SPACE", is_key_press=False),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )

    assert press_result.failed is True
    assert press_result.consumed is True
    assert press_result.passed_through is False
    assert release_result.failed is False
    assert release_result.consumed is True
    assert release_result.passed_through is False
    assert [(command.kind, command.payload) for _session_id, command in runtime.keyboard_commands] == [
        (WebKeyboardInputKind.KEY_DOWN, "space")
    ]
    assert ledger.suppressed_keys == {}


def test_dispatch_web_host_keyboard_release_without_matching_press_is_dropped(tmp_path: Path) -> None:
    registry, runtime, state = _focused_keyboard_window(tmp_path)
    ledger = WebHostKeyboardLedger()

    # A key released while the Web window was not focused (or before this
    # process ever saw its press) has no ledger entry; forwarding key_up for
    # it would desync the page's own key state instead of fixing anything.
    release_result = dispatch_web_host_keyboard_event(
        _key_event("A", is_key_press=False), registry=registry, runtime=runtime, state=state, ledger=ledger
    )

    assert runtime.keyboard_commands == []
    assert release_result.passed_through is True
    assert release_result.consumed is False


def test_dispatch_web_host_keyboard_repeated_press_keeps_single_ledger_entry(tmp_path: Path) -> None:
    registry, runtime, state = _focused_keyboard_window(tmp_path)
    ledger = WebHostKeyboardLedger()

    # No is_repeat semantics: every press is forwarded as its own key_down, but
    # the ledger's set-of-held-keys is idempotent, so a held-down key that
    # re-fires PRESS does not require two matching releases to balance.
    dispatch_web_host_keyboard_event(_key_event("A"), registry=registry, runtime=runtime, state=state, ledger=ledger)
    dispatch_web_host_keyboard_event(_key_event("A"), registry=registry, runtime=runtime, state=state, ledger=ledger)
    release_result = dispatch_web_host_keyboard_event(
        _key_event("A", is_key_press=False), registry=registry, runtime=runtime, state=state, ledger=ledger
    )

    assert [command.kind for _session_id, command in runtime.keyboard_commands] == [
        WebKeyboardInputKind.KEY_DOWN,
        WebKeyboardInputKind.KEY_DOWN,
        WebKeyboardInputKind.KEY_UP,
    ]
    assert release_result.consumed is True
    assert ledger.pressed_keys.get("session-keyboard-ledger") is None

    # A second release (nothing left to balance) must not resend key_up.
    second_release_result = dispatch_web_host_keyboard_event(
        _key_event("A", is_key_press=False), registry=registry, runtime=runtime, state=state, ledger=ledger
    )
    assert len(runtime.keyboard_commands) == 3
    assert second_release_result.consumed is False


def test_clear_web_host_focus_flushes_keyboard_ledger() -> None:
    runtime = _FakeLoopRuntime(())
    ledger = WebHostKeyboardLedger(
        pressed_keys={"session-losing-focus": frozenset({"a"})},
        suppressed_keys={"session-losing-focus": frozenset({"space"})},
    )
    state = WebHostPointerState(
        focused_session_id="session-losing-focus",
        focused_window_key=("plugin.host", "keyboard-ledger"),
    )

    clear_web_host_focus(
        registry=WebWindowRegistry(),
        state=state,
        keyboard_runtime=runtime,
        keyboard_ledger=ledger,
    )

    assert [(command.kind.value, command.payload) for _session_id, command in runtime.keyboard_commands] == [
        ("key_up", "a")
    ]
    assert ledger.pressed_keys == {}
    assert ledger.suppressed_keys == {}
    assert state.focused_session_id is None


def test_flush_all_web_host_keyboard_ledgers_clears_suppressed_only_sessions() -> None:
    runtime = _FakeLoopRuntime(())
    ledger = WebHostKeyboardLedger(
        pressed_keys={"session-forwarded": frozenset({"a"})},
        suppressed_keys={"session-suppressed": frozenset({"space"})},
    )

    flush_all_web_host_keyboard_ledgers(runtime=runtime, ledger=ledger)

    assert [(session_id, command.kind.value, command.payload) for session_id, command in runtime.keyboard_commands] == [
        ("session-forwarded", "key_up", "a")
    ]
    assert ledger.pressed_keys == {}
    assert ledger.suppressed_keys == {}


def test_clear_web_host_focus_is_a_no_op_on_the_ledger_without_a_focused_session() -> None:
    runtime = _FakeLoopRuntime(())
    ledger = WebHostKeyboardLedger(
        pressed_keys={"other": frozenset({"a"})},
        suppressed_keys={"other": frozenset({"space"})},
    )

    clear_web_host_focus(
        registry=WebWindowRegistry(),
        state=WebHostPointerState(),
        keyboard_runtime=runtime,
        keyboard_ledger=ledger,
    )

    assert runtime.keyboard_commands == []
    assert ledger.pressed_keys == {"other": frozenset({"a"})}
    assert ledger.suppressed_keys == {"other": frozenset({"space"})}


def test_invalidate_web_host_record_discards_dead_target_keyboard_ledger(tmp_path: Path) -> None:
    registry, _runtime, state = _focused_keyboard_window(tmp_path)
    record = registry.get(plugin_id="plugin.host", window_key="keyboard-ledger")
    assert record is not None
    ledger = WebHostKeyboardLedger(
        pressed_keys={"session-keyboard-ledger": frozenset({"a"})},
        suppressed_keys={"session-keyboard-ledger": frozenset({"space"})},
    )

    invalidate_web_host_record_input(record, registry=registry, state=state, keyboard_ledger=ledger)

    assert ledger.pressed_keys == {}
    assert ledger.suppressed_keys == {}
    assert state.focused_session_id is None


@pytest.mark.parametrize(
    ("blender_key", "wire_name"),
    [
        # digits
        ("ONE", "1"),
        ("ZERO", "0"),
        # punctuation
        ("COMMA", "comma"),
        ("SLASH", "slash"),
        ("SEMI_COLON", "semi_colon"),
        # function keys
        ("F1", "f1"),
        ("F12", "f12"),
        # standalone modifiers
        ("LEFT_SHIFT", "shift_l"),
        ("RIGHT_CTRL", "ctrl_r"),
        ("OSKEY", "meta"),
        # numpad
        ("NUMPAD_5", "numpad_5"),
        ("NUMPAD_ENTER", "numpad_enter"),
        ("NUMPAD_PLUS", "numpad_plus"),
        # insert, newly covered alongside the existing navigation set
        ("INSERT", "insert"),
    ],
)
def test_dispatch_web_host_keyboard_routes_press_and_release_for_expanded_key_set(
    tmp_path: Path,
    blender_key: str,
    wire_name: str,
) -> None:
    registry, runtime, state = _focused_keyboard_window(tmp_path)
    ledger = WebHostKeyboardLedger()

    press_result = dispatch_web_host_keyboard_event(
        _key_event(blender_key), registry=registry, runtime=runtime, state=state, ledger=ledger
    )
    release_result = dispatch_web_host_keyboard_event(
        _key_event(blender_key, is_key_press=False), registry=registry, runtime=runtime, state=state, ledger=ledger
    )

    assert [(command.kind, command.payload) for _session_id, command in runtime.keyboard_commands] == [
        (WebKeyboardInputKind.KEY_DOWN, wire_name),
        (WebKeyboardInputKind.KEY_UP, wire_name),
    ]
    assert press_result.consumed is True
    assert release_result.consumed is True
    assert ledger.pressed_keys.get("session-keyboard-ledger") is None


@pytest.mark.parametrize("key", ["NONE", "İ"])
def test_dispatch_web_host_keyboard_unmapped_key_passes_through_without_touching_ledger(
    tmp_path: Path,
    key: str,
) -> None:
    registry, runtime, state = _focused_keyboard_window(tmp_path)
    ledger = WebHostKeyboardLedger()

    result = dispatch_web_host_keyboard_event(
        _key_event(key), registry=registry, runtime=runtime, state=state, ledger=ledger
    )

    assert result.passed_through is True
    assert result.consumed is False
    assert runtime.keyboard_commands == []
    assert ledger.pressed_keys == {}


@pytest.mark.parametrize(
    "modifier,modifier_key,mask",
    (("shift", "LEFT_SHIFT", 1), ("ctrl", "LEFT_CTRL", 2), ("alt", "LEFT_ALT", 4), ("none", "OSKEY", 0)),
)
def test_keyboard_release_uses_current_modifiers_on_wire(
    tmp_path: Path, modifier: str, modifier_key: str, mask: int
) -> None:
    registry, runtime, state = _focused_keyboard_window(tmp_path)
    ledger = WebHostKeyboardLedger()
    sequence = [(modifier_key, True, True)] if mask else []
    for key in ("LEFT_ARROW", "RIGHT_ARROW", "UP_ARROW", "DOWN_ARROW"):
        sequence.extend(((key, True, True), (key, False, True)))
    sequence.append(("LEFT_ARROW", True, True))
    if mask:
        sequence.append((modifier_key, False, False))
    sequence.append(("LEFT_ARROW", False, False))
    for index, (key, pressed, held) in enumerate(sequence, start=1):
        result = dispatch_web_host_keyboard_event(
            _key_event(
                key,
                is_key_press=pressed,
                shift=held and modifier == "shift",
                ctrl=held and modifier == "ctrl",
                alt=held and modifier == "alt",
            ),
            registry=registry,
            runtime=runtime,
            state=state,
            ledger=ledger,
        )
        assert result.consumed and not result.failed
        command = runtime.keyboard_commands[-1][1]
        expected_mask = mask if held else 0
        assert command.modifiers == expected_mask
        line = format_keyboard_command(
            sequence=index,
            surface_id="surface-keyboard",
            kind=command.helper_kind,
            payload=command.helper_payload,
            modifiers=command.modifiers,
        )
        assert line.rstrip().endswith(f"{command.payload} {expected_mask}")
    assert not ledger.pressed_keys
