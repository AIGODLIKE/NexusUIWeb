"""macOS native bridge source invariants."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.native.bridge_contract import RouteAImportStatus, RouteAReceiveStatus, RouteAStatus
from nexus_web.runtime.session.surface.diagnostics import (
    ROUTE_A_RECEIVE_STATUS_CODE_CATEGORY,
    ROUTE_A_STATUS_CODE_CATEGORY,
    classify_draw_failure_code,
)
from qa.tests._paths import REPO_ROOT
from qa.tests.runtime._runtime_fixtures import _draw_result

_REPO_ROOT = REPO_ROOT
_MACOS_BRIDGE_SOURCE = _REPO_ROOT / "nexus_web/native/src/macos/nexus_web_bridge_macos.mm"
_EXPECTED_ROUTE_A_RECEIVE_STATUS_CODE_CATEGORY = {
    RouteAReceiveStatus.UNAVAILABLE: WebSessionErrorCode.FRAME_RECEIVE_UNAVAILABLE,
    RouteAReceiveStatus.FIRST_FRAME_PENDING: WebSessionErrorCode.FIRST_FRAME_PENDING,
    RouteAReceiveStatus.MACH_RECEIVE_FAILED: WebSessionErrorCode.FRAME_RECEIVE_FAILED,
    RouteAReceiveStatus.INVALID_MESSAGE: WebSessionErrorCode.FRAME_RECEIVE_INVALID,
    RouteAReceiveStatus.SURFACE_LOOKUP_FAILED: WebSessionErrorCode.FRAME_SURFACE_UNAVAILABLE,
    RouteAReceiveStatus.GPU_IMPORT_FAILED: WebSessionErrorCode.GPU_IMPORT_FAILED,
}
_EXPECTED_ROUTE_A_STATUS_CODE_CATEGORY = {
    RouteAStatus.STALE_BRIDGE_SYMBOLS: WebSessionErrorCode.STALE_BRIDGE_SYMBOLS,
    RouteAStatus.NO_GPU_CONTEXT: WebSessionErrorCode.NO_GPU_CONTEXT,
    RouteAStatus.NO_FRAMEBUFFER: WebSessionErrorCode.NO_FRAMEBUFFER,
    RouteAStatus.INVALID_DRAW_RECT: WebSessionErrorCode.INVALID_DRAW_RECT,
    RouteAStatus.FIRST_FRAME_PENDING: WebSessionErrorCode.FIRST_FRAME_PENDING,
    RouteAStatus.DRAW_RESOURCE_SETUP_FAILED: WebSessionErrorCode.GPU_DRAW_FAILED,
    RouteAStatus.SLOT_INDEX_INVALID: WebSessionErrorCode.SLOT_INDEX_INVALID,
}
_ROUTE_A_IMPORT_STATUS_CODES = tuple(status for status in RouteAImportStatus if status != RouteAImportStatus.OK)


def _macos_bridge_source() -> str:
    return _MACOS_BRIDGE_SOURCE.read_text(encoding="utf-8")


def _has_result_assignment_symbol(source: str, field: str, symbol: str) -> bool:
    return re.search(rf"result->{field}\s*=\s*[^;]*\b{re.escape(symbol)}\b[^;]*;", source) is not None


def _route_a_status_c_name(status: RouteAStatus) -> str:
    return f"NEXUS_WEB_ROUTE_A_STATUS_{status.name}"


def _route_a_receive_status_c_name(status: RouteAReceiveStatus) -> str:
    return f"NEXUS_WEB_ROUTE_A_RECEIVE_STATUS_{status.name}"


def _route_a_import_status_c_name(status: RouteAImportStatus) -> str:
    return f"NEXUS_WEB_ROUTE_A_IMPORT_STATUS_{status.name}"


def test_route_a_status_category_source_matches_expected_failures() -> None:
    assert ROUTE_A_STATUS_CODE_CATEGORY == _EXPECTED_ROUTE_A_STATUS_CODE_CATEGORY
    assert ROUTE_A_RECEIVE_STATUS_CODE_CATEGORY == _EXPECTED_ROUTE_A_RECEIVE_STATUS_CODE_CATEGORY


@pytest.mark.parametrize(("code", "expected"), tuple(_EXPECTED_ROUTE_A_RECEIVE_STATUS_CODE_CATEGORY.items()))
def test_macos_route_a_receive_codes_are_in_python_classifier(
    code: RouteAReceiveStatus, expected: WebSessionErrorCode
) -> None:
    # Prevents native/Python drift in macOS Route A numeric receive failures;
    # maintenance is limited to this stable six-code ABI list.
    source = _macos_bridge_source()

    assert _has_result_assignment_symbol(source, "receive_status", _route_a_receive_status_c_name(code))
    assert classify_draw_failure_code(replace(_draw_result(), ok=False, receive_status=int(code))) is expected


@pytest.mark.parametrize(("code", "expected"), tuple(_EXPECTED_ROUTE_A_STATUS_CODE_CATEGORY.items()))
def test_macos_route_a_top_level_status_codes_are_in_python_classifier(
    code: RouteAStatus, expected: WebSessionErrorCode
) -> None:
    source = _macos_bridge_source()

    assert _has_result_assignment_symbol(source, "status", _route_a_status_c_name(code))
    assert classify_draw_failure_code(replace(_draw_result(), ok=False, status=int(code))) is expected


@pytest.mark.parametrize("code", _ROUTE_A_IMPORT_STATUS_CODES)
def test_macos_route_a_import_status_codes_are_in_python_classifier(code: RouteAImportStatus) -> None:
    source = _macos_bridge_source()

    assert _has_result_assignment_symbol(source, "import_status", _route_a_import_status_c_name(code))
    assert (
        classify_draw_failure_code(replace(_draw_result(), ok=False, import_status=int(code)))
        is WebSessionErrorCode.GPU_IMPORT_FAILED
    )


def test_macos_slot_terminal_status_waits_for_local_gpu_cleanup() -> None:
    source = _macos_bridge_source()
    stop_source = source.split("int StopRouteASlot", maxsplit=1)[1].split(
        "void DrainPendingSlotTexturesInActiveContext",
        maxsplit=1,
    )[0]

    pending_check = stop_source.index("slot.broker.operation_pending || slot.texture_release_pending")
    terminal_check = stop_source.index("slot.broker.operation_terminal")
    assert pending_check < terminal_check


def test_macos_bridge_shutdown_prioritizes_pending_cleanup_and_resets_terminal_runtime() -> None:
    source = _macos_bridge_source()
    stop_all_source = source.split("static int BridgeSlotsStopAll", maxsplit=1)[1].split(
        "static int BridgeShutdown",
        maxsplit=1,
    )[0]
    shutdown_source = source.split("static int BridgeShutdown", maxsplit=1)[1].split(
        "namespace {",
        maxsplit=1,
    )[0]

    assert stop_all_source.index("if (pending)") < stop_all_source.index("return terminal ?")
    assert shutdown_source.index("HasPendingGpuResourceDrain()") < shutdown_source.index("g_broker_runtime.Reset()")
    assert "aggregate != NEXUS_WEB_BRIDGE_TEARDOWN_PENDING" in shutdown_source
