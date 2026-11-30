from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web.cef import commands
from nexus_web.cef.args import HelperLaunchConfig
from nexus_web.cef.commands import HelperCommandWriteResult
from nexus_web.cef.protocol import HelperControlCommandKind
from nexus_web.contracts.availability import WebHelperStatus
from nexus_web.identity.build_validation import BuildIdentity
from nexus_web.identity.preload import PreloadManifest, PreloadResourceEntry
from nexus_web.runtime.helper import preload
from nexus_web.runtime.helper.control_channel import HelperControlChannel
from nexus_web.runtime.helper.control_client import HelperControlClient
from nexus_web.runtime.helper.control_dispatcher import HelperControlAckPump, HelperControlDispatcher
from nexus_web.runtime.helper.event_readback import HelperEventReadback
from nexus_web.runtime.helper.lifecycle_policy import HelperLifecyclePolicy
from nexus_web.runtime.helper.state import HelperProcessState
from nexus_web.runtime.helper.surface_controller import HelperSurfaceController
from nexus_web.runtime.preload import PreparedPreloadResource, PreparedPreloadResources
from nexus_web.runtime.source.resource_resolver import local_origin
from qa.tests.runtime._runtime_fixtures import _helper_paths
from qa.tests.runtime.helper._helper_component_fixtures import _ack_line, _geometry, _launch_config, _surface


def _resources(count: int = 1, body_size: int = 8) -> PreparedPreloadResources:
    body = b"x" * (body_size - 1) + b"\n"
    entries = tuple(
        PreloadResourceEntry(
            i, f"runtime/preload_resources/r{i}.js", "javascript", len(body), hashlib.sha256(body).hexdigest()
        )
        for i in range(count)
    )
    return PreparedPreloadResources(
        BuildIdentity(1, "0.2.0", 30, "a" * 64),
        PreloadManifest(3, entries, count * len(body)),
        tuple(PreparedPreloadResource(entry, body) for entry in entries),
    )


def test_largest_preload_fits_one_bounded_control_write() -> None:
    from nexus_web.cef.control import _WINDOWS_CONTROL_QUEUE_MAX_BYTES

    payload = preload.encode_preload_resources(_resources(32, 16 * 1024), epoch=2**63)
    assert len(payload) + 256 < preload.MAX_PRELOAD_CONTROL_BYTES < _WINDOWS_CONTROL_QUEUE_MAX_BYTES
    assert (
        len(preload.encode_preload_resources(_resources(2, 256 * 1024), epoch=1)) + 256
        < preload.MAX_PRELOAD_CONTROL_BYTES
    )


@pytest.mark.parametrize("outcome", ["ok", "failed", "timeout", "write_failed", "cancel"])
def test_preparation_precedes_creation_and_failure_cannot_create(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    now = [10.0]
    paths = _helper_paths(tmp_path)
    config = replace(_launch_config(paths, requires_control_ack=True), upstream_epoch=42)
    policy = HelperLifecyclePolicy()
    channel = HelperControlChannel(policy=policy)
    control = HelperControlDispatcher(
        channel=channel,
        client=HelperControlClient(channel=channel, policy=policy),
        policy=policy,
        ack_pump=HelperControlAckPump(clock=lambda: now[0]),
    )
    writes: list[str] = []

    def write(_paths: object, line: str, *, coalescible: bool | None = None) -> None:
        writes.append(line)
        if outcome == "write_failed":
            raise OSError("pipe closed")

    def no_wait(**_kwargs: object) -> None:
        pytest.fail("startup waited synchronously for an IPC reply")

    monkeypatch.setattr(commands, "write_helper_control_line", write)
    monkeypatch.setattr(HelperControlChannel, "wait_for_ack", no_wait)
    monkeypatch.setattr(preload, "prepare_preload_resources", lambda: _resources())
    state = HelperProcessState(
        runtime_id="runtime.main", status=WebHelperStatus.RUNNING, helper_paths=paths, launch_config=config
    )
    controller = HelperSurfaceController(
        state=state, control=control, readback=HelperEventReadback(), describe=state.info
    )
    origin = local_origin(plugin_id="plugin", client_key="client", root_id="root")
    surface = replace(
        _surface("surface.main"),
        url=f"http://{origin}/index.html",
        resource_root_path=str(tmp_path),
    )
    assert (
        controller.add_surface(surface=surface, browser_state_key="runtime/default").status == WebHelperStatus.RUNNING
    )
    controller.advance_creates()
    assert len(writes) == 1 and " prepare_preload " in writes[0]
    if outcome == "cancel":
        controller.remove_surface(surface.surface_id)
    elif outcome == "timeout":
        now[0] += 6.0
    elif outcome != "write_failed":
        paths.control_ack_log_path.write_text(
            _ack_line(
                sequence=1,
                target="-",
                kind=HelperControlCommandKind.PREPARE_PRELOAD,
                code=outcome,
                message="prepare result",
            )
            + "\n",
            encoding="utf-8",
        )
    control.pump_acks(helper_paths=paths, launch_config=config)
    controller.advance_creates()
    if outcome == "ok":
        assert len(writes) == 2 and " create_surface " in writes[1] and "a" * 64 in writes[1]
        assert controller.surface_creation_result(surface.surface_id) is None
        with paths.control_ack_log_path.open("a", encoding="utf-8") as stream:
            stream.write(
                _ack_line(
                    sequence=2,
                    target=surface.surface_id,
                    kind=HelperControlCommandKind.CREATE_SURFACE,
                    code="ok",
                    message="created",
                )
                + "\n"
            )
        control.pump_acks(helper_paths=paths, launch_config=config)
        controller.advance_creates()
        result = controller.surface_creation_result(surface.surface_id)
        assert result is not None and result.ok
    else:
        assert len(writes) == 1
        if outcome != "cancel":
            result = controller.surface_creation_result(surface.surface_id)
            assert result is not None and not result.ok
            controller.remove_surface(surface.surface_id)
        assert not controller.has_surface(surface.surface_id)


def test_helper_restart_retransmits_owned_content_once_per_epoch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexus_web.runtime.helper import control_dispatcher

    payloads: list[str] = []
    package = _resources()

    def send(config: HelperLaunchConfig, *, sequence: int, payload: str) -> HelperCommandWriteResult:
        payloads.append(payload)
        return HelperCommandWriteResult(True, "queued")

    monkeypatch.setattr(preload, "prepare_preload_resources", lambda: package)
    monkeypatch.setattr(control_dispatcher, "request_helper_prepare_preload", send)
    policy = HelperLifecyclePolicy()
    channel = HelperControlChannel(policy=policy)
    control = HelperControlDispatcher(
        channel=channel, client=HelperControlClient(channel=channel, policy=policy), policy=policy
    )
    preparation = preload.HelperPreloadPreparation(control)
    config = replace(_launch_config(_helper_paths(tmp_path)), upstream_epoch=1)
    preparation.begin(config)
    preparation.begin(config)
    assert len(payloads) == 1
    control.clear_pending_acks()
    preparation.clear()
    preparation.begin(replace(config, upstream_epoch=2))
    assert len(payloads) == 2
    assert payloads[0].split(" ", 1)[1] == payloads[1].split(" ", 1)[1]


@pytest.mark.parametrize("outcome", ["updates", "failed", "timeout", "cancel"])
def test_async_creation_reconciles_updates_and_cleans_up_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    now = [10.0]
    config = _launch_config(_helper_paths(tmp_path), requires_control_ack=True)
    paths = config.helper_paths
    policy = HelperLifecyclePolicy()
    channel = HelperControlChannel(policy=policy)
    control = HelperControlDispatcher(
        channel=channel,
        client=HelperControlClient(channel=channel, policy=policy),
        policy=policy,
        ack_pump=HelperControlAckPump(clock=lambda: now[0]),
    )
    writes: list[str] = []

    def write(_paths: object, line: str, *, coalescible: bool | None = None) -> None:
        writes.append(line)

    def no_wait(*_args: object, **_kwargs: object) -> None:
        pytest.fail("startup waited synchronously for an IPC reply")

    monkeypatch.setattr(commands, "write_helper_control_line", write)
    monkeypatch.setattr(HelperControlChannel, "wait_for_ack", no_wait)
    state = HelperProcessState(
        runtime_id="runtime.main", status=WebHelperStatus.RUNNING, helper_paths=paths, launch_config=config
    )
    controller = HelperSurfaceController(
        state=state, control=control, readback=HelperEventReadback(), describe=state.info
    )
    surface = _surface("surface.main")

    def ack(sequence: int, kind: HelperControlCommandKind, code: str = "ok") -> None:
        with paths.control_ack_log_path.open("a", encoding="utf-8") as stream:
            stream.write(
                _ack_line(sequence=sequence, target=surface.surface_id, kind=kind, code=code, message=code) + "\n"
            )
        control.pump_acks(helper_paths=paths, launch_config=config)
        controller.advance_creates()

    controller.add_surface(surface=surface, browser_state_key="runtime/default")
    controller.advance_creates()
    assert len(writes) == 1 and " create_surface " in writes[0]
    if outcome == "updates":
        geometry = replace(
            _geometry(), view_width_dip=900, view_height_dip=700, screen_right_px=910, screen_bottom_px=720
        )
        controller.update_surface_geometry(surface.surface_id, geometry)
        controller.resize_surface(surface.surface_id, replace(surface, width=800, height=600))
        controller.update_surface_frame_rate(surface.surface_id, 90)
        ack(1, HelperControlCommandKind.CREATE_SURFACE)
        assert controller.surface_creation_result(surface.surface_id) is None
        assert " resize_surface " in writes[1] and " 800 600 " in writes[1]
        controller.resize_surface(surface.surface_id, replace(surface, width=900, height=700, cef_target_fps=90))
        ack(2, HelperControlCommandKind.RESIZE_SURFACE)
        assert " resize_surface " in writes[2] and " 900 700 " in writes[2]
        ack(3, HelperControlCommandKind.RESIZE_SURFACE)
        assert " surface_frame_rate 90" in writes[3]
        ack(4, HelperControlCommandKind.SURFACE_FRAME_RATE)
        result = controller.surface_creation_result(surface.surface_id)
        assert result is not None and result.ok
        assert len(writes) == 5 and " surface_geometry " in writes[4]
        assert " 10 20 910 720 900 700 " in writes[4]
        return
    if outcome == "failed":
        ack(1, HelperControlCommandKind.CREATE_SURFACE, "failed")
    elif outcome == "timeout":
        now[0] += 10.0
        control.pump_acks(helper_paths=paths, launch_config=config)
        controller.advance_creates()
    if outcome != "cancel":
        result = controller.surface_creation_result(surface.surface_id)
        assert result is not None and not result.ok
    controller.remove_surface(surface.surface_id)
    assert len(writes) == 2 and " close_surface" in writes[1]
    ack(1, HelperControlCommandKind.CREATE_SURFACE)
    assert controller.surface_creation_result(surface.surface_id) is None
    ack(2, HelperControlCommandKind.CLOSE_SURFACE)
    controller.reap_close_completions()
    assert not controller.has_surface(surface.surface_id)
