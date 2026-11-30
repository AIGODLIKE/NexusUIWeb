from __future__ import annotations

import pytest

from nexus_web.runtime.input.ime.platform.common.document_snapshot import (
    clamp_document_index,
    composition_range_or_full_text_range,
    composition_text_or_full_text,
    normalized_composition_range,
    normalized_selection_range,
    snapshot_text_for_range,
)
from nexus_web.runtime.input.ime.platform.protocols import IMETextDocumentSnapshot
from qa.tests.runtime.input._ime_fixtures import _snapshot


@pytest.mark.parametrize(
    ("index", "text_len", "expected"),
    (
        (-3, 6, 0),
        (3, 6, 3),
        (99, 6, 6),
    ),
)
def test_clamp_document_index_bounds_to_snapshot_text(index: int, text_len: int, expected: int) -> None:
    assert clamp_document_index(index, text_len=text_len) == expected


def test_normalized_selection_range_clamps_and_orders_endpoints() -> None:
    snapshot = _snapshot(text="abcd", selection_start=9, selection_end=1)

    assert normalized_selection_range(snapshot) == (1, 4)


def test_normalized_composition_range_clamps_valid_composition() -> None:
    snapshot = _snapshot(text="abcd", composition_start=2, composition_end=9)

    assert normalized_composition_range(snapshot) == (2, 4)


@pytest.mark.parametrize(
    "snapshot",
    (
        _snapshot(text="abcd", composition_start=-1, composition_end=2),
        _snapshot(text="abcd", composition_start=3, composition_end=2),
    ),
)
def test_normalized_composition_range_rejects_absent_or_reversed_composition(
    snapshot: IMETextDocumentSnapshot,
) -> None:
    assert normalized_composition_range(snapshot) is None


def test_composition_range_or_full_text_range_falls_back_to_full_text() -> None:
    assert composition_range_or_full_text_range(_snapshot(text="input")) == (0, 5)


def test_composition_text_or_full_text_uses_normalized_composition() -> None:
    snapshot = _snapshot(text="abcdef", composition_start=1, composition_end=4)

    assert composition_text_or_full_text(snapshot) == "bcd"


def test_snapshot_text_for_range_clamps_and_never_reverses() -> None:
    snapshot = _snapshot(text="abcdef")

    assert snapshot_text_for_range(snapshot, start=-4, end=3) == "abc"
    assert snapshot_text_for_range(snapshot, start=5, end=2) == ""
