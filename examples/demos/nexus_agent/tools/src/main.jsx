import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  KeyRound,
  LoaderCircle,
  MessageSquare,
  MessageSquarePlus,
  RotateCcw,
  Send,
  Settings2,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import "./style.css";
import { currentLocale, t, useI18n } from "./i18n.js";

const BRIDGE_CHAT_URL = "http://127.0.0.1:37621/api/chat";
const BRIDGE_CONFIG_URL = "http://127.0.0.1:37621/api/config";
const BRIDGE_MODELS_URL = "http://127.0.0.1:37621/api/models";
const SESSION_HEADER = "X-Nexus-Agent-Session";
const LEGACY_STORAGE_KEY = "nexus-agent-demo-config";
const BLENDER_MCP_URL = "https://projects.blender.org/lab/blender_mcp";
const NEW_CHAT_TITLE = "__new_chat__";

async function waitForEnvironment(controller, onSnapshot) {
  let startedAt = null;
  while (true) {
    const snapshot = await controller.read();
    onSnapshot?.(snapshot);
    if (snapshot.ready || !["starting", "preparing"].includes(snapshot.phase)) return snapshot;
    if (snapshot.phase === "preparing") startedAt = null;
    else {
      startedAt ??= Date.now();
      if (Date.now() - startedAt >= 8000) return snapshot;
    }
    await new Promise((resolve) => window.setTimeout(resolve, 500));
  }
}

function makeId() {
  return globalThis.crypto?.randomUUID
    ? globalThis.crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function createWelcomeMessage() {
  return {
    id: makeId(),
    kind: "welcome",
    role: "assistant",
    content: "",
  };
}

function createConversation() {
  return {
    id: makeId(),
    title: NEW_CHAT_TITLE,
    messages: [createWelcomeMessage()],
  };
}

function App() {
  useI18n();
  const initialConversationRef = useRef(null);
  if (!initialConversationRef.current) {
    initialConversationRef.current = createConversation();
  }

  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [savedConfig, setSavedConfig] = useState({ baseUrl: "", model: "" });
  const [modelIds, setModelIds] = useState([]);
  const [configBusy, setConfigBusy] = useState(true);
  const [isLoadingModels, setIsLoadingModels] = useState(false);
  const [apiKey, setApiKey] = useState("");
  const [apiKeyConfigured, setApiKeyConfigured] = useState(false);
  const [blenderMcp, setBlenderMcp] = useState(null);
  const [showKey, setShowKey] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [conversations, setConversations] = useState(() => [initialConversationRef.current]);
  const [activeConversationId, setActiveConversationId] = useState(() => initialConversationRef.current.id);
  const [isSending, setIsSending] = useState(false);
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isModelMenuOpen, setIsModelMenuOpen] = useState(false);
  const [environment, setEnvironment] = useState(null);
  const [environmentBusy, setEnvironmentBusy] = useState(false);
  const [environmentMessage, setEnvironmentMessage] = useState("");
  const modelPickerRef = useRef(null);
  const [status, setStatus] = useState({ key: "status.vault" });
  const activeRequestRef = useRef(null);
  const activeConversationIdRef = useRef(activeConversationId);
  const threadRef = useRef(null);

  activeConversationIdRef.current = activeConversationId;

  const activeConversation = useMemo(() => {
    return conversations.find((conversation) => conversation.id === activeConversationId) || conversations[0];
  }, [activeConversationId, conversations]);

  const messages = activeConversation?.messages || [];
  const modelChoices = useMemo(() => {
    const labels = modelIds.map((id) => shortModelName(id, savedConfig.baseUrl));
    const counts = new Map();
    labels.forEach((label) => counts.set(label, (counts.get(label) || 0) + 1));
    return modelIds.map((id, index) => ({ id, label: counts.get(labels[index]) > 1 ? id : labels[index] }));
  }, [modelIds, savedConfig.baseUrl]);


  useEffect(() => {
    let ignore = false;
    loadConfig()
      .then((saved) => {
        if (ignore || !saved) {
          return;
        }
        setBaseUrl(saved.baseUrl || "");
        setModel(normalizeModel(saved.model || ""));
        setSavedConfig({ baseUrl: saved.baseUrl || "", model: saved.model || "" });
        setApiKey("");
        setApiKeyConfigured(Boolean(saved.apiKeyConfigured));
        setBlenderMcp(saved.blenderMcp || null);
        if (!saved.apiKeyConfigured || !saved.baseUrl || !saved.model) setIsSettingsOpen(true);
        setStatus({ key: saved.apiKeyConfigured ? (saved.source === "legacy" ? "status.legacyLoaded" : "status.fileLoaded") : "status.enterKey" });
      })
      .catch((error) => {
        if (!ignore) {
          setIsSettingsOpen(true);
          setStatus({ raw: error.message || t("status.bridgeReadFailed", {}, "The local service settings could not be read.") });
        }
      })
      .finally(() => {
        if (!ignore) setConfigBusy(false);
      });
    return () => {
      ignore = true;
    };
  }, []);

  useEffect(() => {
    const controller = window.__NEXUS_AGENT_ENVIRONMENT__;
    if (!controller) return;
    let ignore = false;
    waitForEnvironment(controller).then((snapshot) => {
      if (!ignore) {
        setEnvironment(snapshot);
        setEnvironmentMessage(snapshot.preparationErrorKey || (snapshot.ready ? ""
          : snapshot.phase === "starting" ? "startup.timeout" : snapshot.messageKey));
      }
    }).catch(() => {
      if (!ignore) setEnvironmentMessage("environment.readFailed");
    });
    return () => { ignore = true; };
  }, []);

  useEffect(() => {
    threadRef.current?.scrollTo({
      top: threadRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [activeConversationId, messages, isSending]);

  useEffect(() => {
    return () => {
      const request = activeRequestRef.current;
      if (request) {
        request.cancelled = true;
        activeRequestRef.current = null;
        request.controller.abort();
      }
    };
  }, []);

  useEffect(() => {
    if (!isModelMenuOpen) return;
    function dismiss(event) {
      if (event.type === "keydown" ? event.key === "Escape" : !modelPickerRef.current?.contains(event.target)) {
        setIsModelMenuOpen(false);
      }
    }
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("keydown", dismiss);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("keydown", dismiss);
    };
  }, [isModelMenuOpen]);

  const configChanged = normalizeBaseUrl(baseUrl) !== savedConfig.baseUrl
    || normalizeModel(model) !== savedConfig.model || Boolean(apiKey.trim());
  const configReady = apiKeyConfigured && Boolean(savedConfig.baseUrl && savedConfig.model) && !configChanged;
  const canSend = !isSending && !configBusy && !isLoadingModels && !environmentBusy
    && environment?.ready !== false && configReady && prompt.trim().length > 0;
  const settingsBusy = configBusy || isLoadingModels || isSending || environmentBusy;
  const canKeepKey = apiKeyConfigured && normalizeBaseUrl(baseUrl) === savedConfig.baseUrl;
  const environmentNeedsUpdate = environment && environment.currentVersion !== environment.targetVersion;

  async function updateEnvironment() {
    const controller = window.__NEXUS_AGENT_ENVIRONMENT__;
    if (!controller || settingsBusy || configChanged) return;
    setEnvironmentBusy(true);
    setEnvironmentMessage("startup.downloading");
    setIsModelMenuOpen(false);
    try {
      const requested = await controller.prepare();
      if (requested.phase === "error") throw { messageKey: requested.messageKey };
      const snapshot = await waitForEnvironment(controller, setEnvironment);
      if (!snapshot.ready) {
        throw { messageKey: snapshot.phase === "starting" ? "startup.timeout" : snapshot.messageKey };
      }
      setEnvironmentMessage(snapshot.preparationErrorKey || (snapshot.currentVersion === snapshot.targetVersion
        ? "environment.updated" : "environment.versionMismatch"));
    } catch (error) {
      setEnvironmentMessage(error.messageKey || "startup.prepareFailed");
      try {
        await waitForEnvironment(controller, setEnvironment);
      } catch {
        setEnvironment((previous) => previous ? { ...previous, ready: false } : previous);
      }
    } finally {
      setEnvironmentBusy(false);
    }
  }

  async function fetchModels() {
    setIsLoadingModels(true);
    setModelIds([]);
    setStatus({ key: "status.modelsLoading" });
    try {
      await window.__NEXUS_AGENT_ENVIRONMENT__.beforeServiceRequest();
      const response = await fetch(BRIDGE_MODELS_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...bridgeHeaders() },
        body: JSON.stringify({ baseUrl: normalizeBaseUrl(baseUrl), apiKey: apiKey.trim() }),
      });
      if (!response.ok) throw new Error(await responseErrorText(response));
      const payload = await response.json();
      setModelIds(payload.models);
      setStatus({ key: payload.models.length ? "status.modelsLoaded" : "status.modelsEmpty", values: { count: payload.models.length } });
    } catch (error) {
      setStatus({ raw: error.message || t("error.modelsUnavailable", {}, "Could not get models. Check the service address and connection, or enter the model manually.") });
    } finally {
      setIsLoadingModels(false);
    }
  }

  async function saveConfig(nextModel = model) {
    setConfigBusy(true);
    const config = {
      apiKey: apiKey.trim(),
      baseUrl: normalizeBaseUrl(baseUrl),
      model: normalizeModel(nextModel),
      updatedAt: new Date().toISOString(),
    };
    try {
      const saved = await saveBridgeConfig(config);
      setBaseUrl(saved.baseUrl);
      setModel(saved.model);
      setSavedConfig({ baseUrl: saved.baseUrl, model: saved.model });
      setApiKey("");
      setShowKey(false);
      setApiKeyConfigured(Boolean(saved.apiKeyConfigured));
      clearLegacyConfig();
      setStatus({ key: "status.saved" });
      return true;
    } catch (error) {
      setStatus({ raw: error.message || t("status.saveFailed", {}, "Save failed: the local service is not running.") });
      return false;
    } finally {
      setConfigBusy(false);
    }
  }

  function toggleModelMenu() {
    if (isModelMenuOpen) {
      setIsModelMenuOpen(false);
      return;
    }
    if (!configReady) {
      setIsSettingsOpen(true);
      setStatus({ key: "status.enterKey" });
      return;
    }
    setIsSettingsOpen(false);
    setIsModelMenuOpen(true);
    fetchModels();
  }

  async function selectModel(id) {
    if (id === savedConfig.model || await saveConfig(id)) setIsModelMenuOpen(false);
  }

  async function clearConfig() {
    setConfigBusy(true);
    try {
      await clearBridgeConfig();
      clearLegacyConfig();
      setApiKey("");
      setApiKeyConfigured(false);
      setBaseUrl("");
      setModel("");
      setSavedConfig({ baseUrl: "", model: "" });
      setModelIds([]);
      setShowKey(false);
      setStatus({ key: "status.cleared" });
    } catch (error) {
      setStatus({ raw: error.message || t("status.clearFailed", {}, "Clear failed: the local service is not running.") });
    } finally {
      setConfigBusy(false);
    }
  }

  function createNewConversation() {
    const conversation = createConversation();
    setConversations((current) => [conversation, ...current]);
    setActiveConversationId(conversation.id);
    setPrompt("");
    setIsSidebarOpen(false);
    setStatus({ key: "status.newChat" });
  }

  function resetCurrentChat() {
    const targetId = activeConversation?.id;
    if (!targetId) return;
    const activeRequest = activeRequestRef.current;
    if (activeRequest && activeRequest.conversationId === targetId) {
      activeRequest.cancelled = true;
      activeRequestRef.current = null;
      activeRequest.controller.abort();
      setIsSending(false);
    }
    setConversations((current) =>
      current.map((conversation) =>
        conversation.id === targetId
          ? { ...conversation, title: NEW_CHAT_TITLE, messages: [createWelcomeMessage()] }
          : conversation,
      ),
    );
    setPrompt("");
    setStatus({ key: "status.chatCleared" });
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (activeRequestRef.current) {
      return;
    }
    if (!canSend || !activeConversation) {
      setStatus({ key: configReady ? "status.enterMessage" : "status.enterKey" });
      return;
    }

    const activeId = activeConversation.id;
    const userMessage = {
      id: makeId(),
      role: "user",
      content: prompt.trim(),
    };
    const assistantId = makeId();
    const assistantMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      pending: true,
    };
    const historyMessages = activeConversation.messages.filter(
      (message) => message.kind !== "welcome",
    );
    const requestMessages = [...historyMessages, userMessage];

    setPrompt("");
    setConversations((current) =>
      current.map((conversation) =>
        conversation.id === activeId
          ? {
              ...conversation,
              title: conversation.title === NEW_CHAT_TITLE ? makeConversationTitle(userMessage.content) : conversation.title,
              messages: [...requestMessages, assistantMessage],
            }
          : conversation,
      ),
    );
    setIsSending(true);
    setStatus({ key: "status.requesting" });

    const controller = new AbortController();
    const request = {
      conversationId: activeId,
      assistantId,
      controller,
      cancelled: false,
    };
    activeRequestRef.current = request;
    const isCurrentRequest = () =>
      activeRequestRef.current === request && !request.cancelled && !controller.signal.aborted;
    const setOwnedStatus = (nextStatus) => {
      if (isCurrentRequest() && activeConversationIdRef.current === activeId) {
        setStatus(nextStatus);
      }
    };

    try {
      await streamService({
        baseUrl: normalizeBaseUrl(baseUrl),
        model: normalizeModel(model),
        messages: requestMessages,
        signal: controller.signal,
        onStatus: setOwnedStatus,
        onToken: (token) => {
          if (!isCurrentRequest()) return;
          setConversations((current) =>
            current.map((conversation) =>
              conversation.id === activeId
                ? {
                    ...conversation,
                    messages: conversation.messages.map((message) =>
                      message.id === assistantId ? { ...message, content: message.content + token } : message,
                    ),
                  }
                : conversation,
            ),
          );
        },
        onContext: (apiMessages) => {
          if (!isCurrentRequest()) return;
          setConversations((current) => current.map((conversation) =>
            conversation.id === activeId
              ? { ...conversation, messages: conversation.messages.map((message) =>
                  message.id === assistantId ? { ...message, apiMessages } : message) }
              : conversation,
          ));
        },
      });
      setOwnedStatus({ key: "status.complete" });
    } catch (error) {
      if (error.name === "AbortError") {
        setOwnedStatus({ key: "status.stopped" });
        return;
      }
      if (!isCurrentRequest()) return;
      setConversations((current) =>
        current.map((conversation) =>
          conversation.id === activeId
            ? {
                ...conversation,
                messages: conversation.messages.map((message) =>
                  message.id === assistantId
                    ? { ...message, content: t("error.request", { error: error.message || t("error.unknown", {}, "Unknown error") }) }
                    : message,
                ),
              }
            : conversation,
        ),
      );
      setOwnedStatus({ key: "status.requestFailed" });
    } finally {
      if (activeRequestRef.current === request) {
        setConversations((current) => current.map((conversation) =>
          conversation.id === activeId
            ? { ...conversation, messages: conversation.messages.map((message) =>
                message.id === assistantId ? { ...message, pending: false } : message) }
            : conversation,
        ));
        activeRequestRef.current = null;
        setIsSending(false);
      }
    }
  }

  function stopGeneration() {
    const request = activeRequestRef.current;
    if (!request) return;
    request.cancelled = true;
    activeRequestRef.current = null;
    request.controller.abort();
    setConversations((current) =>
      current.map((conversation) =>
        conversation.id === request.conversationId
          ? {
              ...conversation,
              messages: conversation.messages.map((message) =>
                message.id === request.assistantId ? { ...message, pending: false } : message,
              ),
            }
          : conversation,
      ),
    );
    setIsSending(false);
    setStatus({ key: "status.stopped" });
  }

  return (
    <main
      className={`app-shell ${isSidebarOpen ? "sidebar-open" : "sidebar-collapsed"}`}
      data-nexus-window
      data-nexus-hit="rounded"
    >
      <aside className={`sidebar ${isSidebarOpen ? "expanded" : "collapsed"}`} aria-label={t("sidebar.aria", {}, "Nexus Agent sidebar")}>
        <div className="sidebar-rail" data-nexus-drag>
          <button
            type="button"
            className="rail-button"
            data-nexus-no-drag
            aria-label={isSidebarOpen ? t("sidebar.collapse", {}, "Collapse chat list") : t("sidebar.expand", {}, "Expand chat list")}
            title={isSidebarOpen ? t("sidebar.collapse", {}, "Collapse chat list") : t("sidebar.expand", {}, "Expand chat list")}
            onClick={() => setIsSidebarOpen((current) => !current)}
          >
            {isSidebarOpen ? <ChevronLeft size={18} /> : <ChevronRight size={18} />}
          </button>

          <div className="rail-mark" aria-hidden="true">
            <Sparkles size={18} />
          </div>

          <div className="rail-title" aria-hidden="true">
            Nexus Agent
          </div>

          <div className="rail-actions">
            <button
              type="button"
              className="rail-button"
              data-nexus-no-drag
              aria-label={t("conversation.new", {}, "New Chat")}
              title={t("conversation.new", {}, "New Chat")}
              onClick={createNewConversation}
            >
              <MessageSquarePlus size={18} />
            </button>
            <button
              type="button"
              className={`rail-button ${isSettingsOpen ? "active" : ""}`}
              data-nexus-no-drag
              aria-label={t("settings", {}, "Settings")}
              title={t("settings", {}, "Settings")}
              onClick={() => setIsSettingsOpen((current) => !current)}
            >
              <Settings2 size={18} />
            </button>
          </div>
        </div>

        <div className="conversation-drawer" data-nexus-no-drag>
          <div className="drawer-header">
            <div>
              <strong>{t("drawer.title", {}, "Chats")}</strong>
              <span>{t("drawer.note", {}, "Kept only until this window closes")}</span>
            </div>
            <button type="button" className="mini-button" aria-label={t("sidebar.collapse", {}, "Collapse chat list")} onClick={() => setIsSidebarOpen(false)}>
              <ChevronLeft size={17} />
            </button>
          </div>

          <button type="button" className="new-chat-button" onClick={createNewConversation}>
            <MessageSquarePlus size={17} />
            {t("conversation.new", {}, "New Chat")}
          </button>

          <nav className="conversation-list" aria-label={t("conversation.list", {}, "Chat list")}>
            {conversations.map((conversation) => (
              <button
                type="button"
                className={`conversation-item ${conversation.id === activeConversation?.id ? "active" : ""}`}
                key={conversation.id}
                onClick={() => {
                  setActiveConversationId(conversation.id);
                  setIsSidebarOpen(false);
                }}
              >
                <MessageSquare size={15} />
                <span>{conversation.title === NEW_CHAT_TITLE ? t("conversation.new", {}, "New Chat") : conversation.title}</span>
              </button>
            ))}
          </nav>
        </div>
      </aside>

      <section className="chat-panel" aria-label={t("chat.aria", {}, "AI chat")}>
        <header className="chat-header">
          <div className="header-drag-zone" data-nexus-drag>
            <div className="chat-title">
              <strong>{activeConversation?.title === NEW_CHAT_TITLE ? "Nexus Agent" : activeConversation?.title}</strong>
              <span>{configReady ? t("header.configured", {}, "AI service configured") : t("header.waitingKey", {}, "Configure the AI service")}</span>
            </div>
          </div>

          <div className="header-actions" data-nexus-no-drag>
            <button
              type="button"
              className={`icon-toolbar-button ${isSettingsOpen ? "active" : ""}`}
              aria-label={t("settings", {}, "Settings")}
              title={t("settings", {}, "Settings")}
              onClick={() => setIsSettingsOpen((current) => !current)}
            >
              <Settings2 size={17} />
            </button>

            <button type="button" className="icon-toolbar-button" aria-label={t("chat.clear", {}, "Clear current chat")} title={t("chat.clear", {}, "Clear current chat")} onClick={resetCurrentChat}>
              <Trash2 size={16} />
            </button>
          </div>
        {environmentNeedsUpdate && !isSettingsOpen ? (
          <button className="environment-notice" type="button" onClick={() => setIsSettingsOpen(true)}>
            {t("environment.updateAvailable", {}, "The chat environment differs from this release’s recommended version. Open Settings to review it.")}
          </button>
        ) : null}
        </header>

        {isSettingsOpen ? (
          <section className="settings-popover" data-nexus-no-drag aria-label={t("settings.aria", {}, "AI service configuration")}>
            <header className="settings-header">
              <div>
                <strong>{t("settings.title", {}, "AI Service Settings")}</strong>
                <span>{t("settings.note", {}, "Chats stay in this window; the API Key uses the system vault")}</span>
              </div>
              <button type="button" className="mini-button" aria-label={t("settings.close", {}, "Close settings")} onClick={() => setIsSettingsOpen(false)}>
                <X size={17} />
              </button>
            </header>

            <label className="field">
              <span>{t("settings.apiUrl", {}, "Service API base URL")}</span>
              <input value={baseUrl} spellCheck="false" disabled={settingsBusy} placeholder={t("settings.urlPlaceholder", {}, "Paste the API base URL supplied by your provider")} onChange={(event) => {
                const nextUrl = event.target.value;
                if (normalizeBaseUrl(nextUrl) !== normalizeBaseUrl(baseUrl)) {
                  setModelIds([]);
                  setModel("");
                  setApiKey("");
                }
                setBaseUrl(nextUrl);
              }} />
              <small>{t("settings.urlHelp", {}, "Use your provider’s Chat Completions API base URL, including /v1 if required. A new address requires its key again.")}</small>
            </label>

            <label className="field">
              <span>
                <KeyRound size={15} />
                {t("settings.apiKey", {}, "API Key")}
              </span>
              <div className="key-row">
                <input
                  type={showKey ? "text" : "password"}
                  value={apiKey}
                  disabled={settingsBusy}
                  spellCheck="false"
                  autoComplete="off"
                  placeholder={canKeepKey ? t("settings.keySaved", {}, "Saved securely; leave blank to keep it") : t("settings.keyPlaceholder", {}, "Enter the key for this service")}
                  onChange={(event) => { setApiKey(event.target.value); setModelIds([]); }}
                />
                <button
                  type="button"
                  className="mini-button"
                  aria-label={t("settings.toggleKey", {}, "Show or hide API Key")}
                  title={t("settings.toggleKey", {}, "Show or hide API Key")}
                  onClick={() => setShowKey(!showKey)}
                >
                  {showKey ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </label>

            <label className="field">
              <span>{t("settings.model", {}, "Model ID")}</span>
              <input value={model} disabled={settingsBusy} spellCheck="false" placeholder={t("settings.modelPlaceholder", {}, "Enter a model ID, or fetch and select one below")} onChange={(event) => setModel(event.target.value)} />
              <small>{t("settings.modelHelp", {}, "Click below to fetch models, or enter one manually. Listing is not a compatibility check; Blender operations require tool-call support.")}</small>
            </label>
            <div className="settings-actions">
              <button type="button" className="secondary" disabled={settingsBusy || !baseUrl.trim() || (!apiKey.trim() && !canKeepKey)} onClick={fetchModels}>
                {isLoadingModels ? t("settings.modelsLoading", {}, "Getting models…") : t("settings.fetchModels", {}, "Get models")}
              </button>
            </div>
            {modelIds.length ? (
              <div className="field">
                <span>{t("model.select", {}, "Select model")}</span>
                <div className="model-results" role="group" aria-label={t("model.select", {}, "Select model")}>
                  {modelIds.map((id) => <button type="button" key={id} disabled={settingsBusy} aria-pressed={model === id} onClick={() => setModel(id)}>{id}</button>)}
                </div>
              </div>
            ) : null}

            <div className="settings-actions">
              <button type="button" disabled={settingsBusy || !baseUrl.trim() || !model.trim() || (!apiKey.trim() && !canKeepKey)} onClick={() => saveConfig()}>
                {t("settings.save", {}, "Save Configuration")}
              </button>
              <button type="button" className="secondary" disabled={settingsBusy} onClick={clearConfig}>
                {t("settings.clear", {}, "Clear")}
              </button>
            </div>
            <div className="status-box">{status.raw || t(status.key, status.values || {})}</div>
            {configChanged ? <p className="settings-hint">{t("settings.unsaved", {}, "Save these settings before chatting. When changing services or models, start a new chat to avoid reusing incompatible context.")}</p> : null}

            {window.__NEXUS_AGENT_ENVIRONMENT__ ? (
              <div className="service-notice environment-settings">
                <strong>{t("environment.title", {}, "Chat environment")}</strong>
                <p>{t("environment.versions", {
                  current: environment?.currentVersion || t("environment.unknown", {}, "unknown"),
                  target: environment?.targetVersion || t("environment.unknown", {}, "unknown"),
                }, "aiohttp: current {current}; recommended {target}")}</p>
                <p>{t("environment.explain", {}, "Update downloads the locked tools and restarts this local service. Saved settings, the system-vault key and this window’s chats are kept. Save changed settings and finish the current reply first.")}</p>
                {environmentNeedsUpdate || (environmentMessage && environmentMessage !== "environment.updated") || environment?.ready === false ? (
                  <button type="button" className="secondary" disabled={settingsBusy || configChanged} onClick={updateEnvironment}>
                    {environmentBusy ? t("environment.updating", {}, "Updating…") : t("environment.update", {}, "Update chat environment")}
                  </button>
                ) : null}
                {environmentMessage ? <p role="status">{t(environmentMessage)}</p> : null}
              </div>
            ) : null}

            <div className="service-notice">
              <p>{t("notice.data", {}, "Your prompts, current chat history and necessary tool results are sent to the API address configured above. Tool results may include object names and local file paths. This example has no ACGGIT data relay.")}</p>
              <p>{t("notice.cost", {}, "Use your own API Key; fees follow your provider’s terms. Tool requests may cause several billable calls. Stopping does not undo dispatched scene operations or incurred charges.")}</p>
              <p>{t("notice.storage", {}, "The API Key is stored in the system password vault. Chats and continuation context remain in this window's memory, not a local chat file; the provider has its own retention rules. Clear removes the saved settings and key.")}</p>
              <p>{t("notice.provider", {}, "Before connecting, review the selected provider’s terms, privacy policy and pricing on its official site. Model names come from your input or the service response; they do not imply endorsement.")}</p>
              <p>{t("notice.independence", {}, "Nexus Agent is an independent example, not a service endorsed or sponsored by the AI provider. Do not send confidential information.")}</p>
            </div>

            <details className="service-notice">
              <summary>{t("setup.sceneTitle", {}, "Prepare Blender scene tools")}</summary>
              <p>{blenderMcp ? t(blenderMcp.messageKey) : t("setup.sceneIntro", {}, "Regular chat only needs your service credentials. Scene tools need both the Blender MCP add-on and its separate local connection program.")}</p>
              <p>{t("setup.sceneSource", {}, "Obtain the Blender lab MCP source below, install its Blender add-on and start its bridge in that add-on's Preferences. Keep the default local address and port 9876.")}</p>
              <div className="notice-links"><a href={BLENDER_MCP_URL} target="_blank" rel="noreferrer">{t("setup.sceneLink", {}, "Blender MCP source")}</a></div>
              <p>{t("setup.sceneConfig", {}, "In the file below, set blenderMcpDir to the absolute path of that source's mcp folder (containing pyproject.toml and blmcp). Use forward slashes in Windows paths. Create the parent folder if missing; preserve other existing settings. Then close and reopen this example.")}</p>
              {blenderMcp?.configPath ? <code>{blenderMcp.configPath}</code> : null}
              <pre>{'{"blenderMcpDir": "/your/source/mcp"}'}</pre>
              <p>{t("setup.sceneInstall", {}, "Before connecting, run the command below with the quoted path replaced by your mcp folder to prepare its separate dependencies. Scene tools can execute Python and modify your file; use a copy for experiments.")}</p>
              <pre>{'uv sync --project "/your/source/mcp"'}</pre>
            </details>

          </section>
        ) : null}

        <div className="thread" ref={threadRef}>
          {messages.map((message) => (
            <article className={`message ${message.role}`} key={message.id}>
              <div className="avatar">{message.role === "assistant" ? <Sparkles size={17} /> : t("user.avatar", {}, "You")}</div>
              <div className="bubble" data-nexus-selectable>
                {message.kind === "welcome" ? <MessageText text={t("welcome", {}, "In Settings, enter your service API URL and key, fetch or enter a model, then save. Regular chat needs no Blender MCP; scene tools need separate setup. Messages go to your service.")} /> : message.content ? <MessageText text={message.content} /> : message.pending ? <TypingDots /> : <MessageText text={t("status.stopped", {}, "Generation stopped.")} />}
              </div>
            </article>
          ))}
        </div>

        <form className="composer" data-nexus-no-drag onSubmit={handleSubmit}>
          <div className="composer-main">
            <textarea
              value={prompt}
              placeholder={configReady ? t("composer.ready", {}, "Enter a message…") : t("composer.needKey", {}, "Save the service URL, key and model in Settings first")}
              disabled={isSending}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              onChange={(event) => setPrompt(event.target.value)}
            />

            <div className="model-picker" ref={modelPickerRef}>
              <button
                type="button"
                className="model-chip"
                aria-label={t("model.select", {}, "Select model")}
                aria-expanded={isModelMenuOpen}
                aria-controls="model-menu"
                title={savedConfig.model || t("model.select", {}, "Select model")}
                disabled={settingsBusy}
                onClick={toggleModelMenu}
              >
                <span>{shortModelName(savedConfig.model, savedConfig.baseUrl) || t("model.select", {}, "Select model")}</span>
              </button>
              {isModelMenuOpen ? (
                <section id="model-menu" className="model-menu" aria-label={t("model.select", {}, "Select model")}>
                  <strong>{t("model.select", {}, "Select model")}</strong>
                  <p>{t("model.versionNotice", {}, "Names come from the service; aliases do not confirm a fixed model version.")}</p>
                  <div className="model-results">
                    {modelChoices.map(({ id, label }) => (
                      <button type="button" key={id} disabled={settingsBusy} title={id} aria-pressed={savedConfig.model === id} onClick={() => selectModel(id)}>{label}</button>
                    ))}
                  </div>
                  {!modelIds.length || status.raw ? <p>{status.raw || t(status.key, status.values || {})}</p> : null}
                  <button type="button" className="model-settings" disabled={settingsBusy} onClick={() => { setIsModelMenuOpen(false); setIsSettingsOpen(true); }}>{t("settings", {}, "Settings")}</button>
                </section>
              ) : null}
            </div>

            {isSending ? (
              <button type="button" aria-label={t("generation.stop", {}, "Stop generation")} title={t("generation.stop", {}, "Stop generation")} onClick={stopGeneration}>
                <RotateCcw size={18} />
              </button>
            ) : (
              <button type="submit" aria-label={t("message.send", {}, "Send message")} title={t("message.send", {}, "Send message")} disabled={!canSend}>
                <Send size={18} />
              </button>
            )}
          </div>
          <p className="ai-disclaimer">{t("notice.ai", {}, "AI output may be inaccurate. Verify important results before use.")}</p>
        </form>
      </section>
    </main>
  );
}

function MessageText({ text }) {
  return (
    <>
      {text.split("\n").map((line, index) => (
        <p key={index}>{line || "\u00a0"}</p>
      ))}
    </>
  );
}

function TypingDots() {
  return (
    <div className="typing">
      <LoaderCircle size={16} />
      <span>{t("generation.running", {}, "Generating")}</span>
    </div>
  );
}

function shortModelName(id, serviceUrl) {
  const segments = id.split("/");
  let label = segments.pop() || id;
  let hostParts = [];
  try {
    hostParts = new URL(serviceUrl).hostname.split(".").slice(-2, -1);
  } catch {
    // An unconfigured service has no hostname to shorten against.
  }
  const prefix = [...segments, ...hostParts].find((part) => part && !["api", "www"].includes(part.toLowerCase()) && label.toLowerCase().startsWith(`${part.toLowerCase()}-`));
  if (prefix) label = label.slice(prefix.length + 1);
  // Preserve unversioned aliases instead of reducing them to a generic family name.
  return /\d/.test(label) ? label : id;
}

function makeConversationTitle(text) {
  const title = text.replace(/\s+/g, " ").trim();
  return title.length > 18 ? `${title.slice(0, 18)}...` : title || NEW_CHAT_TITLE;
}

async function loadConfig() {
  const bridgeConfig = await loadBridgeConfig();
  if (bridgeConfig.apiKeyConfigured) {
    clearLegacyConfig();
    return bridgeConfig;
  }
  const legacyConfig = readLegacyConfig();
  if (!legacyConfig?.apiKey) {
    return bridgeConfig;
  }
  const migrated = await saveBridgeConfig(legacyConfig);
  clearLegacyConfig();
  return { ...migrated, blenderMcp: bridgeConfig.blenderMcp, source: "legacy" };
}

async function loadBridgeConfig() {
  await window.__NEXUS_AGENT_ENVIRONMENT__.beforeServiceRequest();
  let response;
  try {
    response = await fetch(BRIDGE_CONFIG_URL, {
      headers: bridgeHeaders(),
    });
  } catch {
    throw new Error(t("error.bridgeOffline", {}, "The local service is not running. Close this window and reopen Nexus Agent so the panel can start it automatically."));
  }
  if (!response.ok) {
    throw new Error(await responseErrorText(response));
  }
  const payload = await response.json();
  return { ...(payload.config || {}), blenderMcp: payload.blenderMcp, source: "file" };
}

async function saveBridgeConfig(config) {
  await window.__NEXUS_AGENT_ENVIRONMENT__.beforeServiceRequest();
  const response = await fetch(BRIDGE_CONFIG_URL, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...bridgeHeaders(),
    },
    body: JSON.stringify(config),
  });
  if (!response.ok) {
    throw new Error(await responseErrorText(response));
  }
  const payload = await response.json();
  return payload.config || config;
}

async function clearBridgeConfig() {
  await window.__NEXUS_AGENT_ENVIRONMENT__.beforeServiceRequest();
  const response = await fetch(BRIDGE_CONFIG_URL, {
    method: "DELETE",
    headers: bridgeHeaders(),
  });
  if (!response.ok) {
    throw new Error(await responseErrorText(response));
  }
}

function readLegacyConfig() {
  try {
    const raw = localStorage.getItem(LEGACY_STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function clearLegacyConfig() {
  try {
    localStorage.removeItem(LEGACY_STORAGE_KEY);
  } catch {
    // Ignore legacy browser storage cleanup failures.
  }
}

function normalizeBaseUrl(value) {
  return value.trim().replace(/\/+$/, "");
}

function normalizeModel(value) {
  return value.trim();
}

function createAbortError() {
  const error = new Error("Aborted");
  error.name = "AbortError";
  return error;
}

async function streamService({ baseUrl, model, messages, signal, onStatus, onToken, onContext }) {
  if (signal?.aborted) {
    throw createAbortError();
  }
  await window.__NEXUS_AGENT_ENVIRONMENT__.beforeServiceRequest();
  if (signal?.aborted) {
    throw createAbortError();
  }
  let response;
  try {
    response = await fetch(BRIDGE_CHAT_URL, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...bridgeHeaders(),
      },
      body: JSON.stringify({
        baseUrl,
        model,
        // Only completed turns and the new prompt belong in provider context.
        // Stopped or failed turns remain visible without becoming pending tasks.
        messages: messages.flatMap((message, index) => {
          if (message.role !== "user") return message.apiMessages || [];
          const reply = messages[index + 1];
          const completed = reply?.role === "assistant" && reply.apiMessages?.length > 0;
          return index === messages.length - 1 || completed
            ? [{ role: "user", content: message.content }] : [];
        }),
        locale: currentLocale(),
      }),
      signal,
    });
  } catch (error) {
    if (signal?.aborted || error.name === "AbortError") {
      throw createAbortError();
    }
    throw new Error(t("error.bridgeOffline", {}, "The local service is not running. Close this window and reopen Nexus Agent so the panel can start it automatically."));
  }

  if (signal?.aborted) {
    throw createAbortError();
  }
  if (!response.ok) {
    throw new Error(await responseErrorText(response));
  }
  if (!response.body) {
    throw new Error(t("error.noStream", {}, "The local service did not return a streaming response."));
  }

  const reader = response.body.getReader();
  const onAbort = () => {
    reader.cancel().catch(() => {});
  };
  signal?.addEventListener("abort", onAbort, { once: true });
  const decoder = new TextDecoder();
  let buffer = "";
  let apiMessages = null;

  try {
    while (true) {
      if (signal?.aborted) {
        throw createAbortError();
      }
      const { done, value } = await reader.read();
      if (signal?.aborted) {
        throw createAbortError();
      }
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() || "";
      for (const line of lines) {
        if (signal?.aborted) {
          throw createAbortError();
        }
        const trimmed = line.trim();
        if (!trimmed || !trimmed.startsWith("data:")) {
          continue;
        }
        const event = parseBridgeEvent(trimmed.slice(5).trim());
        if (!event) {
          throw new Error(t("error.incompleteStream", {}, "The response was interrupted before completion. Please retry."));
        }
        if (event.type === "done") {
          if (!apiMessages) {
            throw new Error(t("error.incompleteStream", {}, "The response was interrupted before completion. Please retry."));
          }
          onContext(apiMessages);
          return;
        }
        if (event.type === "context" && Array.isArray(event.messages)) {
          apiMessages = event.messages;
        }
        if (event.type === "error") {
          throw new Error(
            event.messageKey
              ? t(event.messageKey, event.values || {}, event.messageKey)
              : event.message || t("error.bridgeRequest", {}, "The local service request failed."),
          );
        }
        if (event.type === "token" && event.content) {
          onToken(event.content);
        }
        if ((event.type === "status" || event.type === "tool") && (event.messageKey || event.message)) {
          onStatus?.(event.messageKey
            ? { key: event.messageKey, values: event.values || {} }
            : { raw: event.message });
        }
      }
    }
    throw new Error(t("error.incompleteStream", {}, "The response was interrupted before completion. Please retry."));
  } catch (error) {
    if (signal?.aborted || error?.name === "AbortError") {
      throw createAbortError();
    }
    throw error;
  } finally {
    signal?.removeEventListener("abort", onAbort);
    try {
      reader.releaseLock();
    } catch {
      // Ignore if the stream lock was already released during cancellation.
    }
  }
}

function bridgeHeaders() {
  const token = window.__NEXUS_AGENT_SESSION_TOKEN__;
  if (typeof token !== "string" || !token) {
    return {};
  }
  return { [SESSION_HEADER]: token };
}

function parseBridgeEvent(data) {
  try {
    return JSON.parse(data);
  } catch {
    return null;
  }
}

async function responseErrorText(response) {
  try {
    const payload = await response.json();
    const code = payload?.error?.code;
    if (code === "api_key_required") {
      return t("error.apiKeyRequired", {}, "API Key is required.");
    }
    const messages = {
      config_required: ["error.configRequired", "Enter the service URL and model first."],
      service_key_required: ["error.serviceKeyRequired", "The service URL changed. Enter the key for this address; the saved key will not be sent."],
      service_auth_failed: ["error.serviceAuthFailed", "The service rejected the credentials. Check the key and account permissions."],
      offline: ["startup.offline", "Blender online access is disabled."],
      models_unavailable: ["error.modelsUnavailable", "Could not get models. Check the service address and connection, or enter the model manually."],
      config_write_failed: ["error.configWriteFailed", "Could not save settings. The previous key was restored; check local write permissions."],
    };
    if (messages[code]) return t(messages[code][0], {}, messages[code][1]);
    if (code === "credential_store_unavailable") {
      return t("error.credentialStore", {}, "The system password vault is unavailable.");
    }
    if (code === "invalid_config") {
      return t("error.invalidConfig", {}, "The API service configuration is invalid. Remote addresses must use HTTPS.");
    }
    return payload?.error?.message || `${response.status} ${response.statusText}`;
  } catch {
    return `${response.status} ${response.statusText}`;
  }
}

createRoot(document.getElementById("root")).render(<App />);
