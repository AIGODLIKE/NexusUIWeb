# pyright: reportUnusedFunction=false

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web import web
from nexus_web.backend.resource_io import external_file_drop as drop_module
from nexus_web.backend.viewport.area import BlenderAreaKeySnapshot
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus
from nexus_web.host.input import external_files as host_drop_module
from nexus_web.host.input.external_files import ExternalFileDropTarget, ExternalFileImportResult, ExternalFileSource
from nexus_web.host.window.registry import WebHostAreaKey, WebWindowRecord, clear_web_window_records
from nexus_web.runtime.gateway import sessions as gateway_sessions


@pytest.fixture(autouse=True)
def _reset_drop_module_state() -> Iterator[None]:
    drop_module._restore_native_file_handler_suppression()
    drop_module._file_drop_operator_class = None
    drop_module._file_drop_handler_class = None
    drop_module._file_drop_port = host_drop_module.new_blender_external_file_drop_port()
    host_drop_module._last_drop_target = None
    drop_module._last_web_drop_monotonic = None
    clear_web_window_records()
    yield
    drop_module._restore_native_file_handler_suppression()
    drop_module._file_drop_operator_class = None
    drop_module._file_drop_handler_class = None
    drop_module._file_drop_port = None
    host_drop_module._last_drop_target = None
    drop_module._last_web_drop_monotonic = None
    clear_web_window_records()


@dataclass(frozen=True, slots=True)
class _FakeFileItem:
    name: str


@dataclass(frozen=True, slots=True)
class _FakeOperator:
    directory: str
    filepath: str = ""
    files: tuple[_FakeFileItem, ...] = ()


@dataclass(slots=True)
class _FixedTargetPort:
    target: ExternalFileDropTarget

    def poll_drop(self, *, context: object, point: object | None) -> bool:
        del context, point
        return True

    def dispatch_drop(self, *, paths: tuple[Path, ...]) -> bool:
        result = host_drop_module.dispatch_external_file_import(
            record=self.target.record,
            session=self.target.session,
            paths=paths,
            source="drop",
            client_point=self.target.client_point,
        )
        return result.targeted

    def clear(self) -> None:
        pass


@dataclass(frozen=True, slots=True)
class _FakeRect:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True, slots=True)
class _FakeExternalFiles:
    gestures: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _FakeRegistry:
    record: WebWindowRecord | None = None
    records: tuple[WebWindowRecord, ...] = ()

    def get(self, *, plugin_id: str, window_key: str) -> WebWindowRecord | None:
        candidates = self.records or (() if self.record is None else (self.record,))
        return next(
            (record for record in candidates if record.plugin_id == plugin_id and record.window_key == window_key),
            None,
        )

    def list_records(self) -> tuple[WebWindowRecord, ...]:
        if self.records:
            return self.records
        return () if self.record is None else (self.record,)


def _running_session(
    *,
    session_id: str = "session",
    surface_id: str = "surface",
    document_id: str = "document",
    connection_epoch: int = 1,
) -> WebSessionInfo:
    return cast(
        WebSessionInfo,
        SimpleNamespace(
            session_id=session_id,
            surface_id=surface_id,
            document_id=document_id,
            connection_epoch=connection_epoch,
            status=WebSessionStatus.RUNNING,
        ),
    )


def _bind_cached_target_resolution(
    monkeypatch: pytest.MonkeyPatch,
    *,
    record: WebWindowRecord,
    session: WebSessionInfo,
    registry: _FakeRegistry | None = None,
) -> None:
    resolved_registry = registry or _FakeRegistry(record=record)

    def get_session(session_id: str) -> WebSessionInfo | None:
        return session if session_id == session.session_id else None

    monkeypatch.setattr(host_drop_module, "get_web_window_registry", lambda: resolved_registry)
    monkeypatch.setattr(gateway_sessions, "get_session", get_session)


def _assert_cached_target_matches(expected: ExternalFileDropTarget) -> None:
    cached = host_drop_module._cached_drop_target()
    assert cached is not None
    assert cached.record is expected.record
    assert cached.session is expected.session
    assert cached.client_point == expected.client_point


def _none_area_point(context: object) -> None:
    del context
    return None


def _context_area_key_10_20(context: object) -> BlenderAreaKeySnapshot:
    del context
    return BlenderAreaKeySnapshot(window_pointer=10, area_pointer=20)


def _false_poll_drop(context: object) -> bool:
    del context
    return False


def _fake_property(**kwargs: object) -> dict[str, object]:
    return dict(kwargs)


def test_file_drop_operator_properties_match_blender_file_handler_contract() -> None:
    class OperatorBase:
        pass

    class FileHandlerBase:
        pass

    class FileListElement:
        pass

    def fake_string_property(**kwargs: object) -> tuple[str, dict[str, object]]:
        return ("string", dict(kwargs))

    def fake_collection_property(**kwargs: object) -> tuple[str, dict[str, object]]:
        return ("collection", dict(kwargs))

    parts = drop_module._FileDropRegistrationParts(
        operator_base=OperatorBase,
        file_handler_base=FileHandlerBase,
        string_property=fake_string_property,
        collection_property=fake_collection_property,
        file_list_element=FileListElement,
    )

    operator_class = drop_module._make_file_drop_operator_class(parts)

    assert operator_class.__annotations__ == {
        "filepath": ("string", {"subtype": "FILE_PATH", "options": {"SKIP_SAVE", "HIDDEN"}}),
        "directory": ("string", {"subtype": "DIR_PATH", "options": {"SKIP_SAVE", "HIDDEN"}}),
        "files": (
            "collection",
            {"type": FileListElement, "options": {"SKIP_SAVE", "HIDDEN"}},
        ),
    }


def test_file_drop_install_repairs_stale_registered_class_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class OperatorBase:
        pass

    class FileHandlerBase:
        pass

    parts = drop_module._FileDropRegistrationParts(
        operator_base=OperatorBase,
        file_handler_base=FileHandlerBase,
        string_property=_fake_property,
        collection_property=_fake_property,
        file_list_element=object(),
    )
    registered: set[type[object]] = set()
    register_calls: list[type[object]] = []

    def register_class(cls: type[object]) -> None:
        register_calls.append(cls)
        registered.add(cls)

    def is_registered(cls: type[object]) -> bool:
        return cls in registered

    monkeypatch.setattr(drop_module, "_file_drop_registration_parts", lambda: parts)
    monkeypatch.setattr(drop_module.registry, "register_blender_class", register_class)
    monkeypatch.setattr(drop_module.registry, "unregister_blender_class", registered.discard)
    monkeypatch.setattr(drop_module.registry, "is_blender_class_registered", is_registered)
    monkeypatch.setattr(drop_module, "_install_native_file_handler_suppression", lambda: None)

    assert (
        drop_module.install_external_file_drop_handler(host_drop_module.new_blender_external_file_drop_port()) is True
    )
    original_handler = drop_module._file_drop_handler_class
    assert original_handler is not None
    registered.discard(original_handler)

    assert (
        drop_module.install_external_file_drop_handler(host_drop_module.new_blender_external_file_drop_port()) is True
    )
    assert drop_module._file_drop_handler_class is not original_handler
    assert len(register_calls) == 4
    assert len(registered) == 2


def test_file_drop_install_rolls_back_classes_when_required_suppression_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class OperatorBase:
        pass

    class FileHandlerBase:
        pass

    parts = drop_module._FileDropRegistrationParts(
        operator_base=OperatorBase,
        file_handler_base=FileHandlerBase,
        string_property=_fake_property,
        collection_property=_fake_property,
        file_list_element=object(),
    )
    registered: set[type[object]] = set()

    def fail_suppression() -> None:
        raise RuntimeError("suppression failed")

    def is_registered(cls: type[object]) -> bool:
        return cls in registered

    monkeypatch.setattr(drop_module, "_file_drop_registration_parts", lambda: parts)
    monkeypatch.setattr(drop_module.registry, "register_blender_class", registered.add)
    monkeypatch.setattr(drop_module.registry, "unregister_blender_class", registered.discard)
    monkeypatch.setattr(drop_module.registry, "is_blender_class_registered", is_registered)
    monkeypatch.setattr(
        drop_module,
        "_install_native_file_handler_suppression",
        fail_suppression,
    )

    with pytest.raises(RuntimeError, match="suppression failed"):
        drop_module.install_external_file_drop_handler(host_drop_module.new_blender_external_file_drop_port())

    assert registered == set()
    assert drop_module._file_drop_operator_class is None
    assert drop_module._file_drop_handler_class is None


def test_file_drop_execute_path_dispatches_cached_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = cast(WebWindowRecord, object())
    session = cast(WebSessionInfo, object())
    target = ExternalFileDropTarget(record=record, session=session, client_point=(12.0, 34.0))
    operator = _FakeOperator(directory=str(tmp_path), files=(_FakeFileItem(name="image.png"),))
    calls: list[dict[str, object]] = []

    def fake_dispatch_external_file_import(
        *,
        record: WebWindowRecord,
        session: WebSessionInfo,
        paths: tuple[Path | str, ...],
        source: ExternalFileSource,
        client_point: tuple[float, float] | None,
    ) -> ExternalFileImportResult:
        calls.append(
            {
                "record": record,
                "session": session,
                "paths": paths,
                "source": source,
                "client_point": client_point,
            }
        )
        return ExternalFileImportResult(targeted=True, delivered=1, accepted_files=len(paths), rejected_files=0)

    monkeypatch.setattr(host_drop_module, "dispatch_external_file_import", fake_dispatch_external_file_import)
    drop_module._file_drop_port = _FixedTargetPort(target)

    assert drop_module._execute_external_file_import(operator=operator) == {"FINISHED"}
    assert calls == [
        {
            "record": record,
            "session": session,
            "paths": (tmp_path / "image.png",),
            "source": "drop",
            "client_point": (12.0, 34.0),
        }
    ]


def test_operator_paths_joins_absolute_directory_and_file_names(tmp_path: Path) -> None:
    operator = _FakeOperator(
        directory=str(tmp_path),
        files=(_FakeFileItem(name="first.png"), _FakeFileItem(name="second.jpg")),
    )

    assert drop_module._operator_paths(operator) == (tmp_path / "first.png", tmp_path / "second.jpg")


def test_operator_paths_falls_back_to_absolute_filepath_without_directory(tmp_path: Path) -> None:
    filepath = tmp_path / "image.png"
    operator = _FakeOperator(directory="", filepath=str(filepath), files=(_FakeFileItem(name="image.png"),))

    assert drop_module._operator_paths(operator) == (filepath,)


def test_operator_paths_rejects_incomplete_or_relative_paths() -> None:
    file = _FakeFileItem(name="image.png")

    assert drop_module._operator_paths(_FakeOperator(directory="", files=(file,))) == ()
    assert drop_module._operator_paths(_FakeOperator(directory="relative", files=(file,))) == ()
    assert drop_module._operator_paths(_FakeOperator(directory="", filepath="image.png")) == ()


def test_file_drop_execute_rejects_incomplete_paths_without_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    target = ExternalFileDropTarget(
        record=cast(WebWindowRecord, object()),
        session=cast(WebSessionInfo, object()),
        client_point=(12.0, 34.0),
    )
    operator = _FakeOperator(directory="", files=(_FakeFileItem(name="image.png"),))

    def unexpected_dispatch(**kwargs: object) -> ExternalFileImportResult:
        del kwargs
        pytest.fail("incomplete drag metadata must not be dispatched")

    monkeypatch.setattr(host_drop_module, "dispatch_external_file_import", unexpected_dispatch)
    drop_module._file_drop_port = _FixedTargetPort(target)

    assert drop_module._execute_external_file_import(operator=operator) == {"CANCELLED"}


def test_file_drop_execute_path_dispatches_multiple_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = cast(WebWindowRecord, object())
    session = cast(WebSessionInfo, object())
    target = ExternalFileDropTarget(record=record, session=session, client_point=(56.0, 78.0))
    operator = _FakeOperator(
        directory=str(tmp_path),
        files=(
            _FakeFileItem(name="first.png"),
            _FakeFileItem(name="second.jpg"),
        ),
    )
    calls: list[tuple[Path | str, ...]] = []

    def fake_dispatch_external_file_import(
        *,
        record: WebWindowRecord,
        session: WebSessionInfo,
        paths: tuple[Path | str, ...],
        source: ExternalFileSource,
        client_point: tuple[float, float] | None,
    ) -> ExternalFileImportResult:
        del record, session, source, client_point
        calls.append(paths)
        return ExternalFileImportResult(targeted=True, delivered=1, accepted_files=len(paths), rejected_files=0)

    monkeypatch.setattr(host_drop_module, "dispatch_external_file_import", fake_dispatch_external_file_import)
    drop_module._file_drop_port = _FixedTargetPort(target)

    assert drop_module._execute_external_file_import(operator=operator) == {"FINISHED"}
    assert calls == [
        (
            tmp_path / "first.png",
            tmp_path / "second.jpg",
        )
    ]


def test_file_drop_execute_returns_cancelled_when_dispatch_no_longer_targets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = ExternalFileDropTarget(
        record=cast(WebWindowRecord, object()),
        session=cast(WebSessionInfo, object()),
        client_point=(12.0, 34.0),
    )
    operator = _FakeOperator(directory=str(tmp_path), files=(_FakeFileItem(name="image.png"),))

    def dispatch_not_targeted(
        *,
        record: WebWindowRecord,
        session: WebSessionInfo,
        paths: tuple[Path | str, ...],
        source: ExternalFileSource,
        client_point: tuple[float, float] | None,
    ) -> ExternalFileImportResult:
        del record, session, paths, source, client_point
        return ExternalFileImportResult(targeted=False)

    monkeypatch.setattr(
        host_drop_module,
        "dispatch_external_file_import",
        dispatch_not_targeted,
    )
    drop_module._file_drop_port = _FixedTargetPort(target)

    assert drop_module._execute_external_file_import(operator=operator) == {"CANCELLED"}
    assert drop_module._last_web_drop_monotonic is None


def test_cached_drop_target_rejects_document_identity_drift(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = cast(
        WebWindowRecord,
        SimpleNamespace(
            plugin_id="plugin",
            window_key="window",
            session_id="session",
            surface_id="surface",
            external_files=_FakeExternalFiles(gestures=("drop",)),
        ),
    )
    original = _running_session()
    target = ExternalFileDropTarget(
        record=record,
        session=original,
        client_point=(12.0, 34.0),
    )
    _cache_registry = _FakeRegistry(record=record)
    monkeypatch.setattr(host_drop_module, "get_web_window_registry", lambda: _cache_registry)
    replacement = _running_session(
        document_id="document.replacement",
        connection_epoch=original.connection_epoch + 1,
    )

    def replacement_session(_session_id: str) -> WebSessionInfo:
        return replacement

    monkeypatch.setattr(gateway_sessions, "get_session", replacement_session)

    host_drop_module._cache_drop_target(target)

    assert host_drop_module._cached_drop_target() is None


def test_file_drop_poll_uses_last_pointer_target_when_cursor_point_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected_area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    record = cast(
        WebWindowRecord,
        SimpleNamespace(
            plugin_id="plugin",
            window_key="window",
            session_id="session",
            surface_id="surface",
            external_files=_FakeExternalFiles(gestures=("drop",)),
        ),
    )
    session = _running_session()
    target = ExternalFileDropTarget(
        record=record,
        session=session,
        client_point=(4.0, 5.0),
    )
    calls: list[dict[str, object]] = []

    def fake_external_file_drop_target_at_area_point(
        *,
        area_key: WebHostAreaKey | None,
        x: float,
        y: float,
        registry: object | None = None,
    ) -> ExternalFileDropTarget | None:
        calls.append({"area_key": area_key, "x": x, "y": y, "registry": registry})
        return target if area_key == expected_area_key and x == 12.0 and y == 34.0 else None

    monkeypatch.setattr(drop_module, "_current_area_point", _none_area_point)
    monkeypatch.setattr(
        host_drop_module,
        "current_context_area_key",
        _context_area_key_10_20,
    )
    monkeypatch.setattr(
        host_drop_module,
        "get_web_host_pointer_state",
        lambda: SimpleNamespace(last_area_key=expected_area_key, last_x=12.0, last_y=34.0),
    )
    monkeypatch.setattr(
        host_drop_module,
        "external_file_drop_target_at_area_point",
        fake_external_file_drop_target_at_area_point,
    )
    _bind_cached_target_resolution(monkeypatch, record=record, session=session)

    assert drop_module._poll_drop(object()) is True
    _assert_cached_target_matches(target)
    assert calls == [{"area_key": expected_area_key, "x": 12.0, "y": 34.0, "registry": None}]


def test_file_drop_poll_ignores_stale_last_pointer_from_another_area(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale_area_key = WebHostAreaKey(window_pointer=99, area_pointer=20)
    calls: list[dict[str, object]] = []

    def fake_external_file_drop_target_at_area_point(
        *,
        area_key: WebHostAreaKey | None,
        x: float,
        y: float,
        registry: object | None = None,
    ) -> ExternalFileDropTarget | None:
        calls.append({"area_key": area_key, "x": x, "y": y, "registry": registry})
        return ExternalFileDropTarget(
            record=cast(WebWindowRecord, object()),
            session=cast(WebSessionInfo, object()),
            client_point=(0.0, 0.0),
        )

    monkeypatch.setattr(drop_module, "_current_area_point", _none_area_point)
    monkeypatch.setattr(
        host_drop_module,
        "current_context_area_key",
        _context_area_key_10_20,
    )
    monkeypatch.setattr(
        host_drop_module,
        "get_web_host_pointer_state",
        lambda: SimpleNamespace(last_area_key=stale_area_key, last_x=12.0, last_y=34.0),
    )
    monkeypatch.setattr(
        host_drop_module,
        "external_file_drop_target_at_area_point",
        fake_external_file_drop_target_at_area_point,
    )

    assert drop_module._poll_drop(object()) is False
    assert calls == []


def test_file_drop_poll_uses_hovered_window_when_pointer_point_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    record = cast(
        WebWindowRecord,
        SimpleNamespace(
            plugin_id="plugin",
            window_key="window",
            session_id="session",
            surface_id="surface",
            area_key=area_key,
            external_files=_FakeExternalFiles(gestures=("drop",)),
            rect=_FakeRect(x=10.0, y=20.0, width=30.0, height=40.0),
        ),
    )
    registry = _FakeRegistry(record=record)
    session = _running_session()
    target = ExternalFileDropTarget(
        record=record,
        session=session,
        client_point=(15.0, 20.0),
    )
    calls: list[dict[str, object]] = []

    def fake_external_file_drop_target_at_area_point(
        *,
        area_key: WebHostAreaKey | None,
        x: float,
        y: float,
        registry: object | None = None,
    ) -> ExternalFileDropTarget | None:
        calls.append({"area_key": area_key, "x": x, "y": y, "registry": registry})
        return target

    monkeypatch.setattr(drop_module, "_current_area_point", _none_area_point)
    monkeypatch.setattr(host_drop_module, "current_context_area_key", _context_area_key_10_20)
    monkeypatch.setattr(
        host_drop_module,
        "get_web_host_pointer_state",
        lambda: SimpleNamespace(last_area_key=None, last_x=0.0, last_y=0.0, hover_window_key=("plugin", "window")),
    )
    monkeypatch.setattr(host_drop_module, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(
        host_drop_module,
        "external_file_drop_target_at_area_point",
        fake_external_file_drop_target_at_area_point,
    )
    _bind_cached_target_resolution(
        monkeypatch,
        record=record,
        session=session,
        registry=registry,
    )

    assert drop_module._poll_drop(object()) is True
    _assert_cached_target_matches(target)
    assert calls == [{"area_key": area_key, "x": 25.0, "y": 40.0, "registry": registry}]


def test_file_drop_poll_ignores_hovered_window_when_center_hit_resolves_elsewhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    hovered_record = cast(
        WebWindowRecord,
        SimpleNamespace(
            plugin_id="plugin",
            window_key="window",
            session_id="session",
            surface_id="surface",
            area_key=area_key,
            external_files=_FakeExternalFiles(gestures=("drop",)),
            rect=_FakeRect(x=10.0, y=20.0, width=30.0, height=40.0),
        ),
    )
    other_record = cast(WebWindowRecord, SimpleNamespace(plugin_id="other", window_key="window"))
    registry = _FakeRegistry(record=hovered_record)
    target = ExternalFileDropTarget(
        record=other_record,
        session=cast(WebSessionInfo, object()),
        client_point=(15.0, 20.0),
    )

    def fake_external_file_drop_target_at_area_point(**kwargs: object) -> ExternalFileDropTarget:
        del kwargs
        return target

    monkeypatch.setattr(drop_module, "_current_area_point", _none_area_point)
    monkeypatch.setattr(host_drop_module, "current_context_area_key", _context_area_key_10_20)
    monkeypatch.setattr(
        host_drop_module,
        "get_web_host_pointer_state",
        lambda: SimpleNamespace(last_area_key=None, last_x=0.0, last_y=0.0, hover_window_key=("plugin", "window")),
    )
    monkeypatch.setattr(host_drop_module, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(
        host_drop_module, "external_file_drop_target_at_area_point", fake_external_file_drop_target_at_area_point
    )

    assert drop_module._poll_drop(object()) is False
    assert host_drop_module._cached_drop_target() is None


def test_file_drop_poll_uses_single_drop_window_when_pointer_context_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    record = cast(
        WebWindowRecord,
        SimpleNamespace(
            plugin_id="plugin",
            window_key="window",
            session_id="session",
            surface_id="surface",
            area_key=area_key,
            external_files=_FakeExternalFiles(gestures=("drop",)),
            rect=_FakeRect(x=10.0, y=20.0, width=30.0, height=40.0),
        ),
    )
    registry = _FakeRegistry(records=(record,))
    session = _running_session()
    target = ExternalFileDropTarget(
        record=record,
        session=session,
        client_point=(15.0, 20.0),
    )
    calls: list[dict[str, object]] = []

    def fake_external_file_drop_target_at_area_point(
        *,
        area_key: WebHostAreaKey | None,
        x: float,
        y: float,
        registry: object | None = None,
    ) -> ExternalFileDropTarget | None:
        calls.append({"area_key": area_key, "x": x, "y": y, "registry": registry})
        return target

    monkeypatch.setattr(drop_module, "_current_area_point", _none_area_point)
    monkeypatch.setattr(host_drop_module, "current_context_area_key", _context_area_key_10_20)
    monkeypatch.setattr(
        host_drop_module,
        "get_web_host_pointer_state",
        lambda: SimpleNamespace(last_area_key=None, last_x=0.0, last_y=0.0, hover_window_key=None),
    )
    monkeypatch.setattr(host_drop_module, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(
        host_drop_module,
        "external_file_drop_target_at_area_point",
        fake_external_file_drop_target_at_area_point,
    )
    _bind_cached_target_resolution(
        monkeypatch,
        record=record,
        session=session,
        registry=registry,
    )

    assert drop_module._poll_drop(object()) is True
    _assert_cached_target_matches(target)
    assert calls == [{"area_key": area_key, "x": 25.0, "y": 40.0, "registry": registry}]


def test_file_drop_poll_recognizes_resource_io_declared_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: a window declaring resource_io (no external_files) must
    still be a valid drop candidate for the native FileHandler poll."""

    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    record = cast(
        WebWindowRecord,
        SimpleNamespace(
            plugin_id="plugin",
            window_key="window",
            session_id="session",
            surface_id="surface",
            area_key=area_key,
            external_files=None,
            resource_io=web.resource_io(imports=web.resource_imports(sources=("drop",))),
            rect=_FakeRect(x=10.0, y=20.0, width=30.0, height=40.0),
        ),
    )
    registry = _FakeRegistry(records=(record,))
    session = _running_session()
    target = ExternalFileDropTarget(
        record=record,
        session=session,
        client_point=(15.0, 20.0),
    )
    calls: list[dict[str, object]] = []

    def fake_external_file_drop_target_at_area_point(
        *,
        area_key: WebHostAreaKey | None,
        x: float,
        y: float,
        registry: object | None = None,
    ) -> ExternalFileDropTarget | None:
        calls.append({"area_key": area_key, "x": x, "y": y, "registry": registry})
        return target

    monkeypatch.setattr(drop_module, "_current_area_point", _none_area_point)
    monkeypatch.setattr(host_drop_module, "current_context_area_key", _context_area_key_10_20)
    monkeypatch.setattr(
        host_drop_module,
        "get_web_host_pointer_state",
        lambda: SimpleNamespace(last_area_key=None, last_x=0.0, last_y=0.0, hover_window_key=None),
    )
    monkeypatch.setattr(host_drop_module, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(
        host_drop_module,
        "external_file_drop_target_at_area_point",
        fake_external_file_drop_target_at_area_point,
    )
    _bind_cached_target_resolution(
        monkeypatch,
        record=record,
        session=session,
        registry=registry,
    )

    # Reaching this call at all proves _record_accepts_drop_in_area treated
    # the resource_io-only record as a drop candidate -- before the fix it
    # only ever looked at record.external_files and this record would have
    # been silently excluded, leaving zero drop candidates.
    assert drop_module._poll_drop(object()) is True
    _assert_cached_target_matches(target)
    assert calls == [{"area_key": area_key, "x": 25.0, "y": 40.0, "registry": registry}]


def test_file_drop_poll_does_not_guess_between_multiple_drop_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    first = cast(
        WebWindowRecord,
        SimpleNamespace(
            plugin_id="plugin",
            window_key="first",
            session_id="first_session",
            area_key=area_key,
            external_files=_FakeExternalFiles(gestures=("drop",)),
            rect=_FakeRect(x=10.0, y=20.0, width=30.0, height=40.0),
        ),
    )
    second = cast(
        WebWindowRecord,
        SimpleNamespace(
            plugin_id="plugin",
            window_key="second",
            session_id="second_session",
            area_key=area_key,
            external_files=_FakeExternalFiles(gestures=("drop",)),
            rect=_FakeRect(x=50.0, y=60.0, width=30.0, height=40.0),
        ),
    )
    registry = _FakeRegistry(records=(first, second))
    calls: list[object] = []

    def fake_external_file_drop_target_at_area_point(**kwargs: object) -> ExternalFileDropTarget | None:
        calls.append(kwargs)
        return ExternalFileDropTarget(
            record=first,
            session=cast(WebSessionInfo, object()),
            client_point=(15.0, 20.0),
        )

    monkeypatch.setattr(drop_module, "_current_area_point", _none_area_point)
    monkeypatch.setattr(host_drop_module, "current_context_area_key", _context_area_key_10_20)
    monkeypatch.setattr(
        host_drop_module,
        "get_web_host_pointer_state",
        lambda: SimpleNamespace(last_area_key=None, last_x=0.0, last_y=0.0, hover_window_key=None),
    )
    monkeypatch.setattr(host_drop_module, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(
        host_drop_module,
        "external_file_drop_target_at_area_point",
        fake_external_file_drop_target_at_area_point,
    )

    assert drop_module._poll_drop(object()) is False
    assert host_drop_module._cached_drop_target() is None
    assert calls == []


def test_native_file_handler_suppression_patches_overlapping_handlers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class NativeImageHandler:
        bl_file_extensions = ".png;.jpg"
        bl_import_operator = "image.open_images"
        calls = 0

        @classmethod
        def poll_drop(cls, context: object) -> bool:
            cls.calls += 1
            return context == "native"

    class NativeBaseHandler:
        calls = 0

        @classmethod
        def poll_drop(cls, context: object) -> bool:
            cls.calls += 1
            return context == "native"

    class NativeInheritedHandler(NativeBaseHandler):
        bl_file_extensions = ".svg"
        bl_import_operator = "import_curve.svg"

    class NativeBlendHandler:
        bl_file_extensions = ".blend"
        bl_import_operator = "wm.open_mainfile"

        @classmethod
        def poll_drop(cls, context: object) -> bool:
            del cls, context
            return True

    class NexusExternalHandler:
        bl_file_extensions = ".png"
        bl_import_operator = drop_module._OPERATOR_IDNAME

        @classmethod
        def poll_drop(cls, context: object) -> bool:
            del cls, context
            return True

    namespace = SimpleNamespace(
        NativeImageHandler=NativeImageHandler,
        NativeInheritedHandler=NativeInheritedHandler,
        NativeBlendHandler=NativeBlendHandler,
        NexusExternalHandler=NexusExternalHandler,
    )
    monkeypatch.setattr(drop_module.environment, "load_bpy_module", lambda: SimpleNamespace(types=namespace))

    def fake_poll_drop(context: object) -> bool:
        return context == "web"

    monkeypatch.setattr(drop_module, "_poll_drop", fake_poll_drop)

    drop_module._install_native_file_handler_suppression()

    assert NativeImageHandler.poll_drop("web") is False
    assert NativeImageHandler.calls == 0
    assert NativeImageHandler.poll_drop("native") is True
    assert NativeImageHandler.calls == 1
    assert NativeInheritedHandler.poll_drop("web") is False
    assert NativeBaseHandler.calls == 0
    assert NativeBlendHandler.poll_drop("web") is True
    assert NexusExternalHandler.poll_drop("web") is True

    drop_module._restore_native_file_handler_suppression()

    assert NativeImageHandler.poll_drop("native") is True
    assert NativeImageHandler.calls == 2
    assert "poll_drop" not in vars(NativeInheritedHandler)
    assert NativeInheritedHandler.poll_drop("native") is True
    assert NativeInheritedHandler.calls == 1


def test_native_file_handler_suppression_keeps_recent_web_drop_from_falling_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class NativeImageHandler:
        bl_file_extensions = ".png;.jpg"
        bl_import_operator = "image.open_images"
        calls = 0

        @classmethod
        def poll_drop(cls, context: object) -> bool:
            cls.calls += 1
            return context == "native"

    namespace = SimpleNamespace(NativeImageHandler=NativeImageHandler)
    monkeypatch.setattr(drop_module.environment, "load_bpy_module", lambda: SimpleNamespace(types=namespace))
    monkeypatch.setattr(drop_module, "_poll_drop", _false_poll_drop)
    drop_module._last_web_drop_monotonic = time.monotonic()

    drop_module._install_native_file_handler_suppression()

    assert NativeImageHandler.poll_drop("native") is False
    assert NativeImageHandler.calls == 0


def test_native_file_handler_restore_retains_failed_patch_for_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class NativeImageHandler:
        bl_file_extensions = ".png"
        bl_import_operator = "image.open_images"

        @classmethod
        def poll_drop(cls, context: object) -> bool:
            del cls, context
            return True

    namespace = SimpleNamespace(NativeImageHandler=NativeImageHandler)
    monkeypatch.setattr(drop_module.environment, "load_bpy_module", lambda: SimpleNamespace(types=namespace))
    monkeypatch.setattr(drop_module, "_poll_drop", _false_poll_drop)
    drop_module._install_native_file_handler_suppression()
    original_set = drop_module._set_file_handler_poll_drop

    def fail_restore(_handler_class: type[object], _value: object) -> None:
        raise RuntimeError("native restore failed")

    monkeypatch.setattr(drop_module, "_set_file_handler_poll_drop", fail_restore)

    with pytest.raises(RuntimeError, match="native restore failed"):
        drop_module._restore_native_file_handler_suppression()

    assert NativeImageHandler in drop_module._native_file_handler_patches

    monkeypatch.setattr(drop_module, "_set_file_handler_poll_drop", original_set)
    drop_module._restore_native_file_handler_suppression()

    assert NativeImageHandler not in drop_module._native_file_handler_patches


def test_native_file_handler_install_repairs_externally_replaced_patch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class NativeImageHandler:
        bl_file_extensions = ".png"
        bl_import_operator = "image.open_images"

        @classmethod
        def poll_drop(cls, context: object) -> bool:
            del cls, context
            return True

    namespace = SimpleNamespace(NativeImageHandler=NativeImageHandler)
    monkeypatch.setattr(drop_module.environment, "load_bpy_module", lambda: SimpleNamespace(types=namespace))

    def poll_drop(context: object) -> bool:
        return context == "web"

    monkeypatch.setattr(drop_module, "_poll_drop", poll_drop)
    drop_module._install_native_file_handler_suppression()

    def replacement_poll_drop(cls: type[object], context: object) -> bool:
        del cls
        return context == "replacement"

    replacement = classmethod(replacement_poll_drop)
    type.__setattr__(NativeImageHandler, "poll_drop", replacement)

    drop_module._install_native_file_handler_suppression()

    assert NativeImageHandler.poll_drop("web") is False
    assert NativeImageHandler.poll_drop("replacement") is True
    drop_module._restore_native_file_handler_suppression()
    assert vars(NativeImageHandler)["poll_drop"] is replacement


def test_native_file_handler_install_preserves_primary_error_when_partial_rollback_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class NativeAHandler:
        bl_file_extensions = ".png"
        bl_import_operator = "image.open_images"

        @classmethod
        def poll_drop(cls, context: object) -> bool:
            del cls, context
            return True

    class NativeBHandler:
        bl_file_extensions = ".jpg"
        bl_import_operator = "image.open_images"

        @classmethod
        def poll_drop(cls, context: object) -> bool:
            del cls, context
            return True

    namespace = SimpleNamespace(NativeAHandler=NativeAHandler, NativeBHandler=NativeBHandler)
    monkeypatch.setattr(drop_module.environment, "load_bpy_module", lambda: SimpleNamespace(types=namespace))
    original_set = drop_module._set_file_handler_poll_drop

    def fail_second_install_and_rollback(handler_class: type[object], value: object) -> None:
        if handler_class is NativeBHandler:
            raise RuntimeError("second install failed")
        if handler_class is NativeAHandler and handler_class in drop_module._native_file_handler_patches:
            raise RuntimeError("partial rollback failed")
        original_set(handler_class, value)

    monkeypatch.setattr(
        drop_module,
        "_set_file_handler_poll_drop",
        fail_second_install_and_rollback,
    )

    with pytest.raises(RuntimeError, match="Failed to patch") as exc_info:
        drop_module._install_native_file_handler_suppression()

    assert exc_info.value.__notes__ == ["Partial native file handler rollback failed: partial rollback failed"]
    assert NativeAHandler in drop_module._native_file_handler_patches

    monkeypatch.setattr(drop_module, "_set_file_handler_poll_drop", original_set)
    drop_module._restore_native_file_handler_suppression()
