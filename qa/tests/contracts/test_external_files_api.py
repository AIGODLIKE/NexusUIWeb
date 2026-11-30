from __future__ import annotations

from pathlib import Path

import pytest

from nexus_web import WebOperationError, web
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.window import WebExternalFilesSpec
from nexus_web.host.window.session_plan import plan_web_window_session


def _write_page(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text("<html></html>", encoding="utf-8")


def test_external_files_public_helper_normalizes_policy() -> None:
    policy = web.external_files(
        accept=("IMAGE/PNG; charset=utf-8", " image/svg+xml "),
        gestures=("drop",),
        max_files=3,
        max_file_bytes=1024,
        max_batch_bytes=4096,
    )

    assert policy == WebExternalFilesSpec(
        accept=("image/png", "image/svg+xml"),
        gestures=("drop",),
        max_files=3,
        max_file_bytes=1024,
        max_batch_bytes=4096,
    )


def test_external_files_public_helper_rejects_invalid_policy() -> None:
    with pytest.raises(WebOperationError, match="non-empty tuple"):
        web.external_files(accept=())
    with pytest.raises(WebOperationError, match="'drop' or 'paste'"):
        web.external_files(gestures=("hover",))  # type: ignore[arg-type]
    with pytest.raises(WebOperationError, match="greater than or equal"):
        web.external_files(max_file_bytes=8, max_batch_bytes=7)


def test_external_files_policy_requires_explicit_declaration(tmp_path: Path) -> None:
    _write_page(tmp_path)
    policy = web.external_files()

    spec = web.window(
        web.local_app("index.html"),
        size=web.window_size((100, 80)),
        external_files=policy,
    )
    plan = plan_web_window_session(
        plugin_id="plugin.external_files_policy",
        client_key="client.external_files_policy",
        window_key="trusted-local",
        spec=spec,
        default_root=tmp_path,
    )

    assert plan.record.external_files == policy


def test_external_files_policy_dataclass_is_normalized_at_session_plan(tmp_path: Path) -> None:
    _write_page(tmp_path)
    spec = web.window(
        web.local_app("index.html"),
        size=web.window_size((100, 80)),
        external_files=WebExternalFilesSpec(
            accept=(" IMAGE/PNG; charset=utf-8 ", "image/png"),
            gestures=("drop", "drop"),
        ),
    )

    plan = plan_web_window_session(
        plugin_id="plugin.external_files_policy",
        client_key="client.external_files_policy",
        window_key="normalized-policy",
        spec=spec,
        default_root=tmp_path,
    )

    assert plan.record.external_files == WebExternalFilesSpec(accept=("image/png",), gestures=("drop",))


def test_external_files_policy_dataclass_is_rejected_at_session_plan(tmp_path: Path) -> None:
    _write_page(tmp_path)
    spec = web.window(
        web.local_app("index.html"),
        size=web.window_size((100, 80)),
        external_files=WebExternalFilesSpec(gestures=("hover",)),  # type: ignore[arg-type]
    )

    with pytest.raises(WebSessionError) as error:
        plan_web_window_session(
            plugin_id="plugin.external_files_policy",
            client_key="client.external_files_policy",
            window_key="invalid-policy",
            spec=spec,
            default_root=tmp_path,
        )

    assert error.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST


def test_external_files_policy_is_local_app_only() -> None:
    spec = web.window(
        web.remote_page("https://example.test/index.html"),
        size=web.window_size((100, 80)),
        external_files=web.external_files(),
    )

    with pytest.raises(WebSessionError) as error:
        plan_web_window_session(
            plugin_id="plugin.external_files_remote",
            client_key="client.external_files_remote",
            window_key="main",
            spec=spec,
        )
    assert error.value.code is WebSessionErrorCode.INVALID_PERMISSION
