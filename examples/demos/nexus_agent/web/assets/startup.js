(() => {
  "use strict";

  const HEALTH_URL = "http://127.0.0.1:37621/api/health";
  const APP_SCRIPT_URL = "./assets/app.js";
  const SESSION_STATE_KEY = "plugin.nexus_agent.session";
  const PREPARE_ACTION = "plugin.nexus_agent.prepare";
  const STATUS_ACTION = "plugin.nexus_agent.status";
  const SESSION_HEADER = "X-Nexus-Agent-Session";
  const BRIDGE_START_TIMEOUT_MS = 8000;
  const STATUS_INTERVAL_MS = 300;
  const REQUEST_TIMEOUT_MS = 500;

  const startup = document.querySelector(".agent-startup");
  const status = document.getElementById("startup-status");
  const message = document.getElementById("startup-message");
  const actionButton = document.getElementById("startup-retry");
  let webui = null;
  let loadingApp = false;
  let drivingStartup = false;
  let sessionToken = "";
  let currentVersion = "";
  let actionMode = "prepare";
  let i18nMessages = Object.create(null);
  let startupInfo = {
    phase: "starting",
    messageKey: "startup.preparing",
  };
  let startupState = {
    status: "startup.starting",
    message: "startup.preparing",
    action: "startup.retry",
  };
  const fallbacks = {
    "startup.starting": "Starting local service…",
    "startup.preparing": "Starting the local chat service.",
    "startup.ready": "Local service ready",
    "startup.opening": "Opening the chat interface…",
    "startup.loadFailed": "The chat interface failed to load. Try again.",
    "startup.notReady": "Nexus Agent needs attention",
    "startup.timeout": "The local service did not start. Prepare it again to repair the environment.",
    "startup.retry": "Try Again",
    "startup.setupRequired": "One-time preparation required",
    "startup.setupMessage": "Install uv first, then choose Prepare Nexus Agent to download Python 3.11 and locked dependencies into a separate user cache. Blender and the Web runtime are unchanged.",
    "startup.prepareAction": "Prepare Nexus Agent",
    "startup.preparingTitle": "Preparing Nexus Agent…",
    "startup.downloading": "Downloading and configuring the required tools. You can keep using Blender.",
    "startup.repairAction": "Repair and Try Again",
    "startup.prepareFailed": "Preparation failed. Check disk space, write permissions and the network, then retry. Your service settings and credentials are kept.",
    "startup.offline": "Blender online access is disabled. Enable it to download tools or contact a remote AI service.",
    "startup.uvMissing": "uv was not found. Install it using the instructions below, restart Blender and try again.",
    "startup.portBusy": "Another program is using the Nexus Agent connection. Close it, then try again.",
    "startup.bridgeFailed": "The local service could not start. Prepare Nexus Agent again to repair it.",
    "startup.stopFailed": "The local service did not exit. The environment was not changed. Close and reopen this example before retrying.",
    "startup.configFailed": "The local Nexus Agent settings could not be read.",
    "startup.cleanupIncomplete": "Environment preparation or cleanup is incomplete. Close programs using the environment, then repair and retry. The local service will start only after cleanup succeeds.",
    "startup.helpTitle": "First-use requirements",
    "startup.helpTools": "Install uv first, then restart Blender. Preparation downloads Python 3.11 and locked dependencies into a separate user cache.",
    "startup.uvLink": "uv installation instructions",
    "startup.helpChat": "Chat needs your own compatible service URL, API Key and model. Scene tools additionally need the Blender lab MCP source and add-on; see Settings after preparation.",
    "startup.helpData": "Your messages and necessary scene tool results go to your configured AI service. Preparing this environment does not send chats or install Blender MCP."
  };

  const delay = (milliseconds) => new Promise((resolve) => {
    window.setTimeout(resolve, milliseconds);
  });

  function t(key, fallback = fallbacks[key] ?? key) {
    return String(i18nMessages[key] ?? fallback);
  }

  function renderStartup() {
    status.textContent = t(startupState.status);
    message.textContent = t(startupState.message);
    actionButton.textContent = t(startupState.action);
    for (const [id, key] of [
      ["startup-help-title", "startup.helpTitle"],
      ["startup-help-tools", "startup.helpTools"],
      ["startup-uv-link", "startup.uvLink"],
      ["startup-help-chat", "startup.helpChat"],
      ["startup-help-data", "startup.helpData"],
    ]) {
      document.getElementById(id).textContent = t(key);
    }
  }

  function setStartupState(statusKey, messageKey, actionKey = "startup.retry") {
    startupState = { status: statusKey, message: messageKey, action: actionKey };
    renderStartup();
  }

  function applyStartupInfo(snapshot) {
    const item = snapshot?.item ?? snapshot;
    if (!item || typeof item !== "object") {
      return;
    }
    const token = item.token;
    if (typeof token === "string") {
      sessionToken = token;
    }
    const phase = item.phase;
    const messageKey = item.messageKey;
    startupInfo = {
      phase: typeof phase === "string" ? phase : startupInfo.phase,
      messageKey: typeof messageKey === "string" ? messageKey : startupInfo.messageKey,
      targetVersion: String(item.targetVersion ?? ""),
      preparationErrorKey: String(item.preparationErrorKey ?? ""),
    };
  }

  function showBusy(statusKey, messageKey) {
    startup.classList.remove("is-error", "is-action");
    setStartupState(statusKey, messageKey);
    actionButton.hidden = true;
    actionButton.disabled = true;
  }

  function showPreparationPrompt() {
    actionMode = "prepare";
    startup.classList.remove("is-error");
    startup.classList.add("is-action");
    setStartupState("startup.setupRequired", startupInfo.messageKey, "startup.prepareAction");
    actionButton.hidden = false;
    actionButton.disabled = false;
  }

  function showError(messageKey, { repair = true } = {}) {
    actionMode = repair ? "prepare" : "connect";
    startup.classList.remove("is-action");
    startup.classList.add("is-error");
    setStartupState(
      "startup.notReady",
      messageKey,
      repair ? "startup.repairAction" : "startup.retry",
    );
    actionButton.hidden = false;
    actionButton.disabled = false;
  }

  async function startWebUI() {
    if (webui) {
      return true;
    }
    const startedAt = Date.now();
    while (Date.now() - startedAt < 5000) {
      const acquire = window.acquireNexusWebUI;
      const candidate = typeof acquire === "function" ? acquire() : null;
      if (candidate) {
        try {
          await candidate.ready();
          await candidate.state.subscribe(SESSION_STATE_KEY, {}, (snapshot) => {
            // Once the app opens, explicit status replies own reconnection.
            // A delayed subscription snapshot must not restore an old token.
            if (!loadingApp) applyStartupInfo(snapshot);
          });
          void candidate.state.subscribe("plugin.i18n", {}, (snapshot) => {
            const item = snapshot?.item || {};
            i18nMessages = item.messages || Object.create(null);
            document.documentElement.lang = item.locale || "en";
            document.title = t("page.title", "Nexus Agent");
            renderStartup();
          }).catch(() => {
            // The startup page already owns complete English fallbacks.
          });
          webui = candidate;
          return true;
        } catch (_error) {
          return false;
        }
      }
      await delay(16);
    }
    return false;
  }

  async function bridgeCall(action) {
    if (!webui?.action || typeof webui.action.call !== "function") {
      throw new Error("WebUI action bridge is unavailable.");
    }
    return webui.action.call(action, {}, { timeoutMs: 5000 });
  }

  async function refreshStatus() {
    const snapshot = await bridgeCall(STATUS_ACTION);
    applyStartupInfo(snapshot);
  }

  async function bridgeReady() {
    if (!sessionToken) {
      return false;
    }
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    try {
      const response = await fetch(HEALTH_URL, {
        cache: "no-store",
        headers: {
          [SESSION_HEADER]: sessionToken,
        },
        signal: controller.signal,
      });
      if (!response.ok) {
        return false;
      }
      const payload = await response.json();
      currentVersion = String(payload.aiohttpVersion ?? "");
      return payload.bridge === "running";
    } catch {
      return false;
    } finally {
      window.clearTimeout(timeout);
    }
  }

  function loadAgentApp() {
    if (loadingApp) {
      return;
    }
    loadingApp = true;
    if (!Object.hasOwn(window, "__NEXUS_AGENT_SESSION_TOKEN__")) {
      Object.defineProperty(window, "__NEXUS_AGENT_SESSION_TOKEN__", {
        get: () => sessionToken,
        configurable: false,
        enumerable: false,
      });
    }
    if (!Object.hasOwn(window, "__NEXUS_AGENT_ENVIRONMENT__")) {
      Object.defineProperty(window, "__NEXUS_AGENT_ENVIRONMENT__", {
        value: Object.freeze({
          async beforeServiceRequest() {
            await refreshStatus();
            const deadline = performance.now() + BRIDGE_START_TIMEOUT_MS;
            while (startupInfo.phase === "starting" && performance.now() < deadline) {
              if (await bridgeReady()) return;
              await delay(STATUS_INTERVAL_MS);
            }
            throw new Error(t(startupInfo.phase === "starting" ? "startup.timeout" : startupInfo.messageKey));
          },
          async read() {
            await refreshStatus();
            const ready = startupInfo.phase === "starting" && await bridgeReady();
            return { ...startupInfo, currentVersion: ready ? currentVersion : "", ready };
          },
          async prepare() {
            applyStartupInfo(await bridgeCall(PREPARE_ACTION));
            return { ...startupInfo };
          },
        }),
      });
    }
    showBusy("startup.ready", "startup.opening");
    const script = document.createElement("script");
    script.src = APP_SCRIPT_URL;
    script.addEventListener("error", () => {
      loadingApp = false;
      showError("startup.loadFailed", { repair: false });
    });
    document.body.append(script);
  }

  async function driveStartup() {
    if (drivingStartup || loadingApp) {
      return;
    }
    drivingStartup = true;
    let bridgeStartedAt = null;
    try {
      while (!loadingApp) {
        if (startupInfo.phase === "missing") {
          showPreparationPrompt();
          return;
        }
        if (startupInfo.phase === "error") {
          showError(startupInfo.messageKey, { repair: startupInfo.messageKey !== "startup.offline" });
          return;
        }
        if (startupInfo.phase === "preparing") {
          showBusy("startup.preparingTitle", "startup.downloading");
          bridgeStartedAt = null;
        } else {
          showBusy("startup.starting", startupInfo.messageKey || "startup.preparing");
          bridgeStartedAt ??= performance.now();
          if (await bridgeReady()) {
            loadAgentApp();
            return;
          }
          if (performance.now() - bridgeStartedAt >= BRIDGE_START_TIMEOUT_MS) {
            showError("startup.timeout");
            return;
          }
        }
        try {
          await refreshStatus();
        } catch (_error) {
          showError("startup.timeout", { repair: false });
          return;
        }
        await delay(STATUS_INTERVAL_MS);
      }
    } finally {
      drivingStartup = false;
    }
  }

  async function prepareEnvironment() {
    showBusy("startup.preparingTitle", "startup.downloading");
    try {
      const snapshot = await bridgeCall(PREPARE_ACTION);
      applyStartupInfo(snapshot);
    } catch (_error) {
      showError("startup.prepareFailed");
      return;
    }
    await driveStartup();
  }

  async function connect() {
    if (!(await startWebUI())) {
      showError("startup.timeout", { repair: false });
      return;
    }
    try {
      await refreshStatus();
    } catch {
      showError("startup.timeout", { repair: false });
      return;
    }
    await driveStartup();
  }

  actionButton.addEventListener("click", () => {
    actionButton.disabled = true;
    if (actionMode === "prepare") {
      void prepareEnvironment();
    } else {
      void connect();
    }
  });
  void connect();
})();
