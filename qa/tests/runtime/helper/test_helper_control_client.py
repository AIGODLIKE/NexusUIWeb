from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from pytest import MonkeyPatch

from nexus_web.cef.commands import request_helper_close_surface, request_helper_status
from nexus_web.cef.control import (
    reset_helper_control_fifo,
)
from nexus_web.cef.protocol import HelperControlCommandKind, global_target
from nexus_web.runtime.helper.control_client import HelperControlClient
from nexus_web.runtime.helper.lifecycle_policy import HelperLifecyclePolicy
from qa.tests.runtime._runtime_fixtures import _helper_paths
from qa.tests.runtime.helper._helper_component_fixtures import (
    _ack_line,
    _control_client,
    _control_dispatcher,
    _launch_config,
    _RecordingControlChannel,
    _surface,
    close_helper_control_anchor,
    open_helper_control_anchor,
)


def test_helper_commands_return_structured_write_failure(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)

    def fail_write(*_args: object, **_kwargs: object) -> None:
        raise OSError("control unavailable")

    monkeypatch.setattr("nexus_web.cef.commands.write_helper_control_line", fail_write)

    result = request_helper_status(_launch_config(helper_paths), sequence=1)

    assert not result.ok
    assert result.failure_code == "write_failed"
    assert result.error == "control unavailable"
    assert result.message == "Nexus UI Web helper status request failed: control unavailable"


def test_helper_commands_return_structured_format_failure(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)

    result = request_helper_close_surface(_launch_config(helper_paths), sequence=1, surface_id="bad id")

    assert not result.ok
    assert result.failure_code == "write_failed"
    assert result.error is not None
    assert result.message.startswith("Nexus UI Web helper close_surface request failed:")


def test_control_client_close_surface_reports_required_ack_timeout(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    close_anchor = open_helper_control_anchor(helper_paths)

    try:
        result = _control_client().close_surface(
            runtime_id="runtime.main",
            config=_launch_config(helper_paths, requires_control_ack=True),
            surface_id="surface.main",
            browser_state_key="runtime/default",
        )
    finally:
        close_helper_control_anchor(close_anchor)

    assert not result.ok
    assert result.failure_code == "ack_timeout"
    assert result.message == "Nexus UI Web helper close_surface ack timed out for surface.main."


def test_control_client_cache_bypassing_reload_requires_positive_ack(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    helper_paths.control_ack_log_path.write_text(
        _ack_line(
            sequence=1,
            target="surface.main",
            kind=HelperControlCommandKind.BROWSER_RELOAD_IGNORE_CACHE,
            code="failed",
            message="reload rejected",
        )
        + "\n",
        encoding="utf-8",
    )
    close_anchor = open_helper_control_anchor(helper_paths)

    try:
        result = _control_client().browser_command(
            config=_launch_config(helper_paths),
            surface_id="surface.main",
            kind=HelperControlCommandKind.BROWSER_RELOAD_IGNORE_CACHE,
        )
    finally:
        close_helper_control_anchor(close_anchor)

    assert not result.ok
    assert result.failure_code == "ack_failed"
    assert result.message == "Nexus UI Web helper browser_reload_ignore_cache failed: reload rejected"


def test_control_client_status_payload_reports_ack_timeout(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    close_anchor = open_helper_control_anchor(helper_paths)

    try:
        result = _control_client().status_payload(config=_launch_config(helper_paths))
    finally:
        close_helper_control_anchor(close_anchor)

    assert result.payload is None
    assert result.message == "Nexus UI Web helper status ack timed out."


def test_control_client_acked_commands_translate_ack_results(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    helper_paths.control_ack_log_path.write_text(
        "\n".join(
            (
                _ack_line(
                    sequence=1,
                    target="surface.main",
                    kind=HelperControlCommandKind.RESIZE_SURFACE,
                    code="failed",
                    message="bad resize",
                ),
                _ack_line(
                    sequence=2,
                    target="surface.main",
                    kind=HelperControlCommandKind.CLOSE_SURFACE,
                    code="failed",
                    message="surface not found",
                ),
                _ack_line(
                    sequence=3,
                    target=global_target(),
                    kind=HelperControlCommandKind.RESET_SURFACES,
                    code="ok",
                    message="surfaces reset",
                ),
            )
        )
        + "\n",
        encoding="utf-8",
    )
    close_anchor = open_helper_control_anchor(helper_paths)
    control = _control_client()
    config = _launch_config(helper_paths, requires_control_ack=True)
    surface = _surface("surface.main")

    try:
        resized = control.resize_surface(
            runtime_id="runtime.main",
            config=config,
            surface=surface,
            browser_state_key="runtime/default",
        )
        closed = control.close_surface(
            runtime_id="runtime.main",
            config=config,
            surface_id=surface.surface_id,
            browser_state_key="runtime/default",
        )
        reset = control.reset_surfaces(config=config)
    finally:
        close_helper_control_anchor(close_anchor)

    assert not resized.ok
    assert resized.message == "Nexus UI Web helper resize failed: bad resize"
    assert resized.failure_code == "ack_failed"
    assert not closed.ok
    assert closed.message == "surface not found"
    assert closed.failure_code == "ack_failed"
    assert reset.ok and reset.target == global_target()


def test_control_dispatcher_create_surface_accepts_global_failure_ack(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    helper_paths.control_ack_log_path.write_text(
        _ack_line(
            sequence=1,
            target=global_target(),
            kind=HelperControlCommandKind.CREATE_SURFACE,
            code="failed",
            message="invalid create_surface",
        )
        + "\n",
        encoding="utf-8",
    )
    close_anchor = open_helper_control_anchor(helper_paths)

    control = _control_dispatcher()
    try:
        result = control.create_surface(
            runtime_id="runtime.main",
            config=_launch_config(helper_paths, requires_control_ack=True),
            surface=_surface("surface.main"),
            browser_state_key="runtime/default",
        )
    finally:
        close_helper_control_anchor(close_anchor)

    assert result.ok
    control.pump_acks(helper_paths=helper_paths, launch_config=_launch_config(helper_paths))
    completion = control.take_create_completion("surface.main")
    assert completion is not None and not completion.ok
    assert completion.message == "invalid create_surface"


def test_control_client_acked_commands_keep_timeout_messages_and_timing(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    close_anchor = open_helper_control_anchor(helper_paths)
    control = _control_client()
    config = _launch_config(helper_paths, requires_control_ack=True)
    surface = _surface("surface.main")

    try:
        results = (
            control.resize_surface(
                runtime_id="runtime.main",
                config=config,
                surface=surface,
                browser_state_key="runtime/default",
            ),
            control.close_surface(
                runtime_id="runtime.main",
                config=config,
                surface_id=surface.surface_id,
                browser_state_key="runtime/default",
            ),
            control.reset_surfaces(config=config),
        )
    finally:
        close_helper_control_anchor(close_anchor)

    assert [item.message for item in results] == [
        "Nexus UI Web helper resize ack timed out for surface.main.",
        "Nexus UI Web helper close_surface ack timed out for surface.main.",
        "Nexus UI Web helper reset_surfaces ack timed out.",
    ]
    assert all(item.failure_code == "ack_timeout" for item in results)
    payloads = [
        cast(Mapping[str, object], json.loads(line))
        for line in helper_paths.timing_log_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [payload["event"] for payload in payloads] == [
        "resize_surface_ack_timeout",
        "close_surface_ack_timeout",
    ]


def test_control_client_close_surface_requires_ack_even_for_legacy_launch_flag(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    close_anchor = open_helper_control_anchor(helper_paths)

    try:
        result = _control_client().close_surface(
            runtime_id="runtime.main",
            config=_launch_config(helper_paths, requires_control_ack=False),
            surface_id="surface.main",
            browser_state_key="runtime/default",
        )
    finally:
        close_helper_control_anchor(close_anchor)

    assert not result.ok
    assert result.failure_code == "ack_timeout"


def test_control_client_reset_surfaces_uses_reset_ack_timeout(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    close_anchor = open_helper_control_anchor(helper_paths)
    policy = HelperLifecyclePolicy(control_ack_timeout_seconds=0.0, reset_ack_timeout_seconds=3.5)
    channel = _RecordingControlChannel(policy=policy)
    control = HelperControlClient(channel=channel, policy=policy)

    try:
        result = control.reset_surfaces(config=_launch_config(helper_paths, requires_control_ack=True))
    finally:
        close_helper_control_anchor(close_anchor)

    assert result.ok
    assert channel.wait_require_ack is True
    assert channel.wait_timeout_seconds == 3.5
