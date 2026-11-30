from __future__ import annotations

from typing import cast

import pytest

from nexus_web.contracts.browser import WebBrowserOperation, WebBrowserOperationKind
from nexus_web.contracts.errors import WebSessionError


def test_browser_operation_normalizes_target_text() -> None:
    operation = WebBrowserOperation(
        plugin_id=" plugin.test ",
        window_key=" main ",
        kind=WebBrowserOperationKind.STATE,
    )

    assert operation.plugin_id == "plugin.test"
    assert operation.window_key == "main"


def test_browser_operation_rejects_missing_navigate_url() -> None:
    with pytest.raises(WebSessionError) as exc_info:
        WebBrowserOperation(
            plugin_id="plugin.test",
            window_key="main",
            kind=WebBrowserOperationKind.NAVIGATE,
        )

    assert exc_info.value.code == "invalid_navigation_url"


def test_browser_operation_rejects_url_for_non_navigate() -> None:
    with pytest.raises(WebSessionError) as exc_info:
        WebBrowserOperation(
            plugin_id="plugin.test",
            window_key="main",
            kind=WebBrowserOperationKind.RELOAD,
            url="https://example.com",
        )

    assert exc_info.value.code == "invalid_navigation_url"


def test_browser_operation_rejects_unknown_kind() -> None:
    with pytest.raises(WebSessionError) as exc_info:
        WebBrowserOperation(
            plugin_id="plugin.test",
            window_key="main",
            kind=cast(WebBrowserOperationKind, "missing"),
        )

    assert exc_info.value.code == "invalid_session_request"


def test_browser_operation_accepts_all_browser_kinds() -> None:
    operations = tuple(
        WebBrowserOperation(
            plugin_id="plugin.test",
            window_key="main",
            kind=kind,
            url="https://example.com" if kind == WebBrowserOperationKind.NAVIGATE else None,
        )
        for kind in WebBrowserOperationKind
    )

    assert tuple(operation.kind for operation in operations) == tuple(WebBrowserOperationKind)
