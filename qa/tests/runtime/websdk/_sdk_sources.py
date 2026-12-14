from __future__ import annotations

__all__ = [
    "_bridge_sdk_source",
    "_interaction_sdk_source",
    "_node_adapter_script",
    "_node_behavior_script",
    "_node_drag_snapshot_script",
    "_node_local_app_interaction_defaults_script",
    "_node_native_select_script",
    "_node_resource_kit_script",
    "_REPO_ROOT",
]

import json
import textwrap
from pathlib import Path

from nexus_web.build_scripts.generators.embedded_sources import (
    local_app_ui_source,
)
from qa.tests._paths import REPO_ROOT

_REPO_ROOT = REPO_ROOT
_UPSTREAM_HARNESS = Path(__file__).with_name("_upstream_harness.js").read_text(encoding="utf-8")


def _bridge_sdk_source() -> str:
    source = (_REPO_ROOT / "nexus_web/runtime/preload_resources/webui_bridge.generated.js").read_text(encoding="utf-8")
    return (
        source.rstrip().removesuffix(";")
        + '(connectUpstream(window, {sessionId: "session.main", documentId: "document.main", registerReceiver: (route, fn) => { window.testNativeReceivers = window.testNativeReceivers || []; window.testNativeReceivers[route] = fn; }}));\n'
    )


def _interaction_sdk_source() -> str:
    source = (_REPO_ROOT / "nexus_web/runtime/preload_resources/webui_interaction.generated.js").read_text(
        encoding="utf-8"
    )
    return (
        source.rstrip().removesuffix(";")
        + '({protocolVersion: 1, sessionId: "session.main", documentId: "document.main", '
        + 'upstream: {reserveInteraction() {}, submit: (payload,kind,key,latency) => { if (window.nexusWebUIPostMessage(payload,kind,key,latency) !== true) throw new Error("post failed"); }}, '
        + 'initializationComplete: ok => { if (!ok) throw new Error("initialization failed"); }});\n'
    )


def _node_local_app_interaction_defaults_script() -> str:
    source = json.dumps(local_app_ui_source())
    return textwrap.dedent(
        f"""
        const assert = require('assert');
        const source = {source};

        let installedCss = '';
        let pointerListener = null;
        let pointerListenerCount = 0;
        let selectionClears = 0;

        class Element {{
          constructor(selectable) {{ this.selectable = selectable; }}
          matches() {{ return this.selectable; }}
        }}
        class CSSStyleSheet {{
          replaceSync(value) {{ installedCss = String(value); }}
        }}

        global.Element = Element;
        global.CSSStyleSheet = CSSStyleSheet;
        const pageSheet = new CSSStyleSheet();
        global.document = {{
          adoptedStyleSheets: [pageSheet],
          addEventListener(type, listener, capture) {{
            assert.strictEqual(type, 'pointerdown');
            assert.strictEqual(capture, true);
            pointerListener = listener;
            pointerListenerCount += 1;
          }},
          removeEventListener(type, listener, capture) {{
            assert.strictEqual(type, 'pointerdown');
            assert.strictEqual(capture, true);
            assert.strictEqual(listener, pointerListener);
            pointerListener = null;
          }}
        }};
        global.getSelection = () => ({{
          isCollapsed: false,
          removeAllRanges() {{ selectionClears += 1; }}
        }});

        const install = eval(source);
        assert.strictEqual(document.adoptedStyleSheets.length, 1);
        assert.strictEqual(pointerListenerCount, 0);
        const dispose = install({{}});
        assert.strictEqual(typeof dispose, "function");
        assert.strictEqual(document.adoptedStyleSheets.length, 2);
        assert.ok(installedCss.includes('user-select: none'));
        assert.ok(installedCss.includes('user-select: text'));
        assert.strictEqual(typeof pointerListener, 'function');

        pointerListener({{
          button: 0,
          isPrimary: true,
          composedPath: () => [new Element(false)]
        }});
        assert.strictEqual(selectionClears, 1);
        pointerListener({{
          button: 0,
          isPrimary: true,
          composedPath: () => [new Element(true)]
        }});
        pointerListener({{
          button: 1,
          isPrimary: true,
          composedPath: () => [new Element(false)]
        }});
        assert.strictEqual(selectionClears, 1);

        const laterPageSheet = new CSSStyleSheet();
        document.adoptedStyleSheets.push(laterPageSheet);
        dispose();
        dispose();
        assert.strictEqual(pointerListener, null);
        assert.deepStrictEqual(document.adoptedStyleSheets, [pageSheet, laterPageSheet]);
        const nextDispose = eval(source)({{}});
        assert.strictEqual(pointerListenerCount, 2);
        nextDispose();
        const addPointer = document.addEventListener;
        const removePointer = document.removeEventListener;
        document.addEventListener = (...args) => {{
          addPointer(...args);
          throw new Error('registered then failed');
        }};
        assert.throws(() => eval(source)({{}}), /registered then failed/);
        assert.strictEqual(pointerListener, null);
        assert.deepStrictEqual(document.adoptedStyleSheets, [pageSheet, laterPageSheet]);
        document.addEventListener = addPointer;
        let sheets = document.adoptedStyleSheets;
        Object.defineProperty(document, 'adoptedStyleSheets', {{
          configurable: true,
          get() {{ return sheets; }},
          set(value) {{
            sheets = value;
            if (sheets.length > 2) throw new Error('adopted then failed');
          }}
        }});
        assert.throws(() => eval(source)({{}}), /adopted then failed/);
        assert.deepStrictEqual(sheets, [pageSheet, laterPageSheet]);
        Object.defineProperty(document, 'adoptedStyleSheets', {{value:sheets, writable:true}});
        for (const failure of [undefined, null, false, 0, '']) {{
          const cleanup = eval(source)({{}});
          document.removeEventListener = (...args) => {{ removePointer(...args); throw failure; }};
          let caught = false;
          try {{ cleanup(); }} catch (error) {{ caught = true; assert.strictEqual(error, failure); }}
          assert.ok(caught, 'falsy cleanup exception was swallowed');
          assert.strictEqual(pointerListener, null);
          assert.deepStrictEqual(document.adoptedStyleSheets, [pageSheet, laterPageSheet]);
          cleanup();
        }}
        document.removeEventListener = removePointer;
        const brokenDispose = eval(source)({{}});
        const latePointer = pointerListener;
        document.removeEventListener = () => {{ throw new Error('cleanup failed'); }};
        assert.throws(brokenDispose, /cleanup failed/);
        assert.deepStrictEqual(document.adoptedStyleSheets, [pageSheet, laterPageSheet]);
        brokenDispose();
        latePointer({{button: 0, composedPath: () => [new Element(false)]}});
        assert.strictEqual(selectionClears, 1);
        document.addEventListener = () => {{ throw new Error('install failed'); }};
        assert.throws(() => eval(source)({{}}), /install failed/);
        assert.deepStrictEqual(document.adoptedStyleSheets, [pageSheet, laterPageSheet]);
        """
    )


def _node_native_select_script(interaction_source: str) -> str:
    return textwrap.dedent(
        f"""
        const assert = require('assert');
        const interactionSource = {json.dumps(interaction_source)};

        async function main() {{
        function encode(value) {{
          return Buffer.from(JSON.stringify(value), 'utf8').toString('base64');
        }}
        function decode(payload64) {{
          return JSON.parse(Buffer.from(payload64, 'base64').toString('utf8'));
        }}
        function tick(ms) {{
          return new Promise((resolve) => setTimeout(resolve, ms)).then(() => {{ if (window.flushUpstream) window.flushUpstream(); }});
        }}

        class Event {{
          constructor(type, options) {{
            this.type = type;
            this.bubbles = Boolean(options && options.bubbles);
          }}
        }}
        class HTMLSelectElement {{}}
        class FakeSelect extends HTMLSelectElement {{
          constructor() {{
            super();
            this.disabled = false;
            this.isConnected = true;
            this.multiple = false;
            this.size = 0;
            this.selectedIndex = 0;
            this.dispatched = [];
            this.focusOptions = null;
            this.options = [
              {{ textContent: 'Blend', label:'Blend', value:'blend', disabled: false, selected: true }},
              {{ textContent: 'Overlay', label:'Overlay', value:'overlay', disabled: true, selected: false }},
              {{ textContent: 'Depth blend', label:'Depth blend', value:'depth', disabled: false, selected: false }}
            ];
          }}
          matches() {{ return false; }}
          getRootNode() {{ return this.root || document; }}
          getBoundingClientRect() {{
            return {{ left: 12.4, top: 34.6, width: 155.2, height: 32.1 }};
          }}
          dispatchEvent(event) {{
            this.dispatched.push(event.type);
            return true;
          }}
          focus(options) {{
            this.focusOptions = options || {{}};
          }}
        }}
        class MutationObserver {{
          constructor(callback) {{ this.callback = callback; this.targets = new Set(); observers.push(this); }}
          observe(target) {{ this.targets.add(target); }}
          disconnect() {{ this.targets.clear(); }}
        }}

        const observers = [];
        const documentListeners = {{}};
        const sentNative = [];
        let receiveNative;
        const sentWebUI = [];
        const select = new FakeSelect();
        global.btoa = (value) => Buffer.from(value, 'binary').toString('base64');
        global.atob = (value) => Buffer.from(value, 'base64').toString('binary');
        global.Event = Event;
        global.HTMLSelectElement = HTMLSelectElement;
        global.MutationObserver = MutationObserver;
        global.document = {{
          documentElement: {{
            contains(element) {{ return element === select; }}
          }},
          querySelectorAll() {{ return []; }},
          addEventListener(type, listener) {{
            documentListeners[type] = documentListeners[type] || [];
            documentListeners[type].push(listener);
          }},
          removeEventListener(type, listener) {{
            const list = documentListeners[type] || [];
            const index = list.indexOf(listener);
            if (index >= 0) {{ list.splice(index, 1); }}
          }}
        }};
        global.window = {{
          HTMLSelectElement,
          __nexusWebUIInteraction: {{ __nexusManaged: true, __nexusLayoutGeneration: () => 0, transform: {{}} }},
          devicePixelRatio: 2,
          innerWidth: 640,
          innerHeight: 480,
          setTimeout,
          clearTimeout,
          requestAnimationFrame(callback) {{ return setTimeout(() => callback(Date.now()), 0); }},
          cancelAnimationFrame: clearTimeout,
          addEventListener() {{}},
          removeEventListener() {{}},
          nexusWebUIPostMessage(payload64) {{ sentWebUI.push(decode(payload64)); return true; }},
          registerHostMessageHandler(channel,handler) {{ assert.strictEqual(channel,"@nexus.native_select"); receiveNative = handler; }},
          nexusWebUINativeSelect(payload64) {{
            sentNative.push(decode(payload64));
            return true;
          }}
        }};

        function dispatchDocument(type, event) {{
          (documentListeners[type] || []).slice().forEach((listener) => listener(event));
        }}
        function pointerEvent(type) {{
          return {{
            type,
            button: 0,
            target: select,
            defaultPrevented: false,
            preventDefault() {{ this.defaultPrevented = true; }},
            stopPropagation() {{ this.stopped = true; }},
            stopImmediatePropagation() {{ this.immediateStopped = true; }},
            composedPath() {{ return [select, document.documentElement, document, window]; }}
          }};
        }}

        assert(!interactionSource.includes('NEXUS_MAC_MENU'));
        assert(!interactionSource.includes('document.title'));
        const dispose = eval(interactionSource);

        const down = pointerEvent('pointerdown');
        dispatchDocument('pointerdown', down);
        assert.strictEqual(down.defaultPrevented, true);
        assert.strictEqual(down.immediateStopped, true);

        const up = pointerEvent('pointerup');
        dispatchDocument('pointerup', up);
        await tick(5);

        assert.strictEqual(sentNative.length, 1);
        assert.strictEqual(sentNative[0].version, 2);
        assert.strictEqual(sentNative[0].operation,"open");
        assert.strictEqual(sentNative[0].selectedIndex, 0);
        assert.strictEqual(typeof sentNative[0].elementKey, 'string');
        assert(!Object.prototype.hasOwnProperty.call(sentNative[0], 'elementId'));
        assert.deepStrictEqual(sentNative[0].anchor, {{ x: 12, y: 35, width: 155, height: 32 }});
        assert.deepStrictEqual(sentNative[0].options, [
          {{ label: 'Blend', disabled: false, selected: true }},
          {{ label: 'Overlay', disabled: true, selected: false }},
          {{ label: 'Depth blend', disabled: false, selected: false }}
        ]);

        function result(request,status,index = -1) {{ receiveNative({{version:2,sequence:request.sequence,elementKey:request.elementKey,status,selectedIndex:index}}); }}
        result(sentNative[0], 'selected', 2);
        assert.strictEqual(select.selectedIndex, 2);
        assert.deepStrictEqual(select.dispatched, ['input', 'change']);
        assert.deepStrictEqual(select.focusOptions, {{ preventScroll: true }});
        result(sentNative[0],'selected',0);
        assert.strictEqual(select.selectedIndex,2,'duplicate terminal result was applied');
        async function open() {{
          dispatchDocument('keydown',Object.assign(pointerEvent('keydown'),{{key:'Enter'}}));
          await tick(5); return sentNative[sentNative.length-1];
        }}
        for (const status of ['dismissed','cancelled','failed']) {{
          const request = await open(); result(request,status);
          assert.strictEqual(select.selectedIndex,2);
        }}
        const hiddenGroup = {{tagName:'OPTGROUP',hidden:true}};
        select.options[0].hidden = true;
        select.options[1].parentElement = hiddenGroup;
        select.selectedIndex = 0;
        const filtered = await open();
        assert.strictEqual(filtered.selectedIndex,-1);
        assert.deepStrictEqual(filtered.options,[{{label:'Depth blend',disabled:false,selected:false}}]);
        select.options[2].hidden = true;
        result(filtered,'selected',0);
        assert.strictEqual(select.selectedIndex,0,'an option hidden after opening was selected');
        select.options[2].hidden = false;
        select.dispatched = [];
        result(await open(),'selected',0);
        assert.strictEqual(select.selectedIndex,2);
        assert.deepStrictEqual(select.dispatched,['input','change']);
        const preselected = await open();
        assert.strictEqual(preselected.selectedIndex,0);
        assert.strictEqual(preselected.options[0].selected,true);
        result(preselected,'dismissed');
        select.selectedIndex = 0;
        const groupChange = await open();
        hiddenGroup.hidden = false;
        result(groupChange,'selected',0);
        assert.strictEqual(select.selectedIndex,0,'a stale menu wrote through after its option group changed');
        assert.deepStrictEqual(select.dispatched,['input','change']);
        hiddenGroup.hidden = true;
        select.options[2].hidden = true;
        const requestsBefore = sentNative.length;
        for (const type of ['pointerdown','pointerup','click','keydown']) {{
          const event = Object.assign(pointerEvent(type),{{key:'Enter'}});
          dispatchDocument(type,event);
          assert.strictEqual(event.defaultPrevented,false,'all-hidden list intercepted '+type);
        }}
        await tick(5);
        assert.strictEqual(sentNative.length,requestsBefore,'all-hidden list opened a native menu');
        select.options[0].hidden = select.options[2].hidden = false;
        select.options[1].parentElement = null;
        select.selectedIndex = 2;
        const stale = await open();
        select.options[0] = Object.assign({{}},select.options[0]);
        result(stale,'selected',0);
        assert.strictEqual(select.selectedIndex,2,'replacement option received a stale selection');
        const disabled = await open(); select.disabled = true;
        result(disabled,'selected',0); assert.strictEqual(select.selectedIndex,2); select.disabled = false;
        const group = {{tagName:'OPTGROUP',disabled:false}}; select.options[0].parentElement = group;
        const grouped = await open(); group.disabled = true;
        result(grouped,'selected',0); assert.strictEqual(select.selectedIndex,2); group.disabled = false;
        const detached = await open(); select.isConnected = false;
        result(detached,'selected',0); assert.strictEqual(select.selectedIndex,2); select.isConnected = true;
        const cancelled = await open();
        dispatchDocument('keydown',Object.assign(pointerEvent('keydown'),{{key:'Escape'}}));
        assert.strictEqual(sentNative[sentNative.length-1].operation,'cancel');
        assert.strictEqual(sentNative[sentNative.length-1].sequence,cancelled.sequence);
        result(cancelled,'selected',0); assert.strictEqual(select.selectedIndex,2,'cancel race applied a selection');
        const full = await open();
        for(let n=0;n<100;n++) dispatchDocument('keydown',Object.assign(pointerEvent('keydown'),{{key:'Enter'}}));
        await tick(5); assert.strictEqual(sentNative[sentNative.length-1].sequence,full.sequence,'duplicate opens grew native work');
        result(full,'dismissed');
        for (const field of ['textContent','label','value','disabled']) {{
          const request = await open(), before = select.options[0][field];
          select.options[0][field] = field === 'disabled' ? !before : 'changed';
          result(request,'selected',0); assert.strictEqual(select.selectedIndex,2,field+' changed while menu was open');
          select.options[0][field] = before;
        }}
        const ordered = await open(); select.options.reverse();
        result(ordered,'selected',0); assert.strictEqual(select.selectedIndex,2); select.options.reverse();
        const outer = {{host:{{getRootNode:() => document}}}}, moved = {{host:{{getRootNode:() => document}}}};
        const inner = {{host:{{getRootNode:() => outer}}}}; select.root = inner;
        const shadow = await open(), watcher = observers.find(item => item.targets.has(inner));
        assert.ok(watcher.targets.has(outer),'nested component root was not observed');
        inner.host.getRootNode = () => moved; watcher.callback([]);
        assert.ok(watcher.targets.has(moved) && !watcher.targets.has(outer),'moving component retained old roots');
        select.disabled = true; watcher.callback([]);
        assert.strictEqual(sentNative[sentNative.length-1].operation,'cancel');
        assert.strictEqual(watcher.targets.size,0,'cancel retained component roots');
        result(shadow,'cancelled'); select.disabled = false;
        const shadowDone = await open(), completedWatcher = observers.find(item => item.targets.has(inner));
        result(shadowDone,'dismissed'); assert.strictEqual(completedWatcher.targets.size,0,'terminal result retained component roots');
        const submitNative = window.nexusWebUINativeSelect; window.nexusWebUINativeSelect = () => false;
        await open(); assert.ok(observers.every(item => item.targets.size === 0 || item.targets.has(document.documentElement)), 'rejected request retained component roots');
        window.nexusWebUINativeSelect = submitNative; select.root = document;
        const sync = await open(); select.dispatched = [];
        select.dispatchEvent = event => {{ select.dispatched.push(event.type); if (event.type === 'input') dispose(); return true; }};
        result(sync,'selected',0);
        assert.deepStrictEqual(select.dispatched,['input'],'page disposal did not stop remaining change/focus work');
        result(sync,'selected',1); assert.deepStrictEqual(select.dispatched,['input']);


        }}

        main().catch((error) => {{
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        }});
        """
    )


def _node_drag_snapshot_script(interaction_source: str) -> str:
    instrumented_source = interaction_source.replace(
        "  function collect() {",
        "  window.__testCollectDragSnapshotRects = collectDragSnapshotRects;\n  function collect() {",
        1,
    )
    instrumented_source = instrumented_source.replace(
        "  function startSnapshot() {",
        "  window.__testSnapshotMotion = { onStart: onGeometryMotion, onEnd: onGeometryMotionEnd, "
        "onMutation: onDocumentMutation, tokens: geometryMotionTokens };\n  function startSnapshot() {",
        1,
    )
    return textwrap.dedent(
        f"""
        const assert = require('assert');
        const interactionSource = {json.dumps(instrumented_source)};

        let resizeDisconnects = 0;
        class HTMLSelectElement {{}}
        class MutationObserver {{
          observe() {{}}
          disconnect() {{}}
        }}
        class ResizeObserver {{
          observe() {{}}
          disconnect() {{ resizeDisconnects += 1; }}
        }}
        class DOMMatrixReadOnly {{
          constructor(transform) {{
            [this.m11, this.m12, this.m21, this.m22] = transform.slice(7, -1).split(',').map(Number);
            this.m44 = 1;
          }}
        }}

        function makeElement(kind, rect, style, parent) {{
          return {{
            kind,
            nodeType: 1,
            isConnected: true,
            parentElement: parent || null,
            clientLeft: 0,
            clientTop: 0,
            clientWidth: rect.width,
            clientHeight: rect.height,
            style: Object.assign({{
              display: 'block',
              visibility: 'visible',
              pointerEvents: 'auto',
              overflow: 'visible',
              overflowX: 'visible',
              overflowY: 'visible',
              borderTopLeftRadius: '0'
            }}, style || {{}}),
            getBoundingClientRect() {{
              return Object.assign({{
                right: rect.left + rect.width,
                bottom: rect.top + rect.height
              }}, rect);
            }},
            getClientRects() {{ return rect.width > 0 && rect.height > 0 ? [rect] : []; }},
            getAttribute() {{ return null; }},
            matches(selector) {{
              return (kind === 'drag' && selector.includes('[data-nexus-drag]')) ||
                (kind === 'no-drag' && selector.includes('[data-nexus-no-drag]'));
            }},
            closest(selector) {{ return this.matches(selector) ? this : null; }},
            querySelector() {{ return null; }}
          }};
        }}

        const root = makeElement('root', {{ left: 0, top: 0, width: 300, height: 200 }});
        root.parentElement = null;
        root.contains = () => true;
        const clip = makeElement(
          'clip',
          {{ left: 10, top: 5, width: 100, height: 30 }},
          {{ overflowX: 'hidden', overflowY: 'hidden' }},
          root
        );
        let dragNodes = [];
        let noDragNodes = [];
        const documentListeners = [];
        let frameRequests = 0;

        global.btoa = (value) => Buffer.from(value, 'binary').toString('base64');
        global.atob = (value) => Buffer.from(value, 'base64').toString('binary');
        global.HTMLSelectElement = HTMLSelectElement;
        global.MutationObserver = MutationObserver;
        global.ResizeObserver = ResizeObserver;
        global.document = {{
          documentElement: root,
          querySelectorAll(selector) {{
            if (selector === '[data-nexus-drag]') return dragNodes;
            if (selector === '[data-nexus-no-drag],button,input,textarea,select,a[href],[contenteditable]') {{
              return noDragNodes;
            }}
            if (selector.includes('[data-nexus-drag]')) return dragNodes.concat(noDragNodes);
            return [];
          }},
          addEventListener(type, listener, options) {{ documentListeners.push({{ type, listener, options }}); }},
          removeEventListener() {{}}
        }};
        global.window = {{
          HTMLSelectElement,
          DOMMatrixReadOnly,
          __nexusWebUIInteraction: {{ __nexusManaged: true, __nexusLayoutGeneration: () => 0, transform: {{}} }},
          ResizeObserver,
          devicePixelRatio: 1,
          innerWidth: 300,
          innerHeight: 200,
          performance: {{ now: () => 0 }},
          setTimeout,
          clearTimeout,
          requestAnimationFrame() {{ frameRequests += 1; return frameRequests; }},
          cancelAnimationFrame() {{}},
          getComputedStyle(element) {{ return element.style; }},
          addEventListener() {{}},
          removeEventListener() {{}},
          nexusWebUIPostMessage() {{ return true; }}
        }};

        eval(interactionSource);
        assert.strictEqual(typeof window.__testCollectDragSnapshotRects, 'function');
        assert(documentListeners.some((entry) =>
          entry.type === 'scroll' && entry.options && entry.options.capture === true
        ));

        const dragHeader = makeElement('drag', {{ left: 0, top: 0, width: 100, height: 20 }}, {{}}, root);
        const decoration = makeElement('decoration', {{ left: 0, top: 0, width: 10, height: 10 }}, {{}}, dragHeader);
        decoration.closest = () => dragHeader;
        const framesAfterStartup = frameRequests;
        const disconnectsAfterStartup = resizeDisconnects;
        window.__testSnapshotMotion.onMutation([{{ type: 'characterData' }}]);
        assert.strictEqual(resizeDisconnects, disconnectsAfterStartup);
        window.__testSnapshotMotion.onMutation([{{ type: 'attributes' }}]);
        assert.strictEqual(resizeDisconnects, disconnectsAfterStartup + 1);
        window.__testSnapshotMotion.onStart({{
          type: 'animationstart', target: decoration, animationName: 'shine', pseudoElement: ''
        }});
        window.__testSnapshotMotion.onStart({{
          type: 'animationstart', target: dragHeader, animationName: 'shine', pseudoElement: '::before'
        }});
        window.__testSnapshotMotion.onStart({{
          type: 'transitionrun', target: dragHeader, propertyName: 'background-color', pseudoElement: ''
        }});
        assert.strictEqual(frameRequests, framesAfterStartup + 1);
        assert.strictEqual(window.__testSnapshotMotion.tokens.size, 0);

        window.__testSnapshotMotion.onStart({{
          type: 'animationstart', target: dragHeader, animationName: 'move', pseudoElement: ''
        }});
        assert.strictEqual(frameRequests, framesAfterStartup + 2);
        assert.strictEqual(window.__testSnapshotMotion.tokens.size, 1);
        dragHeader.isConnected = false;
        window.__testSnapshotMotion.onMutation();
        assert.strictEqual(window.__testSnapshotMotion.tokens.size, 0);

        dragNodes = [makeElement('drag', {{ left: 0, top: 0, width: 200, height: 50 }}, {{}}, clip)];
        noDragNodes = [
          makeElement('no-drag', {{ left: 20, top: 10, width: 20, height: 10 }}, {{}}, clip),
          makeElement(
            'no-drag',
            {{ left: 30, top: 10, width: 20, height: 10 }},
            {{ pointerEvents: 'none' }},
            clip
          )
        ];
        let snapshot = window.__testCollectDragSnapshotRects();
        assert.deepStrictEqual(snapshot.dragRects, [{{ x: 10, y: 5, width: 100, height: 30 }}]);
        assert.deepStrictEqual(snapshot.noDragRects, [{{ x: 20, y: 10, width: 20, height: 10 }}]);

        clip.style.visibility = 'hidden';
        snapshot = window.__testCollectDragSnapshotRects();
        assert.deepStrictEqual(snapshot.dragRects, [{{ x: 10, y: 5, width: 100, height: 30 }}]);
        clip.style.visibility = 'visible';

        const scaledClip = makeElement(
          'clip',
          {{ left: 10, top: 20, width: 234.5, height: 160.5 }},
          {{ overflowX: 'scroll', overflowY: 'scroll', transform: 'matrix(2, 0, 0, 2, 0, 0)' }},
          root
        );
        // The client width excludes the scrollbar. The client left includes it
        // when it is on the left side, such as for a right-to-left container.
        Object.assign(scaledClip, {{ clientLeft: 15, clientTop: 2, clientWidth: 100, clientHeight: 60 }});
        dragNodes = [makeElement('drag', {{ left: -10, top: -5, width: 320, height: 230 }}, {{}}, scaledClip)];
        noDragNodes = [makeElement('no-drag', {{ left: 210, top: 30, width: 40, height: 10 }}, {{}}, scaledClip)];
        assert.deepStrictEqual(window.__testCollectDragSnapshotRects(), {{
          dragRects: [{{ x: 40, y: 24, width: 200, height: 120 }}],
          noDragRects: [{{ x: 210, y: 30, width: 30, height: 10 }}]
        }});

        const scaledOuter = makeElement(
          'outer', {{ left: 0, top: 0, width: 200, height: 120 }}, {{ scale: '0.5 1.5' }}, root
        );
        scaledClip.parentElement = scaledOuter;
        scaledClip.style.transform = 'matrix(1, 0, 0, 0.5, 0, 0)';
        scaledClip.getBoundingClientRect = () => ({{ left: 10, top: 20, width: 58.625, height: 60.1875 }});
        assert.deepStrictEqual(window.__testCollectDragSnapshotRects(), {{
          dragRects: [{{ x: 17.5, y: 21.5, width: 50, height: 45 }}],
          noDragRects: []
        }});

        scaledClip.style.overflowX = 'clip';
        scaledClip.style.overflowY = 'visible';
        scaledClip.clientHeight = 0;
        assert.deepStrictEqual(window.__testCollectDragSnapshotRects().dragRects,
          [{{ x: 17.5, y: 0, width: 50, height: 200 }}]);
        scaledClip.clientWidth = 0;
        assert.deepStrictEqual(window.__testCollectDragSnapshotRects().dragRects, []);
        scaledClip.clientWidth = 100;
        for (const transform of ['matrix(-1, 0, 0, 1, 0, 0)', 'matrix(1, 0.5, 0, 1, 0, 0)']) {{
          scaledOuter.style.transform = transform;
          assert.deepStrictEqual(window.__testCollectDragSnapshotRects().dragRects,
            [{{ x: 25, y: 0, width: 100, height: 200 }}]);
        }}

        noDragNodes = [];
        dragNodes = Array.from({{ length: 97 }}, (_, index) =>
          makeElement('drag', {{ left: index * 2, top: 60, width: 1, height: 1 }}, {{}}, root)
        );
        snapshot = window.__testCollectDragSnapshotRects();
        assert.strictEqual(snapshot.dragRects.length, 96);
        assert.strictEqual(snapshot.noDragRects.length, 0);

        dragNodes = [makeElement('drag', {{ left: 0, top: 100, width: 200, height: 10 }}, {{}}, root)];
        noDragNodes = Array.from({{ length: 96 }}, (_, index) =>
          makeElement('no-drag', {{ left: index * 2, top: 100, width: 1, height: 1 }}, {{}}, root)
        );
        snapshot = window.__testCollectDragSnapshotRects();
        assert.deepStrictEqual(snapshot, {{ dragRects: [], noDragRects: [] }});
        """
    )


def _node_behavior_script(sdk_source: str) -> str:
    return (
        textwrap.dedent(
            f"""
        const assert = require('assert');
        const sdkSource = {json.dumps(sdk_source)};
        {_UPSTREAM_HARNESS}

        function encode(value) {{
          return Buffer.from(JSON.stringify(value), 'utf8').toString('base64');
        }}
        function decode(payload64) {{
          return JSON.parse(Buffer.from(payload64, 'base64').toString('utf8'));
        }}
        function tick(ms) {{
          return new Promise((resolve) => setTimeout(resolve, ms)).then(() => {{ if (window.flushUpstream) window.flushUpstream(); }});
        }}
        function createHarness(options) {{
          options = options || {{}};
          const sent = [];
          const handlers = {{}};
          const windowListeners = {{}};
          global.btoa = (value) => Buffer.from(value, 'binary').toString('base64');
          global.atob = (value) => Buffer.from(value, 'base64').toString('binary');
          global.performance = {{ now: () => Date.now() }};
          global.window = {{
            performance: global.performance,
            isSecureContext: true,
            setTimeout,
            clearTimeout,
            requestAnimationFrame(callback) {{
              return setTimeout(() => callback(performance.now()), 0);
            }},
            cancelAnimationFrame(id) {{
              clearTimeout(id);
            }},
            fetch: options.fetch || (() => Promise.reject(new Error('fetch unavailable'))),
            addEventListener(type, listener) {{
              windowListeners[type] = windowListeners[type] || [];
              windowListeners[type].push(listener);
            }},
            removeEventListener(type, listener) {{
              const list = windowListeners[type] || [];
              const index = list.indexOf(listener);
              if (index >= 0) {{ list.splice(index, 1); }}
            }},
            registerHostMessageHandler(channel, handler) {{
              handlers[channel] = handler;
              (this.__nexusHostMessageDispatchers[channel] = this.__nexusHostMessageDispatchers[channel] || []).push(handler);
            }},
            __nexusHostMessageDispatchers: {{}},
            nexusWebUIPostMessage(payload64, transportKind, coalesceKey, latencyPhase) {{
              const message = decode(payload64);
              message.__transportKind = transportKind;
              message.__latencyPhase = latencyPhase;
              message.__coalesceKey = coalesceKey || '';
              sent.push(message);
              return true;
            }}
          }};
          eval(sdkSource);
          const receive = window.testNativeReceivers[0];
          function take(method) {{
            window.flushUpstream();
            const index = sent.findIndex((message) => message.method === method);
            assert.notStrictEqual(index, -1, 'missing request ' + method + ' in ' + JSON.stringify(sent));
            return sent.splice(index, 1)[0];
          }}
          function respond(request, ok, body) {{
            const envelope = {{
              protocolVersion: 1,
              messageType: 'response',
              requestId: request.requestId,
              sessionId: request.sessionId,
              documentId: request.documentId,
              channel: request.channel,
              method: request.method,
              ok
            }};
            if (ok) {{
              envelope.result = body;
            }} else {{
              envelope.error = Object.assign({{ retryable: false }}, body);
            }}
            receive(encode(envelope));
          }}
          async function ready(epoch, features) {{
            const promise = window.__nexusWebUI.ready();
            await tick(0);
            respond(take('lifecycle.ready'), true, {{
              wireRevision: 1,
              features: features || [],
              connectionEpoch: epoch
            }});
            await promise;
          }}
          function dispatchWindow(type, event) {{
            (windowListeners[type] || []).slice().forEach((listener) => listener(event));
          }}
          return {{ sent, handlers, webui: window.__nexusWebUI, take, respond, ready, dispatchWindow }};
        }}

        async function concurrentSubscribeFailureRejectsBothCallers() {{
          const h = createHarness();
          await h.ready(1);
          const first = h.webui.event.on('plugin.toast', () => {{}});
          const second = h.webui.event.on('plugin.toast', () => {{}});
          await tick(0);
          const subscribeRequests = h.sent.filter((message) => message.method === 'event.subscribe');
          assert.strictEqual(subscribeRequests.length, 1);
          h.respond(subscribeRequests[0], false, {{
            code: 'permission_denied',
            message: 'denied',
            retryable: false
          }});
          const results = await Promise.allSettled([first, second]);
          assert.deepStrictEqual(results.map((result) => result.status), ['rejected', 'rejected']);
          assert.strictEqual(results[0].reason.code, 'permission_denied');
          assert.strictEqual(results[1].reason.code, 'permission_denied');
        }}

        async function concurrentStateSubscribeFailureRejectsBothCallers() {{
          const h = createHarness();
          await h.ready(1);
          const first = h.webui.state.subscribe('plugin.demo', {{ fields: ['id'] }}, () => {{}});
          const second = h.webui.state.subscribe('plugin.demo', {{ fields: ['id'] }}, () => {{}});
          await tick(0);
          const subscribeRequests = h.sent.filter((message) => message.method === 'state.subscribe');
          assert.strictEqual(subscribeRequests.length, 1);
          h.respond(subscribeRequests[0], false, {{
            code: 'permission_denied',
            message: 'denied',
            retryable: false
          }});
          const results = await Promise.allSettled([first, second]);
          assert.deepStrictEqual(results.map((result) => result.status), ['rejected', 'rejected']);
          assert.strictEqual(results[0].reason.code, 'permission_denied');
          assert.strictEqual(results[1].reason.code, 'permission_denied');
        }}

        async function pendingSubscribeIsClearedByTerminalLifecycle() {{
          const h = createHarness();
          let calls = 0;
          await h.ready(1);
          const pending = h.webui.event.on('plugin.toast', () => {{ calls += 1; }});
          await tick(0);
          const request = h.take('event.subscribe');
          h.handlers.lifecycle({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'session_closed',
            payload: {{ connectionEpoch: 1 }}
          }});
          const result = await Promise.allSettled([pending]);
          assert.strictEqual(result[0].status, 'rejected');
          assert.strictEqual(result[0].reason.code, 'session_closed');
          h.respond(request, true, {{ subscriptionId: 'evt_late', name: 'plugin.toast' }});
          h.handlers.event({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'event.emit',
            payload: {{
              subscriptionId: 'evt_late',
              name: 'plugin.toast',
              payload: {{ late: true }},
              dropped: false,
              connectionEpoch: 1
            }}
          }});
          assert.strictEqual(calls, 0);
        }}

        async function wrongEpochEventIsIgnored() {{
          const h = createHarness();
          let calls = 0;
          await h.ready(1);
          const handlePromise = h.webui.event.on('plugin.toast', () => {{ calls += 1; }});
          await tick(0);
          h.respond(h.take('event.subscribe'), true, {{ subscriptionId: 'evt_epoch', name: 'plugin.toast' }});
          await handlePromise;
          h.handlers.event({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'event.emit',
            payload: {{
              subscriptionId: 'evt_epoch',
              name: 'plugin.toast',
              payload: {{ ok: false }},
              dropped: false,
              connectionEpoch: 2
            }}
          }});
          assert.strictEqual(calls, 0);
        }}

        async function reconnectResubscribesEventRecords() {{
          const h = createHarness();
          let calls = 0;
          await h.ready(1);
          const handlePromise = h.webui.event.on('plugin.toast', () => {{ calls += 1; }});
          await tick(0);
          h.respond(h.take('event.subscribe'), true, {{ subscriptionId: 'evt_before', name: 'plugin.toast' }});
          await handlePromise;
          h.handlers.lifecycle({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'disconnected',
            payload: {{ connectionEpoch: 2 }}
          }});
          await tick(70);
          h.respond(h.take('lifecycle.ready'), true, {{ wireRevision: 1, features: [], connectionEpoch: 2 }});
          await tick(0);
          h.respond(h.take('event.subscribe'), true, {{ subscriptionId: 'evt_after', name: 'plugin.toast' }});
          await tick(0);
          h.handlers.event({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'event.emit',
            payload: {{
              subscriptionId: 'evt_after',
              name: 'plugin.toast',
              payload: {{ ok: true }},
              dropped: false,
              connectionEpoch: 2
            }}
          }});
          assert.strictEqual(calls, 1);
        }}

        async function terminalLifecycleClearsActiveEvents() {{
          const h = createHarness();
          let calls = 0;
          await h.ready(1);
          const handlePromise = h.webui.event.on('plugin.toast', () => {{ calls += 1; }});
          await tick(0);
          h.respond(h.take('event.subscribe'), true, {{ subscriptionId: 'evt_terminal', name: 'plugin.toast' }});
          await handlePromise;
          h.handlers.lifecycle({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'session_closed',
            payload: {{ connectionEpoch: 1 }}
          }});
          h.handlers.event({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'event.emit',
            payload: {{
              subscriptionId: 'evt_terminal',
              name: 'plugin.toast',
              payload: {{ ok: false }},
              dropped: false,
              connectionEpoch: 1
            }}
          }});
          assert.strictEqual(calls, 0);
        }}

        async function stateSubscriptionsMergeByHostCanonicalKey() {{
          const h = createHarness();
          const calls = [];
          const canonicalKey = 'plugin.demo:{{"fields":["id"]}}';
          await h.ready(1);
          const first = h.webui.state.subscribe('plugin.demo', {{ fields: ['id', 'name'] }}, (snapshot, meta) => {{
            calls.push(['first', snapshot.item.id, meta.canonicalKey, meta.subscriptionId]);
          }});
          const second = h.webui.state.subscribe('plugin.demo', {{ fields: ['id'] }}, (snapshot, meta) => {{
            calls.push(['second', snapshot.item.id, meta.canonicalKey, meta.subscriptionId]);
          }});
          await tick(0);
          const firstRequest = h.take('state.subscribe');
          const secondRequest = h.take('state.subscribe');
          h.respond(firstRequest, true, {{ subscriptionId: 'state_shared', canonicalKey }});
          const firstHandle = await first;
          h.respond(secondRequest, true, {{ subscriptionId: 'state_shared', canonicalKey }});
          const secondHandle = await second;
          assert.strictEqual(firstHandle.subscriptionId, 'state_shared');
          assert.strictEqual(secondHandle.subscriptionId, 'state_shared');
          assert.strictEqual(firstHandle.canonicalKey, canonicalKey);
          assert.strictEqual(secondHandle.canonicalKey, canonicalKey);
          h.handlers.state({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'state.snapshot',
            payload: {{
              subscriptionId: 'state_shared',
              canonicalKey,
              connectionEpoch: 1,
              snapshot: {{
                key: 'plugin.demo',
                snapshotRevision: 1,
                item: {{ id: 'item_1' }}
              }}
            }}
          }});
          calls.sort((left, right) => left[0].localeCompare(right[0]));
          assert.deepStrictEqual(calls, [
            ['first', 'item_1', canonicalKey, 'state_shared'],
            ['second', 'item_1', canonicalKey, 'state_shared']
          ]);
          await firstHandle.release();
          await tick(0);
          assert.strictEqual(h.sent.filter((message) => message.method === 'state.unsubscribe').length, 0);
          const finalRelease = secondHandle.release();
          await tick(0);
          const firstUnsubscribe = h.take('state.unsubscribe');
          h.respond(firstUnsubscribe, true, {{ unsubscribed: false }});
          await tick(0);
          const secondUnsubscribe = h.take('state.unsubscribe');
          h.respond(secondUnsubscribe, true, {{ unsubscribed: true }});
          await finalRelease;
        }}

        async function internalAnimationRedrawLeaseUsesAnimationChannel() {{
          const h = createHarness();
          await h.ready(1, []);
          assert.ok(h.webui.__internal);
          assert.ok(h.webui.__internal.animation);
          const promise = h.webui.__internal.animation.redrawLease({{
            ttlMs: 640,
            fps: 75
          }}, {{ timeoutMs: 1000 }});
          await tick(0);
          const request = h.take('animation.redrawLease');
          assert.strictEqual(request.channel, 'animation');
          assert.strictEqual(request.ttlMs, 640);
          assert.strictEqual(request.fps, 75);
          h.respond(request, true, {{
            active: true,
            ttlMs: 640,
            fps: 75
          }});
          assert.deepStrictEqual(await promise, {{
            active: true,
            ttlMs: 640,
            fps: 75
          }});
        }}

        async function receiverDiagnosticsRecordStaleMessagesAndUserHandlerErrors() {{
          const h = createHarness();
          h.webui.lifecycle.on('ready', () => {{ throw new Error('ready callback failed'); }});
          await h.ready(1);

          const eventHandlePromise = h.webui.event.on('plugin.toast', () => {{
            throw new Error('event callback failed');
          }});
          await tick(0);
          h.respond(h.take('event.subscribe'), true, {{ subscriptionId: 'evt_diag', name: 'plugin.toast' }});
          await eventHandlePromise;

          const stateHandlePromise = h.webui.state.subscribe('plugin.demo', {{ fields: ['id'] }}, () => {{
            throw new Error('state callback failed');
          }});
          await tick(0);
          h.respond(h.take('state.subscribe'), true, {{
            subscriptionId: 'state_diag',
            canonicalKey: 'plugin.demo:{{"fields":["id"]}}'
          }});
          await stateHandlePromise;

          h.handlers.event({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'event.emit',
            payload: {{
              subscriptionId: 'evt_diag',
              name: 'plugin.toast',
              payload: {{ ok: true }},
              dropped: false,
              connectionEpoch: 1
            }}
          }});
          h.handlers.state({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'state.snapshot',
            payload: {{
              subscriptionId: 'state_diag',
              canonicalKey: 'plugin.demo:{{"fields":["id"]}}',
              connectionEpoch: 1,
              snapshot: {{
                key: 'plugin.demo',
                snapshotRevision: 1,
                item: {{ id: 'item_1' }}
              }}
            }}
          }});
          h.handlers.event({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'event.emit',
            payload: {{
              subscriptionId: 'evt_diag',
              name: 'plugin.toast',
              payload: {{ ok: false }},
              dropped: false,
              connectionEpoch: 2
            }}
          }});
          h.handlers.lifecycle({{
            sessionId: 'session.old',
            documentId: 'document.main',
            kind: 'session_closed',
            payload: {{ connectionEpoch: 1 }}
          }});

          const diagnostics = window.__nexusHostMessageDiagnostics;
          assert.strictEqual(diagnostics.handlerErrors, 3);
          assert.strictEqual(diagnostics.droppedMessages, 2);
          assert.deepStrictEqual(
            diagnostics.messages
              .filter((message) => message.errorCode === 'stale_message')
              .map((message) => message.reason)
              .sort(),
            ['stale_document', 'stale_epoch']
          );
        }}

        async function resourceMethodsUseResourceChannelWithoutFeatureGate() {{
          const h = createHarness();
          await h.ready(1, []);
          const infoPromise = h.webui.resource.info('image.preview');
          await tick(0);
          const infoRequest = h.take('resource.info');
          assert.strictEqual(infoRequest.channel, 'resource');
          assert.strictEqual(infoRequest.resourceId, 'image.preview');
          h.respond(infoRequest, true, {{
            resourceRef: {{
              resourceId: 'image.preview',
              kind: 'image',
              mime: 'image/png',
              byteLength: 4,
              revision: 1
            }}
          }});
          const info = await infoPromise;
          const urlPromise = h.webui.resource.url(info.resourceRef);
          await tick(0);
          const urlRequest = h.take('resource.url');
          assert.strictEqual(urlRequest.channel, 'resource');
          assert.deepStrictEqual(urlRequest.resourceRef, info.resourceRef);
          h.respond(urlRequest, true, {{
            resourceRef: info.resourceRef,
            url: 'nexus-web://resource/token',
            expiresAtUnix: 123
          }});
          const result = await urlPromise;
          assert.strictEqual(result.url, 'nexus-web://resource/token');

          let fetchedUrl = '';
          let fetchedMethod = '';
          const payload = Uint8Array.from([1, 2, 3, 4]).buffer;
          const bytes = createHarness({{
            fetch(url, init) {{
              fetchedUrl = String(url);
              fetchedMethod = String(init && init.method || '');
              return Promise.resolve({{
                ok: true,
                arrayBuffer() {{ return Promise.resolve(payload); }}
              }});
            }}
          }});
          await bytes.ready(1, []);
          const bufferPromise = bytes.webui.resource.arrayBuffer(info.resourceRef);
          await tick(0);
          const bufferUrlRequest = bytes.take('resource.url');
          bytes.respond(bufferUrlRequest, true, {{
            resourceRef: info.resourceRef,
            url: 'nexus-web://resource/buffer-token',
            expiresAtUnix: 456
          }});
          const buffer = await bufferPromise;
          assert.strictEqual(fetchedUrl, 'nexus-web://resource/buffer-token');
          assert.strictEqual(fetchedMethod, 'GET');
          assert.deepStrictEqual(Array.from(new Uint8Array(buffer)), [1, 2, 3, 4]);

          const rejectedFetch = createHarness({{
            fetch() {{
              return Promise.resolve({{
                ok: false,
                status: 404,
                arrayBuffer() {{ return Promise.resolve(new ArrayBuffer(0)); }}
              }});
            }}
          }});
          await rejectedFetch.ready(1, []);
          const rejectedBufferPromise = rejectedFetch.webui.resource.arrayBuffer(info.resourceRef);
          await tick(0);
          const rejectedUrlRequest = rejectedFetch.take('resource.url');
          rejectedFetch.respond(rejectedUrlRequest, true, {{
            resourceRef: info.resourceRef,
            url: 'nexus-web://resource/rejected-token',
            expiresAtUnix: 789
          }});
          const rejectedBufferResult = await Promise.allSettled([rejectedBufferPromise]);
          assert.strictEqual(rejectedBufferResult[0].status, 'rejected');
          assert.strictEqual(rejectedBufferResult[0].reason.code, 'resource_not_available');

          const stale = createHarness();
          await stale.ready(1, []);
          const stalePromise = stale.webui.resource.url(info.resourceRef, {{ retryAttempts: 3 }});
          await tick(0);
          const staleRequest = stale.take('resource.url');
          stale.respond(staleRequest, false, {{
            code: 'resync_required',
            message: 'stale'
          }});
          const staleResult = await Promise.allSettled([stalePromise]);
          assert.strictEqual(staleResult[0].status, 'rejected');
          assert.strictEqual(staleResult[0].reason.code, 'resync_required');
          await tick(220);
          assert.strictEqual(stale.sent.filter((message) => message.method === 'resource.url').length, 0);

          const invalidUpload = createHarness();
          await invalidUpload.ready(1, []);
          const invalidUploadResult = await Promise.allSettled([
            invalidUpload.webui.resource.upload(Uint8Array.from([1]), {{ mime: 'not-a-mime' }})
          ]);
          assert.strictEqual(invalidUploadResult[0].status, 'rejected');
          assert.strictEqual(invalidUploadResult[0].reason.code, 'invalid_params');
          assert.strictEqual(invalidUpload.sent.some((message) => message.method === 'resource.upload'), false);

          let uploadedUrl = '';
          let uploadedMethod = '';
          let uploadedType = '';
          let uploadedBody = null;
          const upload = createHarness({{
            fetch(url, init) {{
              uploadedUrl = String(url);
              uploadedMethod = String(init && init.method || '');
              uploadedType = String(init && init.headers && init.headers['Content-Type'] || '');
              uploadedBody = init && init.body;
              return Promise.resolve({{ ok: true }});
            }}
          }});
          await upload.ready(1, []);
          const uploadBytes = Uint8Array.from([9, 8, 7]);
          const uploadPromise = upload.webui.resource.upload(uploadBytes, {{ mime: 'image/png' }});
          await tick(0);
          const uploadRequest = upload.take('resource.upload');
          assert.strictEqual(uploadRequest.channel, 'resource');
          assert.strictEqual(uploadRequest.byteLength, 3);
          assert.strictEqual(uploadRequest.mime, 'image/png');
          upload.respond(uploadRequest, true, {{
            uploadUrl: 'nexus-web://upload/upload-token',
            resourceId: 'upload.abc',
            expiresAtUnix: 999,
            byteLength: 3,
            mime: 'image/png'
          }});
          const uploadResult = await uploadPromise;
          assert.strictEqual(uploadedUrl, 'nexus-web://upload/upload-token');
          assert.strictEqual(uploadedMethod, 'POST');
          assert.strictEqual(uploadedType, 'image/png');
          assert.strictEqual(uploadedBody, uploadBytes);
          assert.strictEqual(uploadResult.resourceId, 'upload.abc');

          let blobArrayBufferCalled = false;
          let uploadedBlobBody = null;
          const blobBytes = Uint8Array.from([6, 7, 8]).buffer;
          class FakeUploadBlob {{
            constructor() {{
              this.size = 3;
              this.type = 'image/png';
            }}
            arrayBuffer() {{
              blobArrayBufferCalled = true;
              return Promise.resolve(blobBytes);
            }}
          }}
          global.Blob = FakeUploadBlob;
          const uploadBlob = new FakeUploadBlob();
          const blobUpload = createHarness({{
            fetch(_url, init) {{
              uploadedBlobBody = init && init.body;
              return Promise.resolve({{ ok: true }});
            }}
          }});
          await blobUpload.ready(1, []);
          const blobUploadPromise = blobUpload.webui.resource.upload(uploadBlob, {{}});
          await tick(0);
          await tick(0);
          const blobUploadRequest = blobUpload.take('resource.upload');
          assert.strictEqual(blobUploadRequest.byteLength, 3);
          assert.strictEqual(blobUploadRequest.mime, 'image/png');
          blobUpload.respond(blobUploadRequest, true, {{
            uploadUrl: 'nexus-web://upload/blob-token',
            resourceId: 'upload.blob',
            expiresAtUnix: 999,
            byteLength: 3,
            mime: 'image/png'
          }});
          const blobUploadResult = await blobUploadPromise;
          assert.strictEqual(blobArrayBufferCalled, true);
          assert.ok(uploadedBlobBody instanceof ArrayBuffer);
          assert.notStrictEqual(uploadedBlobBody, uploadBlob);
          assert.deepStrictEqual(Array.from(new Uint8Array(uploadedBlobBody)), [6, 7, 8]);
          assert.strictEqual(blobUploadResult.resourceId, 'upload.blob');
          delete global.Blob;

          const invalidCallResource = createHarness();
          await invalidCallResource.ready(1, []);
          const invalidCallResourceResult = await Promise.allSettled([
            invalidCallResource.webui.action.callWithResource('plugin.apply', {{
              resource: Uint8Array.from([1]),
              mime: 'image/png',
              params: {{ resourceId: 'spoofed' }}
            }})
          ]);
          assert.strictEqual(invalidCallResourceResult[0].status, 'rejected');
          assert.strictEqual(invalidCallResourceResult[0].reason.code, 'invalid_params');
          assert.strictEqual(invalidCallResource.sent.some((message) => message.method === 'resource.upload'), false);

          let callResourcePostUrl = '';
          const callResource = createHarness({{
            fetch(url) {{
              callResourcePostUrl = String(url);
              return Promise.resolve({{ ok: true }});
            }}
          }});
          await callResource.ready(1, []);
          const callResourcePromise = callResource.webui.action.callWithResource('plugin.apply', {{
            resource: Uint8Array.from([4, 5]),
            mime: 'image/png',
            params: {{ targetId: 'img:1' }}
          }});
          await tick(0);
          const callResourceUpload = callResource.take('resource.upload');
          assert.strictEqual(callResourceUpload.byteLength, 2);
          callResource.respond(callResourceUpload, true, {{
            uploadUrl: 'nexus-web://upload/call-resource-token',
            resourceId: 'upload.call-resource',
            expiresAtUnix: 1000,
            byteLength: 2,
            mime: 'image/png'
          }});
          await tick(0);
          const callResourceAction = callResource.take('action.call');
          assert.strictEqual(callResourcePostUrl, 'nexus-web://upload/call-resource-token');
          assert.strictEqual(callResourceAction.name, 'plugin.apply');
          assert.deepStrictEqual(callResourceAction.payload, {{
            targetId: 'img:1',
            resourceId: 'upload.call-resource'
          }});
          callResource.respond(callResourceAction, true, {{ ok: true }});
          assert.deepStrictEqual(await callResourcePromise, {{ ok: true }});

          const uploadTimeout = createHarness();
          await uploadTimeout.ready(1, []);
          const timeoutResult = await Promise.allSettled([
            uploadTimeout.webui.resource.upload(Uint8Array.from([5]), {{
              mime: 'image/png',
              timeoutMs: 1
            }})
          ]);
          assert.strictEqual(timeoutResult[0].status, 'rejected');
          assert.strictEqual(timeoutResult[0].reason.code, 'timeout');
          await tick(220);
          assert.strictEqual(uploadTimeout.sent.filter((message) => message.method === 'resource.upload').length, 0, 'unsent timed-out request was replayed');
        }}

        async function sameCompletedEventSubscriptionRemainsAsyncForResourceOperations() {{
          const h = createHarness();
          await h.ready(1, []);
          const firstSubscription = h.webui.event.on('nexus.resource.completed', () => {{}});
          await tick(0);
          h.respond(h.take('event.subscribe'), true, {{
            subscriptionId: 'evt_resource_completed',
            name: 'nexus.resource.completed'
          }});
          const firstHandle = await firstSubscription;

          const sharedSubscription = h.webui.event.on('nexus.resource.completed', () => {{}});
          assert.strictEqual(typeof sharedSubscription.then, 'function');
          const sharedHandle = await sharedSubscription;
          assert.strictEqual(h.sent.filter((message) => message.method === 'event.subscribe').length, 0);

          const pickPromise = h.webui.resource.pickFiles({{ filterGlob: '*.png' }});
          await tick(0);
          const pickRequest = h.take('resource.pickFiles');
          h.respond(pickRequest, true, {{ operationId: 'op_shared_subscription' }});
          await tick(0);
          assert.strictEqual(h.sent.filter((message) => message.method === 'event.subscribe').length, 0);
          h.handlers.event({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'event.emit',
            payload: {{
              subscriptionId: 'evt_resource_completed',
              name: 'nexus.resource.completed',
              payload: {{ operationId: 'op_shared_subscription', result: {{ cancelled: true }} }},
              dropped: false,
              connectionEpoch: 1
            }}
          }});
          const pickResult = await Promise.race([
            pickPromise,
            tick(50).then(function() {{ throw new Error('Resource operation did not settle after its completion event.'); }})
          ]);
          assert.deepStrictEqual(pickResult, {{
            operationId: 'op_shared_subscription',
            result: {{ cancelled: true }}
          }});

          await firstHandle.release();
          await sharedHandle.release();
        }}

        async function disconnectedResourceOperationRejectsAndReconnectStillCompletes() {{
          const h = createHarness();
          await h.ready(1, []);
          const stalePromise = h.webui.resource.pickFiles({{ filterGlob: '*.png' }});
          await tick(0);
          h.respond(h.take('event.subscribe'), true, {{
            subscriptionId: 'resource_before',
            name: 'nexus.resource.completed'
          }});
          await tick(0);
          h.respond(h.take('resource.pickFiles'), true, {{ operationId: 'op_stale' }});
          await tick(0);
          h.handlers.lifecycle({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'disconnected',
            payload: {{ connectionEpoch: 2 }}
          }});
          const staleResult = await Promise.allSettled([stalePromise]);
          assert.strictEqual(staleResult[0].status, 'rejected');
          assert.strictEqual(staleResult[0].reason.code, 'transport_failed');

          let currentSettled = false;
          const currentPromise = h.webui.resource.pickSaveTarget({{ suggestedName: 'out.png' }}).then((result) => {{
            currentSettled = true;
            return result;
          }});
          await tick(70);
          h.respond(h.take('lifecycle.ready'), true, {{ wireRevision: 1, features: [], connectionEpoch: 2 }});
          await tick(0);
          assert.strictEqual(h.sent.some((message) => message.method === 'resource.pickSaveTarget'), false);
          h.respond(h.take('event.subscribe'), true, {{
            subscriptionId: 'resource_after',
            name: 'nexus.resource.completed'
          }});
          await tick(0);

          h.respond(h.take('resource.pickSaveTarget'), true, {{ operationId: 'op_current' }});
          await tick(0);
          h.handlers.event({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'event.emit',
            payload: {{
              subscriptionId: 'resource_after',
              name: 'nexus.resource.completed',
              payload: {{ operationId: 'op_stale', result: {{ cancelled: true }} }},
              dropped: false,
              connectionEpoch: 2
            }}
          }});
          await tick(0);
          assert.strictEqual(currentSettled, false);
          h.handlers.event({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'event.emit',
            payload: {{
              subscriptionId: 'resource_after',
              name: 'nexus.resource.completed',
              payload: {{ operationId: 'op_current', result: {{ cancelled: false }} }},
              dropped: false,
              connectionEpoch: 2
            }}
          }});
          assert.deepStrictEqual(await currentPromise, {{
            operationId: 'op_current',
            result: {{ cancelled: false }}
          }});
        }}

        async function windowCloseUsesWindowChannelWithoutFeatureGate() {{
          const h = createHarness();
          await h.ready(1, []);
          const closePromise = h.webui.window.close({{
            reason: 'normal_map_close',
            target: 'other',
            windowKey: 'other',
            sessionId: 'other',
            documentId: 'other',
            surfaceId: 'other'
          }});
          await tick(0);
          const closeRequest = h.take('window.close');
          assert.strictEqual(closeRequest.channel, 'window');
          assert.deepStrictEqual(closeRequest.payload, {{ reason: 'normal_map_close' }});
          assert.strictEqual(closeRequest.target, undefined);
          assert.strictEqual(closeRequest.windowKey, undefined);
          assert.strictEqual(closeRequest.surfaceId, undefined);
          h.respond(closeRequest, true, {{ closed: true }});
          assert.deepStrictEqual(await closePromise, {{ closed: true }});
        }}

        async function externalFilesOnImportUsesReservedEventWithoutFeatureGate() {{
          const h = createHarness();
          let received = null;
          await h.ready(1, []);
          const handlePromise = h.webui.externalFiles.onImport((event, meta) => {{
            received = {{ event, meta }};
          }});
          await tick(0);
          const request = h.take('event.subscribe');
          assert.strictEqual(request.channel, 'event');
          assert.strictEqual(request.name, 'nexus.external_files.import');
          h.respond(request, true, {{
            subscriptionId: 'evt_external_files',
            name: 'nexus.external_files.import'
          }});
          await handlePromise;
          h.handlers.event({{
            sessionId: 'session.main',
            documentId: 'document.main',
            kind: 'event.emit',
            payload: {{
              subscriptionId: 'evt_external_files',
              name: 'nexus.external_files.import',
              payload: {{ source: 'drop', files: [], rejected: [] }},
              dropped: false,
              connectionEpoch: 1
            }}
          }});
          assert.deepStrictEqual(received.event, {{ source: 'drop', files: [], rejected: [] }});
          assert.strictEqual(received.meta.name, 'nexus.external_files.import');
        }}

        async function externalFilesCanSubscribeWhileAutomaticReadyIsPending() {{
          const h = createHarness();
          const handlePromise = h.webui.externalFiles.onImport(() => {{}});
          await tick(0);
          const readyRequest = h.take('lifecycle.ready');
          h.respond(readyRequest, true, {{
            wireRevision: 1,
            features: [],
            connectionEpoch: 1
          }});
          await tick(0);
          const subscribeRequest = h.take('event.subscribe');
          assert.strictEqual(subscribeRequest.name, 'nexus.external_files.import');
          h.respond(subscribeRequest, true, {{
            subscriptionId: 'evt_external_files_early',
            name: 'nexus.external_files.import'
          }});
          const handle = await handlePromise;
          assert.strictEqual(typeof handle.release, 'function');
        }}

        """
        )
        + _STORE_BEHAVIOR_TESTS
        + _TRANSFORM_BEHAVIOR_TESTS
        + textwrap.dedent(
            """
        async function main() {
          await concurrentSubscribeFailureRejectsBothCallers();
          await concurrentStateSubscribeFailureRejectsBothCallers();
          await pendingSubscribeIsClearedByTerminalLifecycle();
          await wrongEpochEventIsIgnored();
          await reconnectResubscribesEventRecords();
          await terminalLifecycleClearsActiveEvents();
          await stateSubscriptionsMergeByHostCanonicalKey();
          await internalAnimationRedrawLeaseUsesAnimationChannel();
          await receiverDiagnosticsRecordStaleMessagesAndUserHandlerErrors();
          await resourceMethodsUseResourceChannelWithoutFeatureGate();
          await sameCompletedEventSubscriptionRemainsAsyncForResourceOperations();
          await disconnectedResourceOperationRejectsAndReconnectStillCompletes();
          await windowCloseUsesWindowChannelWithoutFeatureGate();
          await externalFilesOnImportUsesReservedEventWithoutFeatureGate();
          await externalFilesCanSubscribeWhileAutomaticReadyIsPending();
          await storeDeliversLoadingThenSnapshotWithStableReferences();
          await storeSharesListItemsIdsAndEntitiesByStableId();
          await storeContentKeyPreservesNullAndEmptyStructures();
          await storeEntitiesRejectUnsafeAndDuplicateIds();
          await storeSelectorsUseEqualityAndRefreshOnMetaChange();
          await storeCoalescesSameTurnSnapshotsToLatest();
          await storeSharesThousandItemsWithinBudget();
          await storeRefreshesMetaWithoutChangingEquivalentSnapshotReference();
          await storeSurfacesSubscribeFailureAsErrorSnapshot();
          await storeDisposeReleasesHostSubscription();
          await storeItemShapeAndTerminalLifecycle();
          await transformBeginUsesRequestChannelWithoutFeatureGate();
          await transformHandleCoalescesUpdatesAndWaitsForSnapshotReconcile();
          await transformUpdateUsesDedicatedTransport();
          await transformDragCapturesPointerAndUsesCoalescedLatestEvent();
          await transformDragCommitsLastPreviewWhenEndUpdateIsUnavailable();
          await transformDragFallsBackWhenContextIsNotSecure();
          await transformDragEscCancelsActiveGesture();
          await transformDragUpdateErrorCancelsGesture();
        }

        main().catch((error) => {
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        });
        """
        )
    )


_TRANSFORM_BEHAVIOR_TESTS = textwrap.dedent(
    """
    const TRANSFORM_FEATURES = [
      'interaction.transform.begin',
      'interaction.transform.update',
      'interaction.transform.end',
      'interaction.transform.cancel'
    ];
    function transformTargets() {
      return [{ targetId: 'obj:101', propertyPath: 'location' }];
    }
    function transformUpdate(value, targetId = 'obj:101', propertyPath = 'location') {
      return [{ targetId, propertyPath, value }];
    }
    function createPointerElement() {
      const listeners = {};
      return {
        captures: [],
        releases: [],
        addEventListener(type, listener) {
          listeners[type] = listeners[type] || [];
          listeners[type].push(listener);
        },
        removeEventListener(type, listener) {
          const list = listeners[type] || [];
          const index = list.indexOf(listener);
          if (index >= 0) { list.splice(index, 1); }
        },
        setPointerCapture(pointerId) { this.captures.push(pointerId); },
        releasePointerCapture(pointerId) { this.releases.push(pointerId); },
        dispatch(type, event) {
          (listeners[type] || []).slice().forEach((listener) => listener(event));
        }
      };
    }
    function pointerEvent(element, pointerId, clientX, extra) {
      return Object.assign({
        pointerId,
        clientX,
        currentTarget: element,
        target: element,
        preventDefault() { this.defaultPrevented = true; }
      }, extra || {});
    }
    function pushStateSnapshot(h, revision, snapshot, forceReconcile) {
      h.handlers.state({
        sessionId: 'session.main',
        documentId: 'document.main',
        kind: 'state.snapshot',
        payload: {
          subscriptionId: 'state_reconcile',
          canonicalKey: 'plugin.demo:{}',
          connectionEpoch: 1,
          forceReconcile: forceReconcile === true,
          snapshot: snapshot || {
            key: 'plugin.demo',
            snapshotRevision: revision,
            items: []
          }
        }
      });
    }

    async function transformBeginUsesRequestChannelWithoutFeatureGate() {
      const h = createHarness();
      await h.ready(1, []);
      const handlePromise = h.webui.interaction.transform.begin({
        interactionId: 'itx_without_feature_gate',
        targets: transformTargets()
      });
      await tick(0);
      const begin = h.take('interaction.transform.begin');
      assert.strictEqual(begin.payload.interactionId, 'itx_without_feature_gate');
      h.respond(begin, true, { interactionId: 'itx_without_feature_gate', targetCount: 1 });
      const handle = await handlePromise;
      const cancelPromise = handle.cancel();
      await tick(0);
      h.respond(h.take('interaction.transform.cancel'), true, {
        interactionId: 'itx_without_feature_gate',
        action: 'cancel',
        cancelled: true
      });
      await cancelPromise;
    }

    async function transformHandleCoalescesUpdatesAndWaitsForSnapshotReconcile() {
      const h = createHarness();
      await h.ready(1, TRANSFORM_FEATURES);
      const subPromise = h.webui.state.subscribe('plugin.demo', {}, () => {});
      await tick(0);
      h.respond(h.take('state.subscribe'), true, {
        subscriptionId: 'state_reconcile',
        canonicalKey: 'plugin.demo:{}'
      });
      await subPromise;

      const handlePromise = h.webui.interaction.transform.begin({
        interactionId: 'itx_sdk',
        targets: transformTargets()
      });
      await tick(0);
      const begin = h.take('interaction.transform.begin');
      assert.deepStrictEqual(begin.payload, {
        interactionId: 'itx_sdk',
        targets: transformTargets()
      });
      h.respond(begin, true, { interactionId: 'itx_sdk', targetCount: 1 });
      const handle = await handlePromise;
      assert.strictEqual(h.webui.interaction.transform.isSuppressed('obj:101', 'location'), true);

      assert.strictEqual(handle.update(transformUpdate([1, 1, 1])), true);
      assert.strictEqual(handle.update(transformUpdate([2, 2, 2])), true);
      await tick(8);
      // Leading edge: the first update posts immediately, the second one lands
      // inside the minimum interval and coalesces onto the trailing flush.
      const firstUpdate = h.take('interaction.transform.update');
      assert.strictEqual(firstUpdate.messageType, 'event');
      assert.strictEqual(firstUpdate.requestId, undefined);
      assert.deepStrictEqual(firstUpdate.payload.updates[0].value, [1, 1, 1]);
      const update = h.take('interaction.transform.update');
      assert.strictEqual(update.messageType, 'event');
      assert.strictEqual(update.requestId, undefined);
      assert.deepStrictEqual(update.payload.updates[0].value, [2, 2, 2]);

      const commitPromise = handle.commit(transformUpdate([3, 3, 3]));
      await tick(0);
      const end = h.take('interaction.transform.end');
      assert.strictEqual(end.payload.interactionId, 'itx_sdk');
      assert.strictEqual(end.payload.seq, 3);
      assert.deepStrictEqual(end.payload.updates[0].value, [3, 3, 3]);
      h.respond(end, true, {
        interactionId: 'itx_sdk',
        action: 'commit',
        targetCount: 1,
        previewErrors: 0,
        writeErrors: 0,
        undoPushed: true
      });
      await commitPromise;
      assert.strictEqual(h.webui.interaction.transform.isSuppressed('obj:101', 'location'), true);
      pushStateSnapshot(h, 1);
      assert.strictEqual(h.webui.interaction.transform.isSuppressed('obj:101', 'location'), true);
      pushStateSnapshot(h, 1, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        item: { id: 'obj:101', location: [3, 3, 3] }
      });
      assert.strictEqual(h.webui.interaction.transform.isSuppressed('obj:101', 'location'), true);
      pushStateSnapshot(h, 1, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        item: { id: 'obj:101', location: [3, 3, 3] }
      }, true);
      assert.strictEqual(h.webui.interaction.transform.isSuppressed('obj:101', 'location'), false);
    }

    async function transformUpdateUsesDedicatedTransport() {
      const h = createHarness();
      await h.ready(1, TRANSFORM_FEATURES);

      const handlePromise = h.webui.interaction.transform.begin({
        interactionId: 'itx_transport',
        targets: transformTargets()
      });
      await tick(0);
      const begin = h.take('interaction.transform.begin');
      h.respond(begin, true, { interactionId: 'itx_transport', targetCount: 1 });
      const handle = await handlePromise;

      assert.strictEqual(handle.update(transformUpdate([1, 1, 1])), true);
      await tick(5);
      const firstUpdate = h.take('interaction.transform.update');
      assert.strictEqual(begin.__transportKind, 'ordered');
      assert.strictEqual(begin.__latencyPhase, 'begin');
      assert.notStrictEqual(begin.__coalesceKey, 'itx_transport');
      assert.strictEqual(firstUpdate.__latencyPhase, 'renew');
      assert.strictEqual(firstUpdate.__transportKind, 'latest');
      assert.strictEqual(firstUpdate.__coalesceKey, begin.__coalesceKey);

      assert.strictEqual(handle.update(transformUpdate([2, 2, 2])), true);
      await tick(5);
      const secondUpdate = h.take('interaction.transform.update');
      assert.strictEqual(secondUpdate.__transportKind, 'latest');
      assert.strictEqual(secondUpdate.__coalesceKey, begin.__coalesceKey);
    }

    async function transformDragCapturesPointerAndUsesCoalescedLatestEvent() {
      const h = createHarness();
      await h.ready(1, TRANSFORM_FEATURES);
      const element = createPointerElement();
      const seen = [];
      const gesture = h.webui.interaction.transform.drag(pointerEvent(element, 7, 1), {
        interactionId: 'itx_drag',
        targets: transformTargets(),
        updates(event) {
          seen.push(event.clientX);
          return transformUpdate([event.clientX, 0, 0]);
        }
      });
      assert.deepStrictEqual(element.captures, [7]);
      await tick(0);
      const begin = h.take('interaction.transform.begin');
      h.respond(begin, true, { interactionId: 'itx_drag', targetCount: 1 });
      await gesture.ready;
      await tick(5);
      h.take('interaction.transform.update');

      element.dispatch('pointermove', pointerEvent(element, 7, 3, {
        getCoalescedEvents() {
          return [pointerEvent(element, 7, 5), pointerEvent(element, 7, 8)];
        }
      }));
      await tick(5);
      const update = h.take('interaction.transform.update');
      assert.deepStrictEqual(update.payload.updates[0].value, [8, 0, 0]);

      element.dispatch('pointerup', pointerEvent(element, 7, 11));
      await tick(0);
      const end = h.take('interaction.transform.end');
      assert.deepStrictEqual(end.payload.updates[0].value, [11, 0, 0]);
      h.respond(end, true, {
        interactionId: 'itx_drag',
        action: 'commit',
        targetCount: 1,
        previewErrors: 0,
        writeErrors: 0,
        undoPushed: true
      });
      await tick(0);
      assert.deepStrictEqual(element.releases, [7]);
      assert.deepStrictEqual(seen, [1, 8, 11]);
    }

    async function transformDragCommitsLastPreviewWhenEndUpdateIsUnavailable() {
      const h = createHarness();
      await h.ready(1, TRANSFORM_FEATURES);
      const element = createPointerElement();
      const gesture = h.webui.interaction.transform.drag(pointerEvent(element, 11, 1), {
        interactionId: 'itx_end_fallback',
        targets: transformTargets(),
        updates(event, context) {
          if (context.phase === 'end') {
            return [];
          }
          return transformUpdate([event.clientX, 0, 0]);
        }
      });
      await tick(0);
      const begin = h.take('interaction.transform.begin');
      h.respond(begin, true, { interactionId: 'itx_end_fallback', targetCount: 1 });
      await gesture.ready;
      await tick(5);
      h.take('interaction.transform.update');

      element.dispatch('pointermove', pointerEvent(element, 11, 6));
      await tick(5);
      const preview = h.take('interaction.transform.update');
      assert.deepStrictEqual(preview.payload.updates[0].value, [6, 0, 0]);

      element.dispatch('pointerup', pointerEvent(element, 11, 9));
      await tick(0);
      const end = h.take('interaction.transform.end');
      assert.deepStrictEqual(end.payload.updates[0].value, [6, 0, 0]);
      h.respond(end, true, {
        interactionId: 'itx_end_fallback',
        action: 'commit',
        targetCount: 1,
        previewErrors: 0,
        writeErrors: 0,
        undoPushed: true
      });
      await tick(0);
      assert.deepStrictEqual(element.releases, [11]);
    }

    async function transformDragFallsBackWhenContextIsNotSecure() {
      const h = createHarness();
      window.isSecureContext = false;
      await h.ready(1, TRANSFORM_FEATURES);
      const element = createPointerElement();
      const seen = [];
      const gesture = h.webui.interaction.transform.drag(pointerEvent(element, 8, 1), {
        interactionId: 'itx_insecure',
        targets: transformTargets(),
        updates(event) {
          seen.push(event.clientX);
          return transformUpdate([event.clientX, 0, 0]);
        }
      });
      await tick(0);
      const begin = h.take('interaction.transform.begin');
      h.respond(begin, true, { interactionId: 'itx_insecure', targetCount: 1 });
      await gesture.ready;
      await tick(5);
      h.take('interaction.transform.update');
      element.dispatch('pointermove', pointerEvent(element, 8, 4, {
        getCoalescedEvents() {
          return [pointerEvent(element, 8, 20)];
        }
      }));
      await tick(5);
      const update = h.take('interaction.transform.update');
      assert.deepStrictEqual(update.payload.updates[0].value, [4, 0, 0]);
      gesture.cancel();
      await tick(0);
      const cancel = h.take('interaction.transform.cancel');
      h.respond(cancel, true, {
        interactionId: 'itx_insecure',
        action: 'cancel',
        targetCount: 1,
        previewErrors: 0,
        writeErrors: 0
      });
      await tick(0);
      assert.deepStrictEqual(seen, [1, 4]);
    }

    async function transformDragEscCancelsActiveGesture() {
      const h = createHarness();
      await h.ready(1, TRANSFORM_FEATURES);
      const element = createPointerElement();
      const gesture = h.webui.interaction.transform.drag(pointerEvent(element, 9, 2), {
        interactionId: 'itx_cancel',
        targets: transformTargets(),
        updates(event) {
          return transformUpdate([event.clientX, 0, 0]);
        }
      });
      await tick(0);
      const begin = h.take('interaction.transform.begin');
      h.respond(begin, true, { interactionId: 'itx_cancel', targetCount: 1 });
      await gesture.ready;
      h.dispatchWindow('keydown', {
        key: 'Escape',
        preventDefault() { this.defaultPrevented = true; }
      });
      await tick(0);
      const cancel = h.take('interaction.transform.cancel');
      assert.deepStrictEqual(cancel.payload, { interactionId: 'itx_cancel' });
      h.respond(cancel, true, {
        interactionId: 'itx_cancel',
        action: 'cancel',
        targetCount: 1,
        previewErrors: 0,
        writeErrors: 0
      });
      await tick(0);
      assert.deepStrictEqual(element.releases, [9]);
    }

    async function transformDragUpdateErrorCancelsGesture() {
      const h = createHarness();
      await h.ready(1, TRANSFORM_FEATURES);
      const element = createPointerElement();
      const callbacks = [];
      const gesture = h.webui.interaction.transform.drag(pointerEvent(element, 10, 2), {
        interactionId: 'itx_update_error',
        targets: transformTargets(),
        updates() {
          const error = new Error('broken update');
          error.code = 'broken_update';
          throw error;
        },
        onError(error, meta) {
          callbacks.push(['error', meta.phase, error.code || error.message]);
        },
        onCancel(_result, meta) {
          callbacks.push(['cancel', meta.phase]);
        }
      });
      await tick(0);
      const begin = h.take('interaction.transform.begin');
      h.respond(begin, true, { interactionId: 'itx_update_error', targetCount: 1 });
      const result = await Promise.allSettled([gesture.ready]);
      assert.strictEqual(result[0].status, 'rejected');
      await tick(0);
      const cancel = h.take('interaction.transform.cancel');
      assert.deepStrictEqual(cancel.payload, { interactionId: 'itx_update_error' });
      h.respond(cancel, true, {
        interactionId: 'itx_update_error',
        action: 'cancel',
        targetCount: 1,
        previewErrors: 0,
        writeErrors: 0
      });
      await tick(0);
      assert.deepStrictEqual(element.releases, [10]);
      assert.deepStrictEqual(callbacks, [['error', 'start', 'broken_update']]);
    }
    """
)

_STORE_BEHAVIOR_TESTS = textwrap.dedent(
    """
    function pushStoreSnapshot(h, subscriptionId, canonicalKey, snapshot, connectionEpoch) {
      h.handlers.state({
        sessionId: 'session.main',
        documentId: 'document.main',
        kind: 'state.snapshot',
        payload: {
          subscriptionId: subscriptionId,
          canonicalKey: canonicalKey,
          connectionEpoch: connectionEpoch || 1,
          snapshot: snapshot
        }
      });
    }

    function makeStoreItems(count) {
      return Array.from({ length: count }, (_unused, index) => ({
        id: 'item_' + index,
        name: 'Item ' + index,
        nested: { value: index },
        tags: index % 2 === 0 ? ['even'] : []
      }));
    }

    async function storeDeliversLoadingThenSnapshotWithStableReferences() {
      const h = createHarness();
      await h.ready(1);
      const canonicalKey = 'plugin.demo:{"fields":["id"]}';
      const store = h.webui.state.store('plugin.demo', { fields: ['id'] });
      const calls = [];
      const initial = store.getSnapshot();
      assert.strictEqual(initial.loading, true);
      assert.strictEqual(initial.error, null);
      assert.strictEqual(initial.snapshotRevision, 0);
      assert.deepStrictEqual(initial.items, []);
      assert.deepStrictEqual(initial.ids, []);
      assert.strictEqual(Object.getPrototypeOf(initial.entities), null);
      const stop = store.subscribe((snapshot, meta) => { calls.push([snapshot, meta]); });
      assert.strictEqual(calls.length, 1);
      assert.strictEqual(calls[0][0], initial);
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'store_1', canonicalKey });
      await tick(0);
      pushStoreSnapshot(h, 'store_1', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: [{ id: 'item_1' }]
      });
      await tick(0);
      assert.strictEqual(calls.length, 2);
      const live = store.getSnapshot();
      assert.strictEqual(live.loading, false);
      assert.strictEqual(live.error, null);
      assert.deepStrictEqual(live.items, [{ id: 'item_1' }]);
      assert.deepStrictEqual(live.ids, ['item_1']);
      assert.strictEqual(live.entities.item_1, live.items[0]);
      assert.strictEqual(live.truncated, false);
      assert.strictEqual(live.nextCursor, null);
      assert.strictEqual(store.getSnapshot(), live);
      assert.strictEqual(calls[1][1].canonicalKey, canonicalKey);
      assert.strictEqual(calls[1][1].subscriptionId, 'store_1');
      pushStoreSnapshot(h, 'store_1', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 2,
        items: [{ id: 'item_1' }]
      });
      await tick(0);
      assert.strictEqual(calls.length, 2);
      assert.strictEqual(store.getSnapshot(), live);
      assert.strictEqual(live.snapshotRevision, 2);
      pushStoreSnapshot(h, 'store_1', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 3,
        items: [{ id: 'item_1' }, { id: 'item_2' }],
        truncated: true,
        nextCursor: 'cursor_2'
      });
      await tick(0);
      assert.strictEqual(calls.length, 3);
      assert.notStrictEqual(store.getSnapshot(), live);
      assert.strictEqual(store.getSnapshot().truncated, true);
      assert.strictEqual(store.getSnapshot().nextCursor, 'cursor_2');
      stop();
      pushStoreSnapshot(h, 'store_1', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 4,
        items: [],
        ids: []
      });
      await tick(0);
      assert.strictEqual(calls.length, 3);
      assert.strictEqual(store.getSnapshot().items.length, 0);
    }

    async function storeSharesListItemsIdsAndEntitiesByStableId() {
      const h = createHarness();
      await h.ready(1);
      const canonicalKey = 'plugin.demo:{}';
      const store = h.webui.state.store('plugin.demo', {});
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'store_share', canonicalKey });
      await tick(0);
      pushStoreSnapshot(h, 'store_share', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: makeStoreItems(10)
      });
      await tick(0);
      const first = store.getSnapshot();
      const changed = makeStoreItems(10);
      changed[3] = Object.assign({}, changed[3], { name: 'Renamed' });
      pushStoreSnapshot(h, 'store_share', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 2,
        items: changed
      });
      await tick(0);
      const second = store.getSnapshot();
      assert.strictEqual(second.ids, first.ids);
      assert.notStrictEqual(second.entities, first.entities);
      for (let index = 0; index < 10; index += 1) {
        if (index === 3) {
          assert.notStrictEqual(second.items[index], first.items[index]);
          assert.notStrictEqual(second.entities['item_' + index], first.entities['item_' + index]);
        } else {
          assert.strictEqual(second.items[index], first.items[index]);
          assert.strictEqual(second.entities['item_' + index], first.entities['item_' + index]);
        }
      }
    }

    async function storeContentKeyPreservesNullAndEmptyStructures() {
      const h = createHarness();
      await h.ready(1);
      const canonicalKey = 'plugin.demo:{}';
      const store = h.webui.state.store('plugin.demo', {});
      const calls = [];
      store.subscribe((snapshot) => { calls.push(snapshot); });
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'store_empty', canonicalKey });
      await tick(0);
      const variants = [
        { id: 'item_1' },
        { id: 'item_1', value: null },
        { id: 'item_1' },
        { id: 'item_1', value: [] },
        { id: 'item_1', value: [] },
        { id: 'item_1', value: {} },
        { id: 'item_1', value: { nested: [] } }
      ];
      for (let index = 0; index < variants.length; index += 1) {
        pushStoreSnapshot(h, 'store_empty', canonicalKey, {
          key: 'plugin.demo',
          snapshotRevision: index + 1,
          items: [variants[index]]
        });
        await tick(0);
      }
      assert.strictEqual(calls.length, 7);
      assert.deepStrictEqual(calls[calls.length - 1].items[0].value, { nested: [] });
    }

    async function storeEntitiesRejectUnsafeAndDuplicateIds() {
      const h = createHarness();
      await h.ready(1);
      const canonicalKey = 'plugin.demo:{}';
      const store = h.webui.state.store('plugin.demo', {});
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'store_ids', canonicalKey });
      await tick(0);
      pushStoreSnapshot(h, 'store_ids', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: [
          { id: '__proto__', name: 'bad' },
          { id: 'constructor', name: 'bad' },
          { id: 'prototype', name: 'bad' },
          { id: 'dup', name: 'first' },
          { id: 'dup', name: 'second' },
          { id: 'ok', name: 'safe' },
          { name: 'missing' }
        ]
      });
      await tick(0);
      const snapshot = store.getSnapshot();
      assert.deepStrictEqual(snapshot.ids, ['ok']);
      assert.strictEqual(Object.getPrototypeOf(snapshot.entities), null);
      assert.strictEqual(snapshot.entities.ok.name, 'safe');
      assert.strictEqual(snapshot.entities.__proto__, undefined);
      assert.strictEqual({}.polluted, undefined);
    }

    async function storeSelectorsUseEqualityAndRefreshOnMetaChange() {
      const h = createHarness();
      await h.ready(1);
      const canonicalKey = 'plugin.demo:{}';
      const store = h.webui.state.store('plugin.demo', {});
      const names = [];
      const idLists = [];
      const stopName = store.select(
        (snapshot) => snapshot.entities.item_0 && snapshot.entities.item_0.name,
        (next, previous, meta) => { names.push([next, previous, meta.subscriptionId]); }
      );
      store.select(
        (snapshot) => snapshot.ids.slice(),
        (next) => { idLists.push(next); },
        (previous, next) => previous.length === next.length
      );
      assert.deepStrictEqual(names, [[undefined, undefined, null]]);
      assert.deepStrictEqual(idLists, [[]]);
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'store_select_1', canonicalKey });
      await tick(0);
      pushStoreSnapshot(h, 'store_select_1', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: makeStoreItems(2)
      });
      await tick(0);
      assert.strictEqual(names.length, 2);
      assert.strictEqual(idLists.length, 2);
      const changedOther = makeStoreItems(2);
      changedOther[1] = Object.assign({}, changedOther[1], { name: 'Other' });
      pushStoreSnapshot(h, 'store_select_1', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 2,
        items: changedOther
      });
      await tick(0);
      assert.strictEqual(names.length, 2);
      assert.strictEqual(idLists.length, 2);
      const changedSelected = makeStoreItems(2);
      changedSelected[0] = Object.assign({}, changedSelected[0], { name: 'Selected' });
      pushStoreSnapshot(h, 'store_select_1', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 3,
        items: changedSelected
      });
      await tick(0);
      assert.strictEqual(names.length, 3);
      h.handlers.lifecycle({
        sessionId: 'session.main',
        documentId: 'document.main',
        kind: 'disconnected',
        payload: { connectionEpoch: 2 }
      });
      await tick(80);
      h.respond(h.take('lifecycle.ready'), true, { wireRevision: 1, features: [], connectionEpoch: 2 });
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'store_select_2', canonicalKey });
      await tick(0);
      pushStoreSnapshot(h, 'store_select_2', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 3,
        items: changedSelected
      }, 2);
      await tick(0);
      assert.strictEqual(names.length, 4);
      assert.strictEqual(names[3][2], 'store_select_2');
      stopName();
      pushStoreSnapshot(h, 'store_select_2', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 4,
        items: [Object.assign({}, changedSelected[0], { name: 'Ignored' })]
      }, 2);
      await tick(0);
      assert.strictEqual(names.length, 4);
    }

    async function storeCoalescesSameTurnSnapshotsToLatest() {
      const h = createHarness();
      await h.ready(1);
      const canonicalKey = 'plugin.demo:{}';
      const store = h.webui.state.store('plugin.demo', {});
      const calls = [];
      store.subscribe((snapshot) => { calls.push(snapshot); });
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'store_batch', canonicalKey });
      await tick(0);
      pushStoreSnapshot(h, 'store_batch', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: [{ id: 'item_1', name: 'stale' }]
      });
      pushStoreSnapshot(h, 'store_batch', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 2,
        items: [{ id: 'item_1', name: 'latest' }]
      });
      assert.strictEqual(calls.length, 1);
      await tick(0);
      assert.strictEqual(calls.length, 2);
      assert.strictEqual(store.getSnapshot().snapshotRevision, 2);
      assert.strictEqual(store.getSnapshot().items[0].name, 'latest');
    }

    async function storeSharesThousandItemsWithinBudget() {
      const h = createHarness();
      await h.ready(1);
      const canonicalKey = 'plugin.demo:{}';
      const store = h.webui.state.store('plugin.demo', {});
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'store_perf', canonicalKey });
      await tick(0);
      pushStoreSnapshot(h, 'store_perf', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: makeStoreItems(1000)
      });
      await tick(0);
      const first = store.getSnapshot();
      const changed = makeStoreItems(1000);
      changed[500] = Object.assign({}, changed[500], { name: 'Changed' });
      const started = Date.now();
      pushStoreSnapshot(h, 'store_perf', canonicalKey, {
        key: 'plugin.demo',
        snapshotRevision: 2,
        items: changed
      });
      await tick(0);
      const elapsed = Date.now() - started;
      const second = store.getSnapshot();
      assert.ok(elapsed < 1000, '1000 item structural sharing took ' + elapsed + 'ms');
      assert.strictEqual(second.items[499], first.items[499]);
      assert.notStrictEqual(second.items[500], first.items[500]);
      assert.strictEqual(second.items[501], first.items[501]);
    }

    async function storeSurfacesSubscribeFailureAsErrorSnapshot() {
      const h = createHarness();
      await h.ready(1);
      const store = h.webui.state.store('plugin.denied', { fields: ['id'] });
      await tick(0);
      h.respond(h.take('state.subscribe'), false, {
        code: 'permission_denied',
        message: 'denied',
        retryable: false
      });
      await tick(0);
      const snapshot = store.getSnapshot();
      assert.strictEqual(snapshot.loading, false);
      assert.strictEqual(snapshot.error.code, 'permission_denied');
    }

    async function storeRefreshesMetaWithoutChangingEquivalentSnapshotReference() {
      const h = createHarness();
      await h.ready(1);
      const store = h.webui.state.store('plugin.demo', { fields: ['id'] });
      const calls = [];
      store.subscribe((snapshot, meta) => { calls.push([snapshot, Object.assign({}, meta)]); });
      await tick(0);
      h.respond(h.take('state.subscribe'), true, {
        subscriptionId: 'store_meta_1',
        canonicalKey: 'plugin.demo:{"fields":["id"]}'
      });
      await tick(0);
      pushStoreSnapshot(h, 'store_meta_1', 'plugin.demo:{"fields":["id"]}', {
        key: 'plugin.demo',
        snapshotRevision: 8,
        items: [{ id: 'item_1' }],
        ids: ['item_1']
      });
      await tick(0);
      const live = store.getSnapshot();
      assert.strictEqual(calls.length, 2);
      h.handlers.lifecycle({
        sessionId: 'session.main',
        documentId: 'document.main',
        kind: 'disconnected',
        payload: { connectionEpoch: 2 }
      });
      await tick(80);
      h.respond(h.take('lifecycle.ready'), true, {
        wireRevision: 1,
        features: [],
        connectionEpoch: 2
      });
      await tick(0);
      h.respond(h.take('state.subscribe'), true, {
        subscriptionId: 'store_meta_2',
        canonicalKey: 'plugin.demo:{"fields":["id"]}'
      });
      await tick(0);
      pushStoreSnapshot(h, 'store_meta_2', 'plugin.demo:{"fields":["id"]}', {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: [{ id: 'item_1' }],
        ids: ['item_1']
      }, 2);
      await tick(0);
      assert.strictEqual(calls.length, 3);
      assert.strictEqual(store.getSnapshot(), live);
      assert.strictEqual(calls[2][0], live);
      assert.strictEqual(calls[2][1].subscriptionId, 'store_meta_2');
      assert.strictEqual(live.snapshotRevision, 1);
    }

    async function storeDisposeReleasesHostSubscription() {
      const h = createHarness();
      await h.ready(1);
      const canonicalKey = 'plugin.demo:{"fields":["id"]}';
      const store = h.webui.state.store('plugin.demo', { fields: ['id'] });
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'store_d', canonicalKey });
      await tick(0);
      store.dispose();
      assert.strictEqual(store.disposed, true);
      await tick(0);
      h.respond(h.take('state.unsubscribe'), true, { unsubscribed: true });
    }

    async function storeItemShapeAndTerminalLifecycle() {
      const h = createHarness();
      await h.ready(1);
      const canonicalKey = 'plugin.progress:{}';
      const store = h.webui.state.store('plugin.progress', {}, { shape: 'item' });
      const initial = store.getSnapshot();
      assert.strictEqual(initial.item, null);
      assert.strictEqual('items' in initial, false);
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'store_i', canonicalKey });
      await tick(0);
      pushStoreSnapshot(h, 'store_i', canonicalKey, {
        key: 'plugin.progress',
        snapshotRevision: 1,
        item: { id: 'demo', value: 40 },
        entities: { demo: { source: 'host' } }
      });
      await tick(0);
      assert.strictEqual(store.getSnapshot().item.value, 40);
      assert.strictEqual(store.getSnapshot().entities.demo.source, 'host');
      pushStoreSnapshot(h, 'store_i', canonicalKey, {
        key: 'plugin.progress',
        snapshotRevision: 2,
        item: { id: 'demo', value: 40 },
        entities: { demo: { source: 'host-2' } }
      });
      await tick(0);
      assert.strictEqual(store.getSnapshot().entities.demo.source, 'host-2');
      h.handlers.lifecycle({
        sessionId: 'session.main',
        documentId: 'document.main',
        kind: 'session_closed',
        payload: { connectionEpoch: 1 }
      });
      const terminal = store.getSnapshot();
      assert.strictEqual(terminal.error.code, 'session_closed');
      assert.strictEqual(terminal.loading, false);
      assert.strictEqual(terminal.item.value, 40);
    }
    """
)


def _node_adapter_script(sdk_source: str) -> str:
    websdk_root = _REPO_ROOT / "nexus_web" / "websdk"
    header = textwrap.dedent(
        f"""
        const assert = require('assert');
        const sdkSource = {json.dumps(sdk_source)};
        {_UPSTREAM_HARNESS}
        const NexusWebUIReact = require({json.dumps(str(websdk_root / "nexus-webui-react.js"))});
        const NexusWebUIVue = require({json.dumps(str(websdk_root / "nexus-webui-vue.js"))});
        const NexusWebUISvelte = require({json.dumps(str(websdk_root / "nexus-webui-svelte.js"))});
        """
    )
    return header + _ADAPTER_BEHAVIOR_TESTS


def _node_resource_kit_script() -> str:
    resource_kit = _REPO_ROOT / "nexus_web" / "websdk" / "nexus-resource-kit.js"
    return textwrap.dedent(
        f"""
        const assert = require('assert');
        const NexusResourceKit = require({json.dumps(str(resource_kit))});

        function tick(ms) {{
          return new Promise((resolve) => setTimeout(resolve, ms));
        }}
        function makeError(code) {{
          const error = new Error(code);
          error.name = 'WebUIError';
          error.code = code;
          return error;
        }}
        function arrayBufferFrom(value) {{
          const buffer = Buffer.from(value, 'utf8');
          return buffer.buffer.slice(buffer.byteOffset, buffer.byteOffset + buffer.byteLength);
        }}
        function pngBuffer() {{
          return arrayBufferFrom('not really decoded by the test image mock');
        }}
        function hdrBuffer() {{
          return arrayBufferFrom('#?RADIANCE\\nFORMAT=32-bit_rle_rgbe\\n\\n-Y 1 +X 2\\n');
        }}
        function diagnosticsOf(kind) {{
          return (global.__nexusHostMessageDiagnostics.messages || []).filter((message) => message.kind === kind);
        }}
        function resetBrowserMocks() {{
          global.__nexusHostMessageDiagnostics = {{
            decodeErrors: 0,
            handlerErrors: 0,
            queueDrops: 0,
            droppedMessages: 0,
            messages: []
          }};
          global.__nexusResourceKitCspListenerInstalled = false;
          global.__nexusResourceKitAutoAttached = null;
          global.addEventListener = function(type, listener) {{
            if (type === 'securitypolicyviolation') {{ global.__cspListener = listener; }}
          }};
          global.btoa = function(binary) {{
            return Buffer.from(binary, 'binary').toString('base64');
          }};
          delete global.FileReader;
          global.Image = class FakeImage {{
            set src(value) {{
              this._src = value;
              setTimeout(() => {{
                if (this.onload) {{ this.onload(); }}
              }}, 0);
            }}
            get src() {{ return this._src; }}
          }};
          global.Blob = class FakeBlob {{
            constructor(parts, options) {{
              this.parts = parts;
              this.type = options && options.type || '';
            }}
          }};
          global.URL = {{
            created: [],
            revoked: [],
            createObjectURL(blob) {{
              this.created.push(blob);
              return 'blob:nexus-test-' + this.created.length;
            }},
            revokeObjectURL(url) {{
              this.revoked.push(url);
            }}
          }};
          global.document = {{
            createElement() {{
              return {{
                getContext() {{
                  return {{ drawImage() {{}} }};
                }},
                toDataURL() {{ return 'data:image/png;base64,'; }}
              }};
            }}
          }};
          global.createImageBitmap = function(blob) {{
            return Promise.resolve({{ bitmap: true, blob }});
          }};
        }}
        function createWebUI(options) {{
          options = options || {{}};
          const calls = {{ info: 0, infoOptions: [], arrayBuffer: [] }};
          const oldRef = {{
            resourceId: options.resourceId || 'image.hdr',
            kind: 'image',
            mime: options.mime || 'image/vnd.radiance',
            byteLength: 48,
            revision: 1,
            width: 2,
            height: 1
          }};
          const newRef = Object.assign({{}}, oldRef, {{ revision: 2 }}, options.newRef || {{}});
          const resource = {{
            info(resourceId, requestOptions) {{
              calls.info += 1;
              calls.infoOptions.push(requestOptions);
              assert.strictEqual(resourceId, oldRef.resourceId);
              return Promise.resolve({{ resourceRef: newRef }});
            }},
            arrayBuffer(ref) {{
              calls.arrayBuffer.push(Number(ref.revision));
              if (options.staleOnce && Number(ref.revision) === 1) {{
                return Promise.reject(makeError('resync_required'));
              }}
              if (options.badHeader) {{ return Promise.resolve(arrayBufferFrom('not hdr\\n')); }}
              if (options.imageBytes) {{ return Promise.resolve(pngBuffer()); }}
              return Promise.resolve(hdrBuffer());
            }},
            url() {{
              return Promise.reject(new Error('low-level url should not be used by resource kit tests'));
            }}
          }};
          if (options.freezeResource) {{ Object.freeze(resource); }}
          return {{
            oldRef,
            newRef,
            calls,
            webui: {{
              ready() {{
                return Promise.resolve({{
                  protocolVersion: 1,
                  wireRevision: 7,
                  features: ['resource.info', 'resource.arrayBuffer']
                }});
              }},
              resource
            }}
          }};
        }}

        async function hdrResyncIsCached() {{
          resetBrowserMocks();
          assert.strictEqual(typeof NexusResourceKit.NEXUS_RESOURCE_KIT_VERSION, 'string');
          assert.strictEqual(global.NEXUS_RESOURCE_KIT_VERSION, NexusResourceKit.NEXUS_RESOURCE_KIT_VERSION);
          const fixture = createWebUI({{ staleOnce: true }});
          const kit = NexusResourceKit.createResourceKit(fixture.webui);
          assert.strictEqual(Object.prototype.hasOwnProperty.call(kit, '_latestRefs'), false);
          const webui = NexusResourceKit.attach(fixture.webui);
          assert.strictEqual(webui, fixture.webui);
          assert.strictEqual(typeof webui.resource.loadHDRBytes, 'function');

          const requestOptions = {{ timeoutMs: 123 }};
          const first = await webui.resource.loadHDRBytes(fixture.oldRef, requestOptions);
          assert.strictEqual(first.ref.revision, 2);
          assert.strictEqual(first.meta.format, 'hdr');
          assert.strictEqual(first.meta.width, 2);
          assert.deepStrictEqual(fixture.calls.arrayBuffer, [1, 2]);
          assert.strictEqual(fixture.calls.info, 1);
          assert.strictEqual(fixture.calls.infoOptions[0], requestOptions);

          const second = await webui.resource.loadHDRBytes(fixture.oldRef);
          assert.strictEqual(second.ref.revision, 2);
          assert.deepStrictEqual(fixture.calls.arrayBuffer, [1, 2, 2]);
          assert.strictEqual(fixture.calls.info, 1);

          const thirdRef = Object.assign({{}}, fixture.oldRef, {{ revision: 3 }});
          const third = await webui.resource.loadHDRBytes(thirdRef);
          assert.strictEqual(third.ref.revision, 3);
          const fourth = await webui.resource.loadHDRBytes(fixture.oldRef);
          assert.strictEqual(fourth.ref.revision, 3);
          assert.deepStrictEqual(fixture.calls.arrayBuffer, [1, 2, 2, 3, 3]);
          assert.strictEqual(fixture.calls.info, 1);

          await tick(0);
          assert.ok(diagnosticsOf('resource_kit_ready').some((message) => {{
            return message.version === NexusResourceKit.NEXUS_RESOURCE_KIT_VERSION &&
              message.protocolVersion === 1 &&
              message.wireRevision === 7 &&
              message.readyFeatures.indexOf('resource.arrayBuffer') >= 0;
          }}));
          global.__cspListener({{
            effectiveDirective: 'img-src',
            violatedDirective: 'img-src',
            blockedURI: 'nexus-web://resource/token',
            disposition: 'enforce'
          }});
          assert.strictEqual(diagnosticsOf('resource_kit_csp_violation').length, 1);
        }}

        async function hdrHeaderIsValidated() {{
          resetBrowserMocks();
          const fixture = createWebUI({{ badHeader: true }});
          const webui = NexusResourceKit.attach(fixture.webui);
          const result = await Promise.allSettled([webui.resource.loadHDRBytes(fixture.oldRef)]);
          assert.strictEqual(result[0].status, 'rejected');
          assert.strictEqual(result[0].reason.code, 'invalid_params');
        }}

        async function invalidRefsRejectAsPromises() {{
          resetBrowserMocks();
          const fixture = createWebUI();
          const webui = NexusResourceKit.attach(fixture.webui);
          const nonImage = webui.resource.loadImage({{
            resourceId: 'file.txt',
            kind: 'file',
            mime: 'text/plain',
            byteLength: 4,
            revision: 1
          }});
          assert.strictEqual(typeof nonImage.then, 'function');
          const hdrAsImage = webui.resource.loadImage(fixture.oldRef);
          assert.strictEqual(typeof hdrAsImage.then, 'function');
          const result = await Promise.allSettled([nonImage, hdrAsImage]);
          assert.strictEqual(result[0].status, 'rejected');
          assert.strictEqual(result[0].reason.code, 'invalid_params');
          assert.strictEqual(result[1].status, 'rejected');
          assert.strictEqual(result[1].reason.code, 'invalid_params');
        }}

        async function fileReaderDataUrlPathIsCovered() {{
          resetBrowserMocks();
          let readAsDataUrlCalls = 0;
          global.btoa = function() {{
            throw new Error('btoa should not be used when FileReader is available');
          }};
          global.FileReader = class FakeFileReader {{
            readAsDataURL(blob) {{
              readAsDataUrlCalls += 1;
              this.result = 'data:' + blob.type + ';base64,ZmFrZQ==';
              setTimeout(() => {{
                if (this.onload) {{ this.onload(); }}
              }}, 0);
            }}
          }};
          const fixture = createWebUI({{ imageBytes: true, mime: 'image/png', resourceId: 'image.filereader' }});
          const webui = NexusResourceKit.attach(fixture.webui);
          const image = await webui.resource.loadImage(fixture.oldRef);
          assert.strictEqual(readAsDataUrlCalls, 1);
          assert.strictEqual(image.meta.transport, 'data_url');
          assert.ok(image.image.src.startsWith('data:image/png;base64,'));
          assert.strictEqual(global.URL.created.length, 0);
        }}

        async function dataUrlThenBlobDecodeFailureRejects() {{
          resetBrowserMocks();
          const seenSrc = [];
          global.Image = class FailingImage {{
            set src(value) {{
              this._src = value;
              seenSrc.push(value);
              setTimeout(() => {{
                if (this.onerror) {{ this.onerror(new Error('decode failed')); }}
              }}, 0);
            }}
            get src() {{ return this._src; }}
          }};
          const fixture = createWebUI({{ imageBytes: true, mime: 'image/png', resourceId: 'image.decode_failure' }});
          const webui = NexusResourceKit.attach(fixture.webui);
          const result = await Promise.allSettled([webui.resource.loadImage(fixture.oldRef)]);
          assert.strictEqual(result[0].status, 'rejected');
          assert.strictEqual(result[0].reason.code, 'resource_not_available');
          assert.ok(seenSrc[0].startsWith('data:image/png;base64,'));
          assert.strictEqual(seenSrc[1], 'blob:nexus-test-1');
          assert.strictEqual(global.URL.created.length, 1);
          assert.deepStrictEqual(global.URL.revoked, ['blob:nexus-test-1']);
        }}

        async function refreshedRefIsValidated() {{
          resetBrowserMocks();
          const fixture = createWebUI({{ staleOnce: true, newRef: {{ mime: 'image/png' }} }});
          const webui = NexusResourceKit.attach(fixture.webui);
          const result = await Promise.allSettled([webui.resource.loadHDRBytes(fixture.oldRef)]);
          assert.strictEqual(result[0].status, 'rejected');
          assert.strictEqual(result[0].reason.code, 'invalid_params');
        }}

        async function imageAndBitmapReturnRefAndMeta() {{
          resetBrowserMocks();
          const fixture = createWebUI({{ imageBytes: true, mime: 'image/png', resourceId: 'image.preview' }});
          const webui = NexusResourceKit.attach(fixture.webui);
          const image = await webui.resource.loadImage(fixture.oldRef);
          assert.strictEqual(image.ref.revision, 1);
          assert.strictEqual(image.meta.transport, 'data_url');
          assert.strictEqual(image.meta.canvasExportable, true);
          assert.ok(image.image instanceof global.Image);
          assert.deepStrictEqual(fixture.calls.arrayBuffer, [1]);
          assert.strictEqual(global.URL.created.length, 0);

          const bitmap = await webui.resource.loadImageBitmap(fixture.oldRef);
          assert.strictEqual(bitmap.ref.revision, 1);
          assert.strictEqual(bitmap.meta.transport, 'blob');
          assert.strictEqual(bitmap.bitmap.bitmap, true);

          resetBrowserMocks();
          global.URL.createObjectURL = function() {{
            throw new Error('blob unavailable');
          }};
          const fallbackFixture = createWebUI({{ imageBytes: true, mime: 'image/png', resourceId: 'image.fallback' }});
          const fallbackWebUI = NexusResourceKit.attach(fallbackFixture.webui);
          const fallbackImage = await fallbackWebUI.resource.loadImage(fallbackFixture.oldRef);
          assert.strictEqual(fallbackImage.meta.transport, 'data_url');
          assert.ok(fallbackImage.image.src.startsWith('data:image/png;base64,'));
        }}

        async function attachFallsBackWhenResourceObjectIsFrozen() {{
          resetBrowserMocks();
          const fixture = createWebUI({{ freezeResource: true }});
          const wrapped = NexusResourceKit.attach(fixture.webui);
          assert.notStrictEqual(wrapped, fixture.webui);
          assert.strictEqual(fixture.webui.resource.loadHDRBytes, undefined);
          assert.strictEqual(typeof wrapped.resource.loadHDRBytes, 'function');
          const result = await wrapped.resource.loadHDRBytes(fixture.oldRef);
          assert.strictEqual(result.ref.revision, 1);
        }}

        async function readonlyVersionMarkerDoesNotForceWrapper() {{
          resetBrowserMocks();
          const fixture = createWebUI();
          Object.defineProperty(fixture.webui.resource, '__nexusResourceKitVersion', {{
            value: 'locked',
            writable: false,
            configurable: false
          }});
          const attached = NexusResourceKit.attach(fixture.webui);
          assert.strictEqual(attached, fixture.webui);
          assert.strictEqual(typeof attached.resource.loadImage, 'function');
          assert.strictEqual(typeof attached.resource.loadHDRBytes, 'function');
          assert.strictEqual(attached.resource.__nexusResourceKitVersion, 'locked');
        }}

        async function main() {{
          await hdrResyncIsCached();
          await hdrHeaderIsValidated();
          await invalidRefsRejectAsPromises();
          await fileReaderDataUrlPathIsCovered();
          await dataUrlThenBlobDecodeFailureRejects();
          await refreshedRefIsValidated();
          await imageAndBitmapReturnRefAndMeta();
          await attachFallsBackWhenResourceObjectIsFrozen();
          await readonlyVersionMarkerDoesNotForceWrapper();
        }}

        main().catch((error) => {{
          console.error(error && error.stack ? error.stack : error);
          process.exit(1);
        }});
        """
    )


_ADAPTER_BEHAVIOR_TESTS = textwrap.dedent(
    """
    function encode(value) {
      return Buffer.from(JSON.stringify(value), 'utf8').toString('base64');
    }
    function decode(payload64) {
      return JSON.parse(Buffer.from(payload64, 'base64').toString('utf8'));
    }
    function tick(ms) {
      return new Promise((resolve) => setTimeout(resolve, ms)).then(() => { if (window.flushUpstream) window.flushUpstream(); });
    }
    function createHarness() {
      const sent = [];
      const handlers = {};
      global.btoa = (value) => Buffer.from(value, 'binary').toString('base64');
      global.atob = (value) => Buffer.from(value, 'base64').toString('binary');
      global.window = {
        setTimeout,
        clearTimeout,
        registerHostMessageHandler(channel, handler) {
          handlers[channel] = handler;
          (this.__nexusHostMessageDispatchers[channel] = this.__nexusHostMessageDispatchers[channel] || []).push(handler);
        },
        __nexusHostMessageDispatchers: {},
        nexusWebUIPostMessage(payload64) {
          sent.push(decode(payload64));
          return true;
        }
      };
      eval(sdkSource);
      const receive = window.testNativeReceivers[0];
      function take(method) {
        window.flushUpstream();
        const index = sent.findIndex((message) => message.method === method);
        assert.notStrictEqual(index, -1, 'missing request ' + method + ' in ' + JSON.stringify(sent));
        return sent.splice(index, 1)[0];
      }
      function respond(request, ok, body) {
        const envelope = {
          protocolVersion: 1,
          messageType: 'response',
          requestId: request.requestId,
          sessionId: request.sessionId,
          documentId: request.documentId,
          channel: request.channel,
          method: request.method,
          ok
        };
        if (ok) {
          envelope.result = body;
        } else {
          envelope.error = Object.assign({ retryable: false }, body);
        }
        receive(encode(envelope));
      }
      async function ready(epoch) {
        const promise = window.__nexusWebUI.ready();
        await tick(0);
        respond(take('lifecycle.ready'), true, { wireRevision: 1, features: [], connectionEpoch: epoch });
        await promise;
      }
      return { sent, handlers, webui: window.__nexusWebUI, take, respond, ready };
    }

    function pushSnapshot(h, subscriptionId, canonicalKey, snapshot) {
      h.handlers.state({
        sessionId: 'session.main',
        documentId: 'document.main',
        kind: 'state.snapshot',
        payload: {
          subscriptionId: subscriptionId,
          canonicalKey: canonicalKey,
          connectionEpoch: 1,
          snapshot: snapshot
        }
      });
    }

    // Minimal hook runtime driving the exact React APIs the adapter consumes
    // (useRef / useCallback / useSyncExternalStore). render(fn) simulates one
    // render pass; the commit-phase subscribe is invoked explicitly by tests.
    function createHookRuntime() {
      const slots = [];
      let cursor = 0;
      function sameDeps(left, right) {
        if (!left || !right || left.length !== right.length) { return false; }
        for (let index = 0; index < left.length; index += 1) {
          if (!Object.is(left[index], right[index])) { return false; }
        }
        return true;
      }
      const React = {
        useRef(initial) {
          if (!(cursor in slots)) { slots[cursor] = { ref: { current: initial } }; }
          return slots[cursor++].ref;
        },
        useCallback(fn, deps) {
          if (!(cursor in slots) || !sameDeps(slots[cursor].deps, deps)) {
            slots[cursor] = { fn, deps };
          }
          return slots[cursor++].fn;
        },
        useSyncExternalStore(subscribe, getSnapshot) {
          if (!(cursor in slots)) { slots[cursor] = { external: true }; }
          const slot = slots[cursor++];
          slot.external = true;
          slot.subscribe = subscribe;
          slot.getSnapshot = getSnapshot;
          return getSnapshot();
        }
      };
      function render(fn) {
        cursor = 0;
        return fn();
      }
      function externalSlot() {
        return slots.find((slot) => slot && slot.external);
      }
      return { React, render, externalSlot };
    }

    const CANONICAL_KEY = 'plugin.demo:{"fields":["id"]}';

    async function reactHookDeliversStoreSnapshots() {
      const h = createHarness();
      await h.ready(1);
      const rt = createHookRuntime();
      const hooks = NexusWebUIReact.createWebUIHooks(rt.React, h.webui);
      const first = rt.render(() => hooks.useWebUIState('plugin.demo', { fields: ['id'] }));
      const second = rt.render(() => hooks.useWebUIState('plugin.demo', { fields: ['id'] }));
      assert.strictEqual(first.loading, true);
      assert.strictEqual(first, second);
      const slot = rt.externalSlot();
      let notified;
      const cleanup = slot.subscribe(() => { notified = slot.getSnapshot(); });
      assert.ok(notified && notified.loading, 'React did not receive the initial loading snapshot');
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'react_1', canonicalKey: CANONICAL_KEY });
      await tick(0);
      const beforeUpdate = notified;
      pushSnapshot(h, 'react_1', CANONICAL_KEY, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: [{ id: 'item_1' }],
        ids: ['item_1']
      });
      await tick(0);
      const live = notified;
      assert.notStrictEqual(live, beforeUpdate, 'React did not receive the pushed snapshot');
      assert.strictEqual(live.loading, false);
      assert.deepStrictEqual(live.items.map((item) => item.id), ['item_1']);
      assert.strictEqual(rt.render(() => hooks.useWebUIState('plugin.demo', { fields: ['id'] })), live);
      // Repeated reads while data is unchanged must keep the same reference.
      assert.strictEqual(slot.getSnapshot(), live);
      assert.strictEqual(slot.getSnapshot(), live);
      cleanup();
      await tick(0);
      h.respond(h.take('state.unsubscribe'), true, { unsubscribed: true });
    }

    async function reactHookSwitchesQueryAndShapeSafelyOnFirstRender() {
      const h = createHarness();
      await h.ready(1);
      const rt = createHookRuntime();
      const hooks = NexusWebUIReact.createWebUIHooks(rt.React, h.webui);
      const queryA = { filter: { type: 'MESH' } };
      const queryB = { filter: { type: 'LIGHT' } };
      const keyA = 'plugin.demo:{"filter":{"type":"MESH"}}';
      const keyB = 'plugin.demo:{"filter":{"type":"LIGHT"}}';

      // Mount query A (list shape) and receive live items.
      const initA = rt.render(() => hooks.useWebUIState('plugin.demo', queryA));
      assert.strictEqual(initA.loading, true);
      assert.ok(Array.isArray(initA.items));
      const slot = rt.externalSlot();
      const cleanupA = slot.subscribe(() => {});
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'sub_a', canonicalKey: keyA });
      await tick(0);
      pushSnapshot(h, 'sub_a', keyA, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: [{ id: 'cube' }],
        ids: ['cube']
      });
      await tick(0);
      const liveA = rt.render(() => hooks.useWebUIState('plugin.demo', queryA));
      assert.strictEqual(liveA.loading, false);
      assert.deepStrictEqual(liveA.items.map((item) => item.id), ['cube']);

      // 1) Switch only query parameters (A -> B): first render before commit
      // must return a stable loading list placeholder, never query A's items.
      const firstB = rt.render(() => hooks.useWebUIState('plugin.demo', queryB));
      const firstBAgain = rt.render(() => hooks.useWebUIState('plugin.demo', queryB));
      assert.strictEqual(firstB.loading, true);
      assert.deepStrictEqual(firstB.items, []);
      assert.strictEqual(firstB, firstBAgain);
      assert.strictEqual(slot.getSnapshot(), firstB);
      // Even if store A pushes an update before cleanup runs, query B's
      // getSnapshot still ignores store A.
      pushSnapshot(h, 'sub_a', keyA, {
        key: 'plugin.demo',
        snapshotRevision: 2,
        items: [{ id: 'cube_2' }],
        ids: ['cube_2']
      });
      await tick(0);
      assert.strictEqual(slot.getSnapshot(), firstB);

      // Commit transition: old store A is disposed and store B subscribes.
      cleanupA();
      let notifiedB;
      const cleanupB = slot.subscribe(() => { notifiedB = slot.getSnapshot(); });
      assert.ok(notifiedB && notifiedB.loading);
      await tick(0);
      h.respond(h.take('state.unsubscribe'), true, { unsubscribed: true });
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'sub_b', canonicalKey: keyB });
      await tick(0);
      pushSnapshot(h, 'sub_b', keyB, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: [{ id: 'sun' }],
        ids: ['sun']
      });
      await tick(0);
      const liveB = rt.render(() => hooks.useWebUIState('plugin.demo', queryB));
      assert.strictEqual(liveB.loading, false);
      assert.deepStrictEqual(liveB.items.map((item) => item.id), ['sun']);
      assert.strictEqual(slot.getSnapshot(), liveB);

      // 2) Switch only snapshot shape (list -> item) with the same key & query:
      // first render must already have item shape (item: null, no items array).
      const firstItem = rt.render(() => hooks.useWebUIState('plugin.demo', queryB, { shape: 'item' }));
      const firstItemAgain = rt.render(() => hooks.useWebUIState('plugin.demo', queryB, { shape: 'item' }));
      assert.strictEqual(firstItem.loading, true);
      assert.strictEqual(firstItem.item, null);
      assert.strictEqual(Object.prototype.hasOwnProperty.call(firstItem, 'item'), true);
      assert.strictEqual(Object.prototype.hasOwnProperty.call(firstItem, 'items'), false);
      assert.strictEqual(firstItem, firstItemAgain);

      cleanupB();
      const cleanupItem = slot.subscribe(() => {});
      await tick(0);
      h.respond(h.take('state.unsubscribe'), true, { unsubscribed: true });
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'sub_item', canonicalKey: keyB });
      await tick(0);
      pushSnapshot(h, 'sub_item', keyB, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        item: { id: 'sun', energy: 5 }
      });
      await tick(0);
      const liveItem = rt.render(() => hooks.useWebUIState('plugin.demo', queryB, { shape: 'item' }));
      assert.strictEqual(liveItem.loading, false);
      assert.deepStrictEqual(liveItem.item, { id: 'sun', energy: 5 });
      assert.strictEqual(slot.getSnapshot(), liveItem);

      // 3) Switch shape back (item -> list): first render must have list shape.
      const backToList = rt.render(() => hooks.useWebUIState('plugin.demo', queryB, { shape: 'list' }));
      assert.strictEqual(backToList.loading, true);
      assert.deepStrictEqual(backToList.items, []);
      assert.strictEqual(Object.prototype.hasOwnProperty.call(backToList, 'item'), false);

      cleanupItem();
      await tick(0);
      h.respond(h.take('state.unsubscribe'), true, { unsubscribed: true });
    }

    async function reactHookHandlesStrictModeAndInterruptedRenders() {
      const h = createHarness();
      await h.ready(1);
      const rt = createHookRuntime();
      const hooks = NexusWebUIReact.createWebUIHooks(rt.React, h.webui);
      const queryA = { fields: ['id'] };
      const keyA = CANONICAL_KEY;

      // StrictMode mount: render twice without creating a store, then
      // subscribe -> cleanup -> re-subscribe.
      const pre1 = rt.render(() => hooks.useWebUIState('plugin.demo', queryA));
      const pre2 = rt.render(() => hooks.useWebUIState('plugin.demo', queryA));
      assert.strictEqual(pre1, pre2);
      assert.strictEqual(h.sent.length, 0);

      const slot = rt.externalSlot();
      const cleanup1 = slot.subscribe(() => {});
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'strict_1', canonicalKey: keyA });
      await tick(0);
      cleanup1();
      await tick(0);
      h.respond(h.take('state.unsubscribe'), true, { unsubscribed: true });

      const cleanup2 = slot.subscribe(() => {});
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'strict_2', canonicalKey: keyA });
      await tick(0);
      pushSnapshot(h, 'strict_2', keyA, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: [{ id: 'strict_item' }],
        ids: ['strict_item']
      });
      await tick(0);
      const liveStrict = rt.render(() => hooks.useWebUIState('plugin.demo', queryA));
      assert.strictEqual(liveStrict.loading, false);
      assert.deepStrictEqual(liveStrict.items.map((item) => item.id), ['strict_item']);

      // Interrupted render: render a different query/shape without committing,
      // then return to query A. No new subscription is opened and store A stays alive.
      const sentBeforeInterrupted = h.sent.length;
      const aborted = rt.render(() => hooks.useWebUIState('plugin.demo', { id: 'obj_9' }, { shape: 'item' }));
      assert.strictEqual(aborted.loading, true);
      assert.strictEqual(aborted.item, null);
      assert.strictEqual(h.sent.length, sentBeforeInterrupted);

      const resumedA = rt.render(() => hooks.useWebUIState('plugin.demo', queryA));
      assert.strictEqual(resumedA, liveStrict);
      pushSnapshot(h, 'strict_2', keyA, {
        key: 'plugin.demo',
        snapshotRevision: 2,
        items: [{ id: 'strict_item_2' }],
        ids: ['strict_item_2']
      });
      await tick(0);
      const updatedA = rt.render(() => hooks.useWebUIState('plugin.demo', queryA));
      assert.deepStrictEqual(updatedA.items.map((item) => item.id), ['strict_item_2']);

      // Out-of-order cleanup: cleanup2 only disposes its own store and must not
      // clear a newer active entry if another subscribe already replaced it.
      // Because both stores share the same bridge localQueryKey, refCount goes
      // 1 -> 2 on subscribe and 2 -> 1 on cleanup2 without dropping strict_2.
      const subscribeFn = slot.subscribe;
      const cleanup3 = subscribeFn(() => {});
      await tick(0);
      assert.strictEqual(h.sent.length, 0);
      cleanup2();
      await tick(0);
      assert.strictEqual(h.sent.length, 0);
      pushSnapshot(h, 'strict_2', keyA, {
        key: 'plugin.demo',
        snapshotRevision: 3,
        items: [{ id: 'strict_item_3' }],
        ids: ['strict_item_3']
      });
      await tick(0);
      const live3 = rt.render(() => hooks.useWebUIState('plugin.demo', queryA));
      assert.strictEqual(live3.loading, false);
      assert.deepStrictEqual(live3.items.map((item) => item.id), ['strict_item_3']);

      cleanup3();
      await tick(0);
      h.respond(h.take('state.unsubscribe'), true, { unsubscribed: true });
    }

    async function vueComposableTracksStoreSnapshots() {
      const h = createHarness();
      await h.ready(1);
      const disposers = [];
      const fakeVue = {
        shallowRef(value) { return { value }; },
        getCurrentScope() { return {}; },
        onScopeDispose(fn) { disposers.push(fn); }
      };
      const composables = NexusWebUIVue.createWebUIComposables(fakeVue, h.webui);
      const bound = composables.useWebUIState('plugin.demo', { fields: ['id'] });
      assert.strictEqual(bound.snapshot.value.loading, true);
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'vue_1', canonicalKey: CANONICAL_KEY });
      await tick(0);
      pushSnapshot(h, 'vue_1', CANONICAL_KEY, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: [{ id: 'item_1' }],
        ids: ['item_1']
      });
      await tick(0);
      assert.strictEqual(bound.snapshot.value.loading, false);
      assert.deepStrictEqual(bound.snapshot.value.items.map((item) => item.id), ['item_1']);
      assert.strictEqual(disposers.length, 1);
      disposers.forEach((dispose) => dispose());
      assert.strictEqual(bound.store.disposed, true);
      await tick(0);
      h.respond(h.take('state.unsubscribe'), true, { unsubscribed: true });
    }

    async function svelteStoreFollowsStoreContract() {
      const h = createHarness();
      await h.ready(1);
      const stores = NexusWebUISvelte.createWebUIStores(h.webui);
      const store = stores.stateStore('plugin.demo', { fields: ['id'] });
      const seen = [];
      const unsubscribe = store.subscribe((snapshot) => { seen.push(snapshot); });
      assert.strictEqual(typeof unsubscribe, 'function');
      assert.strictEqual(seen.length, 1);
      assert.strictEqual(seen[0].loading, true);
      await tick(0);
      h.respond(h.take('state.subscribe'), true, { subscriptionId: 'svelte_1', canonicalKey: CANONICAL_KEY });
      await tick(0);
      pushSnapshot(h, 'svelte_1', CANONICAL_KEY, {
        key: 'plugin.demo',
        snapshotRevision: 1,
        items: [{ id: 'item_1' }],
        ids: ['item_1']
      });
      await tick(0);
      assert.strictEqual(seen.length, 2);
      assert.strictEqual(seen[1].loading, false);
      unsubscribe();
      pushSnapshot(h, 'svelte_1', CANONICAL_KEY, {
        key: 'plugin.demo',
        snapshotRevision: 2,
        items: [],
        ids: []
      });
      await tick(0);
      assert.strictEqual(seen.length, 2);
      store.dispose();
      await tick(0);
      h.respond(h.take('state.unsubscribe'), true, { unsubscribed: true });
    }

    async function main() {
      await reactHookDeliversStoreSnapshots();
      await reactHookSwitchesQueryAndShapeSafelyOnFirstRender();
      await reactHookHandlesStrictModeAndInterruptedRenders();
      await vueComposableTracksStoreSnapshots();
      await svelteStoreFollowsStoreContract();
    }

    main().catch((error) => {
      console.error(error && error.stack ? error.stack : error);
      process.exit(1);
    });
    """
)
