/*
 * Nexus Resource DOM.
 *
 * Optional zero-code + adapter layer for nexus-resource-io.js. Copy this file
 * into the page resource root and load it with a same-origin relative <script>
 * tag BEFORE nexus-resource-kit.js (same loading rule as nexus-resource-io.js
 * -- see that file's header). It never
 * touches window.acquireNexusWebUI() itself: nexus-resource-kit.js remains
 * the single auto-attach entry point and, once it builds a resourceIO
 * instance, calls NexusResourceDOM.installInto(resourceIO, ctx) to extend it
 * with registerAdapter/enableDOM and wire up the zero-code data-nexus-*
 * convention. If this file is not loaded, resourceIO.registerAdapter and
 * .enableDOM stay as "unsupported_feature" stubs -- nexus-resource-io.js
 * remains fully usable on its own for programmatic (non-DOM) callers.
 *
 * Two independent mechanisms live here:
 * - Adapter dispatch (import direction): drop/paste/pick results are
 *   hit-tested by nexus-resource-io.js against [data-nexus-import]; when a
 *   target element is found, this module runs it through the registered
 *   adapters (highest priority first) to actually place the content. Two
 *   adapters are always built in: a <canvas> pixel adapter and a generic DOM
 *   adapter driven by the data-nexus-import-* attributes.
 * - Click delegation (pick/save direction): one delegated `click` listener
 *   (installed once per page -- see installClickDelegationOnce) reads
 *   data-nexus-pick / data-nexus-save trigger elements and calls the
 *   matching resourceIO method.
 *
 * Only explicit data-nexus-* markup is ever touched; ordinary page
 * structure is left alone. Imported SVGs are always inserted as <img
 * src="data:image/svg+xml;base64,...">, never via innerHTML, so an SVG
 * cannot execute embedded script the way HTML injection would.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory(root);
  } else {
    root.NexusResourceDOM = factory(root);
  }
}(typeof globalThis !== 'undefined' ? globalThis : (typeof self !== 'undefined' ? self : this), function (root) {
  'use strict';

  var VERSION = '0.1.1';
  var SVG_READ_CONCURRENCY = 3;

  function recordDomDiagnostic(kind, error) {
    if (!root || typeof root !== 'object') { return; }
    var store = root.__nexusHostMessageDiagnostics;
    if (!store || typeof store !== 'object') {
      store = { decodeErrors: 0, handlerErrors: 0, queueDrops: 0, droppedMessages: 0, messages: [] };
      root.__nexusHostMessageDiagnostics = store;
    }
    if (!Array.isArray(store.messages)) { store.messages = []; }
    store.messages.push({
      source: 'receiver',
      direction: 'page_resource_io',
      kind: kind,
      atUnixMs: Date.now ? Date.now() : new Date().getTime(),
      errorCode: (error && error.code) || 'unknown'
    });
    if (store.messages.length > 64) { store.messages.splice(0, store.messages.length - 64); }
  }

  function readAttr(el, name) { return el.getAttribute(name); }

  function localPointOn(element, point) {
    var rect = element.getBoundingClientRect();
    var scaleX = (element.width && rect.width) ? element.width / rect.width : 1;
    var scaleY = (element.height && rect.height) ? element.height / rect.height : 1;
    return { x: (point.x - rect.left) * scaleX, y: (point.y - rect.top) * scaleY };
  }

  function buildAdapterContext(element, event, webui) {
    return {
      element: element,
      importEvent: event,
      point: event.point,
      placement: event.placement,
      webui: webui,
      localPoint: function (target) { return localPointOn(target || element, event.placement.fallbackPoint); }
    };
  }

  // ---- built-in canvas adapter (import direction only) ----
  function canvasAdapterImport(ctx) {
    var canvas = ctx.element;
    var context2d = canvas.getContext && canvas.getContext('2d');
    if (!context2d || !ctx.importEvent.images.length) { return null; }
    var local = ctx.localPoint(canvas);
    ctx.importEvent.images.forEach(function (entry) {
      var image = entry.image;
      var w = image.naturalWidth || image.width || 0;
      var h = image.naturalHeight || image.height || 0;
      context2d.drawImage(image, local.x - w / 2, local.y - h / 2);
    });
    return null;
  }

  // ---- built-in DOM-default adapter (import direction only) ----
  function formatBytes(value) {
    var n = Number(value) || 0;
    if (n < 1024) { return n + ' B'; }
    if (n < 1048576) { return (n / 1024).toFixed(1) + ' KB'; }
    return (n / 1048576).toFixed(1) + ' MB';
  }

  function applyImportMode(target, applyMode, nodes) {
    if (applyMode === 'replace') {
      while (target.firstChild) { target.removeChild(target.firstChild); }
    }
    nodes.forEach(function (node) { target.appendChild(node); });
  }

  function svgDataUrl(buffer) {
    var bytes = new Uint8Array(buffer);
    var binary = '';
    for (var i = 0; i < bytes.length; i += 1) { binary += String.fromCharCode(bytes[i]); }
    var encode = (root && root.btoa) || (typeof btoa === 'function' ? btoa : null);
    return encode ? 'data:image/svg+xml;base64,' + encode(binary) : '';
  }

  function svgBinaryImages(entries, ioCtx) {
    var webui = ioCtx.webui;
    if (!entries.length || !webui.resource || typeof webui.resource.arrayBuffer !== 'function' || !root.Image) {
      return Promise.resolve([]);
    }
    return ioCtx.throttledMap(entries, SVG_READ_CONCURRENCY, function (entry) {
      return webui.resource.arrayBuffer(entry.ref).then(function (buffer) {
        var url = svgDataUrl(buffer);
        if (!url) { return null; }
        var image = new root.Image();
        image.src = url;
        return image;
      }, function () { return null; });
    }).then(function (images) { return images.filter(function (image) { return image; }); });
  }

  function renderImages(target, applyMode, limit, fit, event, ioCtx) {
    var svgEntries = event.binaries.filter(function (entry) { return entry.item && entry.item.mime === 'image/svg+xml'; });
    return svgBinaryImages(svgEntries, ioCtx).then(function (svgImages) {
      var all = event.images.map(function (entry) { return entry.image; }).concat(svgImages);
      var picked = all.slice(0, limit);
      picked.forEach(function (image) {
        if (fit) { image.style.objectFit = fit; }
        if (!image.style.maxWidth) { image.style.maxWidth = '100%'; }
      });
      applyImportMode(target, applyMode, picked);
    });
  }

  function renderTexts(target, applyMode, limit, event) {
    var doc = root.document;
    var nodes = event.texts.slice(0, limit).map(function (entry) {
      var pre = doc.createElement('pre');
      pre.className = 'nexus-import-text';
      pre.textContent = entry.text;
      return pre;
    });
    applyImportMode(target, applyMode, nodes);
    return null;
  }

  function renderFiles(target, applyMode, limit, event) {
    var doc = root.document;
    var nodes = event.files.slice(0, limit).map(function (item) {
      var row = doc.createElement('div');
      row.className = 'nexus-import-file';
      var name = doc.createElement('span');
      name.className = 'nexus-import-file-name';
      name.textContent = item.name || '';
      var size = doc.createElement('span');
      size.className = 'nexus-import-file-size';
      size.textContent = formatBytes(item.byteLength);
      row.appendChild(name);
      row.appendChild(size);
      return row;
    });
    applyImportMode(target, applyMode, nodes);
    return null;
  }

  // override lets pick/save click triggers reuse this renderer against an
  // explicit data-nexus-target without first stamping data-nexus-import-*
  // attributes onto a target the page author may not have marked at all.
  function domDefaultImport(ctx, ioCtx, override) {
    override = override || {};
    var el = ctx.element;
    var mode = override.mode || el.getAttribute('data-nexus-import') || 'files';
    var applyMode = override.applyMode || el.getAttribute('data-nexus-import-mode') || 'append';
    if (mode === 'event' || applyMode === 'event') { return null; }
    var maxRaw = override.max || el.getAttribute('data-nexus-import-max');
    var max = parseInt(maxRaw || '', 10);
    var limit = isFinite(max) && max > 0 ? max : Infinity;
    var fit = override.fit || el.getAttribute('data-nexus-import-fit') || '';
    if (mode === 'images') { return renderImages(el, applyMode, limit, fit, ctx.importEvent, ioCtx); }
    if (mode === 'text') { return renderTexts(el, applyMode, limit, ctx.importEvent); }
    return renderFiles(el, applyMode, limit, ctx.importEvent);
  }

  // ---- pick/save click delegation ----
  function sourceText(el) { return el.value !== undefined ? String(el.value) : String(el.textContent || ''); }

  function saveImageSource(resourceIO, el, name) {
    if (el.tagName === 'CANVAS') { return resourceIO.saveCanvas(el, { name: name }); }
    var doc = root.document;
    var canvas = doc.createElement('canvas');
    canvas.width = el.naturalWidth || el.width || 1;
    canvas.height = el.naturalHeight || el.height || 1;
    canvas.getContext('2d').drawImage(el, 0, 0, canvas.width, canvas.height);
    return resourceIO.saveCanvas(canvas, { name: name });
  }

  function handlePickTrigger(resourceIO, el, ioCtx) {
    var kind = readAttr(el, 'data-nexus-pick');
    var accept = readAttr(el, 'data-nexus-accept');
    var applyMode = readAttr(el, 'data-nexus-import-mode') || 'append';
    var fit = readAttr(el, 'data-nexus-import-fit') || '';
    var max = readAttr(el, 'data-nexus-import-max');
    var targetSelector = readAttr(el, 'data-nexus-target');
    var pickOptions = { accept: accept };
    var pickPromise = targetSelector
      ? ioCtx.pickForTarget(kind, pickOptions, true)
      : kind === 'directory' ? resourceIO.importDirectory(pickOptions)
        : kind === 'files' ? resourceIO.pickFiles(pickOptions) : resourceIO.pickImages(pickOptions);
    return pickPromise.then(function (event) {
      if (!event || !targetSelector || !root.document) { return event; }
      var targetEl = root.document.querySelector(targetSelector);
      if (!targetEl) { return event; }
      var ctx = buildAdapterContext(targetEl, event, ioCtx.webui);
      var work = targetEl.tagName === 'CANVAS'
        ? canvasAdapterImport(ctx)
        : domDefaultImport(ctx, ioCtx, { mode: kind === 'directory' ? 'files' : kind, applyMode: applyMode, fit: fit, max: max });
      return Promise.resolve(work).then(function () { return event; });
    }, function (error) { recordDomDiagnostic('resource_io_dom_pick_failed', error); throw error; });
  }

  function handleSaveTrigger(resourceIO, el, ioCtx) {
    var kind = readAttr(el, 'data-nexus-save');
    var sourceSelector = readAttr(el, 'data-nexus-source');
    var name = readAttr(el, 'data-nexus-name');
    if (!sourceSelector || !root.document) {
      return Promise.reject(ioCtx.ioError('invalid_params', 'data-nexus-save requires data-nexus-source.'));
    }
    var sourceEl = root.document.querySelector(sourceSelector);
    if (!sourceEl) {
      return Promise.reject(ioCtx.ioError('invalid_params', 'data-nexus-source did not match any element.'));
    }
    if (kind === 'image') { return saveImageSource(resourceIO, sourceEl, name); }
    if (kind === 'json') {
      var value;
      try { value = JSON.parse(sourceText(sourceEl)); } catch (error) {
        return Promise.reject(ioCtx.ioError('invalid_params', 'data-nexus-source text is not valid JSON.'));
      }
      return resourceIO.saveJSON(value, { name: name });
    }
    return resourceIO.saveText(sourceText(sourceEl), { name: name });
  }

  function bindClickDelegation(resourceIO, ioCtx, scopeRoot) {
    var target = scopeRoot || (root && root.document);
    if (!target || typeof target.addEventListener !== 'function') { return function () {}; }
    function handleClick(event) {
      var origin = event && event.target;
      if (!origin || typeof origin.closest !== 'function') { return; }
      var pickEl = origin.closest('[data-nexus-pick]');
      if (pickEl) {
        handlePickTrigger(resourceIO, pickEl, ioCtx).then(null, function (error) { recordDomDiagnostic('resource_io_dom_pick_failed', error); });
        return;
      }
      var saveEl = origin.closest('[data-nexus-save]');
      if (saveEl) {
        handleSaveTrigger(resourceIO, saveEl, ioCtx).then(null, function (error) { recordDomDiagnostic('resource_io_dom_save_failed', error); });
      }
    }
    target.addEventListener('click', handleClick, true);
    return function () { target.removeEventListener('click', handleClick, true); };
  }

  // Guards against binding the delegated click listener twice on the same
  // page (spec requirement); enableDOM() tears its own binding down first,
  // which clears this flag, so it can always rebind on request.
  function installClickDelegationOnce(resourceIO, ioCtx, scopeRoot) {
    if (root && root.__nexusResourceDOMClickBound) { return function () {}; }
    var teardown = bindClickDelegation(resourceIO, ioCtx, scopeRoot);
    if (root) { root.__nexusResourceDOMClickBound = true; }
    return function () {
      teardown();
      if (root) { root.__nexusResourceDOMClickBound = false; }
    };
  }

  // ---- adapter registry ----
  function installInto(resourceIO, ioCtx) {
    var adapters = new Set();
    var userAdapterPriority = 50;
    var disposed = false;

    function reportDisposeError(error) {
      recordDomDiagnostic('resource_io_adapter_dispose_failed', error);
    }

    function disposeAdapter(adapter) {
      if (typeof adapter.dispose !== 'function') { return; }
      try { Promise.resolve(adapter.dispose()).catch(reportDisposeError); }
      catch (error) { reportDisposeError(error); }
    }

    function unregisterAdapter(adapter) {
      if (adapters.delete(adapter)) { disposeAdapter(adapter); }
    }

    function insertAdapter(adapter) {
      var ordered = Array.from(adapters);
      var previous = ordered.find(function (entry) { return entry.id === adapter.id; });
      ordered.push(adapter);
      // A fresh ordered set keeps new registrations out of an import already in progress.
      adapters = new Set(ordered.sort(function (a, b) { return (b.priority || 0) - (a.priority || 0); }));
      if (previous) { unregisterAdapter(previous); }
    }

    function registerAdapter(adapter) {
      if (!adapter || typeof adapter.id !== 'string' || !adapter.id
        || typeof adapter.canHandle !== 'function' || typeof adapter.import !== 'function') {
        return Promise.reject(ioCtx.ioError('invalid_params', 'registerAdapter requires {id, canHandle(ctx), import(ctx)}.'));
      }
      var normalized = {
        id: adapter.id,
        priority: typeof adapter.priority === 'number' ? adapter.priority : userAdapterPriority,
        canHandle: adapter.canHandle,
        import: adapter.import,
        export: adapter.export,
        dispose: adapter.dispose
      };
      if (disposed) {
        return Promise.reject(ioCtx.ioError('cancelled', 'Cannot register an adapter on a disposed resource IO instance.'));
      }
      insertAdapter(normalized);
      return Promise.resolve({
        unregister: function () { unregisterAdapter(normalized); }
      });
    }

    insertAdapter({
      id: 'nexus.canvas',
      priority: 10,
      canHandle: function (ctx) { return !!(ctx.element && ctx.element.tagName === 'CANVAS'); },
      import: canvasAdapterImport
    });
    insertAdapter({
      id: 'nexus.dom-default',
      priority: 0,
      canHandle: function (ctx) { return !!(ctx.element && ctx.element.hasAttribute && ctx.element.hasAttribute('data-nexus-import')); },
      import: function (ctx) { return domDefaultImport(ctx, ioCtx); }
    });

    function dispatch(dispatchCtx) {
      var ctx = buildAdapterContext(dispatchCtx.element, dispatchCtx.event, dispatchCtx.webui);
      for (var adapter of adapters) {
        if (!adapters.has(adapter)) { continue; }
        var handles = false;
        try { handles = !!adapter.canHandle(ctx); } catch (error) { handles = false; }
        if (handles && adapters.has(adapter)) { return Promise.resolve(adapter.import(ctx)); }
      }
      return Promise.resolve();
    }

    var teardownClick = installClickDelegationOnce(resourceIO, ioCtx, null);

    function enableDOM(domOptions) {
      if (disposed) { return Promise.resolve(false); }
      domOptions = domOptions || {};
      teardownClick();
      if (domOptions.enabled === false) { teardownClick = function () {}; return Promise.resolve(false); }
      teardownClick = installClickDelegationOnce(resourceIO, ioCtx, domOptions.root);
      return Promise.resolve(true);
    }

    function disposeDom() {
      if (disposed) { return; }
      disposed = true;
      var retired = adapters;
      adapters = new Set();
      teardownClick();
      retired.forEach(disposeAdapter);
    }

    return { dispatch: dispatch, disposeDom: disposeDom, registerAdapter: registerAdapter, enableDOM: enableDOM };
  }

  if (root && typeof root === 'object') {
    root.NEXUS_RESOURCE_DOM_VERSION = VERSION;
  }

  return {
    NEXUS_RESOURCE_DOM_VERSION: VERSION,
    version: VERSION,
    installInto: installInto
  };
}));
