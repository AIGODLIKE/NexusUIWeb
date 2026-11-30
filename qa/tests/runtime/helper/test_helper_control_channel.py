from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from nexus_web.cef.protocol import HelperControlCommandKind, format_ack_line, global_target
from nexus_web.runtime.helper.control_channel import HelperAckTiming
from nexus_web.runtime.helper.event_readback import HelperEventReadback
from qa.tests.runtime._runtime_fixtures import _helper_paths
from qa.tests.runtime.helper._helper_component_fixtures import (
    _control_channel,
    _launch_config,
)


def test_control_channel_sequence_is_independent_from_surface_readback_resets() -> None:
    channel = _control_channel()
    readback = HelperEventReadback()

    first = channel.next_sequence()
    readback.reset()
    second = channel.next_sequence()
    readback.reset()
    third = channel.next_sequence()

    assert (first, second, third) == (1, 2, 3)


def test_control_channel_ack_fallback_only_when_ack_is_optional_and_unrequired(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _launch_config(helper_paths, requires_control_ack=False)
    channel = _control_channel()
    sequence = channel.next_sequence()

    ack = channel.wait_for_ack(
        helper_paths=helper_paths,
        launch_config=config,
        sequence=sequence,
        kind=HelperControlCommandKind.CREATE_SURFACE,
        accepted_targets=(global_target(), "surface.main"),
        timeout_seconds=0.0,
    )
    required_ack = channel.wait_for_ack(
        helper_paths=helper_paths,
        launch_config=config,
        sequence=channel.next_sequence(),
        kind=HelperControlCommandKind.CREATE_SURFACE,
        accepted_targets=(global_target(), "surface.main"),
        require_ack=True,
        timeout_seconds=0.0,
    )
    configured_ack = channel.wait_for_ack(
        helper_paths=helper_paths,
        launch_config=_launch_config(helper_paths, requires_control_ack=True),
        sequence=channel.next_sequence(),
        kind=HelperControlCommandKind.CREATE_SURFACE,
        accepted_targets=(global_target(), "surface.main"),
        timeout_seconds=0.0,
    )

    assert ack is not None
    assert ack.sequence == sequence
    assert ack.target == global_target()
    assert ack.kind == HelperControlCommandKind.CREATE_SURFACE
    assert ack.ok
    assert ack.message == "Nexus UI Web helper create_surface requested."
    assert required_ack is None
    assert configured_ack is None


def test_control_channel_ack_wait_filters_sequence_kind_and_target(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    ack_path = helper_paths.control_ack_log_path
    ack_path.write_text(
        "\n".join(
            (
                format_ack_line(
                    sequence=7,
                    target="surface.other",
                    kind=HelperControlCommandKind.RESIZE_SURFACE,
                    code="ok",
                    message="wrong target",
                ),
                format_ack_line(
                    sequence=7,
                    target="surface.main",
                    kind=HelperControlCommandKind.STATUS,
                    code="ok",
                    message="wrong kind",
                ),
                format_ack_line(
                    sequence=7,
                    target="surface.main",
                    kind=HelperControlCommandKind.RESIZE_SURFACE,
                    code="ok",
                    message="matched",
                ),
                format_ack_line(
                    sequence=8,
                    target="surface.main",
                    kind=HelperControlCommandKind.RESIZE_SURFACE,
                    code="ok",
                    message="wrong sequence",
                ),
            )
        )
        + "\n",
        encoding="utf-8",
    )
    channel = _control_channel()

    ack = channel.wait_for_ack(
        helper_paths=helper_paths,
        launch_config=_launch_config(helper_paths),
        sequence=7,
        kind=HelperControlCommandKind.RESIZE_SURFACE,
        accepted_targets=("surface.main",),
        require_ack=True,
        timeout_seconds=0.0,
    )
    diagnostic_acks = channel.read_acks(
        helper_paths,
        after_sequence=6,
        surface_id="surface.main",
        kind=HelperControlCommandKind.RESIZE_SURFACE,
    )

    assert ack is not None
    assert ack.message == "matched"
    assert [item.message for item in diagnostic_acks] == ["matched", "wrong sequence"]


def test_control_channel_ack_timing_uses_runtime_and_fallback_keys(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    channel = _control_channel()

    channel.write_ack_timing(
        helper_paths=helper_paths,
        launch_config=None,
        timing=HelperAckTiming(
            runtime_id="runtime.main",
            event="resize_surface_ack",
            surface_id="surface.main",
            browser_state_key=None,
            sequence=12,
            detail={"code": "ok", "sequence": 99},
        ),
    )

    payload = cast(Mapping[str, object], json.loads(helper_paths.timing_log_path.read_text(encoding="utf-8")))
    detail = cast(Mapping[str, object], payload["detail"])
    assert payload["runtime_id"] == "runtime.main"
    assert payload["helper_key"] == "shared"
    assert payload["browser_state_key"] == "runtime/default"
    assert payload["session_id"] == "surface.main"
    assert detail["sequence"] == 12
    assert detail["code"] == "ok"

    channel.write_ack_timing(
        helper_paths=helper_paths,
        launch_config=_launch_config(helper_paths),
        timing=HelperAckTiming(
            runtime_id="runtime.next",
            event="resize_surface_ack",
            surface_id="surface.next",
            browser_state_key="browser/custom",
            sequence=13,
            detail={"code": "failed"},
        ),
    )

    payloads = [
        cast(Mapping[str, object], json.loads(line))
        for line in helper_paths.timing_log_path.read_text(encoding="utf-8").splitlines()
    ]
    next_payload = payloads[1]
    next_detail = cast(Mapping[str, object], next_payload["detail"])
    assert next_payload["runtime_id"] == "runtime.next"
    assert next_payload["helper_key"] == "helper.main"
    assert next_payload["browser_state_key"] == "browser/custom"
    assert next_payload["session_id"] == "surface.next"
    assert next_detail["sequence"] == 13
    assert next_detail["code"] == "failed"
