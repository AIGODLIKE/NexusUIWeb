(() => {
  "use strict";

  const defaults = Object.freeze({
    seed: 301028692, extent_idx: 2, waterline: 36, min_height: 34, max_height: 78, relief: 0.72,
    roughness: 0.48, broadness: 0.64, step_bias: 0.14,
    plant_density: 0.19, tree_spacing: 4, tree_broad: 49, tree_spire: 25,
    tree_red: 11, tree_violet: 4, tree_gold: 7, tree_teal: 4,
    show_water: true, show_plants: true,
  });
  const extents = [64, 96, 128, 192, 256];
  const controlNames = Object.keys(defaults);
  const controls = Object.fromEntries(controlNames.map((name) => [name, document.getElementById(name)]));
  const status = document.getElementById("status");
  const canvas = document.getElementById("terrain-preview");
  const context = canvas.getContext("2d");
  let webuiRef = null;
  let i18nMessages = Object.create(null);
  let generationUpdates = 0;
  let currentStatus = { key: "status.ready", values: {}, error: false };

  function t(key, values = {}, fallback = key) {
    let result = String(i18nMessages[key] ?? fallback);
    Object.entries(values).forEach(([name, value]) => {
      result = result.replaceAll(`{${name}}`, String(value));
    });
    return result;
  }

  function applyI18n(snapshot) {
    const item = snapshot?.item || {};
    i18nMessages = item.messages || Object.create(null);
    document.documentElement.lang = item.locale || "en";
    document.title = t("page.title", {}, "Nexus UI Web · Voxel World");
    document.querySelectorAll("[data-i18n]").forEach((element) => {
      element.textContent = t(element.dataset.i18n, {}, element.textContent);
    });
    document.querySelectorAll("[data-i18n-title]").forEach((element) => {
      element.title = t(element.dataset.i18nTitle, {}, element.title);
    });
    document.querySelectorAll("[data-i18n-aria-label]").forEach((element) => {
      element.setAttribute("aria-label", t(element.dataset.i18nAriaLabel, {}, element.getAttribute("aria-label")));
    });
    setStatusKey(currentStatus.key, currentStatus.values, currentStatus.error);
    drawPreview();
  }

  function normalized(value, min, max) { return (Number(value) - min) / (max - min); }

  function updateRange(control) {
    const value = Number(control.value);
    const amount = Math.min(100, Math.max(0, normalized(value, Number(control.min), Number(control.max)) * 100));
    control.style.setProperty("--fill", `${amount}%`);
    const output = document.getElementById(`${control.name}-value`);
    if (output) output.value = control.step === "1" ? String(value) : value.toFixed(2);
  }

  function parameters() {
    return {
      seed: Math.trunc(Number(controls.seed.value) || defaults.seed),
      extent_idx: Math.trunc(Number(controls.extent_idx.value)),
      waterline: Math.trunc(Number(controls.waterline.value)),
      min_height: Math.trunc(Number(controls.min_height.value)),
      max_height: Math.trunc(Number(controls.max_height.value)),
      relief: Number(controls.relief.value),
      roughness: Number(controls.roughness.value),
      broadness: Number(controls.broadness.value),
      step_bias: Number(controls.step_bias.value),
      plant_density: Number(controls.plant_density.value),
      tree_spacing: Math.trunc(Number(controls.tree_spacing.value)),
      tree_broad: Math.trunc(Number(controls.tree_broad.value)),
      tree_spire: Math.trunc(Number(controls.tree_spire.value)),
      tree_red: Math.trunc(Number(controls.tree_red.value)),
      tree_violet: Math.trunc(Number(controls.tree_violet.value)),
      tree_gold: Math.trunc(Number(controls.tree_gold.value)),
      tree_teal: Math.trunc(Number(controls.tree_teal.value)),
      show_water: controls.show_water.getAttribute("aria-checked") === "true",
      show_plants: controls.show_plants.getAttribute("aria-checked") === "true",
    };
  }

  // A compact local field used only to explain the chosen controls visually.
  function fieldAt(x, seed, params) {
    const a = Math.sin((x * (0.036 + params.broadness * 0.052)) + seed * 0.000071);
    const b = Math.cos((x * (0.087 + params.roughness * 0.091)) - seed * 0.00019);
    const c = Math.sin((x * 0.193) + seed * 0.000031) * params.roughness;
    const height = 0.46 + (a * 0.48 + b * 0.28 + c * 0.18) * params.relief;
    const patch = Math.max(0, Math.sin(x * 0.071 + seed * 0.00013) - 0.60) / 0.40;
    const shelf = Math.round(height * 10) / 10;
    const shaped = height + (shelf - height) * patch * params.step_bias;
    return Math.min(.91, Math.max(.08, shaped));
  }

  function drawPreview() {
    const params = parameters();
    const scale = window.devicePixelRatio || 1;
    const width = canvas.clientWidth || 360;
    const height = canvas.clientHeight || 88;
    canvas.width = Math.round(width * scale); canvas.height = Math.round(height * scale);
    context.setTransform(scale, 0, 0, scale, 0, 0);
    context.clearRect(0, 0, width, height);
    const waterY = height * (1 - ((params.waterline - 6) / 42) * .62 - .15);
    const points = Array.from({ length: Math.max(40, Math.round(width / 3)) }, (_, index) => {
      const x = index * width / (Math.max(40, Math.round(width / 3)) - 1);
      return [x, height - (fieldAt(index, params.seed, params) * height * .88 + height * .03)];
    });
    const fill = context.createLinearGradient(0, 0, 0, height);
    fill.addColorStop(0, "rgba(230, 169, 77, .46)"); fill.addColorStop(1, "rgba(139, 89, 35, .08)");
    context.beginPath(); context.moveTo(0, height); points.forEach(([x, y]) => context.lineTo(x, y)); context.lineTo(width, height); context.closePath(); context.fillStyle = fill; context.fill();
    if (params.show_water) { context.setLineDash([4, 4]); context.lineWidth = 1; context.strokeStyle = "rgba(126, 189, 194, .82)"; context.beginPath(); context.moveTo(0, waterY); context.lineTo(width, waterY); context.stroke(); context.setLineDash([]); }
    context.lineWidth = 1.5; context.strokeStyle = "#f0b45b"; context.beginPath(); points.forEach(([x, y], index) => index ? context.lineTo(x, y) : context.moveTo(x, y)); context.stroke();
    const size = extents[params.extent_idx];
    document.getElementById("extent-readout").textContent = t("preview.extent", { size }, `${size} × ${size} cells`);
  }

  function setStatus(message, isError = false) { status.textContent = message; status.style.color = isError ? "#e7a09b" : "#a7a096"; }

  function setStatusKey(key, values = {}, isError = false) {
    currentStatus = { key, values, error: isError };
    setStatus(t(key, values), isError);
  }

  function setRoamVisibility(phase) {
    const hidden = phase === "entering" || phase === "active" || phase === "exiting";
    document.querySelector(".terrain-card").classList.toggle("roam-hidden", hidden);
  }

  function applyDefaults() {
    Object.entries(defaults).forEach(([name, value]) => {
      if (controls[name].getAttribute("role") === "switch") controls[name].setAttribute("aria-checked", String(value));
      else controls[name].value = String(value);
    });
    document.querySelectorAll('input[type="range"]').forEach(updateRange); drawPreview(); setStatusKey("status.defaults");
  }

  function reconcileHeightRange(changedName) {
    const minimum = Number(controls.min_height.value);
    const maximum = Number(controls.max_height.value);
    if (maximum >= minimum + 8) return;
    if (changedName === "min_height") controls.max_height.value = String(Math.min(160, minimum + 8));
    else controls.min_height.value = String(Math.max(0, maximum - 8));
    updateRange(controls.min_height); updateRange(controls.max_height);
  }

  function randomizeParameters() {
    const words = new Uint32Array(18); crypto.getRandomValues(words);
    let wordIndex = 0;
    const unit = () => words[wordIndex++] / 4294967296;
    const integer = (low, high) => low + Math.floor(unit() * (high - low + 1));
    const decimal = (low, high, places = 2) => (low + unit() * (high - low)).toFixed(places);
    const waterline = integer(30, 40);
    const values = {
      seed: 1 + words[wordIndex++] % 2147483646,
      waterline,
      min_height: waterline - integer(3, 9),
      max_height: waterline + integer(30, 48),
      relief: decimal(0.48, 0.88),
      roughness: decimal(0.24, 0.72),
      broadness: decimal(0.38, 0.88),
      step_bias: decimal(0.04, 0.30),
      plant_density: decimal(0.10, 0.34),
      tree_spacing: integer(3, 7),
      tree_broad: integer(30, 70),
      tree_spire: integer(16, 48),
      tree_red: integer(2, 20),
      tree_violet: integer(0, 12),
      tree_gold: integer(1, 16),
      tree_teal: integer(0, 12),
    };
    Object.entries(values).forEach(([name, value]) => { controls[name].value = String(value); });
    document.querySelectorAll('input[type="range"]').forEach(updateRange);
    drawPreview(); setStatusKey("status.randomized");
  }

  async function bridgeCall(action, payload, timeoutMs) {
    const bridge = webuiRef;
    if (!bridge || !bridge.action || typeof bridge.action.call !== "function") return null;
    return bridge.action.call(action, payload, { timeoutMs });
  }

  function confirmReplacement() {
    const dialog = document.getElementById("replace-dialog");
    dialog.returnValue = "cancel";
    return new Promise((resolve) => {
      dialog.addEventListener("close", () => resolve(dialog.returnValue === "replace"), { once: true });
      dialog.showModal();
    });
  }

  async function generate() {
    const button = document.getElementById("generate"); button.disabled = true; setStatusKey("status.submitting");
    try {
      const settings = parameters();
      let updatesBeforeRequest = generationUpdates;
      let result = await bridgeCall("plugin.voxel_world.generate", settings, 30000);
      if (result?.status === "confirmation_required") {
        if (!await confirmReplacement()) {
          setStatusKey("status.kept");
          return;
        }
        updatesBeforeRequest = generationUpdates;
        result = await bridgeCall("plugin.voxel_world.generate", { ...settings, replaceTarget: result.target }, 30000);
      }
      if (!result) setStatusKey("status.previewOnly");
      else if (result.status === "target_changed" || result.status === "confirmation_required") setStatusKey("status.targetChanged");
      else if (result.status === "busy" || result.status === "scheduled") {
        if (generationUpdates === updatesBeforeRequest) setStatusKey("status.started");
      }
      else setStatusKey("status.scheduleFailed", {}, true);
    } catch (error) { setStatusKey("status.startFailed", {}, true); }
    finally { button.disabled = false; }
  }

  async function enterRoam() {
    const button = document.getElementById("roam"); button.disabled = true; setStatusKey("status.roamPreparing");
    try {
      const result = await bridgeCall("plugin.voxel_world.roam_enter", {}, 10000);
      if (!result) setStatusKey("status.roamOffline");
      else if (result.phase === "entering" || result.phase === "active") {
        setRoamVisibility(result.phase);
        setStatusKey("status.roamEntering");
      }
      else if (result.status === "invalid_transform") setStatusKey("status.roamInvalidTransform", {}, true);
      else setStatusKey("status.generateFirst", {}, true);
    } catch (error) { setStatusKey("status.roamStartFailed", {}, true); }
    finally { button.disabled = false; }
  }

  controlNames.forEach((name) => {
    const control = controls[name];
    if (control.getAttribute("role") === "switch") {
      control.addEventListener("click", () => {
        control.setAttribute("aria-checked", String(control.getAttribute("aria-checked") !== "true"));
        drawPreview();
      });
      return;
    }
    control.addEventListener("input", () => { if (control.type === "range") updateRange(control); if (name === "min_height" || name === "max_height") reconcileHeightRange(name); drawPreview(); });
  });
  document.getElementById("randomize").addEventListener("click", randomizeParameters);
  document.getElementById("reset").addEventListener("click", applyDefaults);
  document.getElementById("generate").addEventListener("click", generate);
  document.getElementById("roam").addEventListener("click", enterRoam);
  window.addEventListener("resize", drawPreview);

  async function connectBridge() {
    const startedAt = Date.now();
    while (Date.now() - startedAt < 5000) {
      const acquire = window.acquireNexusWebUI;
      const bridge = typeof acquire === "function" ? acquire() : null;
      if (bridge) {
        try {
          await bridge.ready();
          await bridge.state.subscribe("plugin.i18n", {}, applyI18n);
          if (bridge.event && typeof bridge.event.on === "function") {
            await bridge.event.on("plugin.voxel_world.generation", ({ status }) => {
              const messages = {
                finished: "status.finished", cancelled: "status.cancelled",
                target_changed: "status.targetChanged", cancelled_for_save: "status.cancelledForSave",
                failed: "status.buildFailed", cleanup_failed: "status.cleanupFailed",
              };
              if (messages[status]) {
                generationUpdates += 1;
                setStatusKey(messages[status], {}, status === "failed" || status === "cleanup_failed");
              }
            });
            await bridge.event.on("plugin.voxel_world.roam.state", (event) => {
              const phase = event && typeof event.phase === "string" ? event.phase : "idle";
              setRoamVisibility(phase);
              if (phase === "active") setStatusKey("status.roamActive");
              else if (phase === "entering") setStatusKey("status.roamPreparing");
              else if (event && event.reason === "invalid_transform") setStatusKey("status.roamInvalidTransform", {}, true);
              else setStatusKey("status.roamEnded");
            });
          }
          webuiRef = bridge;
          setStatusKey("status.connected");
          return;
        } catch (error) {
          webuiRef = null;
        }
      }
      await new Promise((resolve) => window.setTimeout(resolve, 16));
    }
    setStatusKey("status.connectionFailed", {}, true);
  }
  applyDefaults();
  void connectBridge();
})();
