from __future__ import annotations

from typing import cast

import pytest

from nexus_web import WebRuntimeStatus
from nexus_web.ui import (
    WebUINoticeSeverity,
    draw_ui_message,
    draw_web_runtime_notice,
    ui_notice,
    web_runtime_notice,
    wrap_ui_text,
)


class _FakeLayout:
    def __init__(self) -> None:
        self.labels: list[tuple[str, str]] = []
        self.boxes: list[_FakeLayout] = []

    def box(self) -> _FakeLayout:
        child = _FakeLayout()
        self.boxes.append(child)
        return child

    def label(self, *, text: str, icon: str = "NONE") -> None:
        self.labels.append((text, icon))


def test_wrap_ui_text_handles_mixed_chinese_and_english() -> None:
    lines = wrap_ui_text(
        "正在准备 Blender Vulkan 符号，首次使用可能需要几秒到几十秒。请稍后再次打开窗口。 / "
        "Preparing Blender Vulkan symbols. First run may take a few to dozens of seconds.",
        width=36,
    )

    assert len(lines) > 1
    assert lines[0].startswith("正在准备 Blender Vulkan")
    assert "Preparing Blender Vulkan symbols" in " ".join(lines)


def test_wrap_ui_text_rejects_tiny_width() -> None:
    with pytest.raises(ValueError, match="width"):
        wrap_ui_text("message", width=4)


def test_ui_notice_rejects_unknown_severity() -> None:
    with pytest.raises(ValueError, match="severity"):
        ui_notice("message", severity=cast(WebUINoticeSeverity, "fatal"))


def test_web_runtime_notice_uses_public_preparing_status() -> None:
    status = WebRuntimeStatus(
        available=False,
        status="preparing",
        reason="准备中",
        hint="请稍后重试。",
        can_retry=True,
    )

    notice = web_runtime_notice(status)

    assert notice is not None
    assert notice.code == "preparing"
    assert notice.severity == "info"
    assert notice.retryable
    assert notice.message == "准备中 请稍后重试。"


def test_web_runtime_notice_uses_public_unavailable_status() -> None:
    status = WebRuntimeStatus(
        available=False,
        status="unavailable",
        reason="运行组件不可用",
        hint="请检查诊断信息。",
        can_retry=True,
    )

    notice = web_runtime_notice(status)

    assert notice is not None
    assert notice.code == "unavailable"
    assert notice.severity == "error"
    assert notice.retryable
    assert notice.message == "运行组件不可用 请检查诊断信息。"


def test_web_runtime_notice_without_status_uses_public_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    import nexus_web

    status = WebRuntimeStatus(
        available=False,
        status="preparing",
        reason="公开探测结果",
        hint="请稍后重试。",
        can_retry=True,
    )
    monkeypatch.setattr(nexus_web, "probe_web_runtime_availability", lambda: status)

    notice = web_runtime_notice()

    assert notice is not None
    assert notice.code == "preparing"
    assert notice.severity == "info"
    assert notice.retryable
    assert notice.message == "公开探测结果 请稍后重试。"


def test_draw_ui_message_wraps_into_box() -> None:
    layout = _FakeLayout()

    drawn = draw_ui_message(
        layout,
        "正在准备 Blender Vulkan 符号，首次使用可能需要几秒到几十秒。请稍后再次打开窗口。",
        severity="error",
        width=28,
    )

    assert drawn
    assert len(layout.boxes) == 1
    assert len(layout.boxes[0].labels) > 1
    assert layout.boxes[0].labels[0][1] == "ERROR"
    assert all(icon == "NONE" for _text, icon in layout.boxes[0].labels[1:])


def test_draw_web_runtime_notice_skips_available_runtime() -> None:
    layout = _FakeLayout()
    status = WebRuntimeStatus(
        available=True,
        status="available",
        reason="available",
    )

    assert not draw_web_runtime_notice(layout, status)
    assert not layout.boxes
