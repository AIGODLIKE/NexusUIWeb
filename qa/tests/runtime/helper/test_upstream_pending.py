from __future__ import annotations

from nexus_web.runtime.helper.upstream_pending import UpstreamPending, UpstreamReceipt
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent


def _collect(receipts: list[UpstreamReceipt], batch: tuple[UpstreamReceipt, ...]) -> bool:
    receipts.extend(batch)
    return True


def _collect_batch(batches: list[tuple[UpstreamReceipt, ...]], batch: tuple[UpstreamReceipt, ...]) -> bool:
    batches.append(batch)
    return True


def _event(sequence: int, *, token: str = "a", kind: str = "ordered", key: str = "") -> WebUIHelperEvent:
    return WebUIHelperEvent(sequence, kind, "YQ==", token, 1, token, key)


def test_stopped_page_retains_ownership_while_other_page_is_pumped() -> None:
    pending = UpstreamPending()
    for sequence in range(1, 17):
        pending.append(_event(sequence), size=65536)
    pending.append(_event(17, token="b"), size=65536)
    assert pending.take("b") == (_event(17, token="b"),)
    receipts: list[UpstreamReceipt] = []
    pending.flush(lambda batch: _collect(receipts, batch))
    assert receipts == [UpstreamReceipt(17, 0)]
    assert [event.sequence for event in pending.take("a")] == [1, 2, 3, 4]
    assert len(pending.take("a")) == 4


def test_latest_replacement_preserves_deadline_and_settles_only_consumed_prefix() -> None:
    now = [0.0]
    pending = UpstreamPending(clock=lambda: now[0])
    pending.append(_event(1, kind="latest", key="key"), size=4)
    now[0] = 4.9
    pending.append(_event(2, kind="latest", key="key"), size=4)
    receipts: list[UpstreamReceipt] = []
    pending.flush(lambda batch: _collect(receipts, batch))
    assert receipts == [UpstreamReceipt(1, 0)]
    now[0] = 5.0
    pending.expire()
    assert pending.take("a") == ()
    pending.flush(lambda batch: _collect(receipts, batch))
    assert UpstreamReceipt(2, 1) in receipts


def test_ordered_barrier_prevents_latest_replacement_across_operation_boundary() -> None:
    pending = UpstreamPending()
    for sequence, kind in [(1, "latest"), (2, "ordered"), (3, "latest")]:
        pending.append(_event(sequence, kind=kind, key="key"), size=4)
    assert [event.sequence for event in pending.take("a")] == [1, 2, 3]


def test_native_receipts_are_exact_and_failed_batch_is_sent_first() -> None:
    pending = UpstreamPending()
    pending.settle_native(1)
    pending.reject(2, "a", native=True)
    receipts: list[UpstreamReceipt] = []
    pending.flush(lambda batch: _collect(receipts, batch))
    assert receipts == [UpstreamReceipt(2, 3), UpstreamReceipt(1, 2)]


def test_forget_discards_payloads_without_recycling_another_context() -> None:
    pending = UpstreamPending()
    pending.append(_event(1), size=4)
    pending.append(_event(2, token="b"), size=4)
    pending.forget_surface("a")
    assert pending.take("a") == ()
    assert pending.take("b") == (_event(2, token="b"),)
    receipts: list[UpstreamReceipt] = []
    pending.flush(lambda batch: _collect(receipts, batch))
    assert receipts == [UpstreamReceipt(1, 0), UpstreamReceipt(2, 0)]


def test_feedback_backpressure_keeps_bounded_batch_and_does_not_replay_accepted_receipts() -> None:
    pending = UpstreamPending()
    for sequence in range(1, 33):
        pending.settle_native(sequence)
    pending.flush(lambda batch: False)
    batches: list[tuple[UpstreamReceipt, ...]] = []
    for _ in range(3):
        pending.flush(lambda batch: _collect_batch(batches, batch))
    assert [len(batch) for batch in batches] == [16, 16]
    assert [receipt.sequence for batch in batches for receipt in batch] == list(range(1, 33))


def test_latest_replacement_keeps_dispatch_position_and_receipt_holes() -> None:
    pending = UpstreamPending()
    pending.append(_event(1, kind="latest", key="preview"), size=65536)
    for sequence in range(2, 7):
        pending.append(_event(sequence, key="other"), size=65536)
    pending.append(_event(7, kind="latest", key="preview"), size=65536)
    assert [event.sequence for event in pending.take("a")] == [7, 2, 3, 4]
    receipts: list[UpstreamReceipt] = []
    pending.flush(lambda batch: _collect(receipts, batch))
    assert receipts == [UpstreamReceipt(4, 0)]
    assert [event.sequence for event in pending.take("a")] == [5, 6]
    pending.flush(lambda batch: _collect(receipts, batch))
    assert receipts[-1] == UpstreamReceipt(7, 0)


def test_native_deadline_is_not_reset_when_ring_arrives_late() -> None:
    now = [4.9]
    pending = UpstreamPending(clock=lambda: now[0])
    pending.append(_event(1), size=4, deadline_ms=5000)
    now[0] = 5.0
    pending.expire()
    assert pending.take("a") == ()


def test_take_rechecks_deadline_at_processing_admission() -> None:
    now = [0.0]
    pending = UpstreamPending(clock=lambda: now[0])
    pending.append(_event(1), size=4)
    now[0] = 5.0
    assert pending.take("a") == ()
    pending.append(_event(2), size=4, deadline_ms=5000)
    assert pending.take("a") == ()
