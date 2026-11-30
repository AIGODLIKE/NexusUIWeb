from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from nexus_web import availability
from nexus_web.client_context import (
    bind_client_context,
    client_scope_key,
    create_client_context,
    current_client_context,
    is_web_client_context,
    require_web_client_context,
)
from nexus_web.contracts.errors import set_exception_reporter
from nexus_web.contracts.json import JSONValue
from nexus_web.host.lifecycle import actions as runtime_actions
from nexus_web.runtime.gateway import helper as gateway_helper
from nexus_web.runtime.gateway import manager_access as gateway_manager_access
from nexus_web.runtime.gateway import sessions as gateway_sessions
from nexus_web.runtime.webui.action.registry import (
    WebUIActionContext,
    WebUIActionDispatchContext,
    dispatch_webui_action,
)
from nexus_web.runtime.webui.bridge import create_webui_bridge
from nexus_web.runtime.webui.budget import RATE_LIMIT_PER_WINDOW
from nexus_web.runtime.webui.protocol import WebUIActionRequest
from nexus_web.sharing import list_plugin_presence_records
from qa.tests._paths import REPO_ROOT


class _ForeignTenant:
    plugin_id = "plugin.foreign"


class _ForeignClientContext:
    client_key = "client.foreign"
    tenant = _ForeignTenant()

    def require_active(self, *, operation: str) -> object:
        del operation
        return self

    def register_cleanup(self, cleanup_key: str, cleanup: object) -> None:
        del cleanup_key, cleanup

    def discard_cleanup(self, cleanup_key: str) -> None:
        del cleanup_key


def _action_context(
    plugin_id: str,
    client_key: str,
    session_id: str,
    document_id: str,
    *,
    surface_id: str | None = None,
) -> WebUIActionDispatchContext:
    return WebUIActionDispatchContext(
        plugin_id=plugin_id,
        client_key=client_key,
        session_id=session_id,
        document_id=document_id,
        surface_id=surface_id,
        window_key="main",
        origin="local",
    )


def _runtime_manager_module_name() -> str:
    package = availability.__package__
    assert package is not None
    return f"{package}.runtime.manager"


def test_web_client_context_runs_local_cleanup_without_claiming_process_lease() -> None:
    calls: list[str] = []
    context = create_client_context(plugin_id="plugin.client_context", client_key="client.context")

    assert context.scope_key == client_scope_key("plugin.client_context", "client.context")
    context.register_cleanup("demo", lambda: calls.append("cleanup"))

    assert not any(record.client_key == "client.context" for record in list_plugin_presence_records())
    with bind_client_context(context):
        assert current_client_context() is context

    assert current_client_context() is None
    context.unregister()
    context.unregister()

    assert calls == ["cleanup"]
    assert not any(record.client_key == "client.context" for record in list_plugin_presence_records())
    with pytest.raises(RuntimeError, match="inactive"):
        context.require_active(operation="dispatch")


def test_web_client_context_type_guard_requires_scope_key() -> None:
    class _MissingScopeContext:
        __nexus_web_client_context__ = True
        client_key = "client.missing_scope"
        tenant = _ForeignTenant()

        def require_active(self, *, operation: str) -> object:
            del operation
            return self

        def register_cleanup(self, cleanup_key: str, cleanup: object) -> None:
            del cleanup_key, cleanup

        def discard_cleanup(self, cleanup_key: str) -> None:
            del cleanup_key

    class _MismatchedScopeContext:
        __nexus_web_client_context__ = True
        client_key = "client.mismatched_scope"
        scope_key = client_scope_key("plugin.other", "client.mismatched_scope")
        tenant = _ForeignTenant()

        def require_active(self, *, operation: str) -> object:
            del operation
            return self

        def register_cleanup(self, cleanup_key: str, cleanup: object) -> None:
            del cleanup_key, cleanup

        def discard_cleanup(self, cleanup_key: str) -> None:
            del cleanup_key

    class _UnnormalizedScopeContext:
        __nexus_web_client_context__ = True
        client_key = " client.unnormalized "
        scope_key = client_scope_key("plugin.foreign", " client.unnormalized ")
        tenant = _ForeignTenant()

        def require_active(self, *, operation: str) -> object:
            del operation
            return self

        def register_cleanup(self, cleanup_key: str, cleanup: object) -> None:
            del cleanup_key, cleanup

        def discard_cleanup(self, cleanup_key: str) -> None:
            del cleanup_key

    assert not is_web_client_context(_MissingScopeContext())
    assert not is_web_client_context(_MismatchedScopeContext())
    assert not is_web_client_context(_UnnormalizedScopeContext())


def test_web_client_context_retains_failed_cleanup_and_continues() -> None:
    calls: list[str] = []
    context = create_client_context(plugin_id="plugin.cleanup_failure", client_key="client.cleanup_failure")

    def failing_cleanup() -> None:
        calls.append("failing")
        raise RuntimeError("cleanup failed")

    context.register_cleanup("failing", failing_cleanup)
    context.register_cleanup("next", lambda: calls.append("next"))

    with pytest.raises(RuntimeError, match="cleanup failed"):
        context.unregister()

    assert calls == ["failing", "next"]
    assert context.active is True
    context.discard_cleanup("failing")
    context.unregister()
    assert context.active is False


def test_web_client_cleanup_scopes_same_client_key_by_plugin() -> None:
    calls: list[str] = []
    context_a = create_client_context(plugin_id="plugin.cleanup_scope_a", client_key="client.shared")
    context_b = create_client_context(plugin_id="plugin.cleanup_scope_b", client_key="client.shared")
    try:
        context_a.register_cleanup("demo", lambda: calls.append("a"))
        context_b.register_cleanup("demo", lambda: calls.append("b"))

        context_a.unregister()
        assert calls == ["a"]

        context_b.unregister()
        assert calls == ["a", "b"]
    finally:
        context_b.unregister()
        context_a.unregister()


def test_webui_bridge_rejects_foreign_client_context() -> None:
    with pytest.raises(RuntimeError, match="requires a Web client context"):
        require_web_client_context(_ForeignClientContext())
    with pytest.raises(RuntimeError, match="requires a Web client context"):
        create_webui_bridge(_ForeignClientContext())


def test_webui_action_bridge_uses_web_client_context_binding() -> None:
    context = create_client_context(plugin_id="plugin.webui_context", client_key="client.webui_context")
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del payload
            bound = current_client_context()
            if bound is None:
                raise AssertionError("missing bound Web client context")
            return {
                "client_key": bound.client_key,
                "plugin_id": bound.plugin_id,
                "origin": action_context.origin,
                "user_initiated": action_context.user_initiated,
                "window_key": action_context.window_key,
                "has_internal_ids": any(
                    hasattr(action_context, name) for name in ("session_id", "document_id", "surface_id")
                ),
            }

        bridge.action("demo.echo", handler)
        response = dispatch_webui_action(
            context=_action_context(
                "plugin.webui_context",
                "client.webui_context",
                "session-1",
                "document-1",
                surface_id="surface-1",
            ),
            request=WebUIActionRequest(
                request_id="request-1",
                session_id="session-1",
                document_id="document-1",
                name="demo.echo",
                payload={"ok": True},
            ),
        ).response

        assert response.error is None
        assert response.result == {
            "client_key": "client.webui_context",
            "plugin_id": "plugin.webui_context",
            "origin": "local",
            "user_initiated": True,
            "window_key": "main",
            "has_internal_ids": False,
        }
    finally:
        context.unregister()


def test_webui_action_bridge_converts_custom_handler_exception_to_error_response() -> None:
    class PluginActionError(Exception):
        pass

    reports: list[tuple[str, BaseException, str]] = []

    def reporter(
        category: str,
        exc: BaseException,
        message: str,
        *,
        severity: str,
        capture_stack: bool | None,
        throttle_key: str | None,
        widget: object | None,
    ) -> None:
        del severity, capture_stack, throttle_key, widget
        reports.append((category, exc, message))

    context = create_client_context(plugin_id="plugin.webui_custom_error", client_key="client.webui_custom_error")
    set_exception_reporter(reporter)
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del payload, action_context
            raise PluginActionError("custom handler failed")

        bridge.action("demo.custom_error", handler)
        response = dispatch_webui_action(
            context=_action_context(
                "plugin.webui_custom_error",
                "client.webui_custom_error",
                "session-custom-error",
                "document-custom-error",
            ),
            request=WebUIActionRequest(
                request_id="request-custom-error",
                session_id="session-custom-error",
                document_id="document-custom-error",
                name="demo.custom_error",
                payload={"ok": True},
            ),
        ).response

        assert response.error is not None
        assert response.error["code"] == "handler_failed"
        assert isinstance(response.error.get("debugId"), str)
        assert response.result is None
        assert len(reports) == 1
        assert reports[0][0] == "WebUIBridge"
        assert isinstance(reports[0][1], PluginActionError)
    finally:
        set_exception_reporter(None)
        context.unregister()


def test_webui_action_bridge_does_not_swallow_base_exception_control_flow() -> None:
    class PluginControlFlow(BaseException):
        pass

    reports: list[BaseException] = []

    def reporter(
        category: str,
        exc: BaseException,
        message: str,
        *,
        severity: str,
        capture_stack: bool | None,
        throttle_key: str | None,
        widget: object | None,
    ) -> None:
        del category, message, severity, capture_stack, throttle_key, widget
        reports.append(exc)

    context = create_client_context(plugin_id="plugin.webui_base_error", client_key="client.webui_base_error")
    set_exception_reporter(reporter)
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del payload, action_context
            raise PluginControlFlow("stop dispatch")

        bridge.action("demo.base_error", handler)
        with pytest.raises(PluginControlFlow, match="stop dispatch"):
            dispatch_webui_action(
                context=_action_context(
                    "plugin.webui_base_error",
                    "client.webui_base_error",
                    "session-base-error",
                    "document-base-error",
                ),
                request=WebUIActionRequest(
                    request_id="request-base-error",
                    session_id="session-base-error",
                    document_id="document-base-error",
                    name="demo.base_error",
                    payload={"ok": True},
                ),
            )

        assert reports == []
    finally:
        set_exception_reporter(None)
        context.unregister()


def test_webui_action_bridge_scopes_same_client_key_by_plugin() -> None:
    context_a = create_client_context(plugin_id="plugin.webui_scope_a", client_key="client.shared")
    context_b = create_client_context(plugin_id="plugin.webui_scope_b", client_key="client.shared")
    calls: list[tuple[str, str]] = []
    try:
        bridge_a = create_webui_bridge(context_a)
        bridge_b = create_webui_bridge(context_b)
        assert bridge_a is not bridge_b

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del payload
            bound = current_client_context()
            if bound is None:
                raise AssertionError("missing bound Web client context")
            calls.append((bound.plugin_id, action_context.window_key or ""))
            return {"owner": bound.plugin_id}

        bridge_a.action("demo.owner", handler)
        foreign = dispatch_webui_action(
            context=_action_context(
                "plugin.webui_scope_b",
                "client.shared",
                "session-foreign",
                "document-foreign",
            ),
            request=WebUIActionRequest(
                request_id="request-foreign",
                session_id="session-foreign",
                document_id="document-foreign",
                name="demo.owner",
                payload={"ok": True},
            ),
        ).response

        assert foreign.error is not None
        assert foreign.error["code"] == "action_not_found"
        assert calls == []

        context_b.unregister()
        owner = dispatch_webui_action(
            context=_action_context(
                "plugin.webui_scope_a",
                "client.shared",
                "session-owner",
                "document-owner",
            ),
            request=WebUIActionRequest(
                request_id="request-owner",
                session_id="session-owner",
                document_id="document-owner",
                name="demo.owner",
                payload={"ok": True},
            ),
        ).response

        assert owner.error is None
        assert owner.result == {"owner": "plugin.webui_scope_a"}
        assert calls == [("plugin.webui_scope_a", "main")]
    finally:
        context_b.unregister()
        context_a.unregister()


def test_webui_request_budget_scopes_same_client_key_by_plugin(monkeypatch: pytest.MonkeyPatch) -> None:
    # This test proves tenant isolation, not window expiry. Keep the rate window
    # fixed so an OS scheduling pause cannot legitimately reset it mid-assertion.
    monkeypatch.setattr("nexus_web.runtime.webui.budget.time.monotonic", lambda: 1000.0)
    context_a = create_client_context(plugin_id="plugin.webui_budget_a", client_key="client.shared")
    context_b = create_client_context(plugin_id="plugin.webui_budget_b", client_key="client.shared")
    try:
        bridge_a = create_webui_bridge(context_a)
        bridge_b = create_webui_bridge(context_b)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del payload
            bound = current_client_context()
            if bound is None:
                raise AssertionError("missing bound Web client context")
            return {"plugin_id": bound.plugin_id, "window_key": action_context.window_key}

        bridge_a.action("demo.budget", handler)
        bridge_b.action("demo.budget", handler)
        for index in range(RATE_LIMIT_PER_WINDOW):
            response = dispatch_webui_action(
                context=_action_context(
                    "plugin.webui_budget_a",
                    "client.shared",
                    "session-budget",
                    "document-budget",
                ),
                request=WebUIActionRequest(
                    request_id=f"request-budget-a-{index}",
                    session_id="session-budget",
                    document_id="document-budget",
                    name="demo.budget",
                    payload={"ok": True},
                ),
            ).response
            assert response.error is None

        limited = dispatch_webui_action(
            context=_action_context(
                "plugin.webui_budget_a",
                "client.shared",
                "session-budget",
                "document-budget",
            ),
            request=WebUIActionRequest(
                request_id="request-budget-a-limited",
                session_id="session-budget",
                document_id="document-budget",
                name="demo.budget",
                payload={"ok": True},
            ),
        ).response
        other_plugin = dispatch_webui_action(
            context=_action_context(
                "plugin.webui_budget_b",
                "client.shared",
                "session-budget",
                "document-budget",
            ),
            request=WebUIActionRequest(
                request_id="request-budget-b",
                session_id="session-budget",
                document_id="document-budget",
                name="demo.budget",
                payload={"ok": True},
            ),
        ).response

        assert limited.error is not None
        assert limited.error["code"] == "rate_limited"
        assert other_plugin.error is None
        assert other_plugin.result == {"plugin_id": "plugin.webui_budget_b", "window_key": "main"}

        context_b.unregister()
        still_limited = dispatch_webui_action(
            context=_action_context(
                "plugin.webui_budget_a",
                "client.shared",
                "session-budget",
                "document-budget",
            ),
            request=WebUIActionRequest(
                request_id="request-budget-a-still-limited",
                session_id="session-budget",
                document_id="document-budget",
                name="demo.budget",
                payload={"ok": True},
            ),
        ).response
        assert still_limited.error is not None
        assert still_limited.error["code"] == "rate_limited"
    finally:
        context_b.unregister()
        context_a.unregister()


def test_webui_action_bridge_cleanup_follows_web_client_lifecycle() -> None:
    context = create_client_context(plugin_id="plugin.webui_lifecycle", client_key="client.webui_lifecycle")
    bridge = create_webui_bridge(context)

    def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
        del payload, action_context
        return {"ok": True}

    bridge.action("demo.lifecycle", handler)
    context.unregister()

    response = dispatch_webui_action(
        context=_action_context(
            "plugin.webui_lifecycle",
            "client.webui_lifecycle",
            "session-lifecycle",
            "document-lifecycle",
        ),
        request=WebUIActionRequest(
            request_id="request-lifecycle",
            session_id="session-lifecycle",
            document_id="document-lifecycle",
            name="demo.lifecycle",
            payload={"ok": True},
        ),
    ).response

    assert response.error is not None
    assert response.error["code"] == "action_not_found"


def test_availability_probe_without_provider_uses_only_lightweight_facts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus_web.sharing import process_control_table

    manager_module_name = _runtime_manager_module_name()
    sys.modules.pop(manager_module_name, None)
    process_control_table().clear()
    monkeypatch.setattr(
        availability,
        "_runtime_manager_if_loaded",
        lambda: pytest.fail("a control-plane-free probe must not inspect owner runtime state"),
    )

    result = availability.probe_web_runtime_availability()

    assert manager_module_name not in sys.modules
    assert result.runtime is not None
    assert result.runtime.helper_pool_status == "not_created"
    assert result.helper is not None
    assert result.sessions is not None


def test_local_provider_availability_uses_existing_runtime_without_lightweight_shadow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = availability.WebRuntimeAvailability(
        available=True,
        status=availability.WebRuntimeAvailabilityStatus.AVAILABLE,
        reason="runtime availability",
    )
    calls: list[str] = []
    lightweight_module_name = "nexus_web.runtime.availability.checks.lightweight"
    sys.modules.pop(lightweight_module_name, None)

    class Runtime:
        def probe_availability(self, *, web_root: Path | None = None) -> object:
            assert web_root is not None
            calls.append("runtime")
            return expected

    class Manager:
        def get_existing_web_runtime(self) -> object:
            return Runtime()

    monkeypatch.setattr(availability, "_runtime_manager_if_loaded", lambda: Manager())

    assert availability._probe_local_web_runtime_availability() is expected
    assert calls == ["runtime"]
    assert lightweight_module_name not in sys.modules


def test_local_provider_availability_converts_existing_runtime_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lightweight_module_name = "nexus_web.runtime.availability.checks.lightweight"
    sys.modules.pop(lightweight_module_name, None)

    class Manager:
        def get_existing_web_runtime(self) -> object:
            raise RuntimeError("shared runtime slot is invalid")

    monkeypatch.setattr(availability, "_runtime_manager_if_loaded", lambda: Manager())

    result = availability._probe_local_web_runtime_availability()

    assert not result.available
    assert result.status == availability.WebRuntimeAvailabilityStatus.WEB_RUNTIME_UNAVAILABLE
    assert result.blockers
    assert result.blockers[0].message == "shared runtime slot is invalid"
    assert lightweight_module_name not in sys.modules


def test_gateway_helper_status_does_not_import_runtime_manager() -> None:
    manager_module_name = _runtime_manager_module_name()
    sys.modules.pop(manager_module_name, None)

    result = gateway_helper.get_helper_status()

    assert manager_module_name not in sys.modules
    assert result.status == availability.WebHelperStatus.STOPPED


def test_gateway_stop_helper_does_not_import_runtime_manager() -> None:
    manager_module_name = _runtime_manager_module_name()
    sys.modules.pop(manager_module_name, None)

    result = gateway_helper.stop_helper()

    assert manager_module_name not in sys.modules
    assert result.status == availability.WebHelperStatus.STOPPED


def test_gateway_teardown_does_not_import_runtime_manager() -> None:
    manager_module_name = _runtime_manager_module_name()
    sys.modules.pop(manager_module_name, None)

    result = gateway_helper.teardown()

    assert manager_module_name not in sys.modules
    assert result.status == availability.WebHelperStatus.STOPPED


def test_gateway_manager_if_loaded_uses_current_package_name(monkeypatch: pytest.MonkeyPatch) -> None:
    manager_module_name = "addon_copy.nexus_web.runtime.manager"
    manager_module = ModuleType(manager_module_name)
    monkeypatch.setattr(gateway_manager_access, "__package__", "addon_copy.nexus_web.runtime.gateway")
    monkeypatch.setitem(sys.modules, manager_module_name, manager_module)

    assert gateway_manager_access.manager_if_loaded() is manager_module


def test_gateway_helper_no_create_when_manager_loaded_without_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def existing_runtime_if_loaded() -> object | None:
        calls.append("existing")
        return None

    monkeypatch.setattr(gateway_helper, "existing_runtime_if_loaded", existing_runtime_if_loaded)

    assert gateway_helper.get_helper_status().status == availability.WebHelperStatus.STOPPED
    assert gateway_helper.stop_helper().status == availability.WebHelperStatus.STOPPED
    assert gateway_helper.teardown().status == availability.WebHelperStatus.STOPPED
    assert gateway_helper.prepare_for_file_switch().status == availability.WebHelperStatus.STOPPED
    assert calls == ["existing", "existing", "existing", "existing"]


def test_gateway_session_diagnostics_no_create_when_manager_loaded_without_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def existing_runtime_if_loaded() -> object | None:
        calls.append("existing")
        return None

    monkeypatch.setattr(gateway_sessions, "existing_runtime_if_loaded", existing_runtime_if_loaded)

    assert gateway_sessions.list_sessions() == ()
    assert gateway_sessions.get_session("missing") is None
    summary = gateway_sessions.get_session_summary()
    assert summary.sessions == ()
    assert summary.active_count == 0
    draw = gateway_sessions.get_draw_diagnostics()
    assert draw.sessions == ()
    assert draw.latest_session_id is None
    assert calls == ["existing", "existing", "existing", "existing"]


def test_gateway_session_diagnostics_handle_invalid_shared_runtime_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def existing_runtime_if_loaded() -> object | None:
        raise RuntimeError("shared runtime slot is invalid")

    monkeypatch.setattr(gateway_sessions, "existing_runtime_if_loaded", existing_runtime_if_loaded)

    assert gateway_sessions.list_sessions() == ()
    assert gateway_sessions.get_session("missing") is None
    summary = gateway_sessions.get_session_summary()
    assert summary.sessions == ()
    assert summary.active_count == 0
    assert summary.occupied_slots == 0
    assert gateway_sessions.get_draw_diagnostics().sessions == ()


def test_gateway_session_summary_does_not_import_runtime_manager() -> None:
    manager_module_name = _runtime_manager_module_name()
    sys.modules.pop(manager_module_name, None)

    result = gateway_sessions.get_session_summary()

    assert manager_module_name not in sys.modules
    assert result.sessions == ()
    assert result.active_count == 0
    assert result.occupied_slots == 0


def test_gateway_list_sessions_does_not_import_runtime_manager() -> None:
    manager_module_name = _runtime_manager_module_name()
    sys.modules.pop(manager_module_name, None)

    result = gateway_sessions.list_sessions()

    assert manager_module_name not in sys.modules
    assert result == ()


def test_gateway_get_session_does_not_import_runtime_manager() -> None:
    manager_module_name = _runtime_manager_module_name()
    sys.modules.pop(manager_module_name, None)

    result = gateway_sessions.get_session("missing")

    assert manager_module_name not in sys.modules
    assert result is None


def test_host_manual_stop_does_not_import_runtime_manager() -> None:
    manager_module_name = _runtime_manager_module_name()
    sys.modules.pop(manager_module_name, None)

    result = runtime_actions.stop_web_runtime_helper_manually()

    assert manager_module_name not in sys.modules
    assert result.intent == runtime_actions.WebHostLifecycleIntent.MANUAL_STOP_HELPER
    assert result.teardown_requested


def test_host_start_runtime_helper_uses_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    helper_info = availability.WebHelperProcessInfo(
        status=availability.WebHelperStatus.RUNNING,
        pid=123,
        executable=None,
        working_dir=None,
        data_root=None,
        started_at_monotonic=1.0,
        last_exit_code=None,
        restart_count=0,
        message="running",
    )

    def start_helper() -> availability.WebHelperProcessInfo:
        calls.append("start_helper")
        return helper_info

    monkeypatch.setattr(gateway_helper, "start_helper", start_helper)

    assert runtime_actions.start_web_runtime_helper() is helper_info
    assert calls == ["start_helper"]


def test_host_start_runtime_helper_wakes_downloader_when_start_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    helper_info = availability.WebHelperProcessInfo(
        status=availability.WebHelperStatus.START_FAILED,
        pid=None,
        executable=None,
        working_dir=None,
        data_root=None,
        started_at_monotonic=None,
        last_exit_code=None,
        restart_count=0,
        message="runtime package required",
    )
    notifications: list[str] = []

    monkeypatch.setattr(gateway_helper, "start_helper", lambda: helper_info)
    monkeypatch.setattr(
        "nexus_web.host.lifecycle.activation.notify_web_host_downloader_runtime_package_required",
        lambda: notifications.append("required"),
    )

    assert runtime_actions.start_web_runtime_helper() is helper_info
    assert notifications == ["required"]


def test_formal_availability_import_does_not_import_nexus_bridge() -> None:
    code = (
        "import importlib, sys\n"
        "importlib.import_module('nexus_web.availability')\n"
        "importlib.import_module('nexus_web.runtime.source.resource_resolver')\n"
        "raise SystemExit(1 if 'nexus_web._nexus_bridge' in sys.modules else 0)\n"
    )

    result = subprocess.run(
        (sys.executable, "-c", code),
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_provider_import_does_not_import_host_boundary() -> None:
    code = (
        "import importlib, sys\n"
        "importlib.import_module('nexus_web.provider')\n"
        "raise SystemExit(1 if 'nexus_web.host' in sys.modules else 0)\n"
    )

    result = subprocess.run(
        (sys.executable, "-c", code),
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_availability_does_not_expose_legacy_external_surface_draw() -> None:
    assert not hasattr(availability, "draw_external_surfaces")


def test_gateway_draw_diagnostics_does_not_import_runtime_manager() -> None:
    manager_module_name = _runtime_manager_module_name()
    sys.modules.pop(manager_module_name, None)

    result = gateway_sessions.get_draw_diagnostics()

    assert manager_module_name not in sys.modules
    assert result.sessions == ()
    assert result.latest_session_id is None
