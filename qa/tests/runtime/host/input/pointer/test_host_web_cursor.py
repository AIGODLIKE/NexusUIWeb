from __future__ import annotations

import pytest

from nexus_web.backend.input import pointer as backend_web_cursor
from nexus_web.contracts.session import WebSessionStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.host.input import web_cursor
from nexus_web.runtime.input.cursor import WebCursorIntent, WebCursorType


def test_activation_cursor_snapshot_is_applied_once_and_future_sequences_advance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = web_cursor._new_cursor_state()
    intent = WebCursorIntent(
        sequence=7,
        surface_id="surface",
        cursor_type=WebCursorType.NORTHEASTRESIZE,
    )
    applied: list[tuple[int, int]] = []

    def uses_framework_cursor(_state: dict[str, object]) -> bool:
        return True

    def ensure_cursor_lease(_state: dict[str, object]) -> bool:
        return True

    def prepare_target_switch(_state: dict[str, object], *, window_pointer: int) -> None:
        del window_pointer

    def apply_safe_cursor(_state: dict[str, object]) -> None:
        return None

    def read_cursor_intent(_session_id: str | None) -> WebCursorIntent:
        return intent

    def apply_cursor(window_pointer: int, current_intent: WebCursorIntent) -> bool:
        applied.append((window_pointer, current_intent.sequence))
        return True

    monkeypatch.setattr(web_cursor, "_cursor_state", lambda: state)
    monkeypatch.setattr(web_cursor, "_prepare_target_switch", prepare_target_switch)
    monkeypatch.setattr(web_cursor, "_apply_safe_cursor", apply_safe_cursor)
    monkeypatch.setattr(web_cursor, "_active_web_target_uses_framework_cursor", uses_framework_cursor)
    monkeypatch.setattr(web_cursor, "_ensure_cursor_lease", ensure_cursor_lease)
    monkeypatch.setattr(web_cursor, "_read_cursor_intent", read_cursor_intent)
    monkeypatch.setattr(backend_web_cursor, "apply_web_cursor_intent", apply_cursor)

    web_cursor._activate_web_target(window_pointer=101, session_id="session")

    assert web_cursor._state_int(state, "min_sequence") == 7
    assert web_cursor._state_int(state, "last_sequence") == 0

    intent = WebCursorIntent(
        sequence=6,
        surface_id="surface",
        cursor_type=WebCursorType.NORTHEASTRESIZE,
    )
    web_cursor.sync_active_web_cursor()

    assert applied == []
    assert web_cursor._state_int(state, "last_sequence") == 0

    intent = WebCursorIntent(
        sequence=7,
        surface_id="surface",
        cursor_type=WebCursorType.NORTHEASTRESIZE,
    )
    web_cursor.sync_active_web_cursor()
    web_cursor.sync_active_web_cursor()

    assert applied == [(101, 7)]

    intent = WebCursorIntent(
        sequence=8,
        surface_id="surface",
        cursor_type=WebCursorType.NORTHEASTRESIZE,
    )
    web_cursor.sync_active_web_cursor()

    assert applied == [(101, 7), (101, 8)]


def test_failed_cursor_application_remains_retryable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = web_cursor._new_cursor_state()
    state.update(
        {
            "window_pointer": 101,
            "session_id": "session",
            "owner_kind": "web",
            "min_sequence": 7,
        }
    )
    intent = WebCursorIntent(
        sequence=7,
        surface_id="surface",
        cursor_type=WebCursorType.NORTHEASTRESIZE,
    )
    attempts = 0
    safe_fallbacks: list[int] = []
    retries = 0

    def uses_framework_cursor(_state: dict[str, object]) -> bool:
        return True

    def ensure_cursor_lease(_state: dict[str, object]) -> bool:
        return True

    def read_cursor_intent(_session_id: str | None) -> WebCursorIntent:
        return intent

    def apply_cursor(_window_pointer: int, _intent: WebCursorIntent) -> bool:
        nonlocal attempts

        attempts += 1
        return attempts == 2

    def apply_safe_cursor(window_pointer: int) -> bool:
        safe_fallbacks.append(window_pointer)
        return True

    def continue_retry(_state: dict[str, object]) -> None:
        nonlocal retries

        retries += 1

    monkeypatch.setattr(web_cursor, "_cursor_state", lambda: state)
    monkeypatch.setattr(web_cursor, "_active_web_target_uses_framework_cursor", uses_framework_cursor)
    monkeypatch.setattr(web_cursor, "_ensure_cursor_lease", ensure_cursor_lease)
    monkeypatch.setattr(web_cursor, "_read_cursor_intent", read_cursor_intent)
    monkeypatch.setattr(web_cursor, "_continue_retry_if_pending", continue_retry)
    monkeypatch.setattr(backend_web_cursor, "apply_web_cursor_intent", apply_cursor)
    monkeypatch.setattr(backend_web_cursor, "apply_safe_web_cursor", apply_safe_cursor)

    web_cursor.sync_active_web_cursor()

    assert attempts == 1
    assert safe_fallbacks == [101]
    assert web_cursor._state_int(state, "last_sequence") == 0
    assert retries == 1

    web_cursor.sync_active_web_cursor()

    assert attempts == 2
    assert web_cursor._state_int(state, "last_sequence") == 7
    assert retries == 1


def test_framework_cursor_tracks_framework_local_current_url() -> None:
    from dataclasses import replace

    from nexus_web.runtime.session.state.store import WebSessionStore
    from nexus_web.runtime.session.webui.support import local_file_document_key

    origin = "local-11111111111111111111111111111111.22222222222222222222222222222222.localhost"
    nexus_url = f"http://{origin}/index.html"
    store = WebSessionStore()
    session = store.create_waiting_session(
        __import__("nexus_web.contracts.session", fromlist=["WebSessionRequest"]).WebSessionRequest(
            plugin_id="plugin.cursor",
            client_key="client.cursor",
            source=WebSourceInfo(
                kind=WebSourceKind.LOCAL_PLUGIN,
                value=nexus_url,
                resource_root_id="assets",
            ),
        )
    )
    running = replace(
        session,
        status=WebSessionStatus.RUNNING,
        current_url=nexus_url,
    )
    assert local_file_document_key(running.current_url) is not None
    assert web_cursor._session_uses_framework_cursor(running)
    assert web_cursor._session_uses_framework_cursor(replace(running, current_url=f"{nexus_url}?theme=dark#panel"))
    assert not web_cursor._session_uses_framework_cursor(replace(running, current_url=f"http://{origin}/other.html"))

    file_session = replace(
        running,
        source=replace(running.source, value="file:///tmp/index.html"),
        current_url="file:///tmp/index.html",
    )
    assert web_cursor._session_uses_framework_cursor(file_session)

    # Navigating to an external page returns to the safe default arrow.
    remote = replace(running, current_url="https://example.test/")
    assert not web_cursor._session_uses_framework_cursor(remote)
    capability = replace(running, current_url="nexus-web://resource/token")
    assert not web_cursor._session_uses_framework_cursor(capability)


@pytest.mark.parametrize(
    ("direction", "expected"),
    [
        ((-1, 0), WebCursorType.EASTWESTRESIZE),
        ((0, 1), WebCursorType.NORTHSOUTHRESIZE),
        ((-1, -1), WebCursorType.NORTHEASTSOUTHWESTRESIZE),
        ((-1, 1), WebCursorType.NORTHWESTSOUTHEASTRESIZE),
    ],
)
def test_resize_cursor_uses_host_direction_and_releases_with_session(
    monkeypatch: pytest.MonkeyPatch,
    direction: tuple[int, int],
    expected: WebCursorType,
) -> None:
    state = web_cursor._new_cursor_state()
    applied: list[WebCursorType] = []
    released: list[int] = []

    def apply(window: int, intent: WebCursorIntent) -> bool:
        assert window == 101
        applied.append(intent.cursor_type)
        return True

    def release(window: int, *, safe_default: bool) -> bool:
        assert safe_default
        released.append(window)
        return True

    monkeypatch.setattr(web_cursor, "_cursor_state", lambda: state)

    def prepare_target_switch(_state: dict[str, object], *, window_pointer: int) -> None:
        assert window_pointer == 101

    monkeypatch.setattr(web_cursor, "_prepare_target_switch", prepare_target_switch)
    monkeypatch.setattr(backend_web_cursor, "apply_web_cursor_intent", apply)
    monkeypatch.setattr(backend_web_cursor, "release_web_cursor", release)
    web_cursor._activate_resize_target(101, direction, session_id="resizing")
    web_cursor.sync_active_web_cursor()
    web_cursor.release_web_cursor_for_session("unrelated", safe_default=True)
    assert applied == [expected] and not released
    web_cursor.release_web_cursor_for_session("resizing", safe_default=True)
    assert released == [101] and state == web_cursor._new_cursor_state()
