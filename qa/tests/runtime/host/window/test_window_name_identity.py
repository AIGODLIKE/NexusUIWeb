from __future__ import annotations

from pathlib import Path
from typing import Literal

import pytest
from typing_extensions import override

from nexus_web import web
from nexus_web.contracts.session import WebSessionInfo, WebSessionRequest, WebSessionStatus
from nexus_web.contracts.window import WebWindowSpec
from nexus_web.host import WebWindowRegistry, close_web_window, open_web_window_session, plan_web_window_session
from nexus_web.native.abi import NativeTeardownStatus
from nexus_web.native.bridge import NativeBridgeCheckResult
from nexus_web.runtime.session.visible.startup import SessionStartupCoordinator
from nexus_web.runtime.source.resource_resolver import resource_root_path_for_session
from qa.tests.runtime.host._host_fakes import _FakeLoopRuntime
from qa.tests.runtime.session.test_visible_surface_lifecycle import _LifecycleHarness


class _WindowRuntime(_FakeLoopRuntime):
    def __init__(self, harness: _LifecycleHarness, web_root: Path) -> None:
        super().__init__(())
        self.harness = harness
        self.web_root = web_root

    def create_visible_session(self, request: WebSessionRequest) -> WebSessionInfo:
        return self.harness.transactions.create_visible_session(request, web_root=self.web_root)

    @override
    def close_session(self, session_id: str) -> WebSessionInfo:
        return self.harness.transactions.close_session(session_id)


@pytest.mark.parametrize(
    "names",
    [
        ("a:b", "a_b-6783a31e"),
        ("a:b", "a%3Ab"),
        (".main-", "main"),
        ("窗口/一", "窗口%2F一"),
        ("_", "%5F"),
        (".", "%2E"),
        ("中文", "%E4%B8%AD%E6%96%87"),
    ],
)
@pytest.mark.parametrize("close_first", [0, 1])
def test_queued_window_names_keep_independent_roots_through_close_and_reopen(
    tmp_path: Path, names: tuple[str, str], close_first: int
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    harness.store.configure_max_slots(2)
    harness.bridge.shutdown_status = NativeTeardownStatus.PENDING
    harness.transactions.startup = SessionStartupCoordinator(
        session_store=harness.store,
        native_platform_resolver=lambda: harness.startup.layout,
        native_bridge_checker=lambda _root, _layout: NativeBridgeCheckResult(
            available=True, code="", message="", bridge_path=None
        ),
        runtime_package_resolver=harness.startup.check_runtime_package,
        native_symbol_resolver=lambda _root, _layout: None,
    )
    registry = WebWindowRegistry()
    runtime = _WindowRuntime(harness, tmp_path)
    roots = (tmp_path / "first", tmp_path / "second")
    sessions: list[WebSessionInfo] = []
    for name, root in zip(names, roots, strict=True):
        root.mkdir()
        (root / "index.html").write_text(f"<html>{root.name}</html>", encoding="utf-8")
        plan = plan_web_window_session(
            plugin_id="plugin.host",
            client_key="client.host",
            window_key=name,
            spec=WebWindowSpec(
                app=web.local_app("index.html", root=root),
                size=web.window_size((100, 80)),
                browser_state=web.browser_state("window"),
            ),
        )
        opened = open_web_window_session(plan, registry=registry, runtime=runtime, register_loop=False)
        sessions.append(opened.session)
        assert opened.session.status is WebSessionStatus.STARTING_SLOT
    assert harness.registry.launches == []

    harness.bridge.shutdown_status = None
    harness.transactions._lifecycle.advance(valid_gpu_context=True)
    harness.transactions._lifecycle.advance(valid_gpu_context=True)
    launches = {session.window_key: surface for session, surface in harness.registry.launches}
    assert len(launches) == 2
    for name, root in zip(names, roots, strict=True):
        assert launches[name].resource_root_path == str(root.resolve())
    assert sessions[0].browser_state_key != sessions[1].browser_state_key

    closed = close_web_window(
        plugin_id="plugin.host", window_key=names[close_first], registry=registry, runtime=runtime
    )
    assert closed.failed_session_ids == ()
    survivor = 1 - close_first
    assert resource_root_path_for_session(sessions[survivor]) == str(roots[survivor].resolve())
    assert registry.get(plugin_id="plugin.host", window_key=names[survivor]) is not None

    reopened_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key=names[close_first],
        spec=WebWindowSpec(
            app=web.local_app("index.html", root=roots[close_first]),
            size=web.window_size((100, 80)),
            browser_state=web.browser_state("window"),
        ),
    )
    reopened = open_web_window_session(reopened_plan, registry=registry, runtime=runtime, register_loop=False)
    harness.transactions._lifecycle.advance(valid_gpu_context=True)
    assert reopened.session.session_id != sessions[close_first].session_id
    assert reopened.session.browser_state_key == sessions[close_first].browser_state_key
    assert resource_root_path_for_session(reopened.session) == str(roots[close_first].resolve())
    assert resource_root_path_for_session(sessions[survivor]) == str(roots[survivor].resolve())
    for name in names:
        result = close_web_window(plugin_id="plugin.host", window_key=name, registry=registry, runtime=runtime)
        assert result.failed_session_ids == ()
        assert len(result.closed_records) == 1
    harness.transactions._lifecycle.advance(valid_gpu_context=True)
    assert registry.list_records() == ()
    assert harness.transactions._lifecycle.owned_session_ids() == ()


@pytest.mark.parametrize("kind", ["plugin", "client", "window", "named"])
def test_browser_state_name_encoding_preserves_scope_and_distinguishes_literal_names(
    tmp_path: Path, kind: Literal["plugin", "client", "window", "named"]
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")

    def state_key(name: str, *, other_client: bool = False, other_window: bool = False) -> str | None:
        return plan_web_window_session(
            plugin_id=name if kind == "plugin" else "plugin.host",
            client_key=name if kind == "client" else "other-client" if other_client else "client.host",
            window_key=name if kind == "window" else "other-window" if other_window else "main",
            spec=WebWindowSpec(
                app=web.local_app("index.html", root=tmp_path),
                size=web.window_size((100, 80)),
                browser_state=web.browser_state(kind, name=name if kind == "named" else None),
            ),
        ).session_request.browser_state_key

    first = state_key("a:b")
    assert first != state_key("a_b-6783a31e")
    assert first != state_key("a%3Ab")
    assert first == state_key("a:b")
    assert first == state_key("a:b", other_client=True)
    assert first == state_key("a:b", other_window=True)


@pytest.mark.parametrize("name", ["main", "a_b-6783a31e", "abc中文", "中文-一"])
def test_existing_native_valid_plain_names_keep_browser_state_identity(tmp_path: Path, name: str) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key=name,
        spec=WebWindowSpec(
            app=web.local_app("index.html", root=tmp_path),
            size=web.window_size((100, 80)),
            browser_state=web.browser_state("window"),
        ),
    )
    assert plan.session_request.browser_state_key == f"window/plugin.host/{name}"
    assert plan.record.window_id == f"plugin.host:{name}"


def test_reopening_an_ephemeral_window_uses_a_fresh_browser_state(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    spec = WebWindowSpec(
        app=web.local_app("index.html", root=tmp_path),
        size=web.window_size((100, 80)),
        browser_state=web.browser_state("ephemeral"),
    )

    def state_key() -> str:
        plan = plan_web_window_session(plugin_id="plugin.host", client_key="client.host", window_key="a/b", spec=spec)
        key = plan.session_request.browser_state_key
        assert key is not None and key.startswith("ephemeral/plugin.host/a%2Fb/")
        return key

    assert state_key() != state_key()
