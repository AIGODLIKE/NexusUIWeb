from __future__ import annotations

import pytest

from nexus_web.contracts.interaction import (
    WebDragRect,
    WebHitShape,
    WebHitShapeKind,
    WebHitSnapshot,
)
from nexus_web.contracts.window import WebViewportSize
from nexus_web.runtime.input.hit_geometry import (
    closed_rect_contains_point,
    drag_rects_contain,
    hit_snapshot_contains,
)


@pytest.mark.parametrize(
    ("point_x", "point_y", "expected"),
    [
        (10.0, 20.0, True),
        (110.0, 70.0, True),
        (9.99, 20.0, False),
        (110.01, 70.0, False),
        (10.0, 19.99, False),
        (110.0, 70.01, False),
    ],
)
def test_closed_rect_contains_point_includes_web_hit_edges(
    point_x: float,
    point_y: float,
    *,
    expected: bool,
) -> None:
    assert (
        closed_rect_contains_point(
            x=10.0,
            y=20.0,
            width=100.0,
            height=50.0,
            point_x=point_x,
            point_y=point_y,
        )
        is expected
    )


def test_hit_snapshot_contains_uses_closed_rect_bounds() -> None:
    snapshot = WebHitSnapshot(
        version=1,
        surface_size=WebViewportSize(width=200, height=100),
        shapes=(WebHitShape(kind=WebHitShapeKind.RECT, x=10.0, y=20.0, width=100.0, height=50.0),),
    )

    assert hit_snapshot_contains(snapshot, 110.0, 70.0) is True
    assert hit_snapshot_contains(snapshot, 110.01, 70.0) is False


def test_drag_rects_contain_uses_closed_rect_bounds() -> None:
    rects = (WebDragRect(x=4.0, y=8.0, width=20.0, height=10.0),)

    assert drag_rects_contain(rects, 24.0, 18.0) is True
    assert drag_rects_contain(rects, 24.01, 18.0) is False
