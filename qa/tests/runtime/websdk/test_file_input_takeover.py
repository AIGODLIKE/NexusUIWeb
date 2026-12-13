"""Node sandbox behavior tests for nexus-file-input-takeover.js.

Mirrors the WebSDK tests' Node sandbox technique: the takeover is a
bare browser IIFE (not a UMD module), so instead of require()-ing it, we read
the real source, embed it with json.dumps, and eval it against a hand-rolled
`root` (Node's global) carrying minimal fakes for document / HTMLInputElement /
DataTransfer / File / Event plus a mock acquireNexusWebUI().resource bridge.
Each scenario re-evals the module against a fresh fake input class + document so
installs stay isolated; the idempotency scenario re-evals without clearing the
guard on purpose. The child process asserts and exits 0.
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


def test_file_input_takeover_behaviors(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node.js is required for file input takeover behavior tests.")
    script = tmp_path / "file_input_takeover_behavior_test.js"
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
    return (_WEBSDK_ROOT / "nexus-file-input-takeover.js").read_text(encoding="utf-8")


# Plain (non-f) string so the JS braces stay unescaped; the only Python-side
# interpolation (the source blob) is spliced in by _node_takeover_script above.
_TAKEOVER_BEHAVIOR_TESTS = textwrap.dedent(
    """
    function tick(ms) {
      return new Promise((resolve) => setTimeout(resolve, ms || 0));
    }

    // Flush the takeover's async chain (pickFiles -> unwrap -> arrayBuffer(s) ->
    // assignFiles -> input/change). The mocks resolve synchronously, so a few
    // macrotask hops drain every queued microtask.
    async function settle() {
      await tick(0);
      await tick(0);
      await tick(0);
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

    class FakeFile {
      constructor(parts, name, options) {
        this.name = name;
        this.type = (options && options.type) || '';
        this.size = (parts || []).reduce((total, part) => {
          if (part && typeof part.byteLength === 'number') { return total + part.byteLength; }
          if (part && typeof part.length === 'number') { return total + part.length; }
          return total;
        }, 0);
      }
    }

    class FakeDataTransfer {
      constructor() {
        this._added = [];
        this.items = { add: (file) => { this._added.push(file); } };
      }
      get files() { return this._added.slice(); }
    }

    function documentClick(target) {
      const event = new FakeEvent('click');
      event.target = target;
      return event;
    }

    function createEnv(options) {
      options = options || {};
      const nativeClicks = [];
      const documentClickListeners = [];
      const pickFilesCalls = [];
      const arrayBufferCalls = [];

      // A fresh input class per env so each install patches its own prototype;
      // the pre-install stub stands in for the browser-native click().
      class FakeInput {}
      FakeInput.prototype.click = function () { nativeClicks.push(this); };
      installDomHarness(FakeInput.prototype);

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

      function makeInput(type, opts) {
        opts = opts || {};
        const input = new FakeInput();
        input.type = type;
        input.tagName = 'INPUT';
        input.parentNode = null;
        input.disabled = Boolean(opts.disabled);
        input.matches = function (selector) { return selector === ':disabled' && this.disabled; };
        input.multiple = Boolean(opts.multiple);
        input.__accept = Object.prototype.hasOwnProperty.call(opts, 'accept') ? opts.accept : '';
        input.value = opts.value || '';
        input.events = [];
        input.dispatched = [];
        input.clickEvents = [];
        input.getAttribute = function (name) { return name === 'accept' ? this.__accept : null; };
        input.setAttribute = function (name, val) { if (name === 'accept') { this.__accept = String(val); } };
        input.dispatchEvent = function (event) {
          if (event && event.type === 'click') {
            this.clickEvents.push(event);
            return dispatchDomEvent(this, event, global.document, null);
          }
          this.events.push(event.type);
          this.dispatched.push({ type: event.type, bubbles: event.bubbles, composed: event.composed });
          return true;
        };
        if (opts.rejectFilesAssignment) {
          // Model an input whose files setter rejects the DataTransfer FileList.
          // assignFiles no longer has a defineProperty fallback, so this must
          // surface as a cancelled selection with no shadowing own-property.
          Object.defineProperty(input, 'files', {
            configurable: true,
            get: function () { return null; },
            set: function () { throw new Error('files is not assignable'); }
          });
        } else {
          input.files = null;
        }
        return input;
      }

      const pickFilesResult = options.pickFilesResult;
      const arrayBufferResult = options.arrayBuffer || (() => Uint8Array.from([1, 2, 3, 4]).buffer);

      function buildResource() {
        const resource = {};
        if (options.reportImport) { resource.reportImport = options.reportImport; }
        if (options.bridge !== 'no-pick-files') {
          resource.pickFiles = function (args) {
            pickFilesCalls.push(args);
            const value = typeof pickFilesResult === 'function' ? pickFilesResult(args) : pickFilesResult;
            return Promise.resolve(value);
          };
        }
        resource.arrayBuffer = function (ref) {
          arrayBufferCalls.push(ref);
          const value = typeof arrayBufferResult === 'function' ? arrayBufferResult(ref) : arrayBufferResult;
          return Promise.resolve(value);
        };
        return resource;
      }

      global.Event = FakeEvent;
      global.MouseEvent = FakeEvent;
      global.File = FakeFile;
      global.DataTransfer = FakeDataTransfer;
      global.HTMLInputElement = FakeInput;
      global.__nexusHostMessageDiagnostics = {
        decodeErrors: 0, handlerErrors: 0, queueDrops: 0, droppedMessages: 0, messages: []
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
        const target = event && event.target;
        if (target && typeof target.addEventListener === 'function') {
          if (!target.parentNode) { docNode.appendChild(target); }
          event.bubbles = true;
          dispatchDomEvent(target, event, docNode, null);
          return event;
        }
        documentClickListeners.slice().forEach((entry) => entry.listener(event));
        return event;
      }

      // Clear the module's install guard so this env's install() re-runs the
      // whole body (installs onto this env's fresh input class + document).
      delete global.__nexusFileInputTakeoverInstalled;

      return {
        makeInput: makeInput,
        makeNode: (tag) => new FakeDomNode(tag),
        doc: docNode,
        install: install,
        dispatchDocumentClick: dispatchDocumentClick,
        nativeClicks: nativeClicks,
        pickFilesCalls: pickFilesCalls,
        arrayBufferCalls: arrayBufferCalls,
        documentClickListeners: documentClickListeners,
        get proto() { return FakeInput.prototype; }
      };
    }

    // 1. Programmatic click on a file input is taken over; a non-file input and
    //    the capture-phase document listener behave as expected.
    async function programmaticAndDelegatedFileClicks() {
      const env = createEnv({ pickFilesResult: { cancelled: true } });
      env.install();

      const fileInput = env.makeInput('file');
      fileInput.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 1, 'file input.click must route through pickFiles');
      assert.strictEqual(env.nativeClicks.length, 0, 'file input.click must not fall through to native click');

      const textInput = env.makeInput('text');
      textInput.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 1, 'non-file input.click must not call pickFiles');
      assert.strictEqual(env.nativeClicks.length, 1, 'non-file input.click must call native click');
      assert.strictEqual(env.nativeClicks[0], textInput);

      const delegated = documentClick(env.makeInput('file'));
      delegated.bubbles = true;
      env.doc.appendChild(delegated.target);
      env.dispatchDocumentClick(delegated);
      await settle();
      assert.strictEqual(delegated.defaultPrevented, true, 'real file click must preventDefault the native dialog');
      assert.strictEqual(delegated.immediateStopped, false, 'real file click must NOT stop propagation so page click handlers still run');
      assert.strictEqual(env.pickFilesCalls.length, 2, 'delegated file click must route through pickFiles');

      const other = documentClick(env.makeInput('text'));
      other.bubbles = true;
      env.doc.appendChild(other.target);
      env.dispatchDocumentClick(other);
      await settle();
      assert.strictEqual(other.defaultPrevented, false, 'non-file document click must be ignored');
      assert.strictEqual(env.pickFilesCalls.length, 2, 'non-file document click must not call pickFiles');
    }

    async function disabledFileInputDoesNotPick() {
      const env = createEnv({ pickFilesResult: { cancelled: true } });
      env.install();

      const input = env.makeInput('file', { disabled: true });
      input.click();
      env.dispatchDocumentClick(documentClick(input));
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 0, 'disabled file inputs must not call pickFiles');
      assert.deepStrictEqual(input.events, []);

      input.disabled = false;
      input.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 1, 'enabling the input must allow a later click');
    }

    // 2. One picked file is read via arrayBuffer, injected into input.files, and
    //    fires input then change.
    async function selectedFileIsReadAndInjected() {
      const env = createEnv({
        pickFilesResult: {
          files: [{ resourceRef: { resourceId: 'res-1', kind: 'binary' }, name: 'photo.png', mime: 'image/png' }]
        },
        arrayBuffer: () => Uint8Array.from([10, 20, 30, 40, 50]).buffer
      });
      env.install();

      const input = env.makeInput('file', { accept: 'image/*' });
      input.click();
      await settle();

      assert.strictEqual(env.pickFilesCalls.length, 1);
      assert.strictEqual(env.pickFilesCalls[0].filterGlob, '*.png;*.jpg;*.jpeg;*.gif;*.webp', 'accept must map to a filter_glob hint');
      assert.strictEqual(env.pickFilesCalls[0].initialPath, null);
      assert.strictEqual(env.pickFilesCalls[0].multiple, false, 'single-select input must pass multiple=false');

      assert.strictEqual(env.arrayBufferCalls.length, 1, 'the picked file must be read exactly once');
      assert.deepStrictEqual(env.arrayBufferCalls[0], { resourceId: 'res-1', kind: 'binary' });

      assert.ok(Array.isArray(input.files), 'input.files must be populated');
      assert.strictEqual(input.files.length, 1);
      assert.strictEqual(input.files[0].name, 'photo.png');
      assert.strictEqual(input.files[0].type, 'image/png');
      assert.strictEqual(input.files[0].size, 5, 'injected File must carry the fetched bytes');
      assert.deepStrictEqual(input.events, ['input', 'change'], 'a real selection fires input then change');
      assert.deepStrictEqual(
        input.dispatched,
        [{ type: 'input', bubbles: true, composed: true }, { type: 'change', bubbles: true, composed: false }],
        'input and change must propagate like a real user selection'
      );
    }

    // The `multiple` flag controls how many picked files survive; multi-read
    // preserves order.
    async function multipleFlagControlsInjectedCount() {
      const twoFiles = {
        importId: 'pick.single',
        files: [
          { itemId: 'item-a', resourceRef: { resourceId: 'a' }, name: 'a.bin', mime: 'application/octet-stream' },
          { itemId: 'item-b', resourceRef: { resourceId: 'b' }, name: 'b.bin', mime: 'application/octet-stream' }
        ]
      };

      const receipts = [];
      const single = createEnv({ pickFilesResult: twoFiles, reportImport(records) { receipts.push(...records); } });
      single.install();
      const singleInput = single.makeInput('file');
      singleInput.click();
      await settle();
      assert.strictEqual(single.pickFilesCalls[0].multiple, false, 'single-select input forwards multiple=false');
      assert.strictEqual(singleInput.files.length, 1, 'non-multiple input keeps only the first file');
      assert.strictEqual(single.arrayBufferCalls.length, 1, 'non-multiple input reads only the kept file');
      assert.strictEqual(singleInput.files[0].name, 'a.bin');
      assert.ok(receipts.every(r => r.importId === twoFiles.importId && r.traceId === twoFiles.importId));
      assert.ok(receipts.every(r => r.receipt === 'released' && r.ok === true));
      assert.deepStrictEqual(receipts.flatMap(r => r.itemIds).sort(), ['item-a', 'item-b']);

      const many = createEnv({ pickFilesResult: twoFiles });
      many.install();
      const manyInput = many.makeInput('file', { multiple: true });
      manyInput.click();
      await settle();
      assert.strictEqual(many.pickFilesCalls[0].multiple, true, 'multiple input forwards multiple=true');
      assert.strictEqual(manyInput.files.length, 2, 'multiple input keeps all files');
      assert.strictEqual(many.arrayBufferCalls.length, 2);
      assert.deepStrictEqual(manyInput.files.map((file) => file.name), ['a.bin', 'b.bin'], 'injected order matches pick order');
      assert.deepStrictEqual(manyInput.events, ['input', 'change']);
    }

    // 3. Cancellation (and an empty selection) fires cancel and injects nothing.
    async function cancelledOrEmptyPickInjectsNothing() {
      const cancelled = createEnv({ pickFilesResult: { cancelled: true } });
      cancelled.install();
      const cancelledInput = cancelled.makeInput('file');
      cancelledInput.click();
      await settle();
      assert.strictEqual(cancelled.arrayBufferCalls.length, 0, 'cancel must not read any bytes');
      assert.strictEqual(cancelledInput.files, null, 'cancel must not inject files');
      assert.strictEqual(cancelled.pickFilesCalls[0].filterGlob, '*');
      assert.deepStrictEqual(cancelledInput.dispatched, [{ type: 'cancel', bubbles: true, composed: false }], 'cancel must bubble within its tree');

      const empty = createEnv({ pickFilesResult: { files: [] } });
      empty.install();
      const emptyInput = empty.makeInput('file');
      emptyInput.click();
      await settle();
      assert.strictEqual(empty.arrayBufferCalls.length, 0);
      assert.strictEqual(emptyInput.files, null);
      assert.deepStrictEqual(emptyInput.events, ['cancel'], 'an empty selection is treated as cancel');
      emptyInput.__accept = 'text/plain';
      emptyInput.click();
      await settle();
      assert.strictEqual(empty.pickFilesCalls[1].filterGlob, '*.txt;*.text');
    }

    // A file that reads back as zero bytes is dropped (empty-read diagnostic),
    // the selection cancels, and no empty File is injected.
    async function zeroByteReadIsDroppedAndCancels() {
      const env = createEnv({
        pickFilesResult: {
          files: [{ resourceRef: { resourceId: 'empty-1' }, name: 'empty.bin', mime: 'application/octet-stream' }]
        },
        arrayBuffer: () => new ArrayBuffer(0)
      });
      env.install();
      const input = env.makeInput('file');
      input.click();
      await settle();
      assert.strictEqual(env.arrayBufferCalls.length, 1, 'the file is still read once before being judged empty');
      assert.strictEqual(input.files, null, 'a zero-byte read must not inject an empty File');
      assert.deepStrictEqual(input.dispatched, [{ type: 'cancel', bubbles: true, composed: false }], 'a zero-byte read cancels the selection');
      const store = global.__nexusHostMessageDiagnostics;
      assert.ok(
        store.messages.some((message) => message.kind === 'file_input_empty_read'),
        'a zero-byte read must record a file_input_empty_read diagnostic'
      );
    }

    // When input.files assignment is rejected there is no own-property fallback:
    // the selection cancels and records file_input_assign_failed.
    async function rejectedFilesAssignmentCancels() {
      const receipts = [];
      const env = createEnv({
        pickFilesResult: {
          importId: 'pick.assign',
          files: [{ itemId: 'photo', resourceRef: { resourceId: 'res-1' }, name: 'photo.png', mime: 'image/png' }]
        },
        reportImport(records) { receipts.push(...records); throw new Error('bridge unavailable'); },
        arrayBuffer: () => Uint8Array.from([1, 2, 3]).buffer
      });
      env.install();
      const input = env.makeInput('file', { rejectFilesAssignment: true });
      input.click();
      await settle();
      assert.strictEqual(env.arrayBufferCalls.length, 1, 'bytes are read before the failed assignment');
      assert.strictEqual(input.files, null, 'a rejected assignment must not shadow input.files');
      assert.deepStrictEqual(receipts.map(r => [r.receipt, r.itemIds]), [['released', ['photo']]]);
      assert.deepStrictEqual(input.dispatched, [{ type: 'cancel', bubbles: true, composed: false }], 'a failed assignment cancels the selection');
      const store = global.__nexusHostMessageDiagnostics;
      assert.ok(
        store.messages.some((message) => message.kind === 'file_input_assign_failed'),
        'a rejected assignment must record a file_input_assign_failed diagnostic'
      );
    }

    async function partialReadsKeepSuccessfulFilesAndReleaseEachItem() {
      const receipts = [];
      let finishRead;
      const files = ['slow', 'reject', 'throw', 'empty', 'ready'].map(id => ({
        itemId: id, name: id, resourceRef: {resourceId: id}
      }));
      const env = createEnv({
        pickFilesResult: {operationId: 'op', result: {importId: 'batch', files}},
        arrayBuffer(ref) {
          if (ref.resourceId === 'slow') { return new Promise(resolve => { finishRead = resolve; }); }
          if (ref.resourceId === 'reject') { return Promise.reject(new Error('read rejected')); }
          if (ref.resourceId === 'throw') { throw new Error('read threw'); }
          if (ref.resourceId === 'ready') { return Uint8Array.of(42).buffer; }
          return new ArrayBuffer(0);
        },
        reportImport(records) { receipts.push(...records); return Promise.reject(new Error('offline')); }
      });
      env.install();
      const input = env.makeInput('file', { multiple: true });
      input.click();
      await settle();
      const ids = (kind) => receipts.filter(r => r.receipt === kind).flatMap(r => r.itemIds).sort();
      assert.deepStrictEqual(ids('failed'), ['empty', 'reject', 'throw']);
      assert.deepStrictEqual(ids('released'), ['ready'], 'only the slow file may still occupy storage');
      assert.deepStrictEqual(input.events, []);
      finishRead(Uint8Array.of(17).buffer);
      await settle();
      assert.deepStrictEqual(input.events, ['input', 'change']);
      assert.deepStrictEqual(input.files.map(file => file.name), ['slow', 'ready']);
      assert.deepStrictEqual(ids('released'), ['ready', 'slow']);
      assert.deepStrictEqual(ids('failed'), ['empty', 'reject', 'throw']);
      assert.ok(receipts.every(r => r.importId === 'batch' && r.ok === (r.receipt === 'released')));
    }

    async function skippedItemsAreReleasedWhileTheKeptFileIsPending() {
      const files = Array.from({length: 514}, (_, i) => ({itemId: String(i), resourceRef: {resourceId: String(i)}}));
      const receipts = [];
      let finishRead, acknowledge;
      const env = createEnv({
        pickFilesResult: {importId: 'single', files},
        arrayBuffer() { return new Promise(resolve => { finishRead = resolve; }); },
        reportImport(records) {
          receipts.push(...records);
          if (receipts.length === 1) { return new Promise(resolve => { acknowledge = resolve; }); }
        }
      });
      env.install();
      const input = env.makeInput('file');
      input.click(); await settle();
      assert.strictEqual(receipts.length, 1);
      assert.ok(receipts[0].itemIds.length > 0 && !receipts[0].itemIds.includes('0'));
      finishRead(Uint8Array.of(42).buffer); await settle();
      assert.deepStrictEqual(input.events, ['input', 'change'], 'the page must not wait for a receipt');
      acknowledge(); await settle();
      assert.ok(receipts.every(r => r.receipt === 'released' && r.itemIds.length <= 256));
      assert.deepStrictEqual(receipts.flatMap(r => r.itemIds).sort(), files.map(f => f.itemId).sort());
      assert.strictEqual(env.arrayBufferCalls.length, 1);
    }

    async function newerSelectionWinsAndBothPicksReleaseTheirOwnItems() {
      for (const cancelSecond of [false, true]) {
        let picks = 0, finishRead;
        const receipts = [];
        const env = createEnv({
          pickFilesResult() {
            const id = String(++picks);
            if (picks === 2 && cancelSecond) { return {cancelled: true}; }
            return {importId: 'pick-' + id, files: [{name: id, itemId: id, resourceRef: {resourceId: id}}]};
          },
          arrayBuffer(ref) {
            if (ref.resourceId === '1') { return new Promise(resolve => { finishRead = resolve; }); }
            return Uint8Array.of(2).buffer;
          },
          reportImport(records) { receipts.push(...records); }
        });
        env.install();
        const input = env.makeInput('file');
        input.click(); await settle();
        input.click(); await settle();
        finishRead(Uint8Array.of(1).buffer); await settle();
        assert.deepStrictEqual(input.files.map(f => f.name), [cancelSecond ? '1' : '2']);
        assert.deepStrictEqual(input.events, cancelSecond ? ['cancel', 'input', 'change'] : ['input', 'change']);
        const released = receipts.map(r => [r.importId, r.receipt, r.itemIds]);
        const expected = [['pick-1', 'released', ['1']]];
        if (!cancelSecond) { expected.unshift(['pick-2', 'released', ['2']]); }
        assert.deepStrictEqual(released, expected);
      }
    }

    // 5. A real operation envelope ({operationId, result:{files}}) is unwrapped
    //    by unwrapOperation before the files are read and injected.
    async function realEnvelopeIsUnwrappedBeforeInjection() {
      const env = createEnv({
        pickFilesResult: {
          operationId: 'op-1',
          result: {
            files: [{ resourceRef: { resourceId: 'res-9' }, name: 'doc.png', mime: 'image/png' }]
          }
        },
        arrayBuffer: () => Uint8Array.from([7, 7, 7]).buffer
      });
      env.install();
      const input = env.makeInput('file');
      input.click();
      await settle();
      assert.strictEqual(env.arrayBufferCalls.length, 1, 'unwrapOperation must expose result.files to be read');
      assert.deepStrictEqual(env.arrayBufferCalls[0], { resourceId: 'res-9' });
      assert.ok(Array.isArray(input.files) && input.files.length === 1, 'the unwrapped file must be injected');
      assert.strictEqual(input.files[0].name, 'doc.png');
      assert.strictEqual(input.files[0].size, 3);
      assert.deepStrictEqual(input.events, ['input', 'change']);
    }

    // 4. An unavailable bridge is an inert no-op (no throw, no injection, no
    //    event), across every way resourceBridge() can bail out.
    async function unavailableBridgeIsANoOp() {
      const variants = ['no-acquire', 'acquire-throws', 'no-webui', 'no-pick-files'];
      for (const bridge of variants) {
        const env = createEnv({ bridge: bridge, pickFilesResult: { cancelled: true } });
        env.install();
        const input = env.makeInput('file');
        input.click();
        await settle();
        assert.strictEqual(env.pickFilesCalls.length, 0, bridge + ': pickFiles must not be called');
        assert.strictEqual(input.files, null, bridge + ': no files injected');
        assert.strictEqual(input.events.length, 0, bridge + ': no event fired (takeover returns before firing cancel)');
        const store = global.__nexusHostMessageDiagnostics;
        assert.ok(
          store.messages.some((message) => message.kind === 'file_input_bridge_unavailable'),
          bridge + ': a bridge-unavailable diagnostic must be recorded'
        );
      }
    }

    // 5. Re-running the module body without clearing the guard must not
    //    re-patch the prototype or add a second document listener.
    async function repeatedInstallIsIdempotent() {
      const env = createEnv({ pickFilesResult: { cancelled: true } });
      env.install();
      const patchedClick = env.proto.click;
      assert.strictEqual(global.__nexusFileInputTakeoverInstalled, true);
      assert.strictEqual(env.documentClickListeners.length, 1, 'first install registers exactly one capture-phase click listener');
      assert.strictEqual(env.documentClickListeners[0].capture, true, 'the document click listener must be capture-phase');

      env.install();
      assert.strictEqual(env.proto.click, patchedClick, 'second install must not re-wrap prototype.click');
      assert.strictEqual(env.documentClickListeners.length, 1, 'second install must not add another click listener');

      const input = env.makeInput('file');
      input.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 1, 'the single patch still routes one click to one pickFiles call');
    }

    // 6. disable() returns file inputs to native behavior on both paths;
    //    enable() restores takeover.
    async function disableRestoresNativeBehavior() {
      const env = createEnv({ pickFilesResult: { cancelled: true } });
      env.install();
      assert.strictEqual(typeof global.NexusFileInputTakeover.disable, 'function');
      global.NexusFileInputTakeover.disable();

      const input = env.makeInput('file');
      input.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 0, 'disabled takeover must not call pickFiles');
      assert.strictEqual(env.nativeClicks.length, 1, 'disabled file click must fall through to native click');
      assert.strictEqual(env.nativeClicks[0], input);

      const delegated = documentClick(env.makeInput('file'));
      env.dispatchDocumentClick(delegated);
      await settle();
      assert.strictEqual(delegated.defaultPrevented, false, 'disabled takeover must not preventDefault document clicks');
      assert.strictEqual(env.pickFilesCalls.length, 0);

      global.NexusFileInputTakeover.enable();
      const reenabled = env.makeInput('file');
      reenabled.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 1, 'enable() restores takeover routing');
    }

    async function scriptClickPreservesHandlersCancellationStopPropagationReentryAndShadow() {
      const env = createEnv({ pickFilesResult: { cancelled: true } });
      env.install();

      // 1. Programmatic click runs page handler once, sees defaultPrevented=false, reads final accept before returning
      const input = env.makeInput('file', { accept: '.jpg', value: 'old.jpg' });
      env.doc.appendChild(input);
      let seen = 0;
      let sawDefaultPrevented = null;
      input.addEventListener('click', (e) => {
        seen += 1;
        sawDefaultPrevented = e.defaultPrevented;
        input.value = '';
        input.setAttribute('accept', '.webp');
      });
      input.click();
      input.setAttribute('accept', '.txt'); // mutated AFTER click() returns!
      await settle();
      assert.strictEqual(seen, 1, 'script click must invoke page handler exactly once');
      assert.strictEqual(sawDefaultPrevented, false, 'page handler must see unpolluted defaultPrevented');
      assert.strictEqual(input.value, '', 'page handler clearing value must run');
      assert.strictEqual(env.pickFilesCalls.length, 1, 'script click must deduplicate into one host pick');
      assert.strictEqual(env.pickFilesCalls[0].filterGlob, '*.webp', 'final accept must be read before click() returns');

      // 2. Cancellation via preventDefault() and onclick return false suppresses host pick
      const cancelInput = env.makeInput('file');
      env.doc.appendChild(cancelInput);
      cancelInput.onclick = () => false;
      cancelInput.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 1, 'onclick return false must cancel pick');

      const pdInput = env.makeInput('file');
      env.doc.appendChild(pdInput);
      pdInput.addEventListener('click', (e) => e.preventDefault());
      pdInput.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 1, 'preventDefault must cancel pick');

      // 3. stopPropagation & stopImmediatePropagation (allowed vs return false)
      const stopInput = env.makeInput('file');
      env.doc.appendChild(stopInput);
      stopInput.addEventListener('click', (e) => e.stopPropagation());
      stopInput.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 2, 'stopPropagation without cancel must still open host pick');
      stopInput.onclick = () => false;
      stopInput.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 2, 'stopPropagation + onclick return false must cancel pick');

      const immInput = env.makeInput('file');
      env.doc.appendChild(immInput);
      immInput.onclick = (e) => { e.stopImmediatePropagation(); return false; };
      immInput.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 2, 'stopImmediatePropagation + onclick return false must cancel pick');

      // 4. Re-entrant .click() must not recurse or open twice
      const reInput = env.makeInput('file');
      let reCount = 0;
      reInput.onclick = () => { reCount += 1; reInput.click(); };
      reInput.click();
      await settle();
      assert.strictEqual(reCount, 1, 're-entrant click must run handler once');
      assert.strictEqual(env.pickFilesCalls.length, 3, 're-entrant click must open pick once');

      // 5. Detached and closed Shadow DOM .click() work and honor outer document cancellation
      const host = env.makeNode('div');
      env.doc.appendChild(host);
      const closedShadow = host.attachShadow({ mode: 'closed' });
      const closedInput = env.makeInput('file', { accept: '.png' });
      closedShadow.appendChild(closedInput);
      closedInput.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 4, 'closed shadow script click must open pick');
      assert.strictEqual(env.pickFilesCalls[3].filterGlob, '*.png');

      const cancelOuter = (e) => e.preventDefault();
      env.doc.addEventListener('click', cancelOuter, false);
      closedInput.click();
      env.doc.removeEventListener('click', cancelOuter, false);
      await settle();
      assert.strictEqual(env.pickFilesCalls.length, 4, 'outer document cancel must cancel closed shadow script click');
    }

    async function realClickRecognizesOpenShadowAndSeparatesNativeFromPageCancel() {
      const env = createEnv({ pickFilesResult: { cancelled: true } });
      env.install();

      const host = env.makeNode('div');
      env.doc.appendChild(host);
      const openShadow = host.attachShadow({ mode: 'open' });
      const shadowInput = env.makeInput('file', { accept: '.gif' });
      openShadow.appendChild(shadowInput);

      let cbCount = 0;
      let sawDefaultPrevented = null;
      shadowInput.addEventListener('click', (e) => {
        cbCount += 1;
        sawDefaultPrevented = e.defaultPrevented;
      });
      const clickEv = new FakeEvent('click', { bubbles: true, cancelable: true, composed: true });
      dispatchDomEvent(shadowInput, clickEv, env.doc, null);
      await settle();
      assert.strictEqual(cbCount, 1, 'open shadow file input callback must run once');
      assert.strictEqual(sawDefaultPrevented, false, 'open shadow callback must see defaultPrevented=false');
      assert.strictEqual(clickEv.defaultPrevented, true, 'native picker must be suppressed after handlers pass');
      assert.strictEqual(env.pickFilesCalls.length, 1, 'open shadow real click must open host pick');
      assert.strictEqual(env.pickFilesCalls[0].filterGlob, '*.gif');

      // Now cancel via onclick return false -> neither native nor host pick opens
      const userOnclick = () => false;
      shadowInput.onclick = userOnclick;
      const cancelEv = new FakeEvent('click', { bubbles: true, cancelable: true, composed: true });
      dispatchDomEvent(shadowInput, cancelEv, env.doc, null);
      await settle();
      assert.strictEqual(cbCount, 2);
      assert.strictEqual(shadowInput.onclick, userOnclick, 'onclick must be restored cleanly after dispatch');
      assert.strictEqual(cancelEv.defaultPrevented, true, 'page return false keeps native dialog suppressed');
      assert.strictEqual(env.pickFilesCalls.length, 1, 'cancelled open shadow click must not open host pick');

      // Non-bubbling click on connected file input must still finalize at target phase
      shadowInput.onclick = null;
      const nonBubbleEv = new FakeEvent('click', { bubbles: false, cancelable: true, composed: true });
      dispatchDomEvent(shadowInput, nonBubbleEv, env.doc, null);
      await settle();
      assert.strictEqual(nonBubbleEv.defaultPrevented, true, 'non-bubbling click must suppress native dialog');
      assert.strictEqual(env.pickFilesCalls.length, 2, 'non-bubbling click must still trigger host pick');
    }

    async function acceptFiltersMapSupportedMimesAndWildcards() {
      const env = createEnv({ pickFilesResult: { cancelled: true } });
      env.install();
      const cases = [
        ['application/vnd.excalidraw+json', '*.excalidraw'],
        ['application/vnd.excalidraw+json,.excalidraw', '*.excalidraw'],
        ['image/vnd.radiance', '*.hdr'],
        ['image/hdr', '*.hdr'],
        ['image/x-radiance', '*.hdr'],
        ['text/markdown', '*.md'],
        ['image/jpg', '*.jpg;*.jpeg'],
        ['image/*', '*.png;*.jpg;*.jpeg;*.gif;*.webp'],
        ['text/plain', '*.txt;*.text'],
        ['.png,*/*', '*'],
        ['*/*,.png', '*'],
        ['image/png,*,text/plain', '*'],
        ['image/png,application/octet-stream', '*'],
        ['text/*,.png', '*'],
        ['***,.png', '*'],
        ['application/vnd.excalidraw+json,image/png,image/svg+xml', '*.excalidraw;*.png;*.svg']
      ];
      for (let i = 0; i < cases.length; i += 1) {
        const [accept, expected] = cases[i];
        const input = env.makeInput('file', { accept });
        input.click();
        await settle();
        assert.strictEqual(env.pickFilesCalls[i].filterGlob, expected, `accept=${accept}`);
        assert.strictEqual(env.pickFilesCalls[i].multiple, false);
      }

      // Click handler toggling multiple before click() returns must send final multiple value
      const toggleInput = env.makeInput('file', { accept: 'application/vnd.excalidraw+json', multiple: false });
      env.doc.appendChild(toggleInput);
      toggleInput.addEventListener('click', () => { toggleInput.multiple = true; });
      toggleInput.click();
      await settle();
      assert.strictEqual(env.pickFilesCalls[cases.length].multiple, true);
      assert.strictEqual(env.pickFilesCalls[cases.length].filterGlob, '*.excalidraw');
    }

    async function main() {
      await programmaticAndDelegatedFileClicks();
      await disabledFileInputDoesNotPick();
      await selectedFileIsReadAndInjected();
      await multipleFlagControlsInjectedCount();
      await cancelledOrEmptyPickInjectsNothing();
      await zeroByteReadIsDroppedAndCancels();
      await rejectedFilesAssignmentCancels();
      await partialReadsKeepSuccessfulFilesAndReleaseEachItem();
      await skippedItemsAreReleasedWhileTheKeptFileIsPending();
      await newerSelectionWinsAndBothPicksReleaseTheirOwnItems();
      await realEnvelopeIsUnwrappedBeforeInjection();
      await unavailableBridgeIsANoOp();
      await repeatedInstallIsIdempotent();
      await disableRestoresNativeBehavior();
      await scriptClickPreservesHandlersCancellationStopPropagationReentryAndShadow();
      await realClickRecognizesOpenShadowAndSeparatesNativeFromPageCancel();
      await acceptFiltersMapSupportedMimesAndWildcards();
      console.log('nexus-file-input-takeover behavior tests passed');
    }

    main().catch((error) => {
      console.error(error && error.stack ? error.stack : error);
      process.exit(1);
    });
    """
)
