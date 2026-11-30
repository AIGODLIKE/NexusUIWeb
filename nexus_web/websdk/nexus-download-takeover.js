/*
 * Nexus download takeover.
 *
 * The export-direction sibling of nexus-file-input-takeover.js. Pages trigger a
 * "save this to disk" the standard way -- build a Blob, wrap it in an object
 * URL, point a hidden `<a download>` at it and call `.click()`. Inside the
 * helper's windowless (OSR) browser we route that through the reliable
 * cross-platform `resource.pickSaveTarget` + `upload` + `commitSaveResource`
 * operations (a Blender save dialog + atomic write) instead of the browser's
 * own download. Page code that uses the standard `<a download>` pattern --
 * including third-party libraries -- then saves through Blender unmodified.
 *
 * The one subtlety: pages routinely revoke the object URL synchronously right
 * after `.click()` (e.g. `a.click(); URL.revokeObjectURL(url)`), so the bytes
 * are gone before any async read could run. We therefore patch
 * `URL.createObjectURL` to remember url -> Blob; the click handler grabs that
 * Blob reference (which keeps the bytes alive) before the revoke can drop it.
 *
 * Two activation paths, mirroring the input takeover:
 * - Programmatic `anchor.click()` via a guarded `HTMLAnchorElement.prototype
 *   .click` patch (only download anchors are diverted).
 * - A user physically clicking an in-document `<a download>`, via one capture-
 *   phase click listener that `preventDefault()`s the native download.
 *
 * Requirements and boundaries:
 * - Zero-declaration: the save operations work without any `resource_io`
 *   declaration; a declared `resource_io.exports` only customizes accept /
 *   limits.
 * - Copy into the page resource root and load with a same-origin relative
 *   `<script>` tag. Never attaches to
 *   `webui.resource`; only reads `acquireNexusWebUI().resource.pickSaveTarget /
 *   upload / commitSaveResource`. Reads bytes straight off the captured Blob
 *   (Blob.arrayBuffer), so it needs no blob:/network fetch of its own.
 */
(function (root) {
  'use strict';

  if (!root || typeof root !== 'object') { return; }
  var doc = root.document;
  var AnchorProto = root.HTMLAnchorElement && root.HTMLAnchorElement.prototype;
  if (!doc || !AnchorProto || typeof AnchorProto.click !== 'function') { return; }
  if (root.__nexusDownloadTakeoverInstalled) { return; }
  root.__nexusDownloadTakeoverInstalled = true;

  var VERSION = '0.1.1';
  var enabled = true;
  // Object URL -> Blob, so a download can still be read after the page revokes
  // the URL synchronously right after .click(). Entries are dropped on revoke;
  // a takeover already in flight keeps its own Blob reference regardless.
  var urlToBlob = {};

  function nowUnixMs() {
    return (root.Date && root.Date.now) ? root.Date.now() : new Date().getTime();
  }

  function recordDiagnostic(kind, error) {
    var store = root.__nexusHostMessageDiagnostics;
    if (!store || typeof store !== 'object') {
      store = { decodeErrors: 0, handlerErrors: 0, queueDrops: 0, droppedMessages: 0, messages: [] };
      root.__nexusHostMessageDiagnostics = store;
    }
    if (!Array.isArray(store.messages)) { store.messages = []; }
    store.messages.push({
      source: 'receiver',
      direction: 'page_download_takeover',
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
    if (typeof ops.pickSaveTarget !== 'function' || typeof ops.upload !== 'function'
      || typeof ops.commitSaveResource !== 'function') { return null; }
    return ops;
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

  // A Blender filter_glob hint from the download name's extension (display
  // only; the host enforces the window's declared export accept list).
  function globFromName(name) {
    var text = String(name || '');
    var dot = text.lastIndexOf('.');
    if (dot < 0) { return ''; }
    var ext = text.slice(dot).toLowerCase();
    return /^\.[a-z0-9]+$/.test(ext) ? '*' + ext : '';
  }

  function usesChinese() {
    return /^zh/i.test(doc.documentElement.lang || root.navigator.language);
  }

  function confirmReplacement(fileName) {
    return new root.Promise(function (resolve) {
      var dialog = doc.createElement('dialog');
      var question = doc.createElement('p');
      var cancel = doc.createElement('button');
      var replace = doc.createElement('button');
      var chinese = usesChinese();
      question.textContent = chinese ? '替换已有文件“' + fileName + '”？' : 'Replace the existing file “' + fileName + '”?';
      dialog.setAttribute('aria-label', question.textContent);
      cancel.textContent = chinese ? '取消' : 'Cancel';
      replace.textContent = chinese ? '替换' : 'Replace';
      cancel.autofocus = true;
      cancel.onclick = function () { dialog.close(); };
      replace.onclick = function () { dialog.close('replace'); };
      dialog.addEventListener('close', function () {
        dialog.remove();
        resolve(dialog.returnValue === 'replace');
      }, {once: true});
      dialog.append(question, cancel, replace);
      doc.body.appendChild(dialog);
      try { dialog.showModal(); } catch (error) { dialog.remove(); throw error; }
    });
  }

  function saveViaBridge(resourceOps, name, mime, bytes) {
    var operationId = '';
    return root.Promise.resolve(resourceOps.pickSaveTarget({
      filterGlob: globFromName(name),
      suggestedName: name || null,
      initialPath: null
    })).then(function (envelope) {
      operationId = envelope && envelope.operationId || '';
      return unwrapOperation(envelope);
    }).then(function (picked) {
      if (!picked || picked.cancelled || !picked.destinationRef) { return null; }
      var existing = picked.destinationRef.existingFileName;
      var confirmation = existing ? confirmReplacement(existing) : root.Promise.resolve(true);
      return confirmation.then(function (accepted) {
        if (!accepted) { return resourceOps.cancelOperation(operationId); }
        return resourceOps.upload(bytes, { mime: mime }).then(function (uploaded) {
          return resourceOps.commitSaveResource({
            destinationId: picked.destinationRef.destinationId,
            resourceId: uploaded.resourceId,
            suggestedName: name || null,
            onConflict: existing ? 'overwrite' : 'confirm'
          });
        });
      }).then(unwrapOperation).then(function (result) {
        if (result && result.ok === false) {
          var error = new Error(result.message || 'Save operation failed.');
          error.code = result.code;
          throw error;
        }
        return result;
      });
    }).catch(function (error) {
      if (!operationId) { throw error; }
      return root.Promise.resolve().then(function () {
        return resourceOps.cancelOperation(operationId);
      }).catch(function (cleanupError) {
        recordDiagnostic('download_cleanup_failed', cleanupError);
      }).then(function () { throw error; });
    });
  }

  function reportSaveFailure(error, kind) {
    recordDiagnostic(kind || 'download_takeover_failed', error);
    if (!doc.body) { return; }
    var notice = doc.createElement('div');
    var chinese = usesChinese();
    notice.setAttribute('role', 'alert');
    notice.textContent = chinese ? '文件未保存，请检查保存位置后重试。' : 'File was not saved. Check the destination and try again.';
    if (error && error.code === 'name_conflict') {
      notice.textContent = chinese ? '已存在同名文件。请选择其他文件名后重试。' : 'A file with this name already exists. Choose another name and try again.';
    } else if (error && error.code === 'write_failed') {
      notice.textContent = chinese
        ? '无法在所选位置保存文件。如果目标是移动盘，请先保存到电脑，再复制到移动盘。'
        : 'Could not write to the selected location. For a removable drive, save on your computer first, then copy to the drive.';
    }
    notice.style.cssText = 'position:fixed;bottom:1rem;left:1rem;z-index:2147483647;padding:.6rem 1rem;background:#322;color:white';
    doc.body.appendChild(notice);
    root.setTimeout(function () { notice.remove(); }, 8000);
  }

  function takeoverDownload(name, href, blob) {
    var resourceOps = resourceBridge();
    if (!resourceOps) {
      // No bridge (the resource wire is absent, e.g. outside a Nexus Web
      // window). The native download was already suppressed; record why
      // nothing was saved and stop.
      recordDiagnostic('download_bridge_unavailable', null);
      return;
    }
    var mime = (blob && blob.type) || 'application/octet-stream';
    var bytesPromise;
    if (blob && typeof blob.arrayBuffer === 'function') {
      // Preferred: read straight off the captured Blob -- no CSP/network needed
      // and immune to the URL having already been revoked.
      bytesPromise = blob.arrayBuffer();
    } else if (typeof root.fetch === 'function') {
      // Fallback for hrefs we did not capture (e.g. a data: URL). A blob: href
      // is usually already revoked by now, which is exactly why we capture.
      bytesPromise = root.fetch(href).then(function (response) {
        if (!response.ok) { throw new Error('Could not read download: HTTP ' + response.status); }
        mime = response.headers.get('Content-Type') || mime;
        return response.arrayBuffer();
      });
    } else {
      recordDiagnostic('download_bytes_unavailable', null);
      return;
    }
    bytesPromise.then(function (buffer) {
      var bytes = toBytes(buffer);
      if (!bytes.length) { recordDiagnostic('download_empty', null); return null; }
      return saveViaBridge(resourceOps, name, mime, bytes);
    }, function (error) {
      reportSaveFailure(error, 'download_read_failed');
    }).then(null, reportSaveFailure);
  }

  function isDownloadAnchor(el) {
    return !!(el && el.tagName === 'A' && el.hasAttribute && el.hasAttribute('download') && el.href);
  }

  // Capture the Blob behind each object URL. This is transparent -- the real
  // createObjectURL/revokeObjectURL still run; we only remember the mapping so
  // the click handler can read bytes the page is about to revoke.
  var origCreate = root.URL && root.URL.createObjectURL;
  if (typeof origCreate === 'function') {
    root.URL.createObjectURL = function (obj) {
      var url = origCreate.call(root.URL, obj);
      try {
        if (obj && root.Blob && obj instanceof root.Blob) { urlToBlob[url] = obj; }
      } catch (error) { /* never let bookkeeping break the real call */ }
      return url;
    };
  }
  var origRevoke = root.URL && root.URL.revokeObjectURL;
  if (typeof origRevoke === 'function') {
    root.URL.revokeObjectURL = function (url) {
      try { delete urlToBlob[url]; } catch (error) { /* ignore */ }
      return origRevoke.call(root.URL, url);
    };
  }

  var nativeClick = AnchorProto.click;
  AnchorProto.click = function () {
    if (enabled && isDownloadAnchor(this)) {
      takeoverDownload(this.download, this.href, urlToBlob[this.href]);
      return;
    }
    return nativeClick.apply(this, arguments);
  };

  doc.addEventListener('click', function (event) {
    var target = event && event.target;
    var anchor = (target && typeof target.closest === 'function') ? target.closest('a[download]') : null;
    if (!enabled || !isDownloadAnchor(anchor)) { return; }
    // preventDefault suppresses the native download; the click keeps
    // propagating so the page's own handlers still run.
    event.preventDefault();
    takeoverDownload(anchor.download, anchor.href, urlToBlob[anchor.href]);
  }, true);

  root.NexusDownloadTakeover = {
    version: VERSION,
    enable: function () { enabled = true; },
    disable: function () { enabled = false; }
  };
  root.NEXUS_DOWNLOAD_TAKEOVER_VERSION = VERSION;
}(typeof globalThis !== 'undefined' ? globalThis : (typeof self !== 'undefined' ? self : this)));
