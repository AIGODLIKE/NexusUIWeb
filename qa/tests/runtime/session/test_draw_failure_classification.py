from __future__ import annotations

from dataclasses import replace

import pytest

from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.contracts.session import WebFrameDrawResult
from nexus_web.native.bridge_contract import RouteAReceiveStatus, RouteAStatus, WindowsImportStatus
from nexus_web.runtime.session.surface.diagnostics import (
    classify_draw_failure,
    classify_draw_failure_code,
)
from qa.tests.runtime._runtime_fixtures import _draw_result


def _failure(
    *,
    status: int = 99,
    receive_status: int = 0,
    message: str = "",
    import_status: int = 0,
    draw_status: int = 0,
) -> WebFrameDrawResult:
    base: WebFrameDrawResult = _draw_result()
    return replace(
        base,
        ok=False,
        status=status,
        receive_status=receive_status,
        message=message,
        import_status=import_status,
        draw_status=draw_status,
    )


def _assert_classified(result: WebFrameDrawResult, expected: WebSessionErrorCode) -> None:
    assert classify_draw_failure_code(result) is expected
    category = classify_draw_failure(result)
    assert type(category) is str
    assert category == expected.value


@pytest.mark.parametrize(
    "status, expected",
    [
        (RouteAStatus.STALE_BRIDGE_SYMBOLS, WebSessionErrorCode.STALE_BRIDGE_SYMBOLS),
        (RouteAStatus.NO_GPU_CONTEXT, WebSessionErrorCode.NO_GPU_CONTEXT),
        (RouteAStatus.NO_FRAMEBUFFER, WebSessionErrorCode.NO_FRAMEBUFFER),
        (RouteAStatus.INVALID_DRAW_RECT, WebSessionErrorCode.INVALID_DRAW_RECT),
        (RouteAStatus.FIRST_FRAME_PENDING, WebSessionErrorCode.FIRST_FRAME_PENDING),
        (RouteAStatus.DRAW_RESOURCE_SETUP_FAILED, WebSessionErrorCode.GPU_DRAW_FAILED),
        (RouteAStatus.SLOT_INDEX_INVALID, WebSessionErrorCode.SLOT_INDEX_INVALID),
        (WindowsImportStatus.GPU_COPY_PENDING, WebSessionErrorCode.FIRST_FRAME_PENDING),
    ],
)
def test_status_code_takes_priority_over_text(status: int, expected: WebSessionErrorCode) -> None:
    # A misleading message must never override the authoritative numeric code.
    result = _failure(status=status, message="totally unrelated wording")
    _assert_classified(result, expected)


def test_ok_result_has_no_category() -> None:
    assert classify_draw_failure_code(_draw_result()) is None
    assert classify_draw_failure(_draw_result()) is None


def test_windows_pending_import_does_not_hide_a_cached_draw_failure() -> None:
    result = _failure(
        status=2,
        import_status=int(WindowsImportStatus.GPU_COPY_PENDING),
        draw_status=2,
        message="windows internal GPU symbols unavailable",
    )
    _assert_classified(result, WebSessionErrorCode.STALE_BRIDGE_SYMBOLS)


@pytest.mark.parametrize(
    "message, expected",
    [
        ("waiting_for_first_slot_cef_iosurface_texture", WebSessionErrorCode.FIRST_FRAME_PENDING),
        ("frame descriptor unavailable", WebSessionErrorCode.FRAME_FILE_UNAVAILABLE),
        ("vulkan texture format unsupported", WebSessionErrorCode.TEXTURE_FORMAT_UNSUPPORTED),
        ("gpu copy into blender texture failed", WebSessionErrorCode.GPU_COPY_FAILED),
        ("windows internal GPU symbols unavailable", WebSessionErrorCode.STALE_BRIDGE_SYMBOLS),
    ],
)
def test_message_fallback_for_unmapped_status(message: str, expected: WebSessionErrorCode) -> None:
    # Status codes outside the macOS Route A map fall through to text matching --
    # the path Windows backends take today.
    result = _failure(status=0, message=message)
    _assert_classified(result, expected)


def test_import_status_fallback_matches_legacy_behavior() -> None:
    # Mirrors the pre-existing gpu_import_failed expectation: an unmapped status
    # with a nonzero import_status classifies as a GPU import failure.
    result = _failure(status=1, message="import failed", import_status=3, draw_status=1)
    _assert_classified(result, WebSessionErrorCode.GPU_IMPORT_FAILED)


def test_unknown_failure_is_last_resort() -> None:
    result = _failure(status=0, message="some unrecognized native message")
    _assert_classified(result, WebSessionErrorCode.UNKNOWN_DRAW_FAILURE)


def test_macos_symbol_failure_now_classified_by_code_not_text() -> None:
    # Regression guard for the bug this change fixes: the real macOS symbol
    # message "missing_blender_route_a_symbol" matched none of the text rules and
    # fell to UNKNOWN; status code 2 now classifies it as a bridge-symbol fault.
    result = _failure(status=2, message="missing_blender_route_a_symbol")
    _assert_classified(result, WebSessionErrorCode.STALE_BRIDGE_SYMBOLS)


@pytest.mark.parametrize(
    "message",
    [
        "windows GL frame descriptor unavailable",
        "windows CEF frame descriptor unavailable",
        "windows GL frame descriptor unavailable; drew cached texture",
    ],
)
def test_windows_frame_descriptor_unavailable_is_not_macos_symbol_failure(message: str) -> None:
    # Windows also returns status=2 for "unsupported"; do not reuse the macOS
    # status=2 stale-symbol meaning when the message is a first-frame handoff miss.
    result = _failure(status=2, receive_status=2, import_status=2, draw_status=2, message=message)
    _assert_classified(result, WebSessionErrorCode.FRAME_FILE_UNAVAILABLE)


@pytest.mark.parametrize(
    "status, message, expected",
    [
        (RouteAStatus.NO_GPU_CONTEXT, "frame descriptor unavailable", WebSessionErrorCode.NO_GPU_CONTEXT),
        (
            RouteAStatus.STALE_BRIDGE_SYMBOLS,
            "waiting_for_first_slot_cef_iosurface_texture",
            WebSessionErrorCode.STALE_BRIDGE_SYMBOLS,
        ),
        (
            RouteAStatus.DRAW_RESOURCE_SETUP_FAILED,
            "gpu copy into blender texture failed",
            WebSessionErrorCode.GPU_DRAW_FAILED,
        ),
    ],
)
def test_mapped_status_wins_over_conflicting_message(status: int, message: str, expected: WebSessionErrorCode) -> None:
    # Locks the priority rule: when a mapped status code AND a matching text rule
    # both apply, the numeric code is authoritative and the text is ignored.
    result = _failure(status=status, message=message)
    _assert_classified(result, expected)


@pytest.mark.parametrize(
    "code, expected",
    [
        (RouteAReceiveStatus.UNAVAILABLE, WebSessionErrorCode.FRAME_RECEIVE_UNAVAILABLE),
        (RouteAReceiveStatus.FIRST_FRAME_PENDING, WebSessionErrorCode.FIRST_FRAME_PENDING),
        (RouteAReceiveStatus.MACH_RECEIVE_FAILED, WebSessionErrorCode.FRAME_RECEIVE_FAILED),
        (RouteAReceiveStatus.INVALID_MESSAGE, WebSessionErrorCode.FRAME_RECEIVE_INVALID),
        (RouteAReceiveStatus.SURFACE_LOOKUP_FAILED, WebSessionErrorCode.FRAME_SURFACE_UNAVAILABLE),
        (RouteAReceiveStatus.GPU_IMPORT_FAILED, WebSessionErrorCode.GPU_IMPORT_FAILED),
    ],
)
def test_macos_receive_status_codes_are_classified_before_text(code: int, expected: WebSessionErrorCode) -> None:
    # Prevents macOS Route A receive failures from becoming UNKNOWN when native
    # reports only the numeric receive_status; trigger scope is codes 15-20.
    result = _failure(receive_status=code, message="some opaque native text")
    _assert_classified(result, expected)


@pytest.mark.parametrize(
    "status, expected",
    [
        (RouteAReceiveStatus.UNAVAILABLE, WebSessionErrorCode.FRAME_RECEIVE_UNAVAILABLE),
        (RouteAReceiveStatus.FIRST_FRAME_PENDING, WebSessionErrorCode.FIRST_FRAME_PENDING),
        (RouteAReceiveStatus.MACH_RECEIVE_FAILED, WebSessionErrorCode.FRAME_RECEIVE_FAILED),
        (RouteAReceiveStatus.INVALID_MESSAGE, WebSessionErrorCode.FRAME_RECEIVE_INVALID),
        (RouteAReceiveStatus.SURFACE_LOOKUP_FAILED, WebSessionErrorCode.FRAME_SURFACE_UNAVAILABLE),
        (RouteAReceiveStatus.GPU_IMPORT_FAILED, WebSessionErrorCode.GPU_IMPORT_FAILED),
    ],
)
def test_macos_receive_top_level_status_codes_are_classified(status: int, expected: WebSessionErrorCode) -> None:
    # Guards the PumpSlotFrames path where macOS copies receive failures into
    # the top-level status; maintenance cost is one numeric table.
    result = _failure(status=status, message="some opaque native text")
    _assert_classified(result, expected)
