"""Delivered interaction initialization, failure and page-owned teardown."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from qa.tests._paths import REPO_ROOT


def test_delivered_interactions_initialize_and_release(tmp_path: Path) -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required for interaction lifecycle checks."
    root = REPO_ROOT / "nexus_web/runtime/preload_resources"
    sources = [
        (root / name).read_text(encoding="utf-8")
        for name in ("webui_receiver.js", "webui_bridge.generated.js", "webui_interaction.generated.js")
    ]
    script = tmp_path / "interaction_lifecycle.js"
    script.write_text("const sources = " + json.dumps(sources) + ";\n" + _BEHAVIOR, encoding="utf-8")
    result = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "interaction lifecycle complete", "Asynchronous checks did not finish."


_BEHAVIOR = (
    Path(__file__).with_name("_upstream_harness.js").read_text(encoding="utf-8")
    + r"""
const assert = require('assert');
const vm = require('vm');
const tick = () => new Promise(resolve => setImmediate(resolve));
function page(options = {}) {
  let sequence = 0, resolveFonts;
  const targets = [], observers = [], timers = new Map(), frames = new Map(), results = [], sent = [];
  function fail(stage) { if (options.failure === stage) throw new Error(stage); }
  function events(name) {
    const listeners = new Map();
    const target = {
      listeners,
      addEventListener(type, callback) {
        if (!listeners.has(type)) listeners.set(type, new Set());
        listeners.get(type).add(callback); fail(name + ':' + type);
      },
      removeEventListener(type, callback) {
        listeners.get(type)?.delete(callback);
        if (options.cleanupFailure && name === 'document' && type === 'scroll') throw undefined;
      },
      dispatch(type, event = {}) { [...(listeners.get(type) || [])].forEach(callback => callback(event)); },
      count() { return [...listeners.values()].reduce((count, set) => count + set.size, 0); }
    };
    targets.push(target); return target;
  }
  class HTMLSelectElement {
    constructor() {
      this.disabled = false; this.isConnected = true; this.multiple = false; this.size = 0; this.selectedIndex = 0;
      this.options = [{textContent:'one',disabled:false,selected:true}, {textContent:'two',disabled:false}];
    }
    matches() { return false; }
    getRootNode() { return document; }
    getBoundingClientRect() { return {left:0,top:0,width:20,height:20}; }
    dispatchEvent() { throw new Error('select callback survived disposal'); }
    focus() {}
  }
  function observer(name) {
    return class {
      constructor(callback) { fail(name); this.callback = callback; observers.push(this); this.active = false; }
      observe() { this.active = true; fail(name + ':observe'); }
      disconnect() { this.active = false; }
    };
  }
  const root = {contains:() => true};
  const document = Object.assign(events('document'), {
    documentElement: options.deferred ? null : root,
    querySelectorAll(selector) { if (selector === '[data-nexus-window]') fail('collect'); return []; },
    fonts: Object.assign(events('fonts'), {ready:new Promise(resolve => {resolveFonts = resolve;})})
  });
  const dpr = events('dpr'), viewport = events('viewport');
  const context = vm.createContext({
    ...events('window'), document, HTMLSelectElement,
    MutationObserver:observer('mutation'), ResizeObserver:observer('resize'),
    devicePixelRatio:1, innerWidth:300, innerHeight:200, visualViewport:viewport,
    matchMedia:() => dpr,
    btoa:value => Buffer.from(value,'binary').toString('base64'),
    atob:value => Buffer.from(value,'base64').toString('binary'),
    setTimeout(callback) { const id = ++sequence; timers.set(id,callback); return id; },
    clearTimeout(id) { timers.delete(id); },
    requestAnimationFrame(callback) { const id = ++sequence; frames.set(id,callback); return id; },
    cancelAnimationFrame(id) { frames.delete(id); },
    nexusWebUIPostMessage(raw) {
      const message = JSON.parse(Buffer.from(raw,'base64').toString());
      if (message.method === 'interaction.update') { fail('post'); if (options.rejectPost) return false; }
      sent.push(message); return true;
    }
  });
  vm.runInContext('window = globalThis',context);
  if (options.nativeSelect) context.nexusWebUINativeSelect = () => { throw new Error('late native menu'); };
  let cleanup, installError;
  const parameters = {registerReceiver() {}, protocolVersion:1,sessionId:'s',documentId:'d',initializationComplete:ok => results.push(ok),communicationFailed:() => { options.communicationFailures = (options.communicationFailures || 0) + 1; if (cleanup) cleanup(); }};
  connectUpstream(context, parameters);
  const receiver = vm.runInContext(sources[0],context)(parameters);
  const bridge = vm.runInContext(sources[1],context)(parameters);
  const interaction = context.__nexusWebUIInteraction;
  const install = vm.runInContext(sources[2],context);
  assert.strictEqual(interaction.schedule,undefined,'evaluation performed installation');
  if (options.missingPost) delete context.nexusWebUIPostMessage;
  try { cleanup = install(parameters); } catch (error) { installError = error; }
  context.flushUpstream();
  function release() { try { if (cleanup) cleanup(); } finally { bridge(); receiver(); } }
  function released() {
    assert.strictEqual(targets.reduce((count,target) => count + target.count(),0),0);
    assert.strictEqual(observers.some(item => item.active),false);
    assert.strictEqual(timers.size,0); assert.strictEqual(frames.size,0);
  }
  return {options,context,document,root,results,sent,cleanup,release,released,installError,interaction,
          frames,timers,dpr,observers,resolveFonts,HTMLSelectElement};
}
async function startupAndRelease() {
  for (const deferred of [false,true]) {
    const p = page({deferred}); assert.ifError(p.installError);
    if (deferred) {
      assert.deepStrictEqual(p.results,[]); assert.strictEqual(p.sent.length,1);
      p.document.documentElement = p.root; p.document.dispatch('DOMContentLoaded');
      p.document.dispatch('DOMContentLoaded');
    }
    assert.deepStrictEqual(p.results,[true]);
    p.context.flushUpstream();
    const snapshots = p.sent.filter(message => message.method === 'interaction.update');
    assert.strictEqual(snapshots.length,1); assert.strictEqual(snapshots[0].documentId,'d');
    assert.strictEqual(p.frames.size,0,'first snapshot depends on animation frames');
    const schedule = p.interaction.schedule, dprCallback = [...p.dpr.listeners.get('change')][0];
    schedule(); assert.strictEqual(p.frames.size,1);
    const queued = [...p.frames.values()];
    const mutations = p.observers.map(observer => observer.callback);
    const replacement = () => {};
    p.interaction.schedule = replacement;
    p.release(); p.release(); p.released();
    assert.strictEqual(p.interaction.schedule,replacement,'removed a page-owned replacement');
    assert.strictEqual(p.interaction.__nexusSnapshotDispose,undefined);
    queued.forEach(callback => callback()); mutations.forEach(callback => callback([]));
    dprCallback(); schedule(); p.resolveFonts(); await tick(); p.released();
    assert.strictEqual(p.sent.filter(message => message.method === 'interaction.update').length,1);
  }
  const pending = page({deferred:true}), other = page();
  const late = [...pending.document.listeners.get('DOMContentLoaded')][0];
  pending.release(); pending.document.documentElement = pending.root; late();
  pending.resolveFonts(); await tick(); pending.released(); assert.deepStrictEqual(pending.results,[]);
  assert.deepStrictEqual(other.results,[true]); other.release(); other.released();
}
async function installationFailures() {
  for (const deferred of [false,true]) {
    for (const failure of ['mutation','mutation:observe','resize:observe','document:scroll',
                           'fonts:loadingdone','viewport:resize','dpr:change','collect']) {
      const p = page({deferred,failure});
      if (deferred) {
        assert.ifError(p.installError); p.document.documentElement = p.root;
        p.document.dispatch('DOMContentLoaded'); assert.deepStrictEqual(p.results,[false]);
      } else { assert.match(p.installError.message,new RegExp(failure)); assert.deepStrictEqual(p.results,[]); }
      assert.strictEqual(p.interaction.schedule,undefined); p.release(); p.resolveFonts(); await tick(); p.released();
    }
    for (const failure of ['missingPost']) {
      const p = page({deferred,[failure]:true});
      if (deferred) {
        p.document.documentElement = p.root; p.document.dispatch('DOMContentLoaded');
        assert.strictEqual(p.options.communicationFailures,1);
      } else assert.match(p.installError.message,/transport is unavailable/);
      p.release(); p.released();
    }
  }
}
async function selectTimersAndCleanupFailure() {
  const p = page({nativeSelect:true}); assert.ifError(p.installError);
  const select = new p.HTMLSelectElement();
  const event = {target:select,button:0,preventDefault(){},stopPropagation(){},stopImmediatePropagation(){}};
  for (const modifiers of [{ctrlKey:true}, {metaKey:true}, {shiftKey:true}, {altKey:true}, {isComposing:true}, {defaultPrevented:true}]) {
    p.document.dispatch('keydown',{...event,key:'Enter',...modifiers,
      preventDefault(){ throw new Error('select consumed a page shortcut'); }});
  }
  for (const key of [' ', 'Enter', 'ArrowDown']) {
    for (const altKey of [false,true]) {
      let claimed = false;
      p.document.dispatch('keydown',{...event,key,altKey,preventDefault(){ claimed = true; }});
      assert.strictEqual(claimed,!altKey || key === 'ArrowDown');
    }
  }
  p.document.dispatch('pointerdown',event); p.document.dispatch('pointerup',event);
  assert.ok(p.timers.size >= 3);
  const pendingTimers = [...p.timers.values()];
  const receive = p.context.__nexusHostMessageDispatchers['@nexus.native_select'][0];
  p.options.cleanupFailure = true;
  let failed = false;
  try { p.release(); } catch (error) { failed = true; assert.strictEqual(error,undefined); }
  assert.strictEqual(failed,true); p.released();
  pendingTimers.forEach(callback => callback());
  receive({version:2,sequence:1,elementKey:'select_1',status:'selected',selectedIndex:1});
  p.resolveFonts(); await tick(); p.released();
}
async function geometrySnapshotsWhileHandshakeIsPending() {
  const p = page(); assert.ifError(p.installError);
  const pending = p.context.__nexusWebUI.action.call('plugin.probe',{}).catch(() => {});
  for (let width = 301; width <= 308; width++) {
    p.context.innerWidth = width; p.interaction.schedule();
    [...p.frames.entries()].forEach(([id,callback]) => { p.frames.delete(id); callback(); });
    if (typeof p.interaction.schedule !== 'function') break;
  }
  assert.strictEqual(p.options.communicationFailures || 0,0,'geometry updates ended a page waiting for handshake');
  p.context.flushUpstream();
  const snapshots = p.sent.filter(message => message.method === 'interaction.update');
  assert.strictEqual(snapshots.length,2,'complete unsent geometry snapshots were not coalesced');
  assert.strictEqual(snapshots[1].documentMetrics.cssWidth,308);
  p.release(); await pending; p.released();
}
async function geometrySnapshotSurvivesEarlyBusinessLoad() {
  for (const deferred of [false,true]) {
    const p = page({deferred}); assert.ifError(p.installError);
    const pending = [0,1,2].map(value => p.context.__nexusWebUI.action.call('plugin.probe',{value}).catch(error => error.code));
    if (deferred) {
      p.document.documentElement = p.root; p.document.dispatch('DOMContentLoaded');
    } else {
      p.interaction.schedule();
      [...p.frames.entries()].forEach(([id,callback]) => { p.frames.delete(id); callback(); });
    }
    assert.deepStrictEqual(p.results,[true],'business admission prevented DOM initialization');
    assert.strictEqual(p.options.communicationFailures || 0,0,'business admission prevented a layout snapshot');
    p.context.flushUpstream(); p.release();
    const outcomes = await Promise.all(pending);
    assert.strictEqual(outcomes[2],'rate_limited','excess work must be rejected before admission');
    p.released();
  }
}
async function main() {
  for (const failure of ['rejectPost','missingPost']) {
    const p = page({}); assert.ifError(p.installError); assert.deepStrictEqual(p.results,[true]);
    p.options[failure] = true;
    if (failure === 'missingPost') delete p.context.nexusWebUIPostMessage;
    p.interaction.schedule();
    const callbacks = [...p.frames.entries()]; callbacks.forEach(([id,callback]) => { p.frames.delete(id); callback(); });
    p.context.flushUpstream();
    assert.strictEqual(p.options.communicationFailures,1);
    assert.strictEqual(p.interaction.schedule,undefined);
    p.release(); p.released();
  }
  await startupAndRelease(); await installationFailures(); await selectTimersAndCleanupFailure();
  await geometrySnapshotsWhileHandshakeIsPending();
  await geometrySnapshotSurvivesEarlyBusinessLoad();
}
main().then(() => console.log('interaction lifecycle complete')).catch(error => {console.error(error);process.exit(1);});
"""
)
