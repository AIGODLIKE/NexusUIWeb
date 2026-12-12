"""Node sandbox behavior tests for nexus-download-takeover.js.

The export-direction sibling of test_file_input_takeover.py and uses the same
technique: the takeover is a bare browser IIFE (not a UMD module), so we read
the real source, embed it with json.dumps, and eval it against a hand-rolled
`root` (Node's global) carrying minimal fakes for document / HTMLAnchorElement /
URL.createObjectURL+revokeObjectURL / Blob plus a mock acquireNexusWebUI()
.resource bridge (pickSaveTarget / upload / commitSaveResource). Each scenario
re-evals against a fresh anchor class + document + URL stub so installs stay
isolated; the idempotency scenario re-evals without clearing the guard on
purpose. The child process asserts and exits 0.
"""

from __future__ import annotations

import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from qa.tests._paths import REPO_ROOT
from qa.tests.runtime.websdk._takeover_fixtures import _node_takeover_script

_REPO_ROOT = REPO_ROOT
_WEBSDK_ROOT = _REPO_ROOT / "nexus_web" / "websdk"


def test_download_takeover_behaviors(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node.js is required for download takeover behavior tests.")
    script = tmp_path / "download_takeover_behavior_test.js"
    script.write_text(
        _node_takeover_script(takeover_source=_takeover_source(), behavior_tests=_TAKEOVER_BEHAVIOR_TESTS),
        encoding="utf-8",
    )

    completed = subprocess.run(
        [node, str(script)],
        cwd=_REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


def _takeover_source() -> str:
    return (_WEBSDK_ROOT / "nexus-download-takeover.js").read_text(encoding="utf-8")


# Plain (non-f) string so the JS braces stay unescaped; the only Python-side
# interpolation (the source blob) is spliced in by _node_takeover_script above.
_TAKEOVER_BEHAVIOR_TESTS = textwrap.dedent(
    """
    function tick(ms) {
      return new Promise((resolve) => setTimeout(resolve, ms || 0));
    }

    // Flush the takeover's async chain (blob.arrayBuffer -> pickSaveTarget ->
    // unwrap -> upload -> commitSaveResource). The mocks resolve synchronously,
    // so a few macrotask hops drain every queued microtask in this deeper chain.
    async function settle() {
      for (let i = 0; i < 6; i += 1) { await tick(0); }
    }

    class FakeEvent {
      constructor(type, options) {
        this.type = type;
        this.bubbles = Boolean(options && options.bubbles);
        this.cancelable = options && 'cancelable' in options ? Boolean(options.cancelable) : true;
        this.composed = Boolean(options && options.composed);
        this.button = options && typeof options.button === 'number' ? options.button : 0;
        this.defaultPrevented = false;
        this.stopped = false;
        this.immediateStopped = false;
        this.eventPhase = 0;
        this.currentTarget = null;
        this.target = null;
      }
      preventDefault() { this.defaultPrevented = true; }
      stopPropagation() { this.stopped = true; }
      stopImmediatePropagation() { this.stopped = true; this.immediateStopped = true; }
    }

    // Blob is shared (global.Blob) so the takeover's `obj instanceof root.Blob`
    // capture check matches instances the tests build with `new FakeBlob`.
    class FakeBlob {
      constructor(bytesArray, options) {
        this._bytes = Uint8Array.from(bytesArray || []);
        this.type = (options && options.type) || '';
        this.size = this._bytes.length;
      }
      arrayBuffer() {
        // Return a fresh ArrayBuffer copy, resolved on a microtask so a
        // synchronous revoke() after click() lands before the read completes.
        return Promise.resolve(this._bytes.slice().buffer);
      }
    }

    function documentClick(target) {
      const event = new FakeEvent('click');
      event.target = target;
      return event;
    }

    function arm(env, blob, anchorOpts) {
      const url = env.createObjectURL(blob);
      const anchor = env.makeAnchor(Object.assign({ href: url }, anchorOpts || {}));
      return { url: url, anchor: anchor };
    }

    function createEnv(options) {
      options = options || {};
      const nativeClicks = [];
      const documentClickListeners = [];
      const pickSaveTargetCalls = [];
      const uploadCalls = [];
      const commitCalls = [];
      const cancelCalls = [];
      const createdObjectUrls = [];
      const revokedObjectUrls = [];
      let urlCounter = 0;

      // A fresh anchor class + URL stub per env so each install patches its own
      // prototype / createObjectURL; the pre-install stub stands in for the
      // browser-native anchor click().
      class FakeAnchor {}
      FakeAnchor.prototype.click = function () { nativeClicks.push(this); };

      class FakeDomNode {
        constructor(tag) {
          this.tagName = String(tag || 'DIV').toUpperCase();
          this.parentNode = null;
          this.host = null;
          this.__shadowMode = null;
        }
        attachShadow(opts) {
          const shadow = new FakeDomNode('#SHADOW');
          shadow.host = this;
          shadow.__shadowMode = opts && opts.mode === 'closed' ? 'closed' : 'open';
          return shadow;
        }
      }
      installDomHarness(FakeDomNode.prototype);

      function makeAnchor(opts) {
        opts = opts || {};
        const anchor = new FakeAnchor();
        anchor.tagName = 'A';
        anchor.parentNode = null;
        anchor.download = Object.prototype.hasOwnProperty.call(opts, 'download') ? opts.download : 'export.png';
        anchor.href = Object.prototype.hasOwnProperty.call(opts, 'href') ? opts.href : '';
        anchor.__hasDownload = opts.hasDownload !== false;
        anchor.hasAttribute = function (name) { return name === 'download' ? this.__hasDownload : false; };
        anchor.setAttribute = function (name, val) {
          if (name === 'download') { this.__hasDownload = true; this.download = String(val); }
        };
        anchor.removeAttribute = function (name) {
          if (name === 'download') { this.__hasDownload = false; this.download = ''; }
        };
        anchor.getAttribute = function (name) { return name === 'download' ? this.download : null; };
        anchor.closest = function (selector) {
          if (selector === 'a[download]') { return (this.__hasDownload && this.href) ? this : null; }
          return selector === 'a' ? this : null;
        };
        if (opts.interactive) {
          installDomHarness(anchor);
          anchor.dispatchEvent = function (event) { return dispatchDomEvent(this, event, global.document, null); };
        }
        return anchor;
      }

      const pickSaveResult = Object.prototype.hasOwnProperty.call(options, 'pickSaveResult')
        ? options.pickSaveResult
        : { operationId: 'op-1', result: { destinationRef: { destinationId: 'd1' } } };
      const uploadResult = options.uploadResult || { resourceId: 'r1' };
      const commitResult = Object.prototype.hasOwnProperty.call(options, 'commitResult')
        ? options.commitResult
        : { operationId: 'op-2', result: { ok: true, fileName: 'export.png' } };

      function buildResource() {
        const resource = {};
        if (options.bridge !== 'no-pick-save-target') {
          resource.pickSaveTarget = function (args) { pickSaveTargetCalls.push(args); return Promise.resolve(pickSaveResult); };
        }
        if (options.bridge !== 'no-upload') {
          resource.upload = function (bytes, opts) {
            uploadCalls.push({ bytes: bytes, opts: opts });
            return options.uploadError ? Promise.reject(options.uploadError) : Promise.resolve(uploadResult);
          };
        }
        if (options.bridge !== 'no-commit') {
          resource.commitSaveResource = function (args) {
            commitCalls.push(args);
            return options.commitError ? Promise.reject(options.commitError) : Promise.resolve(commitResult);
          };
        }
        resource.cancelOperation = function (operationId) {
          cancelCalls.push(operationId);
          return options.cancelError ? Promise.reject(options.cancelError) : Promise.resolve({cancelled:true});
        };
        return resource;
      }

      global.Event = FakeEvent;
      global.MouseEvent = FakeEvent;
      global.Blob = FakeBlob;
      global.HTMLAnchorElement = FakeAnchor;
      global.__nexusHostMessageDiagnostics = {
        decodeErrors: 0, handlerErrors: 0, queueDrops: 0, droppedMessages: 0, messages: []
      };

      global.URL = {
        createObjectURL: function (obj) {
          urlCounter += 1;
          const url = 'blob:nexus-test-' + urlCounter;
          createdObjectUrls.push({ url: url, obj: obj });
          return url;
        },
        revokeObjectURL: function (url) { revokedObjectUrls.push(url); }
      };

      if (options.bridge === 'no-acquire') {
        delete global.acquireNexusWebUI;
      } else if (options.bridge === 'acquire-throws') {
        global.acquireNexusWebUI = function () { throw new Error('acquire failed'); };
      } else if (options.bridge === 'no-webui') {
        global.acquireNexusWebUI = function () { return null; };
      } else {
        global.acquireNexusWebUI = function () { return { resource: buildResource() }; };
      }

      const docNode = new FakeDomNode('#DOCUMENT');
      const origDocAdd = docNode.addEventListener.bind(docNode);
      const origDocRemove = docNode.removeEventListener.bind(docNode);
      docNode.addEventListener = function (type, listener, options) {
        const capture = typeof options === 'boolean' ? options : Boolean(options && options.capture);
        if (type === 'click') { documentClickListeners.push({ listener: listener, capture: capture }); }
        return origDocAdd(type, listener, options);
      };
      docNode.removeEventListener = function (type, listener, options) {
        const capture = typeof options === 'boolean' ? options : Boolean(options && options.capture);
        if (type === 'click') {
          const idx = documentClickListeners.findIndex((e) => e.listener === listener && e.capture === capture);
          if (idx >= 0) { documentClickListeners.splice(idx, 1); }
        }
        return origDocRemove(type, listener, options);
      };
      global.document = docNode;

      function install() {
        eval(takeoverSource);
      }
      function dispatchDocumentClick(event) {
        documentClickListeners.slice().forEach((entry) => entry.listener(event));
        return event;
      }

      // Clear the module's install guard so this env's install() re-runs the
      // whole body (installs onto this env's fresh anchor class + URL + document).
      delete global.__nexusDownloadTakeoverInstalled;

      return {
        makeAnchor: makeAnchor,
        makeNode: (tag) => new FakeDomNode(tag),
        doc: docNode,
        install: install,
        dispatchDocumentClick: dispatchDocumentClick,
        createObjectURL: function (obj) { return global.URL.createObjectURL(obj); },
        revokeObjectURL: function (url) { return global.URL.revokeObjectURL(url); },
        nativeClicks: nativeClicks,
        pickSaveTargetCalls: pickSaveTargetCalls,
        uploadCalls: uploadCalls,
        commitCalls: commitCalls,
        cancelCalls: cancelCalls,
        createdObjectUrls: createdObjectUrls,
        revokedObjectUrls: revokedObjectUrls,
        documentClickListeners: documentClickListeners,
        get anchorProto() { return FakeAnchor.prototype; }
      };
    }

    // 1. Programmatic click on a download anchor is taken over; a non-download
    //    anchor, a download anchor without href, and the capture-phase document
    //    listener behave as expected.
    async function programmaticAndDelegatedDownloadClicks() {
      const env = createEnv();
      env.install();

      const armed = arm(env, new FakeBlob([1, 2, 3], { type: 'image/png' }));
      armed.anchor.click();
      await settle();
      assert.strictEqual(env.pickSaveTargetCalls.length, 1, 'download anchor.click must route through pickSaveTarget');
      assert.strictEqual(env.nativeClicks.length, 0, 'download anchor.click must not fall through to native click');

      const plain = env.makeAnchor({ hasDownload: false, href: 'https://example.com/x' });
      plain.click();
      await settle();
      assert.strictEqual(env.pickSaveTargetCalls.length, 1, 'non-download anchor must not call pickSaveTarget');
      assert.strictEqual(env.nativeClicks.length, 1, 'non-download anchor must call native click');
      assert.strictEqual(env.nativeClicks[0], plain);

      const noHref = env.makeAnchor({ href: '' });
      noHref.click();
      await settle();
      assert.strictEqual(env.pickSaveTargetCalls.length, 1, 'a download anchor without href is not a real download');
      assert.strictEqual(env.nativeClicks.length, 2, 'a download anchor without href falls through to native');

      const armed2 = arm(env, new FakeBlob([9], { type: 'text/plain' }));
      const domEvent = documentClick(armed2.anchor);
      env.dispatchDocumentClick(domEvent);
      await settle();
      assert.strictEqual(domEvent.defaultPrevented, true, 'capture-phase download click must preventDefault the native download');
      assert.strictEqual(env.pickSaveTargetCalls.length, 2, 'delegated download click must route through pickSaveTarget');

      const other = documentClick(env.makeAnchor({ hasDownload: false, href: 'https://example.com/y' }));
      env.dispatchDocumentClick(other);
      await settle();
      assert.strictEqual(other.defaultPrevented, false, 'non-download document click must be ignored');
      assert.strictEqual(env.pickSaveTargetCalls.length, 2);
    }

    // 2. A captured Blob is read and driven through the full save pipeline;
    //    mime comes from Blob.type and suggestedName from anchor.download.
    async function capturedBlobIsUploadedAndCommitted() {
      const env = createEnv();
      env.install();

      const blob = new FakeBlob([10, 20, 30, 40, 50], { type: 'image/png' });
      const url = env.createObjectURL(blob);
      const anchor = env.makeAnchor({ href: url, download: 'diagram.png' });
      anchor.click();
      await settle();

      assert.strictEqual(env.pickSaveTargetCalls.length, 1);
      assert.strictEqual(env.pickSaveTargetCalls[0].suggestedName, 'diagram.png', 'suggestedName comes from anchor.download');
      assert.strictEqual(env.pickSaveTargetCalls[0].filterGlob, '*.png', 'filterGlob is derived from the download name extension');
      assert.strictEqual(env.pickSaveTargetCalls[0].initialPath, null);

      assert.strictEqual(env.uploadCalls.length, 1, 'the captured blob must be uploaded');
      assert.strictEqual(env.uploadCalls[0].opts.mime, 'image/png', 'upload mime comes from Blob.type');
      assert.deepStrictEqual(Array.from(env.uploadCalls[0].bytes), [10, 20, 30, 40, 50], 'upload receives the blob bytes');

      assert.strictEqual(env.commitCalls.length, 1, 'a successful upload must be committed');
      assert.deepStrictEqual(env.commitCalls[0], {
        destinationId: 'd1',
        resourceId: 'r1',
        suggestedName: 'diagram.png',
        onConflict: 'confirm'
      }, 'commit ties the picked destination to the uploaded resource');
    }

    async function existingFileRequiresUserChoice() {
      for (const accept of [false, true]) {
        const env = createEnv({
          pickSaveResult: {operationId: 'picked', result: {destinationRef: {destinationId: 'd1', existingFileName: 'chosen.png'}}}
        });
        let dialog;
        global.document.documentElement = {lang: 'en'};
        global.document.body = {appendChild(node) { dialog = node; }};
        global.document.createElement = () => ({
          setAttribute() {}, remove() {}, showModal() {},
          append(...children) { this.children = children; },
          addEventListener(name, listener) { this[name + 'Listener'] = listener; },
          close(value) { this.returnValue = value; this.closeListener(); }
        });
        env.install();
        arm(env, new FakeBlob([1], {type: 'image/png'})).anchor.click();
        await settle();
        assert.ok(dialog.children[0].textContent.includes('chosen.png'));
        assert.equal(env.uploadCalls.length, 0);
        assert.equal(env.commitCalls.length, 0);
        dialog.children[accept ? 2 : 1].onclick();
        await settle();
        assert.equal(env.uploadCalls.length, accept ? 1 : 0);
        if (accept) assert.equal(env.commitCalls[0].onConflict, 'overwrite');
        else assert.deepEqual(env.cancelCalls, ['picked']);
      }
    }

    async function failedCommitIsReported() {
      const env = createEnv({
        commitResult: {result: {ok: false, code: 'write_failed', message: 'Could not save'}}
      });
      env.install();
      arm(env, new FakeBlob([1], {type: 'image/png'})).anchor.click();
      await settle();
      assert.strictEqual(env.commitCalls[0].onConflict, 'confirm');
      assert.ok(global.__nexusHostMessageDiagnostics.messages.some(message =>
        message.kind === 'download_takeover_failed' && message.errorCode === 'write_failed'));
    }

    // 3. Revoke race (the core design): click() captures the Blob reference
    //    before a synchronous revokeObjectURL() drops the url->Blob entry, so
    //    the save still reads the bytes and completes.
    async function revokeAfterClickStillSaves() {
      const env = createEnv();
      env.install();

      const blob = new FakeBlob([7, 7, 7, 7], { type: 'application/octet-stream' });
      const url = env.createObjectURL(blob);
      const anchor = env.makeAnchor({ href: url, download: 'data.bin' });

      // Mirror the app pattern: click() then immediately revoke the object URL.
      anchor.click();
      env.revokeObjectURL(url);
      await settle();

      assert.ok(env.revokedObjectUrls.indexOf(url) >= 0, 'the object URL was revoked (real revoke still ran)');
      assert.strictEqual(env.uploadCalls.length, 1, 'save still uploads despite the synchronous revoke');
      assert.deepStrictEqual(Array.from(env.uploadCalls[0].bytes), [7, 7, 7, 7], 'the captured blob bytes survive the revoke');
      assert.strictEqual(env.commitCalls.length, 1, 'save still commits despite the synchronous revoke');
      assert.strictEqual(env.commitCalls[0].destinationId, 'd1');
      assert.strictEqual(env.commitCalls[0].resourceId, 'r1');
    }

    // 4. A cancelled pick (real envelope) and a pick with no destinationRef both
    //    stop before upload/commit.
    async function cancelledOrNoDestinationDoesNotSave() {
      const cancelled = createEnv({ pickSaveResult: { operationId: 'op', result: { cancelled: true } } });
      cancelled.install();
      const cancelledUrl = cancelled.createObjectURL(new FakeBlob([1, 2], { type: 'image/png' }));
      cancelled.makeAnchor({ href: cancelledUrl }).click();
      await settle();
      assert.strictEqual(cancelled.pickSaveTargetCalls.length, 1);
      assert.strictEqual(cancelled.uploadCalls.length, 0, 'cancel must not upload');
      assert.strictEqual(cancelled.commitCalls.length, 0, 'cancel must not commit');

      const noDest = createEnv({ pickSaveResult: { result: {} } });
      noDest.install();
      const noDestUrl = noDest.createObjectURL(new FakeBlob([3, 4], { type: 'image/png' }));
      noDest.makeAnchor({ href: noDestUrl }).click();
      await settle();
      assert.strictEqual(noDest.pickSaveTargetCalls.length, 1);
      assert.strictEqual(noDest.uploadCalls.length, 0, 'a missing destinationRef must not upload');
      assert.strictEqual(noDest.commitCalls.length, 0, 'a missing destinationRef must not commit');
    }

    // 5. An unavailable bridge is an inert no-op (no throw, no save), across
    //    every way resourceBridge() can bail out -- including missing any one of
    //    the three required resource operations.
    async function unavailableBridgeIsANoOp() {
      const variants = ['no-acquire', 'acquire-throws', 'no-webui', 'no-pick-save-target', 'no-upload', 'no-commit'];
      for (const bridge of variants) {
        const env = createEnv({ bridge: bridge });
        env.install();
        const url = env.createObjectURL(new FakeBlob([1, 2, 3], { type: 'image/png' }));
        env.makeAnchor({ href: url }).click();
        await settle();
        assert.strictEqual(env.pickSaveTargetCalls.length, 0, bridge + ': pickSaveTarget must not be called');
        assert.strictEqual(env.uploadCalls.length, 0, bridge + ': upload must not be called');
        assert.strictEqual(env.commitCalls.length, 0, bridge + ': commit must not be called');
        const store = global.__nexusHostMessageDiagnostics;
        assert.ok(
          store.messages.some((message) => message.kind === 'download_bridge_unavailable'),
          bridge + ': a download_bridge_unavailable diagnostic must be recorded'
        );
      }
    }

    async function saveFailureReleasesUnclaimedDestinationAndPreservesError() {
      for (const stage of ['upload', 'commit', 'cleanup']) {
        const error = Object.assign(new Error('original save failure'), {code:'original_save_failure'});
        const cleanupError = Object.assign(new Error('cleanup failure'), {code:'cleanup_failure'});
        const env = createEnv({
          uploadError: stage === 'commit' ? null : error,
          commitError: stage === 'commit' ? error : null,
          cancelError: stage === 'cleanup' ? cleanupError : null
        });
        env.install();
        arm(env, new FakeBlob([1, 2], {type:'image/png'})).anchor.click();
        await settle();
        assert.deepStrictEqual(env.cancelCalls, ['op-1'], stage + ': revoke the original selection');
        assert.strictEqual(env.commitCalls.length, stage === 'commit' ? 1 : 0);
        const messages = global.__nexusHostMessageDiagnostics.messages;
        assert.ok(messages.some(message => message.kind === 'download_takeover_failed'
          && message.errorCode === 'original_save_failure'), stage + ': retain the original save failure');
        if (stage === 'cleanup') assert.ok(messages.some(message => message.kind === 'download_cleanup_failed'
          && message.errorCode === 'cleanup_failure'));
      }
    }

    // 6. Re-running the module body without clearing the guard must not re-wrap
    //    anchor.click / createObjectURL / revokeObjectURL or add a second
    //    document listener.
    async function repeatedInstallIsIdempotent() {
      const env = createEnv();
      env.install();
      const patchedAnchorClick = env.anchorProto.click;
      const patchedCreate = global.URL.createObjectURL;
      const patchedRevoke = global.URL.revokeObjectURL;
      assert.strictEqual(global.__nexusDownloadTakeoverInstalled, true);
      assert.strictEqual(env.documentClickListeners.length, 1, 'first install registers exactly one capture-phase click listener');
      assert.strictEqual(env.documentClickListeners[0].capture, true, 'the document click listener must be capture-phase');

      env.install();
      assert.strictEqual(env.anchorProto.click, patchedAnchorClick, 'second install must not re-wrap anchor.click');
      assert.strictEqual(global.URL.createObjectURL, patchedCreate, 'second install must not re-wrap createObjectURL');
      assert.strictEqual(global.URL.revokeObjectURL, patchedRevoke, 'second install must not re-wrap revokeObjectURL');
      assert.strictEqual(env.documentClickListeners.length, 1, 'second install must not add another click listener');

      const url = env.createObjectURL(new FakeBlob([5, 6], { type: 'image/png' }));
      env.makeAnchor({ href: url }).click();
      await settle();
      assert.strictEqual(env.pickSaveTargetCalls.length, 1, 'the single patch still routes one click to one save');
      assert.strictEqual(env.uploadCalls.length, 1);
      assert.strictEqual(env.commitCalls.length, 1);
    }

    // 7. disable() returns download anchors to native behavior on both paths;
    //    enable() restores takeover.
    async function disableRestoresNativeBehavior() {
      const env = createEnv();
      env.install();
      assert.strictEqual(typeof global.NexusDownloadTakeover.disable, 'function');
      global.NexusDownloadTakeover.disable();

      const url = env.createObjectURL(new FakeBlob([1, 2, 3], { type: 'image/png' }));
      const anchor = env.makeAnchor({ href: url });
      anchor.click();
      await settle();
      assert.strictEqual(env.pickSaveTargetCalls.length, 0, 'disabled takeover must not call pickSaveTarget');
      assert.strictEqual(env.nativeClicks.length, 1, 'disabled download click must fall through to native click');
      assert.strictEqual(env.nativeClicks[0], anchor);

      const url2 = env.createObjectURL(new FakeBlob([4], { type: 'image/png' }));
      const domEvent = documentClick(env.makeAnchor({ href: url2 }));
      env.dispatchDocumentClick(domEvent);
      await settle();
      assert.strictEqual(domEvent.defaultPrevented, false, 'disabled takeover must not preventDefault document clicks');
      assert.strictEqual(env.pickSaveTargetCalls.length, 0);

      global.NexusDownloadTakeover.enable();
      const url3 = env.createObjectURL(new FakeBlob([8, 8], { type: 'image/png' }));
      env.makeAnchor({ href: url3 }).click();
      await settle();
      assert.strictEqual(env.pickSaveTargetCalls.length, 1, 'enable() restores takeover routing');
      assert.strictEqual(env.uploadCalls.length, 1);
    }

    async function fetchedDownloadsKeepTypeAndRejectErrorPages() {
      const env = createEnv();
      env.install();
      const originalFetch = global.fetch;
      try {
        global.fetch = async () => ({
          ok: true, headers: {get: () => 'image/svg+xml'}, arrayBuffer: async () => new Uint8Array([60]).buffer
        });
        env.makeAnchor({href: 'drawing.svg', download: 'drawing.svg'}).click();
        await settle();
        assert.equal(env.uploadCalls[0].opts.mime, 'image/svg+xml');
        global.fetch = async () => ({ok: false, status: 404});
        env.makeAnchor({href: 'missing.svg', download: 'missing.svg'}).click();
        await settle();
        assert.equal(env.pickSaveTargetCalls.length, 1);
        assert.equal(env.commitCalls.length, 1);
        assert.ok(global.__nexusHostMessageDiagnostics.messages.some(message => message.kind === 'download_read_failed'));
      } finally { global.fetch = originalFetch; }
    }

    async function clickHandlersMutateLinkCancelRevokeAndOmitEmptyFilterGlob() {
      const env = createEnv();
      env.install();

      // 1. Download name without extension omits filterGlob; handler mutates href & revokes synchronously
      const anchor = env.makeAnchor({ interactive: true, href: '', download: 'old.bin' });
      let createdUrl = '';
      let seen = 0;
      let sawDefaultPrevented = null;
      anchor.addEventListener('click', (e) => {
        seen += 1;
        sawDefaultPrevented = e.defaultPrevented;
        createdUrl = env.createObjectURL(new FakeBlob([9, 8, 7], { type: 'text/plain' }));
        anchor.href = createdUrl;
        anchor.download = 'README';
        env.revokeObjectURL(createdUrl); // synchronous revoke INSIDE click handler!
      });
      anchor.click();
      await settle();
      assert.strictEqual(seen, 1, 'download anchor click handler must run once');
      assert.strictEqual(sawDefaultPrevented, false, 'handler must see defaultPrevented=false');
      assert.strictEqual(env.pickSaveTargetCalls.length, 1);
      assert.strictEqual(env.pickSaveTargetCalls[0].suggestedName, 'README');
      assert.strictEqual('filterGlob' in env.pickSaveTargetCalls[0], false, 'no-extension name must omit filterGlob');
      assert.deepStrictEqual(Array.from(env.uploadCalls[0].bytes), [9, 8, 7], 'deferred revoke must keep final Blob alive');

      // 2. Cancellation via onclick return false (even with stopImmediatePropagation) cancels download
      const cancelAnchor = env.makeAnchor({ interactive: true, href: env.createObjectURL(new FakeBlob([1], { type: 'text/plain' })), download: 'x.txt' });
      env.doc.appendChild(cancelAnchor);
      cancelAnchor.onclick = (e) => { e.stopImmediatePropagation(); return false; };
      cancelAnchor.click();
      await settle();
      assert.strictEqual(env.pickSaveTargetCalls.length, 1, 'cancelled download must not open save dialog');

      // 3. Re-entrant anchor.click() runs handler once and saves once
      const reAnchor = env.makeAnchor({ interactive: true, href: env.createObjectURL(new FakeBlob([3, 4], { type: 'text/plain' })), download: 're.txt' });
      let reCount = 0;
      reAnchor.onclick = () => { reCount += 1; reAnchor.click(); };
      reAnchor.click();
      await settle();
      assert.strictEqual(reCount, 1);
      assert.strictEqual(env.pickSaveTargetCalls.length, 2);

      // 4. Open Shadow DOM nested span inside <a download> real click + handler mutation + ordinary link untouched
      const host = env.makeNode('div');
      env.doc.appendChild(host);
      const openShadow = host.attachShadow({ mode: 'open' });
      const shadowAnchor = env.makeAnchor({ interactive: true, href: '#init', download: 'init.txt' });
      const innerSpan = env.makeNode('span');
      shadowAnchor.appendChild(innerSpan);
      openShadow.appendChild(shadowAnchor);
      shadowAnchor.addEventListener('click', () => {
        const u = env.createObjectURL(new FakeBlob([5, 6], { type: 'application/octet-stream' }));
        shadowAnchor.href = u;
        shadowAnchor.download = 'nested.bin';
        env.revokeObjectURL(u);
      });
      const nestedEv = new FakeEvent('click', { bubbles: true, cancelable: true, composed: true });
      dispatchDomEvent(innerSpan, nestedEv, env.doc, null);
      await settle();
      assert.strictEqual(nestedEv.defaultPrevented, true, 'open shadow nested download must suppress native download');
      assert.strictEqual(env.pickSaveTargetCalls.length, 3);
      assert.strictEqual(env.pickSaveTargetCalls[2].suggestedName, 'nested.bin');
      assert.strictEqual(env.pickSaveTargetCalls[2].filterGlob, '*.bin');
      assert.deepStrictEqual(Array.from(env.uploadCalls[2].bytes), [5, 6]);

      // 5. Ordinary <a href="https://example.com"> without download stays completely untouched
      const plainAnchor = env.makeAnchor({ interactive: true, hasDownload: false, href: 'https://example.com' });
      env.doc.appendChild(plainAnchor);
      const plainEv = new FakeEvent('click', { bubbles: true, cancelable: true, composed: true });
      dispatchDomEvent(plainAnchor, plainEv, env.doc, null);
      await settle();
      assert.strictEqual(plainEv.defaultPrevented, false, 'ordinary link must not be preventDefaulted');
      assert.strictEqual(env.pickSaveTargetCalls.length, 3);
    }

    async function main() {
      await fetchedDownloadsKeepTypeAndRejectErrorPages();
      await programmaticAndDelegatedDownloadClicks();
      await capturedBlobIsUploadedAndCommitted();
      await existingFileRequiresUserChoice();
      await failedCommitIsReported();
      await revokeAfterClickStillSaves();
      await cancelledOrNoDestinationDoesNotSave();
      await unavailableBridgeIsANoOp();
      await saveFailureReleasesUnclaimedDestinationAndPreservesError();
      await repeatedInstallIsIdempotent();
      await disableRestoresNativeBehavior();
      await clickHandlersMutateLinkCancelRevokeAndOmitEmptyFilterGlob();
      console.log('nexus-download-takeover behavior tests passed');
    }

    main().catch((error) => {
      console.error(error && error.stack ? error.stack : error);
      process.exit(1);
    });
    """
)
