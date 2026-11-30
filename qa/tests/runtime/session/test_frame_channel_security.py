"""Coverage for frame/control channel hardening.

Most cases exercise the host-side, fully testable Windows half of the scheme:
key generation, the shared-memory delivery blob, control-command signing, the
per-surface frame key derivation, and the guarantee that no key material reaches
the command line, environment, or helper control channel. The native and helper
verifiers live in C/C++ and cannot run here, so the cross-language wire contract
is guarded with source-level assertions.
"""

from __future__ import annotations

import hmac
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web.cef import commands, secret_keys
from nexus_web.cef import control as control_module
from nexus_web.cef.args import HelperFrameChannel, HelperSurfaceLaunch, helper_command, helper_environment
from nexus_web.cef.commands import request_helper_create_surface, request_helper_quit
from nexus_web.cef.control import close_helper_control_writer, helper_control_fifo, register_windows_control_pipe_writer
from nexus_web.contracts.native_surface import WebFrameChannelConfig
from nexus_web.identity.paths import WebHelperDataPaths
from nexus_web.native.abi import NEXUS_WEB_FRAME_TRANSPORT_WINDOWS_SHARED_MEMORY
from nexus_web.native.bridge_contract import WINDOWS_SHARED_FRAME_CHANNEL_PREFIX
from nexus_web.runtime.helper.ports import HelperLeasePort, HelperSessionRegistryPort
from nexus_web.runtime.session.state.store import WebSessionStore
from nexus_web.runtime.session.surface import frame_channel as frame_channel_module
from nexus_web.runtime.session.surface.native_bridge import SurfaceBridgeCoordinator
from nexus_web.runtime.session.visible.startup import SessionStartupCoordinator
from nexus_web.runtime.session.visible.state import VisibleSessionState
from nexus_web.runtime.session.visible.surface_transactions import VisibleSurfaceTransactions
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from qa.tests.runtime._runtime_fixtures import (
    _config,
    _helper_paths,
    _ignore_thread_cancel,
    _ignore_windows_handle,
    _record_pipe_writes,
)
from qa.tests.runtime._runtime_test_state import reset_host_frame_master_key

_HELPER_SRC = Path("nexus_web/cef/helper_src/windows/runtime/src")
_NATIVE_SRC = Path("nexus_web/native/src/windows")


def _host_is_windows() -> bool:
    return True


def _host_is_not_windows() -> bool:
    return False


def _c_function_body(source: str, signature: str) -> str:
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening : index + 1]
    raise AssertionError(f"function body not found: {signature}")


def _wait_for_pipe_line(writes: list[bytes]) -> str:
    deadline = time.monotonic() + 1.0
    while not writes and time.monotonic() < deadline:
        time.sleep(0.01)
    assert writes
    return writes[0].decode("utf-8").strip()


# --- key generation, derivation, signing -----------------------------------


def test_generated_keys_are_independent_csprng_material() -> None:
    first = secret_keys.generate_helper_secret_keys()
    second = secret_keys.generate_helper_secret_keys()
    assert len(first.control_key) == len(first.frame_master_key) == secret_keys.KEY_SIZE
    assert first.control_key != first.frame_master_key
    assert first.control_key != second.control_key
    assert first.frame_master_key != second.frame_master_key


def test_hmac_matches_rfc4231_vector() -> None:
    # RFC 4231 test case 1.
    key = bytes.fromhex("0b" * 20)
    expected = "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7"
    assert secret_keys.hmac_sha256_hex(key, "Hi There") == expected
    assert secret_keys.hmac_sha256_hex(key, b"Hi There") == expected


def test_surface_frame_key_is_deterministic_per_surface_and_epoch() -> None:
    master = secret_keys.generate_helper_secret_keys().frame_master_key
    one = secret_keys.derive_surface_frame_key_hex(master, "surface-a", "ep1")
    again = secret_keys.derive_surface_frame_key_hex(master, "surface-a", "ep1")
    other_surface = secret_keys.derive_surface_frame_key_hex(master, "surface-b", "ep1")
    other_epoch = secret_keys.derive_surface_frame_key_hex(master, "surface-a", "ep2")
    assert one == again and len(one) == 64
    assert one != other_surface  # per-surface isolation
    assert one != other_epoch  # per-session isolation (resize/rebuild)
    # The derived key equals HMAC(master, "surface_id:epoch") so the native slot
    # and the helper can both reconstruct it from the same inputs.
    assert one == hmac.new(master, b"surface-a:ep1", "sha256").hexdigest()


def test_signed_control_line_verifies_and_round_trips() -> None:
    control_key = secret_keys.generate_helper_secret_keys().control_key
    base = "v2 7 - quit"
    signed = secret_keys.sign_control_line(control_key, base)
    prefix, mac = signed.rsplit(" ", 1)
    assert prefix == base
    assert hmac.compare_digest(mac, secret_keys.hmac_sha256_hex(control_key, prefix))
    # A tampered command no longer matches its mac.
    assert not hmac.compare_digest(mac, secret_keys.hmac_sha256_hex(control_key, "v2 8 - quit"))


def test_secret_blob_layout_matches_helper_reader() -> None:
    keys = secret_keys.generate_helper_secret_keys()
    blob = secret_keys.helper_secret_blob(keys)
    assert len(blob) == secret_keys.SECRET_BLOB_SIZE == 68
    assert blob[:4] == secret_keys.SECRET_BLOB_MAGIC == b"NXK1"
    assert blob[4:36] == keys.control_key
    assert blob[36:68] == keys.frame_master_key


def test_host_frame_master_key_is_stable_then_resettable() -> None:
    reset_host_frame_master_key()
    first = secret_keys.host_frame_master_key()
    assert secret_keys.host_frame_master_key() is first
    reset_host_frame_master_key()
    assert secret_keys.host_frame_master_key() is not first


def test_control_key_is_fresh_per_launch() -> None:
    # A new control key each launch closes the cross-restart replay window: an
    # old signed command cannot verify against a restarted helper's new key.
    assert secret_keys.generate_control_key() != secret_keys.generate_control_key()
    assert len(secret_keys.generate_control_key()) == secret_keys.KEY_SIZE


# --- control-command signing chokepoint ------------------------------------


@pytest.mark.skipif(
    os.name != "nt",
    reason="Windows control pipe writer is only active on Windows",
)
def test_control_command_is_signed_when_control_key_present(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    helper_paths = _helper_paths(tmp_path)
    control_key = secret_keys.generate_helper_secret_keys().control_key
    config = _config(helper_paths, control_key=control_key)
    writes: list[bytes] = []
    monkeypatch.setattr(control_module, "is_macos", lambda: False)
    monkeypatch.setattr(control_module, "is_windows", lambda: True)
    monkeypatch.setattr(control_module, "write_windows_pipe", _record_pipe_writes(writes))
    monkeypatch.setattr(control_module, "close_windows_handle", _ignore_windows_handle)
    monkeypatch.setattr(control_module, "cancel_synchronous_io_for_thread", _ignore_thread_cancel)
    register_windows_control_pipe_writer(helper_paths, 4242)

    try:
        result = request_helper_quit(config, sequence=5)
        assert result.ok

        line = _wait_for_pipe_line(writes)
        prefix, mac = line.rsplit(" ", 1)
        assert prefix == "v2 5 - quit"
        assert hmac.compare_digest(mac, secret_keys.hmac_sha256_hex(control_key, prefix))
        assert not helper_control_fifo(helper_paths).exists()
    finally:
        close_helper_control_writer(helper_paths)


@pytest.mark.skipif(
    os.name != "nt",
    reason="Windows control pipe writer is only active on Windows",
)
def test_control_command_unsigned_without_control_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)  # no control_key
    writes: list[bytes] = []
    monkeypatch.setattr(control_module, "is_macos", lambda: False)
    monkeypatch.setattr(control_module, "is_windows", lambda: True)
    monkeypatch.setattr(control_module, "write_windows_pipe", _record_pipe_writes(writes))
    monkeypatch.setattr(control_module, "close_windows_handle", _ignore_windows_handle)
    monkeypatch.setattr(control_module, "cancel_synchronous_io_for_thread", _ignore_thread_cancel)
    register_windows_control_pipe_writer(helper_paths, 4242)

    try:
        assert request_helper_quit(config, sequence=5).ok
        assert _wait_for_pipe_line(writes) == "v2 5 - quit"
        assert not helper_control_fifo(helper_paths).exists()
    finally:
        close_helper_control_writer(helper_paths)


def test_control_command_signing_chokepoint_signs_on_any_platform(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Capture the line at the write chokepoint so the host-side signing wiring is
    # verified on POSIX too, where the real FIFO sink needs a live reader.
    helper_paths = _helper_paths(tmp_path)
    control_key = secret_keys.generate_helper_secret_keys().control_key
    config = _config(helper_paths, control_key=control_key)
    written: list[str] = []

    def capture(paths: WebHelperDataPaths, line: str) -> None:
        del paths
        written.append(line)

    monkeypatch.setattr(commands, "write_helper_control_line", capture)

    assert request_helper_quit(config, sequence=5).ok

    assert len(written) == 1
    prefix, mac = written[0].strip().rsplit(" ", 1)
    assert prefix == "v2 5 - quit"
    assert hmac.compare_digest(mac, secret_keys.hmac_sha256_hex(control_key, prefix))


def test_control_command_chokepoint_stays_unsigned_without_control_key(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)  # no control_key
    written: list[str] = []

    def capture(paths: WebHelperDataPaths, line: str) -> None:
        del paths
        written.append(line)

    monkeypatch.setattr(commands, "write_helper_control_line", capture)

    assert request_helper_quit(config, sequence=5).ok
    assert [entry.strip() for entry in written] == ["v2 5 - quit"]


# --- no key material leaks to command line / environment / helper channel ----


def test_keys_never_appear_in_command_or_environment(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    keys = secret_keys.generate_helper_secret_keys()
    config = _config(
        helper_paths,
        control_key=keys.control_key,
        key_section_handle=4242,
        process_token="process.token",
    )

    command = helper_command(config)
    environment = helper_environment(config, base={})

    secrets_hex = (keys.control_key.hex(), keys.frame_master_key.hex())
    for blob in (*command, *environment.values()):
        for secret_hex in secrets_hex:
            assert secret_hex not in blob

    # Only the non-secret handle value is delivered on the command line.
    assert any(arg == "--nexus-web-ui-key-handle=4242" for arg in command)


def test_helper_command_omits_macos_frame_diagnostic_switches_by_default(tmp_path: Path) -> None:
    command = helper_command(_config(_helper_paths(tmp_path)))

    forbidden_switches = (
        "--nexus-web-ui-iosurface-info-file",
        "--nexus-web-ui-stream-seconds",
        "--nexus-web-ui-stats-file",
        "--nexus-web-ui-stream-file",
        "--nexus-web-ui-stream-mmap-file",
        "--nexus-web-ui-stream-rgba-float",
    )
    for switch in forbidden_switches:
        assert not any(arg == switch or arg.startswith(f"{switch}=") for arg in command)


def test_windows_helper_timeout_default_no_longer_depends_on_stream_seconds_switch() -> None:
    config_source = (_HELPER_SRC / "contract" / "helper_config.h").read_text(encoding="utf-8")
    parser_source = (_HELPER_SRC / "app" / "command_line_config.cc").read_text(encoding="utf-8")

    assert "int timeout_ms = 86400000;" in config_source
    assert 'ParseSwitchInt(command_line, "timeout-ms", nullptr, options.timeout_ms)' in parser_source
    assert 'ParseSwitchInt(command_line, "nexus-web-ui-stream-seconds"' in parser_source


def test_windows_frame_key_is_dropped_from_helper_channel() -> None:
    derived = "ab" * 32
    frame_channel = WebFrameChannelConfig.windows_shared_memory(
        channel_id=f"{WINDOWS_SHARED_FRAME_CHANNEL_PREFIX}slot:epoch1",
        runtime_id="runtime.main",
        helper_key="helper.main",
        session_id="ses_main",
        slot_index=1,
        auth_token=derived,
    )
    # The native slot config keeps the key; the helper channel must not carry it.
    assert frame_channel.auth_token == derived
    helper_channel = frame_channel_module._helper_frame_channel(frame_channel)
    assert helper_channel.transport == "windows_shared_memory"
    assert helper_channel.auth_token == ""
    # The helper self-generates the shared-memory object names from the channel
    # id; it is handed no host file path.
    assert helper_channel.frame_file == ""


def test_windows_create_surface_command_chokepoint_drops_frame_secret_and_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)
    written: list[str] = []

    def capture(paths: WebHelperDataPaths, line: str) -> None:
        del paths
        written.append(line)

    monkeypatch.setattr(commands, "write_helper_control_line", capture)

    result = request_helper_create_surface(
        config,
        sequence=9,
        surface=HelperSurfaceLaunch(
            surface_id="surface.main",
            url="https://example.test/",
            frame_channel=HelperFrameChannel(
                transport="windows_shared_memory",
                channel_id=f"{WINDOWS_SHARED_FRAME_CHANNEL_PREFIX}slot_main:epoch1",
                auth_token="must_not_leave_process",
                frame_file="C:/tmp/must_not_leave_process/ignored.txt",
            ),
            width=640,
            height=480,
        ),
        browser_state_key="runtime/default",
    )

    assert result.ok
    assert len(written) == 1
    fields = written[0].strip().split()
    assert fields[6:11] == [
        "windows_shared_memory",
        f"{WINDOWS_SHARED_FRAME_CHANNEL_PREFIX}slot_main:epoch1",
        "-",
        "-",
        "-",
    ]
    assert "must_not_leave_process" not in written[0]


def test_helper_launch_command_omits_surface_frame_arguments(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)
    command = helper_command(config)
    forbidden_prefixes = (
        "--nexus-web-ui-url=",
        "--nexus-web-ui-surface-id=",
        "--nexus-web-ui-browser-state-key=",
        "--nexus-web-ui-frame-transport=",
        "--nexus-web-ui-frame-channel-id=",
        "--nexus-web-ui-frame-auth-token=",
        "--nexus-web-ui-frame-broker-service=",
        "--nexus-web-ui-frame-file=",
        "--nexus-web-ui-width=",
        "--nexus-web-ui-height=",
        "--nexus-web-ui-device-scale-factor=",
    )
    assert "--nexus-web-ui-transparent" not in command
    for prefix in forbidden_prefixes:
        assert not any(arg.startswith(prefix) for arg in command)


# --- per-surface derivation in frame channel construction (Windows branch) ---


def test_windows_frame_channel_uses_derived_per_surface_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(frame_channel_module, "is_windows", _host_is_windows)

    def _build(epoch: str) -> WebFrameChannelConfig:
        return frame_channel_module._frame_channel_config(
            runtime_id="web_runtime_test",
            process_token=None,
            helper_key="shared",
            session_id="ses_main",
            slot_id=3,
            surface_id="surface.main",
            epoch=epoch,
        )

    frame_channel = _build("epoch_one")
    assert frame_channel.transport == NEXUS_WEB_FRAME_TRANSPORT_WINDOWS_SHARED_MEMORY
    # The channel id encodes the Windows shared-memory transport, suffix, and epoch.
    assert frame_channel.channel_id.startswith(WINDOWS_SHARED_FRAME_CHANNEL_PREFIX)
    assert frame_channel.channel_id.endswith(":epoch_one")
    assert frame_channel.frame_file == ""
    expected = secret_keys.derive_surface_frame_key_hex(
        secret_keys.host_frame_master_key(), "surface.main", "epoch_one"
    )
    assert frame_channel.auth_token == expected and len(frame_channel.auth_token) == 64
    # A different slot-session epoch yields a different channel id and key.
    other = _build("epoch_two")
    assert other.channel_id != frame_channel.channel_id
    assert other.auth_token != frame_channel.auth_token


def test_macos_frame_channel_uses_non_empty_fallback_auth_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(frame_channel_module, "is_windows", _host_is_not_windows)

    frame_channel = frame_channel_module._frame_channel_config(
        runtime_id="web_runtime_test_123",
        process_token=None,
        helper_key="shared",
        session_id="ses_main",
        slot_id=3,
        surface_id="surface-main",
        epoch="unused-on-macos",  # macOS uses the broker token, not the frame epoch
    )

    assert frame_channel.auth_token == "web_runtime_test_123"


def test_slot_session_epoch_is_fresh_on_rebuild_stable_on_resize() -> None:
    surface_bridge = SimpleNamespace(teardown_scheduler=None)
    transactions = VisibleSurfaceTransactions(
        runtime_id="runtime-test",
        process_token=None,
        helper_lifecycle=cast(HelperLeasePort, object()),
        helper_registry=cast(HelperSessionRegistryPort, object()),
        session_store=cast(WebSessionStore, object()),
        surface_bridge=cast(SurfaceBridgeCoordinator, surface_bridge),
        visible_state=VisibleSessionState(),
        startup=cast(SessionStartupCoordinator, object()),
        webui_pump=cast(WebUIEventPump, object()),
    )

    created = transactions._slot_session_epoch("ses_main", refresh=True)
    resized = transactions._slot_session_epoch("ses_main", refresh=False)
    rebuilt = transactions._slot_session_epoch("ses_main", refresh=True)

    assert resized == created
    assert rebuilt != created


# --- shared-memory delivery (Windows only) ----------------------------------


@pytest.mark.skipif(os.name != "nt", reason="shared-memory section is Windows-only")
def test_inheritable_key_section_round_trips() -> None:
    import ctypes
    from collections.abc import Callable
    from ctypes import wintypes
    from typing import cast

    from nexus_web.cef.windows_lifecycle import (
        close_windows_handle,
        create_inheritable_key_section,
    )

    keys = secret_keys.generate_helper_secret_keys()
    blob = secret_keys.helper_secret_blob(keys)
    handle = create_inheritable_key_section(blob)
    assert handle and handle > 0
    try:
        # ctypes.WinDLL exists only on Windows; reach it dynamically so the type
        # checkers (which scan this body even though the test is skipped off
        # Windows) treat kernel32 as a CDLL. Mirrors nexus_web.cef.windows_lifecycle.
        win_dll_factory = cast(Callable[..., ctypes.CDLL], getattr(ctypes, "WinDLL", None))
        kernel32 = win_dll_factory("kernel32", use_last_error=True)
        kernel32.MapViewOfFile.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_size_t,
        ]
        kernel32.MapViewOfFile.restype = wintypes.LPVOID
        kernel32.UnmapViewOfFile.argtypes = [wintypes.LPCVOID]
        view = kernel32.MapViewOfFile(wintypes.HANDLE(handle), 0x0004, 0, 0, len(blob))
        assert view
        try:
            assert ctypes.string_at(view, len(blob)) == blob
        finally:
            kernel32.UnmapViewOfFile(ctypes.c_void_p(view))
    finally:
        close_windows_handle(handle)


# --- cross-language wire contract guards (source-level) ---------------------


def test_native_verifies_frame_mac_before_import() -> None:
    transaction = (_NATIVE_SRC / "nexus_web_bridge_windows_vk_transaction.cpp").read_text(encoding="utf-8")
    util = (_NATIVE_SRC / "nexus_web_bridge_windows_util.c").read_text(encoding="utf-8")
    body = _c_function_body(transaction, "int PrepareAuthenticatedFrame")
    orchestration = _c_function_body(transaction, "int ImportFrame")
    assert "nexus_bridge_verify_frame_mac(slot, frame_text)" in body
    # Only side-effect-free envelope parsing may run before the MAC gate. Host,
    # device, token, replay and resource work all consume authenticated fields.
    assert body.index("ParseFrameEnvelope(frame_text, &prepared->envelope)") < body.index(
        "nexus_bridge_verify_frame_mac(slot, frame_text)"
    )
    assert body.index("nexus_bridge_verify_frame_mac(slot, frame_text)") < body.index("ParseAuthenticatedFrame(")
    assert body.index("ParseAuthenticatedFrame(") < body.index("GetBorrowedBlenderVkContext(")
    assert body.index("GetBorrowedBlenderVkContext(") < body.index("ParseFrameSourceIdentity(")
    assert orchestration.index("PrepareAuthenticatedFrame(") < orchestration.index(
        "ValidateExternalCapabilityIfNeeded("
    )
    assert orchestration.index("ValidateExternalCapabilityIfNeeded(") < orchestration.index("PrepareFrameState(")
    assert orchestration.index("PrepareFrameState(") < orchestration.index("ImportRingEntry(")
    authenticated = _c_function_body(transaction, "int ParseAuthenticatedFrame")
    assert "frame->host_pid != static_cast<std::uint64_t>(GetCurrentProcessId())" in authenticated
    assert 'strstr(frame_text, "\\nframe_mac=")' in util
    assert "nexus_bridge_constant_time_equals" in util
    assert "mac_value[64] != '\\n' || mac_value[65] != '\\0'" in util


def test_native_slot_requires_frame_key() -> None:
    start = (_NATIVE_SRC / "nexus_web_bridge_windows.c").read_text(encoding="utf-8")
    slot = (_NATIVE_SRC / "nexus_web_bridge_windows_slot.c").read_text(encoding="utf-8")
    internal = (_NATIVE_SRC / "nexus_web_bridge_windows_internal.h").read_text(encoding="utf-8")
    start_body = _c_function_body(start, "NEXUS_WEB_BRIDGE_API int nexus_web_bridge_slot_start")
    body = _c_function_body(slot, "int nexus_bridge_prepare_windows_cef_gpu_slot_candidate")
    assert "nexus_bridge_prepare_windows_cef_gpu_slot_candidate" in start_body
    assert "nexus_bridge_shared_frame_channel_from_slot_config(config, candidate)" in body
    assert "nexus_bridge_frame_key_from_slot_config" in body
    assert "frame_mac windows frame auth key missing or invalid" in body
    # The slot-start fail-closed gate requires a full-length decoded key.
    assert "candidate->frame_key_len != NEXUS_WEB_BRIDGE_FRAME_KEY_SIZE" in body
    assert "NEXUS_WEB_BRIDGE_FRAME_KEY_SIZE = 32" in internal


def test_helper_verifies_control_mac() -> None:
    source = (_HELPER_SRC / "runtime/helper_runtime.cc").read_text(encoding="utf-8")
    body = _c_function_body(source, "void HelperRuntime::HandleControlLine")
    assert "options_.control_key.empty()" in body
    assert "HmacSha256Hex(options_.control_key, base)" in body
    assert "ConstantTimeEquals(expected, mac)" in body


def test_helper_reads_keys_from_inherited_handle_main_process_only() -> None:
    entry = Path("nexus_web/cef/helper_src/windows/runtime/src/nexus_web_ui_runtime_windows.cpp").read_text(
        encoding="utf-8"
    )
    channel = (_HELPER_SRC / "win/secret_channel.cc").read_text(encoding="utf-8")
    # Main-process-only: the inherited key handle is read when the command line
    # has NO "type" switch (the browser process). The leading "!" is the whole
    # point, so lock it -- a flip to the child-process branch must fail here.
    assert 'const bool is_cef_subprocess = command_line->HasSwitch("type")' in entry
    assert "if (!is_cef_subprocess && options.key_mapping_handle != 0)" in entry
    assert "ClearMainProcessInheritedHandleFlags(options)" in entry
    assert "ReadInheritedHelperKeys(options.key_mapping_handle)" in entry
    assert "MapViewOfFile" in channel and "kMagic[4] = {" in channel
    # Fail closed: a delivered-but-unreadable key channel must refuse to start
    # rather than fall back to the unauthenticated legacy path.
    assert "key_channel_failed" in entry
    assert "key_channel_unreadable" in entry


def test_helper_writes_frame_mac() -> None:
    sink = (_HELPER_SRC / "frame/frame_handoff_sink.cc").read_text(encoding="utf-8")
    events = (_HELPER_SRC / "runtime/helper_runtime_events.cc").read_text(encoding="utf-8")
    assert '"frame_mac=" << frame_mac' in sink
    # The frame key folds in the per-session epoch: HMAC(master, "surface:epoch").
    assert 'surface->surface_id + ":" + surface->frame_epoch' in events


def test_frame_descriptor_publish_uses_shared_memory_on_hot_path() -> None:
    sink = (_HELPER_SRC / "frame/frame_handoff_sink.cc").read_text(encoding="utf-8")

    assert "WriteSharedFrameDescriptor" in sink
    assert "FlushFileBuffers" not in sink


def test_helper_self_generates_shared_memory_channel_and_uses_session_epoch() -> None:
    surface = (_HELPER_SRC / "runtime/helper_runtime_surface.cc").read_text(encoding="utf-8")
    # F3: the helper derives the shared-memory object name from the channel id's
    # slot suffix, never trusting a host-supplied path. Frame delivery is polled;
    # there is deliberately no unconsumed kernel event.
    assert "ParseWindowsFrameChannel(frame_channel_id" in surface
    assert 'BuildFrameObjectName("Descriptor", slot_suffix, epoch)' in surface
    assert "CreateFileMappingW" in surface
    assert "MapViewOfFile" in surface
    assert "CreateEventW" not in surface
    assert "PathIsSafeWithinRoot(options_.result_dir" not in surface
    assert "options_.frame_file" not in surface
    # F2: a changed session epoch invalidates the cached per-surface frame key.
    assert "surface.frame_epoch != selected_epoch" in surface
    assert "surface.frame_key_derived = false" in surface


def test_frame_channel_resources_close_mapping_handles() -> None:
    surface = (_HELPER_SRC / "runtime/helper_runtime_surface.cc").read_text(encoding="utf-8")
    surface_header = (_HELPER_SRC / "runtime/helper_runtime.h").read_text(encoding="utf-8")
    slot = (_NATIVE_SRC / "nexus_web_bridge_windows_slot.c").read_text(encoding="utf-8")

    assert "ScopedMappedView frame_shared_view" in surface_header
    assert "ScopedKernelHandle frame_shared_mapping" in surface_header
    assert "ScopedKernelHandle frame_event" not in surface_header
    assert "surface->frame_shared_view.Reset()" in surface
    assert "surface->frame_shared_mapping.Reset()" in surface
    assert "surface->frame_event.Reset()" not in surface
    assert "DeleteFileW(surface" not in surface
    assert "UnmapViewOfFile(slot->frame_shared_memory)" in slot
    assert "nexus_bridge_close_handle(&slot->frame_shared_mapping)" in slot
    assert "nexus_bridge_close_handle(&slot->frame_event)" not in slot


def test_helper_current_user_security_attributes_use_matching_narrow_owners() -> None:
    source = (_HELPER_SRC / "frame/windows_frame_service_d3d11.cc").read_text(encoding="utf-8")
    body = _c_function_body(source, "struct CurrentUserSecurityAttributes")

    assert "ScopedKernelHandle token" in body
    assert "ScopedLocalMemory<wchar_t> sid_text" in body
    assert "ScopedLocalMemory<void> descriptor" in body
    assert "CloseHandle(token)" not in body
    assert "LocalFree(sid_text)" not in body


def test_host_control_key_is_per_launch_not_process_global() -> None:
    owner = Path("nexus_web/runtime/helper/process_owner.py").read_text(encoding="utf-8")
    secrets_src = Path("nexus_web/cef/secret_keys.py").read_text(encoding="utf-8")
    # F1: control key is freshly generated per launch (kills cross-restart
    # replay); only the frame master stays process-global.
    assert "control_key=generate_control_key()" in owner
    assert "frame_master_key=host_frame_master_key()" in owner
    assert "host_helper_secret_keys" not in secrets_src
