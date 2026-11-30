"""Page-owned bridge installation and asynchronous teardown regressions."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from qa.tests._paths import REPO_ROOT


def test_delivered_bridge_releases_pending_work_and_owned_exports(tmp_path: Path) -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required for bridge lifecycle tests."
    resources = REPO_ROOT / "nexus_web/runtime/preload_resources"
    sources = [
        (resources / name).read_text(encoding="utf-8") for name in ("webui_receiver.js", "webui_bridge.generated.js")
    ]
    script = tmp_path / "bridge_lifecycle.js"
    script.write_text("const sources = " + json.dumps(sources) + ";\n" + _BEHAVIOR, encoding="utf-8")
    completed = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=30)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert completed.stdout.strip() == "bridge lifecycle complete", "Bridge lifecycle checks did not finish."


_BEHAVIOR = (
    Path(__file__).with_name("_upstream_harness.js").read_text(encoding="utf-8")
    + r"""
const assert = require('assert');
const vm = require('vm');
const tick = () => new Promise(resolve => setImmediate(resolve));
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const encode = value => Buffer.from(JSON.stringify(value)).toString('base64');
function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return {promise, resolve, reject};
}
function events() {
  const listeners = new Map();
  return {
    listeners, captured: false,
    addEventListener(type, callback) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(callback);
    },
    removeEventListener(type, callback) { listeners.get(type)?.delete(callback); },
    setPointerCapture() { this.captured = true; },
    releasePointerCapture() { this.captured = false; },
    count() { return [...listeners.values()].reduce((sum, set) => sum + set.size, 0); }
  };
}
function controlledClock() {
  const tasks = new Map();
  let next = 0;
  return {
    now: 1000,
    set(callback, delay) { tasks.set(++next, {callback, at:this.now + delay}); return next; },
    clear(id) { tasks.delete(id); },
    advance(delay) {
      const end = this.now + delay;
      while (true) {
        const due = [...tasks].sort((a,b) => a[1].at - b[1].at)[0];
        if (!due || due[1].at > end) break;
        this.now = due[1].at;
        tasks.delete(due[0]); due[1].callback();
      }
      this.now = end;
    }
  };
}
function page(options = {}) {
  const sent = [], timers = new Set(), downloads = [];
  const windowEvents = events();
  const clock = options.clock;
  const context = vm.createContext({
    ...windowEvents, Blob, ArrayBuffer, Uint8Array, TextDecoder, AbortController,
    btoa: value => Buffer.from(value, 'binary').toString('base64'),
    atob: value => Buffer.from(value, 'base64').toString('binary'),
    performance: {now: () => clock ? clock.now : Date.now()}, isSecureContext: true,
    setTimeout(callback, ms) {
      const fire = () => { timers.delete(timer); callback(); };
      const timer = clock ? clock.set(fire, ms) : setTimeout(fire, ms);
      timers.add(timer); return timer;
    },
    clearTimeout(timer) { timers.delete(timer); if (clock) clock.clear(timer); else clearTimeout(timer); },
    nexusWebUIPostMessage(raw) {
      if (options.rejectPost) return false;
      if (options.throwPost) throw new Error('native transport rejected');
      if (raw === '') { options.releaseMarkers = (options.releaseMarkers || 0) + 1; return true; }
      sent.push(JSON.parse(Buffer.from(raw, 'base64').toString())); return true;
    },
    fetch(url, init) {
      const operation = deferred();
      downloads.push({url, init, ...operation});
      init.signal.addEventListener('abort', () => operation.reject(new Error('aborted')), {once:true});
      return operation.promise;
    }
  });
  vm.runInContext('window = globalThis; testNativeReceivers = []', context);
  const receiver = vm.runInContext(sources[0], context)({registerReceiver:(route,fn) => context.testNativeReceivers[route] = raw => fn(raw, () => {}), communicationFailed:() => {options.communicationFailures = (options.communicationFailures || 0) + 1;}});
  const install = vm.runInContext(sources[1], context);
  assert.strictEqual(sent.length, 0, 'evaluation must not install or send');
  assert.strictEqual(context.__nexusWebUI, undefined);
  if (options.prepare) options.prepare(context);
  let cleanup;
  // Native parameters cannot select the framework-owned page protocol.
  try { cleanup = install(connectUpstream(context, {registerReceiver:(route,fn) => context.testNativeReceivers[route] = raw => fn(raw, () => {}),protocolVersion:999,sessionId:'s',documentId:'d',communicationFailed:() => { options.communicationFailures = (options.communicationFailures || 0) + 1; }})); }
  catch (error) {
    if (!options.failed) throw error;
    options.failed(context, error, timers); receiver(); return;
  }
  assert.ok(!options.failed, 'expected partial installation to fail');
  assert.strictEqual(typeof cleanup, 'function');
  const api = context.__nexusWebUI, receive = context.testNativeReceivers[0];
  const table = context.__nexusHostMessageDispatchers;
  function take(method) {
    context.flushUpstream();
    const index = sent.findIndex(message => message.method === method);
    assert.notStrictEqual(index, -1, method + ': ' + JSON.stringify(sent));
    assert.strictEqual(sent[index].protocolVersion, 1);
    return sent.splice(index, 1)[0];
  }
  function respond(request, result, error) {
    receive(encode({...request, messageType:'response',ok:!error,result,error}));
  }
  function dispatch(channel, kind, payload) {
    for (const handler of [...(table[channel] || [])]) {
      handler({sessionId:'s',documentId:'d',channel,kind,payload});
    }
  }
  async function ready() {
    const promise = api.ready();
    respond(take('lifecycle.ready'), {connectionEpoch:1,features:[]});
    await promise;
  }
  return {context, api, receiver, cleanup, take, respond, dispatch, ready, sent, timers, downloads, table};
}
async function rejected(promise) {
  const result = await promise.then(() => ({ok:true}), error => ({error}));
  assert.ok(result.error, 'released operation incorrectly succeeded');
  return result.error;
}
function clean(p) {
  const sent = p.sent.length;
  p.cleanup(); p.cleanup();
  assert.strictEqual(p.sent.length, sent, 'teardown must not send cancellation requests');
  assert.strictEqual(p.timers.size, 0, 'page timers remain');
  for (const name of ['__nexusWebUI','__nexusWebUIReceive','whenNexusWebUIReady']) {
    assert.strictEqual(p.context[name], undefined, name);
  }
  for (const channel of ['state','event','lifecycle']) assert.strictEqual(p.table[channel].length, 0);
}
async function responseRaces() {
  const p = page();
  let readyCalled = 0;
  p.api.lifecycle.on('ready', () => readyCalled++);
  const result = rejected(p.api.ready());
  p.respond(p.take('lifecycle.ready'), {connectionEpoch:1});
  clean(p); await result; assert.strictEqual(readyCalled, 0); p.receiver();
  for (const kind of ['action', 'state', 'event', 'transform', 'operation']) {
    const h = page(); await h.ready();
    let callback = 0, operation, method, response;
    if (kind === 'action') { operation = h.api.action.call('work', {}); method = 'action.call'; response = {}; }
    if (kind === 'state') { operation = h.api.state.subscribe('items', {}, () => callback++); method = 'state.subscribe'; response = {subscriptionId:'i',canonicalKey:'items'}; }
    if (kind === 'event') { operation = h.api.event.on('event', () => callback++); method = 'event.subscribe'; response = {subscriptionId:'i',name:'event'}; }
    if (kind === 'transform') { operation = h.api.interaction.transform.begin({targets:[{targetId:'t',propertyPath:'location'}]}); method = 'interaction.transform.begin'; response = {}; }
    if (kind === 'operation') {
      operation = h.api.resource.pickFiles({}); method = 'resource.pickFiles'; response = {operationId:'o'};
      await tick(); h.respond(h.take('event.subscribe'), {subscriptionId:'r',name:'nexus.resource.completed'});
    }
    const failed = rejected(operation);
    await tick(); h.respond(h.take(method), response); clean(h);
    await failed; await tick();
    assert.strictEqual(callback, 0); assert.strictEqual(h.sent.length, 0); h.receiver();
  }
}
async function resourceBudgets() {
  const options = {}, p = page(options); await p.ready();
  const timerCount = p.timers.size;
  assert.strictEqual((await rejected(p.api.resource.pickFiles({title:'x'.repeat(32769)}))).code,'invalid_message');
  assert.strictEqual(p.timers.size,timerCount); assert.strictEqual(p.sent.length,0);

  const complete = (id, result = null) => p.dispatch('event', 'event.emit', {
    subscriptionId:'resource-events',name:'nexus.resource.completed',connectionEpoch:1,
    payload:{operationId:id,result}
  });
  const operations = [p.api.resource.pickFiles({})];
  await tick(); p.respond(p.take('event.subscribe'), {subscriptionId:'resource-events',name:'nexus.resource.completed'});
  for (let index=0;index<32;index++) {
    if (index) operations.push(p.api.resource.pickFiles({}));
    await tick(); p.respond(p.take('resource.pickFiles'), {operationId:'op-' + index});
    await tick();
  }
  assert.strictEqual((await rejected(p.api.resource.pickFiles({}))).code, 'rate_limited');
  for (let index=0;index<32;index++) complete('op-' + index);
  await Promise.all(operations);
  for (let round=0;round<2;round++) {
    const operation = p.api.resource.pickFiles({}); await tick();
    const start = p.take('resource.pickFiles');
    for (let index=0;index<32;index++) complete('unmatched-' + round + '-' + index);
    p.respond(start, {operationId:'valid-' + round});
    complete('valid-' + round); await operation;
  }
  assert.strictEqual(options.communicationFailures, undefined, 'bound responses retained unrelated early results');
  clean(p); p.receiver();

  for (const limit of ['count','bytes']) {
    const options = {}, h = page(options); await h.ready();
    const operation = rejected(h.api.resource.pickFiles({}));
    await tick(); h.respond(h.take('event.subscribe'), {subscriptionId:'r',name:'nexus.resource.completed'});
    await tick(); h.take('resource.pickFiles');
    for (let index=0;index<(limit === 'count' ? 33 : 9);index++) {
      h.dispatch('event', 'event.emit', {subscriptionId:'r',name:'nexus.resource.completed',connectionEpoch:1,
        payload:{operationId:'unknown-' + index,result:limit === 'bytes' ? 'x'.repeat(30000) : null}});
    }
    await operation;
    assert.strictEqual(options.communicationFailures, 1, limit);
    clean(h); h.receiver();
  }
}
async function fileRequestDeadlines() {
  const options = {clock:controlledClock()}, p = page(options), clock = options.clock;
  await p.ready();
  const commit = {destinationId:'dest',resourceId:'upload'};
  const starts = [
    ['pickFiles',{filterGlob:'*.txt'}], ['importDirectory',{initialPath:'/initial'}],
    ['pickSaveTarget',{suggestedName:'file.txt'}], ['pickSaveDirectory',{initialPath:'/initial'}],
    ['commitSaveResource',commit], ['commitSaveResources',{items:[commit]}],
  ];
  const start = (name, fields, timeoutMs) => {
    const request = {timeoutMs,retryAttempts:3};
    return name.startsWith('commit') ? p.api.resource[name](fields,request) :
      p.api.resource[name]({...fields,...request});
  };
  const complete = (operationId, result) => p.dispatch('event','event.emit',{
    subscriptionId:'files',name:'nexus.resource.completed',connectionEpoch:1,payload:{operationId,result}
  });
  const late = [];
  for (const [name,fields] of starts) {
    const error = rejected(start(name,fields,7)); await tick();
    if (name === 'pickFiles') {
      p.respond(p.take('event.subscribe'),{subscriptionId:'files',name:'nexus.resource.completed'}); await tick();
    }
    const request = p.take('resource.' + name);
    assert.ok(!('timeoutMs' in request) && !('retryAttempts' in request), name);
    for (const [key,value] of Object.entries(fields)) assert.deepStrictEqual(request[key],value);
    clock.advance(6); await tick();
    complete(name,{cancelled:true}); // A cached event must not turn a timeout into success.
    clock.advance(1);
    assert.strictEqual((await error).code,'timeout',name);
    late.push([request,name]);
  }
  // A late batch of replies must only queue cancellation, never start work again.
  for (const [request,id] of late) {
    p.respond(request,{operationId:id});
    complete(id,{ok:true});
    p.respond(request,{operationId:id});
  }
  for (const [,id] of late) {
    await tick();
    const cancellation = p.take('resource.cancelOperation');
    assert.strictEqual(cancellation.operationId,id);
    p.respond(cancellation,{cancelled:true});
  }
  await tick();
  assert.deepStrictEqual(p.sent,[]);
  assert.strictEqual(options.communicationFailures,undefined);

  for (const [budget,normalized] of [[6500,6500],[undefined,5000],[Infinity,5000],[-1,1]]) {
    const operation = start('pickFiles',{},budget); await tick();
    const request = p.take('resource.pickFiles');
    clock.advance(normalized - 1);
    complete('early',{cancelled:true});
    p.respond(request,{operationId:'early'});
    assert.strictEqual((await operation).result.cancelled,true);
  }
  const dialog = start('pickFiles',{},7); await tick();
  p.respond(p.take('resource.pickFiles'),{operationId:'dialog'});
  clock.advance(9000);
  complete('dialog',{cancelled:true});
  assert.strictEqual((await dialog).result.cancelled,true,'dialog outlives the start request budget');

  const unsent = rejected(start('pickFiles',{},7)); await tick();
  clock.now += 7; // Let the queue check its deadline before posting.
  p.context.flushUpstream();
  assert.strictEqual((await unsent).code,'timeout');
  assert.deepStrictEqual(p.sent,[]);

  const delayedTimer = rejected(start('pickSaveTarget',{},7)); await tick();
  const delayed = p.take('resource.pickSaveTarget');
  clock.now += 7; // Responses may be dispatched before the expired JS timer runs.
  complete('delayed',{destinationRef:{destinationId:'unused'}});
  p.respond(delayed,{operationId:'delayed'});
  assert.strictEqual((await delayedTimer).code,'timeout');
  await tick();
  const delayedCancel = p.take('resource.cancelOperation');
  assert.strictEqual(delayedCancel.operationId,'delayed');
  p.respond(delayedCancel,{cancelled:true}); await tick();

  const active = rejected(start('pickFiles',{},7)); await tick();
  p.respond(p.take('resource.pickFiles'),{operationId:'explicit'});
  const explicit = rejected(p.api.resource.cancelOperation('explicit',{timeoutMs:3})); await tick();
  const cancel = p.take('resource.cancelOperation');
  clock.advance(3);
  assert.strictEqual((await explicit).code,'timeout');
  p.respond(cancel,{cancelled:true});
  assert.strictEqual((await active).code,'cancelled');

  const abandoned = rejected(start('pickSaveTarget',{},7)); await tick();
  const stale = p.take('resource.pickSaveTarget');
  clock.advance(7);
  assert.strictEqual((await abandoned).code,'timeout');
  clean(p); p.respond(stale,{operationId:'stale'}); await tick();
  assert.deepStrictEqual(p.sent,[]); p.receiver();

  const failureOptions = {clock:controlledClock()}, f = page(failureOptions); await f.ready();
  const unowned = rejected(f.api.resource.pickSaveDirectory({timeoutMs:7})); await tick();
  f.respond(f.take('event.subscribe'),{subscriptionId:'files',name:'nexus.resource.completed'}); await tick();
  const unanswered = f.take('resource.pickSaveDirectory');
  failureOptions.clock.advance(7);
  assert.strictEqual((await unowned).code,'timeout');
  f.respond(unanswered,{operationId:'must-clean'}); await tick();
  f.respond(f.take('resource.cancelOperation'),null,{code:'internal_error',message:'cleanup failed'});
  await tick();
  assert.strictEqual(failureOptions.communicationFailures,1);
  clean(f); f.receiver();
}
async function cachedResultRaces() {
  {
    const p = page(); await p.ready();
    const readyWaits = Array.from({length:31}, () => p.api.ready());
    const settled = Promise.allSettled(readyWaits);
    clean(p);
    assert.strictEqual((await rejected(p.api.ready())).code,'session_closed','closed state must precede a full ready-wait budget');
    assert.ok((await settled).every(result => result.status === 'rejected'));
    p.receiver();
  }

  for (const kind of ['ready', 'event', 'drag']) {
    const p = page(); await p.ready();
    let operation;
    if (kind === 'ready') operation = p.api.ready();
    if (kind === 'event') {
      const first = p.api.event.on('event', () => {});
      await tick(); p.respond(p.take('event.subscribe'), {subscriptionId:'e',name:'event'}); await first;
      operation = p.api.event.on('event', () => {});
    }
    if (kind === 'drag') {
      const element = events();
      const gesture = p.api.interaction.transform.drag({pointerId:1,currentTarget:element}, {
        targets:[{targetId:'t',propertyPath:'location'}], updates: () => [1,2,3],
        onPreview: () => p.cleanup()
      });
      operation = gesture.ready;
      await tick(); p.respond(p.take('interaction.transform.begin'), {});
    } else clean(p);
    assert.strictEqual((await rejected(operation)).code, 'session_closed', kind);
    clean(p); p.receiver();
  }
}
async function resourcesAndDelays() {
  for (const kind of ['read', 'body', 'upload']) {
    const p = page(); await p.ready();
    const operation = kind === 'upload' ? p.api.resource.upload(new Uint8Array([1])) : p.api.resource.arrayBuffer({resourceId:'r',revision:1});
    const failed = rejected(operation);
    await tick();
    p.respond(p.take(kind === 'upload' ? 'resource.upload' : 'resource.url'), {url:'nexus-web://r',uploadUrl:'nexus-web://u'});
    await tick(); assert.strictEqual(p.downloads.length, 1);
    const download = p.downloads[0], body = deferred();
    if (kind === 'body') { download.resolve({ok:true,arrayBuffer:() => body.promise}); await tick(); }
    clean(p); assert.strictEqual(download.init.signal.aborted, true);
    await failed; body.resolve(new ArrayBuffer(1)); await tick(); assert.strictEqual(p.sent.length, 0); p.receiver();
  }
  const p = page(); await p.ready();
  const bytes = deferred(), blob = new Blob(['x']); blob.arrayBuffer = () => bytes.promise;
  const failed = rejected(p.api.resource.upload(blob));
  await tick(); clean(p); await failed; bytes.resolve(new ArrayBuffer(1)); await tick();
  assert.strictEqual(p.sent.length, 0); assert.strictEqual(p.downloads.length, 0); p.receiver();

  for (const reconnect of [false, true]) {
    const h = page(); await h.ready();
    let failed;
    if (reconnect) h.dispatch('lifecycle', 'disconnected', {connectionEpoch:2});
    else {
      failed = rejected(h.api.state.get('items', {}));
      await tick(); h.respond(h.take('state.get'), null, {code:'transport_failed',retryable:true});
    }
    await tick(); assert.strictEqual(h.timers.size, 1);
    clean(h); if (failed) await failed;
    await pause(170); assert.strictEqual(h.sent.length, 0); h.receiver();
  }
}
async function dragRaces() {
  for (const started of [false, true]) {
    const p = page(); await p.ready();
    const element = events(); let callbacks = 0;
    const gesture = p.api.interaction.transform.drag({pointerId:1,currentTarget:element}, {
      targets:[{targetId:'t',propertyPath:'location'}], updates: () => [1,2,3],
      onPreview: () => callbacks++, onCommit: () => callbacks++, onCancel: () => callbacks++, onError: () => callbacks++
    });
    const ready = started ? gesture.ready : rejected(gesture.ready);
    await tick(); const request = p.take('interaction.transform.begin');
    let handle;
    if (started) { p.respond(request, {}); handle = await ready; handle.update([{targetId:'t',propertyPath:'location',value:[2,3,4]}]); }
    assert.strictEqual(element.captured, true); assert.strictEqual(element.count(), 3);
    const oldMove = [...element.listeners.get('pointermove')][0];
    const count = callbacks; clean(p);
    assert.strictEqual(element.captured, false); assert.strictEqual(element.count(), 0);
    assert.strictEqual(p.context.listeners.get('keydown').size, 0);
    assert.strictEqual(gesture.active, false); gesture.cancel(); oldMove({pointerId:1});
    if (handle) {
      assert.strictEqual(handle.active, false);
      assert.strictEqual(handle.update([{targetId:'t',propertyPath:'location',value:[3,4,5]}]), false);
      await rejected(handle.commit()); await handle.cancel();
    } else { p.respond(request, {}); await ready; }
    await tick(); assert.strictEqual(callbacks, count); p.receiver();
  }
  const p = page(); await p.ready();
  const element = events(), add = element.addEventListener;
  element.addEventListener = function(type, listener) { add.call(this, type, listener); throw new Error('partial drag'); };
  assert.throws(() => p.api.interaction.transform.drag({pointerId:1,currentTarget:element}, {
    targets:[{targetId:'t',propertyPath:'location'}], updates: () => [1,2,3]
  }), /partial drag/);
  assert.strictEqual(element.count(), 0); assert.strictEqual(element.captured, false); clean(p); p.receiver();
}
async function subscriptionsAndOwnership() {
  const p = page(), other = page(); await p.ready(); await other.ready();
  const originalAcquire = p.context.acquireNexusWebUI, replacement = () => 'new';
  p.context.acquireNexusWebUI = replacement;
  const foreign = () => {};
  p.context.registerHostMessageHandler('foreign', foreign);
  const store = p.api.state.store('items', {});
  let called = 0;
  store.subscribe(() => called++);
  await tick(); const request = p.take('state.subscribe');
  p.respond(request, {subscriptionId:'state1',canonicalKey:'items'}); await tick();
  const held = p.api.event.on('e', () => { called++; p.cleanup(); });
  await tick(); p.respond(p.take('event.subscribe'), {subscriptionId:'event1',name:'e'});
  const handle = await held;
  await p.api.event.on('e', () => { throw new Error('callback after cleanup'); });
  p.dispatch('state', 'state.snapshot', {subscriptionId:'state1',connectionEpoch:1,snapshot:{snapshotRevision:1,items:[]}});
  const before = called;
  p.dispatch('event', 'event.emit', {subscriptionId:'event1',connectionEpoch:1,payload:{}});
  await tick(); assert.strictEqual(called, before + 1, 'queued store callback survived');
  assert.strictEqual(store.disposed, true); store.subscribe(() => called++); store.select(x => x, () => called++);
  assert.strictEqual(called, before + 1);
  assert.strictEqual((await handle.release()).unsubscribed, false);
  assert.strictEqual(p.context.acquireNexusWebUI, replacement);
  assert.throws(originalAcquire, /disposed/); await rejected(p.api.ready());
  assert.strictEqual(p.table.foreign[0], foreign); assert.strictEqual(other.table.event.length, 1);
  clean(p); clean(other); p.receiver(); other.receiver();
}
async function concurrentStateSubscriptions() {
  for (const released of [false, true]) {
    const p = page(); await p.ready();
    const calls = [0, 0];
    const subscriptions = calls.map((_, index) => p.api.state.subscribe('items', {}, () => calls[index]++));
    const results = Promise.allSettled(subscriptions);
    await tick();
    p.respond(p.take('state.subscribe'), {subscriptionId:'shared',canonicalKey:'items'});
    if (released) clean(p);
    const settled = await results;
    if (released) {
      assert.ok(settled.every(result => result.status === 'rejected' && result.reason.code === 'session_closed'));
    } else {
      assert.ok(settled.every(result => result.status === 'fulfilled'), 'concurrent subscribers must share a record');
      const [first, second] = settled.map(result => result.value);
      assert.notStrictEqual(first, second, 'each subscriber owns its own release');
      assert.strictEqual(p.sent.length, 0, 'shared subscription sent a duplicate request');
      p.dispatch('state', 'state.snapshot', {subscriptionId:'shared',connectionEpoch:1,snapshot:{snapshotRevision:1,items:[]}});
      assert.deepStrictEqual(calls, [1,1]);
      assert.strictEqual((await first.release()).unsubscribed, false);
      assert.strictEqual(p.sent.length, 0, 'released a host subscription with a live listener');
      p.dispatch('state', 'state.snapshot', {subscriptionId:'shared',connectionEpoch:1,snapshot:{snapshotRevision:2,items:[]}});
      assert.deepStrictEqual(calls, [1,2]);
      const last = second.release();
      await tick();
      p.respond(p.take('state.unsubscribe'), {unsubscribed:true});
      assert.strictEqual((await last).unsubscribed, true);
      assert.strictEqual((await second.release()).unsubscribed, false);
    }
    clean(p); p.receiver();
  }
}
async function reconnectAndTerminalRaces() {
  const p = page(); await p.ready();
  const subscription = p.api.state.subscribe('items', {}, () => { throw new Error('late state'); });
  await tick(); p.respond(p.take('state.subscribe'), {subscriptionId:'old',canonicalKey:'items'}); await subscription;
  p.dispatch('lifecycle', 'disconnected', {connectionEpoch:2}); await pause(70);
  p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
  p.respond(p.take('state.subscribe'), {subscriptionId:'new',canonicalKey:'items'}); clean(p); await tick();
  assert.strictEqual(p.sent.length, 0); p.receiver();

  const h = page(); await h.ready();
  let terminal = 0, blocked;
  h.api.lifecycle.on('session_closed', () => { terminal++; blocked = rejected(h.api.action.call('late', {})); });
  h.dispatch('lifecycle', 'session_closed', {connectionEpoch:1}); await blocked;
  assert.strictEqual(terminal, 1); assert.strictEqual(h.sent.length, 0); clean(h); h.receiver();
}
async function failures() {
  page({
    prepare(context) {
      const register = context.registerHostMessageHandler;
      context.registerHostMessageHandler = (name, handler) => { register(name, handler); if (name === 'event') throw new Error('partial install'); };
    },
    failed(context, error, timers) {
      assert.match(error.message, /partial install/);
      assert.strictEqual(context.__nexusWebUI, undefined);
      assert.strictEqual(context.__nexusWebUIInteraction, undefined);
      assert.strictEqual(context.__nexusHostMessageDispatchers.state.length, 0);
      assert.strictEqual(context.__nexusHostMessageDispatchers.event.length, 0);
      assert.strictEqual(timers.size, 0);
    }
  });
  const p = page(); await p.ready();
  const element = events(), remove = element.removeEventListener;
  const gesture = p.api.interaction.transform.drag({pointerId:1,currentTarget:element}, {
    targets:[{targetId:'t',propertyPath:'location'}], updates: () => [1,2,3]
  });
  const failed = rejected(gesture.ready); await tick(); p.take('interaction.transform.begin');
  element.removeEventListener = function(type, listener) { remove.call(this, type, listener); throw undefined; };
  let threw = false;
  try { p.cleanup(); } catch (error) { threw = true; assert.strictEqual(error, undefined); }
  assert.strictEqual(threw, true); await failed;
  assert.strictEqual(element.count(), 0); assert.strictEqual(element.captured, false);
  clean(p); p.receiver();
}
function disconnectPage(p, epoch = 2) {
  p.context.testNativeReceivers[1](encode({sessionId:'s',documentId:'d',channel:'lifecycle',kind:'disconnected',
    payload:{connectionEpoch:epoch}}));
}
async function resourceTransferDisconnectOwnership() {
  const p = page(); await p.ready();
  const body = deferred(), blob = new Blob(['old']);
  blob.arrayBuffer = () => body.promise;
  const upload = rejected(p.api.resource.upload(blob)); await tick();
  disconnectPage(p); await pause(70);
  p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
  body.resolve(new Uint8Array([1,2,3]).buffer); await tick();
  p.context.flushUpstream();
  const restarted = p.sent.some(message => message.method === 'resource.upload');
  clean(p); const error = await upload; p.receiver();
  assert.strictEqual(restarted, false, 'old upload acquired a new ticket after disconnect');
  assert.strictEqual(error.code, 'transport_failed');

  const h = page(); await h.ready();
  const download = rejected(h.api.resource.arrayBuffer({resourceId:'old',revision:1})); await tick();
  h.respond(h.take('resource.url'), {url:'nexus-web://resource/old'}); await tick();
  assert.strictEqual(h.downloads.length, 1);
  disconnectPage(h); await tick();
  const aborted = h.downloads[0].init.signal.aborted;
  clean(h); const downloadError = await download; h.receiver();
  assert.strictEqual(aborted, true, 'old resource fetch survived disconnect');
  assert.strictEqual(downloadError.code, 'transport_failed');

  for (const kind of ['upload', 'read']) {
    const t = page(); await t.ready();
    const operation = rejected(kind === 'upload' ? t.api.resource.upload(new Blob(['old'])) :
      t.api.resource.arrayBuffer({resourceId:'old',revision:1}));
    await tick(); const ticket = t.take(kind === 'upload' ? 'resource.upload' : 'resource.url');
    disconnectPage(t); await tick();
    t.respond(ticket, {url:'nexus-web://resource/late',uploadUrl:'nexus-web://upload/late'}); await tick();
    assert.strictEqual(t.downloads.length, 0, 'late ' + kind + ' ticket started a fetch');
    assert.strictEqual((await operation).code, 'transport_failed');
    clean(t); t.receiver();
  }
  const late = page(); await late.ready(); const bytes = deferred();
  const read = rejected(late.api.resource.arrayBuffer({resourceId:'old',revision:1})); await tick();
  late.respond(late.take('resource.url'), {url:'nexus-web://resource/old'}); await tick();
  late.downloads[0].resolve({ok:true,arrayBuffer:() => bytes.promise}); await tick();
  disconnectPage(late); await tick();
  bytes.resolve(new Uint8Array([1,2,3]).buffer); await tick();
  assert.strictEqual((await read).code, 'transport_failed', 'late response body revived an old read');
  clean(late); late.receiver();
}
async function resourceActionDisconnectOwnership() {
  for (let turn = 0; turn < 9; turn++) {
    const p = page(); await p.ready();
    const old = rejected(p.api.action.callWithResource('consume', {resource:new Blob(['old'])}));
    await tick(); p.respond(p.take('resource.upload'), {uploadUrl:'nexus-web://upload',resourceId:'old'});
    await tick(); p.downloads[0].resolve({ok:true});
    let completion = Promise.resolve();
    for (let index = 0; index < turn; index++) completion = completion.then(() => {});
    await completion.then(() => disconnectPage(p)); await pause(70);
    p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick(); p.context.flushUpstream();
    const submitted = p.sent.some(message => message.method === 'action.call');
    if (submitted) { clean(p); await old; p.receiver(); }
    assert.strictEqual(submitted, false, 'old resource action crossed disconnect at completion turn ' + turn);
    assert.strictEqual((await old).code, 'transport_failed');
    const fresh = p.api.action.callWithResource('consume', {resource:new Blob(['new']),params:{fresh:true}});
    await tick(); p.respond(p.take('resource.upload'), {uploadUrl:'nexus-web://fresh',resourceId:'new'});
    await tick(); p.downloads[1].resolve({ok:true}); await tick();
    const action = p.take('action.call');
    assert.deepStrictEqual(action.payload, {fresh:true,resourceId:'new'});
    p.respond(action, {ok:true}); assert.strictEqual((await fresh).ok, true);
    clean(p); p.receiver();
  }
}
async function resourceReconnectOwnership() {
  for (const method of ['pickFiles', 'commitSaveResources']) {
    const p = page(); await p.ready();
    const old = rejected(p.api.resource[method]({title:'old-operation'}));
    await tick(); p.respond(p.take('event.subscribe'), {subscriptionId:'old-events',name:'nexus.resource.completed'});
    disconnectPage(p);
    assert.strictEqual((await old).code, 'transport_failed');
    await pause(70); p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
    p.context.flushUpstream();
    assert.ok(!p.sent.some(message => message.channel === 'resource'), 'failed file operation restarted after reconnect');
    p.respond(p.take('event.subscribe'), {subscriptionId:'new-events',name:'nexus.resource.completed'}); await tick();
    const fresh = p.api.resource.pickFiles({title:'fresh-operation'}); await tick();
    const request = p.take('resource.pickFiles'); assert.strictEqual(request.title, 'fresh-operation');
    p.respond(request, {operationId:'fresh'});
    p.dispatch('event', 'event.emit', {subscriptionId:'new-events',connectionEpoch:2,
      payload:{operationId:'fresh',result:{cancelled:true}}});
    assert.strictEqual((await fresh).operationId, 'fresh'); clean(p); p.receiver();
  }
}
async function transformReconnectOwnership() {
  for (const phase of ['active', 'begin_response', 'end_response', 'gesture', 'gesture_pending', 'cold_begin']) {
    const options = {}, p = page(options);
    if (phase !== 'cold_begin') await p.ready();
    const element = events();
    const gesture = phase.startsWith('gesture') ? p.api.interaction.transform.drag({pointerId:1,currentTarget:element}, {
      targets:[{targetId:'t',propertyPath:'location'}], updates:() => [1,2,3]
    }) : null;
    const begun = gesture ? gesture.ready : p.api.interaction.transform.begin({targets:[{targetId:'t',propertyPath:'location'}]});
    const late = phase === 'begin_response' || phase === 'gesture_pending' ? rejected(begun) : null;
    if (phase === 'cold_begin') p.respond(p.take('lifecycle.ready'), {connectionEpoch:1});
    await tick(); const start = p.take('interaction.transform.begin');
    let handle, ended;
    if (phase !== 'gesture_pending') p.respond(start, {});
    if (!late) {
      handle = await begun;
      if (phase === 'cold_begin') { assert.strictEqual(handle.active, true); clean(p); p.receiver(); continue; }
      if (phase === 'end_response') {
        ended = handle.commit([{targetId:'t',propertyPath:'location',value:[1,2,3]}]);
        await tick(); p.respond(p.take('interaction.transform.end'), {});
      } else {
        // Keep the latest preview admitted locally, before the next send turn.
        handle.update([{targetId:'t',propertyPath:'location',value:[1,2,3]}]);
        handle.update([{targetId:'t',propertyPath:'location',value:[4,5,6]}]);
      }
    }
    disconnectPage(p); await tick();
    if (late) await late;
    if (ended) await ended;
    if (handle) {
      assert.strictEqual(handle.active, false, 'old transform survived disconnect');
      assert.strictEqual(handle.update([{targetId:'t',propertyPath:'location',value:[7,8,9]}]), false);
      assert.strictEqual((await rejected(handle.commit([{targetId:'t',propertyPath:'location',value:[7,8,9]}]))).code, 'cancelled');
      assert.strictEqual((await handle.cancel()).cancelled, false);
    }
    if (gesture) { assert.strictEqual(gesture.active, false); assert.strictEqual(element.count(), 0); assert.strictEqual(element.captured, false); }
    assert.strictEqual(p.api.interaction.transform.isSuppressed('t','location'), false);
    await pause(70); p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
    p.context.flushUpstream();
    assert.ok(!p.sent.some(message => message.channel === 'interaction'), 'old transform sent work after disconnect');
    assert.strictEqual(options.communicationFailures || 0, 0);
    const fresh = p.api.interaction.transform.begin({targets:[{targetId:'t',propertyPath:'location'}]});
    await tick(); p.respond(p.take('interaction.transform.begin'), {}); assert.strictEqual((await fresh).active, true);
    clean(p); p.receiver();
  }
  for (const cold of [false, true]) for (const disconnected of [false, true]) {
    const options = {}, p = page(options);
    if (!cold) await p.ready();
    const begun = rejected(p.api.interaction.transform.begin({targets:[{targetId:'t',propertyPath:'location'}]}));
    if (cold) p.respond(p.take('lifecycle.ready'), {connectionEpoch:1});
    await tick(); p.respond(p.take('interaction.transform.begin'), null, {code:'invalid_params'});
    if (disconnected) disconnectPage(p);
    assert.strictEqual((await begun).code, 'invalid_params'); p.context.flushUpstream();
    assert.strictEqual(options.releaseMarkers || 0, disconnected ? 0 : 1, 'begin failure cleanup crossed connection ownership');
    assert.strictEqual(options.communicationFailures || 0, 0);
    clean(p); p.receiver();
  }
}
async function partialReconnectOwnership() {
  for (const kind of ['state', 'event']) {
    const p = page(); await p.ready(); const handles = [];
    for (const name of ['alpha', 'beta']) {
      const started = kind === 'state' ? p.api.state.subscribe(name, {}, () => {}) : p.api.event.on(name, () => {});
      await tick(); p.respond(p.take(kind + '.subscribe'), {subscriptionId:'old-' + name,canonicalKey:name,name});
      handles.push(await started);
    }
    disconnectPage(p); await pause(70); p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
    const first = p.take(kind + '.subscribe'), firstName = first.key || first.name;
    p.respond(first, {subscriptionId:'new-' + firstName,canonicalKey:firstName,name:firstName}); await tick();
    p.respond(p.take(kind + '.subscribe'), null, {code:'rate_limited'}); await pause(130);
    p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
    const retry = p.take(kind + '.subscribe'), retryName = retry.key || retry.name;
    assert.notStrictEqual(retryName, firstName, 'successful reconnect binding was retried');
    p.respond(retry, {subscriptionId:'new-' + retryName,canonicalKey:retryName,name:retryName}); await tick();
    p.context.flushUpstream(); assert.strictEqual(p.sent.length, 0, 'successful reconnect gained an extra host reference');
    for (const handle of handles) {
      const released = handle.release(); await tick(); p.respond(p.take(kind + '.unsubscribe'), {unsubscribed:true});
      assert.strictEqual((await released).unsubscribed, true);
    }
    clean(p); p.receiver();
  }
  // A response followed by another disconnect must not bind the old host ID in the new epoch.
  const p = page(); await p.ready();
  const started = p.api.state.subscribe('items', {}, () => {}); await tick();
  p.respond(p.take('state.subscribe'), {subscriptionId:'old',canonicalKey:'items'}); const handle = await started;
  for (const epoch of [2,3]) {
    disconnectPage(p, epoch); await pause(130); p.respond(p.take('lifecycle.ready'), {connectionEpoch:epoch}); await tick();
    p.respond(p.take('state.subscribe'), {subscriptionId:'epoch-' + epoch,canonicalKey:'items'});
  }
  await tick(); assert.strictEqual(handle.subscriptionId, 'epoch-3'); clean(p); p.receiver();
}
async function renewalReleaseOwnership() {
  for (const beforeResponse of [false, true]) {
    const p = page(); await p.ready();
    const started = p.api.event.on('items', () => {}); await tick();
    p.respond(p.take('event.subscribe'), {subscriptionId:'old',name:'items'}); const handle = await started;
    disconnectPage(p); await pause(70); p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
    const renewal = p.take('event.subscribe'); let release;
    if (beforeResponse) release = handle.release();
    p.respond(renewal, {subscriptionId:'new',name:'items'});
    if (!beforeResponse) release = handle.release();
    await tick(); p.respond(p.take('event.unsubscribe'), {unsubscribed:true}); await release; await tick();
    p.context.flushUpstream();
    assert.strictEqual(p.sent.length, 0, 'confirmed renewal was unsubscribed twice');
    clean(p); p.receiver();
  }
}
async function failedJoinOwnership() {
  for (const kind of ['state', 'event']) for (const releaseOriginal of [false, true]) {
    const p = page(); await p.ready(); let originalCalls = 0, failedCalls = 0;
    const canonicalKey = 'items:{"fields":["id"]}';
    function subscribe(handler) {
      return kind === 'state' ? p.api.state.subscribe('items', {fields:['id']}, handler) : p.api.event.on('items', handler);
    }
    const started = subscribe(() => { originalCalls++; }); await tick();
    p.respond(p.take(kind + '.subscribe'), {subscriptionId:'old',canonicalKey,name:'items'}); const original = await started;
    disconnectPage(p); await pause(70); p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
    const renewal = p.take(kind + '.subscribe');
    const joined = rejected(subscribe(() => { failedCalls++; }));
    if (releaseOriginal) await original.release();
    p.respond(renewal, null, {code:'rate_limited'}); assert.strictEqual((await joined).code, 'rate_limited');
    await pause(130); p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
    if (!releaseOriginal) {
      p.respond(p.take(kind + '.subscribe'), {subscriptionId:'new',canonicalKey,name:'items'}); await tick();
      p.dispatch(kind, kind === 'state' ? 'state.snapshot' : 'event.emit', {
        subscriptionId:'new',connectionEpoch:2,snapshot:{snapshotRevision:1,item:{id:'t'}},payload:{id:'t'}
      });
      assert.strictEqual(originalCalls, 1); assert.strictEqual(failedCalls, 0, 'rejected join kept its handler');
      const released = original.release(); await tick(); p.respond(p.take(kind + '.unsubscribe'), {unsubscribed:true}); await released;
    }
    p.context.flushUpstream(); assert.strictEqual(p.sent.length, 0, 'rejected join retained a subscription without an owner');
    clean(p); p.receiver();
  }
}
async function reconnectCleanupFailure() {
  const p = page(); await p.ready(); const element = events(), remove = element.removeEventListener;
  const gesture = p.api.interaction.transform.drag({pointerId:1,currentTarget:element}, {
    targets:[{targetId:'t',propertyPath:'location'}], updates:() => [1,2,3]
  });
  const ready = rejected(gesture.ready); await tick(); p.take('interaction.transform.begin');
  element.removeEventListener = function(type, listener) { remove.call(this, type, listener); throw undefined; };
  disconnectPage(p); assert.strictEqual((await ready).code, 'transport_failed');
  assert.strictEqual(gesture.active, false); assert.strictEqual(element.count(), 0); assert.strictEqual(element.captured, false);
  assert.strictEqual(p.context.__nexusHostMessageDiagnostics.handlerErrors, 1, 'cleanup error was lost');
  await pause(70); p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
  const fresh = p.api.action.call('fresh', {}); await tick(); p.respond(p.take('action.call'), {}); await fresh;
  clean(p); p.receiver();
}
async function readyReconnectOwnership() {
  const p = page(); await p.ready(); const recovered = [];
  p.api.lifecycle.on('ready', info => { if (info.connectionEpoch === 2) disconnectPage(p, 3); });
  p.api.lifecycle.on('reconnected', info => recovered.push(info.connectionEpoch));
  disconnectPage(p); await pause(70); p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
  assert.deepStrictEqual(recovered, [], 'old ready response reported recovery of an unconfirmed connection');
  await pause(130); p.respond(p.take('lifecycle.ready'), {connectionEpoch:3}); await tick();
  assert.deepStrictEqual(recovered, [3]); clean(p); p.receiver();
}
async function main() {
  await resourceTransferDisconnectOwnership();
  await resourceActionDisconnectOwnership();
  await readyReconnectOwnership();
  await renewalReleaseOwnership(); await failedJoinOwnership(); await reconnectCleanupFailure();
  await resourceReconnectOwnership(); await transformReconnectOwnership(); await partialReconnectOwnership();
  for (const disconnected of [false, true]) {
    const options = {}, p = page(options); await p.ready();
    const first = p.api.state.subscribe('items', {alias:1}, () => {});
    await tick(); p.respond(p.take('state.subscribe'), {subscriptionId:'shared',canonicalKey:'canonical'});
    const a = await first;
    const second = p.api.state.subscribe('items', {alias:2}, () => {});
    await tick(); p.respond(p.take('state.subscribe'), {subscriptionId:'shared',canonicalKey:'canonical'});
    const b = await second; await a.release();
    const releasing = b.release();
    const result = disconnected ? rejected(releasing) : releasing;
    await tick(); p.respond(p.take('state.unsubscribe'), {unsubscribed:false});
    if (disconnected) {
      p.context.testNativeReceivers[1](encode({sessionId:'s',documentId:'d',channel:'lifecycle',kind:'disconnected',
        payload:{connectionEpoch:2}}));
      assert.strictEqual((await result).code, 'transport_failed');
      await pause(70); p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
      p.context.flushUpstream();
      assert.strictEqual(p.sent.length, 0, 'old shared release continued on the new connection');
      assert.strictEqual(options.communicationFailures || 0, 0, 'old shared release terminated the new connection');
    } else {
      await tick(); p.respond(p.take('state.unsubscribe'), {unsubscribed:true});
      assert.strictEqual((await result).unsubscribed, true, 'shared release stopped before its final host reference');
    }
    clean(p); p.receiver();
  }
  for (const kind of ['state', 'event']) {
    const options = {}, p = page(options); await p.ready();
    const start = kind === 'state' ? p.api.state.subscribe('items', {}, () => {}) : p.api.event.on('items', () => {});
    await tick(); p.respond(p.take(kind + '.subscribe'), {subscriptionId:'old',canonicalKey:'items',name:'items'});
    const handle = await start;
    p.dispatch('lifecycle', 'disconnected', {connectionEpoch:2}); await pause(70);
    p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
    const renewal = p.take(kind + '.subscribe'); await handle.release();
    p.respond(renewal, {subscriptionId:'renewed',canonicalKey:'items',name:'items'});
    const busy = Array.from({length:3}, () => rejected(p.api.action.call('busy', {})));
    await tick();
    assert.strictEqual(options.communicationFailures, 1, kind + ' cancelled renewal abandoned its host subscription');
    await Promise.all(busy); clean(p); p.receiver();
  }
  {
    const p = page(); await p.ready();
    let reads = 0;
    const blob = new Blob(['x']);
    Object.defineProperty(blob, 'size', {value:64 * 1024 * 1024 + 1});
    blob.arrayBuffer = () => { reads++; return Promise.reject(new Error('oversized body was read')); };
    assert.strictEqual((await rejected(p.api.resource.upload(blob))).code, 'resource_not_available');
    assert.strictEqual(reads, 0, 'upload exceeding the host limit was materialized before rejection');
    assert.strictEqual(p.sent.length, 0); clean(p); p.receiver();
  }
  for (const kind of ['state', 'event', 'transform']) {
    const options = {}, p = page(options); await p.ready();
    const start = kind === 'state' ? p.api.state.subscribe('items', {}, () => {}) : kind === 'event' ?
      p.api.event.on('items', () => {}) : p.api.interaction.transform.begin({targets:[{targetId:'t',propertyPath:'location'}]});
    await tick(); p.respond(p.take(kind === 'transform' ? 'interaction.transform.begin' : kind + '.subscribe'),
      {subscriptionId:'sub',canonicalKey:'items',name:'items'});
    const handle = await start;
    const release = rejected(kind === 'transform' ? handle.cancel() : handle.release());
    p.dispatch('lifecycle', 'disconnected', {connectionEpoch:2}); await release;
    assert.strictEqual(options.communicationFailures || 0, 0, kind + ' old cleanup failure terminated reconnection');
    await pause(70); p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
    clean(p); p.receiver();
  }
  {
    const options = {}, p = page(options); await p.ready();
    const first = p.api.state.subscribe('items', {alias:1}, () => {});
    await tick(); p.respond(p.take('state.subscribe'), {subscriptionId:'shared',canonicalKey:'canonical'});
    const a = await first;
    const second = p.api.state.subscribe('items', {alias:2}, () => {});
    await tick(); p.respond(p.take('state.subscribe'), {subscriptionId:'shared',canonicalKey:'canonical'});
    const b = await second; await a.release();
    const release = rejected(b.release()); await tick();
    p.respond(p.take('state.unsubscribe'), {unsubscribed:false});
    const busy = Array.from({length:3}, () => rejected(p.api.action.call('busy', {})));
    assert.strictEqual((await release).code, 'rate_limited');
    assert.strictEqual(options.communicationFailures, 1, 'partial host release abandoned remaining references');
    await Promise.all(busy); clean(p); p.receiver();
  }
  {
    const p = page(); await p.ready();
    const schedule = p.context.setTimeout;
    const retries = new Map();
    p.context.setTimeout = (callback, ms) => {
      if (ms >= 50 && ms < 150) { const timer = {}; retries.set(timer, callback); return timer; }
      return schedule(callback, ms);
    };
    const clear = p.context.clearTimeout;
    p.context.clearTimeout = timer => { if (!retries.delete(timer)) clear(timer); };
    const reads = [];
    for (let index = 0; index < 31; index++) {
      reads.push(rejected(p.api.state.get('item-' + index, {})));
      await tick(); p.respond(p.take('state.get'), null, {code:'handler_failed'}); await tick();
    }
    assert.strictEqual(retries.size, 31);
    assert.strictEqual((await rejected(p.api.state.get('overflow', {}, {timeoutMs:20,retryAttempts:0}))).code, 'rate_limited');
    const [timer, resume] = retries.entries().next().value; retries.delete(timer); resume();
    await tick(); p.respond(p.take('state.get'), null, {code:'invalid_params'}); await reads[0];
    const fresh = p.api.state.get('fresh', {}); await tick(); p.respond(p.take('state.get'), {}); await fresh;
    reads.push(rejected(p.api.state.get('last', {})));
    await tick(); p.respond(p.take('state.get'), null, {code:'handler_failed'}); await tick();
    p.dispatch('lifecycle', 'disconnected', {connectionEpoch:2});
    assert.strictEqual(retries.size, 32, 'read backoff saturation prevented the single reconnect timer');
    clean(p); await Promise.all(reads); assert.strictEqual(retries.size, 0); p.receiver();
  }
  {
    const p = page(); await p.ready();
    let preparations = 0;
    const bodies = Array.from({length:32}, deferred);
    const blob = new Blob(['x']);
    blob.arrayBuffer = () => bodies[preparations++].promise;
    const uploads = Array.from({length:32}, () => rejected(p.api.resource.upload(blob)));
    await tick();
    assert.strictEqual(preparations, 32);
    assert.strictEqual((await rejected(p.api.resource.upload(blob))).code, 'rate_limited');
    assert.strictEqual(preparations, 32, 'rejected upload started reading its body');
    bodies[0].reject(new Error('read failed')); await uploads[0];
    const replacement = deferred(); blob.arrayBuffer = () => replacement.promise;
    const next = rejected(p.api.resource.upload(blob)); await tick();
    replacement.reject(new Error('read failed'));
    assert.strictEqual((await next).code, 'resource_not_available', 'settled transfer retained its slot');
    clean(p); await Promise.all(uploads); p.receiver();
  }
  for (const kind of ['state', 'event']) {
    const options = {}, p = page(options); await p.ready();
    const subscribe = kind === 'state' ? p.api.state.subscribe('items', {}, () => {}) : p.api.event.on('items', () => {});
    await tick(); p.respond(p.take(kind + '.subscribe'), {subscriptionId:'sub',canonicalKey:'items',name:'items'});
    const handle = await subscribe;
    const busy = Array.from({length:3}, () => p.api.action.call('busy', {}));
    assert.strictEqual((await rejected(handle.release())).code, 'rate_limited');
    assert.strictEqual(options.communicationFailures || 0, 0, 'pre-admission rejection terminated a retryable release');
    await tick();
    for (const waiting of busy) { p.respond(p.take('action.call'), {}); await waiting; }
    const retry = handle.release(); await tick();
    p.respond(p.take(kind + '.unsubscribe'), {unsubscribed:true});
    assert.strictEqual((await retry).unsubscribed, true, 'rejected release lost host ownership');
    assert.strictEqual((await handle.release()).unsubscribed, false);
    clean(p); p.receiver();
  }
  {
    const options = {}, p = page(options); await p.ready();
    const store = p.api.state.store('items', {shape:'list'});
    await tick(); p.respond(p.take('state.subscribe'), {subscriptionId:'owned',canonicalKey:'items'}); await tick();
    const busy = Array.from({length:3}, () => rejected(p.api.action.call('busy', {})));
    store.dispose(); await tick();
    assert.strictEqual(options.communicationFailures, 1, 'disposed store abandoned a refused host release');
    await Promise.all(busy); clean(p); p.receiver();
  }
  for (const [limit, count] of [['count', 129], ['bytes', 16], ['per_subscription', 17]]) {
    const options = {}, p = page(options); await p.ready();
    const waiting = rejected(p.api.state.subscribe('items', {}, () => {}));
    await tick(); p.take('state.subscribe');
    for (let index = 0; index < count; index++) {
      p.dispatch('state', 'state.snapshot', {subscriptionId:'early-' + (limit === 'per_subscription' ? 0 : index),connectionEpoch:1,
        snapshot:{snapshotRevision:1,items:[],value:limit === 'bytes' ? 'x'.repeat(30000) : ''}});
      if (options.communicationFailures) break;
    }
    assert.strictEqual(options.communicationFailures, 1, limit + ': early state messages escaped the receive budget');
    await waiting; clean(p); p.receiver();
  }
  for (const expire of [false, true]) {
    const options = {}, p = page(options); await p.ready();
    const schedule = p.context.setTimeout;
    p.context.setTimeout = (callback, ms) => schedule(callback, ms >= 4900 && ms <= 5000 ? 10 : ms);
    const waiting = rejected(p.api.state.subscribe('items', {}, () => {}, {timeoutMs:20000}));
    await tick(); const request = p.take('state.subscribe');
    const early = () => p.dispatch('state', 'state.snapshot', {subscriptionId:'unbound',connectionEpoch:1,
      snapshot:{snapshotRevision:1,items:[]}});
    early();
    if (!expire) p.respond(request, null, {code:'invalid_params'});
    await waiting; await pause(25);
    assert.strictEqual(options.communicationFailures || 0, expire ? 1 : 0);
    early();
    assert.strictEqual(p.timers.size, 0, 'unowned state message retained a deadline timer');
    clean(p); p.receiver();
  }
  {
    const p = page(); await p.ready();
    const received = [];
    const subscription = p.api.event.on('early', payload => received.push(payload.value));
    await tick();
    p.respond(p.take('event.subscribe'), {subscriptionId:'early-events',name:'early'});
    p.context.testNativeReceivers[1](encode({sessionId:'s',documentId:'d',channel:'event',kind:'event.emit',
      payload:{subscriptionId:'early-events',connectionEpoch:1,payload:{value:1}}}));
    await subscription; await tick();
    assert.deepStrictEqual(received, [1], 'event following its subscription response was lost');
    p.dispatch('lifecycle', 'disconnected', {connectionEpoch:2}); await pause(70);
    p.respond(p.take('lifecycle.ready'), {connectionEpoch:2}); await tick();
    p.respond(p.take('event.subscribe'), {subscriptionId:'reconnected-events',name:'early'});
    p.context.testNativeReceivers[1](encode({sessionId:'s',documentId:'d',channel:'event',kind:'event.emit',
      payload:{subscriptionId:'reconnected-events',connectionEpoch:2,payload:{value:2}}}));
    await tick();
    assert.deepStrictEqual(received, [1,2], 'first event after reconnect was lost');
    clean(p); p.receiver();
  }
  for (const order of ['completion_first','same_turn','later']) {
    const p = page(); await p.ready();
    let settlements = 0;
    const operation = p.api.resource.pickFiles({}).then(value => { settlements++; return value; });
    await tick(); p.respond(p.take('event.subscribe'), {subscriptionId:'resource-events',name:'nexus.resource.completed'});
    await tick(); const start = p.take('resource.pickFiles');
    const completed = () => p.dispatch('event', 'event.emit', {
      subscriptionId:'resource-events',name:'nexus.resource.completed',connectionEpoch:1,
      payload:{operationId:'operation-early',result:{cancelled:true}}
    });
    if (order === 'completion_first') completed();
    p.respond(start, {operationId:'operation-early'});
    if (order === 'later') await tick();
    if (order !== 'completion_first') completed();
    const result = await Promise.race([operation, pause(30).then(() => { throw new Error(order + ': completion lost'); })]);
    assert.strictEqual(result.operationId,'operation-early'); completed(); await tick();
    assert.strictEqual(settlements,1); clean(p); p.receiver();
  }
  for (const kind of ['transform','store']) {
    const options = {}, p = page(options); await p.ready();
    let owned;
    if (kind === 'transform') {
      const started = p.api.interaction.transform.begin({targets:[{targetId:'t',propertyPath:'location'}]});
      await tick(); p.respond(p.take('interaction.transform.begin'), {}); owned = await started;
    } else {
      owned = p.api.state.store('items', {shape:'list'});
      await tick(); p.respond(p.take('state.subscribe'), {subscriptionId:'owned',canonicalKey:'items'}); await tick();
    }
    options.rejectPost = true; owned.dispose(); await tick(); p.context.flushUpstream(); await tick();
    assert.strictEqual(options.communicationFailures, 1, kind + ' background release failure was ignored');
    assert.strictEqual(p.timers.size, 0); clean(p); p.receiver();
  }
  for (const failure of ['rejectPost', 'throwPost']) {
    const options = {}, p = page(options); await p.ready(); options[failure] = true;
    const error = await rejected(p.api.action.call('rejected', {}, {timeoutMs:20}));
    assert.strictEqual(error.code, 'transport_failed');
    assert.strictEqual(p.timers.size, 0); assert.strictEqual(p.sent.length, 0);
    clean(p); p.receiver();
  }
  {
    const options = {}, p = page(options); await p.ready();
    const started = p.api.interaction.transform.begin({targets:[{targetId:'t',propertyPath:'location'}]});
    await tick(); p.respond(p.take('interaction.transform.begin'), {});
    const handle = await started;
    assert.strictEqual(handle.update([{targetId:'t',propertyPath:'location',value:[1,2,3]}]), true);
    p.take('interaction.transform.update');
    const waiting = rejected(p.api.action.call('waiting', {})); await tick(); p.take('action.call');
    options.rejectPost = true;
    handle.update([{targetId:'t',propertyPath:'location',value:[4,5,6]}]);
    await pause(40); await waiting;
    assert.strictEqual(options.communicationFailures, 1);
    assert.strictEqual(handle.active, false); assert.strictEqual(p.timers.size, 0);
    assert.strictEqual(p.sent.length, 0); clean(p); p.receiver();
  }
  await responseRaces(); await resourcesAndDelays(); await dragRaces();
  await subscriptionsAndOwnership(); await reconnectAndTerminalRaces(); await failures();
  await cachedResultRaces();
  await resourceBudgets();
  await fileRequestDeadlines();
  await concurrentStateSubscriptions();
}
main().then(() => console.log('bridge lifecycle complete')).catch(error => { console.error(error); process.exit(1); });
"""
)
