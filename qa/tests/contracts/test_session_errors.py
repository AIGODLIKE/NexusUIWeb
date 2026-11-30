from __future__ import annotations

import pytest

from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode


def test_web_session_error_coerces_known_code_to_enum() -> None:
    exc = WebSessionError("invalid_session_request", "bad request")

    assert exc.code is WebSessionErrorCode.INVALID_SESSION_REQUEST
    assert str(exc.code) == "invalid_session_request"


def test_web_session_error_rejects_unknown_code() -> None:
    with pytest.raises(ValueError, match="unknown Web session error code"):
        WebSessionError("not_a_real_code", "bad request")
