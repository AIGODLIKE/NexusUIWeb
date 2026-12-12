/*
 * Nexus file input takeover.
 *
 * Makes the browser-standard `<input type="file">` import work inside the
 * helper's windowless (OSR) browser. There, CEF cannot populate `input.files`
 * after its own native file dialog (the dialog opens and returns a path, but
 * the renderer never reads the file into the control). Instead of relying on
 * that, this module intercepts file-input activation, routes it through the
 * reliable cross-platform `resource.pickFiles` operation (a Blender file
 * browser), reads the chosen bytes, and injects real `File` objects back into
 * the input before firing `input` and `change`. Page code that uses the standard pattern --
 * including third-party libraries that create a detached `<input type="file">`
 * and call `.click()` on it -- then works unmodified.
 *
 * Two activation paths are covered:
 * - Programmatic `input.click()` (incl. detached inputs a document-level
 *   listener could never see) via a guarded `HTMLInputElement.prototype.click`
 *   patch. The patch only diverts `type === "file"` inputs; everything else
 *   calls through to the native method.
 * - A user physically clicking an in-document file input, via one capture-
 *   phase `click` listener that `preventDefault()`s the native dialog while
 *   still letting the click keep propagating to the page's own handlers.
 * The two never double-fire: a diverted `.click()` returns without dispatching
 * a click event, so the capture listener does not also see it.
 *
 * Requirements and boundaries:
 * - Zero-declaration: `pickFiles` works without any `resource_io` declaration;
 *   a declared `resource_io.imports` only customizes the accept list / limits.
 * - Copy into the page resource root and load with a same-origin relative
 *   `<script>` tag. This never attaches to
 *   `webui.resource` (that stays nexus-resource-kit.js's job) and never
 *   subscribes to external files. It uses the resource bridge to pick and
 *   read files, then releases its own import items when receipts are available.
 * - No blob: URLs or network use; injected File bytes come straight from the
 *   resource bridge, so this stays within the page CSP.
 */
(function (root) {
  'use strict';

  if (!root || typeof root !== 'object') { return; }
  var doc = root.document;
  var InputProto = root.HTMLInputElement && root.HTMLInputElement.prototype;
  if (!doc || !InputProto || typeof InputProto.click !== 'function') { return; }
  if (root.__nexusFileInputTakeoverInstalled) { return; }
  root.__nexusFileInputTakeoverInstalled = true;

  var VERSION = '0.1.1';
  var READ_CONCURRENCY = 4;
  var RECEIPT_ITEM_LIMIT = 256;
  var nextPick = 0;
  var latestSelection = new WeakMap();
  var enabled = true;

  function nowUnixMs() {
    return (root.Date && root.Date.now) ? root.Date.now() : new Date().getTime();
  }

  // Mirror nexus-resource-io.js's diagnostics ring so takeover failures land in
  // the same __nexusHostMessageDiagnostics store the rest of the SDK uses.
  function recordDiagnostic(kind, error) {
    var store = root.__nexusHostMessageDiagnostics;
    if (!store || typeof store !== 'object') {
      store = { decodeErrors: 0, handlerErrors: 0, queueDrops: 0, droppedMessages: 0, messages: [] };
      root.__nexusHostMessageDiagnostics = store;
    }
    if (!Array.isArray(store.messages)) { store.messages = []; }
    store.messages.push({
      source: 'receiver',
      direction: 'page_file_input_takeover',
      kind: kind,
      atUnixMs: nowUnixMs(),
      errorCode: (error && error.code) ? String(error.code) : 'unknown'
    });
    if (store.messages.length > 64) { store.messages.splice(0, store.messages.length - 64); }
  }

  function resourceBridge() {
    var acquire = root.acquireNexusWebUI;
    if (typeof acquire !== 'function') { return null; }
    var webui;
    try { webui = acquire(); } catch (error) { return null; }
    if (!webui || !webui.resource) { return null; }
    var ops = webui.resource;
    if (typeof ops.pickFiles !== 'function' || typeof ops.arrayBuffer !== 'function') { return null; }
    return ops;
  }

  var DEFAULT_IMAGE_EXTENSIONS = ['.png', '.jpg', '.jpeg', '.gif', '.webp'];

  // Narrows the native file dialog filter only -- see the module docstring:
  // this is a display hint, never a security boundary (the window's declared
  // resource_io.imports.accept is what the host actually enforces).
  function globFromAccept(accept, fallback) {
    if (!accept) { return fallback ? globFromAccept(fallback) : '*'; }
    var list = (Array.isArray(accept) ? accept : String(accept).split(/[,;]+/))
      .map(function (token) { return String(token || '').trim().toLowerCase(); }).filter(Boolean);
    if (!list.length) { return fallback ? globFromAccept(fallback) : '*'; }
    var parts = [];
    list.forEach(function (trimmed) {
      if (trimmed === '*' || trimmed === '*/*') { parts.push('*'); return; }
      if (trimmed === 'image/jpeg') { parts.push('*.jpg', '*.jpeg'); return; }
      if (trimmed === 'text/plain') { parts.push('*.txt', '*.text'); return; }
      if (trimmed === 'image/*') {
        DEFAULT_IMAGE_EXTENSIONS.forEach(function (ext) { parts.push('*' + ext); });
        return;
      }
      if (trimmed.charAt(0) === '.') { parts.push('*' + trimmed); return; }
      var slash = trimmed.indexOf('/');
      if (slash > 0) {
        var suffix = trimmed.slice(slash + 1).replace('+xml', '');
        if (suffix && suffix !== '*') { parts.push('*.' + suffix); }
        return;
      }
      parts.push('*.' + trimmed.replace(/^\*?\.?/, ''));
    });
    return parts.join(';') || '*';
  }

  function unwrapOperation(envelope) {
    if (envelope && typeof envelope === 'object' && Object.prototype.hasOwnProperty.call(envelope, 'result')) {
      return envelope.result === undefined ? null : envelope.result;
    }
    return envelope;
  }

  function toBytes(buffer) {
    if (buffer instanceof root.ArrayBuffer) { return new root.Uint8Array(buffer); }
    if (buffer && root.ArrayBuffer && root.ArrayBuffer.isView(buffer)) {
      return new root.Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength);
    }
    return new root.Uint8Array(0);
  }

  function throttledMap(items, limit, worker) {
    var results = new Array(items.length);
    var index = 0;
    function next() {
      if (index >= items.length) { return root.Promise.resolve(); }
      var current = index;
      index += 1;
      return root.Promise.resolve().then(function () { return worker(items[current]); }).then(function (value) {
        results[current] = value;
        return next();
      });
    }
    var lanes = [];
    var laneCount = Math.max(1, Math.min(limit, items.length || 1));
    for (var i = 0; i < laneCount; i += 1) { lanes.push(next()); }
    return root.Promise.all(lanes).then(function () { return results; });
  }

  async function readFile(resourceOps, item) {
    if (!item || !item.resourceRef || typeof root.File !== 'function') { return null; }
    try {
      var bytes = toBytes(await resourceOps.arrayBuffer(item.resourceRef));
      if (!bytes.length) { recordDiagnostic('file_input_empty_read', null); return null; }
      return new root.File([bytes], item.name || 'file', { type: item.mime || 'application/octet-stream' });
    } catch (error) { recordDiagnostic('file_input_read_failed', error); return null; }
  }

  // Each pick owns its receipt queue. Only completed or skipped items enter it.
  // Keep one report in flight; a slow or failed report never holds up the input.
  function createItemReporter(resourceOps, importId) {
    if (!importId || typeof resourceOps.reportImport !== 'function') { return function () {}; }
    var released = [];
    var failed = [];
    var scheduled = false;
    async function flush() {
      while (released.length || failed.length) {
        var ok = released.length > 0;
        var ids = (ok ? released : failed).splice(0, RECEIPT_ITEM_LIMIT);
        try {
          await resourceOps.reportImport([{
            importId: importId, traceId: importId, itemIds: ids,
            receipt: ok ? 'released' : 'failed', ok: ok, error: ok ? null : 'file_input_read_failed'
          }]);
        } catch (error) { recordDiagnostic('file_input_receipt_failed', error); }
      }
      scheduled = false;
    }
    return function (item, ok) {
      if (!item || !item.itemId) { return; }
      (ok ? released : failed).push(item.itemId);
      if (!scheduled) { scheduled = true; root.Promise.resolve().then(flush); }
    };
  }

  // input.files is set via a DataTransfer's FileList -- the documented, spec-
  // supported way that works in Chromium/CEF. If even that assignment is
  // rejected we report and bail (the caller fires 'cancel') rather than force a
  // shadowing own-property, which would desync from a later input.value = ''.
  function assignFiles(input, files) {
    if (typeof root.DataTransfer !== 'function') { return false; }
    var transfer;
    try { transfer = new root.DataTransfer(); } catch (error) { return false; }
    files.forEach(function (file) {
      try { transfer.items.add(file); } catch (error) { /* one bad file must not abort the batch */ }
    });
    try {
      if (!transfer.files.length) { return false; }
      input.files = transfer.files;
      return true;
    } catch (error) {
      recordDiagnostic('file_input_assign_failed', error);
      return false;
    }
  }

  // All file selection events bubble. Only 'input' crosses a shadow boundary.
  function fireEvent(input, name) {
    var event;
    if (typeof root.Event === 'function') {
      event = new root.Event(name, { bubbles: true, composed: name === 'input' });
    } else if (doc.createEvent) {
      event = doc.createEvent('Event');
      event.initEvent(name, true, false);
    } else {
      return;
    }
    input.dispatchEvent(event);
  }

  function fireCancel(input) { fireEvent(input, 'cancel'); }

  async function takeover(input) {
    var resourceOps = resourceBridge();
    if (!resourceOps) {
      // No bridge (the resource wire is absent, e.g. outside a Nexus Web
      // window). The native picker was already suppressed by the caller, so
      // there is nothing to fall back to; record why the click produced no
      // dialog and stop.
      recordDiagnostic('file_input_bridge_unavailable', null);
      return;
    }
    var accept = input.getAttribute('accept');
    var multiple = !!input.multiple;
    var pick = ++nextPick;
    var result;
    try {
      result = unwrapOperation(await resourceOps.pickFiles({ filterGlob: globFromAccept(accept), initialPath: null }));
    } catch (error) { recordDiagnostic('file_input_pick_failed', error); }
    var files = result && !result.cancelled && Array.isArray(result.files) ? result.files : [];
    var superseded = latestSelection.get(input) > pick;
    if (!files.length) {
      if (!superseded) { fireCancel(input); }
      return;
    }
    var report = createItemReporter(resourceOps, result.importId);
    if (superseded) {
      files.forEach(function (item) { report(item, true); });
      return;
    }
    latestSelection.set(input, pick);
    var selected = multiple ? files : files.slice(0, 1);
    files.slice(selected.length).forEach(function (item) { report(item, true); });
    var nativeFiles = await throttledMap(selected, READ_CONCURRENCY, async function (item) {
      if (latestSelection.get(input) !== pick) { report(item, true); return null; }
      var file = await readFile(resourceOps, item);
      report(item, !!file);
      return file;
    });
    // A newer selection may have completed on this input while its old bytes were in flight.
    if (latestSelection.get(input) !== pick) { return; }
    nativeFiles = nativeFiles.filter(Boolean);
    if (!nativeFiles.length || !assignFiles(input, nativeFiles)) { fireCancel(input); return; }
    fireEvent(input, 'input');
    fireEvent(input, 'change');
  }

  function activate(input) {
    takeover(input).catch(function (error) { recordDiagnostic('file_input_takeover_failed', error); });
  }

  var nativeClick = InputProto.click;
  InputProto.click = function () {
    if (enabled && this && this.type === 'file') {
      if (!this.matches(':disabled')) { activate(this); }
      return;
    }
    return nativeClick.apply(this, arguments);
  };

  doc.addEventListener('click', function (event) {
    var target = event && event.target;
    if (!enabled || !target || target.tagName !== 'INPUT' || target.type !== 'file' || target.matches(':disabled')) { return; }
    // preventDefault alone suppresses the native picker; the click event keeps
    // propagating so the page's own click handlers (React root delegation,
    // menu-dismiss listeners, ...) still run. We replace only the file-open
    // default action, not the whole click.
    event.preventDefault();
    activate(target);
  }, true);

  root.NexusFileInputTakeover = {
    version: VERSION,
    enable: function () { enabled = true; },
    disable: function () { enabled = false; }
  };
  root.NEXUS_FILE_INPUT_TAKEOVER_VERSION = VERSION;
}(typeof globalThis !== 'undefined' ? globalThis : (typeof self !== 'undefined' ? self : this)));
