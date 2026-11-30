from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web import web
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.session import WebSessionStatus
from nexus_web.host import (
    WebHostAreaKey,
    WebHostPointerState,
    WebWindowRegistry,
    dispatch_web_host_keyboard_event,
    plan_web_window_session,
)
from qa.tests.runtime.host._host_fakes import _FakeLoopRuntime, _key_event, _session_from_request

_ImportCall = tuple[object, object, tuple[Path, ...], str, object | None]


def test_file_paste_is_consumed_and_not_forwarded_to_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    pasted = tmp_path / "image.png"
    pasted.write_bytes(b"not-used")
    plan = plan_web_window_session(
        plugin_id="plugin.external_files_keyboard",
        client_key="client.external_files_keyboard",
        window_key="main",
        spec=web.window(
            web.local_app("index.html"),
            size=web.window_size((100, 80)),
            external_files=web.external_files(gestures=("paste",)),
        ),
        default_root=tmp_path,
        area_key=WebHostAreaKey(window_pointer=10, area_pointer=20),
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id=plan.record.plugin_id,
        window_key=plan.record.window_key,
        session_id="session-keyboard-paste",
        surface_id="surface-keyboard-paste",
    )
    registry.focus(plugin_id=plan.record.plugin_id, window_key=plan.record.window_key)
    session = replace(
        _session_from_request(plan.session_request, session_id="session-keyboard-paste"),
        status=WebSessionStatus.RUNNING,
    )
    runtime = _FakeLoopRuntime((session,))
    dispatches: list[_ImportCall] = []
    monkeypatch.setattr("nexus_web.backend.current_clipboard_file_paths", lambda: (pasted,))

    def dispatch_import(
        *,
        record: object,
        session: object,
        paths: tuple[Path | str, ...],
        source: object,
        client_point: object | None,
    ) -> object:
        dispatches.append(
            (
                record,
                session,
                tuple(Path(path) for path in paths),
                str(source),
                client_point,
            )
        )
        return object()

    monkeypatch.setattr("nexus_web.host.input.external_files.dispatch_external_file_import", dispatch_import)

    result = dispatch_web_host_keyboard_event(
        _key_event("V", ctrl=True),
        registry=registry,
        runtime=runtime,
        state=WebHostPointerState(
            focused_session_id="session-keyboard-paste",
            focused_window_key=(plan.record.plugin_id, plan.record.window_key),
        ),
    )

    assert result.consumed is True
    assert result.passed_through is False
    assert runtime.keyboard_commands == []
    assert dispatches == [
        (
            registry.get(plugin_id=plan.record.plugin_id, window_key=plan.record.window_key),
            session,
            (pasted,),
            "paste",
            None,
        )
    ]


def test_file_paste_reaches_dispatch_for_resource_io_only_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: a window declaring resource_io (no external_files) must
    still route Ctrl+V file paste into dispatch_external_file_import.

    Before the fix, this keyboard handler only ever checked
    ``record.external_files``, so a resource_io-only window's declared
    ``paste_files`` source was silently skipped -- dispatch_external_file_import
    was never even called.
    """

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    pasted = tmp_path / "image.png"
    pasted.write_bytes(b"not-used")
    plan = plan_web_window_session(
        plugin_id="plugin.external_files_keyboard_resource_io",
        client_key="client.external_files_keyboard_resource_io",
        window_key="main",
        spec=web.window(
            web.local_app("index.html"),
            size=web.window_size((100, 80)),
            resource_io=web.resource_io(imports=web.resource_imports(sources=("paste_files",))),
        ),
        default_root=tmp_path,
        area_key=WebHostAreaKey(window_pointer=10, area_pointer=20),
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id=plan.record.plugin_id,
        window_key=plan.record.window_key,
        session_id="session-keyboard-paste-resource-io",
        surface_id="surface-keyboard-paste-resource-io",
    )
    registry.focus(plugin_id=plan.record.plugin_id, window_key=plan.record.window_key)
    session = replace(
        _session_from_request(plan.session_request, session_id="session-keyboard-paste-resource-io"),
        status=WebSessionStatus.RUNNING,
    )
    runtime = _FakeLoopRuntime((session,))
    dispatches: list[_ImportCall] = []
    monkeypatch.setattr("nexus_web.backend.current_clipboard_file_paths", lambda: (pasted,))

    def dispatch_import(
        *,
        record: object,
        session: object,
        paths: tuple[Path | str, ...],
        source: object,
        client_point: object | None,
    ) -> object:
        dispatches.append(
            (
                record,
                session,
                tuple(Path(path) for path in paths),
                str(source),
                client_point,
            )
        )
        return object()

    monkeypatch.setattr("nexus_web.host.input.external_files.dispatch_external_file_import", dispatch_import)

    result = dispatch_web_host_keyboard_event(
        _key_event("V", ctrl=True),
        registry=registry,
        runtime=runtime,
        state=WebHostPointerState(
            focused_session_id="session-keyboard-paste-resource-io",
            focused_window_key=(plan.record.plugin_id, plan.record.window_key),
        ),
    )

    assert result.consumed is True
    assert result.passed_through is False
    assert runtime.keyboard_commands == []
    assert dispatches == [
        (
            registry.get(plugin_id=plan.record.plugin_id, window_key=plan.record.window_key),
            session,
            (pasted,),
            "paste",
            None,
        )
    ]


def test_file_paste_routes_clipboard_bitmap_when_no_file_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ctrl+V with a clipboard bitmap (and no file paths) routes into the paste_image path."""

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.external_files_keyboard_bitmap",
        client_key="client.external_files_keyboard_bitmap",
        window_key="main",
        spec=web.window(
            web.local_app("index.html"),
            size=web.window_size((100, 80)),
            resource_io=web.resource_io(imports=web.resource_imports(sources=("paste_image",))),
        ),
        default_root=tmp_path,
        area_key=WebHostAreaKey(window_pointer=10, area_pointer=20),
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id=plan.record.plugin_id,
        window_key=plan.record.window_key,
        session_id="session-keyboard-bitmap",
        surface_id="surface-keyboard-bitmap",
    )
    registry.focus(plugin_id=plan.record.plugin_id, window_key=plan.record.window_key)
    session = replace(
        _session_from_request(plan.session_request, session_id="session-keyboard-bitmap"),
        status=WebSessionStatus.RUNNING,
    )
    runtime = _FakeLoopRuntime((session,))
    png_bytes = b"\x89PNG\r\n\x1a\nfake-bitmap"
    bitmap_calls: list[bytes] = []
    monkeypatch.setattr("nexus_web.backend.current_clipboard_file_paths", lambda: ())
    monkeypatch.setattr("nexus_web.backend.read_clipboard_bitmap_png", lambda: png_bytes)

    def dispatch_bitmap(*, record: object, session: object, png_bytes: bytes) -> object:
        del record, session
        bitmap_calls.append(png_bytes)
        return object()

    monkeypatch.setattr("nexus_web.host.input.external_files.dispatch_clipboard_bitmap_paste", dispatch_bitmap)

    result = dispatch_web_host_keyboard_event(
        _key_event("V", ctrl=True),
        registry=registry,
        runtime=runtime,
        state=WebHostPointerState(
            focused_session_id="session-keyboard-bitmap",
            focused_window_key=(plan.record.plugin_id, plan.record.window_key),
        ),
    )

    assert result.consumed is True
    assert result.passed_through is False
    assert runtime.keyboard_commands == []
    assert bitmap_calls == [png_bytes]


def test_file_paste_failure_is_still_swallowed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    pasted = tmp_path / "image.png"
    pasted.write_bytes(b"not-used")
    plan = plan_web_window_session(
        plugin_id="plugin.external_files_keyboard_failure",
        client_key="client.external_files_keyboard_failure",
        window_key="main",
        spec=web.window(
            web.local_app("index.html"),
            size=web.window_size((100, 80)),
            external_files=web.external_files(gestures=("paste",)),
        ),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id=plan.record.plugin_id,
        window_key=plan.record.window_key,
        session_id="session-keyboard-paste-failure",
        surface_id="surface-keyboard-paste-failure",
    )
    registry.focus(plugin_id=plan.record.plugin_id, window_key=plan.record.window_key)
    session = replace(
        _session_from_request(plan.session_request, session_id="session-keyboard-paste-failure"),
        status=WebSessionStatus.RUNNING,
    )
    runtime = _FakeLoopRuntime((session,))
    monkeypatch.setattr("nexus_web.backend.current_clipboard_file_paths", lambda: (pasted,))

    def dispatch_import(**kwargs: object) -> object:
        del kwargs
        raise WebSessionError(WebSessionErrorCode.INVALID_SESSION_REQUEST, "simulated import failure")

    monkeypatch.setattr("nexus_web.host.input.external_files.dispatch_external_file_import", dispatch_import)

    result = dispatch_web_host_keyboard_event(
        _key_event("V", ctrl=True),
        registry=registry,
        runtime=runtime,
        state=WebHostPointerState(
            focused_session_id="session-keyboard-paste-failure",
            focused_window_key=(plan.record.plugin_id, plan.record.window_key),
        ),
    )

    assert result.consumed is True
    assert result.passed_through is False
    assert result.failed is True
    assert runtime.keyboard_commands == []


def test_file_paste_is_swallowed_even_when_window_does_not_declare_external_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    pasted = tmp_path / "image.png"
    pasted.write_bytes(b"not-used")
    plan = plan_web_window_session(
        plugin_id="plugin.external_files_keyboard_plain",
        client_key="client.external_files_keyboard_plain",
        window_key="main",
        spec=web.window(web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id=plan.record.plugin_id,
        window_key=plan.record.window_key,
        session_id="session-keyboard-plain",
        surface_id="surface-keyboard-plain",
    )
    registry.focus(plugin_id=plan.record.plugin_id, window_key=plan.record.window_key)
    session = replace(
        _session_from_request(plan.session_request, session_id="session-keyboard-plain"),
        status=WebSessionStatus.RUNNING,
    )
    runtime = _FakeLoopRuntime((session,))
    monkeypatch.setattr("nexus_web.backend.current_clipboard_file_paths", lambda: (pasted,))

    result = dispatch_web_host_keyboard_event(
        _key_event("V", ctrl=True),
        registry=registry,
        runtime=runtime,
        state=WebHostPointerState(
            focused_session_id="session-keyboard-plain",
            focused_window_key=(plan.record.plugin_id, plan.record.window_key),
        ),
    )

    assert result.consumed is True
    assert result.passed_through is False
    assert runtime.keyboard_commands == []
