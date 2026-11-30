from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus_web.native.symbols import identity as symbol_identity
from nexus_web.native.symbols import resolver as symbol_resolver
from qa.tests.runtime.windows_symbols._symbol_fixtures import _identity


def test_resolver_input_uses_passed_pdb_candidate_snapshot(
    tmp_path: Path,
) -> None:
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    second_dir.mkdir()
    (second_dir / "blender.pdb").write_bytes(b"pdb")
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    searched = (first_dir, second_dir)

    input_data = symbol_resolver._resolver_input(
        web_root=tmp_path / "web",
        exe_path=tmp_path / "blender.exe",
        identity=identity,
        searched_pdb_dirs=searched,
        force=True,
        timeout_seconds=1.0,
    )

    assert input_data.searched_pdb_dirs == searched
    assert input_data.pdb_dir == second_dir


def test_default_blender_exe_path_prefers_backend_binary_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    blender_exe = tmp_path / "current" / "blender.exe"
    blender_exe.parent.mkdir()
    blender_exe.write_bytes(b"exe")
    env_exe = tmp_path / "env" / "blender.exe"
    env_exe.parent.mkdir()
    env_exe.write_bytes(b"env")
    monkeypatch.setenv("NEXUS_BLENDER_EXE", str(env_exe))
    monkeypatch.setitem(
        sys.modules,
        "bpy",
        SimpleNamespace(app=SimpleNamespace(binary_path=str(blender_exe))),
    )

    assert symbol_identity.default_blender_exe_path() == blender_exe


@pytest.mark.parametrize("manual_first", (False, True))
def test_forced_retry_bypasses_disk_and_polling_joins_one_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, manual_first: bool
) -> None:
    import threading

    from nexus_web.contracts.errors import WebSessionErrorCode
    from nexus_web.native.symbols import state
    from nexus_web.native.symbols.models import SymbolResolutionResult, SymbolResolutionStatus, _ResolverInput

    symbol_resolver.clear_windows_blender_symbol_resolution_state()
    monkeypatch.setattr(state, "_active_tasks", {})
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "blender.pdb")
    inputs = symbol_resolver._SymbolProbeInputs(identity, tmp_path / "blender.exe", (tmp_path,))
    old_cache = symbol_resolver._cache_path(identity)
    old_cache.parent.mkdir(parents=True)
    old_cache.write_text("old")
    jobs: list[_ResolverInput] = []

    def start(job: _ResolverInput) -> None:
        jobs.append(job)
        state._active_tasks[job.task_key] = threading.current_thread()

    def unexpected_cache(*args: object, **kwargs: object) -> None:
        pytest.fail("A forced or in-progress request must not read the old disk cache")

    monkeypatch.setattr(symbol_resolver, "_start_background_resolver", start)
    monkeypatch.setattr(symbol_resolver, "_cached_symbol_result", unexpected_cache)
    first = symbol_resolver._probe_or_start_extractor(tmp_path, inputs, force=True, manual=manual_first, warnings=())
    second = symbol_resolver._probe_or_start_extractor(
        tmp_path, inputs, force=False, manual=not manual_first, warnings=()
    )
    assert first.status == second.status == SymbolResolutionStatus.IN_PROGRESS
    assert not old_cache.exists() and len(jobs) == 1
    failed = SymbolResolutionResult(
        status=SymbolResolutionStatus.FAILED,
        source="none",
        message="failed",
        error_code=WebSessionErrorCode.SYMBOL_PDB_MISSING,
    )

    def extract_failure(job: _ResolverInput) -> SymbolResolutionResult:
        return failed

    monkeypatch.setattr(symbol_resolver, "_extract_and_cache", extract_failure)
    symbol_resolver._background_resolve(jobs[0])
    polled = symbol_resolver._probe_or_start_extractor(
        tmp_path, inputs, force=False, manual=not manual_first, warnings=()
    )
    assert polled.status == SymbolResolutionStatus.FAILED and len(jobs) == 1
    symbol_resolver.clear_windows_blender_symbol_resolution_state()


def test_superseded_job_cannot_write_cache_or_publish_ready(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from dataclasses import replace
    from typing import cast

    from nexus_web.native.symbols import extractor, state
    from nexus_web.native.symbols.cache import _ready_key
    from nexus_web.native.symbols.models import SymbolResolutionResult, _ResolverInput
    from nexus_web.native.symbols.payload import JsonObject
    from qa.tests.runtime.windows_symbols._symbol_fixtures import _complete_extractor_payload

    symbol_resolver.clear_windows_blender_symbol_resolution_state()
    monkeypatch.setattr(state, "_active_tasks", {})
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "blender.pdb")
    old = replace(
        symbol_resolver._resolver_input(
            web_root=tmp_path,
            exe_path=tmp_path / "blender.exe",
            identity=identity,
            searched_pdb_dirs=(tmp_path,),
            force=True,
            timeout_seconds=60,
        ),
        request_serial=1,
    )
    current = replace(old, request_serial=2, task_key="new-directory")
    state._selected_inputs[_ready_key(identity)] = current
    raw = cast(JsonObject, _complete_extractor_payload(identity))

    def extract_success(job: _ResolverInput) -> SymbolResolutionResult:
        return extractor._cache_successful_extractor_payload(job, raw, started=0)

    monkeypatch.setattr(symbol_resolver, "_extract_and_cache", extract_success)
    symbol_resolver._background_resolve(old)
    assert not symbol_resolver._cache_path(identity).exists()
    assert _ready_key(identity) not in state._ready_results
    symbol_resolver._background_resolve(current)
    assert symbol_resolver._cache_path(identity).is_file()
    assert _ready_key(identity) in state._ready_results
    symbol_resolver.clear_windows_blender_symbol_resolution_state()


@pytest.mark.parametrize("second_completed", (False, True))
def test_switching_back_to_an_inflight_context_never_revives_superseded_work(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, second_completed: bool
) -> None:
    import threading
    from typing import cast

    from nexus_web.native.symbols import extractor, state
    from nexus_web.native.symbols.cache import _ready_key
    from nexus_web.native.symbols.models import SymbolResolutionResult, SymbolResolutionStatus, _ResolverInput
    from nexus_web.native.symbols.payload import JsonObject
    from qa.tests.runtime.windows_symbols._symbol_fixtures import _complete_extractor_payload

    symbol_resolver.clear_windows_blender_symbol_resolution_state()
    monkeypatch.setattr(state, "_active_tasks", {})
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "blender.pdb")
    first = symbol_resolver._SymbolProbeInputs(identity, tmp_path / "blender.exe", (tmp_path / "first",))
    second = symbol_resolver._SymbolProbeInputs(identity, tmp_path / "blender.exe", (tmp_path / "second",))
    jobs: list[_ResolverInput] = []

    def start(job: _ResolverInput) -> None:
        jobs.append(job)
        state._active_tasks[job.task_key] = threading.current_thread()

    def extract(job: _ResolverInput) -> SymbolResolutionResult:
        raw = cast(JsonObject, _complete_extractor_payload(identity))
        return extractor._cache_successful_extractor_payload(job, raw, started=0)

    monkeypatch.setattr(symbol_resolver, "_start_background_resolver", start)
    monkeypatch.setattr(symbol_resolver, "_extract_and_cache", extract)
    symbol_resolver._probe_or_start_extractor(tmp_path, first, force=True, manual=True, warnings=())
    symbol_resolver._probe_or_start_extractor(tmp_path, second, force=True, manual=True, warnings=())
    if second_completed:
        symbol_resolver._background_resolve(jobs[1])
        assert symbol_resolver._cache_path(identity).is_file()
    selected = symbol_resolver._probe_or_start_extractor(tmp_path, first, force=True, manual=True, warnings=())
    assert selected.status == SymbolResolutionStatus.IN_PROGRESS and len(jobs) == 2
    assert state._selected_inputs[_ready_key(identity)].task_key == jobs[0].task_key
    assert not symbol_resolver._cache_path(identity).exists()
    if not second_completed:
        symbol_resolver._background_resolve(jobs[1])
    symbol_resolver._background_resolve(jobs[0])
    assert _ready_key(identity) not in state._ready_results
    assert not symbol_resolver._cache_path(identity).exists()
    current = symbol_resolver._probe_or_start_extractor(tmp_path, first, force=False, manual=False, warnings=())
    assert current.status == SymbolResolutionStatus.IN_PROGRESS and len(jobs) == 3
    symbol_resolver._background_resolve(jobs[2])
    ready = symbol_resolver._probe_or_start_extractor(tmp_path, first, force=False, manual=False, warnings=())
    assert ready.status == SymbolResolutionStatus.READY and symbol_resolver._cache_path(identity).is_file()
    symbol_resolver.clear_windows_blender_symbol_resolution_state()
