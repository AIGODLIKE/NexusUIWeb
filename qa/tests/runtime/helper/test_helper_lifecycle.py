from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from nexus_web.cef.protocol import HelperControlCommandKind, format_ack_line
from nexus_web.contracts.availability import (
    WebHelperStatus,
)
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime.helper.lifecycle import HelperLifecycle
from nexus_web.runtime.helper.state import HelperProcessState
from qa.tests.runtime._runtime_fixtures import _helper_paths
from qa.tests.runtime.helper._helper_component_fixtures import (
    _control_client,
    _HandshakeControl,
    _HandshakeProcessOwner,
    _running_surface_controller,
    _surface,
    _surface_controller,
    _test_upstream_channel,
    _usage_lease_paths,
    _write_bridge_event,
    _write_webui_event,
    close_helper_control_anchor,
)


def test_lifecycle_readback_works_after_launch_config_is_cleared(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    with closing(_test_upstream_channel()) as channel:
        state = HelperProcessState(
            runtime_id="runtime.main",
            helper_paths=helper_paths,
            upstream_channel=channel,
            launch_config=None,
        )
        controller = _surface_controller(state)
        _write_webui_event(channel, "surface.main", "ordered", "payload")
        _write_bridge_event(channel, "surface.main", "ime_rect,1,2,3,4")
        helper_paths.control_ack_log_path.write_text(
            format_ack_line(
                sequence=3,
                target="surface.main",
                kind=HelperControlCommandKind.RESIZE_SURFACE,
                code="ok",
                message="resized",
            )
            + "\n",
            encoding="utf-8",
        )

        assert [event.payload for event in controller.read_webui_events("surface.main")] == ["payload"]
        assert controller.read_ime_viewport_rect("surface.main") is not None
        assert [ack.message for ack in _control_client().read_acks(helper_paths, surface_id="surface.main")] == [
            "resized"
        ]


def test_lifecycle_remove_surface_forgets_pending_events_when_not_running(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    with closing(_test_upstream_channel()) as channel:
        state = HelperProcessState(runtime_id="runtime.main", helper_paths=helper_paths, upstream_channel=channel)
        controller, close_anchor = _running_surface_controller(state, helper_paths, _surface("surface.two"))
        _write_webui_event(channel, "surface.one", "ordered", "first")
        _write_webui_event(channel, "surface.two", "ordered", "second")

        try:
            assert [event.payload for event in controller.read_webui_events("surface.one")] == ["first"]
            state.status = WebHelperStatus.STOPPED
            controller.remove_surface("surface.two")
        finally:
            close_helper_control_anchor(close_anchor)

        assert controller.read_webui_events("surface.two") == ()


def test_lifecycle_remove_surface_retains_pending_events_until_close_is_confirmed(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    with closing(_test_upstream_channel()) as channel:
        state = HelperProcessState(runtime_id="runtime.main", helper_paths=helper_paths, upstream_channel=channel)
        controller, close_anchor = _running_surface_controller(state, helper_paths, _surface("surface.two"))
        _write_webui_event(channel, "surface.one", "ordered", "first")
        _write_webui_event(channel, "surface.two", "ordered", "second")

        try:
            assert [event.payload for event in controller.read_webui_events("surface.one")] == ["first"]
            controller.remove_surface("surface.two")
        finally:
            close_helper_control_anchor(close_anchor)

        assert [event.payload for event in controller.read_webui_events("surface.two")] == ["second"]
        assert controller.has_surface("surface.two")
        assert controller.pending_surface_ids() == ("surface.two",)


def test_lifecycle_holds_usage_lease_while_running_and_releases_on_stop(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.runtime.availability.package.usage import runtime_package_in_use

    layout, package = _usage_lease_paths(monkeypatch, tmp_path)
    helper_paths = _helper_paths(tmp_path)
    lifecycle = HelperLifecycle(runtime_id="runtime.main")
    process = _HandshakeProcessOwner(lifecycle._state, helper_paths)
    lifecycle._process = process
    lifecycle._control = _HandshakeControl(
        payload={
            "protocol": CURRENT_WEB_PROTOCOL,
            "binary_protocol": CURRENT_WEB_PROTOCOL,
            "upstream_enabled": True,
        }
    )

    result = lifecycle.ensure_running(package)

    assert result.status == WebHelperStatus.RUNNING
    assert runtime_package_in_use(layout) is True

    reused = lifecycle.ensure_running(package)
    assert reused.status == WebHelperStatus.RUNNING
    assert runtime_package_in_use(layout) is True

    lifecycle.stop()
    assert runtime_package_in_use(layout) is False


def test_lifecycle_releases_usage_lease_on_start_failure_and_crash(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.runtime.availability.package.usage import runtime_package_in_use

    layout, package = _usage_lease_paths(monkeypatch, tmp_path)
    helper_paths = _helper_paths(tmp_path)

    failing = HelperLifecycle(runtime_id="runtime.fail")
    failing_process = _HandshakeProcessOwner(failing._state, helper_paths)
    failing._process = failing_process
    failing._control = _HandshakeControl(payload=None, message="cannot verify")
    failed = failing.ensure_running(package)
    assert failed.status == WebHelperStatus.START_FAILED
    assert runtime_package_in_use(layout) is False

    crashing = HelperLifecycle(runtime_id="runtime.crash")
    crashing_process = _HandshakeProcessOwner(crashing._state, helper_paths)
    crashing._process = crashing_process
    crashing._control = _HandshakeControl(
        payload={
            "protocol": CURRENT_WEB_PROTOCOL,
            "binary_protocol": CURRENT_WEB_PROTOCOL,
            "upstream_enabled": True,
        }
    )
    started = crashing.ensure_running(package)
    assert started.status == WebHelperStatus.RUNNING
    assert runtime_package_in_use(layout) is True

    crashing_process.force_exit = True
    crashing.describe()
    assert runtime_package_in_use(layout) is False


def test_lifecycle_reports_install_in_progress_and_package_change(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.runtime.availability.package.file_lock import SystemFileLock

    layout, package = _usage_lease_paths(monkeypatch, tmp_path)
    helper_paths = _helper_paths(tmp_path)
    lifecycle = HelperLifecycle(runtime_id="runtime.main")
    process = _HandshakeProcessOwner(lifecycle._state, helper_paths)
    lifecycle._process = process
    lifecycle._control = _HandshakeControl(
        payload={
            "protocol": CURRENT_WEB_PROTOCOL,
            "binary_protocol": CURRENT_WEB_PROTOCOL,
            "upstream_enabled": True,
        }
    )

    with SystemFileLock(layout.lock_path):
        busy = lifecycle.ensure_running(package)
    assert busy.status == WebHelperStatus.START_FAILED
    assert "being installed" in busy.message

    other = package.__class__(
        status=package.status,
        provider=package.provider,
        package_path=str(tmp_path / "elsewhere" / "NexusWebUIRuntime.app"),
        helper_path=package.helper_path,
        helper_executable=package.helper_executable,
        platform=package.platform,
        arch=package.arch,
        runtime_version=package.runtime_version,
        web_protocol=package.web_protocol,
        bridge_abi=package.bridge_abi,
        build_kind=package.build_kind,
        data_root=package.data_root,
        message=package.message,
    )
    changed = lifecycle.ensure_running(other)
    assert changed.status == WebHelperStatus.START_FAILED
    assert "changed" in changed.message


def test_page_fault_collection_and_ack_do_not_need_surfaces_or_reply_tickets(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    from dataclasses import replace

    from nexus_web.cef import commands
    from nexus_web.runtime.helper.control_channel import HelperControlChannel
    from qa.tests.runtime.helper._helper_component_fixtures import _launch_config
    from qa.tests.runtime.helper._upstream_test_writer import write_page_fault

    writes: list[str] = []

    def write(_paths: object, line: str, *, coalescible: bool | None = None) -> None:
        writes.append(line)

    def no_wait(**_kwargs: object) -> None:
        raise AssertionError("fault acknowledgement waited for a control reply")

    monkeypatch.setattr(commands, "write_helper_control_line", write)
    monkeypatch.setattr(HelperControlChannel, "wait_for_ack", no_wait)
    lifecycle = HelperLifecycle(runtime_id="runtime.main")
    with closing(_test_upstream_channel()) as channel:
        lifecycle._state.upstream_channel = channel
        lifecycle._state.launch_config = replace(_launch_config(_helper_paths(tmp_path)), upstream_epoch=channel.epoch)
        lifecycle._state.status = WebHelperStatus.RUNNING
        write_page_fault(channel)
        [fault] = lifecycle.read_page_faults()
        lifecycle.acknowledge_page_fault(replace(fault, epoch=fault.epoch - 1))
        assert writes == []
        lifecycle.acknowledge_page_fault(fault)
        lifecycle.acknowledge_page_fault(fault)
        assert len(writes) == 2
        assert f" ack_page_fault {channel.epoch} 1 ZG9jdW1lbnQ=" in writes[0]
        assert lifecycle.read_page_faults() == (fault,)
        assert not lifecycle._control._ack_pump._pending
        lifecycle._process.clear_process_handles()
        assert lifecycle.read_page_faults() == ()


@pytest.mark.parametrize("failure", [-1, 65, "decode"])
def test_batch_fault_failure_stops_helper_without_acknowledging(
    tmp_path: Path, monkeypatch: MonkeyPatch, failure: int | str
) -> None:
    from dataclasses import replace
    from unittest.mock import Mock

    from nexus_web.cef import commands
    from nexus_web.runtime.helper.page_faults import PAGE_FAULT_AREA_SIZE, PAGE_FAULT_SIZE
    from qa.tests.runtime.helper._helper_component_fixtures import _launch_config
    from qa.tests.runtime.helper._upstream_test_writer import write_page_fault

    writes = Mock()
    monkeypatch.setattr(commands, "write_helper_control_line", writes)
    lifecycle = HelperLifecycle(runtime_id="runtime.failure")
    lifecycle._state.process = Mock(poll=Mock(return_value=None))
    with closing(_test_upstream_channel()) as channel:
        lifecycle._state.upstream_channel = channel
        lifecycle._state.launch_config = replace(_launch_config(_helper_paths(tmp_path)), upstream_epoch=channel.epoch)
        lifecycle._state.status = WebHelperStatus.RUNNING
        write_page_fault(channel)
        write_page_fault(channel, index=1)
        if failure == "decode":
            channel._memory.write(
                channel.size - PAGE_FAULT_AREA_SIZE + PAGE_FAULT_SIZE + 32, (257).to_bytes(4, "little")
            )
        else:
            channel._native_reader._copy_fault = Mock(return_value=failure)
        assert lifecycle.read_page_faults() == ()
        assert lifecycle._state.status == WebHelperStatus.STOPPING
        assert lifecycle._state.message
        assert all("ack_page_fault" not in str(call) for call in writes.call_args_list)
        assert channel._memory.read_u8(channel.size - PAGE_FAULT_AREA_SIZE) == 2
