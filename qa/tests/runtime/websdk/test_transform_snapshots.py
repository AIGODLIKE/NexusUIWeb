"""Cumulative transform previews and admission-aware finalization."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from qa.tests._paths import REPO_ROOT


@pytest.mark.parametrize(
    "case",
    ["snapshots", "pending_begin", "end_fallback", "admission", "limits", "release", "identity", "rotation_reconcile"],
)
def test_transform_snapshots_and_finalization(tmp_path: Path, case: str) -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required for SDK behavior tests."
    root = REPO_ROOT / "nexus_web/runtime/preload_resources"
    sources = [(root / name).read_text(encoding="utf-8") for name in ("webui_receiver.js", "webui_bridge.generated.js")]
    script = tmp_path / "transform.js"
    script.write_text("const sources = " + json.dumps(sources) + ";\n" + _BEHAVIOR, encoding="utf-8")
    completed = subprocess.run([node, str(script), case], capture_output=True, text=True, timeout=20)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert completed.stdout.strip() == case


_BEHAVIOR = (
    Path(__file__).with_name("_upstream_harness.js").read_text(encoding="utf-8")
    + r"""
const assert = require('assert'), vm = require('vm');
const tick = () => new Promise(resolve => setImmediate(resolve));
const targets = [{targetId:'A',propertyPath:'location'}, {targetId:'A',propertyPath:'scale'},
                 {targetId:'B',propertyPath:'rotation_euler'}];
const update = (index, value) => ({...targets[index],value:[value,value,value]});
const plain = value => JSON.parse(JSON.stringify(value));
function page() {
  const sent = [], wire = [], timers = new Map(), listeners = new Map();
  let now = 10, reject = false, failures = 0;
  const context = vm.createContext({
    btoa: value => Buffer.from(value,'binary').toString('base64'),
    atob: value => Buffer.from(value,'base64').toString('binary'),
    TextDecoder,
    performance:{now:() => now},
    setTimeout(callback, ms) { const token = {}; timers.set(token,{callback,ms}); return token; },
    clearTimeout: token => timers.delete(token),
    addEventListener() {}, removeEventListener() {},
    nexusWebUIPostMessage(raw, kind, key, latency) {
      if (reject) return false;
      wire.push({raw,kind,key,latency});
      if (raw) sent.push(JSON.parse(Buffer.from(raw,'base64').toString())); return true;
    }
  });
  vm.runInContext('window = globalThis; testNativeReceivers = []',context);
  const receiver = vm.runInContext(sources[0],context)({registerReceiver:(route,fn) => context.testNativeReceivers[route] = raw => fn(raw, () => {})});
  const cleanup = vm.runInContext(sources[1],context)(connectUpstream(context, {registerReceiver:(route,fn) => context.testNativeReceivers[route] = raw => fn(raw, () => {}),sessionId:'s',documentId:'d',communicationFailed:() => failures++}));
  const api = context.__nexusWebUI;
  const nativePost = context.nexusWebUIPostMessage;
  const element = {
    addEventListener: (type, fn) => listeners.set(type,fn),
    removeEventListener: type => listeners.delete(type),
    setPointerCapture() {}, releasePointerCapture() {}
  };
  function take(method) {
    context.flushUpstream();
    const index = sent.findIndex(message => message.method === method);
    assert.ok(index >= 0, method + ': ' + JSON.stringify(sent)); return sent.splice(index,1)[0];
  }
  function respond(request, error) {
    context.testNativeReceivers[0](Buffer.from(JSON.stringify({...request,messageType:'response',ok:!error,
      result:{connectionEpoch:1},error})).toString('base64'));
  }
  async function ready() { const promise = api.ready(); respond(take('lifecycle.ready')); await promise; }
  async function begin(customTargets = targets) {
    const promise = api.interaction.transform.begin({targets:customTargets}); await tick();
    respond(take('interaction.transform.begin')); return promise;
  }
  function flush() {
    now += 4;
    context.flushUpstream();
    for (const [token, task] of [...timers]) if (task.ms <= 4) { timers.delete(token); task.callback(); }
    context.flushUpstream();
  }
  const pointer = (type, index, value) => listeners.get(type)?.({pointerId:1,index,clientX:value,preventDefault() {}});
  function close() { cleanup(); receiver(); assert.strictEqual(timers.size,0); }
  return {context,api,element,take,respond,ready,begin,flush,pointer,close,cleanup,sent,timers,
          reject: value => { context.nexusWebUIPostMessage = value ? undefined : nativePost; }, failures:() => failures, wire};
}
async function failure(promise, code) {
  const error = await promise.then(() => null,error => error);
  assert.ok(error, 'operation unexpectedly succeeded'); if (code) assert.strictEqual(error.code,code);
}
async function finish(p, handle) {
  const cancelled = handle.cancel(); await tick(); p.respond(p.take('interaction.transform.cancel')); await cancelled;
}
async function snapshots() {
  const p = page(); await p.ready(); const handle = await p.begin();
  handle.update([update(0,1)]); assert.deepStrictEqual(p.take('interaction.transform.update').payload.updates,[update(0,1)]);
  handle.update([update(1,2)]); handle.update([update(2,3)]); p.flush();
  assert.deepStrictEqual(p.take('interaction.transform.update').payload.updates,[update(0,1),update(1,2),update(2,3)]);
  p.flush(); handle.update([update(0,4)]);
  assert.deepStrictEqual(p.take('interaction.transform.update').payload.updates,[update(0,4),update(1,2),update(2,3)]);
  await finish(p,handle);
  const next = await p.begin(); next.update([update(2,9)]);
  assert.deepStrictEqual(p.take('interaction.transform.update').payload.updates,[update(2,9)]);
  await finish(p,next); p.close();
}
async function pending_begin() {
  for (const earlyEnd of [false,'partial','fallback']) {
    const p = page(); await p.ready(); const phases = [], previews = [];
    const gesture = p.api.interaction.transform.drag({pointerId:1,currentTarget:p.element,index:0,clientX:0}, {
      targets, updates(event, context) {
        phases.push(context.phase);
        return earlyEnd === 'fallback' && context.phase === 'end' ? [] : [update(event.index,event.clientX)];
      }, onPreview: updates => previews.push(plain(updates))
    });
    await tick(); const request = p.take('interaction.transform.begin');
    p.pointer('pointermove',0,1); p.pointer('pointermove',1,2); p.pointer('pointermove',2,3);
    assert.deepStrictEqual(previews,[[update(0,1)],[update(1,2)],[update(2,3)]], 'preview callbacks must retain delta arguments');
    if (earlyEnd) {
      p.pointer('pointerup',0,4);
      p.respond(request); await gesture.ready; await tick();
      if (earlyEnd === 'partial') {
        assert.strictEqual(p.sent.some(message => message.method === 'interaction.transform.end'),false);
        p.respond(p.take('interaction.transform.cancel'));
      } else {
        const end = p.take('interaction.transform.end');
        assert.deepStrictEqual(end.payload.updates,[update(0,1),update(1,2),update(2,3)]); p.respond(end);
      }
      assert.strictEqual(p.sent.some(message => message.method === 'interaction.transform.update'),false);
    } else {
      p.respond(request); const handle = await gesture.ready;
      assert.deepStrictEqual(p.take('interaction.transform.update').payload.updates,[update(0,1),update(1,2),update(2,3)]);
      assert.strictEqual(phases.includes('start'),false,'late begin overwrote pointer movement');
      await finish(p,handle);
    }
    await tick(); p.close();
  }
}
async function end_fallback() {
  for (const final of [undefined, [], [update(0,7)], targets.map((_,index) => update(index,8))]) {
    const p = page(); await p.ready(); let errors = 0;
    const gesture = p.api.interaction.transform.drag({pointerId:1,currentTarget:p.element,index:0,clientX:1}, {
      targets, updates: (event, context) => context.phase === 'end' ? final : [update(event.index,event.clientX)],
      onError: () => errors++
    });
    await tick(); p.respond(p.take('interaction.transform.begin')); await gesture.ready;
    p.pointer('pointermove',1,2); p.pointer('pointermove',2,3); p.pointer('pointerup',0,9); await tick();
    if (final?.length === 1) {
      assert.strictEqual(errors,1); p.respond(p.take('interaction.transform.cancel'));
      assert.strictEqual(p.sent.some(message => message.method === 'interaction.transform.end'),false);
    } else {
      const end = p.take('interaction.transform.end');
      assert.deepStrictEqual(end.payload.updates,final?.length ? final : [update(0,1),update(1,2),update(2,3)]);
      assert.strictEqual(errors,0); p.respond(end);
    }
    await tick(); p.close();
  }
}
async function admission() {
  for (const method of ['commit','cancel']) {
    const p = page(); await p.ready(); const handle = await p.begin();
    handle.update(targets.map((_,index) => update(index,1)));
    handle.update([update(1,2)]);
    p.flush(); p.reject(true); await failure(handle[method](), 'transport_failed');
    assert.strictEqual(handle.active,true,'pre-admission rejection lost the live transaction');
    assert.strictEqual(p.failures(),0); p.flush(); assert.strictEqual(p.failures(),0);
    p.reject(false);
    const promise = handle[method](); const failed = failure(promise); await tick();
    const request = p.take('interaction.transform.' + (method === 'commit' ? 'end' : 'cancel'));
    assert.strictEqual(handle.update([update(0,99)]),false);
    p.respond(request,{code:'provider_failed',message:'host cannot finalize'}); await failed;
    assert.strictEqual(handle.active,false); assert.strictEqual(p.failures(),1);
    assert.strictEqual(p.sent.filter(message => message.method === request.method).length,0,'finalization replayed');
    p.close();
  }
}
async function limits() {
  const p = page(); await p.ready();
  await failure(p.api.interaction.transform.begin({targets:Array.from({length:65},(_,i) => ({targetId:'t'+i,propertyPath:'location'}))}), 'payload_too_large');
  const large = Array.from({length:64},(_,i) => ({targetId:'t'+i+'界'.repeat(150),propertyPath:'location'}));
  const handle = await p.begin(large);
  const values = large.map(target => ({...target,value:[1,2,3]}));
  handle.update(values.slice(0,32)); p.take('interaction.transform.update');
  assert.throws(() => handle.update(values.slice(32)),error => error.code === 'payload_too_large');
  p.flush(); handle.update([values[0]]);
  assert.deepStrictEqual(p.take('interaction.transform.update').payload.updates,values.slice(0,32));
  await finish(p,handle); p.close();
  const q = page(); await q.ready();
  const waiting = Array.from({length:32},() => q.api.interaction.transform.begin({targets}));
  const settled = Promise.allSettled(waiting);
  await failure(q.api.interaction.transform.begin({targets}), 'rate_limited');
  q.close(); assert.strictEqual((await settled).every(result => result.status === 'rejected'),true);
}
async function release() {
  const p = page(); await p.ready();
  const gesture = p.api.interaction.transform.drag({pointerId:1,currentTarget:p.element,index:0,clientX:1}, {
    targets, updates: event => [update(event.index,event.clientX)], onPreview:() => p.cleanup()
  });
  const failed = failure(gesture.ready,'session_closed'); await tick();
  p.respond(p.take('interaction.transform.begin')); await failed;
  assert.strictEqual(p.sent.some(message => message.method === 'interaction.transform.update'),false); p.close();
}
async function identity() {
  const p = page(); await p.ready();
  assert.deepStrictEqual(p.wire[0].kind,'ordered');
  assert.strictEqual(p.wire[0].key,''); assert.strictEqual(p.wire[0].latency,'none');
  async function start() {
    const waiting = p.api.interaction.transform.begin({targets,interactionId:'reused'}); await tick();
    const request = p.take('interaction.transform.begin'), transport = p.wire.at(-1);
    assert.strictEqual(transport.kind,'ordered'); assert.strictEqual(transport.latency,'begin');
    p.respond(request); return {handle:await waiting,key:transport.key};
  }
  const first = await start(); first.handle.update([update(0,1)]); p.take('interaction.transform.update');
  assert.strictEqual(p.wire.at(-1).key,first.key); assert.strictEqual(p.wire.at(-1).latency,'renew');
  await finish(p,first.handle);
  assert.strictEqual(p.wire.at(-1).key,first.key); assert.strictEqual(p.wire.at(-1).latency,'end');
  const second = await start(); assert.notStrictEqual(first.key,second.key);
  assert.strictEqual(first.handle.update([update(0,99)]),false);
  second.handle.update([update(1,2)]); p.take('interaction.transform.update'); assert.strictEqual(p.wire.at(-1).key,second.key);
  await finish(p,second.handle);
  const rejected = p.api.interaction.transform.begin({targets,interactionId:'reused'});
  const failed = failure(rejected,'interaction_conflict'); await tick();
  const request = p.take('interaction.transform.begin'), key = p.wire.at(-1).key;
  p.respond(request,{code:'interaction_conflict'}); await failed; p.context?.flushUpstream();
  assert.deepStrictEqual(p.wire.at(-1),{raw:'',kind:'ordered',key,latency:'end'});
  p.close();
}
async function rotation_reconcile() {
  const p = page(); await p.ready();
  await failure(p.api.interaction.transform.begin({targets:[
    {targetId:'obj:1',propertyPath:'rotation'},
    {targetId:'obj:1',propertyPath:'rotation_euler'}
  ]}), 'invalid_params');
  let observedSuppressed = null;
  const subPromise = p.api.state.subscribe('blender.activeObject', {}, () => {
    observedSuppressed = p.api.interaction.transform.isSuppressed('obj:1', 'rotation');
  });
  await tick();
  const subReq = p.take('state.subscribe');
  p.context.testNativeReceivers[0](Buffer.from(JSON.stringify({
    ...subReq, messageType:'response', ok:true,
    result:{subscriptionId:'sub_rot',canonicalKey:'blender.activeObject:{}'}
  })).toString('base64'));
  await subPromise;
  const handle = await p.begin([{targetId:'obj:1',propertyPath:'rotation'}]);
  assert.strictEqual(p.api.interaction.transform.isSuppressed('obj:1', 'rotation'), true);
  const committed = handle.commit([{targetId:'obj:1',propertyPath:'rotation',value:[0.5,0.6,0.7]}]);
  await tick();
  p.respond(p.take('interaction.transform.end'));
  // Same-batch post-commit reconcile snapshot arriving right after the end response
  // must lift suppression before notifying listeners, even before commit microtasks run.
  p.context.testNativeReceivers[1](Buffer.from(JSON.stringify({
    protocolVersion:1, channel:'state', kind:'state.snapshot',
    sessionId:'s', documentId:'d',
    payload:{
      subscriptionId:'sub_rot', canonicalKey:'blender.activeObject:{}', connectionEpoch:1, forceReconcile:true,
      snapshot:{key:'blender.activeObject', snapshotRevision:1, item:{id:'obj:1', rotationMode:'QUATERNION', rotationEffective:[0.5,0.6,0.7]}}
    }
  })).toString('base64'));
  await committed;
  await tick();
  assert.strictEqual(observedSuppressed, false);
  assert.strictEqual(p.api.interaction.transform.isSuppressed('obj:1', 'rotation'), false);
  // External termination (interaction_not_active) releases handle without failing communication.
  const staleHandle = await p.begin([{targetId:'obj:1',propertyPath:'rotation'}]);
  const staleCancel = staleHandle.cancel();
  await tick();
  p.respond(p.take('interaction.transform.cancel'), {code:'interaction_not_active', message:'ended'});
  await failure(staleCancel, 'interaction_not_active');
  assert.strictEqual(p.failures(), 0);
  assert.strictEqual(p.api.interaction.transform.isSuppressed('obj:1', 'rotation'), false);
  p.close();
}
const cases = {snapshots,pending_begin,end_fallback,admission,limits,release,identity,rotation_reconcile};
cases[process.argv[2]]().then(() => console.log(process.argv[2])).catch(error => {console.error(error);process.exit(1);});
"""
)
