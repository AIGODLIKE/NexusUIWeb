#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include "surface/input_dispatcher.h"

#include "common/contract/control_protocol.h"

namespace {

constexpr int kNativeKeyCodeKeyUpFlag = 0xC0000000;
constexpr int kNativeKeyCodeExtendedFlag = 0x01000000;

bool IsExtendedKey(nexus_web_helper::ProtocolKey key) {
  using nexus_web_helper::ProtocolKey;
  switch (key) {
    case ProtocolKey::kNumpadEnter:
    case ProtocolKey::kInsert:
    case ProtocolKey::kDelete:
    case ProtocolKey::kHome:
    case ProtocolKey::kEnd:
    case ProtocolKey::kPageUp:
    case ProtocolKey::kPageDown:
    case ProtocolKey::kLeft:
    case ProtocolKey::kRight:
    case ProtocolKey::kUp:
    case ProtocolKey::kDown:
      return true;
    default:
      return false;
  }
}

nexus_web_helper::PlatformKeyEvent ResolveWindowsKeyEvent(
    nexus_web_helper::ProtocolKey key,
    char lower_letter,
    int windows_key_code,
    bool is_key_up) {
  (void)lower_letter;
  const UINT scan_code =
      MapVirtualKeyW(static_cast<UINT>(windows_key_code), MAPVK_VK_TO_VSC);
  int native_key_code = static_cast<int>(scan_code << 16);
  if (IsExtendedKey(key)) {
    native_key_code |= kNativeKeyCodeExtendedFlag;
  }
  if (is_key_up) {
    native_key_code |= kNativeKeyCodeKeyUpFlag;
  }
  return {native_key_code, false, {}};
}

nexus_web_helper::CefInputDispatcher g_input_dispatcher(
    ResolveWindowsKeyEvent);

}  // namespace

nexus_web_helper::CefInputDispatcher& WindowsInputDispatcher() {
  return g_input_dispatcher;
}

cef_mouse_button_type_t MouseButton(int button) {
  if ((button & kNexusPointerButtonRight) != 0) {
    return MBT_RIGHT;
  }
  if ((button & kNexusPointerButtonMiddle) != 0) {
    return MBT_MIDDLE;
  }
  return MBT_LEFT;
}
