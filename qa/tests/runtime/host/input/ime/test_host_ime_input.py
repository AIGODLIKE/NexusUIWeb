from __future__ import annotations

from pathlib import Path

import pytest
from typing_extensions import override

from nexus_web import web
from nexus_web.contracts.availability import (
    WebHelperProcessInfo,
    WebHelperStatus,
)
from nexus_web.contracts.window import WebWindowSpec
from nexus_web.host import (
    WebHostKeyboardLedger,
    WebHostPointerState,
    WebWindowRegistry,
    dispatch_web_host_keyboard_event,
    plan_web_window_session,
    set_web_host_ime_composition,
)
from nexus_web.host.input.cleanup import invalidate_web_host_record_input
from nexus_web.runtime.input.ime.commands import WebIMECommand
from qa.tests.runtime.host._host_fakes import _FakeLoopRuntime, _key_event, _session_from_request


def test_dispatch_web_host_keyboard_releases_platform_ime_when_focus_session_disappears(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _IMEBinding:
        def __init__(self) -> None:
            self.unbind_calls = 0

        def unbind_focus(self) -> None:
            self.unbind_calls += 1

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="keyboard-stale-focus",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="keyboard-stale-focus",
        session_id="session-missing",
        surface_id="surface-session-missing",
    )
    registry.focus(plugin_id="plugin.host", window_key="keyboard-stale-focus")
    state = WebHostPointerState(
        focused_session_id="session-missing",
        focused_window_key=("plugin.host", "keyboard-stale-focus"),
        ime_session_id="session-missing",
        ime_window_key=("plugin.host", "keyboard-stale-focus"),
    )
    binding = _IMEBinding()
    runtime = _FakeLoopRuntime(())
    ledger = WebHostKeyboardLedger(pressed_keys={"session-missing": frozenset({"a"})})
    monkeypatch.setattr("nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding", lambda: binding)

    result = dispatch_web_host_keyboard_event(
        _key_event("A", unicode="a", is_key_press=True),
        registry=registry,
        runtime=runtime,
        state=state,
        ledger=ledger,
    )

    assert result.passed_through is True
    assert runtime.keyboard_commands == []
    assert ledger.pressed_keys == {}
    assert binding.unbind_calls == 1
    assert state.focused_session_id is None
    assert state.ime_session_id is None


def test_set_web_host_ime_composition_releases_platform_ime_when_helper_stops(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _StoppedIMERuntime(_FakeLoopRuntime):
        @override
        def dispatch_ime_input(self, session_id: str, command: WebIMECommand) -> WebHelperProcessInfo:
            self.ime_commands.append((session_id, command))
            return WebHelperProcessInfo(
                status=WebHelperStatus.STOPPED,
                pid=None,
                executable=None,
                working_dir=None,
                data_root=None,
                started_at_monotonic=None,
                last_exit_code=None,
                restart_count=0,
                message="ime stopped",
            )

    class _IMEBinding:
        def __init__(self) -> None:
            self.unbind_calls = 0

        def unbind_focus(self) -> None:
            self.unbind_calls += 1

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="ime-stopped",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="ime-stopped",
        session_id="session-ime-stopped",
        surface_id="surface-session-ime-stopped",
    )
    registry.focus(plugin_id="plugin.host", window_key="ime-stopped")
    session = _session_from_request(plan.session_request, session_id="session-ime-stopped")
    state = WebHostPointerState(
        focused_session_id="session-ime-stopped",
        focused_window_key=("plugin.host", "ime-stopped"),
        ime_session_id="session-ime-stopped",
        ime_window_key=("plugin.host", "ime-stopped"),
        ime_rect_min_sequence=8,
    )
    binding = _IMEBinding()
    monkeypatch.setattr("nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding", lambda: binding)

    result = set_web_host_ime_composition(
        "ce",
        selection_from=2,
        selection_to=2,
        registry=registry,
        runtime=_StoppedIMERuntime((session,)),
        state=state,
    )

    assert result.failed is True
    assert result.passed_through is True
    assert binding.unbind_calls == 1
    assert state.focused_session_id is None
    assert state.focused_window_key is None
    assert state.ime_session_id is None
    assert state.ime_window_key is None
    assert state.ime_rect_min_sequence is None


def test_invalidate_web_host_record_releases_platform_ime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _IMEBinding:
        def __init__(self) -> None:
            self.unbind_calls = 0

        def unbind_focus(self) -> None:
            self.unbind_calls += 1

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="discard-ime",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    state = WebHostPointerState(
        focused_session_id="session-discard",
        focused_window_key=("plugin.host", "discard-ime"),
        ime_session_id="session-discard",
        ime_window_key=("plugin.host", "discard-ime"),
    )
    binding = _IMEBinding()
    monkeypatch.setattr("nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding", lambda: binding)

    invalidate_web_host_record_input(
        plan.record,
        registry=WebWindowRegistry(),
        state=state,
    )

    assert binding.unbind_calls == 1
    assert state.focused_session_id is None
    assert state.ime_session_id is None
