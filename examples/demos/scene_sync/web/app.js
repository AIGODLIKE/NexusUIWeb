(function () {
  "use strict";

  var state = {
    context: null,
    objects: [],
    objectsTruncated: false,
    objectElements: Object.create(null),
    objectsSource: null,
    selection: [],
    selectionTruncated: false,
    active: null,
    activeSource: null,
    pendingDelete: null,
    subscriptionsReady: false,
    subscriptionError: null,
    connected: false,
    webui: null
  };

  var els = {
    status: document.getElementById("bridgeStatus"),
    sceneName: document.getElementById("sceneName"),
    objectCount: document.getElementById("objectCount"),
    selectionCount: document.getElementById("selectionCount"),
    activeType: document.getElementById("activeType"),
    objectGrid: document.getElementById("objectGrid"),
    activeBasics: document.getElementById("activeBasics"),
    activeTransform: document.getElementById("activeTransform"),
    activeEmpty: document.getElementById("activeEmpty"),
    connEpoch: document.getElementById("connEpoch"),
    connFeatures: document.getElementById("connFeatures"),
    connTimeline: document.getElementById("connTimeline"),
    deleteBtn: document.getElementById("deleteBtn"),
    deleteConfirm: document.getElementById("deleteConfirm"),
    deleteTarget: document.getElementById("deleteTarget"),
    deleteCancelBtn: document.getElementById("deleteCancelBtn"),
    deleteConfirmBtn: document.getElementById("deleteConfirmBtn"),
    guardBtn: document.getElementById("guardBtn"),
    guardResult: document.getElementById("guardResult"),
    xformReadout: document.getElementById("xformReadout"),
    xformHud: document.getElementById("xformHud"),
    xformHudTitle: document.getElementById("xformHudTitle"),
    xformHudValue: document.getElementById("xformHudValue"),
    xformHudDelta: document.getElementById("xformHudDelta")
  };

  var TRANSFORM_FIELDS = ["location", "rotation", "scale"];
  var SCRUB_THRESHOLD = 3;
  var SCRUB_SENSITIVITY = 0.01;
  var SCRUB_FINE_FACTOR = 0.1;
  var FIELD_LABELS = { location: "Location", rotation: "Rotation", scale: "Scale" };
  var AXIS_LABELS = ["X", "Y", "Z"];
  var i18nMessages = Object.create(null);

  function t(key, values, fallback) {
    var result = String(i18nMessages[key] !== undefined ? i18nMessages[key] : (fallback || key));
    Object.keys(values || {}).forEach(function (name) {
      result = result.split("{" + name + "}").join(String(values[name]));
    });
    return result;
  }

  function fieldLabel(field) {
    return t("transform." + field, {}, FIELD_LABELS[field] || field);
  }

  function applyI18n(snapshot) {
    if (snapshot.loading || snapshot.error) { return; }
    var item = snapshot && snapshot.item ? snapshot.item : {};
    i18nMessages = item.messages || Object.create(null);
    document.documentElement.lang = item.locale || "en";
    document.title = t("page.title", {}, "Nexus UI Web · Scene Sync");
    document.querySelectorAll("[data-i18n]").forEach(function (element) {
      element.textContent = t(element.getAttribute("data-i18n"), {}, element.textContent);
    });
    document.querySelectorAll(".xform-slider").forEach(function (slider) {
      var field = slider.getAttribute("data-field");
      var axis = AXIS_LABELS[Number(slider.getAttribute("data-axis")) || 0];
      var label = fieldLabel(field);
      slider.setAttribute("aria-label", t("transform.axisAria", { field: label, axis: axis }, label + " " + axis));
      var input = sliderEditEl(slider);
      if (input) {
        input.setAttribute("aria-label", t("transform.inputAria", { field: label, axis: axis }, label + " " + axis + " value input"));
      }
    });
    render();
  }

  // Drag-to-scrub state for the transform sliders. Below the 3px threshold the
  // pointer is only tracked; past it the gesture is handed to the formal
  // interaction.transform drag helper (per-frame coalescing, Esc-cancel and
  // pointer capture live in the SDK). `current` holds the per-gesture closure
  // so a late commit/cancel callback can never race a newly started gesture.
  var scrub = {
    field: null,
    axis: 0,
    el: null,
    pointerId: null,
    startX: 0,
    current: null
  };

  function setStatus(label, stateName) {
    if (stateName !== "error" && state.subscriptionError) {
      setErrorStatus(state.subscriptionError);
      return;
    }
    if (stateName === "live") {
      if (!state.connected) {
        label = t("status.reconnecting", {}, "Reconnecting");
        stateName = "busy";
      } else if (!state.subscriptionsReady) {
        label = t("status.connecting", {}, "Connecting");
        stateName = "connecting";
      }
    }
    els.status.textContent = label;
    els.status.setAttribute("data-state", stateName);
  }

  function setErrorStatus(error) {
    setStatus(error && error.code
      ? t("status.errorCode", { code: error.code }, "Error · " + error.code)
      : t("status.error", {}, "Error"), "error");
  }

  function transformErrorLabel(error, meta) {
    var phase = meta && meta.phase ? String(meta.phase) : "";
    var phaseLabel = phase === "begin" ? t("transform.phaseBegin", {}, "Begin")
      : phase === "move" ? t("transform.phaseMove", {}, "Preview")
      : phase === "end" || phase === "commit" ? t("transform.phaseCommit", {}, "Commit")
      : phase === "cancel" || phase === "escape" || phase === "manual" ? t("transform.phaseCancel", {}, "Cancel")
      : "";
    var code = error && error.code ? error.code : t("fallback.unknown", {}, "Unknown");
    return phaseLabel
      ? t("transform.phaseError", { phase: phaseLabel, code: code }, phaseLabel + " error · " + code)
      : t("transform.error", { code: code }, "Error · " + code);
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

  function setGuard(label, kind) {
    els.guardResult.textContent = label;
    els.guardResult.setAttribute("data-kind", kind);
  }

  function text(value, fallback) {
    return value === null || value === undefined || value === "" ? fallback : String(value);
  }

  function fmtNum(value) {
    var num = Number(value);
    if (!isFinite(num)) { num = 0; }
    return String(Math.round(num * 1000) / 1000);
  }

  function flashCard(name) {
    var idx = document.querySelector('.card[data-card="' + name + '"] .card-idx');
    if (!idx) { return; }
    idx.classList.remove("pulse");
    void idx.offsetWidth;
    idx.classList.add("pulse");
  }

  function setMetric(el, value) {
    if (!el || el.textContent === value) { return; }
    el.textContent = value;
    el.classList.remove("bump");
    void el.offsetWidth;
    el.classList.add("bump");
  }

  function timeNow() {
    var now = new Date();
    return [now.getHours(), now.getMinutes(), now.getSeconds()].map(function (n) {
      return (n < 10 ? "0" : "") + n;
    }).join(":");
  }

  function pushTimeline(label, epoch) {
    var list = els.connTimeline;
    if (!list) { return; }
    var placeholder = list.querySelector(".empty");
    if (placeholder) { list.removeChild(placeholder); }
    var row = document.createElement("li");
    var stamp = document.createElement("time");
    stamp.textContent = timeNow();
    var suffix = epoch === null || epoch === undefined
      ? ""
      : t("timeline.connection", { epoch: epoch }, " · connection " + epoch);
    row.append(stamp, document.createTextNode(label + suffix));
    list.append(row);
    while (list.children.length > 8) {
      list.removeChild(list.firstChild);
    }
  }

  function renderConnection(info) {
    if (!info || typeof info !== "object") { return; }
    if (info.connectionEpoch !== null && info.connectionEpoch !== undefined && els.connEpoch) {
      els.connEpoch.textContent = String(info.connectionEpoch);
    }
    if (Array.isArray(info.features) && els.connFeatures) {
      els.connFeatures.textContent = t("features.count", { count: info.features.length }, info.features.length + " items");
    }
  }

  function render() {
    var objects = state.objects || [];
    var selection = state.selection || [];
    var active = state.active || null;
    els.sceneName.textContent = state.context
      ? text(state.context.sceneId, t("fallback.scene", {}, "Scene"))
      : t("fallback.scene", {}, "Scene");
    setMetric(els.objectCount, String(objects.length) + (state.objectsTruncated ? "+" : ""));
    setMetric(els.selectionCount, String(selection.length) + (state.selectionTruncated ? "+" : ""));
    setMetric(els.activeType, active
      ? text(active.type, t("fallback.object", {}, "Object"))
      : t("fallback.none", {}, "None"));
    renderActive(active);
  }

  function renderObjects(objects) {
    var nextElements = Object.create(null);
    var cursor = els.objectGrid.firstElementChild;
    for (var index = 0; index < (objects || []).length; index++) {
      var item = objects[index];
      var id = item && item.id ? String(item.id) : "";
      if (!id) { continue; }
      if (nextElements[id]) { continue; }
      var node = state.objectElements[id] || objectButton(item);
      updateObjectButton(node, item);
      nextElements[id] = node;
      if (node === cursor) {
        cursor = cursor.nextElementSibling;
      } else {
        els.objectGrid.insertBefore(node, cursor);
      }
    }
    while (cursor) {
      var next = cursor.nextElementSibling;
      cursor.remove();
      cursor = next;
    }
    state.objectElements = nextElements;
  }

  function objectButton(item) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "object-button";
    button.addEventListener("click", function () { selectObject(button.__nexusObjectItem); });
    var title = document.createElement("span");
    title.className = "object-name";
    var meta = document.createElement("span");
    meta.className = "object-meta";
    button.append(title, meta);
    updateObjectButton(button, item);
    return button;
  }

  function updateObjectButton(button, item) {
    button.__nexusObjectItem = item;
    button.dataset.objectId = item.id;
    button.classList.toggle("is-selected", Boolean(item.selected));
    button.classList.toggle("is-active", Boolean(item.active));
    var title = button.querySelector(".object-name");
    var meta = button.querySelector(".object-meta");
    var titleText = text(item.name, item.id);
    var metaText = text(item.type, t("fallback.unknown", {}, "Unknown"));
    if (title && title.textContent !== titleText) { title.textContent = titleText; }
    if (meta && meta.textContent !== metaText) { meta.textContent = metaText; }
  }

  function snapshotSource(key, snapshot, meta) {
    if (snapshot.loading || snapshot.error || !meta.canonicalKey || !meta.subscriptionId || !snapshot.snapshotRevision) {
      return null;
    }
    return {
      stateKey: key,
      canonicalKey: meta.canonicalKey,
      subscriptionId: meta.subscriptionId,
      snapshotRevision: snapshot.snapshotRevision
    };
  }

  function objectGuardArgs(id, source) {
    return {
      id: id,
      stateKey: source.stateKey,
      canonicalKey: source.canonicalKey,
      subscriptionId: source.subscriptionId,
      snapshotRevision: source.snapshotRevision
    };
  }

  function selectObject(item) {
    if (!state.webui || !state.objectsSource || !item || !item.id) { return; }
    setStatus(t("status.selecting", {}, "Selecting"), "busy");
    state.webui.action.call(
      "blender.object.select",
      objectGuardArgs(item.id, state.objectsSource)
    ).then(function () {
      setStatus(t("status.connected", {}, "Connected"), "live");
    }).catch(function (error) {
      setStatus(error && error.code
        ? t("status.errorCode", { code: error.code }, "Error · " + error.code)
        : t("status.error", {}, "Error"), "error");
    });
  }

  function hideDeleteConfirmation() {
    state.pendingDelete = null;
    if (els.deleteConfirm) { els.deleteConfirm.hidden = true; }
  }

  function requestDeleteActiveObject() {
    var active = state.active;
    if (!state.connected || !state.activeSource || !active || !active.id) {
      setGuard(t("guard.noActive", {}, "There is no active object to delete."), "idle");
      return;
    }
    state.pendingDelete = {
      id: String(active.id),
      name: text(active.name, active.id),
      source: state.activeSource
    };
    if (els.deleteTarget) { els.deleteTarget.textContent = state.pendingDelete.name; }
    if (els.deleteConfirm) { els.deleteConfirm.hidden = false; }
    setGuard(t("guard.confirm", {}, "Confirm deletion of the active object."), "idle");
  }

  function deleteActiveObject() {
    var pending = state.pendingDelete;
    if (!state.webui || !pending) {
      hideDeleteConfirmation();
      return;
    }
    hideDeleteConfirmation();
    setStatus(t("status.deleting", {}, "Deleting"), "busy");
    state.webui.action.call(
      "blender.object.delete",
      objectGuardArgs(pending.id, pending.source)
    ).then(function () {
      setStatus(t("status.connected", {}, "Connected"), "live");
      setGuard(t("guard.deleted", {}, "Deleted successfully."), "ok");
    }).catch(function (error) {
      var code = error && error.code ? error.code : t("fallback.unknown", {}, "Unknown");
      setStatus(error && error.code
        ? t("status.errorCode", { code: error.code }, "Error · " + error.code)
        : t("status.error", {}, "Error"), "error");
      setGuard(t("guard.rejected", { code: code }, "Delete rejected: " + code), "idle");
    });
  }

  function guardTest() {
    var active = state.active;
    if (!state.connected || !state.activeSource || !active || !active.id) {
      setGuard(t("guard.needsSnapshot", {}, "Select an active object before testing outdated-action protection."), "idle");
      return;
    }
    var args = objectGuardArgs(active.id, state.activeSource);
    var staleRevision = args.snapshotRevision - 1;
    args.snapshotRevision = staleRevision;
    setGuard(t("guard.testing", { revision: staleRevision }, "Testing a delete request from outdated scene state " + staleRevision + "…"), "idle");
    state.webui.action.call(
      "blender.object.delete",
      args
    ).then(function () {
      setGuard(t("guard.leaked", {}, "Protection failed: the outdated delete request was executed."), "leaked");
    }).catch(function (error) {
      var code = error && error.code ? error.code : "";
      if (code === "resync_required" || code === "state_not_found" || (staleRevision === 0 && code === "invalid_params")) {
        setGuard(t("guard.protected", { code: code }, "Protection passed: the outdated request was rejected (" + code + "); the object was not changed."), "rejected");
      } else {
        var errorCode = code || t("fallback.unknown", {}, "Unknown");
        setGuard(t("guard.unexpected", { code: errorCode }, "Rejected with unexpected error code: " + errorCode + "."), "error");
      }
    });
  }

  function activeRotationMode(item) {
    return item && item.rotationMode ? String(item.rotationMode) : "XYZ";
  }

  function activeRotationValues(item) {
    if (!item) { return [0, 0, 0]; }
    return Array.isArray(item.rotationEffective) ? item.rotationEffective : item.rotation;
  }

  function abortRotationScrubForModeChange(drag) {
    if (!drag || drag.abortedByModeChange) { return; }
    drag.abortedByModeChange = true;
    drag.finish(
      t("status.connected", {}, "Connected"),
      "live",
      t("transform.modeChanged", {}, "Rotation mode changed · Reloaded")
    );
    if (drag.gesture && typeof drag.gesture.cancel === "function") {
      drag.gesture.cancel();
    }
  }

  function renderActive(item) {
    var targetId = transformTargetId(item);
    var rotationMode = activeRotationMode(item);
    document.querySelectorAll(".xform-slider.is-editing").forEach(function (slider) {
      var edit = sliderEditEl(slider);
      var field = slider.getAttribute("data-field");
      if (edit.getAttribute("data-target") !== targetId ||
          (field === "rotation" && edit.getAttribute("data-rotation-mode") !== rotationMode)) {
        revertSliderEdit(slider, false);
      }
    });
    var abortedRotationScrub = false;
    if (scrub.current && scrub.current.field === "rotation") {
      var sameTarget = Boolean(item && targetId === scrub.current.target.targetId);
      if (sameTarget && scrub.current.rotationMode && rotationMode !== scrub.current.rotationMode) {
        abortRotationScrubForModeChange(scrub.current);
        abortedRotationScrub = true;
      }
    }
    if (state.pendingDelete && (!item || String(item.id) !== state.pendingDelete.id)) {
      hideDeleteConfirmation();
    }
    els.activeBasics.replaceChildren();
    if (!item) {
      addBasic(t("basic.status", {}, "Status"), t("basic.noActive", {}, "No active object"));
      els.activeTransform.hidden = true;
      els.activeEmpty.hidden = false;
      return;
    }
    els.activeEmpty.hidden = true;
    addBasic(t("basic.name", {}, "Name"), text(item.name, item.id));
    addBasic(t("basic.type", {}, "Type"), text(item.type, t("fallback.unknown", {}, "Unknown")));
    addBasic(t("basic.visible", {}, "Visible"), item.visible ? t("value.yes", {}, "Yes") : t("value.no", {}, "No"));
    addBasic(t("basic.selected", {}, "Selected"), item.selected ? t("value.yes", {}, "Yes") : t("value.no", {}, "No"));
    addBasic(t("basic.rotationMode", {}, "Rotation mode"), rotationMode);
    els.activeTransform.hidden = false;
    updateAxes("location", item.location);
    updateAxes("rotation", activeRotationValues(item), abortedRotationScrub);
    updateAxes("scale", item.scale);
  }

  function addBasic(label, value) {
    var term = document.createElement("dt");
    var desc = document.createElement("dd");
    term.textContent = label;
    desc.textContent = value;
    els.activeBasics.append(term, desc);
  }

  function sliderEl(field, axis) {
    return document.querySelector(
      '.xform-slider[data-field="' + field + '"][data-axis="' + axis + '"]'
    );
  }

  function sliderValueEl(slider) {
    return slider ? slider.querySelector(".xform-slider-value") : null;
  }

  function sliderEditEl(slider) {
    return slider ? slider.querySelector(".xform-slider-edit") : null;
  }

  function setSliderDisplay(slider, value) {
    if (!slider) { return; }
    var label = sliderValueEl(slider);
    if (label) { label.textContent = fmtNum(value); }
    slider.setAttribute("aria-valuenow", fmtNum(value));
  }

  function updateAxes(field, values, forceUpdate) {
    if (!forceUpdate && shouldSuppressTransformEcho(field)) { return; }
    var arr = Array.isArray(values) ? values : [0, 0, 0];
    for (var axis = 0; axis < 3; axis++) {
      var slider = sliderEl(field, axis);
      // Never overwrite the slider the user is typing into.
      if (!slider || slider.classList.contains("is-editing")) { continue; }
      setSliderDisplay(slider, arr[axis]);
    }
  }

  function activeTransformValues(field) {
    var active = state.active || {};
    var values = field === "rotation" ? activeRotationValues(active) : active[field];
    var result = [];
    for (var axis = 0; axis < 3; axis++) {
      var num = Array.isArray(values) ? Number(values[axis]) : NaN;
      result.push(isFinite(num) ? num : 0);
    }
    return result;
  }

  function transformProperty(field) {
    return field;
  }

  function transformTargetId(active) {
    var raw = active && active.id !== undefined && active.id !== null ? String(active.id) : "";
    if (/^obj:\d+$/.test(raw)) { return raw; }
    if (/^\d+$/.test(raw)) { return "obj:" + raw; }
    return "";
  }

  function transformApi() {
    var api = state.webui && state.webui.interaction && state.webui.interaction.transform;
    return api && typeof api.begin === "function" && typeof api.drag === "function" ? api : null;
  }

  function transformTarget(field) {
    var active = state.active;
    var targetId = transformTargetId(active);
    if (!targetId) { return null; }
    return { targetId: targetId, propertyPath: transformProperty(field) };
  }

  function shouldSuppressTransformEcho(field) {
    if (scrub.current && scrub.current.field === field &&
        scrub.current.target.targetId === transformTargetId(state.active)) { return true; }
    var api = transformApi();
    var target = transformTarget(field);
    return Boolean(api && target && api.isSuppressed(target.targetId, target.propertyPath));
  }

  function commitVector(field, values) {
    var api = transformApi();
    var target = transformTarget(field);
    if (!api || !target) {
      setStatus(t("status.bridgeNotReady", {}, "Error · bridge_not_ready"), "error");
      return;
    }
    var update = { targetId: target.targetId, propertyPath: target.propertyPath, value: values };
    setStatus(t("transform.writing", {}, "Writing"), "busy");
    api.begin({
      targets: [target]
    }).then(function (handle) {
      return handle.commit([update]);
    }).then(function (result) {
      if (transformCommitFailed(result)) {
        var code = transformCommitErrorCode(result);
        updateAxes(field, activeTransformValues(field), true);
        if (field === "rotation" && code === "resync_required") {
          setStatus(t("status.connected", {}, "Connected"), "live");
          return;
        }
        setStatus(t("transform.writeError", { code: code }, "Write error · " + code), "error");
        return;
      }
      setStatus(t("status.connected", {}, "Connected"), "live");
      updateAxes(field, activeTransformValues(field));
      flashCard("active");
    }).catch(function (error) {
      var code = error && error.code ? error.code : "";
      updateAxes(field, activeTransformValues(field), true);
      if (field === "rotation" && (code === "interaction_not_active" || code === "resync_required")) {
        setStatus(t("status.connected", {}, "Connected"), "live");
        return;
      }
      setStatus(transformErrorLabel(error), "error");
    });
  }

  function sliderFieldAndAxis(slider) {
    return {
      field: slider.getAttribute("data-field"),
      axis: Number(slider.getAttribute("data-axis")) || 0
    };
  }

  function resetScrubTracking() {
    scrub.field = null;
    scrub.axis = 0;
    scrub.el = null;
    scrub.pointerId = null;
    scrub.startX = 0;
  }

  function removeSliderListeners(slider) {
    if (!slider) { return; }
    slider.removeEventListener("pointermove", onSliderPointerMove);
    slider.removeEventListener("pointerup", onSliderPointerUp);
    slider.removeEventListener("pointercancel", onSliderPointerCancel);
  }

  function onSliderPointerDown(event) {
    if (event.button !== 0) { return; }
    // One gesture at a time; ignore presses while a commit is still in flight.
    if (scrub.current || scrub.el) { return; }
    var slider = event.currentTarget;
    if (slider.classList.contains("is-editing")) { return; }
    scrub.field = slider.getAttribute("data-field");
    scrub.axis = Number(slider.getAttribute("data-axis")) || 0;
    scrub.el = slider;
    scrub.pointerId = event.pointerId;
    scrub.startX = event.clientX;
    // Capture immediately: without it a sub-threshold flick off the element
    // swallows the pointerup, and the stale tracking state would lock every
    // slider until reload (the one-gesture guard above never clears).
    try { slider.setPointerCapture(event.pointerId); } catch (error) { void error; }
    // No preventDefault yet: a press that stays under the threshold is a click
    // (keyboard-edit entry), matching Blender's number-field behavior.
    slider.addEventListener("pointermove", onSliderPointerMove);
    slider.addEventListener("pointerup", onSliderPointerUp);
    slider.addEventListener("pointercancel", onSliderPointerCancel);
  }

  function onSliderPointerMove(event) {
    if (scrub.pointerId === null || event.pointerId !== scrub.pointerId) { return; }
    var dx = event.clientX - scrub.startX;
    if (Math.abs(dx) < SCRUB_THRESHOLD) { return; }
    var slider = scrub.el;
    removeSliderListeners(slider);
    beginSliderScrub(slider, event);
  }

  function onSliderPointerUp(event) {
    if (scrub.pointerId === null || event.pointerId !== scrub.pointerId) { return; }
    var slider = scrub.el;
    removeSliderListeners(slider);
    resetScrubTracking();
    enterSliderEdit(slider);
  }

  function onSliderPointerCancel(event) {
    if (scrub.pointerId === null || event.pointerId !== scrub.pointerId) { return; }
    removeSliderListeners(scrub.el);
    resetScrubTracking();
  }

  function beginSliderScrub(slider, event) {
    var api = transformApi();
    var field = scrub.field;
    var axis = scrub.axis;
    var target = transformTarget(field);
    resetScrubTracking();
    if (!api || !target || !slider) {
      setStatus(t("status.bridgeNotReady", {}, "Error · bridge_not_ready"), "error");
      return;
    }
    var baseVector = activeTransformValues(field);
    var drag = {
      field: field,
      axis: axis,
      el: slider,
      target: target,
      rotationMode: field === "rotation" ? activeRotationMode(state.active) : null,
      gesture: null,
      abortedByModeChange: false,
      finished: false,
      finish: null,
      baseVector: baseVector,
      startValue: baseVector[axis],
      accum: baseVector[axis],
      lastX: event.clientX,
      previewCount: 0,
      commitStartedAt: 0
    };
    scrub.current = drag;
    slider.classList.add("is-scrubbing");
    document.body.classList.add("scrubbing");
    setStatus(t("transform.dragging", {}, "Dragging"), "busy");
    showScrubHud(drag);
    updateReadout(drag, t("transform.dragging", {}, "Dragging"));

    function dragUpdates(pointerEvent, context) {
      // Incremental accumulation (not startX mapping) so Shift fine-tuning can
      // change sensitivity mid-drag without re-mapping the whole distance.
      // The SDK replays the original start event once begin resolves (phase
      // "start"); its stale coordinates must not feed the accumulator, or the
      // pre-begin movement would flicker back for one frame.
      if (!context || context.phase !== "start") {
        var fine = pointerEvent.shiftKey ? SCRUB_FINE_FACTOR : 1;
        var x = Number(pointerEvent.clientX);
        if (!isFinite(x)) { x = drag.lastX; }
        drag.accum += (x - drag.lastX) * SCRUB_SENSITIVITY * fine;
        drag.lastX = x;
      }
      var value = drag.accum;
      if (context && context.phase === "end") { drag.commitStartedAt = performance.now(); }
      if (transformTargetId(state.active) === target.targetId) {
        setSliderDisplay(slider, value);
      }
      updateScrubHud(drag, value);
      var vector = drag.baseVector.slice();
      vector[axis] = value;
      return [{ targetId: target.targetId, propertyPath: target.propertyPath, value: vector }];
    }

    function restoreDisplay() {
      if (transformTargetId(state.active) === target.targetId) {
        setSliderDisplay(slider, drag.startValue);
      }
    }

    function finish(label, statusName, summary) {
      if (drag.finished) { return; }
      drag.finished = true;
      slider.classList.remove("is-scrubbing");
      document.body.classList.remove("scrubbing");
      hideScrubHud();
      if (scrub.current === drag) { scrub.current = null; }
      setStatus(label, statusName);
      finishReadout(drag, summary);
    }
    drag.finish = finish;

    function finishRotationModeChanged() {
      updateAxes(drag.field, activeTransformValues(drag.field), true);
      finish(
        t("status.connected", {}, "Connected"),
        "live",
        t("transform.modeChanged", {}, "Rotation mode changed · Reloaded")
      );
    }

    try {
      var gesture = api.drag(event, {
        element: slider,
        targets: [target],
        updates: dragUpdates,
        onPreview: function () {
          drag.previewCount += 1;
          updateReadout(drag, t("transform.dragging", {}, "Dragging"));
        },
        onCommit: function (result) {
          if (drag.abortedByModeChange) { return; }
          var commitMs = drag.commitStartedAt
            ? Math.round(performance.now() - drag.commitStartedAt)
            : null;
          if (transformCommitFailed(result)) {
            var code = transformCommitErrorCode(result);
            if (drag.field === "rotation" && code === "resync_required") {
              finishRotationModeChanged();
              return;
            }
            var label = t("transform.writeError", { code: code }, "Write error · " + code);
            finish(label, "error", label);
            return;
          }
          finish(t("status.connected", {}, "Connected"), "live", commitSummary(commitMs, result));
          updateAxes(drag.field, activeTransformValues(drag.field));
          flashCard("active");
        },
        onCancel: function (result, meta) {
          if (drag.abortedByModeChange) { return; }
          if (transformCommitFailed(result)) {
            var code = transformCommitErrorCode(result);
            if (drag.field === "rotation" && code === "resync_required") {
              finishRotationModeChanged();
              return;
            }
            updateAxes(drag.field, activeTransformValues(drag.field), true);
            var label = t("transform.writeError", { code: code }, "Write error · " + code);
            finish(label, "error", label);
            return;
          }
          restoreDisplay();
          finish(
            t("transform.cancelled", {}, "Cancelled"),
            "live",
            meta && meta.phase === "escape"
              ? t("transform.escapeRollback", {}, "Esc Cancel · Restored starting value")
              : t("transform.cancelRollback", {}, "Cancelled · Restored starting value")
          );
        },
        onError: function (error, meta) {
          if (drag.abortedByModeChange) { return; }
          var code = error && error.code ? error.code : "";
          if (drag.field === "rotation" && (code === "interaction_not_active" || code === "resync_required")) {
            finishRotationModeChanged();
            return;
          }
          restoreDisplay();
          finish(
            transformErrorLabel(error, meta),
            "error",
            t("transform.error", {
              code: code || t("fallback.unknown", {}, "Unknown")
            }, "Error · " + (code || t("fallback.unknown", {}, "Unknown")))
          );
        }
      });
      drag.gesture = gesture;
      gesture.ready.catch(function () {});
    } catch (error) {
      restoreDisplay();
      finish(
        transformErrorLabel(error),
        "error",
        t("transform.error", {
          code: error && error.code ? error.code : t("fallback.unknown", {}, "Unknown")
        }, "Error · " + (error && error.code ? error.code : t("fallback.unknown", {}, "Unknown")))
      );
    }
  }

  function commitSummary(commitMs, result) {
    var parts = [];
    if (commitMs !== null) {
      parts.push(t("transform.commitTime", { value: commitMs }, "Commit " + commitMs + "ms"));
    }
    if (result && result.undoPushed) {
      parts.push(t("transform.undoPushed", {}, "Undo step created"));
    }
    return parts.join(" · ");
  }

  function updateReadout(drag, stateLabel) {
    if (!els.xformReadout) { return; }
    els.xformReadout.hidden = false;
    els.xformReadout.textContent =
      t("transform.transactionReadout", { count: drag.previewCount }, "Transaction drag · " + drag.previewCount + " previews") +
      (stateLabel ? " · " + stateLabel : "");
  }

  function finishReadout(drag, summary) {
    if (!els.xformReadout) { return; }
    els.xformReadout.hidden = false;
    els.xformReadout.textContent =
      t("transform.lastReadout", { count: drag.previewCount }, "Last drag · " + drag.previewCount + " previews") +
      (summary ? " · " + summary : "");
  }

  function showScrubHud(drag) {
    var hud = els.xformHud;
    if (!hud) { return; }
    if (els.xformHudTitle) {
      els.xformHudTitle.textContent = fieldLabel(drag.field) + " " + AXIS_LABELS[drag.axis];
    }
    hud.setAttribute("data-axis", String(drag.axis));
    hud.hidden = false;
    updateScrubHud(drag, drag.startValue);
    // Unhide first so the rects are measurable; position resolves in the same
    // task, so the HUD paints once at its final spot.
    var rect = drag.el.getBoundingClientRect();
    var hudRect = hud.getBoundingClientRect();
    var left = Math.round(rect.left + rect.width / 2 - hudRect.width / 2);
    left = Math.max(8, Math.min(left, window.innerWidth - hudRect.width - 8));
    var top = Math.round(rect.top - hudRect.height - 10);
    if (top < 8) { top = Math.round(rect.bottom + 10); }
    hud.style.left = left + "px";
    hud.style.top = top + "px";
  }

  function updateScrubHud(drag, value) {
    if (els.xformHudValue) { els.xformHudValue.textContent = fmtNum(value); }
    if (els.xformHudDelta) {
      var delta = value - drag.startValue;
      els.xformHudDelta.textContent = "Δ " + (delta >= 0 ? "+" : "") + fmtNum(delta);
      els.xformHudDelta.setAttribute("data-sign", delta >= 0 ? "plus" : "minus");
    }
  }

  function hideScrubHud() {
    if (els.xformHud) { els.xformHud.hidden = true; }
  }

  function enterSliderEdit(slider) {
    if (!slider || slider.classList.contains("is-editing")) { return; }
    if (scrub.current) { return; }
    var fieldAndAxis = sliderFieldAndAxis(slider);
    var input = sliderEditEl(slider);
    var label = sliderValueEl(slider);
    if (!input || !label) { return; }
    var initial = activeTransformValues(fieldAndAxis.field)[fieldAndAxis.axis];
    slider.classList.add("is-editing");
    label.hidden = true;
    input.hidden = false;
    input.value = fmtNum(initial);
    input.setAttribute("data-initial", input.value);
    input.setAttribute("data-target", transformTargetId(state.active));
    input.setAttribute("data-rotation-mode", activeRotationMode(state.active));
    input.focus();
    input.select();
  }

  function exitSliderEdit(slider, restoreFocus) {
    if (!slider) { return; }
    var input = sliderEditEl(slider);
    var label = sliderValueEl(slider);
    slider.classList.remove("is-editing");
    if (input) { input.hidden = true; }
    if (label) { label.hidden = false; }
    if (restoreFocus) { slider.focus(); }
  }

  function revertSliderEdit(slider, restoreFocus) {
    var fieldAndAxis = sliderFieldAndAxis(slider);
    exitSliderEdit(slider, restoreFocus);
    setSliderDisplay(
      slider,
      activeTransformValues(fieldAndAxis.field)[fieldAndAxis.axis]
    );
  }

  function commitSliderEdit(slider, restoreFocus) {
    var fieldAndAxis = sliderFieldAndAxis(slider);
    var input = sliderEditEl(slider);
    if (!input || input.getAttribute("data-target") !== transformTargetId(state.active) ||
        (fieldAndAxis.field === "rotation" &&
          input.getAttribute("data-rotation-mode") !== activeRotationMode(state.active))) {
      revertSliderEdit(slider, restoreFocus);
      return;
    }
    var raw = String(input.value).trim();
    var initial = Number(input.getAttribute("data-initial"));
    exitSliderEdit(slider, restoreFocus);
    var num = Number(raw);
    if (raw === "" || !isFinite(num)) {
      setStatus(t("transform.invalidValue", {}, "Invalid value · Restored"), "error");
      setSliderDisplay(
        slider,
        activeTransformValues(fieldAndAxis.field)[fieldAndAxis.axis]
      );
      return;
    }
    if (isFinite(initial) && num === initial) {
      setSliderDisplay(slider, activeTransformValues(fieldAndAxis.field)[fieldAndAxis.axis]);
      return;
    }
    var values = activeTransformValues(fieldAndAxis.field);
    values[fieldAndAxis.axis] = num;
    setSliderDisplay(slider, num);
    commitVector(fieldAndAxis.field, values);
  }

  function adjustSliderFromKeyboard(slider, direction) {
    var fieldAndAxis = sliderFieldAndAxis(slider);
    var values = activeTransformValues(fieldAndAxis.field);
    var displayed = Number(slider.getAttribute("aria-valuenow"));
    var current = isFinite(displayed) ? displayed : values[fieldAndAxis.axis];
    var next = current + direction * SCRUB_SENSITIVITY;
    values[fieldAndAxis.axis] = next;
    setSliderDisplay(slider, next);
    commitVector(fieldAndAxis.field, values);
  }

  function onSliderKeyDown(event) {
    var slider = event.currentTarget;
    // Input key events bubble through the slider after their own handler. They
    // must never start a second edit or transform commit.
    if (event.target !== slider || slider.classList.contains("is-editing")) { return; }
    if (event.key === "Enter") {
      event.preventDefault();
      enterSliderEdit(slider);
    } else if (event.key === "ArrowUp" || event.key === "ArrowRight") {
      event.preventDefault();
      adjustSliderFromKeyboard(slider, 1);
    } else if (event.key === "ArrowDown" || event.key === "ArrowLeft") {
      event.preventDefault();
      adjustSliderFromKeyboard(slider, -1);
    }
  }

  function onSliderDblClick(event) {
    var slider = event.currentTarget;
    var input = sliderEditEl(slider);
    if (slider.classList.contains("is-editing")) {
      if (input) { input.select(); }
      return;
    }
    enterSliderEdit(slider);
  }

  function onSliderEditKeyDown(event) {
    var slider = event.currentTarget && event.currentTarget.closest
      ? event.currentTarget.closest(".xform-slider")
      : null;
    if (!slider) { return; }
    if (event.key === "Enter") {
      event.preventDefault();
      commitSliderEdit(slider, true);
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      revertSliderEdit(slider, true);
    }
  }

  function onSliderEditBlur(event) {
    var slider = event.currentTarget && event.currentTarget.closest
      ? event.currentTarget.closest(".xform-slider")
      : null;
    // exitSliderEdit removes the class before any programmatic blur, so a
    // commit/revert that already ran never double-commits from this handler.
    if (!slider || !slider.classList.contains("is-editing")) { return; }
    commitSliderEdit(slider, false);
  }

  function installTransformSliders() {
    TRANSFORM_FIELDS.forEach(function (field) {
      for (var axis = 0; axis < 3; axis++) {
        var slider = sliderEl(field, axis);
        if (!slider) { continue; }
        slider.addEventListener("pointerdown", onSliderPointerDown);
        slider.addEventListener("dblclick", onSliderDblClick);
        slider.addEventListener("keydown", onSliderKeyDown);
        var input = sliderEditEl(slider);
        if (!input) { continue; }
        input.addEventListener("keydown", onSliderEditKeyDown);
        input.addEventListener("blur", onSliderEditBlur);
      }
    });
  }

  function startStore(webui, key, query, shape, renderSnapshot) {
    return new Promise(function (resolve, reject) {
      if (state.subscriptionError) { reject(state.subscriptionError); return; }
      webui.state.store(key, query, { shape: shape }).subscribe(function (snapshot, meta) {
        renderSnapshot(snapshot, meta);
        if (snapshot.error) {
          state.subscriptionsReady = false;
          state.subscriptionError = snapshot.error;
          setErrorStatus(snapshot.error);
          reject(snapshot.error);
        } else if (!snapshot.loading) {
          resolve();
        }
      });
    });
  }

  function subscribe(webui) {
    // Wait for real initial data; a store listener's return value only removes
    // that listener. It does not wait for admission or the first snapshot.
    return startStore(webui, "blender.context", {}, "item", function (snapshot) {
      state.context = snapshot.item;
      render();
      if (!snapshot.loading && !snapshot.error) { flashCard("scene"); }
    }).then(function () {
      return startStore(webui, "blender.objects", {
        fields: ["id", "name", "type", "selected", "visible", "active"],
        limit: 100
      }, "list", function (snapshot, meta) {
        state.objectsSource = snapshotSource("blender.objects", snapshot, meta);
        state.objects = snapshot.items;
        state.objectsTruncated = snapshot.truncated;
        renderObjects(state.objects);
        render();
        if (!snapshot.loading && !snapshot.error) { flashCard("objects"); }
      });
    }).then(function () {
      // Selection is independent of the visible object page. Both lists are
      // bounded; their truncation flags keep counts from claiming exact totals.
      return startStore(webui, "blender.selection", {
        fields: ["id"]
      }, "list", function (snapshot) {
        state.selection = snapshot.items;
        state.selectionTruncated = snapshot.truncated;
        render();
      });
    }).then(function () {
      return startStore(webui, "blender.activeObject", {
        fields: ["id", "name", "type", "location", "rotation", "rotationMode", "rotationEffective", "scale", "visible", "selected"]
      }, "item", function (snapshot, meta) {
        var source = snapshotSource("blender.activeObject", snapshot, meta);
        var pending = state.pendingDelete;
        if (pending && (!source || source.subscriptionId !== pending.source.subscriptionId ||
            source.canonicalKey !== pending.source.canonicalKey || source.snapshotRevision !== pending.source.snapshotRevision)) {
          hideDeleteConfirmation();
        }
        state.activeSource = source;
        state.active = snapshot.item;
        render();
        if (!snapshot.loading && !snapshot.error) { flashCard("active"); }
      });
    });
  }

  function installLifecycle(webui) {
    if (!webui.lifecycle || typeof webui.lifecycle.on !== "function") { return; }
    webui.lifecycle.on("reconnected", function (payload) {
      state.connected = true;
      if (state.subscriptionsReady) { setStatus(t("status.connected", {}, "Connected"), "live"); }
      renderConnection(payload);
      pushTimeline(t("timeline.reconnected", {}, "Reconnected"), payload ? payload.connectionEpoch : null);
      flashCard("connection");
    });
    webui.lifecycle.on("disconnected", function (payload) {
      state.connected = false;
      state.activeSource = null;
      hideDeleteConfirmation();
      setStatus(t("status.reconnecting", {}, "Reconnecting"), "busy");
      pushTimeline(t("timeline.disconnected", {}, "Disconnected"), payload ? payload.connectionEpoch : null);
      flashCard("connection");
    });
    webui.lifecycle.on("stale", function (payload) {
      state.connected = false;
      state.activeSource = null;
      hideDeleteConfirmation();
      setStatus(t("status.stale", {}, "Out of date"), "error");
      pushTimeline(t("timeline.stale", {}, "Connection expired"), payload ? payload.connectionEpoch : null);
      flashCard("connection");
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
      state.webui = webui;
      installLifecycle(webui);
      return webui.ready();
    }).then(function (info) {
      state.connected = true;
      return startStore(state.webui, "plugin.i18n", {}, "item", applyI18n).then(function () {
        renderConnection(info);
        return subscribe(state.webui);
      }).then(function () {
        if (state.subscriptionError) { throw state.subscriptionError; }
        state.subscriptionsReady = true;
        setStatus(t("status.connected", {}, "Connected"), "live");
        pushTimeline(t("timeline.connected", {}, "Connected"), info ? info.connectionEpoch : null);
        flashCard("connection");
      });
    }).catch(function (error) {
      state.subscriptionsReady = false;
      state.subscriptionError = error;
      setErrorStatus(error);
    });
  }

  if (els.deleteBtn) { els.deleteBtn.addEventListener("click", requestDeleteActiveObject); }
  if (els.deleteCancelBtn) { els.deleteCancelBtn.addEventListener("click", function () {
    hideDeleteConfirmation();
    setGuard(t("guard.cancelled", {}, "Deletion cancelled."), "idle");
  }); }
  if (els.deleteConfirmBtn) { els.deleteConfirmBtn.addEventListener("click", deleteActiveObject); }
  if (els.guardBtn) { els.guardBtn.addEventListener("click", guardTest); }
  installTransformSliders();

  render();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
  } else {
    start();
  }
}());
