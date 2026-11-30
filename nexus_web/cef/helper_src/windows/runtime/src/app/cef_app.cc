#include "app/cef_app.h"

#include "common/runtime/resource_scheme.h"
#include "common/surface/webui_renderer_context.h"
#include "runtime/helper_runtime.h"
#include "win/file_io.h"

namespace {

class NexusWebUIRuntimeApp : public CefApp,
                             public CefBrowserProcessHandler,
                             public CefRenderProcessHandler {
 public:
  explicit NexusWebUIRuntimeApp(const HelperProcessOptions& options)
      : options_(options) {}

  CefRefPtr<CefBrowserProcessHandler> GetBrowserProcessHandler() override {
    return this;
  }

  CefRefPtr<CefRenderProcessHandler> GetRenderProcessHandler() override {
    return this;
  }

  void OnBeforeChildProcessLaunch(
      CefRefPtr<CefCommandLine> command_line) override {
    command_line->AppendSwitchWithValue("nexus-web-ui-log-dir",
                                        options_.result_dir);
  }

  void OnRegisterCustomSchemes(
      CefRawPtr<CefSchemeRegistrar> registrar) override {
    RegisterNexusWebResourceScheme(registrar);
  }

  void OnContextInitialized() override {
    AppendTextFile(options_.result_dir + L"\\nexus_web_ui_runtime.log",
                   "on_context_initialized\n");
    client_ = CreateAndStartHelperRuntime(options_);
  }

  void OnBrowserCreated(
      CefRefPtr<CefBrowser> browser,
      CefRefPtr<CefDictionaryValue> extra_info) override {
    renderer_context_.OnBrowserCreated(browser, extra_info);
  }

  void OnBrowserDestroyed(CefRefPtr<CefBrowser> browser) override {
    renderer_context_.OnBrowserDestroyed(browser);
  }

  void OnContextCreated(CefRefPtr<CefBrowser> browser,
                        CefRefPtr<CefFrame> frame,
                        CefRefPtr<CefV8Context> context) override {
    renderer_context_.OnContextCreated(browser, frame, context);
  }

  void OnContextReleased(CefRefPtr<CefBrowser> browser,
                         CefRefPtr<CefFrame> frame,
                         CefRefPtr<CefV8Context> context) override {
    renderer_context_.OnContextReleased(browser, frame, context);
  }

  void OnFocusedNodeChanged(CefRefPtr<CefBrowser> browser,
                            CefRefPtr<CefFrame> frame,
                            CefRefPtr<CefDOMNode> node) override {
    renderer_context_.OnFocusedNodeChanged(browser, frame, node);
  }
  bool OnProcessMessageReceived(CefRefPtr<CefBrowser> browser, CefRefPtr<CefFrame> frame,
      CefProcessId source, CefRefPtr<CefProcessMessage> message) override {
    return renderer_context_.OnProcessMessageReceived(browser, frame, source, message);
  }

 private:
  HelperProcessOptions options_;
  CefRefPtr<CefClient> client_;
  nexus_web_helper::WebUIRendererContext renderer_context_{false};

  IMPLEMENT_REFCOUNTING(NexusWebUIRuntimeApp);
  DISALLOW_COPY_AND_ASSIGN(NexusWebUIRuntimeApp);
};

}  // namespace

CefRefPtr<CefApp> CreateNexusWebUIRuntimeApp(
    const HelperProcessOptions& options) {
  return new NexusWebUIRuntimeApp(options);
}
