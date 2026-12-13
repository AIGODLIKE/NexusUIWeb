from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from typing_extensions import override

from nexus_web import web
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus
from nexus_web.contracts.window import WebWindowSpec
from nexus_web.host.window import auto_reload, auto_reload_scan
from nexus_web.host.window.auto_reload import (
    AUTO_RELOAD_SCAN_CONTINUE_SECONDS,
    AUTO_RELOAD_SCAN_INTERVAL_SECONDS,
    AUTO_RELOAD_SCAN_SLICE_SECONDS,
    WebHostAutoReloadState,
    prepare_web_host_auto_reload,
    sync_web_host_auto_reload,
)
from nexus_web.host.window.registry import WebWindowRecord, WebWindowRegistry
from nexus_web.host.window.session_plan import plan_web_window_session
from nexus_web.runtime.source.resource_resolver import local_origin
from qa.tests.runtime.host._host_fakes import _session_from_request


class _AutoReloadRuntime:
    def __init__(self, sessions: tuple[WebSessionInfo, ...]) -> None:
        self.sessions = {session.session_id: session for session in sessions}
        self.reload_calls: list[tuple[str, str]] = []

    def get_session(self, session_id: str) -> WebSessionInfo | None:
        return self.sessions.get(session_id)

    def reload_ignore_cache(self, *, plugin_id: str, window_key: str) -> WebSessionInfo:
        self.reload_calls.append((plugin_id, window_key))
        session = next(session for session in self.sessions.values() if session.window_key == window_key)
        reloading = replace(session, loading=True)
        self.sessions[session.session_id] = reloading
        return reloading


def _record_and_session(
    root: Path,
    *,
    window_key: str = "main",
    html: str = "<html><head></head></html>",
    auto_reload: bool = True,
) -> tuple[WebWindowRecord, WebSessionInfo]:
    entry = root / "index.html"
    if not entry.exists():
        entry.write_text(html, encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.auto",
        client_key="client.auto",
        window_key=window_key,
        spec=WebWindowSpec(
            app=web.local_app("index.html", root=root, auto_reload=auto_reload),
            size=web.window_size((320, 180)),
        ),
    )
    session = replace(
        _session_from_request(plan.session_request, session_id=f"session-{window_key}"),
        status=WebSessionStatus.RUNNING,
        loading=False,
        window_key=window_key,
    )
    # The runtime session carries a resolved virtual localhost source and
    # a matching current URL (the local page is no longer addressed as file://).
    root_id = session.source.resource_root_id
    assert root_id is not None
    origin = local_origin(plugin_id=session.plugin_id, client_key=session.client_key, root_id=root_id)
    session = replace(
        session,
        source=replace(session.source, value=f"http://{origin}/index.html"),
        current_url=f"http://{origin}/index.html",
    )
    return plan.record, session


def _register_bound(registry: WebWindowRegistry, record: WebWindowRecord, session: WebSessionInfo) -> None:
    registry.register(record)
    registry.bind_session(
        plugin_id=record.plugin_id,
        window_key=record.window_key,
        session_id=session.session_id,
        surface_id=session.surface_id,
    )


def _sync(
    registry: WebWindowRegistry,
    runtime: _AutoReloadRuntime,
    state: WebHostAutoReloadState,
    now: float,
    *,
    budget: float = 0.1,
) -> bool:
    return sync_web_host_auto_reload(
        registry=registry,
        runtime=runtime,
        state=state,
        now_monotonic=now,
        scan_budget_seconds=budget,
    )


def _settle_change(
    registry: WebWindowRegistry,
    runtime: _AutoReloadRuntime,
    state: WebHostAutoReloadState,
    *,
    start: float = 0.5,
) -> None:
    _sync(registry, runtime, state, start)
    _sync(registry, runtime, state, start + 0.5)
    _sync(registry, runtime, state, start + 1.0)


class _ZeroInodeDirEntry:
    def __init__(self, path: Path) -> None:
        self.path = str(path)

    def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
        del follow_symlinks
        actual = Path(self.path).stat(follow_symlinks=False)
        return os.stat_result(
            (
                actual.st_mode,
                0,
                actual.st_dev,
                actual.st_nlink,
                actual.st_uid,
                actual.st_gid,
                actual.st_size,
                actual.st_atime,
                actual.st_mtime,
                actual.st_ctime,
            )
        )


def _always_needs_inode_fallback(_entry_stat: os.stat_result) -> bool:
    return True


class _ControlledScandirIterator:
    def __init__(
        self,
        clock: _ControlledScanClock,
        inner: auto_reload_scan._ScandirIterator,
        directory_name: str,
    ) -> None:
        self._clock = clock
        self._inner = inner
        self._directory_name = directory_name

    def __next__(self) -> os.DirEntry[str]:
        try:
            entry = next(self._inner)
        except StopIteration:
            self._clock.now += self._clock.close_cost
            self._clock.events.append(("end", self._directory_name))
            raise
        self._clock.now += self._clock.read_cost
        self._clock.events.append(("read", entry.name))
        return entry

    def close(self) -> None:
        self._inner.close()


class _ControlledScanClock:
    def __init__(self, *, open_cost: float, read_cost: float, close_cost: float) -> None:
        self.now = 0.0
        self.open_cost = open_cost
        self.read_cost = read_cost
        self.close_cost = close_cost
        self.events: list[tuple[str, str]] = []
        self._real_scandir = os.scandir

    def perf_counter(self) -> float:
        return self.now

    def scandir(self, path: os.PathLike[str] | str) -> _ControlledScandirIterator:
        self.now += self.open_cost
        directory_name = Path(path).name
        self.events.append(("open", directory_name))
        return _ControlledScandirIterator(self, self._real_scandir(path), directory_name)


def _install_controlled_scan_clock(
    monkeypatch: pytest.MonkeyPatch,
    *,
    open_cost: float,
    read_cost: float,
    close_cost: float,
) -> _ControlledScanClock:
    clock = _ControlledScanClock(open_cost=open_cost, read_cost=read_cost, close_cost=close_cost)
    monkeypatch.setattr(auto_reload_scan.time, "perf_counter", clock.perf_counter)
    monkeypatch.setattr(auto_reload_scan.os, "scandir", clock.scandir)
    return clock


def _single_root_state(state: WebHostAutoReloadState) -> auto_reload_scan.WebAutoReloadRootState:
    return next(iter(state.roots.values()))


def test_auto_reload_recovers_windows_inode_from_path_stat(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    resource = tmp_path / "index.html"
    resource.write_text("<html></html>", encoding="utf-8")
    cursor = auto_reload_scan._new_scan_cursor(tmp_path, now_monotonic=0.0)
    monkeypatch.setattr(auto_reload_scan, "_needs_windows_inode_fallback", _always_needs_inode_fallback)

    auto_reload_scan._append_scan_entry(
        cursor,
        cast(os.DirEntry[str], _ZeroInodeDirEntry(resource)),
    )

    assert cursor.snapshot["index.html"].inode == resource.stat().st_ino
    assert cursor.snapshot["index.html"].inode != 0


def test_auto_reload_refreshes_one_settled_local_change(tmp_path: Path) -> None:
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))

    (tmp_path / "style.css").write_text("body{color:red}", encoding="utf-8")
    _settle_change(registry, runtime, state)

    assert runtime.reload_calls == [("plugin.auto", "main")]
    assert len(state.roots) == 1


def test_auto_reload_detects_same_size_atomic_replacement(tmp_path: Path) -> None:
    record, session = _record_and_session(tmp_path)
    resource = tmp_path / "app.js"
    resource.write_text("const n=1;", encoding="utf-8")
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))

    replacement = tmp_path / ".app.js.tmp"
    replacement.write_text("const n=2;", encoding="utf-8")
    os.replace(replacement, resource)
    _settle_change(registry, runtime, state)

    assert runtime.reload_calls == [("plugin.auto", "main")]


def test_auto_reload_cancels_transient_file_churn_when_snapshot_returns_to_original(tmp_path: Path) -> None:
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))

    transient = tmp_path / ".index.html.swp"
    transient.write_text("temporary", encoding="utf-8")
    _sync(registry, runtime, state, 0.5)
    transient.unlink()
    _sync(registry, runtime, state, 1.0)
    _sync(registry, runtime, state, 1.5)
    _sync(registry, runtime, state, 2.0)

    assert runtime.reload_calls == []


def test_auto_reload_time_slices_large_roots_without_a_file_count_cutoff(tmp_path: Path) -> None:
    for index in range(40):
        (tmp_path / f"asset-{index}.txt").write_text(str(index), encoding="utf-8")
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))

    _sync(registry, runtime, state, 0.0, budget=0.0)
    root_state = next(iter(state.roots.values()))
    assert root_state.scan is not None
    assert root_state.applied_snapshot is None

    now = 0.01
    for _ in range(200):
        if root_state.applied_snapshot is not None:
            break
        _sync(registry, runtime, state, now, budget=0.0)
        now += 0.01

    assert root_state.applied_snapshot is not None
    assert len(root_state.applied_snapshot) == 41
    assert runtime.reload_calls == [("plugin.auto", "main")]


def test_auto_reload_shares_one_callback_scan_budget_fairly_across_roots(tmp_path: Path) -> None:
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    first_record, first_session = _record_and_session(first_root, window_key="first")
    second_record, second_session = _record_and_session(second_root, window_key="second")
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    _register_bound(registry, first_record, first_session)
    _register_bound(registry, second_record, second_session)
    runtime = _AutoReloadRuntime((first_session, second_session))

    _sync(registry, runtime, state, 0.0, budget=0.0)
    root_states = tuple(state.roots.values())
    assert sum(root.scan is not None for root in root_states) == 1

    _sync(registry, runtime, state, 0.01, budget=0.0)
    assert all(root.scan is not None for root in root_states)


def test_auto_reload_scans_one_shared_root_and_refreshes_each_window(tmp_path: Path) -> None:
    first_record, first_session = _record_and_session(tmp_path, window_key="first")
    second_record, second_session = _record_and_session(tmp_path, window_key="second")
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(first_record, state=state, now_monotonic=0.0)
    _register_bound(registry, first_record, first_session)
    _register_bound(registry, second_record, second_session)
    runtime = _AutoReloadRuntime((first_session, second_session))

    (tmp_path / ".theme.css").write_text("body{}", encoding="utf-8")
    _settle_change(registry, runtime, state)

    assert len(state.roots) == 1
    assert runtime.reload_calls == [("plugin.auto", "first"), ("plugin.auto", "second")]


def test_auto_reload_ignores_a_sibling_window_that_did_not_opt_in(tmp_path: Path) -> None:
    enabled_record, enabled_session = _record_and_session(tmp_path, window_key="enabled")
    disabled_record, disabled_session = _record_and_session(
        tmp_path,
        window_key="disabled",
        auto_reload=False,
    )
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(enabled_record, state=state, now_monotonic=0.0)
    _register_bound(registry, enabled_record, enabled_session)
    _register_bound(registry, disabled_record, disabled_session)
    runtime = _AutoReloadRuntime((enabled_session, disabled_session))

    (tmp_path / "style.css").write_text("body{}", encoding="utf-8")
    _settle_change(registry, runtime, state)

    assert runtime.reload_calls == [("plugin.auto", "enabled")]


def test_auto_reload_waits_for_loading_and_never_refreshes_a_remote_document(tmp_path: Path) -> None:
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((replace(session, loading=True),))

    (tmp_path / "app.js").write_text("main()", encoding="utf-8")
    _settle_change(registry, runtime, state)
    assert runtime.reload_calls == []

    runtime.sessions[session.session_id] = replace(
        runtime.sessions[session.session_id], loading=False, current_url="https://example.com/"
    )
    _sync(registry, runtime, state, 2.0)
    assert runtime.reload_calls == []

    runtime.sessions[session.session_id] = replace(
        runtime.sessions[session.session_id], current_url=session.current_url
    )
    _sync(registry, runtime, state, 2.5)
    assert runtime.reload_calls == [("plugin.auto", "main")]


def test_auto_reload_waits_until_a_hidden_window_is_visible(tmp_path: Path) -> None:
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((replace(session, hidden=True),))

    (tmp_path / "app.js").write_text("main()", encoding="utf-8")
    _settle_change(registry, runtime, state)
    assert runtime.reload_calls == []

    runtime.sessions[session.session_id] = replace(runtime.sessions[session.session_id], hidden=False)
    _sync(registry, runtime, state, 2.0)
    assert runtime.reload_calls == [("plugin.auto", "main")]


def test_auto_reload_treats_a_new_local_document_as_already_updated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # This case tests document replacement after settling, not scan scheduling.
    monkeypatch.setattr(auto_reload_scan.time, "perf_counter", lambda: 0.0)
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((replace(session, hidden=True),))

    (tmp_path / "app.js").write_text("main()", encoding="utf-8")
    _settle_change(registry, runtime, state)
    window = next(iter(state.windows.values()))
    assert window.pending_generation is not None
    assert window.pending_document_id == session.document_id
    runtime.sessions[session.session_id] = replace(
        runtime.sessions[session.session_id], hidden=False, document_id="document-new"
    )
    _sync(registry, runtime, state, 2.0)

    assert runtime.reload_calls == []
    assert window.pending_generation is None


def test_auto_reload_keeps_a_change_that_settles_during_an_existing_reload(tmp_path: Path) -> None:
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))

    (tmp_path / "first.css").write_text("first", encoding="utf-8")
    _settle_change(registry, runtime, state)
    assert runtime.reload_calls == [("plugin.auto", "main")]

    (tmp_path / "second.css").write_text("second", encoding="utf-8")
    _settle_change(registry, runtime, state, start=2.0)
    assert runtime.reload_calls == [("plugin.auto", "main")]

    runtime.sessions[session.session_id] = replace(
        runtime.sessions[session.session_id], loading=False, document_id="document-after-first-reload"
    )
    _sync(registry, runtime, state, 3.5)
    assert runtime.reload_calls == [("plugin.auto", "main"), ("plugin.auto", "main")]


def test_auto_reload_retries_a_rejected_refresh_without_clearing_the_generation(tmp_path: Path) -> None:
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)

    class _RejectOnceRuntime(_AutoReloadRuntime):
        def __init__(self, sessions: tuple[WebSessionInfo, ...]) -> None:
            super().__init__(sessions)
            self.rejections_remaining = 1

        @override
        def reload_ignore_cache(self, *, plugin_id: str, window_key: str) -> WebSessionInfo:
            if self.rejections_remaining:
                self.rejections_remaining -= 1
                self.reload_calls.append((plugin_id, window_key))
                return next(session for session in self.sessions.values() if session.window_key == window_key)
            return super().reload_ignore_cache(plugin_id=plugin_id, window_key=window_key)

    runtime = _RejectOnceRuntime((session,))
    (tmp_path / "style.css").write_text("body{}", encoding="utf-8")

    _settle_change(registry, runtime, state)
    window = next(iter(state.windows.values()))
    assert runtime.reload_calls == [("plugin.auto", "main")]
    assert window.pending_generation is not None

    _sync(registry, runtime, state, 1.75)
    assert runtime.reload_calls == [("plugin.auto", "main")]
    _sync(registry, runtime, state, 2.0)
    assert runtime.reload_calls == [("plugin.auto", "main"), ("plugin.auto", "main")]
    assert window.pending_generation is None


def test_auto_reload_pauses_for_html_controlled_transparency_change(tmp_path: Path) -> None:
    transparent_html = '<html><head><meta name="nexus-web-window-transparent" content="true"></head></html>'
    record, session = _record_and_session(tmp_path, html=transparent_html)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))

    (tmp_path / "index.html").write_text(
        '<html><head><meta name="nexus-web-window-transparent" content="false"></head></html>',
        encoding="utf-8",
    )
    _settle_change(registry, runtime, state)
    assert runtime.reload_calls == []

    (tmp_path / "index.html").write_text(transparent_html, encoding="utf-8")
    _settle_change(registry, runtime, state, start=2.0)
    assert runtime.reload_calls == [("plugin.auto", "main")]


def test_auto_reload_accepts_an_explicit_false_transparency_hint_for_an_opaque_surface(tmp_path: Path) -> None:
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))

    (tmp_path / "index.html").write_text(
        '<html><head><meta name="nexus-web-window-transparent" content="false"></head></html>',
        encoding="utf-8",
    )
    _settle_change(registry, runtime, state)

    assert runtime.reload_calls == [("plugin.auto", "main")]


def test_auto_reload_recovers_after_entry_is_temporarily_not_utf8(tmp_path: Path) -> None:
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))

    (tmp_path / "index.html").write_bytes(b"\xff")
    _settle_change(registry, runtime, state)
    assert runtime.reload_calls == []

    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    _settle_change(registry, runtime, state, start=2.0)
    assert runtime.reload_calls == [("plugin.auto", "main")]


def test_auto_reload_recovers_after_root_disappears_and_cleans_up_when_window_closes(tmp_path: Path) -> None:
    root = tmp_path / "page"
    root.mkdir()
    record, session = _record_and_session(root)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))

    missing = tmp_path / "page-missing"
    root.rename(missing)
    _sync(registry, runtime, state, 0.5)
    missing.rename(root)
    (root / "style.css").write_text("body{}", encoding="utf-8")
    _sync(registry, runtime, state, 1.0)
    _sync(registry, runtime, state, 1.5)
    _sync(registry, runtime, state, 2.0)

    assert runtime.reload_calls == [("plugin.auto", "main")]
    registry.close(plugin_id=record.plugin_id, window_key=record.window_key)
    assert _sync(registry, runtime, state, 2.5) is False
    assert state.roots == {}
    assert state.windows == {}


def test_auto_reload_enforces_scan_budget_across_empty_directories_and_mixed_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for index in range(20):
        (tmp_path / f"empty-{index:02d}").mkdir()
    (tmp_path / "empty-chain" / "a" / "b" / "c").mkdir(parents=True)
    (tmp_path / "assets" / "styles").mkdir(parents=True)
    (tmp_path / "assets" / "styles" / "main.css").write_text("body{}", encoding="utf-8")
    (tmp_path / "scripts" / "nested").mkdir(parents=True)
    (tmp_path / "scripts" / "nested" / "app.js").write_text("main()", encoding="utf-8")
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()

    step_cost = 0.0015
    clock = _install_controlled_scan_clock(
        monkeypatch,
        open_cost=step_cost,
        read_cost=step_cost,
        close_cost=step_cost,
    )

    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    assert _single_root_state(state).scan is not None
    assert _single_root_state(state).applied_snapshot is None
    assert _single_root_state(state).observed_snapshot is None
    assert _single_root_state(state).generation == 0
    assert clock.now <= AUTO_RELOAD_SCAN_SLICE_SECONDS + step_cost + 1e-9

    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))
    slice_count = 1
    empty_dir_only_slices = 0
    now = 0.02
    for _ in range(200):
        current_root = _single_root_state(state)
        assert current_root.applied_snapshot is None
        assert current_root.observed_snapshot is None
        before_time = clock.now
        before_events = len(clock.events)
        _sync(registry, runtime, state, now, budget=AUTO_RELOAD_SCAN_SLICE_SECONDS)
        slice_events = clock.events[before_events:]
        slice_elapsed = clock.now - before_time
        assert len(slice_events) >= 1
        assert slice_elapsed <= AUTO_RELOAD_SCAN_SLICE_SECONDS + step_cost + 1e-9
        if all(kind in {"open", "end"} for kind, _ in slice_events):
            empty_dir_only_slices += 1
        slice_count += 1
        now += 0.02
        if _single_root_state(state).scan is None:
            break

    final_root = _single_root_state(state)
    assert final_root.scan is None
    assert slice_count > 10
    assert empty_dir_only_slices >= 5
    assert final_root.applied_snapshot is not None
    assert set(final_root.applied_snapshot) == {
        "index.html",
        "assets/styles/main.css",
        "scripts/nested/app.js",
    }


def test_auto_reload_advances_exactly_one_step_when_one_directory_call_exceeds_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "empty-a").mkdir()
    (tmp_path / "empty-b").mkdir()
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()

    clock = _install_controlled_scan_clock(
        monkeypatch,
        open_cost=0.01,
        read_cost=0.01,
        close_cost=0.01,
    )

    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    assert clock.events == [("open", tmp_path.name)]
    assert _single_root_state(state).scan is not None
    assert _single_root_state(state).applied_snapshot is None

    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))
    now = 0.02
    steps = 1
    for _ in range(30):
        assert _single_root_state(state).applied_snapshot is None
        before_events = len(clock.events)
        _sync(registry, runtime, state, now, budget=AUTO_RELOAD_SCAN_SLICE_SECONDS)
        assert len(clock.events) - before_events == 1
        steps += 1
        now += 0.02
        if _single_root_state(state).scan is None:
            break

    final_root = _single_root_state(state)
    assert final_root.scan is None
    assert steps == 9
    assert final_root.applied_snapshot is not None
    assert set(final_root.applied_snapshot) == {"index.html"}


def test_auto_reload_keeps_existing_snapshot_unchanged_during_multi_slice_empty_dir_rescan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState()
    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    _register_bound(registry, record, session)
    runtime = _AutoReloadRuntime((session,))
    initial_root = _single_root_state(state)
    assert initial_root.applied_snapshot is not None
    assert set(initial_root.applied_snapshot) == {"index.html"}

    for index in range(15):
        (tmp_path / f"empty-{index:02d}").mkdir()
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "theme.css").write_text("body{color:blue}", encoding="utf-8")

    clock = _install_controlled_scan_clock(
        monkeypatch,
        open_cost=0.002,
        read_cost=0.002,
        close_cost=0.002,
    )

    now = 0.5
    intermediate_slices = 0
    _sync(registry, runtime, state, now, budget=AUTO_RELOAD_SCAN_SLICE_SECONDS)
    assert _single_root_state(state).scan is not None
    for _ in range(100):
        current_root = _single_root_state(state)
        if current_root.scan is None:
            break
        intermediate_slices += 1
        assert current_root.applied_snapshot is not None
        assert set(current_root.applied_snapshot) == {"index.html"}
        assert current_root.observed_snapshot is not None
        assert set(current_root.observed_snapshot) == {"index.html"}
        assert current_root.generation == 0
        assert runtime.reload_calls == []
        now += 0.02
        before_time = clock.now
        _sync(registry, runtime, state, now, budget=AUTO_RELOAD_SCAN_SLICE_SECONDS)
        assert clock.now - before_time <= AUTO_RELOAD_SCAN_SLICE_SECONDS + 0.002 + 1e-9

    observed_root = _single_root_state(state)
    assert observed_root.scan is None
    assert intermediate_slices >= 5
    assert observed_root.observed_snapshot is not None
    assert set(observed_root.observed_snapshot) == {"index.html", "nested/theme.css"}
    assert observed_root.applied_snapshot is not None
    assert set(observed_root.applied_snapshot) == {"index.html"}
    assert runtime.reload_calls == []

    # Complete the post-settle confirmation scan across slices.
    settle_now = now + 1.0
    _sync(registry, runtime, state, settle_now, budget=AUTO_RELOAD_SCAN_SLICE_SECONDS)
    for _ in range(100):
        if _single_root_state(state).scan is None:
            break
        settle_now += 0.02
        _sync(registry, runtime, state, settle_now, budget=AUTO_RELOAD_SCAN_SLICE_SECONDS)

    settled_root = _single_root_state(state)
    assert settled_root.scan is None
    assert settled_root.applied_snapshot is not None
    assert set(settled_root.applied_snapshot) == {"index.html", "nested/theme.css"}
    assert settled_root.generation == 1
    assert runtime.reload_calls == [("plugin.auto", "main")]


def test_auto_reload_timer_tick_continues_from_budgeted_prescan_cursor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for index in range(10):
        (tmp_path / f"empty-{index:02d}").mkdir()
    (tmp_path / "deep").mkdir()
    (tmp_path / "deep" / "app.js").write_text("console.log(1)", encoding="utf-8")
    record, session = _record_and_session(tmp_path)
    registry = WebWindowRegistry()
    state = WebHostAutoReloadState(timer_registered=True)
    runtime = _AutoReloadRuntime((session,))

    _install_controlled_scan_clock(
        monkeypatch,
        open_cost=0.002,
        read_cost=0.002,
        close_cost=0.002,
    )
    monotonic_now = 0.0

    def _monotonic() -> float:
        nonlocal monotonic_now
        monotonic_now += AUTO_RELOAD_SCAN_CONTINUE_SECONDS
        return monotonic_now

    monkeypatch.setattr(auto_reload.time, "monotonic", _monotonic)
    monkeypatch.setattr(auto_reload, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(auto_reload, "GatewayWebHostAutoReloadRuntimePort", lambda: runtime)

    prepare_web_host_auto_reload(record, state=state, now_monotonic=0.0)
    assert _single_root_state(state).scan is not None
    assert _single_root_state(state).applied_snapshot is None

    _register_bound(registry, record, session)
    intervals: list[float | None] = []
    for _ in range(100):
        interval = auto_reload._auto_reload_timer_tick(state)
        intervals.append(interval)
        if interval == AUTO_RELOAD_SCAN_INTERVAL_SECONDS:
            break

    final_root = _single_root_state(state)
    assert len(intervals) > 3
    assert all(interval == AUTO_RELOAD_SCAN_CONTINUE_SECONDS for interval in intervals[:-1])
    assert intervals[-1] == AUTO_RELOAD_SCAN_INTERVAL_SECONDS
    assert final_root.scan is None
    assert final_root.applied_snapshot is not None
    assert set(final_root.applied_snapshot) == {"index.html", "deep/app.js"}
