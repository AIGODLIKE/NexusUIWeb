#ifndef NOMINMAX
#define NOMINMAX
#endif

#include "runtime/pointer_sampler.h"

#include <windows.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <utility>

#include "common/contract/control_protocol.h"
#include "include/cef_browser.h"
#include "include/cef_render_handler.h"
#include "include/wrapper/cef_helpers.h"

namespace nexus_web_helper {
namespace {

bool PhysicalButtonsStillPressed(int buttons) {
  const bool swapped = GetSystemMetrics(SM_SWAPBUTTON) != 0;
  if ((buttons & kNexusPointerButtonLeft) != 0 &&
      (GetAsyncKeyState(swapped ? VK_RBUTTON : VK_LBUTTON) & 0x8000) == 0) {
    return false;
  }
  if ((buttons & kNexusPointerButtonRight) != 0 &&
      (GetAsyncKeyState(swapped ? VK_LBUTTON : VK_RBUTTON) & 0x8000) == 0) {
    return false;
  }
  if ((buttons & kNexusPointerButtonMiddle) != 0 &&
      (GetAsyncKeyState(VK_MBUTTON) & 0x8000) == 0) {
    return false;
  }
  return buttons != 0;
}

}  // namespace

PointerSampler::PointerSampler(InteractiveTimerResolution& timer_resolution,
                               IsFinished is_finished,
                               PostDelayedSample post_delayed_sample)
    : timer_resolution_(timer_resolution),
      is_finished_(std::move(is_finished)),
      post_delayed_sample_(std::move(post_delayed_sample)) {}

void PointerSampler::Refresh(const std::string& surface_id, CefRefPtr<CefBrowser> browser,
                             const CefMouseEvent& event,
                             int buttons,
                             int frame_rate) {
  CEF_REQUIRE_UI_THREAD();
  if (surface_id_ != surface_id) Stop();
  surface_id_ = surface_id;
  browser_ = browser;
  last_x_ = event.x;
  last_y_ = event.y;
  modifiers_ = event.modifiers;
  buttons_ = buttons;
  const int normalized_rate = std::clamp(frame_rate, 30, 144);
  sample_interval_ms_ = std::max(
      1, static_cast<int>(std::ceil(1000.0 / normalized_rate)));
  recovery_delay_ms_ = sample_interval_ms_ * 2;
  last_host_input_ = std::chrono::steady_clock::now();
  if (!active_) {
    active_ = true;
    generation_ += 1;
  }
  Schedule(recovery_delay_ms_);
}

void PointerSampler::Stop() {
  if (!active_ && !browser_) {
    return;
  }
  timer_resolution_.ReleasePointer(surface_id_);
  surface_id_.clear();
  active_ = false;
  browser_ = nullptr;
  generation_ += 1;
}

void PointerSampler::StopSurface(const std::string& surface_id) {
  if (surface_id_ == surface_id) Stop();
}

void PointerSampler::Run(unsigned int generation, const ReadPosition& read_position) {
  CEF_REQUIRE_UI_THREAD();
  scheduled_ = false;
  if (!active_ || is_finished_()) {
    return;
  }
  if (generation != generation_) {
    Schedule(recovery_delay_ms_);
    return;
  }
  CefRefPtr<CefBrowser> browser = browser_;
  CefRefPtr<CefBrowserHost> host = browser ? browser->GetHost() : nullptr;
  if (!host) {
    Stop();
    return;
  }
  if (!PhysicalButtonsStillPressed(buttons_)) {
    Stop();
    return;
  }
  const auto now = std::chrono::steady_clock::now();
  const auto eligible_at =
      last_host_input_ + std::chrono::milliseconds(recovery_delay_ms_);
  if (now < eligible_at) {
    const auto remaining = std::chrono::duration_cast<std::chrono::milliseconds>(
        eligible_at - now);
    Schedule(std::max(1, static_cast<int>(remaining.count()) + 1));
    return;
  }
  CefMouseEvent event;
  if (!read_position(surface_id_, event)) {
    Stop();
    return;
  }
  event.modifiers = modifiers_;
  if (event.x != last_x_ || event.y != last_y_) {
    host->SetFocus(true);
    host->SendMouseMoveEvent(event, false);
    last_x_ = event.x;
    last_y_ = event.y;
  }
  Schedule(sample_interval_ms_);
}

void PointerSampler::Schedule(int delay_ms) {
  if (!active_ || is_finished_()) {
    return;
  }
  timer_resolution_.RenewPointer(surface_id_);
  if (scheduled_) return;
  scheduled_ = true;
  post_delayed_sample_(generation_, std::max(1, delay_ms));
}

}  // namespace nexus_web_helper
