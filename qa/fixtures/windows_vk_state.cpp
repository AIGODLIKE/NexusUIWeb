#include <windows.h>

#include <cstdint>
#include <utility>

#include "nexus_web_bridge_windows_raii.h"
#include "nexus_web_bridge_windows_vk_owner.h"
#include "nexus_web_bridge_windows_vk_state.h"

namespace {

using nexus_web::windows::UniqueWinHandle;

NexusBridgeVkDrawableState HealthyState() {
  NexusBridgeVkDrawableState state{};
  state.current_physical_device = 0x11u;
  state.drawable_physical_device = 0x11u;
  state.current_device = 0x101u;
  state.drawable_device = 0x101u;
  state.current_queue = 0x201u;
  state.drawable_queue = 0x201u;
  state.current_queue_mutex = 0x301u;
  state.drawable_queue_mutex = 0x301u;
  state.current_backend_identity = 0x401u;
  state.drawable_backend_identity = 0x401u;
  state.current_queue_family = 2u;
  state.drawable_queue_family = 2u;
  state.texture_generation = 7u;
  state.imported_generation = 7u;
  state.frame = 11u;
  state.width = 640u;
  state.height = 360u;
  state.has_texture = 1u;
  state.has_source_id = 1u;
  return state;
}

bool DrawableMatrixPasses() {
  NexusBridgeVkDrawableState state = HealthyState();
  if (!nexus_bridge_vk_drawable_state_allows(&state)) {
    return false;
  }
  const auto rejected = [](NexusBridgeVkDrawableState candidate) {
    return nexus_bridge_vk_drawable_state_allows(&candidate) == 0;
  };
  state = HealthyState();
  state.current_device = 0x202u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.current_physical_device = 0x22u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.current_queue = 0x202u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.current_queue_family = 3u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.current_backend_identity = 0x402u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.imported_generation = 8u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.source_token_terminal = 1u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.device_lost_terminal = 1u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.device_lifetime_unknown = 1u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.sync_terminal = 1u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.retiring = 1u;
  if (!rejected(state)) return false;
  state = HealthyState();
  state.frame = 0u;
  return rejected(state);
}

bool ResultMatrixPasses() {
  constexpr std::int32_t kSuccess = 0;
  constexpr std::int32_t kNotReady = 1;
  constexpr std::int32_t kDeviceLost = -4;
  const bool result_classes = nexus_bridge_vk_classify_result(
             kSuccess, kSuccess, kNotReady, kDeviceLost, 1) ==
             NEXUS_BRIDGE_VK_RESULT_READY &&
         nexus_bridge_vk_classify_result(
             kNotReady, kSuccess, kNotReady, kDeviceLost, 1) ==
             NEXUS_BRIDGE_VK_RESULT_PENDING &&
         nexus_bridge_vk_classify_result(
             kDeviceLost, kSuccess, kNotReady, kDeviceLost, 1) ==
             NEXUS_BRIDGE_VK_RESULT_DEVICE_LOST &&
         nexus_bridge_vk_classify_result(
             -2, kSuccess, kNotReady, kDeviceLost, 1) ==
             NEXUS_BRIDGE_VK_RESULT_ERROR &&
         nexus_bridge_vk_classify_result(
             kNotReady, kSuccess, kNotReady, kDeviceLost, 0) ==
             NEXUS_BRIDGE_VK_RESULT_ERROR;
  const bool copy_ring_transitions =
      nexus_bridge_vk_copy_ring_transition_result(
          1, 0u, 0u, kSuccess, kNotReady) ==
              NEXUS_BRIDGE_VK_RESULT_READY &&
      nexus_bridge_vk_copy_ring_transition_result(
          0, 0u, 0u, kNotReady, kNotReady) ==
              NEXUS_BRIDGE_VK_RESULT_PENDING &&
      nexus_bridge_vk_copy_ring_transition_result(
          0, 0u, 0u, kSuccess, kNotReady) ==
              NEXUS_BRIDGE_VK_RESULT_ERROR &&
      nexus_bridge_vk_copy_ring_transition_result(
          1, 1u, 0u, kDeviceLost, kNotReady) ==
              NEXUS_BRIDGE_VK_RESULT_DEVICE_LOST &&
      nexus_bridge_vk_copy_ring_transition_result(
          0, 0u, 1u, -2, kNotReady) ==
              NEXUS_BRIDGE_VK_RESULT_ERROR;
  return result_classes && copy_ring_transitions;
}

bool FrameOrderMatrixPasses() {
  return nexus_bridge_vk_frame_order_decision(0u, 1u, 0, 0, 0) ==
             NEXUS_BRIDGE_VK_FRAME_ORDER_ALLOW &&
         nexus_bridge_vk_frame_order_decision(11u, 11u, 1, 0, 1) ==
             NEXUS_BRIDGE_VK_FRAME_ORDER_CURRENT &&
         nexus_bridge_vk_frame_order_decision(11u, 11u, 1, 1, 1) ==
             NEXUS_BRIDGE_VK_FRAME_ORDER_ALLOW &&
         nexus_bridge_vk_frame_order_decision(11u, 11u, 1, 0, 0) ==
             NEXUS_BRIDGE_VK_FRAME_ORDER_ALLOW &&
         nexus_bridge_vk_frame_order_decision(11u, 10u, 0, 0, 1) ==
             NEXUS_BRIDGE_VK_FRAME_ORDER_STALE &&
         nexus_bridge_vk_frame_order_decision(11u, 11u, 0, 0, 1) ==
             NEXUS_BRIDGE_VK_FRAME_ORDER_STALE &&
         nexus_bridge_vk_frame_order_decision(11u, 12u, 0, 0, 1) ==
             NEXUS_BRIDGE_VK_FRAME_ORDER_ALLOW;
}

bool ExternalSupportMatrixPasses() {
  NexusBridgeVkExternalSupportState state{};
  state.query_succeeded = 1u;
  state.external_memory_features = 0x1u;
  state.compatible_handle_types = 0x4u;
  state.required_external_memory_feature = 0x1u;
  state.required_handle_type = 0x4u;
  state.max_width = 4096u;
  state.max_height = 4096u;
  state.requested_width = 1920u;
  state.requested_height = 1080u;
  state.sample_counts = 0x1u;
  state.required_sample_count = 0x1u;
  state.max_depth = 1u;
  state.max_mip_levels = 1u;
  state.max_array_layers = 1u;
  if (!nexus_bridge_vk_external_support_allows(&state)) return false;
  auto rejected = [](NexusBridgeVkExternalSupportState candidate) {
    return nexus_bridge_vk_external_support_allows(&candidate) == 0;
  };
  NexusBridgeVkExternalSupportState candidate = state;
  candidate.query_succeeded = 0u;
  if (!rejected(candidate)) return false;
  candidate = state;
  candidate.external_memory_features = 0u;
  if (!rejected(candidate)) return false;
  candidate = state;
  candidate.compatible_handle_types = 0x2u;
  if (!rejected(candidate)) return false;
  candidate = state;
  candidate.max_width = 1280u;
  if (!rejected(candidate)) return false;
  candidate = state;
  candidate.sample_counts = 0x2u;
  if (!rejected(candidate)) return false;
  candidate = state;
  candidate.max_depth = 0u;
  if (!rejected(candidate)) return false;
  candidate = state;
  candidate.max_mip_levels = 0u;
  if (!rejected(candidate)) return false;
  candidate = state;
  candidate.max_array_layers = 0u;
  if (!rejected(candidate)) return false;
  return nexus_bridge_vk_intersect_memory_types(0xau, 0x6u) == 0x2u &&
         nexus_bridge_vk_intersect_memory_types(0x8u, 0x3u) == 0u;
}

bool MemorySupportMatrixPasses() {
  NexusBridgeVkMemorySupportState state{};
  state.entry_available = 1u;
  state.query_succeeded = 1u;
  state.image_memory_types = 0xau;
  state.handle_memory_types = 0x6u;
  if (!nexus_bridge_vk_memory_support_allows(&state)) return false;
  const auto rejected = [](NexusBridgeVkMemorySupportState candidate) {
    return nexus_bridge_vk_memory_support_allows(&candidate) == 0;
  };
  NexusBridgeVkMemorySupportState candidate = state;
  candidate.entry_available = 0u;
  if (!rejected(candidate)) return false;
  candidate = state;
  candidate.query_succeeded = 0u;
  if (!rejected(candidate)) return false;
  candidate = state;
  candidate.handle_memory_types = 0u;
  if (!rejected(candidate)) return false;
  candidate = state;
  candidate.image_memory_types = 0x8u;
  candidate.handle_memory_types = 0x3u;
  return rejected(candidate);
}

NexusBridgeVkCommitState CompleteCommitState() {
  NexusBridgeVkCommitState state{};
  state.device_identity_matches = 1u;
  state.resources_ready = 1u;
  state.copy_succeeded = 1u;
  state.target_texture_ready = 1u;
  return state;
}

bool CommitMatrixPasses() {
  const NexusBridgeVkCommitState complete = CompleteCommitState();
  if (!nexus_bridge_vk_ring_commit_allowed(&complete) ||
      !nexus_bridge_vk_frame_commit_allowed(&complete)) {
    return false;
  }
  const auto rejects_ring = [](NexusBridgeVkCommitState state) {
    return nexus_bridge_vk_ring_commit_allowed(&state) == 0 &&
           nexus_bridge_vk_frame_commit_allowed(&state) == 0;
  };
  for (int field = 0; field < 3; ++field) {
    NexusBridgeVkCommitState state = CompleteCommitState();
    switch (field) {
      case 0: state.device_identity_matches = 0u; break;
      case 1: state.resources_ready = 0u; break;
      default: state.terminal = 1u; break;
    }
    if (!rejects_ring(state)) return false;
  }
  for (int field = 0; field < 2; ++field) {
    NexusBridgeVkCommitState state = CompleteCommitState();
    if (field == 0) state.copy_succeeded = 0u;
    if (field == 1) state.target_texture_ready = 0u;
    if (nexus_bridge_vk_ring_commit_allowed(&state) == 0 ||
        nexus_bridge_vk_frame_commit_allowed(&state) != 0) {
      return false;
    }
  }
  return true;
}

bool CleanupMatrixPasses() {
  NexusBridgeVkCleanupState state{};
  auto outcome = nexus_bridge_vk_cleanup_outcome(&state);
  if (outcome.may_release_device_children == 0u || outcome.terminal != 0u) {
    return false;
  }
  state.device_lost_terminal = 1u;
  outcome = nexus_bridge_vk_cleanup_outcome(&state);
  if (outcome.may_release_device_children == 0u || outcome.terminal == 0u) {
    return false;
  }
  state = {};
  state.device_lifetime_unknown = 1u;
  outcome = nexus_bridge_vk_cleanup_outcome(&state);
  if (outcome.may_release_device_children != 0u || outcome.terminal == 0u) {
    return false;
  }
  state = {};
  state.sync_terminal = 1u;
  outcome = nexus_bridge_vk_cleanup_outcome(&state);
  return outcome.may_release_device_children == 0u &&
         outcome.terminal != 0u;
}

struct OwnerCounters {
  int images = 0;
  int memories = 0;
  int order = 0;
};

struct CountingImageResources {
  OwnerCounters* counters = nullptr;

  void DestroyImage(std::uint64_t) const noexcept {
    ++counters->images;
    counters->order = counters->order * 10 + 1;
  }

  void FreeMemory(std::uint64_t) const noexcept {
    ++counters->memories;
    counters->order = counters->order * 10 + 2;
  }
};

using CountingImportedImageOwner =
    nexus_web::windows::BasicImportedImageOwner<CountingImageResources>;

bool HandleIsClosed(HANDLE handle) {
  SetLastError(ERROR_SUCCESS);
  return WaitForSingleObject(handle, 0u) == WAIT_FAILED &&
         GetLastError() == ERROR_INVALID_HANDLE;
}

bool ImportedImageOwnerPasses() {
  OwnerCounters counters;
  HANDLE retained = CreateEventW(nullptr, TRUE, FALSE, nullptr);
  if (retained == nullptr) return false;
  {
    CountingImportedImageOwner owner{CountingImageResources{&counters}};
    owner.Out()->image = 0x11u;
    owner.Out()->memory = 0x22u;
    owner.SetSourceHandle(retained);
    if (!owner.Complete()) return false;
  }
  if (counters.images != 1 || counters.memories != 1 ||
      counters.order != 12 || !HandleIsClosed(retained)) {
    return false;
  }

  counters = {};
  {
    CountingImportedImageOwner owner{CountingImageResources{&counters}};
    owner.Out()->image = 0x33u;
    if (owner.Complete()) return false;
  }
  if (counters.images != 1 || counters.memories != 0 || counters.order != 1) {
    return false;
  }

  counters = {};
  retained = CreateEventW(nullptr, TRUE, FALSE, nullptr);
  if (retained == nullptr) return false;
  {
    CountingImportedImageOwner owner{CountingImageResources{&counters}};
    owner.Out()->memory = 0x44u;
    owner.SetSourceHandle(retained);
    if (owner.Complete()) return false;
  }
  if (counters.images != 0 || counters.memories != 1 ||
      counters.order != 2 || !HandleIsClosed(retained)) {
    return false;
  }

  counters = {};
  retained = CreateEventW(nullptr, TRUE, FALSE, nullptr);
  if (retained == nullptr) return false;
  NexusWindowsRingImport committed{};
  {
    CountingImportedImageOwner owner{CountingImageResources{&counters}};
    owner.Out()->image = 0x55u;
    owner.Out()->memory = 0x66u;
    owner.SetSourceHandle(retained);
    committed = owner.Release();
  }
  const bool committed_ok = counters.images == 0 && counters.memories == 0 &&
      committed.image == 0x55u && committed.memory == 0x66u &&
      committed.source_handle == static_cast<std::uint64_t>(
          reinterpret_cast<std::uintptr_t>(retained)) &&
      WaitForSingleObject(retained, 0u) == WAIT_TIMEOUT;
  CloseHandle(retained);
  return committed_ok;
}

bool UniqueHandlePasses() {
  HANDLE raw = CreateEventW(nullptr, TRUE, FALSE, nullptr);
  HANDLE replaced = CreateEventW(nullptr, TRUE, FALSE, nullptr);
  if (raw == nullptr || replaced == nullptr) {
    if (raw != nullptr) CloseHandle(raw);
    if (replaced != nullptr) CloseHandle(replaced);
    return false;
  }
  {
    UniqueWinHandle first(raw);
    UniqueWinHandle third(replaced);
    UniqueWinHandle second(std::move(first));
    if (first.IsValid() || !second.IsValid() || second.Get() != raw) {
      return false;
    }
    third = std::move(second);
    if (second.IsValid() || third.Get() != raw) {
      return false;
    }
  }
  if (WaitForSingleObject(raw, 0u) != WAIT_FAILED ||
      GetLastError() != ERROR_INVALID_HANDLE) {
    return false;
  }
  if (WaitForSingleObject(replaced, 0u) != WAIT_FAILED ||
      GetLastError() != ERROR_INVALID_HANDLE) {
    return false;
  }
  UniqueWinHandle released(CreateEventW(nullptr, TRUE, FALSE, nullptr));
  HANDLE released_raw = released.Release();
  if (released.IsValid() || released_raw == nullptr) {
    return false;
  }
  return CloseHandle(released_raw) != FALSE;
}

}  // namespace

int main() {
  if (!DrawableMatrixPasses()) return 10;
  if (!ResultMatrixPasses()) return 11;
  if (!FrameOrderMatrixPasses()) return 12;
  if (!ExternalSupportMatrixPasses()) return 13;
  if (!MemorySupportMatrixPasses()) return 14;
  if (!CommitMatrixPasses()) return 15;
  if (!CleanupMatrixPasses()) return 16;
  if (!ImportedImageOwnerPasses()) return 17;
  if (!UniqueHandlePasses()) return 18;
  return 0;
}
