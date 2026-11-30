#ifndef NEXUS_WEB_UI_RUNTIME_RUNTIME_POINTER_SAMPLER_H_
#define NEXUS_WEB_UI_RUNTIME_RUNTIME_POINTER_SAMPLER_H_

#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <chrono>
#include <cstdint>
#include <functional>
#include <string>

#include "include/cef_browser.h"
#include "include/internal/cef_types.h"
#include "runtime/interactive_timer_resolution.h"

namespace nexus_web_helper {

class PointerSampler {
 public:
  using ReadPosition = std::function<bool(const std::string&, CefMouseEvent&)>;
  using IsFinished = std::function<bool()>;
  using PostDelayedSample = std::function<void(unsigned int generation,
                                               int delay_ms)>;

  PointerSampler(InteractiveTimerResolution& timer_resolution,
                 IsFinished is_finished,
                 PostDelayedSample post_delayed_sample);

  void Refresh(const std::string& surface_id, CefRefPtr<CefBrowser> browser,
               const CefMouseEvent& event,
               int buttons,
               int frame_rate);
  void Stop();
  void StopSurface(const std::string& surface_id);
  void Run(unsigned int generation, const ReadPosition& read_position);

 private:
  void Schedule(int delay_ms);

  InteractiveTimerResolution& timer_resolution_;
  IsFinished is_finished_;
  PostDelayedSample post_delayed_sample_;
  std::string surface_id_;
  CefRefPtr<CefBrowser> browser_;
  int last_x_ = 0;
  int last_y_ = 0;
  std::uint32_t modifiers_ = 0;
  int buttons_ = 0;
  int sample_interval_ms_ = 8;
  int recovery_delay_ms_ = 16;
  std::chrono::steady_clock::time_point last_host_input_;
  unsigned int generation_ = 0;
  bool active_ = false;
  bool scheduled_ = false;
};

}  // namespace nexus_web_helper

#endif  // NEXUS_WEB_UI_RUNTIME_RUNTIME_POINTER_SAMPLER_H_
