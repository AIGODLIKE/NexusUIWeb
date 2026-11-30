"""Only the current page wrapper reaches framework dispatch."""

from __future__ import annotations

import json
import time
from contextlib import closing

import pytest

from nexus_web.cef.page_data import page_transport_now
from nexus_web.runtime.helper.event_readback import HelperEventReadback
from nexus_web.runtime.helper.upstream import UPSTREAM_CHANNEL_WEBUI
from qa.tests.runtime.helper._helper_component_fixtures import _test_upstream_channel
from qa.tests.runtime.helper._upstream_test_writer import write_upstream_event


@pytest.mark.parametrize("kind", ["ordered", "latest"])
def test_page_delivery_preserves_opaque_operation_key(kind: str) -> None:
    with closing(_test_upstream_channel()) as channel:
        body = json.dumps(
            {
                "contextToken": "ctx",
                "key": "任意业务",
                "payload": "e30=",
                "deadline": int(page_transport_now() * 1000) + 5000,
            }
        ).encode()
        assert write_upstream_event(
            channel, logical_channel=UPSTREAM_CHANNEL_WEBUI, surface_id="page", kind=kind, payload=body
        )
        events = HelperEventReadback().read_webui_events(channel, "page")
        assert len(events) == 1
        assert (events[0].kind, events[0].context_token, events[0].coalesce_key, events[0].payload) == (
            kind,
            "ctx",
            "任意业务",
            "e30=",
        )


@pytest.mark.parametrize(
    ("kind", "fields"),
    [
        ("ordered", {"contextToken": "ctx", "payload": "e30="}),
        ("latest", {"contextToken": "ctx", "payload": "e30=", "key": ""}),
        ("latest", {"contextToken": "ctx", "payload": "e30=", "key": "😀" * 33}),
        ("latest", {"contextToken": "ctx", "payload": "e30=", "key": "a\0b"}),
        ("ordered", {"contextToken": "ctx", "payload": "e30=", "key": "k", "extra": 1}),
        ("ordered", {"contextToken": "\ud800", "payload": "e30=", "key": "k"}),
        ("latest", {"contextToken": "ctx", "payload": "e30=", "key": "\ud800"}),
        ("message", {"contextToken": "ctx", "payload": "e30=", "key": "k"}),
        ("interaction_transform_update", {"contextToken": "ctx", "payload": "e30=", "key": "k"}),
    ],
)
def test_page_delivery_rejects_old_or_invalid_wire(kind: str, fields: dict[str, str | int]) -> None:
    fields = {**fields, "deadline": int(page_transport_now() * 1000) + 5000}
    with closing(_test_upstream_channel()) as channel:
        assert write_upstream_event(
            channel,
            logical_channel=UPSTREAM_CHANNEL_WEBUI,
            surface_id="page",
            kind=kind,
            payload=json.dumps(fields).encode(),
        )
        assert HelperEventReadback().read_webui_events(channel, "page") == ()


@pytest.mark.parametrize("deadline", [None, True, 0, -1, 2**63, 1.5, "123"])
def test_page_delivery_rejects_invalid_or_missing_native_deadline(deadline: object) -> None:
    fields: dict[str, object] = {"contextToken": "ctx", "payload": "e30=", "key": "key"}
    if deadline is not None:
        fields["deadline"] = deadline
    with closing(_test_upstream_channel()) as channel:
        assert write_upstream_event(
            channel,
            logical_channel=UPSTREAM_CHANNEL_WEBUI,
            surface_id="page",
            kind="ordered",
            payload=json.dumps(fields).encode(),
        )
        assert HelperEventReadback().read_webui_events(channel, "page") == ()


@pytest.mark.parametrize("python_clock", [10.0, 90.0])
def test_macos_transport_deadlines_follow_native_clock_across_sleep(
    monkeypatch: pytest.MonkeyPatch, python_clock: float
) -> None:
    from nexus_web.cef import page_data
    from nexus_web.runtime.helper.upstream_pending import UpstreamPending, UpstreamReceipt
    from nexus_web.runtime.webui.helper_event import WebUIHelperEvent

    now = [100_000_000_000]
    monkeypatch.setattr(page_data.sys, "platform", "darwin")
    monkeypatch.setattr(time, "perf_counter", lambda: python_clock)

    def native_clock(clock_id: int) -> int:
        return now[0] if clock_id == 4 else 0

    monkeypatch.setattr(page_data, "_macos_transport_clock", lambda: native_clock)
    pending = UpstreamPending()
    event = WebUIHelperEvent(1, "ordered", "e30=", "page", 1, "context", "")
    pending.append(event, size=4, deadline_ms=105_000)
    now[0] = 105_000_000_000
    assert pending.take("page") == ()
    receipts: list[UpstreamReceipt] = []

    def accept(batch: tuple[UpstreamReceipt, ...]) -> bool:
        receipts.extend(batch)
        return True

    assert pending.flush(accept)
    assert UpstreamReceipt(1, 1) in receipts


def test_windows_transport_clock_keeps_existing_counter(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus_web.cef import page_data

    monkeypatch.setattr(page_data.sys, "platform", "win32")
    monkeypatch.setattr(time, "perf_counter", lambda: 123.5)
    assert page_data.page_transport_now() == 123.5


def test_macos_transport_clock_failure_does_not_change_timebase(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus_web.cef import page_data

    monkeypatch.setattr(page_data.sys, "platform", "darwin")

    def failed_clock(clock_id: int) -> int:
        return 0

    monkeypatch.setattr(page_data, "_macos_transport_clock", lambda: failed_clock)
    with pytest.raises(OSError, match="transport clock"):
        page_data.page_transport_now()
