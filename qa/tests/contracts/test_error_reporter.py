"""Contract tests for the Web-owned exception reporter and its wiring.

These lock the incident this fixes: the reporter seam in ``contracts.errors``
was never installed, so every error degraded to stderr that Blender does not
surface. They assert the reporter routes, aggregates, hides ignorable noise,
delivers structured severity to an injected sink, and that the unwired fallback
throttles.
"""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest

import nexus_web.contracts.errors as errors
from nexus_web.error_reporter import (
    ensure_web_exception_reporter,
    install_web_exception_reporter,
    latest_user_facing_error,
    uninstall_web_exception_reporter,
)


@pytest.fixture
def installed_reporter() -> Iterator[None]:
    install_web_exception_reporter()
    try:
        yield
    finally:
        uninstall_web_exception_reporter()


def test_recoverable_error_becomes_user_facing(installed_reporter: None) -> None:
    del installed_reporter
    errors.report_exception("ClientContext", RuntimeError("boom"), "cleanup failed", throttle_key="t:cc")

    latest = latest_user_facing_error()
    assert latest is not None
    assert "ClientContext" in latest
    assert "cleanup failed" in latest


def test_report_recoverable_exception_becomes_user_facing(installed_reporter: None) -> None:
    del installed_reporter
    errors.report_recoverable_exception(
        "ClientContext",
        RuntimeError("boom"),
        "recoverable cleanup failed",
        throttle_key="t:recoverable:report",
    )

    latest = latest_user_facing_error()
    assert latest is not None
    assert "ClientContext" in latest
    assert "recoverable cleanup failed" in latest


def test_recoverable_run_reports_and_returns_false(installed_reporter: None) -> None:
    del installed_reporter

    def fail() -> object:
        raise RuntimeError("boom")

    assert not errors.recoverable_run(
        fail,
        category="ClientContext",
        message="recoverable run failed",
        throttle_key="t:recoverable:run",
    )
    latest = latest_user_facing_error()
    assert latest is not None
    assert "recoverable run failed" in latest


def test_repeated_reports_coalesce_with_count(installed_reporter: None) -> None:
    del installed_reporter
    for _ in range(4):
        errors.report_exception("Draw", RuntimeError("x"), "frame failed", throttle_key="t:draw")

    latest = latest_user_facing_error()
    assert latest is not None
    assert "×4" in latest


def test_ignorable_noise_is_not_user_facing(installed_reporter: None) -> None:
    del installed_reporter
    errors.ignore_exception("WebTiming", OSError("disk"), "timing write failed", throttle_key="t:timing")

    assert latest_user_facing_error() is None


def test_recoverable_survives_later_ignorable_noise(installed_reporter: None) -> None:
    del installed_reporter
    errors.report_exception("Provider", RuntimeError("bad"), "provider cleanup failed", throttle_key="t:prov")
    for _ in range(20):
        errors.ignore_exception("WebTiming", OSError("disk"), "timing write failed", throttle_key="t:timing2")

    latest = latest_user_facing_error()
    assert latest is not None
    assert "provider cleanup failed" in latest


def test_uninstall_restores_none() -> None:
    install_web_exception_reporter()
    errors.report_exception("Cat", RuntimeError("y"), "msg", throttle_key="t:unins")
    assert latest_user_facing_error() is not None

    uninstall_web_exception_reporter()
    assert latest_user_facing_error() is None


def test_ensure_reporter_is_idempotent_and_preserves_records() -> None:
    uninstall_web_exception_reporter()
    assert ensure_web_exception_reporter() is True
    errors.report_exception("Provider", RuntimeError("bad"), "preserved", throttle_key="t:ensure")

    assert ensure_web_exception_reporter() is False
    assert latest_user_facing_error() == "[Provider] preserved"

    uninstall_web_exception_reporter()
    assert latest_user_facing_error() is None


def test_injected_reporter_receives_structured_severity() -> None:
    seen: list[tuple[str, str]] = []

    def reporter(
        category: str,
        exc: BaseException,
        message: str,
        *,
        severity: str,
        capture_stack: bool | None,
        throttle_key: str | None,
        widget: object | None,
    ) -> None:
        del exc, message, capture_stack, throttle_key, widget
        seen.append((category, severity))

    errors.set_exception_reporter(reporter)
    try:
        errors.ignore_exception("WebBridge", RuntimeError("teardown"), "stop slot failed")
        errors.report_exception("ClientContext", RuntimeError("boom"), "cleanup failed")
    finally:
        errors.set_exception_reporter(None)

    assert seen == [("WebBridge", "ignorable"), ("ClientContext", "recoverable")]


def test_unwired_fallback_throttles_by_key(capsys: pytest.CaptureFixture[str]) -> None:
    # No reporter installed: the stderr fallback must collapse identical hot-path
    # reports by throttle key instead of writing one line per call.
    uninstall_web_exception_reporter()
    for _ in range(5):
        errors.report_exception("Draw", RuntimeError("z"), "per-frame-fail", throttle_key="t:fallback:unique-1")

    captured = capsys.readouterr()
    assert captured.err.count("per-frame-fail") == 1


def test_unwired_fallback_separates_distinct_keys(capsys: pytest.CaptureFixture[str]) -> None:
    uninstall_web_exception_reporter()
    errors.report_exception("Draw", RuntimeError("a"), "alpha-fail", throttle_key="t:fallback:unique-2")
    errors.report_exception("Draw", RuntimeError("b"), "beta-fail", throttle_key="t:fallback:unique-3")

    captured = capsys.readouterr()
    assert captured.err.count("alpha-fail") == 1
    assert captured.err.count("beta-fail") == 1


def test_unwired_fallback_throttle_map_is_bounded(capsys: pytest.CaptureFixture[str]) -> None:
    # A burst of distinct high-cardinality throttle keys (one per session/surface)
    # must not grow the fallback map without limit: the capacity cap evicts oldest.
    uninstall_web_exception_reporter()
    errors._FALLBACK_THROTTLE_TS.clear()
    try:
        for index in range(errors._FALLBACK_THROTTLE_MAX_KEYS + 50):
            errors.report_exception("Draw", RuntimeError("z"), "fail", throttle_key=f"t:bound:{index}")
        assert len(errors._FALLBACK_THROTTLE_TS) <= errors._FALLBACK_THROTTLE_MAX_KEYS
    finally:
        errors._FALLBACK_THROTTLE_TS.clear()
        capsys.readouterr()


def test_unwired_fallback_throttle_prunes_expired_keys(capsys: pytest.CaptureFixture[str]) -> None:
    # An entry past the throttle window holds no state, so a later report under a
    # different key must prune it rather than retain it forever.
    uninstall_web_exception_reporter()
    errors._FALLBACK_THROTTLE_TS.clear()
    try:
        errors._FALLBACK_THROTTLE_TS["t:expire:old"] = time.monotonic() - (errors._THROTTLE_WINDOW_SECONDS + 10.0)
        errors.report_exception("Draw", RuntimeError("b"), "fresh", throttle_key="t:expire:new")

        assert "t:expire:old" not in errors._FALLBACK_THROTTLE_TS
        assert "t:expire:new" in errors._FALLBACK_THROTTLE_TS
    finally:
        errors._FALLBACK_THROTTLE_TS.clear()
        capsys.readouterr()
