(function () {
  "use strict";

  var els = {
    status: document.getElementById("bridgeStatus"),
    objectGrid: document.getElementById("objectGrid"),
    objectsNote: document.getElementById("objectsNote"),
    selectNote: document.getElementById("selectNote"),
    taskAddBtn: document.getElementById("taskAddBtn"),
    taskList: document.getElementById("taskList"),
    tasksNote: document.getElementById("tasksNote"),
    taskActionError: document.getElementById("taskActionError"),
    progressStartBtn: document.getElementById("progressStartBtn"),
    progressFill: document.getElementById("progressFill"),
    progressText: document.getElementById("progressText"),
    progressNote: document.getElementById("progressNote"),
    resourceImage: document.getElementById("resourceImage"),
    resourceLabel: document.getElementById("resourceLabel"),
    resourceChecksum: document.getElementById("resourceChecksum"),
    resourceNote: document.getElementById("resourceNote"),
    transformScrub: document.getElementById("transformScrub"),
    transformValue: document.getElementById("transformValue"),
    transformNote: document.getElementById("transformNote"),
    toastSendBtn: document.getElementById("toastSendBtn"),
    toastNote: document.getElementById("toastNote"),
    toastLayer: document.getElementById("toastLayer")
  };

  var webuiRef = null;
  var connected = false;
  var subscriptionsReady = false;
  var subscriptionError = null;
  // Guard source for dangerous actions: filled from the objects store callback.
  var objectsGuard = null;
  var activeObject = null;
  // The list schema deliberately has no transform fields; the drag lesson reads
  // location from the detail-shaped blender.activeObject store instead.
  var activeDetail = null;
  var transformDragActive = false;
  var selectPending = false;
  var latestTaskAction = 0;
  var progressStartPending = false;
  var progressRunning = false;
  var resourceRenderToken = 0;
  var i18nMessages = Object.create(null);

  function t(key, values, fallback) {
    var result = String(i18nMessages[key] !== undefined ? i18nMessages[key] : (fallback || key));
    Object.keys(values || {}).forEach(function (name) {
      result = result.split("{" + name + "}").join(String(values[name]));
    });
    return result;
  }

  function applyI18n(snapshot) {
    if (snapshot.loading || snapshot.error) { return; }
    var item = snapshot && snapshot.item ? snapshot.item : {};
    i18nMessages = item.messages || Object.create(null);
    document.documentElement.lang = item.locale || "en";
    document.title = t("page.title", {}, "Nexus UI Web · Framework Tour");
    document.querySelectorAll("[data-i18n]").forEach(function (element) {
      element.textContent = t(element.getAttribute("data-i18n"), {}, element.textContent);
    });
    document.querySelectorAll("[data-i18n-aria-label]").forEach(function (element) {
      element.setAttribute("aria-label", t(element.getAttribute("data-i18n-aria-label"), {}, element.getAttribute("aria-label")));
    });
    document.querySelectorAll("[data-i18n-alt]").forEach(function (element) {
      element.setAttribute("alt", t(element.getAttribute("data-i18n-alt"), {}, element.getAttribute("alt")));
    });
    setNote(els.objectsNote, t("common.waiting", {}, "Waiting for data…"), "info");
    setNote(els.selectNote, t("select.initial", {}, "Click any object button in section 1."), "info");
    setNote(els.tasksNote, t("common.waiting", {}, "Waiting for data…"), "info");
    setNote(els.transformNote, t("transform.initial", {}, "Select an object, then drag the control above horizontally."), "info");
    setNote(els.progressNote, t("common.waiting", {}, "Waiting for data…"), "info");
    setNote(els.resourceNote, t("common.waiting", {}, "Waiting for data…"), "info");
    els.resourceLabel.textContent = t("resource.waiting", {}, "Waiting for resource…");
    setNote(els.toastNote, t("toast.waiting", {}, "Waiting for event subscription…"), "info");
  }

  function setStatus(label, stateName) {
    if (stateName !== "error" && subscriptionError) {
      setErrorStatus(subscriptionError);
      return;
    }
    if (stateName === "live") {
      if (!connected) {
        label = t("status.reconnecting", {}, "Reconnecting");
        stateName = "busy";
      } else if (!subscriptionsReady) {
        label = t("status.connecting", {}, "Connecting");
        stateName = "connecting";
      }
    }
    els.status.textContent = label;
    els.status.setAttribute("data-state", stateName);
  }

  function setErrorStatus(error) {
    var code = errorCode(error);
    setStatus(t("status.error", { code: code }, "Error · " + code), "error");
  }

  function setNote(el, message, kind) {
    if (!el) { return; }
    el.textContent = message;
    el.setAttribute("data-kind", kind || "info");
  }

  function text(value, fallback) {
    return value === null || value === undefined || value === "" ? fallback : String(value);
  }

  function round2(value) {
    return Math.round(value * 100) / 100;
  }

  function vector3(value, fallback) {
    var source = Array.isArray(value) && value.length === 3 ? value : fallback;
    return [
      Number(source[0]) || 0,
      Number(source[1]) || 0,
      Number(source[2]) || 0
    ];
  }

  function activeStartLocation() {
    if (!activeObject || !activeDetail) { return null; }
    if (String(activeDetail.id || "") !== String(activeObject.id || "")) { return null; }
    return vector3(activeDetail.location, [0, 0, 0]);
  }

  function updateTransformValue() {
    // During a drag the value display belongs to the local echo; the
    // authoritative refill lands after commit/cancel clears the flag.
    if (transformDragActive) { return; }
    var location = activeStartLocation();
    els.transformValue.textContent = location ? round2(location[0]).toFixed(2) : "0.00";
  }

  function renderActiveDetail(snapshot) {
    if (snapshot.error || snapshot.loading) { return; }
    activeDetail = snapshot.item;
    updateTransformValue();
  }

  function errorCode(error) {
    return error && error.code ? String(error.code) : t("common.unknownError", {}, "Unknown error");
  }

  function resultLabel(status) {
    var code = text(status, "");
    return code ? t("result." + code, {}, code) : t("common.unknownReason", {}, "Unknown reason");
  }

  function transformTargetId(item) {
    var raw = item && item.id !== undefined && item.id !== null ? String(item.id) : "";
    if (/^obj:\d+$/.test(raw)) { return raw; }
    if (/^\d+$/.test(raw)) { return "obj:" + raw; }
    return "";
  }

  function transformCommitFailed(result) {
    return Boolean(
      result && (
        Number(result.writeErrors || 0) > 0 ||
        result.undoErrorCode ||
        result.lastWriteErrorCode
      )
    );
  }

  function transformCommitErrorCode(result) {
    return String(
      (result && (result.lastWriteErrorCode || result.undoErrorCode)) ||
      "write_failed"
    );
  }

  function flashCard(name) {
    var idx = document.querySelector('.card[data-card="' + name + '"] .card-idx');
    if (!idx) { return; }
    idx.classList.remove("pulse");
    void idx.offsetWidth;
    idx.classList.add("pulse");
  }

  /* Lesson 1: a list store. subscribe() fires immediately with a loading
   * placeholder of the same shape as real snapshots, so render code never
   * needs a special first-frame branch. */
  function renderObjects(snapshot, meta) {
    if (snapshot.error) {
      setNote(els.objectsNote, t("common.readFailed", { code: snapshot.error.code }, "Read failed: " + snapshot.error.code), "error");
      return;
    }
    if (snapshot.loading) {
      setNote(els.objectsNote, t("common.loading", {}, "Loading…"), "info");
      return;
    }
    objectsGuard = {
      canonicalKey: meta.canonicalKey,
      subscriptionId: meta.subscriptionId,
      snapshotRevision: snapshot.snapshotRevision
    };
    var realActive = snapshot.items.find(function (item) { return item.active; }) || null;
    activeObject = realActive || snapshot.items[0] || null;
    updateTransformValue();
    els.objectGrid.replaceChildren.apply(els.objectGrid, snapshot.items.map(objectButton));
    setNote(els.objectsNote, t("objects.summary", { count: snapshot.items.length }, snapshot.items.length + " objects; updates live with the scene."), "info");
    refreshSelectNote(realActive);
    flashCard("objects");
  }

  // Lesson 2's note mirrors the real active object (viewport selections
  // included). Action progress/failure messages take precedence: pending
  // actions own the note, and errors stick until the next interaction.
  function refreshSelectNote(realActive) {
    if (selectPending || !els.selectNote) { return; }
    if (els.selectNote.getAttribute("data-kind") === "error") { return; }
    if (!realActive) {
      setNote(els.selectNote, t("select.none", {}, "No active object yet; click an object button above."), "info");
      return;
    }
    var name = text(realActive.name, realActive.id);
    setNote(els.selectNote, t("select.current", { name: name }, "Active: " + name), "ok");
  }

  function objectButton(item) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "object-button";
    if (item.selected) { button.classList.add("is-selected"); }
    if (item.active) { button.classList.add("is-active"); }
    button.addEventListener("click", function () { selectObject(item); });
    var name = document.createElement("span");
    name.className = "object-name";
    name.textContent = text(item.name, item.id);
    var type = document.createElement("span");
    type.className = "object-meta";
    type.textContent = text(item.type, "unknown");
    button.append(name, type);
    return button;
  }

  /* Lesson 2: dangerous builtin actions carry the snapshot guard
   * (canonicalKey + subscriptionId + snapshotRevision). A stale snapshot is
   * rejected by the host with resync_required instead of hitting the wrong
   * object. */
  function selectObject(item) {
    if (!webuiRef || !objectsGuard || !objectsGuard.canonicalKey || !objectsGuard.subscriptionId) {
      setNote(els.selectNote, t("select.notReady", {}, "The subscription is not ready yet; try again shortly."), "error");
      return;
    }
    selectPending = true;
    var name = text(item.name, item.id);
    setNote(els.selectNote, t("select.selecting", { name: name }, "Selecting: " + name), "info");
    webuiRef.action.call("blender.object.select", {
      id: item.id,
      stateKey: "blender.objects",
      canonicalKey: objectsGuard.canonicalKey,
      subscriptionId: objectsGuard.subscriptionId,
      snapshotRevision: objectsGuard.snapshotRevision
    }).then(function () {
      selectPending = false;
      setNote(els.selectNote, t("select.selected", { name: name }, "Selected: " + name), "ok");
    }).catch(function (error) {
      selectPending = false;
      var code = errorCode(error);
      setNote(els.selectNote, t("select.failed", { code: code }, "Selection failed: " + code), "error");
    });
  }

  /* Lesson 3: plugin-owned list state. The add/cancel actions declare
   * invalidates=("plugin.tasks",) on the Python side, so this page never
   * refreshes manually after an action. */
  function renderTasks(snapshot) {
    if (snapshot.error) {
      setNote(els.tasksNote, t("common.readFailed", { code: snapshot.error.code }, "Read failed: " + snapshot.error.code), "error");
      return;
    }
    if (snapshot.loading) {
      setNote(els.tasksNote, t("common.loading", {}, "Loading…"), "info");
      return;
    }
    els.taskList.replaceChildren.apply(els.taskList, snapshot.items.map(taskRow));
    if (!snapshot.items.length) {
      var empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = t("tasks.empty", {}, "No tasks yet. Click “Add Task” to try it.");
      els.taskList.append(empty);
    }
    setNote(els.tasksNote, t("tasks.driven", {}, "The plugin updates task progress; this page renders each change."), "info");
    flashCard("tasks");
  }

  function taskRow(item) {
    var row = document.createElement("div");
    row.className = "task-row";
    var title = document.createElement("span");
    title.className = "task-title";
    title.textContent = text(item.title, item.id);
    var badge = document.createElement("span");
    badge.className = "task-badge";
    badge.setAttribute("data-status", text(item.status, "queued"));
    var status = text(item.status, "queued");
    badge.textContent = t("tasks.status." + status, {}, status || t("common.unknown", {}, "Unknown"));
    row.append(title, badge);
    if (item.status === "queued" || item.status === "running") {
      var cancel = document.createElement("button");
      cancel.type = "button";
      cancel.className = "task-cancel";
      cancel.textContent = t("tasks.cancel", {}, "Cancel");
      cancel.addEventListener("click", function () { cancelTask(item); });
      row.append(cancel);
    }
    return row;
  }

  function beginTaskAction() {
    var attempt = ++latestTaskAction;
    els.taskActionError.hidden = true;
    return function showError(message) {
      if (attempt !== latestTaskAction) { return; }
      els.taskActionError.textContent = message;
      els.taskActionError.hidden = false;
    };
  }

  function addTask() {
    if (!webuiRef) { return; }
    var showError = beginTaskAction();
    webuiRef.action.call("plugin.demo.task.add", {}).then(function (result) {
      if (result && result.added === false) {
        var reason = resultLabel(result.status);
        showError(t("tasks.notAdded", { reason: reason }, "Not added: " + reason));
      }
    }).catch(function (error) {
      var code = errorCode(error);
      showError(t("tasks.addFailed", { code: code }, "Add failed: " + code));
    });
  }

  function cancelTask(item) {
    if (!webuiRef) { return; }
    var showError = beginTaskAction();
    webuiRef.action.call("plugin.demo.task.cancel", { taskId: item.id }).then(function (result) {
      if (result && result.cancelled === false) {
        var reason = resultLabel(result.status);
        showError(t("tasks.cancelFailed", { code: reason }, "Cancel failed: " + reason));
      }
    }).catch(function (error) {
      var code = errorCode(error);
      showError(t("tasks.cancelFailed", { code: code }, "Cancel failed: " + code));
    });
  }

  /* Lesson 4: an item-shaped store (shape: "item"). snapshot.item is null
   * until the provider answers, then holds the single progress record. */
  function renderProgress(snapshot) {
    if (snapshot.error) {
      setNote(els.progressNote, t("common.readFailed", { code: snapshot.error.code }, "Read failed: " + snapshot.error.code), "error");
      return;
    }
    if (snapshot.loading || !snapshot.item) {
      setNote(els.progressNote, t("common.loading", {}, "Loading…"), "info");
      return;
    }
    var value = Math.max(0, Math.min(100, Number(snapshot.item.value) || 0));
    els.progressFill.style.width = value + "%";
    els.progressText.textContent = value + "%";
    progressRunning = snapshot.item.running === true;
    els.progressStartBtn.disabled = progressStartPending || progressRunning;
    setNote(
      els.progressNote,
      snapshot.item.running
        ? t("progress.running", {}, "Running: the plugin updates progress every 0.12 seconds.")
        : t("progress.idle", {}, "Idle; click the button to run the example."),
      "info"
    );
    flashCard("progress");
  }

  function startProgress() {
    if (!webuiRef || progressStartPending || progressRunning) { return; }
    progressStartPending = true;
    els.progressStartBtn.disabled = true;
    webuiRef.action.call("plugin.demo.progress.start", {}).then(function (result) {
      if (result && result.started === false) {
        var reason = resultLabel(result.status);
        setNote(els.progressNote, t("progress.notStarted", { reason: reason }, "Not started: " + reason), "error");
      }
    }).catch(function (error) {
      var code = errorCode(error);
      setNote(els.progressNote, t("progress.startFailed", { code: code }, "Start failed: " + code), "error");
    }).finally(function () {
      progressStartPending = false;
      els.progressStartBtn.disabled = progressRunning;
    });
  }

  function renderResource(snapshot) {
    var renderToken = resourceRenderToken + 1;
    resourceRenderToken = renderToken;
    if (snapshot.error) {
      setNote(els.resourceNote, t("common.readFailed", { code: snapshot.error.code }, "Read failed: " + snapshot.error.code), "error");
      return;
    }
    if (snapshot.loading || !snapshot.item || !snapshot.item.resourceRef) {
      setNote(els.resourceNote, t("common.loading", {}, "Loading…"), "info");
      return;
    }
    var item = snapshot.item;
    var ref = item.resourceRef;
    if (!webuiRef.resource || typeof webuiRef.resource.url !== "function" ||
        typeof webuiRef.resource.arrayBuffer !== "function") {
      setNote(els.resourceNote, t("resource.unsupported", {}, "This window does not support resource reads."), "error");
      return;
    }
    els.resourceLabel.textContent = text(item.label, ref.resourceId || "resource.preview");
    els.resourceChecksum.textContent = "--";
    webuiRef.resource.url(ref).then(function (issue) {
      if (renderToken !== resourceRenderToken) { return null; }
      els.resourceImage.src = issue.url;
      return webuiRef.resource.arrayBuffer(ref);
    }).then(function (buffer) {
      if (renderToken !== resourceRenderToken || !buffer) { return; }
      els.resourceChecksum.textContent = checksum32(buffer);
      var count = text(item.byteLength, ref.byteLength || 0);
      setNote(els.resourceNote, t("resource.read", { count: count }, "Read " + count + " bytes."), "ok");
      flashCard("resource");
    }).catch(function (error) {
      if (renderToken !== resourceRenderToken) { return; }
      var code = errorCode(error);
      setNote(els.resourceNote, t("resource.failed", { code: code }, "Resource read failed: " + code), "error");
    });
  }

  function checksum32(buffer) {
    var view = new Uint8Array(buffer || new ArrayBuffer(0));
    var sum = 0;
    for (var i = 0; i < view.length; i += 1) {
      sum = (sum + view[i]) >>> 0;
    }
    return "0x" + sum.toString(16).padStart(8, "0");
  }

  function transformApi() {
    return webuiRef && webuiRef.interaction && webuiRef.interaction.transform;
  }

  function startTransformDrag(event) {
    if (event && typeof event.preventDefault === "function") { event.preventDefault(); }
    var api = transformApi();
    if (!api || typeof api.drag !== "function") {
      setNote(els.transformNote, t("transform.unsupported", {}, "This window does not support interaction.transform."), "error");
      return;
    }
    if (!activeObject || !activeObject.id) {
      setNote(els.transformNote, t("transform.selectFirst", {}, "Select an object in section 1 first."), "error");
      return;
    }
    var targetId = transformTargetId(activeObject);
    if (!targetId) {
      setNote(els.transformNote, t("transform.noTarget", {}, "The active object has no writable target."), "error");
      return;
    }
    var objectName = text(activeObject.name, targetId);
    var startX = Number(event.clientX) || 0;
    var startLocation = activeStartLocation();
    if (!startLocation) {
      setNote(els.transformNote, t("transform.selectFirst", {}, "Select an object in section 1 first."), "error");
      return;
    }
    var latestLocation = startLocation.slice();
    transformDragActive = true;
    setNote(els.transformNote, t("transform.dragging", { name: objectName }, "Dragging: " + objectName), "info");
    try {
      var gesture = api.drag(event, {
        interactionId: "framework_tour_x_" + Date.now().toString(36),
        targets: [{ targetId: targetId, propertyPath: "location" }],
        updates: function (pointerEvent) {
          var currentX = Number(pointerEvent.clientX);
          if (!isFinite(currentX)) { currentX = startX; }
          latestLocation = [
            round2(startLocation[0] + (currentX - startX) * 0.02),
            startLocation[1],
            startLocation[2]
          ];
          els.transformValue.textContent = latestLocation[0].toFixed(2);
          return [{ targetId: targetId, propertyPath: "location", value: latestLocation }];
        },
        onCommit: function (result) {
          transformDragActive = false;
          if (transformCommitFailed(result)) {
            updateTransformValue();
            var code = transformCommitErrorCode(result);
            setNote(els.transformNote, t("transform.writeError", { code: code }, "Write error: " + code), "error");
            return;
          }
          if (activeDetail && transformTargetId(activeDetail) === targetId) {
            activeDetail = Object.assign({}, activeDetail, { location: latestLocation.slice() });
          }
          updateTransformValue();
          setNote(els.transformNote, t("transform.committed", { name: objectName }, "Committed: " + objectName), "ok");
          flashCard("interaction");
        },
        onCancel: function () {
          transformDragActive = false;
          updateTransformValue();
          setNote(els.transformNote, t("transform.cancelled", { name: objectName }, "Cancelled: " + objectName), "info");
        },
        onError: function (error) {
          transformDragActive = false;
          updateTransformValue();
          var code = errorCode(error);
          setNote(els.transformNote, t("transform.failed", { code: code }, "Drag failed: " + code), "error");
        }
      });
      gesture.ready.catch(function (error) {
        var code = errorCode(error);
        setNote(els.transformNote, t("transform.startFailed", { code: code }, "Start failed: " + code), "error");
      });
    } catch (error) {
      transformDragActive = false;
      var code = errorCode(error);
      setNote(els.transformNote, t("transform.startFailed", { code: code }, "Start failed: " + code), "error");
    }
  }

  /* Lesson 5: transient events. Toasts are fire-and-forget: no replay for
   * new pages, and meta.dropped flags host-side queue overflow. */
  function showToast(message, kind, dropped) {
    var toast = document.createElement("div");
    toast.className = "toast";
    toast.setAttribute("data-kind", kind === "success" ? "success" : "info");
    toast.textContent = dropped
      ? t("toast.dropped", { message: message }, message + " (an earlier event was dropped)")
      : message;
    els.toastLayer.append(toast);
    while (els.toastLayer.children.length > 3) {
      els.toastLayer.removeChild(els.toastLayer.firstChild);
    }
    window.setTimeout(function () {
      toast.classList.add("fade-out");
      window.setTimeout(function () { toast.remove(); }, 450);
    }, 2500);
    flashCard("toast");
  }

  function sendToast() {
    if (!webuiRef) { return; }
    webuiRef.action.call("plugin.demo.toast.send", {}).catch(function (error) {
      var code = errorCode(error);
      setNote(els.toastNote, t("toast.sendFailed", { code: code }, "Send failed: " + code), "error");
    });
  }

  function installLifecycle(webui) {
    if (!webui.lifecycle || typeof webui.lifecycle.on !== "function") { return; }
    webui.lifecycle.on("reconnected", function () {
      connected = true;
      setStatus(t("status.connected", {}, "Connected"), "live");
    });
    webui.lifecycle.on("disconnected", function () {
      connected = false;
      setStatus(t("status.reconnecting", {}, "Reconnecting"), "busy");
    });
    webui.lifecycle.on("stale", function () {
      connected = false;
      setStatus(t("status.stale", {}, "Stale; reopen the window"), "error");
    });
  }

  function startStore(webui, key, query, options, render) {
    return new Promise(function (resolve, reject) {
      if (subscriptionError) { reject(subscriptionError); return; }
      webui.state.store(key, query, options).subscribe(function (snapshot, meta) {
        render(snapshot, meta);
        if (snapshot.error) {
          subscriptionsReady = false;
          subscriptionError = snapshot.error;
          setErrorStatus(snapshot.error);
          reject(snapshot.error);
        } else if (!snapshot.loading) { resolve(); }
      });
    });
  }

  function subscribeAll(webui) {
    // Stores live for the whole page; the SDK cleans them up with the
    // document, so this single-page tour never calls dispose() itself.
    // Wait for each initial snapshot instead of flooding the bounded queue.
    return startStore(webui, "blender.objects", {
      fields: ["id", "name", "type", "selected", "active"],
      limit: 100
    }, {}, renderObjects).then(function () {
      return startStore(webui, "blender.activeObject", {
        fields: ["id", "location"]
      }, { shape: "item" }, renderActiveDetail);
    }).then(function () {
      return startStore(webui, "plugin.tasks", {}, {}, renderTasks);
    }).then(function () {
      return startStore(webui, "plugin.progress", {}, { shape: "item" }, renderProgress);
    }).then(function () {
      return startStore(webui, "plugin.resource_preview", {}, { shape: "item" }, renderResource);
    }).then(function () {
      if (subscriptionError) { throw subscriptionError; }
      return webui.event.on("plugin.toast", function (payload, meta) {
        var data = payload && typeof payload === "object" ? payload : {};
        showToast(text(data.message, t("toast.empty", {}, "(empty notification)")), data.kind, meta.dropped);
      }).then(function () {
        setNote(els.toastNote, t("toast.subscribed", {}, "Subscribed; waiting for notifications."), "info");
      }, function (error) {
        var code = errorCode(error);
        setNote(els.toastNote, t("toast.subscribeFailed", { code: code }, "Event subscription failed: " + code), "error");
        throw error;
      });
    });
  }

  function bridgeUnavailableError() {
    var error = new Error("Nexus WebUI bridge is unavailable.");
    error.code = "bridge_unavailable";
    return error;
  }

  // INTENTIONAL_KEEP: Standalone resource roots keep bridge polling local to each demo.
  function waitForNexusWebUI() {
    var startedAt = Date.now();
    var timeoutMs = 5000;
    return new Promise(function (resolve, reject) {
      function check() {
        var acquire = window.acquireNexusWebUI;
        var webui = typeof acquire === "function" ? acquire() : null;
        if (webui) {
          resolve(webui);
          return;
        }
        if (Date.now() - startedAt >= timeoutMs) {
          reject(bridgeUnavailableError());
          return;
        }
        window.setTimeout(check, 16);
      }
      check();
    });
  }

  function start() {
    setStatus(t("status.connecting", {}, "Connecting"), "connecting");
    waitForNexusWebUI().then(function (webui) {
      webuiRef = webui;
      installLifecycle(webui);
      return webui.ready();
    }).then(function () {
      connected = true;
      return startStore(webuiRef, "plugin.i18n", {}, { shape: "item" }, applyI18n);
    }).then(function () {
      return subscribeAll(webuiRef);
    }).then(function () {
      if (subscriptionError) { throw subscriptionError; }
      subscriptionsReady = true;
      setStatus(t("status.connected", {}, "Connected"), "live");
    }).catch(function (error) {
      subscriptionsReady = false;
      subscriptionError = error;
      setErrorStatus(error);
    });
  }

  els.taskAddBtn.addEventListener("click", addTask);
  els.progressStartBtn.addEventListener("click", startProgress);
  els.transformScrub.addEventListener("pointerdown", startTransformDrag);
  els.toastSendBtn.addEventListener("click", sendToast);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
  } else {
    start();
  }
}());
