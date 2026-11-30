from __future__ import annotations

import shutil
from pathlib import Path
from typing import cast

import pytest

from nexus_web import web
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.window import WebResourceImportSource
from nexus_web.host import clear_web_window_records, get_web_window_registry, plan_web_window_session
from nexus_web.host.input import external_files as external_files_module
from nexus_web.host.input.external_files import (
    ExternalFileSource,
    dispatch_external_file_import,
    flush_buffered_external_file_imports,
)
from nexus_web.host.resource_io import import_ as resource_import_module
from nexus_web.host.resource_io import publish as resource_publish_module
from nexus_web.host.resource_io.buffer import IMPORT_BUFFER_MAX_BATCHES, ImportBufferRegistry
from nexus_web.host.resource_io.operations import ResourceOperationBinding
from nexus_web.runtime.webui.event_dispatch import (
    WEBUI_EXTERNAL_FILES_IMPORT_EVENT,
    clear_session_events,
    flush_event_messages,
    handle_event_request,
)
from nexus_web.runtime.webui.protocol import WebUIEventRequest
from nexus_web.runtime.webui.protocol_base import JSONValue
from nexus_web.runtime.webui.resource.import_lease import ImportLeaseRegistry
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger
from qa.tests._image_fixtures import _png_bytes


def test_dispatch_external_file_import_publishes_images_svg_and_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _registered_session(tmp_path, max_files=8)
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    monkeypatch.setattr(resource_publish_module, "get_web_resource_ledger", lambda: ledger)
    _, lease_registry = _patch_import_side_effects(monkeypatch, ledger=ledger)
    pump_calls: list[tuple[str, ...] | None] = []

    def fake_pump_web_host_events(*, session_ids: tuple[str, ...] | None = None) -> None:
        pump_calls.append(session_ids)

    monkeypatch.setattr(external_files_module, "pump_web_host_events", fake_pump_web_host_events)
    _subscribe_external_files(session)
    png = tmp_path / "image.png"
    svg = tmp_path / "vector.svg"
    text = tmp_path / "note.txt"
    png.write_bytes(_png_bytes(width=2, height=3))
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"></svg>', encoding="utf-8")
    text.write_text("hello", encoding="utf-8")

    try:
        record = get_web_window_registry().get(plugin_id=session.plugin_id, window_key=cast(str, session.window_key))
        assert record is not None
        result = dispatch_external_file_import(
            record=record,
            session=session,
            paths=(png, svg, text),
            source="drop",
            client_point=(12.0, 34.0),
        )
        messages = flush_event_messages(session=session)
    finally:
        clear_session_events(session=session)
        clear_web_window_records()

    assert result.targeted is True
    assert result.accepted_files == 3
    assert result.rejected_files == 0
    assert result.delivered == 1
    assert pump_calls == [(session.session_id,)]
    assert len(messages) == 1
    envelope = cast(dict[str, JSONValue], messages[0].payload)
    payload = cast(dict[str, JSONValue], envelope["payload"])
    files = cast(list[JSONValue], payload["files"])
    assert payload["source"] == "drop"
    assert payload["clientPoint"] == {"x": 12.0, "y": 34.0}
    assert [cast(dict[str, JSONValue], item)["mime"] for item in files] == [
        "image/png",
        "image/svg+xml",
        "text/plain",
    ]
    png_item = cast(dict[str, JSONValue], files[0])
    svg_item = cast(dict[str, JSONValue], files[1])
    assert png_item["width"] == 2
    assert png_item["height"] == 3
    assert svg_item["width"] is None
    assert svg_item["height"] is None
    # Every published item must be leased so a functional receipt, session
    # cleanup, or lease expiry can revoke it consistently.
    png_item_id = png_item["itemId"]
    assert isinstance(png_item_id, str)
    assert lease_registry.describe(item_id=png_item_id) is not None


@pytest.mark.parametrize("source", ["drop", "paste"])
def test_external_file_import_copy_failure_and_full_buffer_release_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: ExternalFileSource
) -> None:
    session = _registered_session(tmp_path, max_files=8, resource_io_sources=("drop", "paste_files"))
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    monkeypatch.setattr(resource_publish_module, "get_web_resource_ledger", lambda: ledger)
    buffer_registry, _ = _patch_import_side_effects(monkeypatch, ledger=ledger)
    binding = ResourceOperationBinding.from_session(session)
    for _index in range(IMPORT_BUFFER_MAX_BATCHES):
        assert buffer_registry.buffer_import(binding=binding, payload={}).buffered
    readable = tmp_path / "readable.txt"
    unreadable = tmp_path / "unreadable.txt"
    for path in (readable, unreadable):
        path.write_text(path.name, encoding="utf-8")
    copyfile = shutil.copyfile

    def copy_or_fail(source: Path, destination: Path) -> Path:
        if source == unreadable:
            raise PermissionError(f"could not copy {source}")
        return copyfile(source, destination)

    monkeypatch.setattr(shutil, "copyfile", copy_or_fail)
    try:
        record = get_web_window_registry().get(plugin_id=session.plugin_id, window_key=cast(str, session.window_key))
        assert record is not None
        result = dispatch_external_file_import(
            record=record, session=session, paths=(readable, unreadable), source=source, client_point=None
        )
    finally:
        clear_web_window_records()

    assert result.targeted and result.delivered == 0
    assert result.accepted_files == 1 and result.rejected_files == 1
    assert not list(ledger.data_dir.iterdir())
    assert not list(ledger.manifest_dir.iterdir())
    assert all(path.read_text(encoding="utf-8") == path.name for path in (readable, unreadable))


def test_dispatch_external_file_import_without_subscription_buffers_instead_of_dropping(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: an import with no subscriber yet must be buffered, not lost.

    Before the fix, dispatch_external_file_import returned early -- before
    ever publishing -- whenever nobody was subscribed, so a page that
    subscribed moments after the drop would never see it (see buffer.py's
    own module docstring, which documents exactly this problem).
    """

    session = _registered_session(tmp_path, max_files=8)
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    monkeypatch.setattr(resource_publish_module, "get_web_resource_ledger", lambda: ledger)
    buffer_registry, _ = _patch_import_side_effects(monkeypatch, ledger=ledger)
    pump_calls: list[tuple[str, ...] | None] = []

    def fake_pump_web_host_events(*, session_ids: tuple[str, ...] | None = None) -> None:
        pump_calls.append(session_ids)

    monkeypatch.setattr(external_files_module, "pump_web_host_events", fake_pump_web_host_events)
    png = tmp_path / "image.png"
    png.write_bytes(_png_bytes(width=2, height=3))

    try:
        record = get_web_window_registry().get(plugin_id=session.plugin_id, window_key=cast(str, session.window_key))
        assert record is not None
        result = dispatch_external_file_import(
            record=record,
            session=session,
            paths=(png,),
            source="drop",
            client_point=(12.0, 34.0),
        )
        messages = flush_event_messages(session=session)
    finally:
        clear_session_events(session=session)
        clear_web_window_records()

    assert result.targeted is True
    assert result.delivered == 0
    assert result.accepted_files == 1
    assert result.rejected_files == 0
    assert result.document_subscription_count == 0
    assert messages == (), "nobody is subscribed yet, so nothing should be pushed as a host message"
    assert pump_calls == []
    # The file is still published, not lost: a manifest now exists and the
    # prepared payload sits in the pre-subscription buffer, ready to flush.
    assert tuple(ledger.manifest_dir.glob("*.json")) != ()
    binding = ResourceOperationBinding.from_session(session)
    buffered = buffer_registry.flush_imports(binding=binding)
    assert len(buffered) == 1
    envelope = cast(dict[str, JSONValue], buffered[0])
    assert envelope["source"] == "drop"
    files = cast(list[JSONValue], envelope["files"])
    assert len(files) == 1


def test_dispatch_external_file_import_flushes_buffer_once_subscribed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A drop with only an unrelated subscriber must reach the later import subscriber."""

    session = _registered_session(tmp_path, max_files=8)
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    monkeypatch.setattr(resource_publish_module, "get_web_resource_ledger", lambda: ledger)
    monkeypatch.setattr(external_files_module, "pump_web_host_events", _noop_pump_web_host_events)
    _patch_import_side_effects(monkeypatch, ledger=ledger)
    png = tmp_path / "image.png"
    png.write_bytes(_png_bytes(width=2, height=3))

    try:
        document_id = session.document_id
        assert document_id is not None
        response = handle_event_request(
            session=session,
            request=WebUIEventRequest(
                request_id="request-unrelated-subscribe",
                session_id=session.session_id,
                document_id=document_id,
                method="event.subscribe",
                name="plugin.unrelated",
                subscription_id=None,
            ),
        )
        assert response.error is None
        record = get_web_window_registry().get(plugin_id=session.plugin_id, window_key=cast(str, session.window_key))
        assert record is not None
        buffered_result = dispatch_external_file_import(
            record=record,
            session=session,
            paths=(png,),
            source="drop",
            client_point=None,
        )
        assert buffered_result.delivered == 0
        assert buffered_result.document_subscription_count == 1
        assert flush_event_messages(session=session) == ()
        _subscribe_external_files(session)
        delivered = flush_buffered_external_file_imports(session=session)
        messages = flush_event_messages(session=session)
        # A second flush (e.g. a ref-count bump from a second subscribe call)
        # must be a cheap no-op rather than re-delivering the same import.
        _subscribe_external_files(session)
        redelivered = flush_buffered_external_file_imports(session=session)
    finally:
        clear_session_events(session=session)
        clear_web_window_records()

    assert delivered == 1
    assert redelivered == 0
    assert len(messages) == 1
    envelope = cast(dict[str, JSONValue], messages[0].payload)
    assert envelope["name"] == WEBUI_EXTERNAL_FILES_IMPORT_EVENT
    payload = cast(dict[str, JSONValue], envelope["payload"])
    assert payload["source"] == "drop"
    files = cast(list[JSONValue], payload["files"])
    assert len(files) == 1


def test_dispatch_external_file_import_accepts_resource_io_declared_window(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: a window declaring resource_io (not external_files) must
    also receive drop/paste imports, and the wire "source" must switch to
    resource_io's own vocabulary ("paste" -> "paste_files")."""

    session = _registered_session(tmp_path, max_files=8, resource_io_sources=("drop", "paste_files"))
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    monkeypatch.setattr(resource_publish_module, "get_web_resource_ledger", lambda: ledger)
    monkeypatch.setattr(external_files_module, "pump_web_host_events", _noop_pump_web_host_events)
    _patch_import_side_effects(monkeypatch, ledger=ledger)
    _subscribe_external_files(session)
    png = tmp_path / "image.png"
    png.write_bytes(_png_bytes(width=2, height=3))

    try:
        record = get_web_window_registry().get(plugin_id=session.plugin_id, window_key=cast(str, session.window_key))
        assert record is not None
        assert record.external_files is None
        assert record.resource_io is not None
        drop_result = dispatch_external_file_import(
            record=record, session=session, paths=(png,), source="drop", client_point=None
        )
        drop_messages = flush_event_messages(session=session)
        paste_result = dispatch_external_file_import(
            record=record, session=session, paths=(png,), source="paste", client_point=None
        )
        paste_messages = flush_event_messages(session=session)
    finally:
        clear_session_events(session=session)
        clear_web_window_records()

    assert drop_result.targeted is True
    assert drop_result.accepted_files == 1
    drop_payload = cast(dict[str, JSONValue], cast(dict[str, JSONValue], drop_messages[0].payload)["payload"])
    assert drop_payload["source"] == "drop"

    assert paste_result.targeted is True
    assert paste_result.accepted_files == 1
    paste_payload = cast(dict[str, JSONValue], cast(dict[str, JSONValue], paste_messages[0].payload)["payload"])
    assert paste_payload["source"] == "paste_files"


def test_dispatch_external_file_import_allows_drop_even_when_declared_sources_omit_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Zero-declaration: a declared imports block customizes accept/limits but no
    longer gates by source list, so a drop is accepted even when ``sources``
    lists only pick_files."""

    session = _registered_session(tmp_path, max_files=8, resource_io_sources=("pick_files",))
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    monkeypatch.setattr(resource_publish_module, "get_web_resource_ledger", lambda: ledger)
    monkeypatch.setattr(external_files_module, "pump_web_host_events", _noop_pump_web_host_events)
    _patch_import_side_effects(monkeypatch, ledger=ledger)
    _subscribe_external_files(session)
    png = tmp_path / "image.png"
    png.write_bytes(_png_bytes(width=2, height=3))

    try:
        record = get_web_window_registry().get(plugin_id=session.plugin_id, window_key=cast(str, session.window_key))
        assert record is not None
        result = dispatch_external_file_import(
            record=record, session=session, paths=(png,), source="drop", client_point=None
        )
    finally:
        clear_session_events(session=session)
        clear_web_window_records()

    assert result.targeted is True
    assert result.accepted_files == 1


def test_dispatch_external_file_import_rejects_whole_batch_over_file_count(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _registered_session(tmp_path, max_files=1)
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    monkeypatch.setattr(resource_publish_module, "get_web_resource_ledger", lambda: ledger)
    _patch_import_side_effects(monkeypatch, ledger=ledger)
    _subscribe_external_files(session)
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("first", encoding="utf-8")
    second.write_text("second", encoding="utf-8")

    try:
        record = get_web_window_registry().get(plugin_id=session.plugin_id, window_key=cast(str, session.window_key))
        assert record is not None
        result = dispatch_external_file_import(
            record=record,
            session=session,
            paths=(first, second),
            source="drop",
            client_point=None,
        )
        messages = flush_event_messages(session=session)
    finally:
        clear_session_events(session=session)
        clear_web_window_records()

    assert result.accepted_files == 0
    assert result.rejected_files == 2
    payload = cast(dict[str, JSONValue], messages[0].payload)["payload"]
    rejected = cast(list[JSONValue], cast(dict[str, JSONValue], payload)["rejected"])
    assert {str(cast(dict[str, JSONValue], item)["code"]) for item in rejected} == {"too_many_files"}
    assert tuple(ledger.manifest_dir.glob("*.json")) == ()


def test_dispatch_clipboard_bitmap_paste_publishes_as_paste_image(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pasted clipboard bitmap (PNG bytes, no filesystem path) publishes as a paste_image import."""

    session = _registered_session(tmp_path, max_files=8, resource_io_sources=("paste_image",))
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    monkeypatch.setattr(resource_publish_module, "get_web_resource_ledger", lambda: ledger)
    monkeypatch.setattr(external_files_module, "pump_web_host_events", _noop_pump_web_host_events)
    _patch_import_side_effects(monkeypatch, ledger=ledger)
    _subscribe_external_files(session)
    png_bytes = _png_bytes(width=2, height=3)

    try:
        record = get_web_window_registry().get(plugin_id=session.plugin_id, window_key=cast(str, session.window_key))
        assert record is not None
        result = external_files_module.dispatch_clipboard_bitmap_paste(
            record=record, session=session, png_bytes=png_bytes
        )
        messages = flush_event_messages(session=session)
    finally:
        clear_session_events(session=session)
        clear_web_window_records()

    assert result.targeted is True
    assert result.accepted_files == 1
    payload = cast(dict[str, JSONValue], cast(dict[str, JSONValue], messages[0].payload)["payload"])
    assert payload["source"] == "paste_image"
    files = cast(list[JSONValue], payload["files"])
    assert len(files) == 1


def test_dispatch_clipboard_bitmap_paste_ignored_without_paste_image_declaration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Opt-in: without a declared paste_image source the bitmap paste is a no-op, so Ctrl+V stays with the page."""

    session = _registered_session(tmp_path, max_files=8, resource_io_sources=("drop", "paste_files"))
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    monkeypatch.setattr(resource_publish_module, "get_web_resource_ledger", lambda: ledger)
    _patch_import_side_effects(monkeypatch, ledger=ledger)
    png_bytes = _png_bytes(width=2, height=3)

    try:
        record = get_web_window_registry().get(plugin_id=session.plugin_id, window_key=cast(str, session.window_key))
        assert record is not None
        result = external_files_module.dispatch_clipboard_bitmap_paste(
            record=record, session=session, png_bytes=png_bytes
        )
    finally:
        clear_web_window_records()

    assert result.targeted is False
    assert tuple(ledger.manifest_dir.glob("*.json")) == ()


def _noop_pump_web_host_events(*, session_ids: tuple[str, ...] | None = None) -> None:
    del session_ids


def _patch_import_side_effects(
    monkeypatch: pytest.MonkeyPatch, *, ledger: WebResourceLedger
) -> tuple[ImportBufferRegistry, ImportLeaseRegistry]:
    """Isolate the process-shared buffer/lease registries prepare_import_items touches.

    Mirrors test_resource_io_wire.py's ``_patch_wire_registries``: without
    this, every accepted publish would register against the real, process-
    shared registries and leak state across tests.
    """

    buffer_registry = ImportBufferRegistry()
    lease_registry = ImportLeaseRegistry(ledger=ledger)
    monkeypatch.setattr(external_files_module, "get_import_buffer_registry", lambda: buffer_registry)
    monkeypatch.setattr(resource_import_module, "get_import_lease_registry", lambda: lease_registry)
    return buffer_registry, lease_registry


def _registered_session(
    tmp_path: Path, *, max_files: int, resource_io_sources: tuple[WebResourceImportSource, ...] | None = None
) -> WebSessionInfo:
    clear_web_window_records()
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    accept = ("image/png", "image/svg+xml", "text/plain")
    if resource_io_sources is None:
        spec = web.window(
            web.local_app("index.html"),
            size=web.window_size((100, 80)),
            external_files=web.external_files(
                accept=accept,
                max_files=max_files,
                max_file_bytes=1024 * 1024,
                max_batch_bytes=2 * 1024 * 1024,
            ),
        )
    else:
        spec = web.window(
            web.local_app("index.html"),
            size=web.window_size((100, 80)),
            resource_io=web.resource_io(
                imports=web.resource_imports(
                    accept=accept,
                    sources=resource_io_sources,
                    max_files=max_files,
                    max_file_bytes=1024 * 1024,
                    max_batch_bytes=2 * 1024 * 1024,
                )
            ),
        )
    plan = plan_web_window_session(
        plugin_id="plugin.external_files_import",
        client_key="client.external_files_import",
        window_key="main",
        spec=spec,
        default_root=tmp_path,
    )
    registry = get_web_window_registry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id=plan.record.plugin_id,
        window_key=plan.record.window_key,
        session_id="session-external-files",
        surface_id="surface-external-files",
    )
    request = plan.session_request
    return WebSessionInfo(
        session_id="session-external-files",
        plugin_id=request.plugin_id,
        client_key=request.client_key,
        helper_key="shared-helper",
        browser_state_key=request.browser_state_key or "plugin/external-files",
        surface_id="surface-external-files",
        source=request.source,
        status=WebSessionStatus.RUNNING,
        slot=WebSlotInfo(slot_id=1, status=WebSlotStatus.RUNNING, message="running"),
        rect=request.rect,
        css_viewport_size=request.css_viewport_size,
        pixel_size=request.pixel_size,
        scale_factor=request.scale_factor,
        browser_id=1,
        document_id="document-external-files",
        current_url=request.source.value,
        title="External Files",
        can_go_back=False,
        can_go_forward=False,
        loading=False,
        hidden=False,
        debug_name=request.debug_name,
        created_at_monotonic=1.0,
        updated_at_monotonic=1.0,
        error_code=None,
        message="running",
        window_key=request.window_key,
        interaction=request.interaction,
    )


def _subscribe_external_files(session: WebSessionInfo) -> None:
    document_id = session.document_id
    assert isinstance(document_id, str)
    response = handle_event_request(
        session=session,
        request=WebUIEventRequest(
            request_id=f"request-external-files-subscribe-{session.session_id}",
            session_id=session.session_id,
            document_id=document_id,
            method="event.subscribe",
            name=WEBUI_EXTERNAL_FILES_IMPORT_EVENT,
            subscription_id=None,
        ),
    )
    assert response.error is None
