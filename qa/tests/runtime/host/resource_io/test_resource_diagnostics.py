"""Unit tests for host/resource_io/diagnostics.py."""

from __future__ import annotations

from nexus_web.host.resource_io.diagnostics import (
    DIAGNOSTICS_RING_BUFFER_CAPACITY,
    ImportStageEntry,
    ImportTrace,
    ResourceIODiagnosticsRegistry,
    SaveStageEntry,
    SaveTrace,
)


def test_record_and_read_import_stage() -> None:
    current = [10.0]
    registry = ResourceIODiagnosticsRegistry(clock=lambda: current[0])

    registry.record_import_stage(trace_id="import_1", stage="host_targeted")
    current[0] = 20.0
    registry.record_import_stage(trace_id="import_1", stage="page_received", detail="ok")

    summary = registry.import_summary(trace_id="import_1")

    assert summary == ImportTrace(
        trace_id="import_1",
        stages=(
            ImportStageEntry(stage="host_targeted", detail=None, recorded_at_unix=10.0),
            ImportStageEntry(stage="page_received", detail="ok", recorded_at_unix=20.0),
        ),
    )


def test_import_summary_unknown_trace_returns_none() -> None:
    registry = ResourceIODiagnosticsRegistry()

    assert registry.import_summary(trace_id="import_unknown") is None


def test_stages_for_different_trace_ids_do_not_mix() -> None:
    registry = ResourceIODiagnosticsRegistry()
    registry.record_import_stage(trace_id="import_1", stage="host_targeted")
    registry.record_import_stage(trace_id="import_2", stage="failed", detail="boom")

    summary_1 = registry.import_summary(trace_id="import_1")
    summary_2 = registry.import_summary(trace_id="import_2")

    assert summary_1 is not None and len(summary_1.stages) == 1
    assert summary_2 is not None and len(summary_2.stages) == 1
    assert summary_1.stages[0].stage == "host_targeted"
    assert summary_2.stages[0].stage == "failed"


def test_ring_buffer_drops_oldest_entries_once_full() -> None:
    registry = ResourceIODiagnosticsRegistry()
    # Fill the ring buffer past capacity with one distinct trace per event so
    # the earliest ones are guaranteed to be evicted first.
    for index in range(DIAGNOSTICS_RING_BUFFER_CAPACITY + 5):
        registry.record_import_stage(trace_id=f"import_{index}", stage="host_targeted")

    oldest = registry.import_summary(trace_id="import_0")
    newest = registry.import_summary(trace_id=f"import_{DIAGNOSTICS_RING_BUFFER_CAPACITY + 4}")

    assert oldest is None
    assert newest is not None
    assert len(newest.stages) == 1


def test_record_and_read_save_stage() -> None:
    registry = ResourceIODiagnosticsRegistry()

    registry.record_save_stage(trace_id="save_1", stage="commit_started")
    registry.record_save_stage(trace_id="save_1", stage="commit_completed", detail="ok")

    summary = registry.save_summary(trace_id="save_1")

    assert summary is not None
    assert summary.trace_id == "save_1"
    assert summary.stages == (
        SaveStageEntry(stage="commit_started", detail=None, recorded_at_unix=summary.stages[0].recorded_at_unix),
        SaveStageEntry(stage="commit_completed", detail="ok", recorded_at_unix=summary.stages[1].recorded_at_unix),
    )


def test_save_summary_unknown_trace_returns_none() -> None:
    registry = ResourceIODiagnosticsRegistry()

    assert registry.save_summary(trace_id="save_unknown") is None


def test_import_and_save_traces_with_the_same_trace_id_do_not_cross_contaminate() -> None:
    registry = ResourceIODiagnosticsRegistry()
    registry.record_import_stage(trace_id="shared_id", stage="host_targeted")
    registry.record_save_stage(trace_id="shared_id", stage="commit_started")

    import_trace = registry.import_summary(trace_id="shared_id")
    save_trace = registry.save_summary(trace_id="shared_id")

    assert import_trace is not None and [entry.stage for entry in import_trace.stages] == ["host_targeted"]
    assert save_trace is not None and [entry.stage for entry in save_trace.stages] == ["commit_started"]


def test_save_trace_is_a_plain_value_object() -> None:
    trace = SaveTrace(trace_id="save_1", stages=())
    assert trace.trace_id == "save_1"
    assert trace.stages == ()
