#ifndef NOMINMAX
#define NOMINMAX
#endif

#include "runtime/helper_runtime.h"
#include "common/runtime/resource_manifest.h"
#include "common/surface/framework_local_url.h"
#include "common/surface/webui_page_delivery.h"

#include <algorithm>
#include <cstdint>

#include "common/contract/base64.h"
#include "../../../../cursor_event_protocol.h"
#include "common/contract/pointer_coordinates.h"
#include "surface/input_dispatcher.h"

namespace {

bool PointerButtonsPressed(int buttons) {
  return (buttons & (kNexusPointerButtonLeft | kNexusPointerButtonRight |
                     kNexusPointerButtonMiddle)) != 0;
}

}  // namespace

bool HelperRuntime::RejectSurfaceCreate(unsigned int sequence,
                                        const std::string& surface_id,
                                        const char* message) {
  if (sequence > 0) {
    AppendControlAck(sequence, surface_id.empty() ? "-" : surface_id,
                     "create_surface", "failed", message);
  }
  return false;
}

bool HelperRuntime::HandleDelegatedControlCommand(
    const ControlCommand& command) {
  switch (command.kind) {
    case ControlKind::kBrowserNavigate:
      WriteControlAck(command,
                      Navigate(command.surface_id, command.url) ? "ok" : "failed",
                      "browser navigate");
      return true;
    case ControlKind::kBrowserBack:
      WriteControlAck(command,
                      BrowserBack(command.surface_id) ? "ok" : "failed",
                      "browser back");
      return true;
    case ControlKind::kBrowserForward:
      WriteControlAck(command,
                      BrowserForward(command.surface_id) ? "ok" : "failed",
                      "browser forward");
      return true;
    case ControlKind::kBrowserReload:
      WriteControlAck(command,
                      BrowserReload(command.surface_id) ? "ok" : "failed",
                      "browser reload");
      return true;
    case ControlKind::kBrowserReloadIgnoreCache:
      WriteControlAck(command,
                      BrowserReloadIgnoreCache(command.surface_id) ? "ok"
                                                                    : "failed",
                      "browser reload ignore cache");
      return true;
    case ControlKind::kBrowserStop:
      WriteControlAck(command,
                      BrowserStop(command.surface_id) ? "ok" : "failed",
                      "browser stop");
      return true;
    case ControlKind::kSurfaceFrameRate:
      HandleSurfaceFrameRate(command);
      return true;
    default:
      return false;
  }
}

bool HelperRuntime::HandleSurfaceControlCommand(const ControlCommand& command) {
  switch (command.kind) {
    case ControlKind::kCreateSurface: {
      if (command.target != "-") {
        AppendControlAck(command.sequence, command.target, command.raw_kind,
                         "failed", "create_surface must target helper");
        return true;
      }
      if (command.frame_channel.transport != "windows_shared_memory") {
        AppendLog("create_surface_rejected: unsupported_frame_transport");
        AppendControlAck(command.sequence, command.surface_id,
                         command.raw_kind, "failed",
                         "windows helper requires windows_shared_memory frame transport");
        return true;
      }
      if (!command.frame_channel.auth_token.empty() ||
          !command.frame_channel.frame_file.empty()) {
        AppendLog("create_surface_rejected: windows_frame_secret_or_path_in_control");
        AppendControlAck(command.sequence, command.surface_id,
                         command.raw_kind, "failed",
                         "windows frame key and path must stay out of control");
        return true;
      }
      if (nexus_web_helper::IsFrameworkLocalUrl(command.url) &&
          !preload_resources_.Matches(command.preload_fingerprint)) {
        RejectSurfaceCreate(command.sequence, command.surface_id, "preload resources not prepared");
        return true;
      }
      CreateOrUpdateSurface(
          command.surface_id, command.url, command.width, command.height,
          command.scale_factor, command.cef_target_fps,
          command.frame_channel.channel_id,
          command.transparent, command.browser_state_key,
          command.resource_root_path, command.sequence);
      return true;
    }
    case ControlKind::kResizeSurface: {
      const bool ok = ResizeSurface(command.surface_id, command.width,
                                    command.height, command.scale_factor);
      WriteControlAck(command, ok ? "ok" : "failed",
                      ok ? "surface resized" : "surface resize failed");
      return true;
    }
    case ControlKind::kSurfaceGeometry: {
      const bool ok = UpdateSurfaceGeometry(command);
      if (!ok) {
        WriteControlAck(command, "failed", "surface geometry update failed");
      }
      return true;
    }
    case ControlKind::kCloseSurface:
      CloseSurface(command.surface_id, command.sequence);
      return true;
    default:
      return false;
  }
}

bool HelperRuntime::HandleRuntimeControlCommand(const ControlCommand& command) {
  switch (command.kind) {
    case ControlKind::kAckPageFault:
      upstream_sink_.page_faults().Acknowledge(command.fault_epoch, command.target,
                                              command.fault_document_id, command.fault_sequence);
      return true;
    case ControlKind::kPreparePreload: {
      const bool ok = preload_resources_.Prepare(command.payload, options_.upstream_epoch,
                                                nexus_web_resource_scheme::Sha256Hex) &&
          browser_state_store_.PublishLocalPageMime(preload_resources_.resources()->local_page_mime);
      WriteControlAck(command, ok ? "ok" : "failed",
                      ok ? "preload prepared" : "invalid or conflicting preload resources");
      return true;
    }
    case ControlKind::kStatus:
      AppendControlAck(command.sequence, "-", command.raw_kind, "ok",
                       StatusJson());
      return true;
    case ControlKind::kResetSurfaces:
      ResetSurfaces(command.sequence);
      return true;
    case ControlKind::kQuit:
      WriteControlAck(command, "ok", "quitting");
      Finish("ok", true);
      return true;
    default:
      return false;
  }
}

bool HelperRuntime::HandleInputControlCommand(const ControlCommand& command) {
  switch (command.kind) {
    case ControlKind::kPageData: {
      auto* surface = SurfaceForId(command.surface_id);
      if (!surface || surface->close_requested || !surface->browser || !surface->active_context_trusted ||
          !surface->initialization.ready() || !nexus_web_helper::PageDataMatches(command.page_data,
          options_.upstream_epoch, surface->surface_sequence, surface->initialization.generation(),
          surface->active_document_id, surface->active_context_token)) return true;
      if (!page_downstreams_->Submit(surface->surface_id, surface->browser->GetMainFrame(), command.page_data))
        ForceCloseSurfaceBrowser(surface->browser, "page_data_forward_failed");
      return true;
    }
    case ControlKind::kJavaScriptBase64:
      WriteControlAck(command,
                      ExecuteJavaScript(command.surface_id, command.payload)
                          ? "ok"
                          : "failed",
                      "javascript");
      return true;
    case ControlKind::kTextBase64:
    case ControlKind::kImeCommitBase64:
    case ControlKind::kImeSetBase64:
    case ControlKind::kImeFinish:
    case ControlKind::kImeCancel:
    case ControlKind::kKeyDown:
    case ControlKind::kKeyUp:
      WriteControlAck(command, HandleTextInput(command) ? "ok" : "failed",
                      "text input");
      return true;
    case ControlKind::kPointerMove:
    case ControlKind::kPointerDown:
    case ControlKind::kPointerUp:
    case ControlKind::kPointerClick:
    case ControlKind::kPointerWheel:
    case ControlKind::kPointerLeave:
      SendPointer(command);
      return true;
    default:
      return false;
  }
}

void HelperRuntime::HandleControlCommand(const ControlCommand& command) {
  if (command.kind == ControlKind::kPageTranslation) {
    auto* surface = SurfaceForId(command.target);
    if (surface && !surface->close_requested) surface->translation.Submit(command.payload);
    return;
  }
  if (command.kind == ControlKind::kUpstreamConsumed) {
    if (command.fault_epoch == options_.upstream_epoch) {
      for (const auto& receipt : command.upstream_receipts) {
        const auto page = upstream_sink_.Consume(receipt.first, receipt.second >= 2);
        if (receipt.second >= 2) page_downstreams_->FeedbackConsumed(receipt.first);
        auto* surface = SurfaceForId(page.surface);
        if ((receipt.second & 1) && surface && !surface->close_requested && page.Matches(surface->surface_sequence, surface->initialization.generation(), surface->active_context_token))
          ForceCloseSurfaceBrowser(surface->browser, "webui_host_upstream_rejected");
      }
      page_upstreams_->Schedule();
    }
    return;
  }
  if (HandleDelegatedControlCommand(command) ||
      HandleSurfaceControlCommand(command) ||
      HandleRuntimeControlCommand(command) ||
      HandleInputControlCommand(command)) {
    return;
  }
  WriteControlAck(command, "failed", "unknown command");
}

bool HelperRuntime::Navigate(const std::string& surface_id,
                             const std::string& url) {
  SurfaceState* surface = SurfaceForId(surface_id);
  CefRefPtr<CefBrowser> browser = surface == nullptr ? nullptr : surface->browser;
  if (!browser || url.empty()) {
    return false;
  }
  CefRefPtr<CefFrame> frame = browser->GetMainFrame();
  if (!frame) {
    return false;
  }
  frame->LoadURL(url);
  surface->browser_state_tracker.RefreshFromBrowser(browser);
  AppendBrowserStateEvent(surface);
  return true;
}

bool HelperRuntime::BrowserBack(const std::string& surface_id) {
  SurfaceState* surface = SurfaceForId(surface_id);
  CefRefPtr<CefBrowser> browser = surface == nullptr ? nullptr : surface->browser;
  if (!browser) {
    return false;
  }
  if (browser->CanGoBack()) {
    browser->GoBack();
  }
  surface->browser_state_tracker.RefreshFromBrowser(browser);
  AppendBrowserStateEvent(surface);
  return true;
}

bool HelperRuntime::BrowserForward(const std::string& surface_id) {
  SurfaceState* surface = SurfaceForId(surface_id);
  CefRefPtr<CefBrowser> browser = surface == nullptr ? nullptr : surface->browser;
  if (!browser) {
    return false;
  }
  if (browser->CanGoForward()) {
    browser->GoForward();
  }
  surface->browser_state_tracker.RefreshFromBrowser(browser);
  AppendBrowserStateEvent(surface);
  return true;
}

bool HelperRuntime::BrowserReload(const std::string& surface_id) {
  SurfaceState* surface = SurfaceForId(surface_id);
  CefRefPtr<CefBrowser> browser = surface == nullptr ? nullptr : surface->browser;
  if (!browser) {
    return false;
  }
  browser->Reload();
  surface->browser_state_tracker.RefreshFromBrowser(browser);
  AppendBrowserStateEvent(surface);
  return true;
}

bool HelperRuntime::BrowserReloadIgnoreCache(const std::string& surface_id) {
  SurfaceState* surface = SurfaceForId(surface_id);
  CefRefPtr<CefBrowser> browser = surface == nullptr ? nullptr : surface->browser;
  if (!browser) {
    return false;
  }
  browser->ReloadIgnoreCache();
  surface->browser_state_tracker.RefreshFromBrowser(browser);
  AppendBrowserStateEvent(surface);
  return true;
}

bool HelperRuntime::BrowserStop(const std::string& surface_id) {
  SurfaceState* surface = SurfaceForId(surface_id);
  CefRefPtr<CefBrowser> browser = surface == nullptr ? nullptr : surface->browser;
  if (!browser) {
    return false;
  }
  browser->StopLoad();
  surface->browser_state_tracker.RefreshFromBrowser(browser);
  AppendBrowserStateEvent(surface);
  return true;
}

bool HelperRuntime::ExecuteMainFrameScript(const std::string& surface_id,
                                           const std::string& script) {
  CefRefPtr<CefBrowser> browser = BrowserForSurface(surface_id);
  if (!browser || script.empty()) {
    return false;
  }
  CefRefPtr<CefFrame> frame = browser->GetMainFrame();
  if (!frame) {
    return false;
  }
  frame->ExecuteJavaScript(script, frame->GetURL(), 0);
  return true;
}

bool HelperRuntime::ExecuteJavaScript(const std::string& surface_id,
                                      const std::string& encoded_script) {
  const std::string script = DecodeBase64String(encoded_script);
  return ExecuteMainFrameScript(surface_id, script);
}

bool HelperRuntime::HandleTextInput(const ControlCommand& command) {
  CefRefPtr<CefBrowser> browser = BrowserForSurface(command.surface_id);
  if (!browser) {
    return false;
  }
  CefRefPtr<CefBrowserHost> host = browser->GetHost();
  if (!host) {
    return false;
  }

  if (command.kind == ControlKind::kImeFinish) {
    SurfaceState* surface = SurfaceForId(command.surface_id);
    if (surface != nullptr) {
      surface->ime_composition_caret = 0;
    }
    return WindowsInputDispatcher().FinishImeComposition(host);
  }

  if (command.kind == ControlKind::kImeCancel) {
    SurfaceState* surface = SurfaceForId(command.surface_id);
    if (surface != nullptr) {
      surface->ime_composition_caret = 0;
    }
    return WindowsInputDispatcher().CancelImeComposition(host);
  }

  if (command.kind == ControlKind::kKeyDown) {
    if (command.payload.empty()) {
      return false;
    }
    const uint32_t modifiers =
        static_cast<uint32_t>(
            nexus_web_helper::CefEventModifiersForCommand(command));
    return WindowsInputDispatcher().DispatchKeyDown(
        browser, command.payload, modifiers);
  }

  if (command.kind == ControlKind::kKeyUp) {
    if (command.payload.empty()) {
      return false;
    }
    const uint32_t modifiers =
        static_cast<uint32_t>(
            nexus_web_helper::CefEventModifiersForCommand(command));
    return WindowsInputDispatcher().DispatchKeyUp(
        browser, command.payload, modifiers);
  }

  if (command.payload.empty()) {
    return false;
  }

  const std::string text = DecodeBase64String(command.payload);
  if (command.kind == ControlKind::kImeSetBase64) {
    const nexus_web_helper::ImeCompositionResult result =
        WindowsInputDispatcher().SetImeComposition(
            host, text, command.has_selection, command.selection_from,
            command.selection_to);
    SurfaceState* surface = SurfaceForId(command.surface_id);
    if (surface != nullptr) {
      surface->ime_composition_caret = result.caret;
    }
    return result.handled;
  }

  SurfaceState* surface = SurfaceForId(command.surface_id);
  if (surface != nullptr) {
    surface->ime_composition_caret = 0;
  }
  if (command.kind == ControlKind::kTextBase64) {
    return WindowsInputDispatcher().SendPlainText(host, text);
  }
  if (command.kind == ControlKind::kImeCommitBase64) {
    return WindowsInputDispatcher().CommitImeText(host, text);
  }
  return false;
}

bool HelperRuntime::SendPointer(const ControlCommand& command) {
  CefRefPtr<CefBrowser> browser = BrowserForSurface(command.surface_id);
  if (!browser) {
    return false;
  }
  CefRefPtr<CefBrowserHost> host = browser->GetHost();
  if (!host) {
    return false;
  }
  CefMouseEvent event;
  event.x = command.x;
  event.y = command.y;
  event.modifiers = static_cast<uint32_t>(
      nexus_web_helper::CefEventModifiersForCommand(command));
  switch (command.kind) {
    case ControlKind::kPointerMove:
      host->SetFocus(true);
      host->SendMouseMoveEvent(event, false);
      RefreshPointerSampler(command, browser, event);
      return true;
    case ControlKind::kPointerLeave:
      event.modifiers = 0;
      host->SendMouseMoveEvent(event, true);
      pointer_sampler_.StopSurface(command.surface_id);
      AppendWebUIEvent(
          command.surface_id, "cursor",
          nexus_web_helper::EncodeDefaultCursorEvent());
      return true;
    case ControlKind::kPointerWheel: {
      // Chromium treats Ctrl+Wheel as page zoom; Nexus Web owns scaling through
      // the device scale factor, so forward this gesture as ordinary scrolling.
      CefMouseEvent wheel = event;
      wheel.modifiers &= ~EVENTFLAG_CONTROL_DOWN;
      host->SetFocus(true);
      host->SendMouseMoveEvent(wheel, false);
      host->SendMouseWheelEvent(wheel, command.delta_x, command.delta_y);
      RefreshPointerSampler(command, browser, wheel);
      return true;
    }
    case ControlKind::kPointerDown:
      host->SetFocus(true);
      host->SendMouseClickEvent(event, MouseButton(command.button), false,
                                command.click_count);
      RefreshPointerSampler(command, browser, event);
      return true;
    case ControlKind::kPointerClick:
      host->SetFocus(true);
      host->SendMouseClickEvent(event, MouseButton(command.button), false,
                                command.click_count);
      host->SendMouseClickEvent(event, MouseButton(command.button), true,
                                command.click_count);
      pointer_sampler_.StopSurface(command.surface_id);
      return true;
    case ControlKind::kPointerUp:
      host->SetFocus(true);
      host->SendMouseClickEvent(event, MouseButton(command.button), true,
                                command.click_count);
      pointer_sampler_.StopSurface(command.surface_id);
      return true;
    default:
      return false;
  }
}

void HelperRuntime::RefreshPointerSampler(const ControlCommand& command,
                                          CefRefPtr<CefBrowser> browser,
                                          const CefMouseEvent& event) {
  if (!PointerButtonsPressed(command.buttons)) {
    pointer_sampler_.StopSurface(command.surface_id);
    return;
  }
  SurfaceState* surface = SurfaceForId(command.surface_id);
  if (surface && surface->has_screen_geometry) {
    pointer_sampler_.Refresh(command.surface_id, browser, event, command.buttons,
                             surface->cef_target_fps);
  }
}

void HelperRuntime::StopPointerSampler() {
  pointer_sampler_.Stop();
}

void HelperRuntime::RunPointerSampler(unsigned int generation) {
  pointer_sampler_.Run(generation, [this](const std::string& id, CefMouseEvent& event) {
    const SurfaceState* surface = SurfaceForId(id);
    POINT cursor;
    if (!surface || !surface->has_screen_geometry || !GetCursorPos(&cursor)) return false;
    // Screen geometry describes edges. Blender mouse Y indexes pixel rows
    // from height - 1, one row below the top edge after the host flips Y.
    return nexus_web_helper::ToViewportCoordinate(
               double(cursor.x) - surface->screen_left_px,
               double(surface->screen_right_px) - surface->screen_left_px,
               surface->view_width_dip, event.x) &&
           nexus_web_helper::ToViewportCoordinate(
               double(cursor.y) - surface->screen_top_px + 1,
               double(surface->screen_bottom_px) - surface->screen_top_px,
               surface->view_height_dip, event.y);
  });
}
