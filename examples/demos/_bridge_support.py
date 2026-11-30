"""Small shared helpers for demo-owned action bridges."""

from __future__ import annotations

from typing import cast

_demo_action_count = 0


def next_action_count() -> int:
    global _demo_action_count  # noqa: PLW0603 - one sequence is shared by both demos.
    _demo_action_count += 1
    return _demo_action_count


def payload_object(payload: object) -> dict[str, object]:
    if isinstance(payload, dict):
        return cast(dict[str, object], payload)
    return {}


def payload_string(payload: dict[str, object], key: str, *, fallback: str) -> str:
    value = payload.get(key)
    if isinstance(value, str) and value:
        return value
    return fallback


def payload_int(payload: dict[str, object], key: str) -> int | None:
    value = payload.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


__all__ = ["next_action_count", "payload_int", "payload_object", "payload_string"]
