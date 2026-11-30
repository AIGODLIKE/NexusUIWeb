from __future__ import annotations

from pathlib import Path

from pytest import MonkeyPatch

from nexus_web.contracts.availability import (
    WebHelperStatus,
)
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime.helper.compatibility import (
    helper_binary_protocol_mismatch,
    helper_upstream_status_mismatch,
    package_matches,
)
from nexus_web.runtime.helper.lifecycle import HelperLifecycle
from qa.tests.runtime._runtime_fixtures import _helper_paths
from qa.tests.runtime.helper._helper_component_fixtures import (
    _DescribeControl,
    _HandshakeControl,
    _HandshakeProcessOwner,
    _launch_config,
    _PollingProcessOwner,
    _public_store_package,
    _runtime_package,
)


def test_helper_package_compatibility_uses_protocol_when_available() -> None:
    package = _runtime_package(web_protocol=2)

    assert not package_matches(
        current_helper_protocol=3,
        package=package,
    )
    assert package_matches(
        current_helper_protocol=2,
        package=package,
    )
    assert package_matches(
        current_helper_protocol=None,
        package=_runtime_package(web_protocol=None),
    )


def test_helper_binary_protocol_mismatch_rejects_cli_echo_only_status() -> None:
    package = _runtime_package(web_protocol=CURRENT_WEB_PROTOCOL)

    mismatch = helper_binary_protocol_mismatch({"protocol": CURRENT_WEB_PROTOCOL}, package=package)
    matched = helper_binary_protocol_mismatch(
        {"protocol": CURRENT_WEB_PROTOCOL, "binary_protocol": CURRENT_WEB_PROTOCOL},
        package=package,
    )
    wrong = helper_binary_protocol_mismatch(
        {"protocol": CURRENT_WEB_PROTOCOL, "binary_protocol": CURRENT_WEB_PROTOCOL - 1},
        package=package,
    )

    assert mismatch is not None
    assert f"expected {CURRENT_WEB_PROTOCOL}" in mismatch
    assert matched is None
    assert wrong is not None


def test_helper_upstream_status_mismatch_requires_enabled_true() -> None:
    assert helper_upstream_status_mismatch({"upstream_enabled": True}) is None
    assert helper_upstream_status_mismatch({"upstream_enabled": False}) is not None
    assert helper_upstream_status_mismatch({}) is not None


def test_lifecycle_rejects_started_helper_without_matching_binary_protocol(
    monkeypatch: MonkeyPatch, tmp_path: Path
) -> None:
    helper_paths = _helper_paths(tmp_path)
    lifecycle = HelperLifecycle(runtime_id="runtime.main")
    process = _HandshakeProcessOwner(lifecycle._state, helper_paths)
    lifecycle._process = process
    lifecycle._control = _HandshakeControl(payload={"protocol": CURRENT_WEB_PROTOCOL})

    result = lifecycle.ensure_running(_public_store_package(monkeypatch, tmp_path))

    assert result.status == WebHelperStatus.START_FAILED
    assert "binary protocol" in result.message
    assert process.stopped


def test_lifecycle_reports_status_failure_when_binary_protocol_cannot_be_verified(
    monkeypatch: MonkeyPatch, tmp_path: Path
) -> None:
    helper_paths = _helper_paths(tmp_path)
    lifecycle = HelperLifecycle(runtime_id="runtime.main")
    process = _HandshakeProcessOwner(lifecycle._state, helper_paths)
    lifecycle._process = process
    lifecycle._control = _HandshakeControl(payload=None, message="Nexus UI Web helper status ack timed out.")

    result = lifecycle.ensure_running(_public_store_package(monkeypatch, tmp_path))

    assert result.status == WebHelperStatus.START_FAILED
    assert "could not be verified" in result.message
    assert "status ack timed out" in result.message
    assert process.stopped


def test_lifecycle_rejects_started_helper_without_upstream_channel(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    lifecycle = HelperLifecycle(runtime_id="runtime.main")
    process = _HandshakeProcessOwner(lifecycle._state, helper_paths)
    lifecycle._process = process
    lifecycle._control = _HandshakeControl(
        payload={
            "protocol": CURRENT_WEB_PROTOCOL,
            "binary_protocol": CURRENT_WEB_PROTOCOL,
            "upstream_enabled": False,
        }
    )

    result = lifecycle.ensure_running(_public_store_package(monkeypatch, tmp_path))

    assert result.status == WebHelperStatus.START_FAILED
    assert "upstream channel" in result.message
    assert process.stopped


def test_lifecycle_retries_initial_status_timeout_before_rejecting_helper(
    monkeypatch: MonkeyPatch, tmp_path: Path
) -> None:
    helper_paths = _helper_paths(tmp_path)
    lifecycle = HelperLifecycle(runtime_id="runtime.main")
    process = _HandshakeProcessOwner(lifecycle._state, helper_paths)
    control = _HandshakeControl(
        payload=None,
        payloads=(
            None,
            {
                "protocol": CURRENT_WEB_PROTOCOL,
                "binary_protocol": CURRENT_WEB_PROTOCOL,
                "upstream_enabled": True,
            },
        ),
        messages=("Nexus UI Web helper status ack timed out.", "status"),
    )
    lifecycle._process = process
    lifecycle._control = control

    result = lifecycle.ensure_running(_public_store_package(monkeypatch, tmp_path))

    assert result.status == WebHelperStatus.RUNNING
    assert control.status_calls == 2
    assert not process.stopped


def test_lifecycle_describe_pumps_acks_while_helper_is_alive(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    lifecycle = HelperLifecycle(runtime_id="runtime.main")
    control = _DescribeControl()
    lifecycle._process = _PollingProcessOwner(exited=False)
    lifecycle._control = control
    lifecycle._state.status = WebHelperStatus.RUNNING
    lifecycle._state.helper_paths = helper_paths
    lifecycle._state.launch_config = _launch_config(helper_paths)

    lifecycle.describe()

    assert control.pump_calls == 1
    assert control.clear_calls == 0


def test_lifecycle_describe_clears_pending_acks_when_helper_is_dead(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    lifecycle = HelperLifecycle(runtime_id="runtime.main")
    control = _DescribeControl()
    lifecycle._process = _PollingProcessOwner(exited=True)
    lifecycle._control = control
    lifecycle._state.status = WebHelperStatus.RUNNING
    lifecycle._state.helper_paths = helper_paths
    lifecycle._state.launch_config = _launch_config(helper_paths)

    lifecycle.describe()

    assert control.pump_calls == 0
    assert control.clear_calls == 1
