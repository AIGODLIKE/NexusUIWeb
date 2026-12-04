from __future__ import annotations

import json
from dataclasses import replace
from uuid import uuid4

import pytest

from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
from nexus_web.contracts.session import WebSessionStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.runtime.session.webui import page_translation
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from qa.tests.runtime.webui._protocol_fakes import WebSessionStore, _webui_session_request


def test_expired_translation_batch_cannot_be_collected_or_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    request = _webui_session_request(
        plugin_id="translate",
        client_key="owner",
        source=WebSourceInfo(WebSourceKind.REMOTE_URL, "https://example.com", source_role="remote_page"),
    )
    session = replace(WebSessionStore().create_waiting_session(request), status=WebSessionStatus.RUNNING, loading=False)
    translations = page_translation.PageTranslations()
    token = str(uuid4())
    now = 1.0
    monkeypatch.setattr(page_translation.time, "monotonic", lambda: now)
    sent: list[str] = []

    def send(surface: str, payload: str) -> WebHelperProcessInfo:
        assert surface == session.surface_id
        sent.append(payload)
        return WebHelperProcessInfo(WebHelperStatus.RUNNING, None, None, None, None, None, None, 0, "")

    def receive(**fields: object) -> None:
        event = WebUIHelperEvent(1, "page_translation", json.dumps({"document": token, **fields}), helper_epoch=2)
        translations.receive(session, event)

    receive(status="ready", request="")
    task = translations.operate(session, 2, {"op": "begin"}, send)["task"]
    now += 8
    rows = [{"id": 1, "text": "delayed"}]
    receive(status="batch", request=json.loads(sent[0])["request"], rows=rows)
    assert translations.operate(session, 2, {"op": "poll", "task": task}, send)["status"] == "failed"
    assert translations.operate(session, 2, {"op": "apply", "task": task, "rows": rows}, send)["status"] == "invalid"
    assert len(sent) == 1
