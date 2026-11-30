"""Downlink credits end at dispatch, with bounded ownership at every handoff."""

from __future__ import annotations

import base64
import json
from dataclasses import replace

import pytest

from nexus_web.cef.page_data import PageDataMessage, PageDataTarget, PageDataWrite
from nexus_web.runtime.helper.page_delivery import PageDataOutbox
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent


def _target(name: str = "a") -> PageDataTarget:
    return PageDataTarget("doc-" + name, "ctx-" + name, 123, 1)


def _admit(box: PageDataOutbox, surface: str, target: PageDataTarget, creation: int = 1) -> None:
    payload = base64.b64encode(
        json.dumps(
            {
                "trusted": True,
                "documentId": target.document_id,
                "contextToken": target.context_token,
                "pageGeneration": target.page_generation,
            }
        ).encode()
    ).decode()
    assert box.admit_context(WebUIHelperEvent(1, "context_created", payload, surface, target.helper_epoch), creation)


@pytest.mark.parametrize("old_inflight", [False, True])
def test_late_old_send_cannot_retire_new_context_or_reacquire_admission(old_inflight: bool) -> None:
    box = PageDataOutbox(clock=lambda: 0)
    old, new = _target(), replace(_target(), document_id="new-doc", context_token="new-ctx", page_generation=2)
    message = (PageDataMessage("host", "e30="),)
    _admit(box, "a", old)
    if old_inflight:
        assert box.enqueue("a", old, 1, message) == "accepted"
        box.pump(lambda surface, to, creation, messages, end, deadline: "accepted")
    _admit(box, "a", new)
    charge = box._charged()
    assert box.enqueue("a", old, 1, message) == "stale"
    assert box._charged() == charge
    assert box.enqueue("a", new, 2, message) == "stale"
    assert box.enqueue("a", new, 1, message) == "accepted"
    sent: list[PageDataTarget] = []

    def send(
        surface: str, to: PageDataTarget, creation: int, messages: tuple[PageDataMessage, ...], end: int, deadline: int
    ) -> PageDataWrite:
        sent.append(to)
        return "accepted"

    box.pump(send)
    assert sent == [new]
    box.forget("a")
    assert box.enqueue("a", new, 1, message) == "stale"
    assert box.enqueue("a", replace(new, context_token="unknown"), 1, message) == "stale"


def test_retirement_receipt_stops_admission_before_business_observes_refresh() -> None:
    box = PageDataOutbox(clock=lambda: 0)
    target = _target()
    _admit(box, "a", target)
    message = (PageDataMessage("response", "e30="),)
    assert box.enqueue("a", target, 1, message) == "accepted"
    box.pump(lambda surface, to, creation, messages, end, deadline: "accepted")
    assert box.progress("a", _progress(target, 1, dispatched=0, status=2), 123)
    assert box.enqueue("a", target, 1, message) == "stale"
    assert box._charged() == 0 and not box._pages[target.context_token].pending


def _progress(target: PageDataTarget, end: int, *, dispatched: int | None = None, status: int = 0) -> bytes:
    return json.dumps(
        {
            "context": target.context_token,
            "creation": 1,
            "generation": target.page_generation,
            "epoch": target.helper_epoch,
            "end": end,
            "dispatched": end if dispatched is None else dispatched,
            "status": status,
        }
    ).encode()


def test_pending_creation_owns_basics_once_and_rolls_back_without_refunding_flights() -> None:
    box = PageDataOutbox(clock=lambda: 0)
    for index in range(12):
        assert box.reserve(str(index))
    assert box._charged() == 24
    assert not box.reserve("extra")
    target = _target("0")
    _admit(box, "0", target)
    assert box.enqueue("0", target, 1, (PageDataMessage("host", "e30="),)) == "accepted"
    assert box._charged() == 24

    def send(
        surface: str, to: PageDataTarget, creation: int, messages: tuple[PageDataMessage, ...], end: int, deadline: int
    ) -> PageDataWrite:
        return "accepted"

    box.pump(send)
    box.forget("0")
    assert box._charged() == 23
    assert box.reserve("new") and box._charged() == 25
    assert box.progress("0", _progress(target, 1, dispatched=0, status=2), 123)
    assert box._charged() == 24
    box.forget("new")
    assert box.reserve("recovered")
    box.reset()
    assert box._charged() == 0 and not box._pages and not box._reserved


def test_downlink_batch_fits_page_writer_basic_with_command_header() -> None:
    box = PageDataOutbox(clock=lambda: 0)
    _admit(box, "a", _target())
    assert box.enqueue("a", _target(), 1, (PageDataMessage("response", "A" * 32768),) * 2) == "accepted"
    sizes: list[int] = []

    def send(
        surface: str, to: PageDataTarget, creation: int, messages: tuple[PageDataMessage, ...], end: int, deadline: int
    ) -> PageDataWrite:
        sizes.append(sum(len(message.payload) for message in messages))
        return "accepted"

    box.pump(send)
    assert sizes == [32768, 32768]


def test_dispatch_receipt_releases_only_a_known_current_prefix() -> None:
    box = PageDataOutbox(clock=lambda: 0)
    target = _target()
    _admit(box, "a", target)
    for _ in range(3):
        assert box.enqueue("a", target, 1, (PageDataMessage("host", "e30="),) * 16) == "accepted"
    sent: list[int] = []

    def send(
        surface: str, to: PageDataTarget, creation: int, messages: tuple[PageDataMessage, ...], end: int, deadline: int
    ) -> PageDataWrite:
        assert (surface, to, creation, len(messages), deadline) == ("a", target, 1, 16, 5000)
        sent.append(end)
        return "accepted"

    box.pump(send)
    assert sent == [16, 32, 48]
    assert box.status("a", target, 48) == "pending"
    assert box.progress("a", _progress(target, 999), 123)
    assert box.status("a", target, 48) == "pending"
    assert box.progress("a", _progress(target, 16), 122)
    assert box.status("a", target, 16) == "pending"
    assert box.progress("a", _progress(target, 32), 123)
    assert box.status("a", target, 32) == "dispatched"
    assert box.status("a", target, 48) == "pending"
    assert box.progress("a", _progress(target, 16), 123)
    assert box.progress("a", _progress(target, 48), 123)
    assert box.status("a", target, 48) == "dispatched"
    assert box.progress("a", _progress(target, 48, status=2), 123)
    assert box.status("a", target, 48) == "stale"


def test_stopped_page_cannot_spend_another_pages_basics_or_discard_retired_flights() -> None:
    box = PageDataOutbox(clock=lambda: 0)
    targets = [_target(str(index)) for index in range(12)]
    written: list[str] = []

    def send(
        surface: str, to: PageDataTarget, creation: int, messages: tuple[PageDataMessage, ...], end: int, deadline: int
    ) -> PageDataWrite:
        written.append(surface)
        return "accepted"

    large = PageDataMessage("response", "YWFh" * 10923)
    for target in targets:
        _admit(box, target.context_token, target)
        assert box.enqueue(target.context_token, target, 1, (large,)) == "accepted"
    for _ in range(3):
        box.pump(send)
    assert set(written) == {target.context_token for target in targets}
    a, b = targets[:2]
    for _ in range(7):
        assert box.enqueue(a.context_token, a, 1, (large,)) == "accepted"
        box.pump(send)
    assert len(box._pages[a.context_token].flights) == 8
    assert box.enqueue(a.context_token, a, 1, (large,)) == "accepted"
    assert box.enqueue(a.context_token, a, 1, (large,)) == "accepted"
    assert box.enqueue(a.context_token, a, 1, (large,)) == "would_block"
    before = box._charged()
    box.forget(a.context_token)
    assert len(box._pages[a.context_token].flights) == 8
    assert box._charged() == before
    assert box.enqueue(b.context_token, b, 1, (large,)) == "accepted"
    box.pump(send)
    assert len(box._pages[b.context_token].flights) == 2
    new = replace(a, context_token="new-a", page_generation=2)
    _admit(box, a.context_token, new)
    assert box.enqueue(a.context_token, new, 1, (large,)) == "accepted"
    assert box.progress(a.context_token, _progress(a, 8), 123)
    assert box.status(a.context_token, new, 1) == "pending"


def test_latest_replacement_keeps_position_deadline_and_reliable_barriers() -> None:
    clock = [0.0]
    box = PageDataOutbox(clock=lambda: clock[0])
    target = _target()
    _admit(box, "a", target)
    old = PageDataMessage("host", "YQ==", "snapshot")
    new = PageDataMessage("host", "Yg==", "snapshot")
    assert box.enqueue("a", target, 1, (old,)) == "accepted"
    clock[0] = 4.9
    assert box.enqueue("a", target, 1, (new,)) == "accepted"
    assert box.checkpoint("a", target) == 1
    assert box._pages[target.context_token].pending[0].at == 0
    clock[0] = 5
    assert box.status("a", target) == "failed"
    assert box.enqueue("a", target, 1, (new,)) == "write_failed"
    box.reset()
    clock[0] = 0
    _admit(box, "a", target)
    barrier = PageDataMessage("host", "e30=")
    assert box.enqueue("a", target, 1, (old, barrier, new)) == "accepted"
    assert [item.message for item in box._pages[target.context_token].pending] == [old, barrier, new]
    assert box.checkpoint("a", target) == 3


@pytest.mark.parametrize("status", [1, 2])
def test_discard_or_failure_never_claims_window_response_dispatch(status: int) -> None:
    box = PageDataOutbox(clock=lambda: 0)
    target = _target()
    _admit(box, "a", target)
    assert box.enqueue("a", target, 1, (PageDataMessage("response", "e30="),)) == "accepted"
    box.pump(lambda surface, to, creation, messages, end, deadline: "accepted")
    assert box.progress("a", _progress(target, 1, dispatched=0, status=status), 123)
    assert box.status("a", target, 1) == ("failed" if status == 1 else "stale")


def test_unsubmitted_backpressure_retains_ownership_and_allocates_no_flight() -> None:
    box = PageDataOutbox(clock=lambda: 0)
    target = _target()
    _admit(box, "a", target)
    assert box.enqueue("a", target, 1, (PageDataMessage("response", "e30="),)) == "accepted"
    box.pump(lambda surface, to, creation, messages, end, deadline: "would_block")
    page = box._pages[target.context_token]
    assert len(page.pending) == 1 and not page.flights
    box.pump(lambda surface, to, creation, messages, end, deadline: "accepted")
    assert not page.pending and len(page.flights) == 1


def test_dispatched_position_must_be_a_known_non_regressing_batch_boundary() -> None:
    box = PageDataOutbox(clock=lambda: 0)
    target = _target()
    _admit(box, "a", target)
    for _ in range(3):
        assert box.enqueue("a", target, 1, (PageDataMessage("host", "e30="),) * 16) == "accepted"
    box.pump(lambda surface, to, creation, messages, end, deadline: "accepted")
    assert box.progress("a", _progress(target, 16), 123)
    for invalid in (0, 17):
        assert box.progress("a", _progress(target, 48, dispatched=invalid, status=2), 123)
        assert box.status("a", target, 16) == "dispatched"
        assert box.status("a", target, 48) == "pending"
    assert box.progress("a", _progress(target, 48, dispatched=32, status=2), 123)
    assert box.status("a", target, 48) == "stale"


def test_receipt_after_expiry_cannot_revive_dispatch() -> None:
    clock = [0.0]
    box = PageDataOutbox(clock=lambda: clock[0])
    target = _target()
    _admit(box, "a", target)
    assert box.enqueue("a", target, 1, (PageDataMessage("response", "e30="),)) == "accepted"
    box.pump(lambda surface, to, creation, messages, end, deadline: "accepted")
    clock[0] = 5
    assert box.progress("a", _progress(target, 1), 123)
    assert box.status("a", target, 1) == "failed"


@pytest.mark.parametrize("payload", [b"garbage", b"{}", b'{"context":[]}'])
def test_corrupt_native_progress_is_an_explicit_rejection(payload: bytes) -> None:
    assert not PageDataOutbox().progress("a", payload, 123)


def test_corrupt_unicode_progress_context_is_an_explicit_rejection() -> None:
    assert not PageDataOutbox().progress("a", _progress(replace(_target(), context_token="\ud800"), 1), 123)
