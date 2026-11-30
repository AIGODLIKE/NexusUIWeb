from __future__ import annotations

import os
import plistlib
import subprocess
from pathlib import Path

from pytest import MonkeyPatch

from nexus_web.contracts.availability import (
    WebRuntimePackageInfo,
    WebRuntimePackageStatus,
)
from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.identity.runtime import MACOS_FRAME_BROKER_SERVICE_NAME
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime.helper import frame_broker_service as frame_broker

_FRAME_BROKER_SOURCE = Path("nexus_web/native/src/macos/nexus_web_frame_broker.mm")
_FRAME_BROKER_CLIENT_SOURCE = Path("nexus_web/native/src/macos/nexus_web_frame_broker_client.mm")
_FRAME_BROKER_AUTHORIZATION_SOURCE = Path("nexus_web/native/src/macos/nexus_web_frame_broker_authorization.mm")


def _frame_broker_source() -> str:
    return _FRAME_BROKER_SOURCE.read_text(encoding="utf-8")


def _frame_broker_client_source() -> str:
    return _FRAME_BROKER_CLIENT_SOURCE.read_text(encoding="utf-8")


def _frame_broker_authorization_source() -> str:
    return _FRAME_BROKER_AUTHORIZATION_SOURCE.read_text(encoding="utf-8")


def test_frame_broker_launch_agent_payload_uses_stable_service_label(tmp_path: Path) -> None:
    broker = tmp_path / "NexusWebUIRuntime.app" / "Contents" / "MacOS" / "NexusWebUIFrameBroker"
    payload = frame_broker.build_frame_broker_launch_agent_plist(broker)

    assert payload == {
        "Label": MACOS_FRAME_BROKER_SERVICE_NAME,
        "MachServices": {MACOS_FRAME_BROKER_SERVICE_NAME: True},
        "ProgramArguments": [str(broker)],
        "RunAtLoad": False,
        "KeepAlive": False,
    }


def test_frame_broker_replies_to_xpc_requests() -> None:
    source = _frame_broker_source()

    assert "xpc_dictionary_create_reply(request)" in source
    assert "xpc_dictionary_create(nullptr, nullptr, 0);" in source


def test_frame_broker_client_hot_path_is_async_and_bounds_completed_operations() -> None:
    source = _frame_broker_client_source()

    assert "xpc_connection_send_message_with_reply_sync" not in source
    assert "xpc_connection_send_message_with_reply(" in source
    assert "operations_.erase(found);" in source


def test_frame_broker_transactions_follow_peer_leases_and_idle_cooldown() -> None:
    source = _frame_broker_source()
    unregister_source = source.split("xpc_object_t UnregisterSlot", maxsplit=1)[1].split(
        "xpc_object_t ResolveSlot",
        maxsplit=1,
    )[0]
    cleanup_source = source.split("void CleanupPeerSlots", maxsplit=1)[1].split(
        "xpc_object_t RegisterSlot",
        maxsplit=1,
    )[0]
    idle_source = source.split("void ScheduleIdleExitIfNeeded", maxsplit=1)[1].split(
        "std::string RequestString",
        maxsplit=1,
    )[0]

    assert "if (!PeerOwnsSlot(peer))" in unregister_source
    assert "EndPeerTransactionIfNeeded(peer);" in unregister_source
    assert "EndPeerTransactionIfNeeded(peer);" in cleanup_source
    assert "BeginIdleTransactionIfNeeded();" in idle_source
    assert "EndIdleTransactionIfNeeded();" in idle_source


def test_frame_broker_rejects_cross_owner_channel_replacement() -> None:
    source = _frame_broker_source()
    register_source = source.split("xpc_object_t RegisterSlot", maxsplit=1)[1].split(
        "xpc_object_t UnregisterSlot",
        maxsplit=1,
    )[0]

    assert "existing->second.owner != peer" in register_source
    assert "slot_owner_mismatch" in register_source
    assert "SameSlotIdentity(existing->second" in register_source
    assert "slot_identity_mismatch" in register_source


def test_frame_broker_register_requires_runtime_bound_peer() -> None:
    source = _frame_broker_source()
    register_source = source.split("xpc_object_t RegisterSlot", maxsplit=1)[1].split(
        "xpc_object_t UnregisterSlot",
        maxsplit=1,
    )[0]

    assert "RegisterPeerMatchesRuntime(peer, channel_id, runtime_id)" in register_source
    assert "peer_runtime_mismatch" in register_source
    assert "xpc_connection_get_pid(peer) != runtime_pid" in source
    assert "ChannelMatchesRuntimeId(channel_id, runtime_id)" in source


def test_frame_broker_resolve_requires_authorized_signed_peer() -> None:
    broker_source = _frame_broker_source()
    authorization_source = _frame_broker_authorization_source()
    resolve_source = broker_source.split("xpc_object_t ResolveSlot", maxsplit=1)[1].split(
        "void HandleRequest",
        maxsplit=1,
    )[0]

    assert "AuthorizeResolverPeer(request)" in resolve_source
    assert "peer_code_requirement_failed" in resolve_source
    assert "SecCodeCreateWithXPCMessage(request" in authorization_source
    assert "AllowedPeerIdentifier(peer_identity.identifier)" in authorization_source
    assert "SameSigningAuthorityAsBroker(peer_identity)" in authorization_source


def test_frame_broker_adhoc_resolver_fallback_requires_bundled_cdhash() -> None:
    source = _frame_broker_authorization_source()

    assert "MatchesBundledResolverCDHash(peer_identity)" in source
    assert "peer_identity.cdhash == bundled.cdhash" in source
    assert "peer_identity.identifier == bundled.identifier" in source
    assert "AllowedPeerIdentifier(identity.identifier)" in source


def test_macos_frame_transport_distinguishes_backpressure_from_route_failure() -> None:
    source = Path("nexus_web/cef/helper_src/macos/surface/macos_frame_transport.cc").read_text(encoding="utf-8")
    timeout_source = source.split("if (base_result == MACH_SEND_TIMED_OUT)", maxsplit=1)[1].split(
        "++counters_.route_failures", maxsplit=1
    )[0]

    assert "CloseMachPort();" not in timeout_source
    assert "++counters_.route_failures;\n  CloseMachPort();" in source


def test_macos_frame_transport_requires_complete_broker_channel() -> None:
    source = Path("nexus_web/cef/helper_src/macos/surface/macos_frame_transport.cc").read_text(encoding="utf-8")
    enabled_source = source.split("bool MacOSFrameTransport::FrameTransportEnabled() const", maxsplit=1)[1].split(
        "\n}",
        maxsplit=1,
    )[0]
    header = Path("nexus_web/cef/helper_src/macos/surface/macos_frame_transport.h").read_text(encoding="utf-8")

    assert 'frame_channel_.transport == "macos_xpc"' in enabled_source
    assert "!frame_channel_.broker_service.empty()" in enabled_source
    assert "!frame_channel_.channel_id.empty()" in enabled_source
    assert "!frame_channel_.auth_token.empty()" in enabled_source
    assert "DISALLOW_COPY_AND_ASSIGN(MacOSFrameTransport);" in header


def test_frame_broker_launch_agent_dry_run_writes_plist_without_launchctl(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    broker = app / "Contents" / "MacOS" / "NexusWebUIFrameBroker"
    broker.parent.mkdir(parents=True)
    broker.write_bytes(b"broker")
    broker.chmod(broker.stat().st_mode | 0o111)
    plist_dir = tmp_path / "LaunchAgents"
    monkeypatch.setattr(frame_broker, "_LAUNCH_AGENT_DIR", plist_dir)
    monkeypatch.setattr(frame_broker, "is_macos", lambda: True)

    def fail_launchctl(args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        raise AssertionError(args)

    monkeypatch.setattr(frame_broker, "_launchctl", fail_launchctl)

    result = frame_broker.ensure_frame_broker_launch_agent(_runtime_package(app), load=False)

    assert result.ok
    assert result.status == "plist_ready"
    assert result.plist_path is not None
    assert result.plist_path == plist_dir / f"{MACOS_FRAME_BROKER_SERVICE_NAME}.plist"
    assert result.plist_path.is_file()
    assert os.access(broker, os.X_OK)


def test_frame_broker_launch_agent_reports_missing_posix_user_id_without_launchctl(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    broker = app / "Contents" / "MacOS" / "NexusWebUIFrameBroker"
    broker.parent.mkdir(parents=True)
    broker.write_bytes(b"broker")
    broker.chmod(broker.stat().st_mode | 0o111)
    plist_dir = tmp_path / "LaunchAgents"

    def fail_launchctl(args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        raise AssertionError(args)

    monkeypatch.setattr(frame_broker, "_LAUNCH_AGENT_DIR", plist_dir)
    monkeypatch.setattr(frame_broker, "is_macos", lambda: True)
    monkeypatch.setattr(frame_broker, "_current_user_id", lambda: None)
    monkeypatch.setattr(frame_broker, "_launchctl", fail_launchctl)

    result = frame_broker.ensure_frame_broker_launch_agent(_runtime_package(app))

    assert not result.ok
    assert result.status is WebSessionErrorCode.LAUNCHCTL_USER_UNAVAILABLE
    plist_path = result.plist_path
    assert plist_path is not None
    assert plist_path == plist_dir / f"{MACOS_FRAME_BROKER_SERVICE_NAME}.plist"
    assert plist_path.is_file()


def test_frame_broker_launch_agent_reloads_when_plist_changes(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    app = tmp_path / "NexusWebUIRuntime.app"
    broker = app / "Contents" / "MacOS" / "NexusWebUIFrameBroker"
    broker.parent.mkdir(parents=True)
    broker.write_bytes(b"broker")
    broker.chmod(broker.stat().st_mode | 0o111)
    plist_dir = tmp_path / "LaunchAgents"
    plist_dir.mkdir()
    with (plist_dir / f"{MACOS_FRAME_BROKER_SERVICE_NAME}.plist").open("wb") as handle:
        plistlib.dump({"Label": MACOS_FRAME_BROKER_SERVICE_NAME, "ProgramArguments": ["/old/broker"]}, handle)
    calls: list[tuple[str, ...]] = []
    loaded = True

    def fake_launchctl(args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        nonlocal loaded
        calls.append(args)
        if args[0] == "print":
            return subprocess.CompletedProcess(args, 0 if loaded else 1, stdout="", stderr="")
        loaded = args[0] == "bootstrap"
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(frame_broker, "_LAUNCH_AGENT_DIR", plist_dir)
    monkeypatch.setattr(frame_broker, "is_macos", lambda: True)
    monkeypatch.setattr(frame_broker, "_current_user_id", lambda: 501)
    monkeypatch.setattr(frame_broker, "_launchctl", fake_launchctl)

    result = frame_broker.ensure_frame_broker_launch_agent(_runtime_package(app))

    assert result.ok
    assert result.status == "reloaded"
    assert calls == [
        ("print", "gui/501/io.nexuswebui.framebroker.v1"),
        ("bootout", "gui/501/io.nexuswebui.framebroker.v1"),
        ("print", "gui/501/io.nexuswebui.framebroker.v1"),
        ("bootstrap", "gui/501", str(plist_dir / f"{MACOS_FRAME_BROKER_SERVICE_NAME}.plist")),
    ]


def test_frame_broker_stop_reports_service_that_never_unloads(monkeypatch: MonkeyPatch) -> None:
    def launchctl(args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, "state = SIGTERMed", "")

    monkeypatch.setattr(frame_broker, "is_macos", lambda: True)
    monkeypatch.setattr(frame_broker, "_current_user_id", lambda: 501)
    monkeypatch.setattr(frame_broker, "_SERVICE_STOP_TIMEOUT_SECONDS", 0.0)
    monkeypatch.setattr(frame_broker, "_launchctl", launchctl)

    result = frame_broker.stop_frame_broker_service()

    assert not result.ok
    assert result.status is WebSessionErrorCode.LAUNCHCTL_FAILED
    assert "did not unload" in result.message


def _runtime_package(app: Path) -> WebRuntimePackageInfo:
    return WebRuntimePackageInfo(
        status=WebRuntimePackageStatus.AVAILABLE,
        provider="test",
        package_path=str(app),
        helper_path=str(app),
        helper_executable=str(app / "Contents" / "MacOS" / "NexusWebUIRuntime"),
        platform="macos",
        arch="arm64",
        runtime_version="test",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=3,
        build_kind="test",
        data_root=None,
        message="ok",
    )
