from __future__ import annotations

import pytest

from nexus_web import WebErrorKind
from nexus_web._public_conversion import _build_exact_error_kind_by_code, _web_error_kind_from_code
from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.runtime.webui.protocol_base import WebUIErrorCode

_EXPECTED_SESSION_ERROR_KIND_GROUPS: dict[WebErrorKind, frozenset[WebSessionErrorCode]] = {
    WebErrorKind.ALREADY_EXISTS: frozenset(
        (
            WebSessionErrorCode.DUPLICATE_WINDOW,
            WebSessionErrorCode.WEB_WINDOW_ALREADY_REGISTERED,
        )
    ),
    WebErrorKind.HELPER_FAILED: frozenset(
        (
            WebSessionErrorCode.BROKER_NOT_EXECUTABLE,
            WebSessionErrorCode.CRASHED,
            WebSessionErrorCode.EXITED,
            WebSessionErrorCode.FRAME_RECEIVE_FAILED,
            WebSessionErrorCode.FRAME_RECEIVE_INVALID,
            WebSessionErrorCode.FRAME_RECEIVE_UNAVAILABLE,
            WebSessionErrorCode.HELPER_CLOSED,
            WebSessionErrorCode.LAUNCHCTL_FAILED,
            WebSessionErrorCode.LAUNCHCTL_USER_UNAVAILABLE,
            WebSessionErrorCode.PLIST_WRITE_FAILED,
            WebSessionErrorCode.RESTART_LIMITED,
            WebSessionErrorCode.ROUTE_A_SLOT_START_FAILED,
            WebSessionErrorCode.SLOT_INDEX_INVALID,
            WebSessionErrorCode.SLOT_STATE_ERROR,
            WebSessionErrorCode.START_FAILED,
            WebSessionErrorCode.STARTING,
            WebSessionErrorCode.STOPPED,
            WebSessionErrorCode.STOPPING,
            WebSessionErrorCode.WEB_WINDOW_DISPOSE_FAILED,
            WebSessionErrorCode.WEB_WINDOW_OPEN_FAILED,
        )
    ),
    WebErrorKind.INTERNAL_ERROR: frozenset(
        (
            WebSessionErrorCode.BROWSER_SESSION_MISMATCH,
            WebSessionErrorCode.CLOSED_SESSION_GEOMETRY,
            WebSessionErrorCode.CLOSED_SESSION_INTERACTION_SNAPSHOT,
            WebSessionErrorCode.NATIVE_BRIDGE_PREPARING,
            WebSessionErrorCode.SOURCE_PLAN_MISMATCH,
            WebSessionErrorCode.SYMBOLS_NOT_APPLICABLE,
            WebSessionErrorCode.VISIBLE_SESSION_NOT_ACTIVE,
        )
    ),
    WebErrorKind.INVALID_INPUT: frozenset(
        (
            WebSessionErrorCode.INVALID_BROWSER_STATE,
            WebSessionErrorCode.INVALID_BROWSER_STATE_KEY,
            WebSessionErrorCode.INVALID_DEV_SERVER_URL,
            WebSessionErrorCode.INVALID_DRAW_RECT,
            WebSessionErrorCode.INVALID_HTML_META,
            WebSessionErrorCode.INVALID_LOCAL_APP,
            WebSessionErrorCode.INVALID_LOCAL_RESOURCE,
            WebSessionErrorCode.INVALID_PERMISSION,
            WebSessionErrorCode.INVALID_REMOTE_PAGE_URL,
            WebSessionErrorCode.INVALID_RESOURCE_ROOT,
            WebSessionErrorCode.INVALID_SESSION_REQUEST,
            WebSessionErrorCode.INVALID_SIZE,
            WebSessionErrorCode.INVALID_WEB_WINDOW_AREA_KEY,
            WebSessionErrorCode.INVALID_WEB_WINDOW_CONTAINER,
            WebSessionErrorCode.INVALID_WEB_WINDOW_PLAN,
            WebSessionErrorCode.INVALID_WEB_WINDOW_RECORD,
            WebSessionErrorCode.INVALID_WINDOW_KEY,
            WebSessionErrorCode.INVALID_WINDOW_PLACEMENT,
            WebSessionErrorCode.LOCAL_RESOURCE_NOT_FILE,
            WebSessionErrorCode.LOCAL_RESOURCE_OUTSIDE_ROOT,
            WebSessionErrorCode.UNSUPPORTED_APP_TYPE,
            WebSessionErrorCode.UNSUPPORTED_LOCAL_RESOURCE_SCHEME,
            WebSessionErrorCode.UNSUPPORTED_SOURCE_KIND,
        )
    ),
    WebErrorKind.NAVIGATION_BLOCKED: frozenset(
        (
            WebSessionErrorCode.DEV_SERVER_NOT_LOOPBACK,
            WebSessionErrorCode.INVALID_NAVIGATION_URL,
            WebSessionErrorCode.INVALID_REMOTE_URL,
            WebSessionErrorCode.REMOTE_HTTPS_LOOPBACK,
            WebSessionErrorCode.UNSUPPORTED_REMOTE_SCHEME,
        )
    ),
    WebErrorKind.NOT_FOUND: frozenset(
        (
            WebSessionErrorCode.LOCAL_RESOURCE_MISSING,
            WebSessionErrorCode.MISSING_LOCAL_ROOT,
            WebSessionErrorCode.MISSING_RESOURCE_ROOT,
            WebSessionErrorCode.RESOURCE_ROOT_MISSING,
            WebSessionErrorCode.RESOURCE_ROOT_NOT_DIRECTORY,
            WebSessionErrorCode.RESOURCE_ROOT_NOT_REGISTERED,
            WebSessionErrorCode.TARGET_SESSION_NOT_FOUND,
            WebSessionErrorCode.WEB_WINDOW_NOT_REGISTERED,
            WebSessionErrorCode.WEB_WINDOW_SESSION_MISSING,
        )
    ),
    WebErrorKind.PERMISSION_DENIED: frozenset(
        (
            WebSessionErrorCode.RESOURCE_ROOT_PLUGIN_MISMATCH,
            WebSessionErrorCode.WEB_WINDOW_CLIENT_MISMATCH,
        )
    ),
    WebErrorKind.RENDER_FAILED: frozenset(
        (
            WebSessionErrorCode.FIRST_FRAME_PENDING,
            WebSessionErrorCode.FIRST_FRAME_TIMEOUT,
            WebSessionErrorCode.FRAME_FILE_UNAVAILABLE,
            WebSessionErrorCode.FRAME_SURFACE_UNAVAILABLE,
            WebSessionErrorCode.GEOMETRY_UPDATE_FAILED,
            WebSessionErrorCode.GPU_COPY_FAILED,
            WebSessionErrorCode.GPU_DRAW_FAILED,
            WebSessionErrorCode.GPU_IMPORT_FAILED,
            WebSessionErrorCode.NO_FRAMEBUFFER,
            WebSessionErrorCode.NO_GPU_CONTEXT,
            WebSessionErrorCode.UNKNOWN_DRAW_FAILURE,
        )
    ),
    WebErrorKind.RESOURCE_EXHAUSTED: frozenset(
        (
            WebSessionErrorCode.REFRESH_BUDGET_EXCEEDED,
            WebSessionErrorCode.RESOURCE_BUDGET_EXCEEDED,
            WebSessionErrorCode.SLOT_LIMIT_REACHED,
        )
    ),
    WebErrorKind.RUNTIME_INCOMPATIBLE: frozenset(
        (
            WebSessionErrorCode.CORRUPT,
            WebSessionErrorCode.INCOMPATIBLE,
            WebSessionErrorCode.MANIFEST_INVALID,
            WebSessionErrorCode.NATIVE_BRIDGE_ABI_MISMATCH,
            WebSessionErrorCode.NATIVE_BRIDGE_GPU_BACKEND_UNSUPPORTED,
            WebSessionErrorCode.NATIVE_BRIDGE_INVALID_METADATA,
            WebSessionErrorCode.NATIVE_BRIDGE_LOAD_FAILED,
            WebSessionErrorCode.NATIVE_BRIDGE_NOT_READY,
            WebSessionErrorCode.NATIVE_BRIDGE_PATH_INVALID,
            WebSessionErrorCode.NATIVE_BRIDGE_STRUCT_SIZE_MISMATCH,
            WebSessionErrorCode.NATIVE_BRIDGE_SYMBOL_CONFIG_FAILED,
            WebSessionErrorCode.NATIVE_BRIDGE_SYMBOL_CONFIG_MISSING,
            WebSessionErrorCode.NATIVE_BRIDGE_SYMBOL_MISSING,
            WebSessionErrorCode.PLATFORM_MISMATCH,
            WebSessionErrorCode.PLATFORM_UNSUPPORTED,
            WebSessionErrorCode.RUNTIME_DATA_PATH_ERROR,
            WebSessionErrorCode.STALE_BRIDGE_SYMBOLS,
            WebSessionErrorCode.SYMBOL_BLENDER_EXE_NOT_FOUND,
            WebSessionErrorCode.SYMBOL_CACHE_INVALID,
            WebSessionErrorCode.SYMBOL_CACHE_WRITE_FAILED,
            WebSessionErrorCode.SYMBOL_CONFIG_INVALID,
            WebSessionErrorCode.SYMBOL_EXTRACTOR_FAILED,
            WebSessionErrorCode.SYMBOL_EXTRACTOR_INVALID_JSON,
            WebSessionErrorCode.SYMBOL_EXTRACTOR_MISSING,
            WebSessionErrorCode.SYMBOL_EXTRACTOR_STAGE_FAILED,
            WebSessionErrorCode.SYMBOL_EXTRACTOR_START_FAILED,
            WebSessionErrorCode.SYMBOL_EXTRACTOR_TIMEOUT,
            WebSessionErrorCode.SYMBOL_PDB_IDENTITY_MISSING,
            WebSessionErrorCode.SYMBOL_PDB_MISMATCH,
            WebSessionErrorCode.SYMBOL_PDB_MISSING,
            WebSessionErrorCode.SYMBOL_REQUIRED_CONSTANT_AMBIGUOUS,
            WebSessionErrorCode.SYMBOL_REQUIRED_CONSTANT_ENUM_MISSING,
            WebSessionErrorCode.SYMBOL_REQUIRED_CONSTANT_FUNCTION_MISSING,
            WebSessionErrorCode.SYMBOL_REQUIRED_CONSTANT_MEMBER_MISSING,
            WebSessionErrorCode.SYMBOL_REQUIRED_CONSTANT_MISSING,
            WebSessionErrorCode.SYMBOL_REQUIRED_CONSTANT_PARAM_MISSING,
            WebSessionErrorCode.SYMBOL_REQUIRED_CONSTANT_TYPE_MISSING,
            WebSessionErrorCode.SYMBOL_REQUIRED_OFFSET_AMBIGUOUS,
            WebSessionErrorCode.SYMBOL_REQUIRED_OFFSET_MISSING,
            WebSessionErrorCode.SYMBOL_REQUIRED_SYMBOL_AMBIGUOUS,
            WebSessionErrorCode.SYMBOL_REQUIRED_SYMBOL_MISSING,
            WebSessionErrorCode.SYMBOL_RESOLUTION_FAILED,
            WebSessionErrorCode.SYMBOL_RESOLUTION_IN_PROGRESS,
            WebSessionErrorCode.TEXTURE_FORMAT_UNSUPPORTED,
            WebSessionErrorCode.UPGRADE_REQUIRED,
        )
    ),
    WebErrorKind.RUNTIME_MISSING: frozenset(
        (
            WebSessionErrorCode.BROKER_MISSING,
            WebSessionErrorCode.DOWNLOAD_REQUIRED,
            WebSessionErrorCode.HELPER_UNAVAILABLE,
            WebSessionErrorCode.MANIFEST_MISSING,
            WebSessionErrorCode.MISSING,
            WebSessionErrorCode.NATIVE_BRIDGE_MISSING,
            WebSessionErrorCode.PACKAGE_PATH_MISSING,
        )
    ),
}
_EXPECTED_SESSION_ERROR_KIND_BY_CODE = {
    code: kind for kind, codes in _EXPECTED_SESSION_ERROR_KIND_GROUPS.items() for code in codes
}
_EXPECTED_WEBUI_ERROR_KIND_BY_CODE: dict[WebUIErrorCode, WebErrorKind] = {
    WebUIErrorCode.ACTION_NOT_FOUND: WebErrorKind.NOT_FOUND,
    WebUIErrorCode.BRIDGE_NOT_READY: WebErrorKind.NOT_FOUND,
    WebUIErrorCode.CANCELLED: WebErrorKind.INTERNAL_ERROR,
    WebUIErrorCode.DUPLICATE_REGISTRATION: WebErrorKind.ALREADY_EXISTS,
    WebUIErrorCode.HANDLER_FAILED: WebErrorKind.INTERNAL_ERROR,
    WebUIErrorCode.INTERNAL_ERROR: WebErrorKind.INTERNAL_ERROR,
    WebUIErrorCode.INTERACTION_CONFLICT: WebErrorKind.ALREADY_EXISTS,
    WebUIErrorCode.INTERACTION_NOT_ACTIVE: WebErrorKind.NOT_FOUND,
    WebUIErrorCode.INTERACTION_STALE: WebErrorKind.INTERNAL_ERROR,
    WebUIErrorCode.INVALID_MESSAGE: WebErrorKind.INVALID_INPUT,
    WebUIErrorCode.INVALID_PARAMS: WebErrorKind.INVALID_INPUT,
    WebUIErrorCode.INVALID_QUERY: WebErrorKind.INVALID_INPUT,
    WebUIErrorCode.ORIGIN_NOT_ALLOWED: WebErrorKind.PERMISSION_DENIED,
    WebUIErrorCode.PAYLOAD_TOO_LARGE: WebErrorKind.INVALID_INPUT,
    WebUIErrorCode.PERMISSION_DENIED: WebErrorKind.PERMISSION_DENIED,
    WebUIErrorCode.PROVIDER_FAILED: WebErrorKind.INTERNAL_ERROR,
    WebUIErrorCode.QUERY_TOO_EXPENSIVE: WebErrorKind.RESOURCE_EXHAUSTED,
    WebUIErrorCode.RATE_LIMITED: WebErrorKind.RESOURCE_EXHAUSTED,
    WebUIErrorCode.RESOURCE_NOT_AVAILABLE: WebErrorKind.NOT_FOUND,
    WebUIErrorCode.RESYNC_REQUIRED: WebErrorKind.INTERNAL_ERROR,
    WebUIErrorCode.SERIALIZATION_FAILED: WebErrorKind.INVALID_INPUT,
    WebUIErrorCode.SESSION_CLOSED: WebErrorKind.NOT_FOUND,
    WebUIErrorCode.SOURCE_NOT_ALLOWED: WebErrorKind.PERMISSION_DENIED,
    WebUIErrorCode.STATE_NOT_FOUND: WebErrorKind.NOT_FOUND,
    WebUIErrorCode.SUBSCRIPTION_NOT_FOUND: WebErrorKind.NOT_FOUND,
    WebUIErrorCode.TIMEOUT: WebErrorKind.HELPER_FAILED,
    WebUIErrorCode.TRANSPORT_FAILED: WebErrorKind.HELPER_FAILED,
    WebUIErrorCode.UNSUPPORTED_FEATURE: WebErrorKind.RUNTIME_INCOMPATIBLE,
}


def test_public_error_kind_maps_all_session_error_codes() -> None:
    assert len(WebErrorKind) == 11
    assert frozenset(_EXPECTED_SESSION_ERROR_KIND_BY_CODE) == frozenset(WebSessionErrorCode)
    for code in WebSessionErrorCode:
        assert _web_error_kind_from_code(code) is _EXPECTED_SESSION_ERROR_KIND_BY_CODE[code]


def test_public_error_kind_internal_error_allowlist_is_explicit() -> None:
    internal_codes = frozenset(
        code for code in WebSessionErrorCode if _web_error_kind_from_code(code) is WebErrorKind.INTERNAL_ERROR
    )
    assert internal_codes == _EXPECTED_SESSION_ERROR_KIND_GROUPS[WebErrorKind.INTERNAL_ERROR]


def test_public_error_kind_maps_all_webui_wire_error_codes() -> None:
    assert frozenset(_EXPECTED_WEBUI_ERROR_KIND_BY_CODE) == frozenset(WebUIErrorCode)
    for code in WebUIErrorCode:
        assert _web_error_kind_from_code(code) is _EXPECTED_WEBUI_ERROR_KIND_BY_CODE[code]


@pytest.mark.parametrize("kind", list(WebErrorKind))
def test_public_error_kind_mapping_accepts_public_kind_values(kind: WebErrorKind) -> None:
    assert _web_error_kind_from_code(kind) is kind
    assert _web_error_kind_from_code(kind.value) is kind


def test_public_error_kind_mapping_rejects_duplicate_explicit_codes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("nexus_web._public_conversion._NOT_FOUND_CODES", frozenset({"duplicate"}))
    monkeypatch.setattr("nexus_web._public_conversion._RUNTIME_MISSING_CODES", frozenset({"duplicate"}))

    with pytest.raises(RuntimeError, match="Duplicate public Web error kind mapping: duplicate"):
        _build_exact_error_kind_by_code()
