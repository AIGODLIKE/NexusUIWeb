from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest

from nexus_web.build_scripts.generators.embedded_sources import webui_receiver_source
from nexus_web.cef.page_data import PageDataMessage, page_data_batches
from nexus_web.runtime.webui.host_message import (
    ChannelName,
    HostMessage,
    encode_host_message,
)
from nexus_web.runtime.webui.protocol_base import (
    decode_base64_json,
)


def _renderer_receiver_script() -> str:
    return webui_receiver_source()


def test_host_message_encodes_envelope() -> None:
    message = HostMessage(
        channel="state",
        kind="store.changed",
        session_id="session.main",
        document_id="document.main",
        payload={"value": 12},
    )

    encoded = encode_host_message(message)
    decoded = decode_base64_json(encoded)

    assert decoded == {
        "protocolVersion": 1,
        "channel": "state",
        "kind": "store.changed",
        "sessionId": "session.main",
        "documentId": "document.main",
        "payload": {"value": 12},
    }


def test_host_message_rejects_unknown_channel() -> None:
    with pytest.raises(ValueError, match="Unsupported WebUI host_message channel"):
        HostMessage(
            channel=cast(ChannelName, "debug"),
            kind="trace",
            session_id="session.main",
            document_id="document.main",
        )


def test_host_message_batches_encoded_fifo_payloads() -> None:
    messages = (
        HostMessage(channel="event", kind="first", session_id="session.main", document_id="document.main"),
        HostMessage(channel="lifecycle", kind="second", session_id="session.main", document_id="document.main"),
    )

    encoded = tuple(PageDataMessage("host", encode_host_message(message)) for message in messages)
    assert tuple(page_data_batches(encoded)) == (encoded,)
    decoded = [decode_base64_json(item.payload) for item in encoded]
    assert all(isinstance(item, dict) for item in decoded)
    assert [item["kind"] for item in decoded if isinstance(item, dict)] == ["first", "second"]


def test_host_message_receiver_script_keeps_queue_until_channel_handler_exists() -> None:
    script = _renderer_receiver_script()

    expected_snippets = (
        "__nexusHostMessageDiagnostics: diagnostics,",
        "droppedMessages:0",
        "var maxQueue = 128",
        "entry.complete(true);",
        "receiver.expired",
        "diagnostics.decodeErrors += 1;",
        "diagnostics.handlerErrors += 1;",
        "function register(channel, handler)",
        "Promise.resolve().then(flush).catch",
        "window.addEventListener('pagehide', dispose, {once:true});",
    )
    for snippet in expected_snippets:
        assert snippet in script


def test_host_message_receiver_runtime_diagnostics(tmp_path: Path) -> None:
    node = shutil.which("node")
    assert node is not None
    script = tmp_path / "receiver_capacity.js"
    script.write_text(
        "const source = " + json.dumps(_renderer_receiver_script()) + ";\n" + _RECEIVER_BEHAVIOR, encoding="utf-8"
    )
    completed = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=10)
    assert completed.returncode == 0, completed.stdout + completed.stderr


_RECEIVER_BEHAVIOR = r"""
const assert = require('assert');
const {TextDecoder} = require('util');
global.atob = value => {
  if (value === 'invalid-base64') throw Error('bad encoding');
  return Buffer.from(value, 'base64').toString('binary');
};
let now = 0, nextTimer = 0, failures = 0;
const timers = new Map();
global.performance = {now:() => now};
global.window = {
  setTimeout(fn, ms) {const id = ++nextTimer; timers.set(id, {fn:() => {timers.delete(id);fn();}, ms}); return id;},
  clearTimeout(id) {timers.delete(id);}, addEventListener() {}, removeEventListener() {}
};
function page() {
  let receive;
  const cleanup = eval(source)({communicationFailed:() => failures++, registerReceiver(route, fn) {receive = fn;}});
  return {receive, cleanup, diagnostics:window.__nexusHostMessageDiagnostics};
}
const encode = payload => Buffer.from(JSON.stringify({channel:'state',payload})).toString('base64');
async function main() {
  let p = page(), results = [];
  assert.strictEqual(p.receive('invalid-base64', ok => results.push(ok)), false);
  assert.strictEqual(p.diagnostics.decodeErrors, 1);
  assert.deepStrictEqual(results, [false]); assert.strictEqual(failures, 1);
  assert.strictEqual(window.__nexusHostMessageDiagnostics, undefined);

  p = page(); results = [];
  for (let i = 0; i < 128; i++) assert.strictEqual(p.receive(encode(i), ok => results.push(ok)), true);
  assert.deepStrictEqual(results, [], 'admission is not dispatch');
  assert.strictEqual(p.receive(encode(128), ok => results.push(ok)), false);
  assert.deepStrictEqual(results, [false]);
  assert.strictEqual(p.diagnostics.queueDrops, 0);
  assert.strictEqual(failures, 2);

  p = page(); results = [];
  const large = encode('x'.repeat(32000));
  for (let i = 0; i < Math.floor(512*1024/large.length); i++) assert(p.receive(large, ok => results.push(ok)));
  assert.strictEqual(p.receive(large, ok => results.push(ok)), false);
  assert.deepStrictEqual(results, [false]); assert.strictEqual(failures, 3);

  p = page(); results = []; let delivered = 0;
  p.receive(encode(1), ok => results.push(ok));
  await Promise.resolve(); assert.deepStrictEqual(results, []);
  now = 999;
  window.registerHostMessageHandler('state', () => delivered++);
  await Promise.resolve(); assert.strictEqual(delivered, 1); assert.deepStrictEqual(results, [true]);
  window.registerHostMessageHandler('state', () => {throw Error('user handler');});
  p.receive(encode(2), ok => results.push(ok));
  await Promise.resolve(); assert.strictEqual(p.diagnostics.handlerErrors, 1);
  assert.deepStrictEqual(results, [true,true]); assert.strictEqual(failures, 3);
  p.cleanup();

  now = 0; p = page(); results = [];
  p.receive(encode(3), ok => results.push(ok));
  await Promise.resolve(); now = 1000;
  [...timers.values()][0].fn();
  assert.deepStrictEqual(results, [false]); assert.strictEqual(failures, 4);
  assert.strictEqual(window.__nexusHostMessageDispose, undefined);
  assert.strictEqual(timers.size, 0);
}
main().catch(error => {console.error(error);process.exit(1);});
"""


def test_receiver_installation_ownership_and_release_races(tmp_path: Path) -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required for receiver lifecycle tests."
    script = tmp_path / "receiver_lifecycle.js"
    script.write_text(
        "const source = "
        + json.dumps(webui_receiver_source())
        + ";\n"
        + r"""
const assert = require('assert');
const vm = require('vm');
function page() {
  const listeners = new Set();
  const context = vm.createContext({
    atob: value => Buffer.from(value, 'base64').toString('binary'),
    TextDecoder, Uint8Array, performance:{now:() => 0}, setTimeout, clearTimeout,
    addEventListener: (type, listener) => listeners.add(listener),
    removeEventListener: (type, listener) => listeners.delete(listener)
  });
  vm.runInContext('window = globalThis', context);
  const installer = vm.runInContext(source, context);
  const receivers = [];
  const install = parameters => installer({...parameters, registerReceiver(route, fn) { receivers[route] = fn; }});
  assert.strictEqual(context.__nexusHostMessageReceive, undefined);
  assert.strictEqual(listeners.size, 0);
  return { context, install, listeners, receivers };
}
const message = Buffer.from(JSON.stringify({channel:'state', payload:12})).toString('base64');
async function main() {
  const a = page(), b = page();
  const disposeA = a.install({sessionId:'a',documentId:'1'});
  const disposeB = b.install({sessionId:'b',documentId:'2'});
  let deliveredA = 0, deliveredB = 0;
  const receiveA = a.receivers[1];
  const registerA = a.context.registerHostMessageHandler;
  const dispatchersA = a.context.__nexusHostMessageDispatchers;
  registerA('state', () => { deliveredA++; disposeA(); });
  registerA('state', () => { throw new Error('ran after dispose'); });
  b.context.registerHostMessageHandler('state', () => deliveredB++);
  [message, message].forEach(raw => receiveA(raw, () => {}));
  b.receivers[1](message, () => {});
  await Promise.resolve();
  assert.strictEqual(deliveredA, 1);
  assert.strictEqual(deliveredB, 1);
  assert.strictEqual(a.listeners.size, 0);
  assert.strictEqual(Object.keys(dispatchersA).length, 0);
  assert.strictEqual(a.context.__nexusHostMessageDiagnostics, undefined);
  assert.strictEqual(receiveA(message), false); registerA('state', () => deliveredA++); disposeA();
  await Promise.resolve();
  assert.strictEqual(deliveredA, 1);
  assert.strictEqual(b.listeners.size, 1);
  disposeB();

  const c = page();
  const disposeC = c.install({});
  let called = false;
  c.context.registerHostMessageHandler('state', () => { called = true; });
  c.receivers[1](message, () => {});
  const replacement = () => {};
  c.context.registerHostMessageHandler = replacement;
  disposeC(); disposeC();
  await Promise.resolve();
  assert.strictEqual(called, false);
  assert.strictEqual(c.context.registerHostMessageHandler, replacement);
  assert.strictEqual(c.listeners.size, 0);

  const d = page();
  d.context.addEventListener = (type, listener) => {
    d.listeners.add(listener); throw new Error('installation cause');
  };
  d.context.removeEventListener = (type, listener) => {
    d.listeners.delete(listener); throw new Error('cleanup error');
  };
  assert.throws(() => d.install({}), /installation cause/);
  assert.strictEqual(d.listeners.size, 0);
  for (const key of ['__nexusHostMessageReceive', 'registerHostMessageHandler',
                     '__nexusHostMessageDispatchers', '__nexusHostMessageDiagnostics', '__nexusHostMessageDispose']) {
    assert.strictEqual(d.context[key], undefined);
  }
  const e = page();
  const disposeE = e.install({});
  e.context.removeEventListener = () => { throw new Error('cleanup error'); };
  assert.throws(disposeE, /cleanup error/);
  assert.strictEqual(e.context.__nexusHostMessageReceive, undefined);
  assert.strictEqual(e.context.registerHostMessageHandler, undefined);
  disposeE();
  for (const failure of [undefined, null, false, 0, '']) {
    const f = page();
    const disposeF = f.install({});
    f.context.removeEventListener = (type, listener) => { f.listeners.delete(listener); throw failure; };
    let caught = false;
    try { disposeF(); } catch (error) { caught = true; assert.strictEqual(error, failure); }
    assert.ok(caught, 'falsy cleanup exception was swallowed');
    assert.strictEqual(f.listeners.size, 0);
    assert.strictEqual(f.context.__nexusHostMessageReceive, undefined);
    assert.strictEqual(f.context.registerHostMessageHandler, undefined);
    disposeF();
  }
}
main().catch(error => { console.error(error); process.exit(1); });
""",
        encoding="utf-8",
    )
    completed = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=10)
    assert completed.returncode == 0, completed.stdout + completed.stderr
