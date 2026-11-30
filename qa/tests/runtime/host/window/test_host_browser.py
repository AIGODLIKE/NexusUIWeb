from __future__ import annotations

from pathlib import Path

import pytest
from typing_extensions import override

from nexus_web import web
from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
from nexus_web.contracts.browser import WebBrowserOperation, WebBrowserOperationKind
from nexus_web.contracts.errors import WebSessionError
from nexus_web.contracts.session import WebSessionInfo
from nexus_web.contracts.window import WebWindowSpec
from nexus_web.host import WebHostKeyboardLedger, WebHostPointerState, WebWindowRegistry, plan_web_window_session
from nexus_web.host.input.cleanup import WebHostInputDependencies
from nexus_web.host.input.pointer import PointerPressTransaction, PointerSequenceOwner, PointerSequenceOwnerKind
from nexus_web.host.window.browser import (
    dispatch_web_host_browser_operation,
    reload_web_host_browser_ignore_cache,
)
from nexus_web.runtime.input.keyboard import WebKeyboardCommand, WebKeyboardInputKind
from nexus_web.runtime.input.protocol import (
    WEB_POINTER_BUTTON_LEFT,
    WebPointerInputCommand,
    WebPointerInputKind,
)
from qa.tests.runtime.host._host_fakes import _FakeLoopRuntime, _session_from_request


class _FakeBrowserRuntime:
    def __init__(self, session: WebSessionInfo, *, event_log: list[str] | None = None) -> None:
        self.session = session
        self.calls: list[WebBrowserOperation] = []
        self.event_log = event_log

    def browser_operation(self, operation: WebBrowserOperation) -> WebSessionInfo:
        if self.event_log is not None:
            self.event_log.append("browser")
        self.calls.append(operation)
        return self.session


def _registered_window(tmp_path: Path) -> tuple[WebWindowRegistry, WebSessionInfo]:
    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="main",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((320, 180))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    return registry, _session_from_request(plan.session_request)


def _dispatch_browser(
    *,
    kind: WebBrowserOperationKind,
    registry: WebWindowRegistry,
    runtime: _FakeBrowserRuntime,
    window_key: str = "main",
    url: str | None = None,
    input_dependencies: WebHostInputDependencies | None = None,
) -> WebSessionInfo:
    return dispatch_web_host_browser_operation(
        WebBrowserOperation(
            plugin_id="plugin.host",
            window_key=window_key,
            kind=kind,
            url=url,
        ),
        registry=registry,
        runtime=runtime,
        input_dependencies=input_dependencies,
    )


def test_browser_control_rejects_unregistered_window(tmp_path: Path) -> None:
    # Prevents browser commands from escaping the host registry boundary; only
    # runs when callers target an unknown plugin/window pair.
    _, session = _registered_window(tmp_path)
    runtime = _FakeBrowserRuntime(session)

    with pytest.raises(WebSessionError) as exc_info:
        _dispatch_browser(
            kind=WebBrowserOperationKind.STATE,
            window_key="missing",
            registry=WebWindowRegistry(),
            runtime=runtime,
        )

    assert exc_info.value.code == "web_window_not_registered"
    assert runtime.calls == []


def test_browser_control_rejects_unbound_window_session(tmp_path: Path) -> None:
    # Prevents browser commands from racing ahead of visible-session creation;
    # maintenance cost is a single registry state setup.
    registry, session = _registered_window(tmp_path)
    runtime = _FakeBrowserRuntime(session)

    with pytest.raises(WebSessionError) as exc_info:
        _dispatch_browser(
            kind=WebBrowserOperationKind.STATE,
            registry=registry,
            runtime=runtime,
        )

    assert exc_info.value.code == "web_window_session_missing"
    assert runtime.calls == []


def test_browser_control_rejects_session_mismatch(tmp_path: Path) -> None:
    # Prevents a stale host record from controlling a newly swapped runtime
    # session; trigger scope is browser control after session rebinding drift.
    registry, session = _registered_window(tmp_path)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="main",
        session_id="session-record",
        surface_id="surface-record",
    )
    runtime = _FakeBrowserRuntime(session)

    with pytest.raises(WebSessionError) as exc_info:
        _dispatch_browser(
            kind=WebBrowserOperationKind.STATE,
            registry=registry,
            runtime=runtime,
        )

    assert exc_info.value.code == "browser_session_mismatch"
    assert runtime.calls == [
        WebBrowserOperation(plugin_id="plugin.host", window_key="main", kind=WebBrowserOperationKind.STATE)
    ]


def test_browser_control_routes_all_operations_through_single_port(tmp_path: Path) -> None:
    registry, session = _registered_window(tmp_path)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="main",
        session_id=session.session_id,
        surface_id=session.surface_id,
    )
    runtime = _FakeBrowserRuntime(session)

    assert _dispatch_browser(kind=WebBrowserOperationKind.STATE, registry=registry, runtime=runtime)
    assert _dispatch_browser(
        kind=WebBrowserOperationKind.NAVIGATE,
        url="https://example.com",
        registry=registry,
        runtime=runtime,
    )
    assert _dispatch_browser(kind=WebBrowserOperationKind.BACK, registry=registry, runtime=runtime)
    assert _dispatch_browser(kind=WebBrowserOperationKind.FORWARD, registry=registry, runtime=runtime)
    assert _dispatch_browser(kind=WebBrowserOperationKind.RELOAD, registry=registry, runtime=runtime)
    assert _dispatch_browser(kind=WebBrowserOperationKind.STOP, registry=registry, runtime=runtime)

    assert runtime.calls == [
        WebBrowserOperation(plugin_id="plugin.host", window_key="main", kind=WebBrowserOperationKind.STATE),
        WebBrowserOperation(
            plugin_id="plugin.host",
            window_key="main",
            kind=WebBrowserOperationKind.NAVIGATE,
            url="https://example.com",
        ),
        WebBrowserOperation(plugin_id="plugin.host", window_key="main", kind=WebBrowserOperationKind.BACK),
        WebBrowserOperation(plugin_id="plugin.host", window_key="main", kind=WebBrowserOperationKind.FORWARD),
        WebBrowserOperation(plugin_id="plugin.host", window_key="main", kind=WebBrowserOperationKind.RELOAD),
        WebBrowserOperation(plugin_id="plugin.host", window_key="main", kind=WebBrowserOperationKind.STOP),
    ]


def test_internal_auto_reload_uses_cache_bypassing_browser_operation(tmp_path: Path) -> None:
    registry, session = _registered_window(tmp_path)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="main",
        session_id=session.session_id,
        surface_id=session.surface_id,
    )
    runtime = _FakeBrowserRuntime(session)

    assert (
        reload_web_host_browser_ignore_cache(
            plugin_id="plugin.host",
            window_key="main",
            registry=registry,
            runtime=runtime,
        )
        == session
    )
    assert runtime.calls == [
        WebBrowserOperation(
            plugin_id="plugin.host",
            window_key="main",
            kind=WebBrowserOperationKind.RELOAD_IGNORE_CACHE,
        )
    ]


class _RecordingKeyboardRuntime:
    def __init__(self, *, event_log: list[str] | None = None) -> None:
        self.dispatched: list[tuple[str, WebKeyboardCommand]] = []
        self.event_log = event_log

    def dispatch_keyboard_input(self, session_id: str, command: WebKeyboardCommand) -> WebHelperProcessInfo:
        if self.event_log is not None:
            self.event_log.append("keyboard")
        self.dispatched.append((session_id, command))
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

    def get_session(self, session_id: str) -> WebSessionInfo | None:
        raise AssertionError("reload's ledger flush must not need get_session")


class _RecordingPointerRuntime(_FakeLoopRuntime):
    def __init__(self, session: WebSessionInfo, *, event_log: list[str]) -> None:
        super().__init__((session,))
        self.event_log = event_log

    @override
    def dispatch_pointer_input(
        self,
        session_id: str,
        command: WebPointerInputCommand,
    ) -> WebHelperProcessInfo:
        self.event_log.append("pointer")
        result: WebHelperProcessInfo = super().dispatch_pointer_input(session_id, command)
        return result


def test_reload_flushes_stuck_keyboard_ledger_keys_for_the_reloaded_session(tmp_path: Path) -> None:
    # A reload discards the page's DOM, so a key the ledger still has recorded
    # as held down can never naturally receive its release from the new page.
    registry, session = _registered_window(tmp_path)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="main",
        session_id=session.session_id,
        surface_id=session.surface_id,
    )
    browser_runtime = _FakeBrowserRuntime(session)
    keyboard_runtime = _RecordingKeyboardRuntime()
    ledger = WebHostKeyboardLedger(pressed_keys={session.session_id: frozenset({"a", "shift_l"})})

    _dispatch_browser(
        kind=WebBrowserOperationKind.RELOAD,
        registry=registry,
        runtime=browser_runtime,
        input_dependencies=WebHostInputDependencies(
            keyboard_runtime=keyboard_runtime,
            keyboard_ledger=ledger,
        ),
    )

    assert ledger.pressed_keys.get(session.session_id) is None
    assert {(sid, command.kind, command.payload) for sid, command in keyboard_runtime.dispatched} == {
        (session.session_id, WebKeyboardInputKind.KEY_UP, "a"),
        (session.session_id, WebKeyboardInputKind.KEY_UP, "shift_l"),
    }


def test_reload_is_a_no_op_on_the_ledger_when_no_key_was_held(tmp_path: Path) -> None:
    registry, session = _registered_window(tmp_path)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="main",
        session_id=session.session_id,
        surface_id=session.surface_id,
    )
    browser_runtime = _FakeBrowserRuntime(session)
    keyboard_runtime = _RecordingKeyboardRuntime()
    ledger = WebHostKeyboardLedger()

    _dispatch_browser(
        kind=WebBrowserOperationKind.RELOAD,
        registry=registry,
        runtime=browser_runtime,
        input_dependencies=WebHostInputDependencies(
            keyboard_runtime=keyboard_runtime,
            keyboard_ledger=ledger,
        ),
    )

    assert ledger.pressed_keys == {}
    assert keyboard_runtime.dispatched == []


@pytest.mark.parametrize(
    ("kind", "url"),
    [
        (WebBrowserOperationKind.NAVIGATE, "https://example.com"),
        (WebBrowserOperationKind.BACK, None),
        (WebBrowserOperationKind.FORWARD, None),
        (WebBrowserOperationKind.RELOAD, None),
        (WebBrowserOperationKind.RELOAD_IGNORE_CACHE, None),
    ],
)
def test_document_replacing_browser_operations_settle_keyboard_before_replacing_document(
    tmp_path: Path,
    kind: WebBrowserOperationKind,
    url: str | None,
) -> None:
    registry, session = _registered_window(tmp_path)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="main",
        session_id=session.session_id,
        surface_id=session.surface_id,
    )
    event_log: list[str] = []
    browser_runtime = _FakeBrowserRuntime(session, event_log=event_log)
    keyboard_runtime = _RecordingKeyboardRuntime(event_log=event_log)
    ledger = WebHostKeyboardLedger(pressed_keys={session.session_id: frozenset({"a"})})

    dispatch_web_host_browser_operation(
        WebBrowserOperation(
            plugin_id="plugin.host",
            window_key="main",
            kind=kind,
            url=url,
        ),
        registry=registry,
        runtime=browser_runtime,
        input_dependencies=WebHostInputDependencies(
            keyboard_runtime=keyboard_runtime,
            keyboard_ledger=ledger,
        ),
    )

    assert event_log == ["keyboard", "browser"]


def test_navigation_settles_pointer_before_replacing_document(tmp_path: Path) -> None:
    registry, session = _registered_window(tmp_path)
    record = registry.bind_session(
        plugin_id="plugin.host",
        window_key="main",
        session_id=session.session_id,
        surface_id=session.surface_id,
    )
    event_log: list[str] = []
    browser_runtime = _FakeBrowserRuntime(session, event_log=event_log)
    pointer_runtime = _RecordingPointerRuntime(session, event_log=event_log)
    pointer_state = WebHostPointerState(
        active_owner=PointerSequenceOwner(
            kind=PointerSequenceOwnerKind.WEB,
            session_id=session.session_id,
            window_key=(record.plugin_id, record.window_key),
            area_key=record.area_key,
        ),
        active_presses={
            WEB_POINTER_BUTTON_LEFT: PointerPressTransaction(
                click_count=2,
                down_x=10.0,
                down_y=10.0,
                web_down_delivered=True,
            )
        },
        hover_session_id=session.session_id,
        hover_window_key=(record.plugin_id, record.window_key),
    )

    _dispatch_browser(
        kind=WebBrowserOperationKind.NAVIGATE,
        url="https://example.com",
        registry=registry,
        runtime=browser_runtime,
        input_dependencies=WebHostInputDependencies(
            pointer_runtime=pointer_runtime,
            pointer_state=pointer_state,
        ),
    )

    assert event_log == ["pointer", "pointer", "browser"]
    assert [(command.kind, command.click_count) for _session_id, command in pointer_runtime.pointer_commands] == [
        (WebPointerInputKind.UP, 2),
        (WebPointerInputKind.LEAVE, 1),
    ]
    assert pointer_state.active_owner is not None
    assert pointer_state.active_owner.kind == PointerSequenceOwnerKind.CONSUMED
