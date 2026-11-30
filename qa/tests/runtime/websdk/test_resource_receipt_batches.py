"""Resource IO receipts cross the real JSON/parser and import-lease boundaries."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest

from nexus_web.contracts.json import JSONValue
from nexus_web.host.resource_io import import_ as import_module
from nexus_web.host.resource_io import publish, receipts
from nexus_web.host.resource_io.errors import ResourceReceiptKind
from nexus_web.host.resource_io.import_ import prepare_import_items
from nexus_web.host.resource_io.policy import ImportPolicy
from nexus_web.host.resource_io.receipts import FunctionalReceipt
from nexus_web.runtime.webui.protocol import parse_webui_request
from nexus_web.runtime.webui.protocol_base import decode_base64_json, encode_base64_json
from nexus_web.runtime.webui.resource.import_lease import ImportLeaseRegistry
from nexus_web.runtime.webui.resource.io_protocol import parse_resource_io_request
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger, binding_from_session
from qa.tests._paths import REPO_ROOT
from qa.tests.runtime._resource_fixtures import _resource_session


@pytest.mark.parametrize(
    ("batches", "items", "long_ids", "shared_import", "failure"),
    [
        (9, 16, False, False, ""),
        (80, 16, False, False, ""),
        (12, 1, True, False, ""),
        (20, 16, False, True, ""),
        (9, 16, False, False, "reject"),
        (9, 16, False, False, "throw"),
    ],
)
def test_import_receipts_fit_protocol_and_release_only_read_resources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    batches: int,
    items: int,
    long_ids: bool,
    shared_import: bool,
    failure: str,
) -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required for receipt batching tests."
    session = _resource_session(session_id="session.resource_io")
    binding = binding_from_session(session)
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    lease = ImportLeaseRegistry(ledger=ledger)
    monkeypatch.setattr(publish, "get_web_resource_ledger", lambda: ledger)
    monkeypatch.setattr(import_module, "get_import_lease_registry", lambda: lease)
    monkeypatch.setattr(receipts, "get_import_lease_registry", lambda: lease)
    text = tmp_path / "read.txt"
    text.write_text("receipt", encoding="utf-8")
    binary = tmp_path / "unread.bin"
    binary.write_bytes(b"binary")
    policy = ImportPolicy(accept=None, max_files=16, max_file_bytes=1024, max_batch_bytes=16384)
    events: list[JSONValue] = []
    expected: dict[str, str] = {}
    failed_ids: set[str] = set()
    for index in range(batches + 1):
        import_id = "import_" + str(0 if shared_import else index) + ("汉😀" * 900 if long_ids else "")
        files, rejected = prepare_import_items(
            session=session,
            paths=(binary,) if index == batches else (text,) * items,
            policy=policy,
            import_id=import_id,
        )
        assert not rejected
        event: JSONValue = {
            "importId": import_id,
            "source": "drop",
            "clientPoint": None,
            "files": files,
            "rejected": [],
        }
        # Every delivered batch is independently legal before its reads converge.
        encode_base64_json({"messageType": "event", "event": "nexus.external_files.import", "payload": event})
        events.append(event)
        for position, item in enumerate(files):
            assert isinstance(item, dict)
            item_id = item["itemId"]
            assert isinstance(item_id, str)
            expected[item_id] = "binary" if index == batches else "text"
            if index < batches and position == 0:
                failed_ids.add(item_id)
    fixture = {
        "events": events,
        "failedIds": sorted(failed_ids),
        "failure": failure,
        "sessionId": binding.session_id,
        "documentId": binding.document_id,
        "source": str(REPO_ROOT / "nexus_web/websdk/nexus-resource-io.js"),
    }
    script = tmp_path / "receipts.cjs"
    script.write_text(_NODE_SCRIPT, encoding="utf-8")
    result = subprocess.run(
        [node, str(script)], input=json.dumps(fixture), capture_output=True, text=True, timeout=15, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
    messages = cast(list[JSONValue], json.loads(result.stdout))
    assert messages
    if batches == 80 or long_ids:
        assert len(messages) > 1
    observed: list[str] = []
    for message in messages:
        decoded = decode_base64_json(encode_base64_json(message))
        request = parse_resource_io_request(decoded, parse_webui_request(decoded))
        functional: list[FunctionalReceipt] = []
        for record in request.import_records:
            assert (
                all(item_id in failed_ids for item_id in record.item_ids)
                if not record.ok
                else all(item_id not in failed_ids for item_id in record.item_ids)
            )
            assert record.receipt == ("resource_loaded" if record.ok else "failed")
            assert record.error == (None if record.ok else "read_failed")
            observed.extend(record.item_ids)
            functional.append(
                FunctionalReceipt(
                    import_id=record.import_id,
                    trace_id=record.trace_id,
                    receipt=ResourceReceiptKind(record.receipt),
                    item_ids=record.item_ids,
                    ok=record.ok,
                    message=record.message,
                    error=record.error,
                )
            )
        receipts.apply_receipts(binding=binding, receipts=tuple(functional))
    assert len(observed) == len(set(observed)) == batches * items
    assert set(observed) == {item_id for item_id, kind in expected.items() if kind == "text"}
    for item_id, kind in expected.items():
        assert (lease.describe(item_id=item_id) is not None) == (kind == "binary")


_NODE_SCRIPT = r"""
const assert = require('assert');
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const IO = require(input.source);
const timers = new Map();
let timerId = 0;
global.setTimeout = (callback) => { timers.set(++timerId, callback); return timerId; };
global.clearTimeout = (id) => timers.delete(id);
const tick = () => new Promise(resolve => setImmediate(resolve));
const messages = [];
let releaseReads;
const reads = new Promise(resolve => { releaseReads = resolve; });
let handler;
let attempts = 0;
let active = 0;
let firstAttempt;
const failedResources = new Set(input.events.flatMap(event => event.files)
  .filter(item => input.failedIds.includes(item.itemId)).map(item => item.resourceRef.resourceId));
const webui = {
  __nexusSessionId: input.sessionId,
  __nexusDocumentId: input.documentId,
  externalFiles: { onImport(callback) { handler = callback; return Promise.resolve({ release() {} }); } },
  resource: {
    arrayBuffer(ref) {
      return reads.then(() => {
        if (failedResources.has(ref.resourceId)) { throw Object.assign(new Error('read failed'), {code:'read_failed'}); }
        return new TextEncoder().encode('receipt').buffer;
      });
    },
    reportImport(records) {
      assert.strictEqual(active, 0, 'receipt batches must be serialized');
      attempts++;
      if (input.failure && attempts === 1) {
        firstAttempt = JSON.stringify(records);
        const error = Object.assign(new Error('transport failure'), {code:'transport_failed'});
        if (input.failure === 'throw') { throw error; }
        return Promise.reject(error);
      }
      if (firstAttempt) {
        assert.strictEqual(JSON.stringify(records), firstAttempt, 'failed prefix must survive until the next flush');
        firstAttempt = null;
      }
      active++;
      return tick().then(() => {
        messages.push({protocolVersion:1, messageType:'request', requestId:'req_'+'x'.repeat(60),
          sessionId:input.sessionId, documentId:input.documentId,
          channel:'resource', method:'resource.reportImport', records});
        active--;
      });
    }
  }
};
async function main() {
  const io = IO.createResourceIO(webui);
  let delivered = 0;
  io.onImport(() => delivered++);
  await tick();
  input.events.forEach(event => handler(event, {name:'nexus.external_files.import', subscriptionId:'imports', dropped:false}));
  await tick();
  assert.strictEqual(delivered, 1, 'only unread binary metadata is delivered before reads complete');
  releaseReads();
  for (let i=0; i<50 && delivered<input.events.length; i++) { await tick(); }
  assert.strictEqual(delivered, input.events.length);
  assert.strictEqual(attempts, 0, 'reads must coalesce before the debounce flush');
  for (const [id, callback] of timers) { timers.delete(id); callback(); }
  for (let i=0; i<100; i++) { await tick(); }
  if (input.failure) {
    assert.strictEqual(attempts, 1, 'failure must not start a retry loop');
    assert.strictEqual(messages.length, 0);
    io.dispose();
    for (let i=0; i<100; i++) { await tick(); }
    assert.strictEqual(firstAttempt, null);
  } else { io.dispose(); }
  assert.strictEqual(active, 0);
  process.stdout.write(JSON.stringify(messages));
}
main().catch(error => { console.error(error); process.exitCode = 1; });
"""
