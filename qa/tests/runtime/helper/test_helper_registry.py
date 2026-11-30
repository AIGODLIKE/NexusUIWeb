from __future__ import annotations

from dataclasses import replace
from typing import cast

from nexus_web.cef.args import HelperSurfaceLaunch
from nexus_web.contracts.availability import (
    WebHelperProcessInfo,
    WebHelperStatus,
    WebRuntimePackageInfo,
)
from nexus_web.identity.paths import WebDataScope
from nexus_web.runtime.helper.lifecycle import HelperLifecycle
from nexus_web.runtime.helper.lifecycle_policy import HelperLifecyclePolicy
from nexus_web.runtime.helper.registry import HelperRegistry
from qa.tests.runtime.helper._helper_component_fixtures import (
    _helper_info,
    _PendingSurfaceLifecycle,
    _runtime_package,
    _session_info,
    _surface,
)


def test_helper_registry_secondary_lifecycle_inherits_primary_policy() -> None:
    policy = HelperLifecyclePolicy(ready_timeout_seconds=0.25)
    primary = HelperLifecycle(runtime_id="runtime.main", policy=policy)
    registry = HelperRegistry.create(runtime_id="runtime.main", primary_lifecycle=primary)

    secondary = registry.lifecycle_factory()

    assert secondary.policy is policy


def test_helper_registry_reaps_each_pending_surface_from_async_close_fact() -> None:
    lifecycle = _PendingSurfaceLifecycle()
    registry = HelperRegistry.create(
        runtime_id="runtime.main",
        primary_lifecycle=cast(HelperLifecycle, lifecycle),
    )
    sessions = (
        replace(
            _session_info(surface_id="surface.one", browser_state_key="runtime/default"),
            session_id="session.one",
        ),
        replace(
            _session_info(surface_id="surface.two", browser_state_key="runtime/default"),
            session_id="session.two",
        ),
        replace(
            _session_info(surface_id="surface.sibling", browser_state_key="runtime/default"),
            session_id="session.sibling",
        ),
    )
    for session in sessions:
        registry.ensure_for_session(session, _runtime_package(), surface=_surface(session.surface_id))

    registry.close_session("session.one", surface_id="surface.one")
    registry.close_session("session.two", surface_id="surface.two")
    lifecycle.completed.update(("surface.one", "surface.two"))

    assert registry.poll_session_close("session.one") == "complete"
    assert registry.poll_session_close("session.two") == "complete"
    assert lifecycle.pending == set()
    assert lifecycle.stop_calls == 0
    assert registry.helper_for_session("session.sibling") is not None


def test_helper_registry_reports_exhausted_async_close_without_stopping_siblings() -> None:
    lifecycle = _PendingSurfaceLifecycle()
    registry = HelperRegistry.create(
        runtime_id="runtime.main",
        primary_lifecycle=cast(HelperLifecycle, lifecycle),
    )
    closing = replace(
        _session_info(surface_id="surface.closing", browser_state_key="runtime/default"),
        session_id="session.closing",
    )
    sibling = replace(
        _session_info(surface_id="surface.sibling", browser_state_key="runtime/default"),
        session_id="session.sibling",
    )
    for session in (closing, sibling):
        registry.ensure_for_session(session, _runtime_package(), surface=_surface(session.surface_id))
    registry.close_session(closing.session_id, surface_id=closing.surface_id)
    lifecycle.exhausted.add(closing.surface_id)

    assert registry.poll_session_close(closing.session_id) == "terminal"
    assert lifecycle.stop_calls == 0
    assert registry.helper_for_session(sibling.session_id) is not None


def test_helper_registry_stops_idle_lease_only_after_async_close_completes() -> None:
    lifecycle = _PendingSurfaceLifecycle()
    registry = HelperRegistry.create(
        runtime_id="runtime.main",
        primary_lifecycle=cast(HelperLifecycle, lifecycle),
    )
    session = _session_info(surface_id="surface.only", browser_state_key="runtime/default")
    registry.ensure_for_session(session, _runtime_package(), surface=_surface(session.surface_id))

    closed = registry.close_session(session.session_id, surface_id=session.surface_id)

    assert closed.close_status == "pending"
    assert lifecycle.stop_calls == 0
    assert registry.begin_stop_idle_helpers() == 0
    lifecycle.completed.add(session.surface_id)
    assert registry.poll_session_close(session.session_id) == "complete"
    assert registry.begin_stop_idle_helpers() == 1
    assert lifecycle.stop_calls == 1
    assert registry.leases == {}
    assert registry.poll_stopping_helpers() == 0


def test_helper_registry_adds_surface_after_process_start() -> None:
    class _Lifecycle:
        def __init__(self) -> None:
            self.calls: list[str] = []
            self.surfaces: set[str] = set()
            self.policy = HelperLifecyclePolicy()

        def describe(self) -> WebHelperProcessInfo:
            return _helper_info()

        def ensure_running(
            self,
            package: WebRuntimePackageInfo,
            *,
            data_scope: WebDataScope | None = None,
        ) -> WebHelperProcessInfo:
            del package, data_scope
            self.calls.append("ensure_running")
            return _helper_info()

        def add_surface(self, *, surface: HelperSurfaceLaunch, browser_state_key: str) -> WebHelperProcessInfo:
            self.calls.append(f"add_surface:{browser_state_key}")
            self.surfaces.add(surface.surface_id)
            return _helper_info(message="surface added")

        def has_surface(self, surface_id: str) -> bool:
            return surface_id in self.surfaces

    lifecycle = _Lifecycle()
    registry = HelperRegistry.create(
        runtime_id="runtime.main",
        primary_lifecycle=cast(HelperLifecycle, lifecycle),
    )
    session = _session_info(surface_id="surface.main", browser_state_key="browser/custom")

    helper = registry.ensure_for_session(
        session,
        _runtime_package(),
        surface=_surface("surface.main"),
    )

    assert helper.status == WebHelperStatus.RUNNING
    assert helper.message == "surface added"
    assert lifecycle.calls == ["ensure_running", "add_surface:browser/custom"]
    bound = registry.helper_for_session(session.session_id)
    assert bound is not None
    assert id(bound) == id(lifecycle)
