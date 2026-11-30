"""Windows native bridge source invariants."""

from __future__ import annotations

from qa.tests._paths import REPO_ROOT

_REPO_ROOT = REPO_ROOT
_WINDOWS_BRIDGE_SOURCE_ROOT = _REPO_ROOT / "nexus_web/native/src/windows"
_WINDOWS_BRIDGE_BUILD_SCRIPT = _REPO_ROOT / "nexus_web/build_scripts/windows/Build-WindowsBridgeMinimal.ps1"
_WINDOWS_FRAME_SHARED_HEADER = _REPO_ROOT / "nexus_web/native/include/nexus_web_windows_frame_shared.h"
_WINDOWS_HELPER_FRAME_ROOT = _REPO_ROOT / "nexus_web/cef/helper_src/windows/runtime/src/frame"
_WINDOWS_BRIDGE_SOURCES = {
    "main": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows.c",
    "symbols": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_symbols.c",
    "upstream": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_upstream.c",
    "util": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_util.c",
    "slot": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_slot.c",
    "cursor": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_cursor.c",
    "teardown": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_teardown.c",
    "token": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_token.c",
    "vk": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_vk.c",
    "vk_sync": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_vk_sync.c",
    "gl": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_gl.c",
    "gl_quarantine": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_gl_quarantine.c",
    "gl_resource": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_gl_resource.c",
    "cpp_shim": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_cpp_shim.cpp",
    "resource": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_resource.cpp",
    "vk_context": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_vk_context.cpp",
    "vk_external": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_vk_external.cpp",
    "vk_resource": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_vk_resource.cpp",
    "vk_transaction": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_vk_transaction.cpp",
    "raii": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_raii.h",
    "vk_external_h": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_vk_external.h",
    "vk_owner": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_vk_owner.h",
    "vk_state": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_vk_state.h",
    "internal": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_internal.h",
    "vk_internal": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_vk_internal.h",
    "gl_internal": _WINDOWS_BRIDGE_SOURCE_ROOT / "nexus_web_bridge_windows_gl_internal.h",
}


def _windows_bridge_source(name: str) -> str:
    return _WINDOWS_BRIDGE_SOURCES[name].read_text(encoding="utf-8")


def _windows_bridge_source_set() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in _WINDOWS_BRIDGE_SOURCES.values())


def test_windows_bridge_reads_blender_texture_format_as_one_byte() -> None:
    source = _windows_bridge_source("vk_transaction")

    assert "const std::uint32_t blender_format = *(" in source
    assert "static_cast<const std::uint8_t*>(slot->texture)" in source
    assert "nexus_bridge_read_vk_format_field" not in source
    assert "*(VkFormat*)((uint8_t*)object + offset)" not in source


def test_windows_bridge_normalizes_blender_texture_format_not_vk_format() -> None:
    source = _windows_bridge_source("vk_transaction")

    assert "blender_format) !=\n      constants->texture_format_unorm_8_8_8_8" in source
    assert "request.target_format = VK_FORMAT_R8G8B8A8_UNORM" in source
    assert "g_blender_gpu_constants" not in source


def test_windows_bridge_vulkan_unit_uses_explicit_gpu_dependencies() -> None:
    source = _windows_bridge_source("vk_transaction")
    resource = _windows_bridge_source("vk_resource")

    assert "g_blender_gpu_offsets" not in source
    assert "g_blender_gpu_constants" not in source
    assert "nexus_bridge_free_windows_cef_gpu_slot" not in source
    assert "const NexusBlenderGpuOffsets* offsets" in source
    assert "const NexusBlenderGpuConstants* constants" in source
    assert "slot->vk_device_lifetime_unknown = 1u" in resource
    transition = resource.split("int PrepareDeviceTransition", maxsplit=1)[1].split("}  // namespace", maxsplit=1)[0]
    assert "nexus_bridge_release_windows_cef_gpu_slot_texture(" not in transition


def test_windows_bridge_base_utilities_do_not_include_vulkan() -> None:
    util_source = _windows_bridge_source("util")
    slot_source = _windows_bridge_source("slot")
    internal_header = _windows_bridge_source("internal")

    assert "vulkan" not in util_source.lower()
    assert "vkDestroy" not in slot_source
    assert "vkFreeMemory" not in slot_source
    assert "vkGetFenceStatus" not in slot_source
    assert "VK_USE_PLATFORM" not in internal_header
    assert "#include <vulkan/vulkan.h>" not in internal_header


def test_windows_bridge_abi_exports_stay_in_owning_units() -> None:
    main_source = _windows_bridge_source("main")
    non_main_source = "\n".join(
        _windows_bridge_source(name)
        for name in (
            "upstream",
            "symbols",
            "util",
            "slot",
            "vk",
            "vk_sync",
            "gl",
            "gl_quarantine",
            "gl_resource",
            "cpp_shim",
            "resource",
            "vk_resource",
            "vk_transaction",
            "internal",
            "vk_internal",
            "gl_internal",
        )
    )

    assert "NEXUS_WEB_BRIDGE_API const char* nexus_web_bridge_version" in main_source
    assert "NEXUS_WEB_BRIDGE_API int nexus_web_bridge_upstream_copy_ready_and_consume" in main_source
    assert "NEXUS_WEB_BRIDGE_API int nexus_web_bridge_windows_cursor_apply" in _windows_bridge_source("cursor")
    assert "NEXUS_WEB_BRIDGE_API int nexus_web_bridge_windows_cursor_release" in _windows_bridge_source("cursor")
    assert "NEXUS_WEB_BRIDGE_API" not in non_main_source


def test_windows_bridge_build_script_links_split_units() -> None:
    build_script = _WINDOWS_BRIDGE_BUILD_SCRIPT.read_text(encoding="utf-8")

    for name in (
        "main",
        "upstream",
        "symbols",
        "util",
        "slot",
        "cursor",
        "vk",
        "vk_sync",
        "gl",
        "gl_quarantine",
        "gl_resource",
        "cpp_shim",
        "resource",
        "vk_resource",
        "vk_transaction",
    ):
        assert _WINDOWS_BRIDGE_SOURCES[name].name in build_script

    for library in ("gdi32.lib", "user32.lib", "comctl32.lib"):
        assert library in build_script
    assert "ERROR: cursor lease fixture not found" in build_script
    assert "cursor lease fixture: PASS" in build_script


def test_windows_bridge_source_set_contains_required_split_units() -> None:
    source_set = _windows_bridge_source_set()

    assert "nexus_bridge_import_d3d11_frame_to_vk_texture" in source_set
    assert "nexus_bridge_upstream_copy_ready_and_consume" in source_set
    assert "nexus_bridge_clear_windows_cef_gpu_slot" in source_set
    assert "nexus_bridge_copy_message" in source_set


def test_windows_frame_channel_v2_uses_one_shot_helper_source_tokens() -> None:
    shared_header = _WINDOWS_FRAME_SHARED_HEADER.read_text(encoding="utf-8")
    helper_sink = (_WINDOWS_HELPER_FRAME_ROOT / "frame_handoff_sink.cc").read_text(encoding="utf-8")
    helper_token = (_WINDOWS_HELPER_FRAME_ROOT / "windows_frame_service_token.cc").read_text(encoding="utf-8")
    helper_cmake = (_REPO_ROOT / "nexus_web/cef/helper_src/windows/runtime/CMakeLists.txt").read_text(encoding="utf-8")
    bridge_resource = _windows_bridge_source("resource")
    bridge_token = _windows_bridge_source("token")
    import_sources = _windows_bridge_source("vk_transaction") + _windows_bridge_source("gl")
    token_race_fixture = (_REPO_ROOT / "qa/fixtures/windows_frame_token_claim_race.cpp").read_text(encoding="utf-8")
    bridge_build = _WINDOWS_BRIDGE_BUILD_SCRIPT.read_text(encoding="utf-8")

    assert "NEXUS_WEB_WINDOWS_FRAME_SHARED_VERSION = 2" in shared_header
    for state in ("PREPARED", "OFFERED", "CLAIMED", "CONSUMED", "REVOKED"):
        assert f"NEXUS_WEB_WINDOWS_FRAME_TOKEN_{state}" in shared_header
    for field in (
        "helper_pid",
        "helper_session_id",
        "helper_creation_time",
        "helper_source_handle",
        "token_sequence",
    ):
        assert f'payload << "{field}=' in helper_sink
    assert 'payload << "remote_handle=' not in helper_sink
    assert 'payload << "shared_name=' not in helper_sink
    assert "windows_frame_service_token.cc" in helper_cmake
    assert "NEXUS_WEB_WINDOWS_FRAME_TOKEN_REVOKED" in helper_token
    assert "NEXUS_WEB_WINDOWS_FRAME_TOKEN_CONSUMED" in helper_token

    assert "PROCESS_DUP_HANDLE | PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE" in bridge_resource
    assert "GetProcessTimes" in bridge_resource
    assert "ProcessIdToSessionId" in bridge_resource
    assert "NEXUS_WEB_WINDOWS_FRAME_TOKEN_CLAIMED" in bridge_resource
    assert "DuplicateHandle" in bridge_resource
    assert "NEXUS_WEB_WINDOWS_FRAME_TOKEN_CONSUMED" in bridge_resource
    assert "nexus_bridge_open_pending_frame_import_handle" in import_sources
    assert "nexus_bridge_prepare_pending_frame_source_handle" in _windows_bridge_source("slot")
    assert "nexus_bridge_take_pending_frame_source_handle" in import_sources
    assert "nexus_bridge_finalize_claimed_frame_token" in bridge_resource
    assert "NEXUS_WEB_WINDOWS_FRAME_TOKEN_OFFERED" in bridge_token
    assert "nexus_bridge_finalize_claimed_frame_token" in token_race_fixture
    assert "token race fixture: PASS" in bridge_build
    assert 'find_value(frame_text, "remote_handle")' not in import_sources
    assert 'find_value(frame_text, "shared_name")' not in import_sources


def test_windows_vulkan_replay_gate_precedes_device_transition() -> None:
    source = _windows_bridge_source("vk_transaction")
    sync_source = _windows_bridge_source("vk_sync")
    state_source = _windows_bridge_source("vk_state")

    assert "nexus_bridge_vk_frame_order_decision" in sync_source
    assert "NEXUS_BRIDGE_VK_FRAME_ORDER_STALE" in state_source
    assert source.index("nexus_bridge_validate_vk_frame_order") < source.index(
        "nexus_bridge_vk_prepare_device_transition"
    )
    assert "vkWaitForFences" not in sync_source
    assert "vkGetFenceStatus" in sync_source
    assert "VK_NOT_READY" in sync_source


def test_windows_backend_cannot_change_while_a_slot_is_active() -> None:
    source = _windows_bridge_source("main")
    symbols_source = _windows_bridge_source("symbols")

    slot_source = _windows_bridge_source("slot")
    teardown_source = _windows_bridge_source("teardown")
    assert "nexus_bridge_prepare_windows_backend_reconfigure" in source
    assert "nexus_bridge_prepare_windows_backend_reconfigure" in symbols_source
    assert "slot->retiring != 0u" in slot_source
    assert "slot->retiring = 1u" in teardown_source
    assert "windows GPU backend configuration requires all slots stopped" in slot_source
    assert "slot->backend != backend" in slot_source


def test_windows_symbol_config_is_validated_before_backend_reconfigure() -> None:
    source = _windows_bridge_source("symbols")
    body = source.split("int nexus_bridge_apply_blender_symbol_config", maxsplit=1)[1]

    assert body.index("nexus_bridge_blender_config_contract_valid") < body.index(
        "nexus_bridge_prepare_windows_backend_reconfigure"
    )
    assert body.index("nexus_bridge_build_constants") < body.index("nexus_bridge_prepare_windows_backend_reconfigure")


def test_windows_gl_retains_unresolved_context_owned_resources() -> None:
    source = _windows_bridge_source("gl_resource")
    gl = _windows_bridge_source("gl")
    gl_quarantine = _windows_bridge_source("gl_quarantine")
    teardown = _windows_bridge_source("teardown")
    internal = _windows_bridge_source("internal")

    assert "uint64_t interop_device" in internal
    assert "nexus_gl_resource_retire_entry" in source
    assert "if (!matching_context) {\n    return 0;" in source
    assert "nexus_gl_resource_quarantine_garbage_for_shutdown" in source
    assert "can_free && nexus_gl_resource_free_entry" in source
    assert "g_gl_process_quarantine" in source
    assert "g_gl_global_quarantine" in gl_quarantine
    assert "nexus_gl_cleanup_matches_current_context" in gl
    assert "return NEXUS_WEB_BRIDGE_TEARDOWN_TERMINAL" in gl
    assert "gl_status = nexus_bridge_gl_shutdown()" in teardown
    assert teardown.index("gl_status = nexus_bridge_gl_shutdown()") < teardown.index(
        "nexus_bridge_hmac_release_provider()"
    )


def test_windows_gl_context_reimport_retires_the_prior_owner_graph() -> None:
    source = _windows_bridge_source("gl")
    commit = source.split("static int nexus_gl_commit_candidate_entry", maxsplit=1)[1].split(
        "static int nexus_gl_import_frame", maxsplit=1
    )[0]

    assert "nexus_gl_resource_retire_entry(&api, prior_entry)" in commit
    assert "nexus_gl_resource_free_entry(&api, prior_entry)" not in commit


def test_windows_gl_slot_teardown_reports_garbage_capacity_as_terminal() -> None:
    resource = _windows_bridge_source("gl_resource")
    slot = _windows_bridge_source("slot")
    teardown = _windows_bridge_source("teardown")
    release_slot = resource.split("int nexus_gl_resource_release_slot", maxsplit=1)[1]
    clear_status = slot.split("int nexus_bridge_clear_windows_cef_gpu_slot_status", maxsplit=1)[1].split(
        "int nexus_bridge_clear_windows_cef_gpu_slot(", maxsplit=1
    )[0]

    assert "NEXUS_WEB_BRIDGE_TEARDOWN_TERMINAL" in release_slot
    assert "const int gl_status = nexus_bridge_gl_release_slot(slot)" in clear_status
    assert "return gl_status;" in clear_status
    assert "nexus_bridge_clear_windows_cef_gpu_slot_status(" in teardown
    assert "nexus_bridge_windows_slot_teardown_status" not in teardown


def test_windows_helper_has_deferred_ring_retirement_and_no_dead_vulkan_device() -> None:
    helper_header = (_WINDOWS_HELPER_FRAME_ROOT / "windows_frame_service.h").read_text(encoding="utf-8")
    helper_service = (_WINDOWS_HELPER_FRAME_ROOT / "windows_frame_service.cc").read_text(encoding="utf-8")
    helper_token = (_WINDOWS_HELPER_FRAME_ROOT / "windows_frame_service_token.cc").read_text(encoding="utf-8")
    helper_d3d = (_WINDOWS_HELPER_FRAME_ROOT / "windows_frame_service_d3d11.cc").read_text(encoding="utf-8")
    helper_cmake = (_REPO_ROOT / "nexus_web/cef/helper_src/windows/runtime/CMakeLists.txt").read_text(encoding="utf-8")

    assert "retiring_surface_ids_" in helper_header
    assert "CollectRetiredSurfaceRings" in helper_service
    assert "ReapRetiredSurfaces" in helper_service
    assert "frame_mapping" in helper_header
    assert "frame_view" in helper_header
    assert "Detach()" not in helper_token
    assert "pending_replacement" in helper_header
    assert "quarantined_entries_" in helper_header
    assert "release_ownership_unresolved" in helper_token
    assert "CommitSurfaceRingReplacement" in helper_d3d
    helper_runtime = (_REPO_ROOT / "nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime.cc").read_text(
        encoding="utf-8"
    )
    assert "frame_service_.ReapRetiredSurfaces()" in helper_runtime
    assert "if (frame_service_.terminal())" in helper_runtime
    assert "windows_frame_service_vulkan.cc" not in helper_cmake
    assert "vulkan-1.lib" not in helper_cmake


def test_windows_teardown_reports_and_reaps_pending_fences() -> None:
    source = _windows_bridge_source("teardown")
    header = (_REPO_ROOT / "nexus_web/native/include/nexus_web_bridge.h").read_text(encoding="utf-8")

    assert "NEXUS_WEB_BRIDGE_WINDOWS_ABI_VERSION = 10" in header
    assert "NEXUS_WEB_BRIDGE_TEARDOWN_COMPLETE" in header
    assert "int nexus_web_bridge_slot_stop" in header
    assert "int nexus_web_bridge_shutdown" in header
    assert "GetTickCount64() + 250u" in source
    assert "NEXUS_WEB_BRIDGE_TEARDOWN_TERMINAL" in source
    assert "for (;;)" in source
    assert "} while (GetTickCount64() < deadline);" not in source


def test_windows_cursor_lease_is_per_window_persistent_and_thread_owned() -> None:
    source = _windows_bridge_source("cursor")
    teardown = _windows_bridge_source("teardown")
    fixture = (_REPO_ROOT / "qa/fixtures/windows_cursor_lease.cpp").read_text(encoding="utf-8")

    assert "SetWindowSubclass" in source
    assert "RemoveWindowSubclass" in source
    assert "DefSubclassProc" in source
    assert "message == WM_SETCURSOR" in source
    assert "LOWORD((DWORD_PTR)l_param) == HTCLIENT" in source
    assert "GetAncestor(window, GA_ROOT) != window" in source
    assert "thread_id == GetCurrentThreadId()" in source
    assert "message == WM_NCDESTROY" in source
    assert "NEXUS_WEB_BRIDGE_API int nexus_web_bridge_windows_cursor_apply" in source
    assert "NEXUS_WEB_BRIDGE_API int nexus_web_bridge_windows_cursor_release" in source
    assert "nexus_bridge_windows_cursor_release()" in teardown
    assert "DispatchClientCursor(first, horizontal)" in fixture
    assert "DispatchClientCursor(second, window_class.hCursor)" in fixture


def test_windows_helper_native_boundaries_are_exception_safe() -> None:
    runtime_root = _REPO_ROOT / "nexus_web/cef/helper_src/windows/runtime/src"
    entry = (runtime_root / "nexus_web_ui_runtime_windows.cpp").read_text(encoding="utf-8")
    pipe_reader = (runtime_root / "runtime/control_pipe_reader.cc").read_text(encoding="utf-8")
    helper_cmake = (runtime_root.parent / "CMakeLists.txt").read_text(encoding="utf-8")

    assert "CefShutdownGuard shutdown_guard" in entry
    assert "RunMainSafely" in entry
    assert "catch (const std::exception& exc)" in entry
    assert "/EHsc" in helper_cmake
    assert "_beginthreadex(" in pipe_reader
    assert "if (thread_handle == 0)" in pipe_reader
    assert "reader_stopped_event_.Reset()" in pipe_reader


def test_windows_bridge_resource_transactions_do_not_cross_c_abi_with_exceptions() -> None:
    cpp_shim = _windows_bridge_source("cpp_shim")
    resource = _windows_bridge_source("resource")
    vk_resource = _windows_bridge_source("vk_resource")
    vk_transaction = _windows_bridge_source("vk_transaction")
    raii = _windows_bridge_source("raii")

    assert "std::lock_guard<std::mutex>" in cpp_shim
    assert "vkQueueSubmit" in cpp_shim
    assert "catch (...)" in cpp_shim
    assert "catch (...)" in resource
    assert "catch (...)" in vk_resource
    assert "catch (...)" in vk_transaction
    assert "class UniqueWinHandle" in raii
    assert "UniqueWinHandle(UniqueWinHandle&& other) noexcept" in raii
    assert "operator=(UniqueWinHandle&& other) noexcept" in raii
    assert "UniqueWinHandle(const UniqueWinHandle&) = delete" in raii
    assert "UniqueWinHandle" in resource
    assert "UniqueWinHandle" in vk_resource
    assert "UniqueWinHandle" in vk_transaction
    assert "nexus_bridge_vk_build_and_commit_candidate_texture" in vk_resource
    assert "ImportedImageOwner" in vk_transaction
    assert "BasicImportedImageOwner" in _windows_bridge_source("vk_owner")
    assert 'extern "C" int nexus_bridge_import_d3d11_frame_to_vk_texture' in vk_transaction


def test_windows_vulkan_drawability_and_result_classification_are_behavior_locked() -> None:
    main = _windows_bridge_source("main")
    context = _windows_bridge_source("vk_context")
    sync = _windows_bridge_source("vk_sync")
    resource = _windows_bridge_source("vk_resource")
    external = _windows_bridge_source("vk_external")
    state = _windows_bridge_source("vk_state")
    build = _WINDOWS_BRIDGE_BUILD_SCRIPT.read_text(encoding="utf-8")
    fixture = (_REPO_ROOT / "qa/fixtures/windows_vk_state.cpp").read_text(encoding="utf-8")

    assert main.count("nexus_bridge_vk_slot_drawable(slot)") >= 4
    assert "nexus_bridge_vk_can_draw_committed_texture" in context
    assert "state.drawable_device = slot->vk_device" in context
    assert "state.imported_generation = slot->imported_generation" in context
    assert "state.source_token_terminal = slot->source_token_terminal" in context
    assert "state.drawable_backend_identity = slot->vk_backend_identity" in context
    assert "BorrowedBlenderVkContextMatchesSlot" in context
    assert "context_changed ? 1 : 0" in _windows_bridge_source("vk_transaction")
    assert "if (already_current)" in _windows_bridge_source("vk_transaction")
    assert "NEXUS_BRIDGE_VK_RESULT_PENDING" in state
    assert "NEXUS_BRIDGE_VK_RESULT_DEVICE_LOST" in state
    assert "nexus_bridge_vk_copy_ring_transition_result" in state
    assert "nexus_bridge_vk_ring_commit_allowed" in state
    assert "nexus_bridge_vk_frame_commit_allowed" in state
    assert "nexus_bridge_vk_cleanup_outcome" in state
    assert "nexus_bridge_vk_memory_support_allows" in state
    assert "work->in_flight = 0u" in sync
    assert "slot->vk_device_lost_terminal = 1u" in sync
    assert "nexus_bridge_vk_copy_ring_transition_result" in sync
    assert "vkGetPhysicalDeviceImageFormatProperties2" in external
    assert "VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT" in external
    assert "vkGetMemoryWin32HandlePropertiesKHR unavailable" in resource
    assert "memory type intersection empty" in resource
    assert "windows_vk_state.cpp" in build
    assert "DrawableMatrixPasses" in fixture
    assert "ResultMatrixPasses" in fixture
    assert "FrameOrderMatrixPasses" in fixture
    assert "ExternalSupportMatrixPasses" in fixture
    assert "MemorySupportMatrixPasses" in fixture
    assert "CommitMatrixPasses" in fixture
    assert "CleanupMatrixPasses" in fixture
    assert "ImportedImageOwnerPasses" in fixture
    assert "UniqueHandlePasses" in fixture
    slot_source = _windows_bridge_source("slot")
    assert slot_source.count("nexus_bridge_vk_cleanup_outcome(&cleanup_state)") >= 2
    cleanup = slot_source.split("int nexus_bridge_clear_windows_cef_gpu_slot_status", maxsplit=1)[1].split(
        "int nexus_bridge_clear_windows_cef_gpu_slot(", maxsplit=1
    )[0]
    assert cleanup.index("nexus_bridge_release_pending_frame_sources(slot)") < cleanup.index("if (terminal != 0)")
    transaction = _windows_bridge_source("vk_transaction")
    ring_import = transaction.split("int ImportRingEntry", maxsplit=1)[1].split(
        "struct CandidateCopyContext", maxsplit=1
    )[0]
    assert ring_import.index("nexus_bridge_vk_ring_commit_allowed") < ring_import.index("candidate.Release()")
    assert "copy into candidate texture failed result=%d" in transaction
