"""Shared protocol and interaction fixtures for WebUI tests."""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Protocol

from nexus_web.cef.page_data import PageDataMessage
from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
from nexus_web.contracts.session import WebSessionInfo
from nexus_web.runtime.webui.interaction.transform_backend import (
    InteractionTransformBaseline,
    InteractionTransformCommitResult,
    InteractionTransformPreviewError,
    InteractionTransformPreviewValue,
    InteractionTransformRotationBaseline,
    InteractionTransformTargetSpec,
    TransformTimerCallback,
)
from nexus_web.runtime.webui.protocol_base import JSONValue, decode_base64_json

__all__ = (
    "_decode_host_message_batch",
    "_decode_last_webui_response",
    "_decode_webui_response_data",
    "_FakeInteractionTransformBackend",
    "_helper_running",
    "_interaction_transform_begin_payload",
    "_interaction_transform_cancel_payload",
    "_interaction_transform_end_payload",
    "_interaction_transform_request",
    "_interaction_transform_update_payload",
)


class _SentPageDataRecorder(Protocol):
    sent_page_data: list[tuple[str, tuple[PageDataMessage, ...]]]


def _decode_last_webui_response(helper: _SentPageDataRecorder) -> dict[str, JSONValue]:
    assert helper.sent_page_data
    return _decode_webui_response_data(helper.sent_page_data[-1][1])


def _decode_webui_response_data(messages: tuple[PageDataMessage, ...]) -> dict[str, JSONValue]:
    item = next(item for item in messages if item.route == "response")
    value = decode_base64_json(item.payload)
    assert isinstance(value, dict)
    return value


def _decode_host_message_batch(messages: tuple[PageDataMessage, ...]) -> list[dict[str, JSONValue]]:
    decoded: list[dict[str, JSONValue]] = []
    for item in messages:
        if item.route != "host":
            continue
        value = decode_base64_json(item.payload)
        assert isinstance(value, dict)
        decoded.append(value)
    return decoded


def _helper_running() -> WebHelperProcessInfo:
    return WebHelperProcessInfo(
        status=WebHelperStatus.RUNNING,
        pid=100,
        executable=None,
        working_dir=None,
        data_root=None,
        started_at_monotonic=1.0,
        last_exit_code=None,
        restart_count=0,
        message="helper running",
    )


def _interaction_transform_request(
    *,
    session: WebSessionInfo,
    request_id: str,
    method: str,
    payload: JSONValue = None,
) -> dict[str, JSONValue]:
    document_id = session.document_id
    assert isinstance(document_id, str)
    return {
        "protocolVersion": 1,
        "messageType": "request",
        "channel": "interaction",
        "method": method,
        "requestId": request_id,
        "sessionId": session.session_id,
        "documentId": document_id,
        "payload": payload,
    }


def _interaction_transform_begin_payload(
    *,
    interaction_id: str = "itx_1",
    target_id: str = "obj:101",
    property_path: str = "location",
) -> dict[str, JSONValue]:
    return {
        "interactionId": interaction_id,
        "targets": [{"targetId": target_id, "propertyPath": property_path}],
    }


def _interaction_transform_update_payload(
    *,
    interaction_id: str = "itx_1",
    seq: int = 1,
    value: tuple[float, float, float] = (4.0, 5.0, 6.0),
    target_id: str = "obj:101",
    property_path: str = "location",
) -> dict[str, JSONValue]:
    return {
        "interactionId": interaction_id,
        "seq": seq,
        "pageTimestampMs": 10.0 + float(seq),
        "updates": [
            {
                "targetId": target_id,
                "propertyPath": property_path,
                "value": [value[0], value[1], value[2]],
            }
        ],
    }


def _interaction_transform_end_payload(
    *,
    interaction_id: str = "itx_1",
    seq: int = 1,
    value: tuple[float, float, float] = (4.0, 5.0, 6.0),
    target_id: str = "obj:101",
    property_path: str = "location",
) -> dict[str, JSONValue]:
    return _interaction_transform_update_payload(
        interaction_id=interaction_id,
        seq=seq,
        value=value,
        target_id=target_id,
        property_path=property_path,
    )


def _interaction_transform_cancel_payload(*, interaction_id: str = "itx_1") -> dict[str, JSONValue]:
    return {"interactionId": interaction_id}


class _FakeInteractionTransformBackend:
    def __init__(
        self,
        baselines: Mapping[tuple[str, str], tuple[float, float, float]] | None = None,
        *,
        rotation_baselines: Mapping[tuple[str, str], InteractionTransformRotationBaseline] | None = None,
        stale_targets: set[tuple[str, str]] | None = None,
        errors: tuple[InteractionTransformPreviewError, ...] = (),
        commit_errors: tuple[InteractionTransformPreviewError, ...] = (),
        restore_errors: tuple[InteractionTransformPreviewError, ...] = (),
        undo_pushed: bool = True,
        undo_error_code: str | None = None,
        timer_error: RuntimeError | None = None,
        preview_delay_seconds: float = 0.0,
        smoothing_tau_seconds: float = 0.0,
    ) -> None:
        self.baselines = baselines if baselines is not None else {("obj:101", "location"): (1.0, 2.0, 3.0)}
        self.rotation_baselines = dict(rotation_baselines) if rotation_baselines is not None else {}
        self.stale_targets: set[tuple[str, str]] = set(stale_targets) if stale_targets is not None else set()
        self.errors = errors
        self.commit_errors = commit_errors
        self.restore_errors = restore_errors
        self.undo_pushed = undo_pushed
        self.undo_error_code = undo_error_code
        self.timer_error = timer_error
        self.preview_delay_seconds = preview_delay_seconds
        self.smoothing_tau_seconds = smoothing_tau_seconds
        self.writes: list[InteractionTransformPreviewValue] = []
        self.commit_writes: list[InteractionTransformPreviewValue] = []
        self.restore_writes: list[InteractionTransformPreviewValue] = []
        self.timer_callbacks: list[TransformTimerCallback] = []
        self.registered_timer_callbacks: set[TransformTimerCallback] = set()

    def read_baselines(
        self,
        targets: tuple[InteractionTransformTargetSpec, ...],
    ) -> tuple[InteractionTransformBaseline, ...]:
        return tuple(
            InteractionTransformBaseline(
                target_id=target.target_id,
                property_path=target.property_path,
                value=self.baselines[(target.target_id, target.property_path)],
                rotation_baseline=self.rotation_baselines.get((target.target_id, target.property_path)),
            )
            for target in targets
        )

    def apply_preview_values(
        self,
        values: tuple[InteractionTransformPreviewValue, ...],
    ) -> tuple[InteractionTransformPreviewError, ...]:
        if self.preview_delay_seconds > 0.0:
            time.sleep(self.preview_delay_seconds)
        self.writes.extend(values)
        return self.errors

    def commit_transform_values(
        self,
        values: tuple[InteractionTransformPreviewValue, ...],
        *,
        undo_label: str,
    ) -> InteractionTransformCommitResult:
        assert undo_label
        self.commit_writes.extend(values)
        return InteractionTransformCommitResult(
            errors=self.commit_errors,
            undo_pushed=self.undo_pushed,
            undo_error_code=self.undo_error_code,
        )

    def restore_transform_values(
        self,
        values: tuple[InteractionTransformPreviewValue, ...],
    ) -> tuple[InteractionTransformPreviewError, ...]:
        self.restore_writes.extend(values)
        return self.restore_errors

    def stale_rotation_targets(
        self,
        baselines: tuple[InteractionTransformBaseline, ...],
    ) -> tuple[tuple[str, str], ...]:
        return tuple(
            (baseline.target_id, baseline.property_path)
            for baseline in baselines
            if (baseline.target_id, baseline.property_path) in self.stale_targets
        )

    def ensure_preview_timer(self, callback: TransformTimerCallback, *, first_interval: float) -> None:
        del first_interval
        if self.timer_error is not None:
            raise self.timer_error
        if callback not in self.timer_callbacks:
            self.timer_callbacks.append(callback)
        self.registered_timer_callbacks.add(callback)

    def is_preview_timer_registered(self, callback: TransformTimerCallback) -> bool:
        return callback in self.registered_timer_callbacks

    def preview_interval_seconds(self) -> float:
        return 1.0 / 60.0

    def preview_smoothing_tau_seconds(self) -> float:
        return self.smoothing_tau_seconds

    def flush_once(self) -> float | None:
        assert self.timer_callbacks
        return self.timer_callbacks[-1]()
