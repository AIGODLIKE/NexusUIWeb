"""Node sandbox behavior tests for the Resource IO web SDK (commit 4).

Mirrors the WebSDK tests' Node sandbox technique (see this directory's
_node_resource_kit_script/_node_adapter_script): each test writes a small
Node script that requires the real nexus-resource-io.js / nexus-resource-
dom.js / nexus-resource-kit.js files directly (they are plain UMD modules),
drives them against a hand-rolled mock `webui` + minimal fake DOM, and
asserts the child process exits 0. This exercises the resourceIO convenience
layer itself; the underlying eight resource.* wire methods it calls are
already covered by qa/tests/runtime/host/test_resource_io_wire.py and the
low-level SDK behavior tests in this directory.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path
from typing import get_args

import pytest

from nexus_web.contracts.window import WebExternalFileGesture, WebResourceImportSource
from qa.tests._paths import REPO_ROOT

_REPO_ROOT = REPO_ROOT
_WEBSDK_ROOT = _REPO_ROOT / "nexus_web" / "websdk"


def test_resource_io_kit_behaviors(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node.js is required for resource IO kit behavior tests.")
    script = tmp_path / "resource_io_kit_behavior_test.js"
    script.write_text(_node_resource_io_script(), encoding="utf-8")

    completed = subprocess.run(
        [node, str(script)],
        cwd=_REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_fabric_adapter_propagates_image_failures_and_preserves_zero_priority(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node.js is required for Fabric adapter behavior tests.")
    adapter_path = json.dumps(str(_WEBSDK_ROOT / "nexus-resource-adapter-fabric.js"))
    script = tmp_path / "fabric_adapter_behavior_test.js"
    script.write_text(
        textwrap.dedent(
            f"""
            const assert = require('assert');
            const FabricAdapter = require({adapter_path});

            function canvasFixture() {{
              return {{
                lowerCanvasEl: {{ width: 640, height: 480 }},
                getWidth() {{ return 320; }},
                getHeight() {{ return 240; }},
                viewportTransform: [2, 0, 0, 2, 40, 20],
                added: [],
                add(image) {{ this.added.push(image); }},
                requestRenderAll() {{}}
              }};
            }}

            const geometry = {{
              Point: class {{ constructor(x, y) {{ this.x = x; this.y = y; }} }},
              util: {{
                invertTransform(matrix) {{
                  assert.deepStrictEqual(matrix, [2, 0, 0, 2, 40, 20]);
                  return [0.5, 0, 0, 0.5, -20, -10];
                }},
                transformPoint(point, m) {{ return {{ x: point.x * m[0] + m[4], y: point.y * m[3] + m[5] }}; }}
              }}
            }};

            function importContext() {{
              return {{
                point: {{ x: 4, y: 5 }},
                localPoint() {{ return {{ x: 560, y: 280 }}; }},
                importEvent: {{ images: [{{ image: {{ src: 'blob:test' }} }}], texts: [] }}
              }};
            }}

            async function main() {{
              const callbackCanvas = canvasFixture();
              const callbackFabric = {{
                ...geometry,
                Image: {{ fromURL(url, callback) {{
                  assert.strictEqual(url, 'blob:test');
                  callback({{ set(options) {{ assert.strictEqual(options.left, 120); assert.strictEqual(options.top, 60); }} }});
                }} }}
              }};
              const callbackAdapter = FabricAdapter.create({{
                canvas: callbackCanvas,
                fabric: callbackFabric,
                priority: 0
              }});
              assert.strictEqual(callbackAdapter.priority, 0);
              await callbackAdapter.import(importContext());
              assert.strictEqual(callbackCanvas.added.length, 1);

              const rejectingAdapter = FabricAdapter.create({{
                canvas: canvasFixture(),
                fabric: {{ ...geometry, Image: {{ fromURL() {{ return Promise.reject(new Error('image load failed')); }} }} }}
              }});
              await assert.rejects(
                Promise.race([
                  rejectingAdapter.import(importContext()),
                  new Promise((resolve, reject) => setTimeout(() => reject(new Error('adapter import hung')), 100))
                ]),
                /image load failed/
              );
            }}

            main().catch((error) => {{
              console.error(error && error.stack ? error.stack : error);
              process.exit(1);
            }});
            """
        ),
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


def test_websdk_resource_io_surface_is_declared() -> None:
    webui_declarations = (_WEBSDK_ROOT / "nexus-webui.d.ts").read_text(encoding="utf-8")
    # nexus-resource-io.d.ts was split out of nexus-webui.d.ts purely to stay
    # under the maintainability file-length budget (mirrors the JS-side
    # nexus-resource-kit.js / nexus-resource-io.js split); nexus-webui.d.ts
    # re-exports everything, so a symbol is "declared" if it appears in either.
    assert "export * from './nexus-resource-io'" in webui_declarations, (
        "nexus-webui.d.ts must re-export nexus-resource-io.d.ts so existing imports keep resolving"
    )
    io_declarations = (_WEBSDK_ROOT / "nexus-resource-io.d.ts").read_text(encoding="utf-8")
    declarations = webui_declarations + io_declarations
    normalized_webui_declarations = " ".join(webui_declarations.split())
    normalized_io_declarations = " ".join(io_declarations.split())
    io_source = (_WEBSDK_ROOT / "nexus-resource-io.js").read_text(encoding="utf-8")
    dom_source = (_WEBSDK_ROOT / "nexus-resource-dom.js").read_text(encoding="utf-8")
    adapter_source = (_WEBSDK_ROOT / "nexus-resource-adapter-fabric.js").read_text(encoding="utf-8")

    source_declaration = re.search(r"export type WebUIExternalFileSource\s*=\s*([^;]+);", io_declarations)
    assert source_declaration, "WebUIExternalFileSource must be an exported string-literal union"
    declared_sources = set(re.findall(r"'([^']+)'", source_declaration.group(1)))
    expected_sources = set(get_args(WebExternalFileGesture)) | set(get_args(WebResourceImportSource))
    assert declared_sources == expected_sources

    for name in ("NEXUS_RESOURCE_IO_VERSION", "createResourceIO"):
        assert name in io_source, f"nexus-resource-io.js is missing symbol: {name}"
        assert name in declarations, f"declarations are missing resource IO symbol: {name}"
    assert "const NEXUS_RESOURCE_IO_VERSION: string;" in io_declarations
    for name in ("NEXUS_RESOURCE_DOM_VERSION", "installInto"):
        assert name in dom_source, f"nexus-resource-dom.js is missing symbol: {name}"
        assert name in declarations, f"declarations are missing resource DOM symbol: {name}"
    assert "const NEXUS_RESOURCE_DOM_VERSION: string;" in io_declarations
    for name in ("ADAPTED_LIBRARY", "ADAPTED_LIBRARY_VERSION_RANGE", "create"):
        assert name in adapter_source, f"nexus-resource-adapter-fabric.js is missing symbol: {name}"

    for symbol in (
        "NexusImportEvent",
        "NexusImportEventMeta",
        "NexusImportPlacement",
        "NexusResourceIO",
        "NexusResourceIOModule",
        "NexusResourceDOMModule",
        "NexusResourceAdapter",
        "NexusResourceAdapterContext",
        "resourceIO",
        "pickFiles",
        "importDirectory",
        "pickSaveTarget",
        "pickSaveDirectory",
        "commitSaveResource",
        "commitSaveResources",
        "cancelOperation",
        "reportImport",
        "registerAdapter",
        "enableDOM",
        "WebUIDestinationRef",
        "WebUISaveCommitOutcome",
        "WebUIImportReceiptRecord",
        "WebUICancelledOutcome",
        "WebUIResourceOperationEnvelope",
    ):
        assert symbol in declarations, f"nexus-webui.d.ts is missing symbol: {symbol}"

    envelope_declaration = re.search(
        r"\bexport interface WebUIResourceOperationEnvelope<TResult> \{([^}]*)\}",
        normalized_io_declarations,
    )
    assert envelope_declaration, "Resource IO operation envelope must be an exported interface"
    envelope_fields = envelope_declaration.group(1)
    assert "operationId: string;" in envelope_fields
    assert "result: TResult;" in envelope_fields

    operation_results = {
        "pickFiles": "WebUICancelledOutcome | WebUIExternalFilesImportEvent",
        "importDirectory": "WebUICancelledOutcome | WebUIExternalFilesImportEvent",
        "pickSaveTarget": "WebUICancelledOutcome | { destinationRef: WebUIDestinationRef }",
        "pickSaveDirectory": "WebUICancelledOutcome | { destinationRef: WebUIDestinationRef }",
        "commitSaveResource": "WebUISaveCommitOutcome",
        "commitSaveResources": "WebUISaveCommitOutcome[]",
    }
    for method, result_type in operation_results.items():
        signature = (
            rf"\b{method}\([^;]*\): "
            rf"Promise<WebUIResourceOperationEnvelope<{re.escape(result_type)}>>;"
        )
        assert re.search(signature, normalized_webui_declarations), (
            f"{method} must return the Resource IO operation envelope"
        )

    assert (
        "cancelOperation(operationId: string, options?: WebUIRequestOptions): "
        "Promise<{ cancelled: boolean }>" in normalized_webui_declarations
    )
    assert (
        "reportImport(records: readonly WebUIImportReceiptRecord[], options?: WebUIRequestOptions): "
        "Promise<{ recorded: boolean }>" in normalized_webui_declarations
    )


def _node_resource_io_script() -> str:
    header = textwrap.dedent(
        f"""
        const assert = require('assert');
        const resourceIOPath = {json.dumps(str(_WEBSDK_ROOT / "nexus-resource-io.js"))};
        const resourceDomPath = {json.dumps(str(_WEBSDK_ROOT / "nexus-resource-dom.js"))};
        const resourceKitPath = {json.dumps(str(_WEBSDK_ROOT / "nexus-resource-kit.js"))};
        """
    )
    return header + _RESOURCE_IO_BEHAVIOR_TESTS


# Plain (non-f) string -- unlike _node_resource_kit_script's f-string body,
# this JS never needs Python interpolation, so braces stay unescaped.
_RESOURCE_IO_BEHAVIOR_TESTS = textwrap.dedent(
    """
    function tick(ms) {
      return new Promise((resolve) => setTimeout(resolve, ms || 0));
    }

    function freshModules() {
      delete require.cache[require.resolve(resourceIOPath)];
      delete require.cache[require.resolve(resourceDomPath)];
      delete require.cache[require.resolve(resourceKitPath)];
    }

    function resetGlobals() {
      global.__nexusHostMessageDiagnostics = {
        decodeErrors: 0, handlerErrors: 0, queueDrops: 0, droppedMessages: 0, messages: []
      };
      global.__nexusResourceKitCspListenerInstalled = false;
      global.__nexusResourceKitAutoAttached = null;
      global.__nexusResourceDOMClickBound = false;
      global.addEventListener = function () {};
      global.btoa = (binary) => Buffer.from(binary, 'binary').toString('base64');
      delete global.FileReader;
      global.Image = class FakeImage {
        constructor() { this.style = {}; this.naturalWidth = 4; this.naturalHeight = 4; }
        set src(value) {
          this._src = value;
          setTimeout(() => { if (this.onload) { this.onload(); } }, 0);
        }
        get src() { return this._src; }
      };
      global.Blob = class FakeBlob {
        constructor(parts, options) { this.parts = parts; this.type = (options && options.type) || ''; }
      };
      global.URL = {
        created: [],
        createObjectURL(blob) { this.created.push(blob); return 'blob:nexus-test-' + this.created.length; },
        revokeObjectURL() {}
      };
      global.innerWidth = 800;
      global.innerHeight = 600;
      delete global.document;
      freshModules();
    }

    // ---- minimal fake DOM: just enough for closest()/attribute/appendChild/click-delegation ----
    function matchesSimpleSelector(el, part) {
      part = part.trim();
      if (part === 'canvas') { return el.tagName === 'CANVAS'; }
      var attrMatch = part.match(/^\\[([a-zA-Z0-9-]+)(?:="([^"]*)")?\\]$/);
      if (attrMatch) {
        if (!el.hasAttribute(attrMatch[1])) { return false; }
        return attrMatch[2] === undefined || el.getAttribute(attrMatch[1]) === attrMatch[2];
      }
      if (part.charAt(0) === '#') { return el.getAttribute('id') === part.slice(1); }
      return false;
    }
    function matchesSelector(el, selector) {
      return selector.split(',').some((part) => matchesSimpleSelector(el, part));
    }

    function createFakeElement(tag) {
      var attributes = {};
      var listeners = {};
      var children = [];
      var el = {
        tagName: String(tag || 'div').toUpperCase(),
        parentElement: null,
        get parentNode() { return el.parentElement; },
        style: {},
        className: '',
        textContent: '',
        value: undefined,
        width: 0,
        height: 0,
        get children() { return children.slice(); },
        get firstChild() { return children[0] || null; },
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        removeEventListener(type, fn) {
          var list = listeners[type] || [];
          var index = list.indexOf(fn);
          if (index >= 0) { list.splice(index, 1); }
        },
        dispatch(type, evt) { (listeners[type] || []).slice().forEach((fn) => fn(evt)); },
        getAttribute(name) { return Object.prototype.hasOwnProperty.call(attributes, name) ? attributes[name] : null; },
        setAttribute(name, value) { attributes[name] = String(value); },
        hasAttribute(name) { return Object.prototype.hasOwnProperty.call(attributes, name); },
        appendChild(child) { children.push(child); child.parentElement = el; return child; },
        removeChild(child) {
          var index = children.indexOf(child);
          if (index >= 0) { children.splice(index, 1); child.parentElement = null; }
          return child;
        },
        remove() { if (el.parentElement) { el.parentElement.removeChild(el); } },
        contains(node) {
          if (node === el) { return true; }
          return children.some((child) => child === node || (child.contains && child.contains(node)));
        },
        closest(selector) {
          var current = el;
          while (current) {
            if (matchesSelector(current, selector)) { return current; }
            current = current.parentElement;
          }
          return null;
        },
        getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100 }; },
        getContext(kind) {
          if (kind !== '2d') { return null; }
          el.__drawImageCalls = el.__drawImageCalls || [];
          return { drawImage(image, x, y) { el.__drawImageCalls.push({ image, x, y }); } };
        },
        toDataURL() { return 'data:image/png;base64,'; },
        toBlob(callback, mime) { callback(new global.Blob([], { type: mime || 'image/png' })); }
      };
      return el;
    }

    function createFakeDocument(byId) {
      var listeners = {};
      var doc = {
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        removeEventListener(type, fn) {
          var list = listeners[type] || [];
          var index = list.indexOf(fn);
          if (index >= 0) { list.splice(index, 1); }
        },
        listenerCount(type) { return (listeners[type] || []).length; },
        dispatchClick(target) { (listeners.click || []).slice().forEach((fn) => fn({ target })); },
        createElement(tag) { return createFakeElement(tag); },
        querySelector(selector) {
          if (String(selector || '').indexOf('[broken') >= 0) { throw new SyntaxError('Invalid selector'); }
          var found = null;
          Object.keys(byId || {}).forEach((id) => {
            if (!found && matchesSelector(byId[id], selector)) { found = byId[id]; }
          });
          return found;
        },
        elementFromPoint(x, y) { return doc.__hitElement || null; },
        body: createFakeElement('body'),
        documentElement: { lang: 'en', clientWidth: 800, clientHeight: 600 }
      };
      return doc;
    }

    function makeImageRef(overrides) {
      return Object.assign({
        resourceId: 'image.1', kind: 'image', mime: 'image/png', byteLength: 10, revision: 1, width: 4, height: 4
      }, overrides || {});
    }
    function makeFileItem(overrides) {
      overrides = overrides || {};
      var ref = overrides.resourceRef || makeImageRef();
      return Object.assign({
        itemId: overrides.itemId || 'item_1',
        name: overrides.name || 'a.png',
        mime: ref.mime,
        byteLength: ref.byteLength,
        width: ref.width || null,
        height: ref.height || null,
        resourceRef: ref
      }, overrides);
    }

    function createMockWebUI(options) {
      options = options || {};
      var calls = {
        pickFiles: [], importDirectory: [], pickSaveTarget: [], pickSaveDirectory: [],
        upload: [], commitSaveResource: [], commitSaveResources: [], reportImport: [],
        cancelOperation: [], callWithResource: [], commitRequestOptions: []
      };
      var importHandlers = [];
      var resource = {
        info(resourceId) { return Promise.resolve({ resourceRef: makeImageRef({ resourceId }) }); },
        arrayBuffer(ref) {
          if (options.arrayBufferFor && options.arrayBufferFor[ref.resourceId]) {
            return Promise.resolve(options.arrayBufferFor[ref.resourceId]);
          }
          var buffer = Buffer.from('resource bytes', 'utf8');
          return Promise.resolve(buffer.buffer.slice(buffer.byteOffset, buffer.byteOffset + buffer.byteLength));
        },
        url() { return Promise.reject(new Error('resource.url should not be used by these tests')); },
        upload(bytes, uploadOptions) {
          calls.upload.push({ bytes, options: uploadOptions });
          return Promise.resolve({
            uploadUrl: 'nexus-web://upload/x', resourceId: 'upload_' + calls.upload.length,
            expiresAtUnix: 0, byteLength: 4, mime: (uploadOptions && uploadOptions.mime) || 'application/octet-stream'
          });
        },
        pickFiles(fields) {
          calls.pickFiles.push(fields);
          return Promise.resolve(options.pickFilesResult || { operationId: 'op_pick', result: { cancelled: true } });
        },
        importDirectory(fields) {
          calls.importDirectory.push(fields);
          return Promise.resolve(options.importDirectoryResult || { operationId: 'op_dir', result: { cancelled: true } });
        },
        pickSaveTarget(fields) {
          calls.pickSaveTarget.push(fields);
          return Promise.resolve(options.pickSaveTargetResult || { operationId: 'op_save', result: { cancelled: true } });
        },
        pickSaveDirectory(fields) {
          calls.pickSaveDirectory.push(fields);
          return Promise.resolve(options.pickSaveDirectoryResult || { operationId: 'op_savedir', result: { cancelled: true } });
        },
        commitSaveResource(fields, requestOptions) {
          calls.commitSaveResource.push(fields);
          calls.commitRequestOptions.push(requestOptions);
          return Promise.resolve({
            operationId: 'op_commit',
            result: options.commitSaveResourceResult || { ok: true, code: null, fileName: 'out.png', byteLength: 4, message: 'saved' }
          });
        },
        commitSaveResources(fields, requestOptions) {
          calls.commitSaveResources.push(fields);
          calls.commitRequestOptions.push(requestOptions);
          var defaultResult = fields.items.map(() => ({ ok: true, code: null, fileName: 'out.png', byteLength: 4, message: 'saved' }));
          return Promise.resolve({ operationId: 'op_commits', result: options.commitSaveResourcesResult || defaultResult });
        },
        cancelOperation(operationId) {
          calls.cancelOperation.push(operationId);
          return Promise.resolve({ cancelled: true });
        },
        reportImport(records) {
          calls.reportImport.push(records);
          return Promise.resolve({ recorded: true });
        }
      };
      (options.omitMethods || []).forEach((name) => { delete resource[name]; });
      Object.assign(resource, options.resourceOverrides || {});
      var webui = {
        ready() { return Promise.resolve({ protocolVersion: 1, wireRevision: 1, features: [] }); },
        resource: resource,
        action: {
          callWithResource(name, input) {
            calls.callWithResource.push({ name, input });
            return Promise.resolve({ ok: true });
          }
        }
      };
      if (!options.noExternalFiles) {
        webui.externalFiles = {
          onImport(handler) {
            importHandlers.push(handler);
            return Promise.resolve({
              release() { return Promise.resolve({ unsubscribed: true }); },
              unsubscribe() { return Promise.resolve({ unsubscribed: true }); }
            });
          }
        };
      }
      return {
        webui,
        calls,
        emitImport(payload, meta = { name: 'nexus.external_files.import', subscriptionId: 'imports', dropped: false }) {
          importHandlers.slice().forEach((handler) => handler(payload, meta));
        },
        importHandlerCount() { return importHandlers.length; }
      };
    }

    function attachWithResourceIO(fixtureOptions, withDom, byId) {
      resetGlobals();
      var doc = createFakeDocument(byId);
      global.document = doc;
      var NexusResourceIO = require(resourceIOPath);
      global.NexusResourceIO = NexusResourceIO;
      if (withDom !== false) {
        var NexusResourceDOM = require(resourceDomPath);
        global.NexusResourceDOM = NexusResourceDOM;
      } else {
        delete global.NexusResourceDOM;
      }
      var NexusResourceKit = require(resourceKitPath);
      var fixture = createMockWebUI(fixtureOptions);
      var attached = NexusResourceKit.attach(fixture.webui);
      return { doc, attached, fixture, NexusResourceKit };
    }

    async function attachExposesResourceIOWithFullSurface() {
      var ctx = attachWithResourceIO();
      await tick(0);
      var io = ctx.attached.resourceIO;
      assert.ok(io, 'attach() must expose resourceIO');
      [
        'onImport', 'onFiles', 'onImages', 'onText',
        'pickFiles', 'pickImages', 'importDirectory', 'pickSaveDirectory',
        'saveFile', 'saveFiles', 'saveText', 'saveJSON', 'saveCanvas',
        'callActionWithResource', 'registerAdapter', 'enableDOM', 'dispose'
      ].forEach((name) => {
        assert.strictEqual(typeof io[name], 'function', 'resourceIO.' + name + ' must be a function');
      });
    }

    async function pickImagesUnwrapsEnvelopeClassifiesImagesAndFilesButNotText() {
      var item = makeFileItem({ itemId: 'item_img', name: 'photo.png', resourceRef: makeImageRef({ resourceId: 'image.photo' }) });
      var ctx = attachWithResourceIO({
        pickFilesResult: { operationId: 'op_1', result: { importId: 'import_1', source: 'pick_files', clientPoint: null, files: [item], rejected: [] } }
      });
      await tick(0);
      var io = ctx.attached.resourceIO;
      var imagesFired = [];
      var textFired = [];
      await io.onImages((event, meta) => imagesFired.push({ event, meta }));
      await io.onText((event) => textFired.push(event));
      var event = await io.pickImages({ accept: 'image/*', timeoutMs: 123 });
      assert.strictEqual(ctx.fixture.calls.pickFiles[0].timeoutMs, 123);
      assert.ok(event, 'pickImages must resolve a non-null ImportEvent');
      assert.strictEqual(event.source, 'pick_files');
      assert.strictEqual(event.files.length, 1);
      assert.strictEqual(event.images.length, 1);
      assert.ok(event.images[0].image, 'classified image entry must carry a decoded <img>');
      assert.strictEqual(event.texts.length, 0);
      assert.strictEqual(event.importId, 'import_1');
      assert.strictEqual(event.traceId, 'import_1');
      assert.strictEqual(imagesFired.length, 1, 'onImages must fire once images are present');
      assert.strictEqual(imagesFired[0].event, event);
      assert.deepStrictEqual(imagesFired[0].meta, { name: 'nexus.external_files.import', subscriptionId: null, dropped: false });
      assert.strictEqual(textFired.length, 0, 'onText must not fire when there are no text items');
      // accept option must translate into a filterGlob, never leak the mime string verbatim.
      assert.ok(ctx.fixture.calls.pickFiles[0].filterGlob.indexOf('*.png') >= 0);
    }

    async function classificationPreservesInputOrderWhenReadsFinishOutOfOrder() {
      for (var kind of ['image', 'text']) {
        var target = createFakeElement('div');
        target.setAttribute('data-nexus-import', kind === 'image' ? 'images' : 'text');
        target.setAttribute('data-nexus-import-max', '1');
        var pending = {};
        var files = ['first', 'failed', 'last'].map((name) => makeFileItem({
          itemId: name, name: name,
          resourceRef: makeImageRef({ resourceId: name, kind: kind, mime: kind === 'image' ? 'image/png' : 'text/plain' })
        }));
        var ctx = attachWithResourceIO({pickFilesResult: {operationId: 'ordered', result: {
          importId: 'ordered', source: 'pick_files', clientPoint: null, files: files, rejected: []
        }}});
        ctx.doc.__hitElement = target;
        var images = {};
        ctx.fixture.webui.resource.loadImage = ref => new Promise((resolve, reject) => {
          var image = createFakeElement('img');
          images[ref.resourceId] = image;
          pending[ref.resourceId] = {resolve: () => resolve({image, ref, meta: {}}), reject};
        });
        ctx.fixture.webui.resource.arrayBuffer = ref => new Promise((resolve, reject) => {
          var bytes = Buffer.from(ref.resourceId);
          pending[ref.resourceId] = {resolve: () => resolve(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)), reject};
        });
        var picked = ctx.attached.resourceIO.pickFiles({});
        await tick(0);
        assert.deepStrictEqual(Object.keys(pending), ['first', 'failed', 'last'], 'reads must remain concurrent');
        pending.last.resolve();
        pending.failed.reject(new Error('controlled read failure'));
        await tick(0);
        pending.first.resolve();
        var event = await picked;
        var classified = kind === 'image' ? event.images : event.texts;
        assert.deepStrictEqual(event.files.map(item => item.itemId), ['first', 'failed', 'last']);
        assert.deepStrictEqual(classified.map(entry => entry.item.itemId), ['first', 'last']);
        assert.deepStrictEqual(event.rejected.map(entry => entry.name), ['failed']);
        await tick(0);
        assert.strictEqual(target.children.length, 1);
        if (kind === 'image') { assert.strictEqual(target.children[0], images.first); }
        else { assert.strictEqual(target.children[0].textContent, 'first'); }
        ctx.attached.resourceIO.dispose();
        await tick(0);
        var receipts = ctx.fixture.calls.reportImport.flat();
        assert.deepStrictEqual(receipts.filter(record => record.receipt === 'resource_loaded').flatMap(record => record.itemIds).sort(), ['first', 'last']);
        assert.deepStrictEqual(receipts.filter(record => record.receipt === 'failed').flatMap(record => record.itemIds), ['failed']);
      }
    }

    async function pickFilesResolvesNullWhenUserCancels() {
      var ctx = attachWithResourceIO({ pickFilesResult: { operationId: 'op_2', result: { cancelled: true } } });
      await tick(0);
      var notifications = 0;
      await ctx.attached.resourceIO.onImport(() => notifications++);
      var event = await ctx.attached.resourceIO.pickFiles({ timeoutMs: 123 });
      assert.strictEqual(event, null, 'a cancelled pick must resolve null, not reject');
      assert.strictEqual(ctx.fixture.calls.pickFiles[0].filterGlob, '*');
      assert.strictEqual(ctx.fixture.calls.pickFiles[0].timeoutMs, 123);
      await ctx.attached.resourceIO.pickFiles({ accept: 'text/plain' });
      assert.strictEqual(ctx.fixture.calls.pickFiles[1].filterGlob, '*.txt;*.text');
      await ctx.attached.resourceIO.pickFiles({ accept: ['.txt', '.json'] });
      assert.strictEqual(ctx.fixture.calls.pickFiles[2].filterGlob, '*.txt;*.json');
      assert.strictEqual('multiple' in ctx.fixture.calls.pickFiles[0], false, 'omitted multiple stays omitted for backward compat');
      await ctx.attached.resourceIO.pickFiles({ accept: 'application/vnd.excalidraw+json', multiple: false });
      assert.strictEqual(ctx.fixture.calls.pickFiles[3].filterGlob, '*.excalidraw');
      assert.strictEqual(ctx.fixture.calls.pickFiles[3].multiple, false);
      await ctx.attached.resourceIO.pickImages({ multiple: false });
      assert.strictEqual(ctx.fixture.calls.pickFiles[4].filterGlob, '*.png;*.jpg;*.jpeg;*.gif;*.webp');
      assert.strictEqual(ctx.fixture.calls.pickFiles[4].multiple, false);
      await ctx.attached.resourceIO.pickFiles({ accept: ['image/vnd.radiance', 'image/hdr', 'image/x-radiance'] });
      assert.strictEqual(ctx.fixture.calls.pickFiles[5].filterGlob, '*.hdr');
      await ctx.attached.resourceIO.pickFiles({ accept: 'text/markdown' });
      assert.strictEqual(ctx.fixture.calls.pickFiles[6].filterGlob, '*.md');
      await ctx.attached.resourceIO.pickFiles({ accept: ['.png', '*/*'] });
      assert.strictEqual(ctx.fixture.calls.pickFiles[7].filterGlob, '*');
      await ctx.attached.resourceIO.pickFiles({ accept: ['*/*', '.png'] });
      assert.strictEqual(ctx.fixture.calls.pickFiles[8].filterGlob, '*');
      await ctx.attached.resourceIO.pickFiles({ accept: ['image/png', '*', 'text/plain'] });
      assert.strictEqual(ctx.fixture.calls.pickFiles[9].filterGlob, '*');
      await ctx.attached.resourceIO.pickFiles({ multiple: 'bad' });
      assert.strictEqual(ctx.fixture.calls.pickFiles[10].multiple, 'bad', 'invalid multiple passes through to host rejection');
      assert.strictEqual(notifications, 0);
    }

    async function importDirectoryCompleteFailureRemainsVisibleOnlyToOnImport() {
      var rejection = { name: 'blocked', code: 'unreadable', message: 'Directory could not be scanned.' };
      var ctx = attachWithResourceIO({
        importDirectoryResult: {
          operationId: 'op_dir_failed',
          result: {
            importId: 'import_dir_failed', source: 'import_directory', clientPoint: null,
            files: [], rejected: [rejection]
          }
        }
      });
      await tick(0);
      var imports = [];
      var files = [];
      await ctx.attached.resourceIO.onImport((event, meta) => imports.push({ event, meta }));
      await ctx.attached.resourceIO.onFiles((event) => files.push(event));

      var event = await ctx.attached.resourceIO.importDirectory({ timeoutMs: 123 });
      assert.strictEqual(ctx.fixture.calls.importDirectory[0].timeoutMs, 123);

      assert.ok(event, 'a completed directory import must resolve an ImportEvent');
      assert.deepStrictEqual(event.files, []);
      assert.deepStrictEqual(event.rejected, [rejection]);
      assert.strictEqual(imports.length, 1, 'onImport must expose a complete failure to the page');
      assert.strictEqual(imports[0].event, event, 'the listener and direct result must receive the same ImportEvent');
      assert.deepStrictEqual(imports[0].meta, { name: 'nexus.external_files.import', subscriptionId: null, dropped: false });
      assert.strictEqual(files.length, 0, 'onFiles must not report a complete failure as imported files');
    }

    async function unsupportedLowLevelMethodRejectsWithStableCode() {
      var ctx = attachWithResourceIO({ omitMethods: ['pickFiles'] });
      await tick(0);
      var result = await Promise.allSettled([ctx.attached.resourceIO.pickFiles({})]);
      assert.strictEqual(result[0].status, 'rejected');
      assert.strictEqual(result[0].reason.code, 'unsupported_feature');
      assert.strictEqual(result[0].reason.name, 'WebUIError');
    }

    async function externalFilesUnavailableMakesOnImportRejectUnsupported() {
      var ctx = attachWithResourceIO({ noExternalFiles: true });
      await tick(0);
      var result = await Promise.allSettled([ctx.attached.resourceIO.onImport(() => {})]);
      assert.strictEqual(result[0].status, 'rejected');
      assert.strictEqual(result[0].reason.code, 'unsupported_feature');
    }

    async function dropEventFallsBackToViewportCenterWhenClientPointMissing() {
      var ctx = attachWithResourceIO();
      await tick(0);
      var received = null;
      await ctx.attached.resourceIO.onImport((event) => { received = event; });
      ctx.fixture.emitImport({ importId: 'import_paste', source: 'paste', clientPoint: null, files: [], rejected: [] });
      await tick(0);
      assert.ok(received, 'onImport must fire even for an empty paste batch');
      assert.strictEqual(received.placement.fallbackReason, 'missing');
      assert.deepStrictEqual(received.point, { x: 400, y: 300 });
      assert.strictEqual(received.targetElement, null, 'no document match without a real hit-test target');
    }

    async function subscriptionsPreserveMetadataAcrossReadsAndListeners() {
      var ctx = attachWithResourceIO();
      ctx.fixture.webui.resource.loadImage = ref => Promise.resolve({ image: {}, ref });
      var io = ctx.attached.resourceIO;
      var kinds = ['onImport', 'onFiles', 'onImages', 'onText'];
      await io.onImport((event, meta) => { meta.subscriptionId = 'changed by listener'; });
      var seen = [];
      await Promise.all(kinds.map(kind => io[kind]((event, meta) => seen.push({ kind, meta }))));
      var files = [makeFileItem(), makeFileItem({ itemId: 'text', name: 'a.txt', resourceRef: {
        kind: 'text', resourceId: 'text', mime: 'text/plain', byteLength: 14, revision: 1
      } })];
      for (var dropped of [false, true]) {
        var expected = { name: 'nexus.external_files.import', subscriptionId: 'host-imports-' + dropped, dropped };
        var emitted = { ...expected };
        ctx.fixture.emitImport({ importId: 'import-' + dropped, source: 'drop', files, rejected: [] }, emitted);
        emitted.subscriptionId = 'changed by bridge peer';
        await tick(0);
        assert.deepStrictEqual(seen.splice(0), kinds.map(kind => ({ kind, meta: expected })));
      }
      io.dispose();
    }

    async function saveFileRunsPickUploadCommitAndReturnsResult() {
      var ctx = attachWithResourceIO({
        pickSaveTargetResult: { operationId: 'op_s1', result: { destinationRef: { destinationId: 'dest_1', kind: 'file' } } }
      });
      await tick(0);
      var result = await ctx.attached.resourceIO.saveFile(Buffer.from([1, 2, 3]), {
        name: 'out.png', mime: 'image/png', timeoutMs: 123, retryAttempts: 3
      });
      assert.deepStrictEqual(result, { ok: true, cancelled: false, fileName: 'out.png', byteLength: 4, code: null, message: 'saved' });
      assert.strictEqual(ctx.fixture.calls.upload[0].options.mime, 'image/png');
      assert.strictEqual(ctx.fixture.calls.pickSaveTarget[0].filterGlob, '*');
      assert.strictEqual(ctx.fixture.calls.commitSaveResource[0].destinationId, 'dest_1');
      assert.strictEqual(ctx.fixture.calls.commitSaveResource[0].resourceId, 'upload_1');
      assert.strictEqual(ctx.fixture.calls.pickSaveTarget[0].timeoutMs, 123);
      assert.strictEqual(ctx.fixture.calls.upload[0].options.timeoutMs, 123);
      assert.deepStrictEqual(ctx.fixture.calls.commitRequestOptions[0], { timeoutMs: 123 });
    }

    async function saveFileResolvesCancelledResultInsteadOfRejecting() {
      var ctx = attachWithResourceIO({ pickSaveTargetResult: { operationId: 'op_s2', result: { cancelled: true } } });
      await tick(0);
      var result = await ctx.attached.resourceIO.saveFile(Buffer.from([1]), {});
      assert.deepStrictEqual(result, { ok: false, cancelled: true, fileName: null, byteLength: null, code: null, message: 'cancelled' });
      assert.strictEqual(ctx.fixture.calls.upload.length, 0, 'must not upload after a cancelled save-target pick');
    }

    async function saveFilesUploadsEachItemAndCommitsAsBatch() {
      var ctx = attachWithResourceIO({
        pickSaveDirectoryResult: { operationId: 'op_s3', result: { destinationRef: { destinationId: 'dest_dir', kind: 'directory' } } }
      });
      await tick(0);
      await ctx.attached.resourceIO.pickSaveDirectory({ timeoutMs: 456 });
      var results = await ctx.attached.resourceIO.saveFiles([
        { bytes: Buffer.from([1]), mime: 'text/plain', name: 'a.txt' },
        { bytes: Buffer.from([2]), mime: 'text/plain', name: 'b.txt' }
      ], { timeoutMs: 123 });
      assert.strictEqual(results.length, 2);
      assert.ok(results.every((entry) => entry.ok === true));
      assert.strictEqual(ctx.fixture.calls.upload.length, 2);
      assert.strictEqual(ctx.fixture.calls.commitSaveResources[0].items.length, 2);
      assert.strictEqual(ctx.fixture.calls.commitSaveResources[0].items[0].destinationId, 'dest_dir');
      assert.deepStrictEqual(ctx.fixture.calls.pickSaveDirectory.map((pick) => pick.timeoutMs), [456, 123]);
      assert.deepStrictEqual(ctx.fixture.calls.upload.map((upload) => upload.options.timeoutMs), [123, 123]);
      assert.deepStrictEqual(ctx.fixture.calls.commitRequestOptions[0], { timeoutMs: 123 });
    }

    async function saveWrappersKeepTheRequestBudget() {
      var ctx = attachWithResourceIO({
        pickSaveTargetResult: { operationId: 'wrapped', result: { destinationRef: { destinationId: 'dest', kind: 'file' } } }
      });
      var io = ctx.attached.resourceIO;
      await io.saveText('text', { timeoutMs: 123 });
      await io.saveJSON({ data: 1 }, { timeoutMs: 456 });
      await io.saveCanvas({ toBlob(callback) { callback(Buffer.from([1])); } }, { timeoutMs: 789 });
      assert.deepStrictEqual(ctx.fixture.calls.pickSaveTarget.map((pick) => pick.timeoutMs), [123, 456, 789]);
      assert.deepStrictEqual(ctx.fixture.calls.upload.map((upload) => upload.options.timeoutMs), [123, 456, 789]);
      assert.deepStrictEqual(ctx.fixture.calls.commitRequestOptions.map((request) => request.timeoutMs), [123, 456, 789]);
    }

    async function reportImportBatchesTwoEventsIntoOneDebouncedCall() {
      var itemA = makeFileItem({ itemId: 'item_a', resourceRef: makeImageRef({ resourceId: 'image.a' }) });
      var itemB = makeFileItem({ itemId: 'item_b', resourceRef: makeImageRef({ resourceId: 'image.b' }) });
      var ctx = attachWithResourceIO();
      await tick(0);
      await ctx.attached.resourceIO.onImport(() => {});
      ctx.fixture.emitImport({ importId: 'import_a', source: 'drop', clientPoint: null, files: [itemA], rejected: [] });
      ctx.fixture.emitImport({ importId: 'import_b', source: 'drop', clientPoint: null, files: [itemB], rejected: [] });
      assert.strictEqual(ctx.fixture.calls.reportImport.length, 0, 'reportImport must be debounced, not sent immediately');
      await tick(150);
      assert.strictEqual(ctx.fixture.calls.reportImport.length, 1, 'two events within the debounce window must coalesce into one call');
      var batch = ctx.fixture.calls.reportImport[0];
      assert.strictEqual(batch.length, 2);
      assert.strictEqual(batch[0].traceId, batch[0].importId, 'traceId defaults to importId');
      assert.deepStrictEqual(batch.map((record) => record.receipt), ['resource_loaded', 'resource_loaded']);
    }

    async function binaryImportDoesNotAcknowledgeUnreadBytes() {
      var binaryRef = {
        resourceId: 'binary.archive', kind: 'binary', mime: 'application/octet-stream', byteLength: 4, revision: 1
      };
      var item = makeFileItem({ itemId: 'item_binary', name: 'archive.zip', resourceRef: binaryRef });
      var ctx = attachWithResourceIO();
      await tick(0);
      var received = null;
      await ctx.attached.resourceIO.onImport((event) => { received = event; });
      ctx.fixture.emitImport({
        importId: 'import_binary', source: 'drop', clientPoint: null, files: [item], rejected: []
      });
      await tick(150);
      assert.ok(received, 'binary metadata must still be delivered to the page');
      assert.strictEqual(received.binaries.length, 1);
      assert.strictEqual(ctx.fixture.calls.reportImport.length, 0, 'unread binary bytes must remain leased');
    }

    async function disposeReleasesSubscriptionAndStopsFutureDelivery() {
      var ctx = attachWithResourceIO();
      await tick(0);
      var calls = 0;
      await ctx.attached.resourceIO.onImport(() => { calls += 1; });
      ctx.fixture.emitImport({ importId: 'import_before', source: 'drop', clientPoint: null, files: [], rejected: [] });
      await tick(0);
      assert.strictEqual(calls, 1);
      ctx.attached.resourceIO.dispose();
      ctx.fixture.emitImport({ importId: 'import_after', source: 'drop', clientPoint: null, files: [], rejected: [] });
      await tick(0);
      assert.strictEqual(calls, 1, 'listeners must not fire again after dispose');
    }

    function adapterTestPage() {
      const options = {};
      const ctx = attachWithResourceIO(options);
      const io = ctx.attached.resourceIO;
      ctx.doc.__hitElement = createFakeElement('canvas');
      function pick(name, instance = io) {
        options.pickFilesResult = {
          operationId: 'op-' + name, result: {importId: 'pick-' + name, files: [makeFileItem({name})]}
        };
        return instance.pickFiles();
      }
      return {io, pick, doc: ctx.doc, attach: () => ctx.NexusResourceKit.attach(ctx.fixture.webui).resourceIO};
    }

    async function adapterCleanupBelongsToOneRegistration() {
      const {io, pick} = adapterTestPage();
      const cleaned = [], imports = [];
      const register = (id, name, priority, cleanup) => io.registerAdapter({
        id, priority, canHandle: () => true,
        import(ctx) { imports.push([name, ctx.importEvent.files[0].name]); },
        dispose() { cleaned.push(name); if (cleanup) { cleanup(); } }
      });
      const old = await register('tool', 'old', 60, () => {
        if (cleaned.length === 1) { old.unregister(); }
      });
      const neighbor = await register('other', 'neighbor', 50);
      const current = await register('tool', 'new', 60, () => { throw new Error('cleanup failed'); });
      old.unregister(); old.unregister();
      assert.deepStrictEqual(cleaned, ['old']);
      await pick('first.png');
      current.unregister(); current.unregister();
      await pick('second.png');
      assert.deepStrictEqual(imports, [['new', 'first.png'], ['neighbor', 'second.png']]);
      io.dispose(); io.dispose();
      neighbor.unregister(); current.unregister();
      assert.deepStrictEqual(cleaned, ['old', 'new', 'neighbor']);
    }

    async function registrationInsideCleanupHonorsTheLatestReplacement() {
      const {io, pick, doc} = adapterTestPage();
      const cleaned = [], imports = [];
      const register = (name, cleanup) => io.registerAdapter({
        id: 'tool', canHandle: () => true, import: () => imports.push(name),
        dispose() { cleaned.push(name); if (cleanup) { cleanup(); } }
      });
      let newest, late;
      const first = await register('first', () => {
        newest = register('last', () => { late = register('during shutdown'); });
      });
      const middle = await register('middle');
      first.unregister(); middle.unregister();
      await pick('last.png');
      assert.deepStrictEqual(imports, ['last']);
      assert.deepStrictEqual(cleaned, ['first', 'middle']);
      io.dispose();
      (await newest).unregister();
      await assert.rejects(late, { code: 'cancelled' });
      assert.deepStrictEqual(cleaned, ['first', 'middle', 'last']);
      assert.strictEqual(await io.enableDOM(), false);
      assert.strictEqual(doc.listenerCount('click'), 0);
    }

    async function retiredAdaptersCannotClaimAnImport() {
      for (const action of ['withdraw-yes', 'withdraw-no', 'replace', 'close']) {
        const {io, pick} = adapterTestPage();
        const handled = [];
        const add = (id, name, priority, canHandle) => io.registerAdapter({
          id, priority, canHandle, import() { handled.push(name); }
        });
        const first = await add('tool', 'retired', 60, () => {
          if (action === 'close') { io.dispose(); }
          else if (action === 'replace') { add('tool', 'new', 60, () => true); }
          else { first.unregister(); }
          return action !== 'withdraw-no';
        });
        await add('other', 'neighbor', 50, () => true);
        await pick('one.png');
        assert.deepStrictEqual(handled, action === 'close' ? [] : ['neighbor']);
        if (action === 'replace') {
          await pick('two.png');
          assert.deepStrictEqual(handled, ['neighbor', 'new']);
        }
        io.dispose();
      }
    }

    async function cleanupCanAttachAFreshInstance() {
      const {io, pick, attach, doc} = adapterTestPage();
      const handled = [];
      let fresh, registered;
      await io.registerAdapter({
        id: 'tool', canHandle: () => true, import() {},
        dispose() {
          fresh = attach();
          registered = fresh.registerAdapter({
            id: 'tool', canHandle: () => true, import() { handled.push('fresh'); },
            dispose() { return Promise.reject(new Error('asynchronous cleanup failure')); }
          });
        }
      });
      io.dispose();
      await registered;
      assert.notStrictEqual(fresh, io);
      assert.strictEqual(attach(), fresh);
      assert.strictEqual(doc.listenerCount('click'), 1);
      await pick('current.png', fresh);
      assert.deepStrictEqual(handled, ['fresh']);
      fresh.dispose(); await tick(0);
      assert.strictEqual(doc.listenerCount('click'), 0);
      assert.ok(global.__nexusHostMessageDiagnostics.messages.some(m => m.kind === 'resource_io_adapter_dispose_failed'));
    }

    async function multipleAttachesOnSameWebUIDoNotDoubleBindGlobalClickListener() {
      resetGlobals();
      var doc = createFakeDocument();
      global.document = doc;
      global.NexusResourceIO = require(resourceIOPath);
      global.NexusResourceDOM = require(resourceDomPath);
      var NexusResourceKit = require(resourceKitPath);
      var fixture = createMockWebUI();
      var first = NexusResourceKit.attach(fixture.webui);
      await tick(0);
      var boundAfterFirst = doc.listenerCount('click');
      var second = NexusResourceKit.attach(fixture.webui);
      await tick(0);
      assert.strictEqual(boundAfterFirst, 1, 'the first attach() must bind exactly one delegated click listener');
      assert.strictEqual(doc.listenerCount('click'), 1, 'a second attach() on the same webui must not bind a second listener');
      assert.strictEqual(first.resourceIO, second.resourceIO, 'a second attach() must reuse the same resourceIO instance');
    }

    async function domDefaultAdapterRendersImagesIntoMarkedTargetOnHitTestedDrop() {
      var item = makeFileItem({ itemId: 'item_hit', resourceRef: makeImageRef({ resourceId: 'image.hit' }) });
      var ctx = attachWithResourceIO({
        pickFilesResult: { operationId: 'op_x', result: { cancelled: true } }
      });
      await tick(0);
      var target = createFakeElement('div');
      target.setAttribute('data-nexus-import', 'images');
      ctx.doc.__hitElement = target;
      await ctx.attached.resourceIO.onImport(() => {});
      ctx.fixture.emitImport({ importId: 'import_hit', source: 'drop', clientPoint: { x: 10, y: 10 }, files: [item], rejected: [] });
      // deliver()'s DOM dispatch is fire-and-forget (not returned to the
      // caller), and image classification itself hops through the mocked
      // Image's own setTimeout(0) onload -- a longer wait avoids racing that
      // macrotask the way a bare tick(0) would.
      await tick(20);
      assert.strictEqual(target.children.length, 1, 'one <img>-like node must be appended into the marked drop target');
    }

    async function canvasAdapterDrawsImageAtLocalPointOnCanvasTarget() {
      var item = makeFileItem({ itemId: 'item_canvas', resourceRef: makeImageRef({ resourceId: 'image.canvas' }) });
      var ctx = attachWithResourceIO();
      await tick(0);
      var canvas = createFakeElement('canvas');
      canvas.width = 200;
      canvas.height = 200;
      ctx.doc.__hitElement = canvas;
      await ctx.attached.resourceIO.onImport(() => {});
      ctx.fixture.emitImport({ importId: 'import_canvas', source: 'drop', clientPoint: { x: 50, y: 50 }, files: [item], rejected: [] });
      await tick(20);
      assert.strictEqual(canvas.__drawImageCalls.length, 1, 'the canvas adapter must draw the imported image via drawImage');
    }

    async function svgBinaryRendersAsImgViaDataUrlWithoutHtmlStringWrites() {
      var svgRef = { resourceId: 'svg.1', kind: 'binary', mime: 'image/svg+xml', byteLength: 20, revision: 1 };
      var item = makeFileItem({ itemId: 'item_svg', name: 'icon.svg', resourceRef: svgRef });
      var svgBytes = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg"></svg>', 'utf8');
      var ctx = attachWithResourceIO({
        arrayBufferFor: { 'svg.1': svgBytes.buffer.slice(svgBytes.byteOffset, svgBytes.byteOffset + svgBytes.byteLength) }
      });
      await tick(0);
      var htmlWriteAttempts = [];
      function rejectHtmlWrite(method) {
        htmlWriteAttempts.push(method);
        throw new Error('SVG must not be rendered using ' + method);
      }
      function guardHtmlWrites(element) {
        Object.defineProperties(element, {
          innerHTML: { set() { rejectHtmlWrite('innerHTML'); } },
          outerHTML: { set() { rejectHtmlWrite('outerHTML'); } }
        });
        element.insertAdjacentHTML = () => rejectHtmlWrite('insertAdjacentHTML');
        return element;
      }
      ctx.doc.createElement = (tag) => guardHtmlWrites(createFakeElement(tag));
      global.Image = class GuardedImage extends global.Image {
        constructor() {
          super();
          guardHtmlWrites(this);
        }
      };
      var target = ctx.doc.createElement('div');
      target.setAttribute('data-nexus-import', 'images');
      ctx.doc.__hitElement = target;
      await ctx.attached.resourceIO.onImport(() => {});
      ctx.fixture.emitImport({ importId: 'import_svg', source: 'drop', clientPoint: { x: 5, y: 5 }, files: [item], rejected: [] });
      await tick(20);
      // The import dispatcher records rejected DOM work without rethrowing it.
      assert.strictEqual(htmlWriteAttempts.length, 0, 'Forbidden SVG HTML writes: ' + htmlWriteAttempts.join(', '));
      assert.strictEqual(target.children.length, 1);
      assert.ok(String(target.children[0].src || '').startsWith('data:image/svg+xml;base64,'));
    }

    async function pickTriggerWithExplicitTargetRendersWithoutRequiringItsOwnMarker() {
      var item = makeFileItem({ itemId: 'item_pick', resourceRef: makeImageRef({ resourceId: 'image.pick' }) });
      var target = createFakeElement('div');
      target.setAttribute('id', 'preview');
      var trigger = createFakeElement('button');
      trigger.setAttribute('data-nexus-pick', 'images');
      trigger.setAttribute('data-nexus-target', '#preview');
      var ctx = attachWithResourceIO({
        pickFilesResult: { operationId: 'op_pick_click', result: { importId: 'import_pick', source: 'pick_files', clientPoint: null, files: [item], rejected: [] } }
      }, true, { preview: target, trigger: trigger });
      await tick(0);
      ctx.doc.dispatchClick(trigger);
      // Click delegation is fire-and-forget from the listener's perspective,
      // and pickImages() itself hops through the mocked Image's setTimeout(0)
      // onload while classifying the picked file -- see the DOM-dispatch
      // tests above for the same reasoning.
      await tick(20);
      assert.strictEqual(target.children.length, 1, 'the pick trigger must render its result into the explicit data-nexus-target');
      assert.strictEqual(ctx.fixture.calls.pickFiles.length, 1);
    }

    async function explicitPickHasOneDestination() {
      for (var kind of ['files', 'directory', 'images', 'canvas']) {
        for (var center of ['none', 'same', 'other', 'missing']) {
          var target = createFakeElement(kind === 'canvas' ? 'canvas' : 'div');
          target.setAttribute('id', 'chosen');
          target.setAttribute('data-nexus-import', kind === 'images' ? 'images' : 'files');
          var other = createFakeElement('div');
          other.setAttribute('data-nexus-import', 'files');
          var trigger = createFakeElement('button');
          trigger.setAttribute('data-nexus-pick', kind === 'canvas' ? 'images' : kind);
          trigger.setAttribute('data-nexus-target', center === 'missing' ? '#missing' : '#chosen');
          trigger.setAttribute('data-nexus-import-mode', 'append');
          var item = makeFileItem({ resourceRef: kind === 'files' || kind === 'directory'
            ? { resourceId: 'binary.pick', kind: 'binary', mime: 'application/octet-stream', byteLength: 10, revision: 1 }
            : makeImageRef() });
          var result = { operationId: 'op_unique', result: {
            importId: 'unique', source: kind === 'directory' ? 'import_directory' : 'pick_files',
            clientPoint: null, files: [item], rejected: []
          } };
          var ctx = attachWithResourceIO({ pickFilesResult: result, importDirectoryResult: result }, true, { chosen: target });
          ctx.doc.__hitElement = center === 'same' ? target : center === 'none' ? null : other;
          var notifications = [];
          var fileNotifications = [];
          await ctx.attached.resourceIO.onImport((event, meta) => notifications.push({ event, meta }));
          await ctx.attached.resourceIO.onFiles((event, meta) => fileNotifications.push(meta));
          ctx.doc.dispatchClick(trigger);
          await tick(20);
          var expected = center === 'missing' ? 0 : 1;
          assert.strictEqual(kind === 'canvas' ? (target.__drawImageCalls || []).length : target.children.length,
            expected, kind + '/' + center + ': chosen target writes');
          assert.strictEqual(other.children.length, 0, kind + '/' + center + ': unrelated target untouched');
          assert.strictEqual(notifications.length, 1);
          assert.strictEqual(fileNotifications.length, 1);
          assert.strictEqual(notifications[0].event.targetElement, ctx.doc.__hitElement);
          assert.deepStrictEqual(notifications[0].meta, { name: 'nexus.external_files.import', subscriptionId: null, dropped: false });
          assert.deepStrictEqual(fileNotifications[0], notifications[0].meta);
          assert.strictEqual(ctx.fixture.calls.pickFiles.length + ctx.fixture.calls.importDirectory.length, 1);
          ctx.doc.__hitElement = other;
          var automaticTrigger = createFakeElement('button');
          automaticTrigger.setAttribute('data-nexus-pick', 'files');
          ctx.doc.dispatchClick(automaticTrigger);
          await tick(20);
          assert.strictEqual(other.children.length, 1, 'untargeted button retains automatic dispatch');
          await ctx.attached.resourceIO.pickFiles({});
          await tick(20);
          assert.strictEqual(other.children.length, 2, 'programmatic pick retains automatic dispatch');
          assert.strictEqual(notifications.length, 3);
          assert.strictEqual(notifications[2].event.targetElement, other);
          assert.deepStrictEqual(notifications[2].meta, notifications[0].meta);
          ctx.attached.resourceIO.dispose();
        }
      }
    }

    async function explicitPickResolvesCurrentTargetAfterNotifications() {
      for (var timing of ['dialog', 'notification']) {
        var original = createFakeElement('div');
        original.setAttribute('id', 'chosen');
        var replacement = createFakeElement('div');
        replacement.setAttribute('id', 'chosen');
        var targets = { chosen: original };
        var finishPick;
        var pending = new Promise((resolve) => { finishPick = resolve; });
        var ctx = attachWithResourceIO({ resourceOverrides: { pickFiles() { return pending; } } }, true, targets);
        await ctx.attached.resourceIO.onImport(() => {
          if (timing === 'notification') { targets.chosen = replacement; }
        });
        var trigger = createFakeElement('button');
        trigger.setAttribute('data-nexus-pick', 'files');
        trigger.setAttribute('data-nexus-target', '#chosen');
        ctx.doc.dispatchClick(trigger);
        if (timing === 'dialog') { targets.chosen = replacement; }
        finishPick({ operationId: 'delayed', result: {
          importId: 'delayed', source: 'pick_files', clientPoint: null,
          files: [makeFileItem()], rejected: []
        } });
        await tick(20);
        assert.strictEqual(original.children.length, 0, timing + ': old element is untouched');
        assert.strictEqual(replacement.children.length, 1, timing + ': current target receives one write');
        ctx.attached.resourceIO.dispose();
      }
    }

    async function registerAdapterAndEnableDOMRejectUnsupportedWithoutDomModule() {
      var ctx = attachWithResourceIO({}, false);
      await tick(0);
      var io = ctx.attached.resourceIO;
      var adapterResult = await Promise.allSettled([io.registerAdapter({ id: 'x', canHandle: () => true, import: () => {} })]);
      var domResult = await Promise.allSettled([io.enableDOM({})]);
      assert.strictEqual(adapterResult[0].status, 'rejected');
      assert.strictEqual(adapterResult[0].reason.code, 'unsupported_feature');
      assert.strictEqual(domResult[0].status, 'rejected');
      assert.strictEqual(domResult[0].reason.code, 'unsupported_feature');
    }

    async function enableDOMTearsDownAndRebindsClickDelegation() {
      var ctx = attachWithResourceIO();
      await tick(0);
      assert.strictEqual(ctx.doc.listenerCount('click'), 1);
      await ctx.attached.resourceIO.enableDOM({ enabled: false });
      assert.strictEqual(ctx.doc.listenerCount('click'), 0, 'enableDOM({enabled:false}) must tear down the click listener');
      await ctx.attached.resourceIO.enableDOM({});
      assert.strictEqual(ctx.doc.listenerCount('click'), 1, 'enableDOM() must be able to rebind after being disabled');
    }

    async function imagePickButtonsAndDirectCallsShareDefaultImageFilter() {
      var expectedImageGlob = '*.png;*.jpg;*.jpeg;*.gif;*.webp';
      var gallery = createFakeElement('div');
      gallery.setAttribute('id', 'gallery');
      var untargeted = createFakeElement('button');
      untargeted.setAttribute('data-nexus-pick', 'images');
      var targeted = createFakeElement('button');
      targeted.setAttribute('data-nexus-pick', 'images');
      targeted.setAttribute('data-nexus-target', '#gallery');
      var explicitAccept = createFakeElement('button');
      explicitAccept.setAttribute('data-nexus-pick', 'images');
      explicitAccept.setAttribute('data-nexus-accept', '.png,.webp');
      explicitAccept.setAttribute('data-nexus-target', '#gallery');
      var explicitWildcard = createFakeElement('button');
      explicitWildcard.setAttribute('data-nexus-pick', 'images');
      explicitWildcard.setAttribute('data-nexus-accept', '*/*');
      var filesBtn = createFakeElement('button');
      filesBtn.setAttribute('data-nexus-pick', 'FILES');
      var ctx = attachWithResourceIO({
        pickFilesResult: { operationId: 'op_accept', result: { cancelled: true } }
      }, true, { gallery: gallery });
      await tick(0);

      ctx.doc.dispatchClick(untargeted);
      ctx.doc.dispatchClick(targeted);
      await ctx.attached.resourceIO.pickImages();
      await ctx.attached.resourceIO.pickImages({ accept: null });
      await ctx.attached.resourceIO.pickImages({ accept: '   ' });
      await ctx.attached.resourceIO.pickImages({ accept: [] });
      ctx.doc.dispatchClick(explicitAccept);
      ctx.doc.dispatchClick(explicitWildcard);
      ctx.doc.dispatchClick(filesBtn);
      await tick(20);

      var globs = ctx.fixture.calls.pickFiles.map((call) => call.filterGlob);
      assert.deepStrictEqual(globs, [
        expectedImageGlob,
        expectedImageGlob,
        expectedImageGlob,
        expectedImageGlob,
        expectedImageGlob,
        expectedImageGlob,
        '*.png;*.webp',
        '*',
        '*'
      ]);
      ctx.attached.resourceIO.dispose();
    }

    async function scaledSmallCanvasFallsBackToPixelCenterWhileDropAndCustomAdapterKeepPoint() {
      var item = makeFileItem({ itemId: 'item_small_canvas', resourceRef: makeImageRef({ resourceId: 'image.small' }) });
      var canvas = createFakeElement('canvas');
      canvas.setAttribute('id', 'small');
      canvas.width = 400;
      canvas.height = 320;
      canvas.getBoundingClientRect = () => ({ left: 20, top: 20, width: 100, height: 80 });
      var trigger = createFakeElement('button');
      trigger.setAttribute('data-nexus-pick', 'images');
      trigger.setAttribute('data-nexus-target', '#small');
      var ctx = attachWithResourceIO({
        pickFilesResult: { operationId: 'op_small', result: { importId: 'small', source: 'pick_files', clientPoint: null, files: [item], rejected: [] } }
      }, true, { small: canvas });
      global.innerWidth = 1200;
      global.innerHeight = 800;
      await tick(0);

      ctx.doc.dispatchClick(trigger);
      await tick(20);
      assert.strictEqual(canvas.__drawImageCalls.length, 1);
      assert.strictEqual(canvas.__drawImageCalls[0].x, 198, 'out-of-bounds viewport center must fall back to canvas pixel center X');
      assert.strictEqual(canvas.__drawImageCalls[0].y, 158, 'out-of-bounds viewport center must fall back to canvas pixel center Y');

      ctx.doc.__hitElement = canvas;
      await ctx.attached.resourceIO.onImport(() => {});
      ctx.fixture.emitImport({ importId: 'drop_inside', source: 'drop', clientPoint: { x: 45, y: 40 }, files: [item], rejected: [] });
      await tick(20);
      assert.strictEqual(canvas.__drawImageCalls.length, 2);
      assert.strictEqual(canvas.__drawImageCalls[1].x, 98, 'in-bounds drop must preserve mapped canvas X');
      assert.strictEqual(canvas.__drawImageCalls[1].y, 78, 'in-bounds drop must preserve mapped canvas Y');

      var customLocal = null;
      await ctx.attached.resourceIO.registerAdapter({
        id: 'custom.small.canvas',
        priority: 50,
        canHandle(adapterCtx) { return adapterCtx.element === canvas; },
        import(adapterCtx) { customLocal = adapterCtx.localPoint(canvas); }
      });
      ctx.fixture.emitImport({ importId: 'paste_custom', source: 'paste_image', clientPoint: null, files: [item], rejected: [] });
      await tick(20);
      assert.deepStrictEqual(customLocal, { x: 2320, y: 1520 }, 'custom adapters must still receive raw localPoint');
      ctx.attached.resourceIO.dispose();
    }

    async function targetedPickHonorsButtonOverrideThenTargetThenKindAndStaysOnBuiltinImporter() {
      var imgItem = makeFileItem({ itemId: 'item_img', resourceRef: makeImageRef({ resourceId: 'image.replace' }) });
      var txtRef = { resourceId: 'text.1', kind: 'text', mime: 'text/plain', byteLength: 5, revision: 1 };
      var txtItem = makeFileItem({ itemId: 'item_txt', name: 'note.txt', resourceRef: txtRef });
      var gallery = createFakeElement('div');
      gallery.setAttribute('id', 'gallery');
      gallery.setAttribute('data-nexus-import', 'images');
      gallery.setAttribute('data-nexus-import-mode', 'replace');
      var oldImg = createFakeElement('img');
      oldImg.setAttribute('id', 'old');
      gallery.appendChild(oldImg);

      var notes = createFakeElement('div');
      notes.setAttribute('id', 'notes');
      notes.setAttribute('data-nexus-import', 'text');

      var defaultBtn = createFakeElement('button');
      defaultBtn.setAttribute('data-nexus-pick', 'images');
      defaultBtn.setAttribute('data-nexus-target', '#gallery');

      var appendBtn = createFakeElement('button');
      appendBtn.setAttribute('data-nexus-pick', 'images');
      appendBtn.setAttribute('data-nexus-import-mode', 'append');
      appendBtn.setAttribute('data-nexus-target', '#gallery');

      var textBtn = createFakeElement('button');
      textBtn.setAttribute('data-nexus-pick', 'files');
      textBtn.setAttribute('data-nexus-target', '#notes');

      var pickIndex = 0;
      var pickResults = [
        { operationId: 'op_1', result: { importId: 'r1', source: 'pick_files', clientPoint: null, files: [imgItem], rejected: [] } },
        { operationId: 'op_2', result: { importId: 'r2', source: 'pick_files', clientPoint: null, files: [imgItem], rejected: [] } },
        { operationId: 'op_3', result: { importId: 'r3', source: 'pick_files', clientPoint: null, files: [txtItem], rejected: [] } }
      ];
      var ctx = attachWithResourceIO({
        arrayBufferFor: { 'text.1': Buffer.from('hello', 'utf8') },
        resourceOverrides: {
          pickFiles() { return Promise.resolve(pickResults[pickIndex++]); }
        }
      }, true, { gallery: gallery, notes: notes });
      await tick(0);

      var customCalls = 0;
      await ctx.attached.resourceIO.registerAdapter({
        id: 'custom.never.targeted',
        priority: 50,
        canHandle() { return true; },
        import() { customCalls += 1; }
      });

      ctx.doc.dispatchClick(defaultBtn);
      await tick(20);
      assert.strictEqual(gallery.children.length, 1, 'omitted button mode must inherit target replace mode');
      assert.notStrictEqual(gallery.children[0], oldImg, 'target replace mode must remove old gallery child');
      assert.strictEqual(customCalls, 0, 'targeted pick button must stay on built-in importer');

      var replacedImg = gallery.children[0];
      ctx.doc.dispatchClick(appendBtn);
      await tick(20);
      assert.strictEqual(gallery.children.length, 2, 'explicit button append mode must override target replace mode');
      assert.strictEqual(gallery.children[0], replacedImg);

      ctx.doc.dispatchClick(textBtn);
      await tick(20);
      assert.strictEqual(notes.children.length, 1, 'target text mode must take precedence over pick="files"');
      assert.strictEqual(notes.children[0].tagName, 'PRE');
      assert.strictEqual(notes.children[0].textContent, 'hello');
      ctx.attached.resourceIO.dispose();
    }

    async function eventOnlyModesSkipBuiltinRenderingForCanvasAndContainers() {
      var item = makeFileItem({ itemId: 'item_evt', resourceRef: makeImageRef({ resourceId: 'image.evt' }) });
      for (var attrName of ['data-nexus-import', 'data-nexus-import-mode']) {
        for (var tag of ['canvas', 'div']) {
          var target = createFakeElement(tag);
          target.setAttribute('id', 'evt_target');
          target.width = 200;
          target.height = 200;
          if (attrName === 'data-nexus-import-mode' && tag === 'div') {
            target.setAttribute('data-nexus-import', 'images');
          }
          target.setAttribute(attrName, 'event');
          var trigger = createFakeElement('button');
          trigger.setAttribute('data-nexus-pick', 'images');
          trigger.setAttribute('data-nexus-target', '#evt_target');
          var ctx = attachWithResourceIO({
            pickFilesResult: { operationId: 'op_evt', result: { importId: 'evt_pick', source: 'pick_files', clientPoint: null, files: [item], rejected: [] } }
          }, true, { evt_target: target });
          await tick(0);
          var seen = 0;
          await ctx.attached.resourceIO.onImport(() => { seen += 1; });

          ctx.doc.__hitElement = target;
          ctx.fixture.emitImport({ importId: 'evt_drop', source: 'drop', clientPoint: { x: 20, y: 20 }, files: [item], rejected: [] });
          await tick(20);
          ctx.doc.dispatchClick(trigger);
          await tick(20);

          assert.strictEqual(seen, 2, tag + '/' + attrName + ': onImport must fire for drop and pick');
          assert.strictEqual((target.__drawImageCalls || []).length, 0, tag + '/' + attrName + ': canvas must not draw');
          assert.strictEqual(target.children.length, 0, tag + '/' + attrName + ': container must not render DOM nodes');
          ctx.attached.resourceIO.dispose();
        }
      }

      var bareCanvas = createFakeElement('canvas');
      bareCanvas.setAttribute('id', 'bare');
      bareCanvas.width = 200;
      bareCanvas.height = 200;
      var btnEvt = createFakeElement('button');
      btnEvt.setAttribute('data-nexus-pick', 'IMAGES');
      btnEvt.setAttribute('data-nexus-import-mode', 'EVENT');
      btnEvt.setAttribute('data-nexus-target', '#bare');
      var ctx2 = attachWithResourceIO({
        pickFilesResult: { operationId: 'op_btn_evt', result: { importId: 'btn_evt', source: 'pick_files', clientPoint: null, files: [item], rejected: [] } }
      }, true, { bare: bareCanvas });
      await tick(0);
      ctx2.doc.dispatchClick(btnEvt);
      await tick(20);
      assert.strictEqual((bareCanvas.__drawImageCalls || []).length, 0, 'explicit event mode on button must skip canvas drawing');
      ctx2.attached.resourceIO.dispose();
    }

    async function declarativeSaveShowsVisibleFailureOnceAndStaysSilentOnCancel() {
      var textSource = createFakeElement('textarea');
      textSource.setAttribute('id', 'notes');
      textSource.value = 'draft';
      var badJson = createFakeElement('div');
      badJson.setAttribute('id', 'badjson');
      badJson.textContent = '{invalid';
      var brokenImg = createFakeElement('img');
      brokenImg.setAttribute('id', 'brokenimg');
      brokenImg.complete = true;
      brokenImg.naturalWidth = 0;
      brokenImg.naturalHeight = 0;
      var throwingImg = createFakeElement('img');
      throwingImg.setAttribute('id', 'throwimg');
      throwingImg.complete = true;
      throwingImg.naturalWidth = 10;
      throwingImg.naturalHeight = 10;

      var conflictBtn = createFakeElement('button');
      conflictBtn.setAttribute('data-nexus-save', 'text');
      conflictBtn.setAttribute('data-nexus-source', '#notes');
      conflictBtn.setAttribute('data-nexus-name', 'existing.txt');

      var brokenImgBtn = createFakeElement('button');
      brokenImgBtn.setAttribute('data-nexus-save', 'image');
      brokenImgBtn.setAttribute('data-nexus-source', '#brokenimg');

      var throwImgBtn = createFakeElement('button');
      throwImgBtn.setAttribute('data-nexus-save', 'image');
      throwImgBtn.setAttribute('data-nexus-source', '#throwimg');

      var badJsonBtn = createFakeElement('button');
      badJsonBtn.setAttribute('data-nexus-save', 'json');
      badJsonBtn.setAttribute('data-nexus-source', '#badjson');

      var badSelBtn = createFakeElement('button');
      badSelBtn.setAttribute('data-nexus-save', 'text');
      badSelBtn.setAttribute('data-nexus-source', '#broken[broken');

      var saveBehavior = 'conflict';
      var ctx = attachWithResourceIO({
        resourceOverrides: {
          pickSaveTarget() {
            if (saveBehavior === 'cancel_result') {
              return Promise.resolve({ operationId: 'op_c', result: { cancelled: true } });
            }
            if (saveBehavior === 'cancel_reject') {
              var err = new Error('cancelled');
              err.code = 'cancelled';
              return Promise.reject(err);
            }
            if (saveBehavior === 'async_fail') {
              var werr = new Error('disk full');
              werr.code = 'write_failed';
              return Promise.reject(werr);
            }
            if (saveBehavior === 'timeout') {
              var terr = new Error('timed out');
              terr.code = 'timeout';
              return Promise.reject(terr);
            }
            return Promise.resolve({ operationId: 'op_s', result: { destinationRef: { destinationId: 'dest_1' } } });
          },
          commitSaveResource(item) {
            ctx.fixture.calls.commitSaveResource.push(item);
            if (saveBehavior === 'ok') {
              return Promise.resolve({
                operationId: 'op_commit',
                result: { ok: true, cancelled: false, fileName: 'saved.txt', byteLength: 5, code: null, message: '' }
              });
            }
            return Promise.resolve({
              operationId: 'op_commit',
              result: { ok: false, cancelled: false, code: 'name_conflict', message: 'File already exists.' }
            });
          }
        }
      }, true, { notes: textSource, badjson: badJson, brokenimg: brokenImg, throwimg: throwingImg });
      await tick(0);
      var origCreateElement = ctx.doc.createElement;
      ctx.doc.createElement = function (tag) {
        var el = origCreateElement(tag);
        if (String(tag).toLowerCase() === 'canvas') {
          el.getContext = () => ({ drawImage() { throw new Error('tainted image'); } });
        }
        return el;
      };

      function saveDiagnostics() {
        return global.__nexusHostMessageDiagnostics.messages.filter((m) => m.kind === 'resource_io_dom_save_failed');
      }
      function alerts() {
        return ctx.doc.body.children.filter((el) => el.getAttribute('role') === 'alert');
      }

      // 1. Name conflict: ok:false -> confirm policy preserved + 1 visible alert + 1 diagnostic
      ctx.doc.dispatchClick(conflictBtn);
      await tick(20);
      assert.strictEqual(ctx.fixture.calls.commitSaveResource.length, 1);
      assert.strictEqual(ctx.fixture.calls.commitSaveResource[0].onConflict, 'confirm');
      assert.strictEqual(alerts().length, 1);
      assert.strictEqual(alerts()[0].getAttribute('data-nexus-save-error'), 'name_conflict');
      assert.strictEqual(saveDiagnostics().length, 1);

      // 2. Broken image source: fails visibly before opening save dialog
      var commitsBefore = ctx.fixture.calls.commitSaveResource.length;
      ctx.doc.dispatchClick(brokenImgBtn);
      await tick(20);
      assert.strictEqual(ctx.fixture.calls.commitSaveResource.length, commitsBefore);
      assert.strictEqual(alerts().length, 1);
      assert.strictEqual(alerts()[0].getAttribute('data-nexus-save-error'), 'resource_not_available');
      assert.strictEqual(saveDiagnostics().length, 2);

      // 3. Synchronous drawImage throw caught cleanly -> 1 alert
      ctx.doc.dispatchClick(throwImgBtn);
      await tick(20);
      assert.strictEqual(alerts().length, 1);
      assert.strictEqual(alerts()[0].getAttribute('data-nexus-save-error'), 'resource_not_available');
      assert.strictEqual(saveDiagnostics().length, 3);

      // 4. Invalid JSON & invalid selector -> caught cleanly -> visible alert
      ctx.doc.dispatchClick(badJsonBtn);
      await tick(20);
      assert.strictEqual(alerts().length, 1);
      assert.strictEqual(alerts()[0].getAttribute('data-nexus-save-error'), 'invalid_params');
      ctx.doc.dispatchClick(badSelBtn);
      await tick(20);
      assert.strictEqual(alerts().length, 1);
      assert.strictEqual(alerts()[0].getAttribute('data-nexus-save-error'), 'invalid_params');

      // 5. Async rejection + timeout unknown-outcome wording + clearing banner on success
      saveBehavior = 'async_fail';
      ctx.doc.dispatchClick(conflictBtn);
      await tick(20);
      assert.strictEqual(alerts().length, 1);
      assert.strictEqual(alerts()[0].getAttribute('data-nexus-save-error'), 'write_failed');

      saveBehavior = 'timeout';
      ctx.doc.dispatchClick(conflictBtn);
      await tick(20);
      assert.strictEqual(alerts().length, 1);
      assert.strictEqual(alerts()[0].getAttribute('data-nexus-save-error'), 'timeout');
      assert.ok(alerts()[0].textContent.indexOf('unknown') >= 0, 'timeout notice must report unknown outcome');

      saveBehavior = 'ok';
      ctx.doc.dispatchClick(conflictBtn);
      await tick(20);
      assert.strictEqual(alerts().length, 0, 'successful retry must clear previous save failure alert');

      // 6. User cancel (both resolved cancelled:true and rejected cancelled) -> completely silent!
      var diagCountBeforeCancel = saveDiagnostics().length;
      saveBehavior = 'cancel_result';
      ctx.doc.dispatchClick(conflictBtn);
      await tick(20);
      assert.strictEqual(alerts().length, 0, 'resolved cancel must stay silent');
      assert.strictEqual(saveDiagnostics().length, diagCountBeforeCancel);

      saveBehavior = 'cancel_reject';
      ctx.doc.dispatchClick(conflictBtn);
      await tick(20);
      assert.strictEqual(alerts().length, 0, 'rejected cancel must stay silent');
      assert.strictEqual(saveDiagnostics().length, diagCountBeforeCancel);

      // 7. Dispose clears active alert & timer cleanly
      saveBehavior = 'conflict';
      ctx.doc.dispatchClick(conflictBtn);
      await tick(20);
      assert.strictEqual(alerts().length, 1);
      ctx.attached.resourceIO.dispose();
      assert.strictEqual(alerts().length, 0, 'dispose must remove active save failure alert');
    }

    async function main() {
      await attachExposesResourceIOWithFullSurface();
      await pickImagesUnwrapsEnvelopeClassifiesImagesAndFilesButNotText();
      await classificationPreservesInputOrderWhenReadsFinishOutOfOrder();
      await pickFilesResolvesNullWhenUserCancels();
      await importDirectoryCompleteFailureRemainsVisibleOnlyToOnImport();
      await unsupportedLowLevelMethodRejectsWithStableCode();
      await externalFilesUnavailableMakesOnImportRejectUnsupported();
      await dropEventFallsBackToViewportCenterWhenClientPointMissing();
      await subscriptionsPreserveMetadataAcrossReadsAndListeners();
      await saveFileRunsPickUploadCommitAndReturnsResult();
      await saveFileResolvesCancelledResultInsteadOfRejecting();
      await saveFilesUploadsEachItemAndCommitsAsBatch();
      await saveWrappersKeepTheRequestBudget();
      await reportImportBatchesTwoEventsIntoOneDebouncedCall();
      await binaryImportDoesNotAcknowledgeUnreadBytes();
      await disposeReleasesSubscriptionAndStopsFutureDelivery();
      await adapterCleanupBelongsToOneRegistration();
      await registrationInsideCleanupHonorsTheLatestReplacement();
      await retiredAdaptersCannotClaimAnImport();
      await cleanupCanAttachAFreshInstance();
      await multipleAttachesOnSameWebUIDoNotDoubleBindGlobalClickListener();
      await domDefaultAdapterRendersImagesIntoMarkedTargetOnHitTestedDrop();
      await canvasAdapterDrawsImageAtLocalPointOnCanvasTarget();
      await svgBinaryRendersAsImgViaDataUrlWithoutHtmlStringWrites();
      await pickTriggerWithExplicitTargetRendersWithoutRequiringItsOwnMarker();
      await explicitPickHasOneDestination();
      await explicitPickResolvesCurrentTargetAfterNotifications();
      await registerAdapterAndEnableDOMRejectUnsupportedWithoutDomModule();
      await enableDOMTearsDownAndRebindsClickDelegation();
      await imagePickButtonsAndDirectCallsShareDefaultImageFilter();
      await scaledSmallCanvasFallsBackToPixelCenterWhileDropAndCustomAdapterKeepPoint();
      await targetedPickHonorsButtonOverrideThenTargetThenKindAndStaysOnBuiltinImporter();
      await eventOnlyModesSkipBuiltinRenderingForCanvasAndContainers();
      await declarativeSaveShowsVisibleFailureOnceAndStaysSilentOnCancel();
    }

    main().catch((error) => {
      console.error(error && error.stack ? error.stack : error);
      process.exit(1);
    });
    """
)
