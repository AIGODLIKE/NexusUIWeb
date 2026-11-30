from __future__ import annotations

from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web.cef.page_data import PageDataMessage
from nexus_web.runtime.helper.event_readback import HelperEventReadback
from nexus_web.runtime.helper.page_delivery import PageDataOutbox
from nexus_web.runtime.helper.upstream_pending import UpstreamReceipt
from nexus_web.runtime.input.ime.commands import WebIMEViewportRectSource
from qa.tests.runtime.helper._helper_component_fixtures import (
    _test_upstream_channel,
    _write_bridge_event,
    _write_webui_event,
)
from qa.tests.runtime.helper.test_page_data_outbox import _admit, _progress, _target


def test_event_readback_routes_pending_events_and_can_forget_surface(tmp_path: Path) -> None:
    readback = HelperEventReadback()
    with closing(_test_upstream_channel()) as channel:
        _write_webui_event(channel, "surface.one", "ordered", "first")
        _write_webui_event(channel, "surface.two", "ordered", "second")

        first_surface_events = readback.read_webui_events(channel, "surface.one")
        readback.forget_surface("surface.two")
        forgotten_events = readback.read_webui_events(channel, "surface.two")

    assert [(event.sequence, event.surface_id, event.payload) for event in first_surface_events] == [
        (1, "surface.one", "first")
    ]
    assert forgotten_events == ()


def test_retired_delivery_progress_is_consumed_when_only_another_surface_is_read() -> None:
    box = PageDataOutbox(clock=lambda: 0)
    with closing(_test_upstream_channel()) as channel:
        target = replace(_target(), helper_epoch=channel.epoch)
        _admit(box, "retired", target)
        assert box.enqueue("retired", target, 1, (PageDataMessage("host", "e30="),)) == "accepted"
        box.pump(lambda surface, to, creation, messages, end, deadline: "accepted")
        box.forget("retired")
        readback = HelperEventReadback(known_surface=lambda surface: surface == "b", delivery_progress=box.progress)
        _write_webui_event(channel, "retired", "page_data_progress", _progress(target, 1, status=2).decode())
        assert readback.read_webui_events(channel, "b") == ()
        assert target.context_token not in box._pages


def test_corrupt_old_progress_does_not_discard_same_surface_current_pending() -> None:
    readback = HelperEventReadback(delivery_progress=lambda surface, payload, epoch: False)
    with closing(_test_upstream_channel()) as channel:
        _write_webui_event(channel, "a", "ordered", "current")
        _write_webui_event(channel, "a", "page_data_progress", "corrupt")
        assert readback.read_webui_events(channel, "b") == ()
        assert [event.payload for event in readback.read_webui_events(channel, "a")] == ["current"]


def test_reopened_surface_excludes_old_ring_events_and_side_channel_cache() -> None:
    readback = HelperEventReadback()
    with closing(_test_upstream_channel()) as channel:
        _write_webui_event(channel, "reused", "frame_ready", "41")
        _write_bridge_event(channel, "reused", "ime_rect,1,2,3,4")
        _write_webui_event(channel, "reused", "ordered", "old")
        assert readback.activate_surface("reused", channel)
        _write_webui_event(channel, "reused", "ordered", "new")
        _write_webui_event(channel, "reused", "frame_ready", "42")
        assert [event.payload for event in readback.read_webui_events(channel, "reused")] == ["new"]
        frame = readback.take_frame_ready(channel, "reused")
        assert frame is not None and frame.frame_sequence == 42
        assert readback.read_ime_viewport_rect(channel, "reused") is None


@pytest.mark.parametrize("kind", ["context_created", "context_released", "popup_rect", "resource_reject", "text_focus"])
def test_corrupt_reliable_native_envelope_produces_failure_receipt(kind: str) -> None:
    receipts: list[UpstreamReceipt] = []

    def submit(batch: tuple[UpstreamReceipt, ...]) -> bool:
        receipts.extend(batch)
        return True

    readback = HelperEventReadback(submit=submit)
    with closing(_test_upstream_channel()) as channel:
        _write_webui_event(channel, "surface", kind, "not-base64!")
        assert readback.read_webui_events(channel, "surface") == ()
    assert receipts == [UpstreamReceipt(1, 3)]


@pytest.mark.parametrize("payload", ["0", "1,10,20,180,90", "1,-10,-20,180,90"])
def test_native_popup_rect_preserves_its_coordinate_wire_format(payload: str) -> None:
    receipts: list[UpstreamReceipt] = []

    def submit(batch: tuple[UpstreamReceipt, ...]) -> bool:
        receipts.extend(batch)
        return True

    readback = HelperEventReadback(submit=submit)
    with closing(_test_upstream_channel()) as channel:
        _write_webui_event(channel, "surface", "popup_rect", payload)
        _write_webui_event(channel, "surface", "ordered", "next-request")
        events = readback.read_webui_events(channel, "surface")
    assert [(event.kind, event.payload) for event in events] == [("popup_rect", payload), ("ordered", "next-request")]
    assert receipts == [UpstreamReceipt(1, 2), UpstreamReceipt(2, 0)]


def test_event_readback_reset_clears_cursor_and_pending_events(tmp_path: Path) -> None:
    readback = HelperEventReadback()
    with closing(_test_upstream_channel()) as channel:
        _write_webui_event(channel, "surface.one", "ordered", "first")
        _write_webui_event(channel, "surface.two", "ordered", "second")

        assert [event.sequence for event in readback.read_webui_events(channel, "surface.one")] == [1]
        readback.reset()

        assert readback.read_webui_events(channel, "surface.two") == ()


def test_event_readback_drains_incremental_upstream_events(tmp_path: Path) -> None:
    readback = HelperEventReadback()
    with closing(_test_upstream_channel()) as channel:
        _write_webui_event(channel, "surface.main", "ordered", "first-long-payload")
        _write_webui_event(channel, "surface.main", "ordered", "second-long-payload")

        assert [event.payload for event in readback.read_webui_events(channel, "surface.main")] == [
            "first-long-payload",
            "second-long-payload",
        ]
        _write_webui_event(channel, "surface.main", "ordered", "third")

        assert [event.payload for event in readback.read_webui_events(channel, "surface.main")] == ["third"]


def test_event_readback_keeps_frame_ready_private_and_latest_only() -> None:
    readback = HelperEventReadback()
    with closing(_test_upstream_channel()) as channel:
        _write_webui_event(channel, "surface.main", "ordered", "page-event")
        _write_webui_event(channel, "surface.main", "frame_ready", "41")
        _write_webui_event(channel, "surface.main", "frame_ready", "42")

        events = readback.read_webui_events(channel, "surface.main")
        ready = readback.take_frame_ready(channel, "surface.main")

        assert [event.payload for event in events] == ["page-event"]
        assert ready is not None
        assert ready.frame_sequence == 42
        assert ready.helper_epoch == channel.epoch
        assert readback.take_frame_ready(channel, "surface.main") is None


def test_event_readback_rejects_invalid_frame_ready_payload() -> None:
    readback = HelperEventReadback()
    with closing(_test_upstream_channel()) as channel:
        _write_webui_event(channel, "surface.main", "frame_ready", "-1")
        _write_webui_event(channel, "surface.main", "frame_ready", "4294967296")
        _write_webui_event(channel, "surface.main", "frame_ready", "not-a-sequence")

        assert readback.take_frame_ready(channel, "surface.main") is None


def test_event_readback_reads_surface_scoped_ime_viewport_rect(tmp_path: Path) -> None:
    with closing(_test_upstream_channel()) as channel:
        _write_bridge_event(channel, "surface.other", "ime_rect,1,2,3,4")
        _write_bridge_event(channel, "surface.main", "ime_rect,10,20,30,40")

        rect = HelperEventReadback().read_ime_viewport_rect(channel, "surface.main")

    assert rect is not None
    assert rect.sequence == 2
    assert rect.surface_id == "surface.main"
    assert rect.source is WebIMEViewportRectSource.LEGACY
    assert (rect.x, rect.y, rect.width, rect.height) == (10.0, 20.0, 30.0, 40.0)


def test_event_readback_filters_ime_viewport_rect_by_source(tmp_path: Path) -> None:
    readback = HelperEventReadback()
    with closing(_test_upstream_channel()) as channel:
        _write_bridge_event(channel, "surface.main", "ime_composition_rect,10,20,1,12")
        _write_bridge_event(channel, "surface.main", "ime_probe_rect,90,30,2,22")

        latest = readback.read_ime_viewport_rect(channel, "surface.main")
        composition = readback.read_ime_viewport_rect(
            channel,
            "surface.main",
            source_preference=(WebIMEViewportRectSource.COMPOSITION,),
        )
        probe = readback.read_ime_viewport_rect(
            channel,
            "surface.main",
            source_preference=(WebIMEViewportRectSource.PROBE,),
        )

    assert latest is not None
    assert latest.source is WebIMEViewportRectSource.PROBE
    assert latest.x == 90.0
    assert composition is not None
    assert composition.source is WebIMEViewportRectSource.COMPOSITION
    assert composition.x == 10.0
    assert probe is not None
    assert probe.source is WebIMEViewportRectSource.PROBE


def test_event_readback_honors_ordered_ime_viewport_rect_source_preference(tmp_path: Path) -> None:
    with closing(_test_upstream_channel()) as channel:
        _write_bridge_event(channel, "surface.main", "ime_composition_rect,10,20,1,12")
        _write_bridge_event(channel, "surface.main", "ime_rect,90,30,2,22")

        rect = HelperEventReadback().read_ime_viewport_rect(
            channel,
            "surface.main",
            source_preference=(WebIMEViewportRectSource.COMPOSITION, WebIMEViewportRectSource.LEGACY),
        )

    assert rect is not None
    assert rect.source is WebIMEViewportRectSource.COMPOSITION
    assert rect.sequence == 1
    assert rect.x == 10.0


def test_event_readback_reads_legacy_ime_viewport_payload(tmp_path: Path) -> None:
    with closing(_test_upstream_channel()) as channel:
        _write_bridge_event(channel, "surface.main", "ime_rect,10,20,30,40")

        rect = HelperEventReadback().read_ime_viewport_rect(channel, "surface.main")

    assert rect is not None
    assert rect.sequence == 1
    assert rect.surface_id == "surface.main"
