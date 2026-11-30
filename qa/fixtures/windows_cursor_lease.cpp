#include "nexus_web_bridge.h"

#include <stdint.h>
#include <windows.h>

namespace {

constexpr wchar_t kWindowClassName[] = L"NexusWebCursorLeaseFixture";
constexpr WORD kArrowCursorResource = 32512;
constexpr WORD kHorizontalResizeCursorResource = 32644;
constexpr WORD kVerticalResizeCursorResource = 32645;
using CursorApplyFn = int (*)(uint64_t, uint64_t);
using CursorReleaseFn = int (*)();

CursorApplyFn g_cursor_apply = nullptr;
CursorReleaseFn g_cursor_release = nullptr;

bool Apply(HWND window, HCURSOR cursor) {
  return g_cursor_apply != nullptr && g_cursor_apply(
             static_cast<uint64_t>(reinterpret_cast<uintptr_t>(window)),
             static_cast<uint64_t>(reinterpret_cast<uintptr_t>(cursor))) == 0;
}

HCURSOR LoadSystemCursor(WORD resource_id) {
  return LoadCursorW(nullptr, MAKEINTRESOURCEW(resource_id));
}

bool DispatchClientCursor(HWND window, HCURSOR expected) {
  SetCursor(LoadSystemCursor(kArrowCursorResource));
  SendMessageW(
      window,
      WM_SETCURSOR,
      reinterpret_cast<WPARAM>(window),
      MAKELPARAM(HTCLIENT, WM_MOUSEMOVE));
  return GetCursor() == expected;
}

HWND CreateFixtureWindow() {
  return CreateWindowExW(
      0,
      kWindowClassName,
      L"Nexus Web cursor lease fixture",
      WS_OVERLAPPEDWINDOW,
      CW_USEDEFAULT,
      CW_USEDEFAULT,
      320,
      200,
      nullptr,
      nullptr,
      GetModuleHandleW(nullptr),
      nullptr);
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
  if (argc != 2) {
    return 8;
  }
  HMODULE bridge = LoadLibraryW(argv[1]);
  if (bridge == nullptr) {
    return 9;
  }
  g_cursor_apply = reinterpret_cast<CursorApplyFn>(
      GetProcAddress(bridge, "nexus_web_bridge_windows_cursor_apply"));
  g_cursor_release = reinterpret_cast<CursorReleaseFn>(
      GetProcAddress(bridge, "nexus_web_bridge_windows_cursor_release"));
  if (g_cursor_apply == nullptr || g_cursor_release == nullptr) {
    return 9;
  }
  WNDCLASSW window_class{};
  window_class.lpfnWndProc = DefWindowProcW;
  window_class.hInstance = GetModuleHandleW(nullptr);
  window_class.hCursor = LoadSystemCursor(kArrowCursorResource);
  window_class.lpszClassName = kWindowClassName;
  if (!RegisterClassW(&window_class)) {
    return 10;
  }

  HWND first = CreateFixtureWindow();
  HWND second = CreateFixtureWindow();
  HCURSOR horizontal = LoadSystemCursor(kHorizontalResizeCursorResource);
  HCURSOR vertical = LoadSystemCursor(kVerticalResizeCursorResource);
  if (first == nullptr || second == nullptr || horizontal == nullptr ||
      vertical == nullptr) {
    return 11;
  }

  if (!Apply(first, horizontal) || !DispatchClientCursor(first, horizontal)) {
    return 20;
  }
  if (!Apply(first, vertical) || !DispatchClientCursor(first, vertical)) {
    return 21;
  }
  if (!Apply(second, horizontal) ||
      !DispatchClientCursor(first, window_class.hCursor) ||
      !DispatchClientCursor(second, horizontal)) {
    return 22;
  }
  if (g_cursor_release() != 0 ||
      !DispatchClientCursor(second, window_class.hCursor)) {
    return 23;
  }

  if (!Apply(first, vertical)) {
    return 24;
  }
  DestroyWindow(first);
  first = nullptr;
  if (g_cursor_release() != 0) {
    return 25;
  }

  DestroyWindow(second);
  UnregisterClassW(kWindowClassName, GetModuleHandleW(nullptr));
  FreeLibrary(bridge);
  return 0;
}
