"""Shared input-method document fixtures."""

from __future__ import annotations

from nexus_web.runtime.input.ime.platform.protocols import IMETextDocumentSnapshot

__all__ = ["_snapshot"]


def _snapshot(
    *,
    text: str = "abcdef",
    selection_start: int = 0,
    selection_end: int = 0,
    composition_start: int = -1,
    composition_end: int = -1,
) -> IMETextDocumentSnapshot:
    return IMETextDocumentSnapshot(
        text=text,
        selection_start=selection_start,
        selection_end=selection_end,
        composition_start=composition_start,
        composition_end=composition_end,
    )
