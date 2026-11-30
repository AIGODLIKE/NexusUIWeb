from __future__ import annotations

import pytest

from nexus_web.contracts.availability import (
    WebHelperStatus,
    WebRuntimePackageStatus,
)
from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.native.bridge_load_types import NativeBridgeLoadErrorCode
from nexus_web.runtime.session.error_codes import (
    FRAME_BROKER_SESSION_ERROR_CODES,
    first_frame_timeout_session_error_code,
    frame_broker_session_error_code,
    helper_status_session_error_code,
    native_bridge_session_error_code,
    runtime_package_session_error_code,
    symbol_resolution_session_error_code,
)

_FRAME_BROKER_ERROR_STATUSES: tuple[WebSessionErrorCode, ...] = (
    WebSessionErrorCode.PACKAGE_PATH_MISSING,
    WebSessionErrorCode.BROKER_MISSING,
    WebSessionErrorCode.BROKER_NOT_EXECUTABLE,
    WebSessionErrorCode.PLIST_WRITE_FAILED,
    WebSessionErrorCode.LAUNCHCTL_USER_UNAVAILABLE,
    WebSessionErrorCode.LAUNCHCTL_FAILED,
)


@pytest.mark.parametrize("status", [status for status in WebHelperStatus if status is not WebHelperStatus.RUNNING])
def test_helper_status_maps_to_session_error_code(status: WebHelperStatus) -> None:
    assert helper_status_session_error_code(status).value == status.value


@pytest.mark.parametrize(
    "status", [status for status in WebRuntimePackageStatus if status is not WebRuntimePackageStatus.AVAILABLE]
)
def test_runtime_package_status_maps_to_session_error_code(status: WebRuntimePackageStatus) -> None:
    assert runtime_package_session_error_code(status).value == status.value


@pytest.mark.parametrize("code", list(NativeBridgeLoadErrorCode))
def test_native_bridge_error_maps_to_session_error_code(code: NativeBridgeLoadErrorCode) -> None:
    assert native_bridge_session_error_code(code).value == code.value


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        (WebSessionErrorCode.FIRST_FRAME_PENDING, WebSessionErrorCode.FIRST_FRAME_TIMEOUT),
        (WebSessionErrorCode.FRAME_FILE_UNAVAILABLE, WebSessionErrorCode.FIRST_FRAME_TIMEOUT),
        (WebSessionErrorCode.NO_GPU_CONTEXT, WebSessionErrorCode.NO_GPU_CONTEXT),
        (WebSessionErrorCode.UNKNOWN_DRAW_FAILURE, WebSessionErrorCode.UNKNOWN_DRAW_FAILURE),
        (None, WebSessionErrorCode.FIRST_FRAME_TIMEOUT),
    ],
)
def test_first_frame_timeout_uses_registered_session_error_code(
    category: WebSessionErrorCode | None, expected: WebSessionErrorCode
) -> None:
    assert first_frame_timeout_session_error_code(category) is expected


@pytest.mark.parametrize("status", _FRAME_BROKER_ERROR_STATUSES)
def test_frame_broker_status_maps_to_session_error_code(status: WebSessionErrorCode) -> None:
    assert frame_broker_session_error_code(status) is status


def test_frame_broker_error_status_source_matches_expected_failures() -> None:
    assert FRAME_BROKER_SESSION_ERROR_CODES == frozenset(_FRAME_BROKER_ERROR_STATUSES)


@pytest.mark.parametrize("status", [WebSessionErrorCode.CRASHED, "not_required", "unknown_frame_broker_status"])
def test_frame_broker_status_rejects_non_frame_broker_failures(status: WebSessionErrorCode | str) -> None:
    with pytest.raises(KeyError):
        frame_broker_session_error_code(status)


def test_symbol_resolution_error_maps_registered_code_by_value() -> None:
    assert symbol_resolution_session_error_code("symbol_pdb_missing") is WebSessionErrorCode.SYMBOL_PDB_MISSING


@pytest.mark.parametrize("code", [code.value for code in WebSessionErrorCode if code.value.startswith("symbol_")])
def test_symbol_resolution_error_accepts_registered_symbol_codes(code: str) -> None:
    assert symbol_resolution_session_error_code(code).value == code


def test_symbol_resolution_error_defaults_to_symbol_config_failure() -> None:
    assert symbol_resolution_session_error_code(None) is WebSessionErrorCode.NATIVE_BRIDGE_SYMBOL_CONFIG_FAILED
