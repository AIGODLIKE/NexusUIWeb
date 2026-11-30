#if defined(_WIN32)
#define NEXUS_WEB_BRIDGE_API __declspec(dllexport)
#else
#define NEXUS_WEB_BRIDGE_API
#endif

#include "nexus_web_bridge_windows_internal.h"

static int nexus_bridge_try_stop_windows_slot(uint32_t slot_index) {
  NexusWindowsCefGpuSlot* slot;
  if (slot_index >= NEXUS_WEB_BRIDGE_WINDOWS_MAX_SLOTS) {
    return NEXUS_WEB_BRIDGE_TEARDOWN_COMPLETE;
  }
  slot = &nexus_bridge_windows_gpu_slots()[slot_index];
  slot->retiring = 1u;
  return nexus_bridge_clear_windows_cef_gpu_slot_status(
      nexus_bridge_windows_texture_free(), slot);
}

NEXUS_WEB_BRIDGE_API int nexus_web_bridge_slot_stop(uint32_t slot_index) {
  return nexus_bridge_try_stop_windows_slot(slot_index);
}

NEXUS_WEB_BRIDGE_API int nexus_web_bridge_shutdown(void) {
  const ULONGLONG deadline = GetTickCount64() + 250u;
  const int cursor_released = nexus_bridge_windows_cursor_release();
  int overall_status = NEXUS_WEB_BRIDGE_TEARDOWN_COMPLETE;
  int gl_status;
  for (;;) {
    uint32_t slot_index;
    overall_status = NEXUS_WEB_BRIDGE_TEARDOWN_COMPLETE;
    for (slot_index = 0u;
         slot_index < NEXUS_WEB_BRIDGE_WINDOWS_MAX_SLOTS; ++slot_index) {
      const int status = nexus_bridge_try_stop_windows_slot(slot_index);
      if (status == NEXUS_WEB_BRIDGE_TEARDOWN_TERMINAL) {
        overall_status = status;
      }
      else if (status == NEXUS_WEB_BRIDGE_TEARDOWN_PENDING &&
               overall_status == NEXUS_WEB_BRIDGE_TEARDOWN_COMPLETE) {
        overall_status = status;
      }
    }
    if (overall_status == NEXUS_WEB_BRIDGE_TEARDOWN_COMPLETE) {
      break;
    }
    if (overall_status == NEXUS_WEB_BRIDGE_TEARDOWN_TERMINAL ||
        GetTickCount64() >= deadline) {
      break;
    }
    Sleep(1u);
  }
  gl_status = nexus_bridge_gl_shutdown();
  if (gl_status == NEXUS_WEB_BRIDGE_TEARDOWN_TERMINAL ||
      (gl_status == NEXUS_WEB_BRIDGE_TEARDOWN_PENDING &&
       overall_status == NEXUS_WEB_BRIDGE_TEARDOWN_COMPLETE)) {
    overall_status = gl_status;
  }
  nexus_bridge_hmac_release_provider();
  return cursor_released ? overall_status
                         : NEXUS_WEB_BRIDGE_TEARDOWN_TERMINAL;
}
