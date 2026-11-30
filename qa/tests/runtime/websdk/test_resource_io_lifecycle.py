"""Resource IO disposal races through the delivered receiver and event bridge."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from qa.tests._paths import REPO_ROOT


@pytest.mark.parametrize(
    "scenario",
    [
        "immediate",
        "pending",
        "active",
        "shared",
        "reading",
        "reentrant",
        "pick_pending",
        "pick_reading",
        "release_rejected",
        "active_release_rejected",
    ],
)
def test_resource_io_disposal_stops_late_imports(tmp_path: Path, scenario: str) -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required for resource lifecycle tests."
    preload = REPO_ROOT / "nexus_web/runtime/preload_resources"
    sdk = REPO_ROOT / "nexus_web/websdk"
    sources = [
        (preload / "webui_receiver.js").read_text(encoding="utf-8"),
        (preload / "webui_bridge.generated.js").read_text(encoding="utf-8"),
        (sdk / "nexus-resource-io.js").read_text(encoding="utf-8"),
    ]
    script = tmp_path / "lifecycle.cjs"
    script.write_text(
        "const sources = "
        + json.dumps(sources)
        + ";\n"
        + Path(__file__).with_name("_upstream_harness.js").read_text(encoding="utf-8")
        + _BEHAVIOR,
        encoding="utf-8",
    )
    completed = subprocess.run([node, str(script), scenario], capture_output=True, text=True, timeout=15)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert completed.stdout.strip() == scenario + " passed"


@pytest.mark.parametrize("plural", [False, True])
@pytest.mark.parametrize(
    "stage", ["upload", "commit", "missing_upload", "cleanup", "cancelled", "pick_cancelled", "success"]
)
def test_save_selection_cleanup_and_cancellation(tmp_path: Path, plural: bool, stage: str) -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required for resource lifecycle tests."
    script = tmp_path / "save_lifecycle.cjs"
    script.write_text(_SAVE_BEHAVIOR, encoding="utf-8")
    completed = subprocess.run(
        [node, str(script), str(REPO_ROOT / "nexus_web/websdk/nexus-resource-io.js"), str(plural), stage],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


_SAVE_BEHAVIOR = r"""
const assert = require('assert');
const ResourceIO = require(process.argv[2]);
const plural = process.argv[3] === 'True', stage = process.argv[4];
async function main() {
  const original = Object.assign(new Error('save failed'), {code:'transfer_failed'});
  const cleanup = Object.assign(new Error('cleanup failed'), {code:'cleanup_failed'});
  const cancelled = [], committed = [];
  const selectionId = plural ? 'directory_selection' : 'file_selection';
  let uploadCount = 0;
  const saved = {ok:true, fileName:'saved.txt', byteLength:1, message:'saved'};
  const resource = {
    [plural ? 'pickSaveDirectory' : 'pickSaveTarget']() {
      return Promise.resolve({operationId:selectionId, result:stage === 'pick_cancelled'
        ? {cancelled:true} : {destinationRef:{destinationId:'destination'}}});
    },
    upload() {
      uploadCount++;
      if (stage === 'cleanup' || (stage === 'upload' && (!plural || uploadCount === 2))) {
        return Promise.reject(original);
      }
      return Promise.resolve({resourceId:'upload_' + uploadCount});
    },
    [plural ? 'commitSaveResources' : 'commitSaveResource'](fields) {
      committed.push(fields);
      if (stage === 'commit') return Promise.reject(original);
      return Promise.resolve({operationId:'commit', result:stage === 'cancelled'
        ? {cancelled:true} : plural ? fields.items.map(() => saved) : saved});
    },
    cancelOperation(id) {
      cancelled.push(id);
      return stage === 'cleanup' ? Promise.reject(cleanup) : Promise.resolve({cancelled:true});
    }
  };
  if (stage === 'missing_upload') delete resource.upload;
  const io = ResourceIO.createResourceIO({resource});
  const bytes = new Uint8Array([1]);
  const pending = plural ? io.saveFiles([{bytes,name:'a.txt'}, {bytes,name:'b.txt'}]) : io.saveFile(bytes);
  const failed = ['upload', 'commit', 'missing_upload', 'cleanup'].includes(stage);
  if (failed) {
    await assert.rejects(pending, error => stage === 'missing_upload'
      ? error.code === 'unsupported_feature' : error === original);
    assert.deepStrictEqual(cancelled, [selectionId], 'release the original selection after a failed save');
    if (stage !== 'commit') assert.strictEqual(committed.length, 0);
    if (stage === 'cleanup') assert.ok(global.__nexusHostMessageDiagnostics.messages.some(
      message => message.kind === 'resource_io_save_cleanup_failed' && message.errorCode === 'cleanup_failed'));
  } else {
    const result = await pending;
    const results = plural ? result : [result];
    assert.ok(results.length > 0);
    for (const value of results) {
      assert.strictEqual(value.cancelled, stage !== 'success');
      assert.strictEqual(value.ok, stage === 'success');
    }
    assert.deepStrictEqual(cancelled, [], 'successful and normally cancelled saves need no failure cleanup');
    if (stage === 'pick_cancelled') assert.strictEqual(uploadCount, 0);
  }
  io.dispose();
}
main().catch(error => {console.error(error); process.exitCode = 1;});
"""


_BEHAVIOR = r"""
const assert = require('assert');
const vm = require('vm');
const tick = () => new Promise(resolve => setImmediate(resolve));
const encode = value => Buffer.from(JSON.stringify(value)).toString('base64');
const name = 'nexus.external_files.import';
function deferred() {
  let resolve;
  const promise = new Promise(done => resolve = done);
  return {promise, resolve};
}
async function main(scenario) {
  const sent = [], receipts = [], reads = [], dispatches = [], receivers = [];
  const read = deferred(), pick = deferred();
  const target = {closest() { return this; }};
  let hitTests = 0;
  const context = vm.createContext({
    ArrayBuffer, Uint8Array, TextDecoder, setTimeout, clearTimeout,
    addEventListener() {}, removeEventListener() {}, performance: {now: () => Date.now()},
    btoa: value => Buffer.from(value, 'binary').toString('base64'),
    atob: value => Buffer.from(value, 'base64').toString('binary'),
    document: {elementFromPoint() { hitTests++; return target; }},
    innerWidth: 100, innerHeight: 100,
    nexusWebUIPostMessage(raw) {
      if (raw) sent.push(JSON.parse(Buffer.from(raw, 'base64').toString()));
      return true;
    },
    NexusResourceDOM: {installInto() {
      return {dispatch: ctx => dispatches.push(ctx), disposeDom() {}};
    }}
  });
  vm.runInContext('window = globalThis', context);
  const registerReceiver = (route, fn) => receivers[route] = raw => fn(raw, () => {});
  const stopReceiver = vm.runInContext(sources[0], context)({registerReceiver, communicationFailed() {}});
  const stopBridge = vm.runInContext(sources[1], context)(connectUpstream(context, {
    registerReceiver, sessionId:'s', documentId:'d', communicationFailed() {}
  }));
  vm.runInContext(sources[2], context);
  const api = context.__nexusWebUI;
  function take(method) {
    context.flushUpstream();
    const index = sent.findIndex(message => message.method === method);
    assert.notStrictEqual(index, -1, method + ': ' + JSON.stringify(sent));
    return sent.splice(index, 1)[0];
  }
  function respond(request, result, error) {
    receivers[0](encode({...request, messageType:'response', ok:!error, result, error}));
  }
  function emit(files = []) {
    receivers[1](encode({protocolVersion:1, messageType:'event', sessionId:'s', documentId:'d',
      channel:'event', kind:'event.emit', payload:{subscriptionId:'imports', name, connectionEpoch:1,
        payload:{importId:'batch', source:'drop', files, rejected:[]}}}));
  }
  const ready = api.ready();
  respond(take('lifecycle.ready'), {connectionEpoch:1, features:[]}); await ready;
  api.resource.pickFiles = () => pick.promise;
  api.resource.arrayBuffer = ref => { reads.push(ref); return read.promise; };
  api.resource.reportImport = batch => { receipts.push(...batch); return Promise.resolve({}); };
  const create = () => context.NexusResourceIO.createResourceIO(api);
  const io = create();
  let oldCalls = 0, newCalls = 0;
  const pending = Promise.all(['onImport', 'onFiles', 'onImages', 'onText'].map(kind =>
    io[kind](() => oldCalls++)));
  if (scenario === 'immediate') {
    io.dispose(); await pending; await tick(); context.flushUpstream();
    assert.strictEqual(sent.filter(message => message.method === 'event.subscribe').length, 0);
  } else {
    await tick(); const subscription = take('event.subscribe');
    if (['pending', 'shared', 'release_rejected'].includes(scenario)) io.dispose();
    let replacement, active;
    if (scenario === 'shared') {
      replacement = create(); active = replacement.onImport(() => newCalls++); await tick();
      context.flushUpstream(); assert.strictEqual(sent.length, 0, 'reuse pending host subscription');
    }
    if (scenario === 'release_rejected') {
      const rejected = assert.rejects(pending, /cleanup rejected/);
      respond(subscription, {subscriptionId:'imports', name}); await tick();
      respond(take('event.unsubscribe'), null, {code:'internal_error', message:'cleanup rejected'});
      await rejected; await tick();
      assert.strictEqual(oldCalls, 0);
      assert.ok(context.__nexusHostMessageDiagnostics.messages.some(
        message => message.kind === 'resource_io_external_files_unavailable'));
      stopBridge(); stopReceiver(); console.log(scenario + ' passed'); return;
    }
    respond(subscription, {subscriptionId:'imports', name});
    if (scenario === 'pending') {
      await tick(); respond(take('event.unsubscribe'), {unsubscribed:true});
    }
    await pending;
    if (scenario === 'active_release_rejected') {
      io.dispose(); await tick();
      respond(take('event.unsubscribe'), null, {code:'internal_error', message:'cleanup rejected'});
      await tick();
      assert.ok(context.__nexusHostMessageDiagnostics.messages.some(
        message => message.kind === 'resource_io_unsubscribe_failed' && message.errorCode === 'internal_error'));
      assert.strictEqual(oldCalls, 0);
      stopBridge(); stopReceiver(); console.log(scenario + ' passed'); return;
    }
    if (active) await active;
    if (scenario === 'active') {
      emit(); await tick(); assert.strictEqual(oldCalls, 1); oldCalls = 0; io.dispose();
    }
    if (scenario === 'reading') {
      emit([{itemId:'text', name:'text.txt', resourceRef:{kind:'text', resourceId:'text'}}]);
      await tick(); assert.strictEqual(reads.length, 1); io.dispose();
    }
    if (scenario.startsWith('pick_')) {
      const result = io.pickFiles();
      const picked = {result:{importId:'pick', files:[
        {itemId:'picked', name:'pick.txt', resourceRef:{kind:'text', resourceId:'picked'}}]}};
      if (scenario === 'pick_reading') {
        pick.resolve(picked); await tick(); assert.strictEqual(reads.length, 1);
      }
      io.dispose(); pick.resolve(picked); read.resolve(new Uint8Array([65]).buffer);
      assert.strictEqual(await result, null, 'late pick cannot reach downstream DOM insertion');
      await tick();
      assert.strictEqual(receipts.length, scenario === 'pick_reading' ? 1 : 0);
      assert.strictEqual(dispatches.length, 0);
      assert.strictEqual(hitTests, 0);
    }
    if (scenario === 'reentrant') {
      // Dispose from one handler while the current delivery still owns a snapshot.
      await io.onImport(() => io.dispose());
      await io.onImport(() => { throw new Error('late callback ran'); });
      let afterDispose = 0;
      await io.onImport(() => afterDispose++);
      emit(); await tick();
      assert.strictEqual(oldCalls, 1); oldCalls = 0;
      assert.strictEqual(afterDispose, 0);
      assert.strictEqual(dispatches.length, 0);
    }
    const baseline = {hits:hitTests, dispatches:dispatches.length};
    emit([{itemId:'late', name:'late.txt', resourceRef:{kind:'text', resourceId:'late'}}]);
    await tick();
    if (scenario === 'shared') {
      assert.strictEqual(reads.length, 1, 'only the replacement reads the resource');
      read.resolve(new Uint8Array([65]).buffer); await tick();
      assert.strictEqual(newCalls, 1);
      context.flushUpstream(); assert.strictEqual(sent.length, 0, 'old release preserves shared host reference');
      replacement.dispose();
    } else {
      assert.strictEqual(reads.length, ['reading', 'pick_reading'].includes(scenario) ? 1 : 0, 'released instance starts no reads');
      if (scenario === 'reading') {
        read.resolve(new Uint8Array([65]).buffer); await tick();
        assert.strictEqual(receipts.length, 1, 'completed read still releases its import lease');
        assert.deepStrictEqual(Array.from(receipts[0].itemIds), ['text']);
      }
      assert.strictEqual(hitTests, baseline.hits, 'no late DOM hit testing');
      assert.strictEqual(dispatches.length, baseline.dispatches, 'no late DOM dispatch');
    }
    assert.strictEqual(oldCalls, 0, 'disposed listeners must stay inactive');
    if (scenario !== 'pending') { await tick(); respond(take('event.unsubscribe'), {unsubscribed:true}); await tick(); }
  }
  // Post-disposal registrations return inert handles and never start a subscription.
  const handle = await io.onImport(() => oldCalls++); await handle.release(); await handle.unsubscribe();
  io.dispose(); await tick(); context.flushUpstream();
  assert.strictEqual(sent.length, 0, 'no subscription resurrection or duplicate release');
  stopBridge(); stopReceiver();
  console.log(scenario + ' passed');
}
main(process.argv[2]).catch(error => { console.error(error); process.exitCode = 1; });
"""
