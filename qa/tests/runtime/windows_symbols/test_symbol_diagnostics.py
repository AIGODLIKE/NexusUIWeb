from __future__ import annotations

import json
from pathlib import Path

import pytest

from nexus_web.contracts.availability import (
    WebRuntimeBlocker,
    WebRuntimeBlockerCode,
    WebRuntimeDiagnostic,
    WebRuntimeProgress,
)
from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.identity import paths as runtime_paths
from nexus_web.identity import runtime as runtime_identity
from nexus_web.native import symbols
from nexus_web.native.platforms import NativeBridgePlatform
from nexus_web.native.symbols import identity as symbol_identity
from nexus_web.native.symbols import resolver as symbol_resolver
from nexus_web.runtime import native_session
from nexus_web.runtime.availability.checks import full


def test_windows_symbol_failure_surfaces_identity_and_search_paths(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    result = symbols.SymbolResolutionResult(
        status=symbols.SymbolResolutionStatus.FAILED,
        source="none",
        message="symbol_pdb_missing: blender.pdb was not found",
        pdb_guid="{12345678-1234-5678-9ABC-123456789ABC}",
        pdb_age=7,
        pdb_path="C:/build/blender.pdb",
        blender_exe_path=str(tmp_path / "blender.exe"),
        searched_pdb_dirs=(str(tmp_path / "selected"), str(tmp_path / "embedded")),
        error_code=WebSessionErrorCode.SYMBOL_PDB_MISSING,
        retryable=True,
    )

    def probe_windows_blender_symbol_resolution(
        _web_root: Path,
        _exe_path: Path | None = None,
        *,
        _force: bool = False,
        _manual: bool = False,
    ) -> symbols.SymbolResolutionResult:
        return result

    monkeypatch.setattr(
        symbols,
        "probe_windows_blender_symbol_resolution",
        probe_windows_blender_symbol_resolution,
    )
    blockers: list[WebRuntimeBlocker] = []
    diagnostics: list[WebRuntimeDiagnostic] = []
    progress: list[WebRuntimeProgress] = []

    full._append_windows_symbol_resolution(blockers, diagnostics, progress, tmp_path)

    assert not progress
    assert len(blockers) == 1
    blocker = blockers[0]
    assert blocker.code == WebRuntimeBlockerCode.NATIVE_BRIDGE_SYMBOL_CONFIG_MISSING
    blocker_message = blocker.message
    assert blocker_message.startswith("error_code=symbol_pdb_missing")
    assert "identity={12345678-1234-5678-9ABC-123456789ABC}:7" in blocker_message
    assert f"blender_exe={tmp_path / 'blender.exe'}" in blocker_message
    assert "searched_pdb_dirs=[" in blocker_message
    assert len(diagnostics) == 1
    diagnostic = diagnostics[0]
    assert diagnostic.severity == "info"
    assert "error_code=symbol_pdb_missing" in diagnostic.message


def test_symbol_resolution_error_surfaces_context_in_session_startup(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    result = symbols.SymbolResolutionResult(
        status=symbols.SymbolResolutionStatus.FAILED,
        source="none",
        message="symbol_pdb_missing: blender.pdb was not found",
        pdb_guid="{12345678-1234-5678-9ABC-123456789ABC}",
        pdb_age=7,
        pdb_path="C:/build/blender.pdb",
        blender_exe_path=str(tmp_path / "blender.exe"),
        searched_pdb_dirs=(str(tmp_path / "selected"),),
        error_code=WebSessionErrorCode.SYMBOL_PDB_MISSING,
        retryable=True,
    )

    def probe_windows_blender_symbol_resolution(
        _web_root: Path,
        _exe_path: Path | None = None,
        *,
        _force: bool = False,
        _manual: bool = False,
    ) -> symbols.SymbolResolutionResult:
        return result

    monkeypatch.setattr(
        native_session,
        "probe_windows_blender_symbol_resolution",
        probe_windows_blender_symbol_resolution,
    )
    layout = _windows_layout()

    error = native_session.native_session_symbol_error(tmp_path, layout)

    assert error is not None
    code, message = error
    assert code is WebSessionErrorCode.SYMBOL_PDB_MISSING
    assert "identity={12345678-1234-5678-9ABC-123456789ABC}:7" in message
    assert "searched_pdb_dirs=[" in message


def test_resolve_symbol_config_exception_includes_context(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    result = symbols.SymbolResolutionResult(
        status=symbols.SymbolResolutionStatus.FAILED,
        source="none",
        message="symbol_pdb_missing: blender.pdb was not found",
        blender_exe_path=str(tmp_path / "blender.exe"),
        searched_pdb_dirs=(str(tmp_path / "selected"),),
        error_code=WebSessionErrorCode.SYMBOL_PDB_MISSING,
        retryable=True,
    )

    def probe_windows_blender_symbol_resolution(
        _web_root: Path,
        _exe_path: Path | None = None,
        *,
        _force: bool = False,
        _manual: bool = False,
    ) -> symbols.SymbolResolutionResult:
        return result

    monkeypatch.setattr(
        symbol_resolver, "probe_windows_blender_symbol_resolution", probe_windows_blender_symbol_resolution
    )

    with pytest.raises(symbols.BlenderSymbolResolverError) as exc_info:
        symbols.resolve_windows_blender_symbol_config(tmp_path)

    message = str(exc_info.value)
    assert "error_code=symbol_pdb_missing" in message
    assert "searched_pdb_dirs=[" in message


def test_identity_unreadable_failure_omits_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(tmp_path / "config"))
    config_path = runtime_paths.runtime_config_dir() / "blender_pdb.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "selections": {
                    "{12345678-1234-5678-9ABC-123456789ABC}:7": {
                        "pdb_dir": str(tmp_path / "selected"),
                        "source": "manual",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    result = symbols.SymbolResolutionResult(
        status=symbols.SymbolResolutionStatus.FAILED,
        source="none",
        message="symbol_pdb_identity_missing: RSDS debug record was not found",
        error_code=WebSessionErrorCode.SYMBOL_PDB_IDENTITY_MISSING,
        blender_exe_path=str(tmp_path / "blender.exe"),
        searched_pdb_dirs=(str(tmp_path / "blender"),),
        retryable=True,
    )

    message = symbols.format_symbol_resolution_failure_message(result)

    assert "error_code=symbol_pdb_identity_missing" in message
    assert "identity=" not in message
    assert "searched_pdb_dirs=[" in message
    assert "selected_pdb_dir=" not in message


def test_failure_message_includes_selected_pdb_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(tmp_path / "config"))
    selected_dir = tmp_path / "selected_pdb"
    identity = symbols.PeRsdsIdentity(
        pdb_guid="{12345678-1234-5678-9ABC-123456789ABC}",
        pdb_age=7,
        pdb_path="C:/build/blender.pdb",
    )
    monkeypatch.setattr(symbol_identity, "_identity_for_current_blender", lambda: identity)
    symbols.remember_selected_pdb_dir(selected_dir)
    result = symbols.SymbolResolutionResult(
        status=symbols.SymbolResolutionStatus.FAILED,
        source="none",
        message="symbol_pdb_mismatch: blender.pdb does not match",
        pdb_guid=identity.pdb_guid,
        pdb_age=identity.pdb_age,
        pdb_path=identity.pdb_path,
        error_code=WebSessionErrorCode.SYMBOL_PDB_MISMATCH,
        retryable=True,
    )

    message = symbols.format_symbol_resolution_failure_message(result)

    assert f"selected_pdb_dir={selected_dir.resolve(strict=False)}" in message


def test_early_failure_reports_identity_independent_search_dirs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(tmp_path / "config"))
    env_dir = tmp_path / "env_pdb"
    selected_dir = tmp_path / "selected_pdb"
    exe_dir = tmp_path / "blender"
    exe_dir.mkdir()
    fake_exe = exe_dir / "blender.exe"
    fake_exe.write_bytes(b"not a portable executable file padding bytes for the header")
    monkeypatch.setenv("NEXUS_BLENDER_PDB_DIR", str(env_dir))
    config_path = runtime_paths.runtime_config_dir() / "blender_pdb.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "selections": {
                    "{12345678-1234-5678-9ABC-123456789ABC}:7": {
                        "pdb_dir": str(selected_dir),
                        "source": "manual",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    # force=True already clears the in-memory resolution state at the start of the
    # probe, so no separate clear is needed here.
    result = symbols.probe_windows_blender_symbol_resolution(
        tmp_path / "web",
        exe_path=fake_exe,
        force=True,
    )

    assert result.status == symbols.SymbolResolutionStatus.FAILED
    assert result.error_code is WebSessionErrorCode.SYMBOL_PDB_IDENTITY_MISSING
    assert result.pdb_guid is None
    searched = set(result.searched_pdb_dirs)
    assert str(env_dir.resolve(strict=False)) in searched
    assert str(selected_dir.resolve(strict=False)) not in searched
    assert str(exe_dir.resolve(strict=False)) in searched


def test_in_progress_surfaces_progress_not_blocker(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    result = symbols.SymbolResolutionResult(
        status=symbols.SymbolResolutionStatus.IN_PROGRESS,
        source="none",
        message=(
            "正在准备 Blender Vulkan 符号，首次使用可能需要几秒到几十秒。请稍后再次打开窗口。 / "
            "Preparing Blender Vulkan symbols. First run may take a few to dozens of seconds. "
            "Please try opening the window again shortly."
        ),
        pdb_guid="{12345678-1234-5678-9ABC-123456789ABC}",
        pdb_age=7,
        pdb_path="C:/build/blender.pdb",
    )

    def probe_windows_blender_symbol_resolution(
        _web_root: Path,
        _exe_path: Path | None = None,
        *,
        _force: bool = False,
        _manual: bool = False,
    ) -> symbols.SymbolResolutionResult:
        return result

    monkeypatch.setattr(
        symbols,
        "probe_windows_blender_symbol_resolution",
        probe_windows_blender_symbol_resolution,
    )
    blockers: list[WebRuntimeBlocker] = []
    diagnostics: list[WebRuntimeDiagnostic] = []
    progress: list[WebRuntimeProgress] = []

    full._append_windows_symbol_resolution(blockers, diagnostics, progress, tmp_path)

    assert not blockers
    assert len(progress) == 1
    assert progress[0].code == "native_bridge_preparing"
    assert progress[0].message == result.message


def test_non_missing_error_maps_to_config_failed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(tmp_path / "config"))
    result = symbols.SymbolResolutionResult(
        status=symbols.SymbolResolutionStatus.FAILED,
        source="none",
        message="symbol_pdb_mismatch: blender.pdb does not match",
        pdb_guid="{12345678-1234-5678-9ABC-123456789ABC}",
        pdb_age=7,
        pdb_path="C:/build/blender.pdb",
        blender_exe_path=str(tmp_path / "blender.exe"),
        searched_pdb_dirs=(str(tmp_path / "blender"),),
        error_code=WebSessionErrorCode.SYMBOL_PDB_MISMATCH,
        retryable=True,
    )

    def probe_windows_blender_symbol_resolution(
        _web_root: Path,
        _exe_path: Path | None = None,
        *,
        _force: bool = False,
        _manual: bool = False,
    ) -> symbols.SymbolResolutionResult:
        return result

    monkeypatch.setattr(
        symbols,
        "probe_windows_blender_symbol_resolution",
        probe_windows_blender_symbol_resolution,
    )
    blockers: list[WebRuntimeBlocker] = []
    diagnostics: list[WebRuntimeDiagnostic] = []
    progress: list[WebRuntimeProgress] = []

    full._append_windows_symbol_resolution(blockers, diagnostics, progress, tmp_path)

    assert len(blockers) == 1
    assert blockers[0].code == WebRuntimeBlockerCode.NATIVE_BRIDGE_SYMBOL_CONFIG_FAILED


def _windows_layout() -> NativeBridgePlatform:
    return NativeBridgePlatform(
        platform_name="windows",
        arch="x64",
        bridge_abi=6,
        bridge_filename="bridge.dll",
    )


def test_windows_blender_symbols_required_only_for_non_opengl() -> None:
    # The OpenGL native path draws with raw GL and needs no Blender symbols;
    # Vulkan (and a not-yet-known backend) require them.
    assert symbols.windows_blender_symbols_required("VULKAN") is True
    assert symbols.windows_blender_symbols_required(None) is True
    assert symbols.windows_blender_symbols_required("OPENGL") is False


def test_probe_reports_not_applicable_on_opengl_backend(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # On the OpenGL backend the probe must short-circuit to NOT_APPLICABLE without
    # reading the PDB or starting the background extractor. NOT_APPLICABLE is only
    # produced by that short-circuit, so the status alone proves no resolution ran.
    monkeypatch.setattr("nexus_web.backend.current_gpu_backend_type", lambda: "OPENGL")

    result = symbol_resolver.probe_windows_blender_symbol_resolution(tmp_path)

    assert result.status is symbols.SymbolResolutionStatus.NOT_APPLICABLE


def test_opengl_not_applicable_never_blocks_session_or_availability(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Regression: opening a WebWindow on the OpenGL backend must not be blocked by
    # symbol resolution. With the probe reporting NOT_APPLICABLE, session startup
    # raises no error and the availability probe records no blocker or progress.
    result = symbols.SymbolResolutionResult(
        status=symbols.SymbolResolutionStatus.NOT_APPLICABLE,
        source="backend",
        message="Blender symbol resolution is not required for the OPENGL GPU backend.",
    )

    def probe_windows_blender_symbol_resolution(
        _web_root: Path,
        _exe_path: Path | None = None,
        *,
        _force: bool = False,
        _manual: bool = False,
    ) -> symbols.SymbolResolutionResult:
        return result

    monkeypatch.setattr(
        symbols,
        "probe_windows_blender_symbol_resolution",
        probe_windows_blender_symbol_resolution,
    )
    monkeypatch.setattr(
        native_session,
        "probe_windows_blender_symbol_resolution",
        probe_windows_blender_symbol_resolution,
    )

    assert native_session.native_session_symbol_error(tmp_path, _windows_layout()) is None

    blockers: list[WebRuntimeBlocker] = []
    diagnostics: list[WebRuntimeDiagnostic] = []
    progress: list[WebRuntimeProgress] = []
    full._append_windows_symbol_resolution(blockers, diagnostics, progress, tmp_path)

    assert not blockers
    assert not progress
