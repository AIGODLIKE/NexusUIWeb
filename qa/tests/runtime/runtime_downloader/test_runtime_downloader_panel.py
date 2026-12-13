from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web.runtime_downloader import model
from nexus_web.runtime_downloader import panel as panel_module
from nexus_web.runtime_downloader.controller import DownloaderController
from nexus_web.runtime_downloader.job_runtime import DownloaderPanelFrame, JobSnapshot
from nexus_web.runtime_downloader.model import ErrorCode, JobSource, TaskStatus, WorkStage
from nexus_web.runtime_downloader.panel import (
    BAR_HEIGHT,
    CARD_HEIGHT,
    CARD_HEIGHT_ACTION_GRID,
    CARD_HEIGHT_PROGRESS,
    CARD_HEIGHT_TALL,
    CARD_HEIGHT_TALL_ACTION_GRID,
    CARD_WIDTH,
    COLOR_ACTIVE,
    COLOR_ERROR,
    COLOR_WAITING,
    FONT_BODY,
    FONT_INFO,
    FONT_TITLE,
    GAP_LINE,
    INDETERMINATE_REDRAW_INTERVAL_SECONDS,
    MARGIN_BOTTOM,
    MARGIN_LEFT,
    PADDING,
    PanelModel,
    PanelState,
    build_panel_model,
    copy_text,
    panel_contains,
    panel_event_kind,
    panel_hit_button,
)
from qa.tests.runtime._runtime_fixtures import (
    _controller,
    _FakeServices,
    _RecordingLauncher,
)

_COPY_KEYS = (
    "title",
    "prompt",
    "update_available",
    "update_offline_forced",
    "update_source_unavailable",
    "install_available",
    "current_version",
    "target_version",
    "version_unknown",
    "update_size",
    "fetch",
    "download",
    "paused",
    "verify",
    "extract",
    "install",
    "start",
    "done",
    "offline",
    "offline_forced",
    "network",
    "incompatible",
    "invalid_manifest",
    "no_package",
    "target_changed",
    "legacy_runtime_mismatch",
    "shared_release_protected",
    "shared_release_unverified",
    "space",
    "invalid_package",
    "in_use",
    "waiting_for_use",
    "preparing_install",
    "install_error",
    "start_error",
    "frame_confirmation",
    "macos_approval",
    "worker",
    "download_action",
    "pause_action",
    "resume_action",
    "local_action",
    "retry_action",
    "reselect_action",
    "clear_cache_action",
    "update_action",
    "install_server_action",
    "later_action",
    "access_denied",
    "not_found",
    "range",
    "write",
    "directory_conflict",
    "transaction_conflict",
    "cleanup",
    "rolled_back",
    "open_location_action",
    "details_action",
)


def _measure(text: str, size: int) -> float:
    del size
    return len(text) * 6.0


def _state(
    status: TaskStatus = TaskStatus.PROMPT,
    stage: WorkStage = WorkStage.NONE,
    *,
    error_code: ErrorCode | None = None,
    error_message: str | None = None,
    source: JobSource | None = None,
    downloaded: int = 0,
    total: int | None = None,
    speed: float = 0.0,
    eta: float | None = None,
    offline_override: bool = False,
    download_cache_present: bool = False,
    failure_reason: str | None = None,
) -> PanelState:
    return PanelState(
        status=status,
        stage=stage,
        error_code=error_code,
        error_message=error_message,
        source=source,
        downloaded_bytes=downloaded,
        total_bytes=total,
        speed_bytes_per_second=speed,
        eta_seconds=eta,
        offline_override=offline_override,
        download_cache_present=download_cache_present,
        failure_reason=failure_reason,
        visible=True,
        window_pointer=1,
        area_pointer=2,
        hovered_button=None,
        pressed_button=None,
    )


def _model(
    state: PanelState,
    *,
    scale: float = 1.0,
    chinese: bool = False,
    measure: Callable[[str, int], float] = _measure,
) -> PanelModel:
    return build_panel_model(
        state,
        scale=scale,
        chinese=chinese,
        measure=measure,
    )


def test_all_copy_keys_exist_in_both_languages() -> None:
    assert _COPY_KEYS == tuple(panel_module._COPY)
    for key in _COPY_KEYS:
        zh = copy_text(key, chinese=True)
        en = copy_text(key, chinese=False)
        assert zh and en and zh != en


def test_status_stage_and_error_copy_mapping() -> None:
    assert _model(_state(TaskStatus.PROMPT)).status_lines == ("Install the runtime to use this add-on.",)
    assert _model(_state(TaskStatus.PROMPT, error_code=ErrorCode.OFFLINE)).status_lines == (
        "Blender is offline. Go online, then retry.",
    )
    assert _model(_state(TaskStatus.PROMPT, error_code=ErrorCode.OFFLINE, offline_override=True)).status_lines == (
        "Forced offline. Choose a local package.",
    )
    assert _model(_state(TaskStatus.PROMPT, error_code=ErrorCode.NO_PACKAGE)).status_lines == (
        "No compatible runtime is available.",
    )
    assert _model(_state(TaskStatus.PROMPT, error_code=ErrorCode.NO_PACKAGE)).accent == COLOR_ERROR
    assert _model(_state(TaskStatus.RUNNING, WorkStage.FETCH)).status_lines == ("Finding a compatible runtime…",)
    assert _model(_state(TaskStatus.RUNNING, WorkStage.DOWNLOAD)).status_lines == ("Downloading the runtime…",)
    assert _model(_state(TaskStatus.RUNNING, WorkStage.VERIFY)).status_lines == ("Verifying the download…",)
    assert _model(_state(TaskStatus.RUNNING, WorkStage.EXTRACT)).status_lines == ("Extracting the runtime…",)
    assert _model(_state(TaskStatus.RUNNING, WorkStage.INSTALL)).status_lines == ("Finishing installation…",)
    assert _model(_state(TaskStatus.WAITING, WorkStage.START)).status_lines == ("Starting the runtime…",)
    preparing = _model(_state(TaskStatus.WAITING, WorkStage.NONE), chinese=True)
    assert preparing.status_lines == ("正在准备安装…",)
    assert preparing.accent == COLOR_ACTIVE
    occupied = _model(_state(TaskStatus.WAITING, WorkStage.NONE, error_code=ErrorCode.IN_USE), chinese=True)
    assert occupied.status_lines == ("请关闭 Web 窗口及其它正在使用", "NexusUI Web 的 Blender。")
    assert occupied.accent == COLOR_WAITING
    assert all(_measure(line, FONT_BODY) <= CARD_WIDTH - 2 * PADDING for line in occupied.status_lines)
    occupied_error = _model(_state(TaskStatus.ERROR, WorkStage.INSTALL, error_code=ErrorCode.IN_USE), chinese=True)
    assert occupied_error.status_lines == occupied.status_lines
    assert _model(_state(TaskStatus.PAUSED, WorkStage.DOWNLOAD)).status_lines == ("Download paused.",)
    assert _model(_state(TaskStatus.DONE)).status_lines == ("Runtime installed. The add-on is ready.",)
    assert (
        _model(_state(TaskStatus.ERROR, error_code=ErrorCode.OFFLINE)).status_lines[0].startswith("Blender is offline.")
    )
    assert (
        _model(_state(TaskStatus.ERROR, error_code=ErrorCode.OFFLINE, offline_override=True))
        .status_lines[0]
        .startswith("Forced offline.")
    )
    assert _model(_state(TaskStatus.ERROR, error_code=ErrorCode.NETWORK)).status_lines[0].startswith("Download failed.")
    assert (
        _model(_state(TaskStatus.ERROR, error_code=ErrorCode.NO_PACKAGE))
        .status_lines[0]
        .startswith("No compatible runtime")
    )
    assert (
        _model(_state(TaskStatus.ERROR, error_code=ErrorCode.SPACE))
        .status_lines[0]
        .startswith("Not enough disk space.")
    )
    assert (
        _model(_state(TaskStatus.ERROR, error_code=ErrorCode.INVALID_PACKAGE))
        .status_lines[0]
        .startswith("Package invalid.")
    )
    assert _model(_state(TaskStatus.ERROR, error_code=ErrorCode.IN_USE)).status_lines[0].startswith("Close Web windows")
    assert (
        _model(_state(TaskStatus.ERROR, error_code=ErrorCode.INSTALL))
        .status_lines[0]
        .startswith("Installation failed.")
    )
    assert (
        _model(_state(TaskStatus.ERROR, error_code=ErrorCode.START))
        .status_lines[0]
        .startswith("Installed, but the runtime could not start.")
    )
    assert " ".join(_model(_state(TaskStatus.ERROR, error_code=ErrorCode.WORKER)).status_lines) == (
        "The background installer stopped unexpectedly. Please retry."
    )
    zh_model = _model(_state(TaskStatus.RUNNING, WorkStage.DOWNLOAD), chinese=True)
    assert zh_model.status_lines == ("正在下载运行组件…",)
    assert zh_model.title == "NexusUI Web 运行组件"
    assert _model(_state()).title == "NexusUI Web Runtime"


def _button_keys(model: PanelModel) -> tuple[str, ...]:
    return tuple(button.key for button in model.buttons)


def test_button_mapping_per_state() -> None:
    keys = _button_keys
    assert keys(_model(_state(TaskStatus.PROMPT))) == ("local_action", "download_action")
    assert keys(_model(_state(TaskStatus.ERROR, error_code=ErrorCode.TARGET_CHANGED, source=JobSource.LOCAL))) == (
        "reselect_action",
    )
    assert keys(_model(_state(TaskStatus.PROMPT, error_code=ErrorCode.OFFLINE))) == ("local_action", "retry_action")
    assert keys(_model(_state(TaskStatus.PROMPT, error_code=ErrorCode.OFFLINE, offline_override=True))) == (
        "local_action",
    )
    assert keys(_model(_state(TaskStatus.RUNNING, WorkStage.DOWNLOAD))) == ("pause_action",)
    assert keys(_model(_state(TaskStatus.RUNNING, WorkStage.VERIFY))) == ()
    assert keys(_model(_state(TaskStatus.PAUSED, WorkStage.DOWNLOAD))) == ("local_action", "resume_action")
    assert keys(_model(_state(TaskStatus.ERROR, error_code=ErrorCode.NETWORK))) == ("local_action", "retry_action")
    assert keys(_model(_state(TaskStatus.ERROR, error_code=ErrorCode.NO_PACKAGE))) == ("local_action", "retry_action")
    assert keys(_model(_state(TaskStatus.ERROR, error_code=ErrorCode.INVALID_PACKAGE, source=JobSource.ONLINE))) == (
        "local_action",
        "retry_action",
    )
    assert keys(_model(_state(TaskStatus.ERROR, error_code=ErrorCode.INVALID_PACKAGE, source=JobSource.LOCAL))) == (
        "retry_action",
        "reselect_action",
    )
    assert keys(
        _model(
            _state(
                TaskStatus.ERROR,
                error_code=ErrorCode.SPACE,
                error_message="cache volume needs more",
                failure_reason="space_cache",
            )
        )
    ) == (
        "details_action",
        "local_action",
        "retry_action",
    )
    assert keys(
        _model(_state(TaskStatus.ERROR, error_code=ErrorCode.SPACE, error_message="runtime volume needs more"))
    ) == ("retry_action",)
    assert keys(
        _model(_state(TaskStatus.ERROR, error_code=ErrorCode.SPACE, error_message="shared cache/runtime volume"))
    ) == ("retry_action",)
    assert keys(_model(_state(TaskStatus.ERROR, error_code=ErrorCode.IN_USE))) == ("retry_action",)
    assert keys(_model(_state(TaskStatus.ERROR, error_code=ErrorCode.INSTALL))) == ("retry_action",)
    assert keys(_model(_state(TaskStatus.ERROR, error_code=ErrorCode.START))) == ("retry_action",)
    assert keys(_model(_state(TaskStatus.ERROR, error_code=ErrorCode.WORKER))) == ("retry_action",)
    assert keys(_model(_state(TaskStatus.DONE))) == ()
    cached_prompt = _model(_state(TaskStatus.PROMPT, download_cache_present=True))
    assert keys(cached_prompt) == ("clear_cache_action", "local_action", "download_action")
    cached_error = _model(_state(TaskStatus.ERROR, error_code=ErrorCode.NETWORK, download_cache_present=True))
    assert keys(cached_error) == ("local_action", "retry_action")
    assert keys(_model(_state(TaskStatus.RUNNING, WorkStage.DOWNLOAD, download_cache_present=True))) == (
        "pause_action",
    )
    assert keys(_model(_state(TaskStatus.DONE, download_cache_present=True))) == ()


def test_cache_actions_use_one_unified_grid() -> None:
    model = _model(_state(TaskStatus.PROMPT, download_cache_present=True))
    assert model.card_rect[3] == CARD_HEIGHT_ACTION_GRID
    cache = next(button for button in model.buttons if button.key == "clear_cache_action")
    local = next(button for button in model.buttons if button.key == "local_action")
    download = next(button for button in model.buttons if button.key == "download_action")
    assert cache.rect[1] == local.rect[1]
    assert cache.rect[2] == pytest.approx(local.rect[2])
    assert cache.rect[1] > download.rect[1]
    assert download.rect[2] == pytest.approx(model.card_rect[2] - 2 * PADDING)
    card_x, card_y, card_w, card_h = model.card_rect
    for button in model.buttons:
        x, y, width, height = button.rect
        assert card_x <= x
        assert x + width <= card_x + card_w
        assert card_y <= y
        assert y + height <= card_y + card_h

    two_action = _model(
        _state(
            TaskStatus.ERROR,
            error_code=ErrorCode.SPACE,
            download_cache_present=True,
        )
    )
    assert two_action.card_rect[3] == CARD_HEIGHT
    assert len(two_action.buttons) == 2
    assert two_action.buttons[0].rect[1] == two_action.buttons[1].rect[1]
    assert two_action.buttons[0].rect[2] == pytest.approx(two_action.buttons[1].rect[2])

    paused_download = _model(
        _state(
            TaskStatus.PAUSED,
            WorkStage.DOWNLOAD,
            downloaded=25,
            total=100,
            download_cache_present=True,
        )
    )
    assert paused_download.card_rect[3] == CARD_HEIGHT_TALL_ACTION_GRID
    _card_x, card_y, _card_w, card_h = paused_download.card_rect
    title_y = card_y + card_h - PADDING - FONT_TITLE
    status_y = title_y - FONT_TITLE - GAP_LINE - FONT_BODY
    bar_y = status_y - FONT_BODY - GAP_LINE - BAR_HEIGHT
    lowest_info_y = bar_y - GAP_LINE - 2 * FONT_INFO - GAP_LINE
    top_of_buttons = max(button.rect[1] + button.rect[3] for button in paused_download.buttons)
    assert top_of_buttons + GAP_LINE <= lowest_info_y


def test_download_progress_percent_and_eta_text() -> None:
    downloaded = int(128.4 * 1024 * 1024)
    state = _state(
        TaskStatus.RUNNING,
        WorkStage.DOWNLOAD,
        downloaded=downloaded,
        total=356 * 1024 * 1024,
        speed=int(3.2 * 1024 * 1024),
        eta=66.0,
    )
    model = _model(state, measure=lambda text, size: 0.0)
    assert model.progress == pytest.approx(state.downloaded_bytes / (356 * 1024 * 1024))
    assert model.info_lines == ("128.4 MiB / 356 MiB · 36%", "3.2 MiB/s · 2 minutes remaining")

    decimal_100m = _state(
        TaskStatus.RUNNING,
        WorkStage.DOWNLOAD,
        downloaded=64 * 1024,
        total=100_000_000,
        speed=64 * 1024,
        eta=1525.0,
    )
    assert _model(decimal_100m, measure=lambda text, size: 0.0).info_lines == (
        "64 KiB / 95.4 MiB · 0%",
        "64 KiB/s · 26 minutes remaining",
    )
    update_100m = _state(TaskStatus.UPDATE_AVAILABLE, total=100_000_000)
    assert _model(update_100m, chinese=True, measure=lambda text, size: 0.0).info_lines[-1] == "下载大小：95.4 MiB"

    state_short = _state(TaskStatus.RUNNING, WorkStage.DOWNLOAD, downloaded=10, total=100, speed=50.0, eta=30.0)
    assert _model(state_short, chinese=True).info_lines[1].endswith("· 预计剩余 不到 1 分钟")
    assert _model(state_short).info_lines[1].endswith("· less than 1 minute remaining")

    state_no_eta = _state(TaskStatus.RUNNING, WorkStage.DOWNLOAD, downloaded=10, total=100, speed=50.0, eta=None)
    assert _model(state_no_eta).info_lines[1] == "50 B/s"

    zh_state = _state(
        TaskStatus.RUNNING,
        WorkStage.DOWNLOAD,
        downloaded=downloaded,
        total=356 * 1024 * 1024,
        speed=int(3.2 * 1024 * 1024),
        eta=61.0,
    )
    zh_model = _model(zh_state, chinese=True)
    assert zh_model.info_lines == ("128.4 MiB / 356 MiB · 36%", "3.2 MiB/s · 预计剩余 2 分钟")


def test_indeterminate_stages_show_no_percent() -> None:
    for stage in (WorkStage.FETCH, WorkStage.VERIFY, WorkStage.EXTRACT, WorkStage.INSTALL, WorkStage.START):
        model = _model(_state(TaskStatus.RUNNING, stage))
        assert model.progress is None
        assert model.indeterminate is True

    assert _model(_state(TaskStatus.PROMPT)).indeterminate is False
    unknown_total = _model(_state(TaskStatus.RUNNING, WorkStage.DOWNLOAD))
    assert unknown_total.indeterminate is True
    assert unknown_total.card_rect[3] == CARD_HEIGHT_PROGRESS
    _card_x, card_y, _card_w, card_h = unknown_total.card_rect
    title_y = card_y + card_h - PADDING - FONT_TITLE
    status_y = title_y - FONT_TITLE - GAP_LINE - FONT_BODY
    progress_y = status_y - FONT_BODY - GAP_LINE - BAR_HEIGHT
    button = unknown_total.buttons[0]
    assert button.rect[1] + button.rect[3] < progress_y
    assert _model(_state(TaskStatus.PAUSED, WorkStage.DOWNLOAD)).indeterminate is False
    assert (
        _model(_state(TaskStatus.ERROR, WorkStage.VERIFY, error_code=ErrorCode.INVALID_PACKAGE)).indeterminate is False
    )


def test_scaled_layout_and_hit_share_the_same_values() -> None:
    state = _state(TaskStatus.PAUSED, WorkStage.DOWNLOAD)
    for scale in (1.0, 2.0, 1.25):
        model = _model(state, scale=scale)
        x, y, w, h = model.card_rect
        assert w == CARD_WIDTH * scale
        assert h == CARD_HEIGHT * scale
        assert x == MARGIN_LEFT * scale
        assert y == MARGIN_BOTTOM * scale
        assert panel_contains(model, x + w / 2, y + h / 2)
        assert not panel_contains(model, x - 1, y + h / 2)
        close = model.close_rect
        assert panel_hit_button(model, close[0] + close[2] / 2, close[1] + close[3] / 2) == "close"
        local = model.buttons[0]
        assert panel_hit_button(model, local.rect[0] + 1, local.rect[1] + 1) == "local_action"
        resume = model.buttons[1]
        cx = resume.rect[0] + resume.rect[2] / 2
        cy = resume.rect[1] + resume.rect[3] / 2
        assert panel_hit_button(model, cx, cy) == "resume_action"


@pytest.mark.parametrize("chinese", [False, True])
@pytest.mark.parametrize("scale", [1.0, 1.25, 2.0])
def test_confirmation_text_fits_inside_the_card(chinese: bool, scale: float) -> None:
    def width(text: str, size: int) -> float:
        return sum(size if ord(ch) > 127 else size * 0.63 for ch in text) * scale

    state = replace(_state(TaskStatus.WAITING, WorkStage.START), frame_confirmation_pending=True)
    model = _model(state, scale=scale, chinese=chinese, measure=width)
    limit = model.card_rect[2] - 2 * PADDING * scale
    assert all(width(line, FONT_BODY) <= limit for line in model.status_lines)
    source = copy_text("frame_confirmation", chinese=chinese)
    assert "".join(model.status_lines).replace(" ", "") == "".join(source.split())


def test_tall_card_when_download_info_is_present() -> None:
    state = _state(TaskStatus.RUNNING, WorkStage.DOWNLOAD, downloaded=10, total=100, speed=1.0, eta=600.0)
    model = _model(state)
    assert model.card_rect[3] == CARD_HEIGHT_TALL
    assert len(model.info_lines) == 2


def _panel_controller(tmp_path: Path) -> tuple[DownloaderController, _FakeServices]:
    services = _FakeServices()
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    controller.notify_client_bound()
    return controller, services


def test_panel_state_prompt_and_close_hides_card(tmp_path: Path) -> None:
    controller, services = _panel_controller(tmp_path)
    view = controller.panel_state()
    assert view is not None
    assert view.status is TaskStatus.PROMPT
    assert view.visible
    assert (view.window_pointer, view.area_pointer) == (123, 456)

    frame = services.frame
    assert frame is not None
    model = build_panel_model(
        view,
        scale=frame.scale,
        chinese=False,
        measure=lambda text, size: services.measure_panel_text(text, size),
    )
    close_x, close_y, close_w, close_h = model.close_rect
    x = close_x + close_w / 2
    y = close_y + close_h / 2
    controller.panel_event(window_pointer=123, area_pointer=456, x=x, y=y, kind="press")
    clicked = controller.panel_event(window_pointer=123, area_pointer=456, x=x, y=y, kind="release")
    assert clicked.consumed is True
    hidden_view = controller.panel_state()
    assert hidden_view is not None
    assert not hidden_view.visible
    assert controller.has_active_work() is False
    assert controller.pump().keep_timer is False


def test_panel_event_click_rules_and_consumption(tmp_path: Path) -> None:
    controller, services = _panel_controller(tmp_path)
    frame = services.frame
    assert frame is not None

    outside = controller.panel_event(window_pointer=123, area_pointer=456, x=1.0, y=1.0, kind="move")
    assert outside.consumed is False

    move = controller.panel_event(window_pointer=123, area_pointer=456, x=100.0, y=100.0, kind="move")
    assert move.consumed is True

    wrong_area = controller.panel_event(window_pointer=999, area_pointer=456, x=100.0, y=100.0, kind="press")
    assert wrong_area.consumed is False

    press = controller.panel_event(window_pointer=123, area_pointer=456, x=100.0, y=30.0, kind="press")
    assert press.consumed is True
    release_elsewhere = controller.panel_event(window_pointer=123, area_pointer=456, x=1.0, y=1.0, kind="release")
    assert release_elsewhere.consumed is False
    assert controller.active_job_id is None
    released_view = controller.panel_state()
    assert released_view is not None
    assert released_view.pressed_button is None

    view = controller.panel_state()
    assert view is not None
    model = build_panel_model(
        view,
        scale=frame.scale,
        chinese=False,
        measure=lambda text, size: services.measure_panel_text(text, size),
    )
    button = next(button for button in model.buttons if button.key == "download_action")
    cx = button.rect[0] + button.rect[2] / 2
    cy = button.rect[1] + button.rect[3] / 2
    controller.panel_event(window_pointer=123, area_pointer=456, x=1.0, y=1.0, kind="press")
    unmatched_release = controller.panel_event(
        window_pointer=123,
        area_pointer=456,
        x=cx,
        y=cy,
        kind="release",
    )
    assert unmatched_release.consumed is True
    assert controller.active_job_id is None
    controller.panel_event(window_pointer=123, area_pointer=456, x=cx, y=cy, kind="press")
    click = controller.panel_event(window_pointer=123, area_pointer=456, x=cx, y=cy, kind="release")
    assert click.consumed is True
    assert controller.active_job_id is not None


def test_panel_only_uses_left_mouse_for_button_activation() -> None:
    assert panel_event_kind("LEFTMOUSE", "PRESS") == "press"
    assert panel_event_kind("LEFTMOUSE", "RELEASE") == "release"
    for event_type in ("RIGHTMOUSE", "MIDDLEMOUSE", "BUTTON4MOUSE"):
        assert panel_event_kind(event_type, "PRESS") == "consume"
        assert panel_event_kind(event_type, "RELEASE") == "consume"


@pytest.mark.parametrize("scale", (1.0, 1.75, 2.0))
@pytest.mark.parametrize("offset_x", (0.0, 169.0))
def test_panel_event_local_action_requests_zip_picker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scale: float, offset_x: float
) -> None:
    controller, services = _panel_controller(tmp_path)
    services.frame = DownloaderPanelFrame(scale=scale, offset_x=offset_x)

    def measure_text(self: _FakeServices, text: str, size: int) -> float:
        del self
        return len(text) * size * 0.55

    monkeypatch.setattr(_FakeServices, "measure_panel_text", measure_text)
    frame = services.frame
    assert frame is not None
    view = controller.panel_state()
    assert view is not None
    model = build_panel_model(
        view,
        scale=frame.scale,
        offset_x=frame.offset_x,
        chinese=False,
        measure=lambda text, size: services.measure_panel_text(text, int(size * frame.scale)),
    )
    local = next(button for button in model.buttons if button.key == "local_action")
    cy = local.rect[1] + local.rect[3] / 2
    for fraction in (0.1, 0.5, 0.9):
        cx = local.rect[0] + local.rect[2] * fraction
        controller.panel_event(window_pointer=123, area_pointer=456, x=cx, y=cy, kind="press")
        click = controller.panel_event(window_pointer=123, area_pointer=456, x=cx, y=cy, kind="release")
        assert click.consumed is True
        assert click.open_zip_picker is True


def test_panel_cache_action_removes_only_download_cache(tmp_path: Path) -> None:
    controller, services = _panel_controller(tmp_path)
    download = tmp_path / "cache" / "downloads" / "source" / "artifact-runtime.zip"
    unrelated = tmp_path / "cache" / "browser" / "state.bin"
    download.parent.mkdir(parents=True)
    unrelated.parent.mkdir(parents=True)
    download.write_bytes(b"cached runtime")
    unrelated.write_bytes(b"browser state")

    view = controller.panel_state()
    assert view is not None and view.download_cache_present
    frame = services.frame
    assert frame is not None
    panel = build_panel_model(
        view,
        scale=frame.scale,
        chinese=False,
        measure=lambda text, size: services.measure_panel_text(text, size),
    )
    clear = next(button for button in panel.buttons if button.key == "clear_cache_action")
    x = clear.rect[0] + clear.rect[2] / 2
    y = clear.rect[1] + clear.rect[3] / 2
    controller.panel_event(window_pointer=123, area_pointer=456, x=x, y=y, kind="press")
    result = controller.panel_event(window_pointer=123, area_pointer=456, x=x, y=y, kind="release")

    assert result.consumed is True
    assert not download.exists()
    assert (download.parent / "artifact-runtime.lock").is_file()
    assert unrelated.read_bytes() == b"browser state"
    refreshed = controller.panel_state()
    assert refreshed is not None and not refreshed.download_cache_present


def test_cache_cleanup_refuses_a_live_downloader_worker(tmp_path: Path) -> None:
    services = _FakeServices()
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    cache_file = tmp_path / "cache" / "downloads" / "source" / "runtime.zip.part"
    cache_file.parent.mkdir(parents=True)
    cache_file.write_bytes(b"partial")
    job_id = controller._jobs.create(source=JobSource.ONLINE, manifest_url="https://example.test/m.json")
    controller._jobs.start(job_id)

    assert controller.clear_download_cache() is False
    assert cache_file.read_bytes() == b"partial"
    assert services.reported_errors


@pytest.mark.parametrize(
    ("status", "stage", "total", "worker_alive", "drawing", "expected"),
    (
        (TaskStatus.RUNNING, WorkStage.FETCH, None, True, True, INDETERMINATE_REDRAW_INTERVAL_SECONDS),
        (TaskStatus.RUNNING, WorkStage.VERIFY, None, True, True, INDETERMINATE_REDRAW_INTERVAL_SECONDS),
        (TaskStatus.RUNNING, WorkStage.EXTRACT, None, True, True, INDETERMINATE_REDRAW_INTERVAL_SECONDS),
        (TaskStatus.RUNNING, WorkStage.INSTALL, None, True, True, INDETERMINATE_REDRAW_INTERVAL_SECONDS),
        (TaskStatus.WAITING, WorkStage.START, None, False, True, INDETERMINATE_REDRAW_INTERVAL_SECONDS),
        (TaskStatus.RUNNING, WorkStage.DOWNLOAD, 100, True, True, 0.1),
        (TaskStatus.RUNNING, WorkStage.DOWNLOAD, 100, True, False, 0.5),
        (TaskStatus.RUNNING, WorkStage.VERIFY, None, False, True, 0.5),
        (TaskStatus.PAUSED, WorkStage.DOWNLOAD, 100, False, True, 0.5),
        (TaskStatus.ERROR, WorkStage.VERIFY, None, False, True, 0.5),
    ),
)
def test_pump_uses_visual_animation_cadence_only_when_needed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    status: TaskStatus,
    stage: WorkStage,
    total: int | None,
    worker_alive: bool,
    drawing: bool,
    expected: float,
) -> None:
    controller = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
    if drawing:
        controller.notify_client_bound()
    controller._active_job_id = "0011223344556677"
    snapshot = JobSnapshot(
        job_id="0011223344556677",
        status=status,
        stage=stage,
        source=JobSource.ONLINE,
        downloaded_bytes=0,
        total_bytes=total,
        speed_bytes_per_second=0.0,
        error_code=ErrorCode.NETWORK if status is TaskStatus.ERROR else None,
        error_message=None,
        commit_started=False,
        prepared_dir=None,
        worker_alive=worker_alive,
        last_worker_exit_code=None,
    )

    def job_snapshot(_job_id: str) -> JobSnapshot:
        return snapshot

    def skip_pump(_job_id: str, _snapshot: JobSnapshot) -> None:
        return None

    monkeypatch.setattr(controller, "_job_snapshot", job_snapshot)
    monkeypatch.setattr(controller, "_pump_active_job", skip_pump)

    assert controller.pump().interval_seconds == expected


def test_eta_tracking_requires_three_seconds_of_samples(tmp_path: Path) -> None:
    services = _FakeServices()
    clock_value = 1000.0

    def clock() -> float:
        return clock_value

    controller = _controller(tmp_path, _RecordingLauncher(), services, monotonic=clock)
    controller.notify_client_bound()
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    controller._adopt_job(job_id)
    paths = model.job_paths_for(tmp_path / "jobs", job_id)

    def write_download_state(sequence: int, downloaded: int) -> None:
        model.write_job_state(
            paths.state_path,
            model.JobState(
                sequence=sequence,
                status=model.TaskStatus.RUNNING,
                stage=model.WorkStage.DOWNLOAD,
                source=model.JobSource.ONLINE,
                artifact_id="a",
                artifact_url="https://example.test/x.zip",
                local_zip_path=None,
                downloaded_bytes=downloaded,
                total_bytes=1000,
                speed_bytes_per_second=10.0,
                prepared_dir=None,
                commit_started=False,
                error_code=None,
                error_message=None,
            ),
            durable=False,
        )

    controller._jobs.start(job_id)

    def current_eta() -> float | None:
        view = controller.panel_state()
        assert view is not None
        result: float | None = view.eta_seconds
        return result

    write_download_state(1, 100)
    assert current_eta() is None

    clock_value += 2.0
    write_download_state(2, 200)
    assert current_eta() is None

    clock_value += 1.5
    write_download_state(3, 300)
    eta = current_eta()
    assert eta == pytest.approx((1000 - 300) / 10.0)

    write_download_state(4, 300)
    paused_state = model.read_job_state(paths.state_path)
    model.write_job_state(
        paths.state_path,
        model.JobState(
            sequence=5,
            status=model.TaskStatus.PAUSED,
            stage=paused_state.stage,
            source=paused_state.source,
            artifact_id=paused_state.artifact_id,
            artifact_url=paused_state.artifact_url,
            local_zip_path=paused_state.local_zip_path,
            downloaded_bytes=paused_state.downloaded_bytes,
            total_bytes=paused_state.total_bytes,
            speed_bytes_per_second=paused_state.speed_bytes_per_second,
            prepared_dir=paused_state.prepared_dir,
            commit_started=paused_state.commit_started,
            error_code=paused_state.error_code,
            error_message=paused_state.error_message,
        ),
        durable=True,
    )
    assert current_eta() is None


def test_panel_font_falls_back_to_english_when_locale_not_chinese(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import nexus_web.backend.runtime_downloader.panel as backend_adapter

    monkeypatch.setattr(backend_adapter, "_panel_font_cache", None)
    monkeypatch.setattr(backend_adapter, "blender_locale", lambda: "en_US")
    font_id, chinese = backend_adapter._panel_font()
    assert font_id == 0
    assert chinese is False


def test_panel_font_falls_back_to_english_when_no_font_file_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import nexus_web.backend.runtime_downloader.panel as backend_adapter

    monkeypatch.setattr(backend_adapter, "_panel_font_cache", None)
    monkeypatch.setattr(backend_adapter, "blender_locale", lambda: "zh_CN")
    monkeypatch.setattr(backend_adapter, "_chinese_font_candidates", lambda: ("/nonexistent/font.ttc",))
    font_id, chinese = backend_adapter._panel_font()
    assert font_id == 0
    assert chinese is False


def test_panel_font_cache_follows_runtime_locale_changes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import nexus_web.backend.runtime_downloader.panel as backend_adapter

    locale = "en_US"
    font_path = tmp_path / "chinese.ttc"
    font_path.write_bytes(b"font")

    class FakeBlf:
        @staticmethod
        def load(path: str) -> int:
            assert path == str(font_path)
            return 7

    monkeypatch.setattr(backend_adapter, "_panel_font_cache", None)
    monkeypatch.setattr(backend_adapter, "blender_locale", lambda: locale)
    monkeypatch.setattr(backend_adapter, "_blf_module", lambda: FakeBlf())
    monkeypatch.setattr(backend_adapter, "_chinese_font_candidates", lambda: (str(font_path),))

    assert backend_adapter._panel_font() == (0, False)
    locale = "zh_CN"
    assert backend_adapter._panel_font() == (7, True)


def test_gpu_batch_draw_uses_blender_positional_shader_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    import nexus_web.backend.runtime_downloader.panel as backend_adapter

    calls: list[object] = []

    class FakeShader:
        def uniform_float(self, name: str, value: object) -> None:
            calls.append((name, value))

    class FakeBatch:
        def draw(self, shader: object, /) -> None:
            calls.append(shader)

    class FakeBatchModule:
        @staticmethod
        def batch_for_shader(shader: object, mode: str, content: object) -> FakeBatch:
            calls.append((shader, mode, content))
            return FakeBatch()

    shader = FakeShader()
    monkeypatch.setattr(backend_adapter, "_gpu_extras_batch_module", lambda: FakeBatchModule())
    backend_adapter._draw_shader_batch(shader, "LINES", [(0.0, 0.0), (1.0, 1.0)], (1.0, 1.0, 1.0, 1.0))

    assert calls[-1] is shader


def test_slow_download_panel_shows_eta_on_first_chunk_and_clears_real_stall(tmp_path: Path) -> None:
    services = _FakeServices()
    clock_value = 0.0

    def clock() -> float:
        return clock_value

    controller = _controller(tmp_path, _RecordingLauncher(), services, monotonic=clock)
    controller.notify_client_bound()
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    controller._adopt_job(job_id)
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    total_bytes = 1024 * 1024  # 1 MiB
    chunk_bytes = 256 * 1024

    def write_state(sequence: int, downloaded: int, speed: float) -> None:
        model.write_job_state(
            paths.state_path,
            model.JobState(
                sequence=sequence,
                status=model.TaskStatus.RUNNING,
                stage=model.WorkStage.DOWNLOAD,
                source=model.JobSource.ONLINE,
                artifact_id="a",
                artifact_url="https://example.test/x.zip",
                local_zip_path=None,
                downloaded_bytes=downloaded,
                total_bytes=total_bytes,
                speed_bytes_per_second=speed,
                prepared_dir=None,
                commit_started=False,
                error_code=None,
                error_message=None,
            ),
            durable=False,
        )

    controller._jobs.start(job_id)
    write_state(1, 0, 0.0)
    for second in (0.0, 1.0, 2.0, 3.0):
        clock_value = second
        initial = controller.panel_state()
        assert initial is not None
        assert initial.speed_bytes_per_second == 0.0
        assert initial.eta_seconds is None

    # First 256 KiB chunk arrives at t = 4.0 s (64 KiB/s): speed and ETA appear immediately.
    clock_value = 4.0
    write_state(2, chunk_bytes, float(64 * 1024))
    first_chunk = controller.panel_state()
    assert first_chunk is not None
    assert first_chunk.speed_bytes_per_second == pytest.approx(64 * 1024)
    assert first_chunk.eta_seconds == pytest.approx((total_bytes - chunk_bytes) / (64 * 1024))
    zh_card = _model(first_chunk, chinese=True, measure=lambda text, size: 0.0)
    assert zh_card.info_lines == ("256 KiB / 1 MiB · 25%", "64 KiB/s · 预计剩余 不到 1 分钟")

    # Between slow chunks (including sparse polling 3+ seconds after chunk 1), ETA stays steady.
    clock_value = 7.0
    between = controller.panel_state()
    assert between is not None
    assert between.speed_bytes_per_second == pytest.approx(64 * 1024)
    assert between.eta_seconds == pytest.approx((total_bytes - chunk_bytes) / (64 * 1024))

    clock_value = 7.9
    just_before_second = controller.panel_state()
    assert just_before_second is not None
    assert just_before_second.eta_seconds == pytest.approx((total_bytes - chunk_bytes) / (64 * 1024))

    clock_value = 8.0
    write_state(3, 2 * chunk_bytes, float(64 * 1024))
    second_chunk = controller.panel_state()
    assert second_chunk is not None
    assert second_chunk.eta_seconds == pytest.approx((total_bytes - 2 * chunk_bytes) / (64 * 1024))

    # Real stall: 5 seconds with no new bytes -> speed drops to zero and ETA disappears.
    stalled: PanelState | None = None
    for second in (9.0, 10.0, 11.0, 12.0, 13.0):
        clock_value = second
        stalled = controller.panel_state()
    assert stalled is not None
    assert stalled.speed_bytes_per_second == 0.0
    assert stalled.eta_seconds is None

    # Sparse polling of a 64 KiB/s download (only polled at t=0, 4, 7, 8) also avoids false stalls.
    sparse_clock = 0.0
    sparse_controller = _controller(tmp_path / "sparse", _RecordingLauncher(), services, monotonic=lambda: sparse_clock)
    sparse_controller.notify_client_bound()
    sparse_job = sparse_controller._jobs.create(
        source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json"
    )
    sparse_controller._adopt_job(sparse_job)
    sparse_paths = model.job_paths_for(tmp_path / "sparse" / "jobs", sparse_job)
    sparse_controller._jobs.start(sparse_job)

    def write_sparse(sequence: int, downloaded: int, speed: float) -> None:
        model.write_job_state(
            sparse_paths.state_path,
            model.JobState(
                sequence=sequence,
                status=model.TaskStatus.RUNNING,
                stage=model.WorkStage.DOWNLOAD,
                source=model.JobSource.ONLINE,
                artifact_id="a",
                artifact_url="https://example.test/x.zip",
                local_zip_path=None,
                downloaded_bytes=downloaded,
                total_bytes=total_bytes,
                speed_bytes_per_second=speed,
                prepared_dir=None,
                commit_started=False,
                error_code=None,
                error_message=None,
            ),
            durable=False,
        )

    write_sparse(1, 0, 0.0)
    assert sparse_controller.panel_state() is not None
    sparse_clock = 4.0
    write_sparse(2, chunk_bytes, float(64 * 1024))
    assert sparse_controller.panel_state() is not None
    sparse_clock = 7.0
    sparse_mid = sparse_controller.panel_state()
    assert sparse_mid is not None
    assert sparse_mid.speed_bytes_per_second == pytest.approx(64 * 1024)
    assert sparse_mid.eta_seconds == pytest.approx((total_bytes - chunk_bytes) / (64 * 1024))
    sparse_clock = 9.0
    sparse_stalled = sparse_controller.panel_state()
    assert (
        sparse_stalled is not None
        and sparse_stalled.speed_bytes_per_second == 0.0
        and sparse_stalled.eta_seconds is None
    )


@pytest.mark.parametrize("status", (TaskStatus.PROMPT, TaskStatus.UPDATE_AVAILABLE, TaskStatus.ERROR))
@pytest.mark.parametrize(
    ("code", "reason", "expected_copy"),
    (
        (ErrorCode.INSTALL, "directory_conflict", "directory_conflict"),
        (ErrorCode.INSTALL, "write", "write"),
        (ErrorCode.SPACE, "space", "space"),
        (ErrorCode.WORKER, "worker", "worker"),
        (ErrorCode.INSTALL, "transaction_conflict", "transaction_conflict"),
    ),
)
def test_startup_failure_cards_render_reason_and_fit_actions(
    status: TaskStatus,
    code: ErrorCode,
    reason: str,
    expected_copy: str,
) -> None:
    state = replace(
        _state(
            status,
            error_code=code,
            error_message="detailed error",
            total=100_000_000 if status is TaskStatus.UPDATE_AVAILABLE else None,
            failure_reason=reason,
        ),
        failure_location="/tmp/nexus/jobs",
    )
    card = _model(state, chinese=True)
    assert card.accent == COLOR_ERROR
    assert "".join(card.status_lines) == copy_text(expected_copy, chinese=True)
    keys = _button_keys(card)
    assert "open_location_action" in keys
    assert "details_action" in keys
    card_x, card_y, card_w, card_h = card.card_rect
    for button in card.buttons:
        bx, by, bw, bh = button.rect
        assert card_x <= bx and bx + bw <= card_x + card_w
        assert card_y <= by and by + bh <= card_y + card_h
