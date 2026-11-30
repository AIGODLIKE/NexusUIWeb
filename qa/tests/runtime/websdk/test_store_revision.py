"""State revisions survive host queue coalescing without changing content references."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest

from nexus_web.cef.page_data import PageDataMessage, PageDataTarget, PageDataWrite
from nexus_web.client_context import create_client_context
from nexus_web.public import WebStateContext, WebStateQuery, WebStateShape
from nexus_web.runtime.helper.page_delivery import PageDataOutbox
from nexus_web.runtime.webui.action.registry import WebUIActionDispatchContext, dispatch_webui_action
from nexus_web.runtime.webui.bridge import create_webui_bridge
from nexus_web.runtime.webui.host_message import HostMessage, encode_host_message
from nexus_web.runtime.webui.protocol import WebUIActionRequest, WebUIStateRequest
from nexus_web.runtime.webui.protocol_base import JSONValue
from nexus_web.runtime.webui.state.registry import StateProviderSchema
from nexus_web.runtime.webui.state.scheduler import WebUIStateScheduler
from qa.tests._paths import REPO_ROOT
from qa.tests.runtime.helper.test_page_data_outbox import _admit
from qa.tests.runtime.webui._protocol_fakes import WebSessionStore, _webui_session_request


@pytest.mark.parametrize("shape", ["item", "list"])
def test_coalesced_equivalent_snapshot_keeps_current_action_guard(tmp_path: Path, shape: WebStateShape) -> None:
    session = WebSessionStore().create_waiting_session(
        _webui_session_request(plugin_id="plugin.revision", client_key="client.revision")
    )
    document = session.document_id or ""
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    bridge = create_webui_bridge(context)
    now = [0.0]
    value = ["A"]
    scheduler = WebUIStateScheduler(clock=lambda: now[0])
    box = PageDataOutbox(clock=lambda: now[0])
    target = PageDataTarget(document, "revision-context", 1, 1)
    _admit(box, session.surface_id, target)
    deliveries: list[str] = []

    def source(query: WebStateQuery, state_context: WebStateContext) -> JSONValue:
        del query, state_context
        item: dict[str, JSONValue] = {"id": "one", "value": value[0]}
        return {"item": item} if shape == "item" else {"items": [item]}

    def accept(message: HostMessage) -> PageDataWrite:
        return box.enqueue(
            session.surface_id,
            target,
            1,
            (PageDataMessage("host", encode_host_message(message), message.coalesce_key),),
        )

    def send(
        surface: str,
        to: PageDataTarget,
        creation: int,
        messages: tuple[PageDataMessage, ...],
        end: int,
        deadline: int,
    ) -> PageDataWrite:
        del surface, to, creation, end, deadline
        deliveries.extend(message.payload for message in messages)
        return "accepted"

    try:
        bridge.state(
            "plugin.demo",
            source,
            schema=StateProviderSchema(
                shape=shape,
                fields={"id": {"type": "string"}, "value": {"type": "string"}},
                default_fields=("id", "value"),
            ),
        )
        bridge.action("plugin.guarded", lambda payload, ctx: {"executed": True}, state_guard_keys=("plugin.demo",))
        response, initial = scheduler.handle_request(
            session=session,
            origin="local_plugin:test",
            request=WebUIStateRequest(
                "subscribe", session.session_id, document, "state.subscribe", "plugin.demo", None, None
            ),
        )
        assert response.error is None and len(initial) == 1
        assert accept(initial[0]) == "accepted"
        box.pump(send)
        assert len(deliveries) == 1
        for changed in ("B", "A"):
            value[0] = changed
            now[0] += 0.1
            assert (
                scheduler.invalidate_state(
                    plugin_id=session.plugin_id, client_key=session.client_key, key="plugin.demo"
                )
                == 1
            )
            assert len(scheduler.flush_session(session=session, accept=accept)) == 1
            box.pump(lambda surface, to, creation, messages, end, deadline: "would_block")
            assert len(deliveries) == 1
        box.pump(send)
        assert len(deliveries) == 2
        assert scheduler.flush_session(session=session, accept=accept) == ()
        assert scheduler.next_state_flush_delay() is None
        payload = _page_guard(
            tmp_path, shape, response.result, deliveries, session.session_id, document, session.connection_epoch
        )
        dispatch_context = WebUIActionDispatchContext(
            plugin_id=session.plugin_id,
            client_key=session.client_key,
            session_id=session.session_id,
            document_id=document,
            surface_id=session.surface_id,
            window_key=session.window_key,
            origin="local_plugin:test",
            connection_epoch=session.connection_epoch,
        )
        for revision, success in ((1, False), (cast(int, payload["snapshotRevision"]), True)):
            result = dispatch_webui_action(
                context=dispatch_context,
                request=WebUIActionRequest(
                    "guard", session.session_id, document, "plugin.guarded", dict(payload, snapshotRevision=revision)
                ),
                validate_state_guard=lambda data, keys: scheduler.validate_action_state_guard(
                    session=session,
                    payload=data,
                    allowed_state_keys=keys,
                ),
            )
            assert (result.response.error is None) is success
            if success:
                assert result.response.result == {"executed": True}
            else:
                assert result.response.error is not None and result.response.error["code"] == "resync_required"
    finally:
        box.reset()
        context.unregister()


def _page_guard(
    tmp_path: Path,
    shape: WebStateShape,
    subscription: JSONValue,
    deliveries: list[str],
    session: str,
    document: str,
    epoch: int,
) -> dict[str, JSONValue]:
    node = shutil.which("node")
    assert node is not None, "Node.js is required for SDK behavior tests."
    resources = REPO_ROOT / "nexus_web/runtime/preload_resources"
    sources = [
        (resources / name).read_text(encoding="utf-8") for name in ("webui_receiver.js", "webui_bridge.generated.js")
    ]
    data = {
        "shape": shape,
        "subscription": subscription,
        "deliveries": deliveries,
        "session": session,
        "document": document,
        "epoch": epoch,
    }
    script = tmp_path / "store.js"
    script.write_text(
        "const sources = "
        + json.dumps(sources)
        + ";\nconst data = "
        + json.dumps(data)
        + ";\n"
        + Path(__file__).with_name("_upstream_harness.js").read_text(encoding="utf-8")
        + _PAGE,
        encoding="utf-8",
    )
    completed = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=10)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return cast(dict[str, JSONValue], json.loads(completed.stdout))


_PAGE = r"""
const assert = require('assert'), vm = require('vm');
const tick = () => new Promise(resolve => setImmediate(resolve));
const encode = x => Buffer.from(JSON.stringify(x)).toString('base64');
const sent = [], receivers = [];
const context = vm.createContext({performance,TextDecoder,Uint8Array,setTimeout,clearTimeout,queueMicrotask,console,addEventListener(){},removeEventListener(){},
  btoa:x=>Buffer.from(x,'binary').toString('base64'),atob:x=>Buffer.from(x,'base64').toString('binary'),
  nexusWebUIPostMessage(raw) {if(raw) sent.push(JSON.parse(Buffer.from(raw,'base64').toString())); return true;}});
vm.runInContext('window = globalThis', context);
const registerReceiver = (route,fn) => receivers[route] = raw => fn(raw,()=>{});
const releaseReceiver = vm.runInContext(sources[0],context)({registerReceiver,communicationFailed:reason=>{throw new Error(reason);}});
const cleanup = vm.runInContext(sources[1],context)(connectUpstream(context, {
  registerReceiver,sessionId:data.session,documentId:data.document}));
const api = context.__nexusWebUI;
function take(method) {context.flushUpstream(); const i=sent.findIndex(x=>x.method===method); assert.ok(i>=0,method); return sent.splice(i,1)[0];}
function respond(request,result) {receivers[0](encode({...request,messageType:'response',ok:true,result}));}
(async () => {
  try {
    const ready=api.ready(); respond(take('lifecycle.ready'),{connectionEpoch:data.epoch}); await ready;
    const store=api.state.store('plugin.demo',{}, {shape:data.shape});
    let calls=0, selected=0, meta;
    store.subscribe((snapshot,m)=>{calls++;meta=m;});
    store.select(snapshot=>data.shape==='list'?snapshot.items:snapshot.item,()=>selected++);
    await tick(); let rawCalls=0;
    const rawSubscription=api.state.subscribe('plugin.demo',{},()=>rawCalls++);
    await tick(); respond(take('state.subscribe'),data.subscription); await rawSubscription; await tick();
    receivers[1](data.deliveries[0]); await tick();
    const first=store.getSnapshot(), content=data.shape==='list'?first.items:first.item;
    assert.strictEqual(first.snapshotRevision,1);
    receivers[1](data.deliveries[1]); await tick();
    assert.strictEqual(store.getSnapshot(),first);
    assert.strictEqual(data.shape==='list'?first.items:first.item,content);
    assert.strictEqual(first.snapshotRevision,3,'equivalent projection lost its authoritative revision');
    assert.strictEqual(calls,2); assert.strictEqual(selected,2);
    assert.strictEqual(rawCalls,2);
    const replay=JSON.parse(Buffer.from(data.deliveries[1],'base64').toString());
    for (const [revision,force] of [[2,false],[2,true],[3,false],[3,true]]) {
      replay.payload.snapshot.snapshotRevision=revision;
      replay.payload.forceReconcile=force;
      receivers[1](encode(replay)); await tick();
      assert.strictEqual(first.snapshotRevision,3);
      assert.strictEqual(store.getSnapshot(),first);
      assert.strictEqual(calls,2); assert.strictEqual(selected,2);
      assert.strictEqual(rawCalls,revision===3 && force?3:2);
    }
    const pending=api.action.call('plugin.guarded',{stateKey:'plugin.demo',canonicalKey:meta.canonicalKey,
      subscriptionId:meta.subscriptionId,snapshotRevision:store.getSnapshot().snapshotRevision});
    await tick(); const action=take('action.call');
    console.log(JSON.stringify(action.payload)); respond(action,{executed:true}); await pending;
  } finally {cleanup();releaseReceiver();}
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
