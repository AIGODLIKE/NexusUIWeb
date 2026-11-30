from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import cast

import pytest

from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.native.symbols import extractor
from nexus_web.native.symbols.cache import _cache_path
from nexus_web.native.symbols.contract import (
    REQUIRED_CONSTANT_NAMES,
    REQUIRED_OFFSET_NAMES,
    REQUIRED_SYMBOL_NAMES,
)
from nexus_web.native.symbols.fsutil import _windows_extended_path
from nexus_web.native.symbols.models import (
    BlenderSymbolResolverError,
    SymbolResolutionStatus,
    _ResolverInput,
)
from nexus_web.native.symbols.payload import PeRsdsIdentity
from nexus_web.native.symbols.payload_config import _read_json
from qa.tests.runtime.windows_symbols._symbol_fixtures import _complete_extractor_payload, _identity

_FORMAL_EXTRACTOR = (
    Path(__file__).resolve().parents[4] / "nexus_web/native/symbols/blender_pdb_resolver/blender_symbol_extractor.exe"
)


@pytest.mark.skipif(os.name != "nt", reason="native extractor CLI is Windows-only")
def test_native_extractor_reports_missing_executable_as_input_error(tmp_path: Path) -> None:
    proc = subprocess.run(
        [str(_FORMAL_EXTRACTOR), "--exe", str(tmp_path / "missing.exe"), "--identity-only"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert proc.returncode == 2
    assert proc.stderr == ""
    assert json.loads(proc.stdout)["error_code"] == "missing_exe"
    assert len(proc.stdout.strip().splitlines()) == 1


@pytest.mark.skipif(os.name != "nt", reason="native extractor CLI is Windows-only")
def test_native_extractor_reports_truncated_pdb_as_parse_error(tmp_path: Path) -> None:
    pdb_path = tmp_path / "truncated.pdb"
    pdb_path.write_bytes(b"not an MSF file")
    proc = subprocess.run(
        [str(_FORMAL_EXTRACTOR), "--pdb-path", str(pdb_path), "--validate-pdb"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert proc.returncode == 4
    assert proc.stderr == ""
    assert json.loads(proc.stdout)["error_code"] == "pdb_load_failed"
    assert len(proc.stdout.strip().splitlines()) == 1


def _resolver_input_for(
    tmp_path: Path,
    identity: PeRsdsIdentity,
) -> _ResolverInput:
    pdb_dir = tmp_path / "pdb"
    pdb_dir.mkdir()
    (pdb_dir / "blender.pdb").write_bytes(b"pdb")
    return _ResolverInput(
        web_root=tmp_path / "web",
        exe_path=tmp_path / "blender.exe",
        identity=identity,
        pdb_dir=pdb_dir,
        searched_pdb_dirs=(pdb_dir,),
        tool_path=tmp_path / "extractor.exe",
        failure_key="key",
        timeout_seconds=1.0,
        force=True,
    )


@pytest.mark.skipif(os.name != "nt", reason="extractor tool staging is Windows-only behavior")
def test_run_extractor_stages_tool_files_before_subprocess(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    source_dir = tmp_path / "installed" / "native" / "symbols" / "blender_pdb_resolver"
    source_dir.mkdir(parents=True)
    source_tool = source_dir / "blender_symbol_extractor.exe"
    source_tool.write_bytes(b"tool")
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    captured_commands: list[tuple[str, ...]] = []

    class FakeProcess:
        returncode = 0

        def communicate(self, timeout: float | None = None) -> tuple[str, str]:
            _ = timeout
            return ('{"ok": true}', "")

        def kill(self) -> None:
            raise AssertionError("process should not be killed")

    def popen(command: tuple[str, ...], **_kwargs: object) -> FakeProcess:
        captured_commands.append(command)
        return FakeProcess()

    monkeypatch.setattr(extractor.subprocess, "Popen", popen)
    input_data = _ResolverInput(
        web_root=tmp_path / "web",
        exe_path=tmp_path / "blender.exe",
        identity=identity,
        pdb_dir=tmp_path,
        searched_pdb_dirs=(tmp_path,),
        tool_path=source_tool,
        failure_key="key",
        timeout_seconds=1.0,
        force=True,
    )

    raw = extractor._run_extractor(input_data)

    stage_dir = tmp_path / "cache" / "_resolver_tool"
    assert raw["ok"] is True
    assert (stage_dir / "blender_symbol_extractor.exe").is_file()
    assert not (stage_dir / "msdia140.dll").exists()
    assert captured_commands
    assert captured_commands[0][0] == str(stage_dir / "blender_symbol_extractor.exe")
    assert captured_commands[0][2] == _windows_extended_path(tmp_path / "blender.exe")
    assert captured_commands[0][4] == _windows_extended_path(tmp_path)
    assert "--dia-dll" not in captured_commands[0]
    assert len(captured_commands[0]) == 5


def test_extract_and_cache_matching_pdb_writes_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    payload: dict[str, object] = _complete_extractor_payload(identity)

    def run_extractor(_input: _ResolverInput) -> dict[str, object]:
        return payload

    monkeypatch.setattr(extractor, "_run_extractor", run_extractor)

    result = extractor._extract_and_cache(_resolver_input_for(tmp_path, identity))

    assert result.status == SymbolResolutionStatus.READY
    assert result.source == "extract"
    assert result.config is not None
    assert len(result.config.symbol_entries) == len(REQUIRED_SYMBOL_NAMES)
    assert len(result.config.offset_entries) == len(REQUIRED_OFFSET_NAMES)
    assert len(result.config.constant_entries) == len(REQUIRED_CONSTANT_NAMES)
    assert _cache_path(identity).is_file()
    cached = _read_json(_cache_path(identity))
    assert cached["constant_source"] == "extractor"


def test_extract_and_cache_strips_extractor_audit_fields_from_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    payload: dict[str, object] = _complete_extractor_payload(identity)
    for section_name in ("symbols", "offsets", "constants"):
        section = cast(dict[str, dict[str, object]], payload[section_name])
        for value in section.values():
            assert "confidence" in value
            assert "evidence" in value

    def run_extractor(_input: _ResolverInput) -> dict[str, object]:
        return payload

    monkeypatch.setattr(extractor, "_run_extractor", run_extractor)

    result = extractor._extract_and_cache(_resolver_input_for(tmp_path, identity))

    assert result.status == SymbolResolutionStatus.READY
    cached = _read_json(_cache_path(identity))
    for section_name in ("symbols", "offsets", "constants"):
        section = cast(dict[str, dict[str, object]], cached[section_name])
        assert all("confidence" not in value for value in section.values())
        assert all("evidence" not in value for value in section.values())


def test_extract_and_cache_rejects_low_confidence_extractor_payload(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    payload: dict[str, object] = _complete_extractor_payload(identity)
    constants = cast(dict[str, dict[str, object]], payload["constants"])
    constants[sorted(constants)[0]]["confidence"] = "low"

    def run_extractor(_input: _ResolverInput) -> dict[str, object]:
        return payload

    monkeypatch.setattr(extractor, "_run_extractor", run_extractor)

    with pytest.raises(BlenderSymbolResolverError) as exc_info:
        extractor._extract_and_cache(_resolver_input_for(tmp_path, identity))

    assert exc_info.value.code is WebSessionErrorCode.SYMBOL_CONFIG_INVALID
    assert not _cache_path(identity).is_file()


@pytest.mark.parametrize(
    ("section_name", "entry_name", "confidence"),
    (
        ("symbols", "GPU_blend", "medium"),
        ("offsets", "vk_backend.device", "medium"),
        ("constants", "gpu_shader_3d_image", "medium"),
    ),
)
def test_extract_and_cache_rejects_non_high_unpinned_extractor_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    section_name: str,
    entry_name: str,
    confidence: str,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    payload: dict[str, object] = _complete_extractor_payload(identity)
    section = cast(dict[str, dict[str, object]], payload[section_name])
    section[entry_name]["confidence"] = confidence

    def run_extractor(_input: _ResolverInput) -> dict[str, object]:
        return payload

    monkeypatch.setattr(extractor, "_run_extractor", run_extractor)

    with pytest.raises(BlenderSymbolResolverError) as exc_info:
        extractor._extract_and_cache(_resolver_input_for(tmp_path, identity))

    assert exc_info.value.code is WebSessionErrorCode.SYMBOL_CONFIG_INVALID
    assert not _cache_path(identity).is_file()


@pytest.mark.parametrize(
    ("section_name", "entry_name"),
    (
        ("offsets", "vk_backend.device"),
        ("constants", "gpu_shader_3d_image"),
    ),
)
def test_extract_and_cache_rejects_untrusted_offset_or_constant_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    section_name: str,
    entry_name: str,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    payload: dict[str, object] = _complete_extractor_payload(identity)
    section = cast(dict[str, dict[str, object]], payload[section_name])
    section[entry_name]["confidence"] = "high"
    section[entry_name]["evidence"] = {"source": "pdb", "strategy": "pdb_test", "candidate_count": 1}

    def run_extractor(_input: _ResolverInput) -> dict[str, object]:
        return payload

    monkeypatch.setattr(extractor, "_run_extractor", run_extractor)

    with pytest.raises(BlenderSymbolResolverError) as exc_info:
        extractor._extract_and_cache(_resolver_input_for(tmp_path, identity))

    assert exc_info.value.code is WebSessionErrorCode.SYMBOL_CONFIG_INVALID
    assert not _cache_path(identity).is_file()


def test_extract_and_cache_rejects_mismatched_pdb(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    payload: dict[str, object] = _complete_extractor_payload(identity)
    payload["pdb_guid"] = "{00000000-0000-0000-0000-000000000000}"

    def run_extractor(_input: _ResolverInput) -> dict[str, object]:
        return payload

    monkeypatch.setattr(extractor, "_run_extractor", run_extractor)

    with pytest.raises(BlenderSymbolResolverError) as exc_info:
        extractor._extract_and_cache(_resolver_input_for(tmp_path, identity))

    assert exc_info.value.code is WebSessionErrorCode.SYMBOL_PDB_MISMATCH
    assert not _cache_path(identity).is_file()


def test_extract_and_cache_skips_mismatched_candidate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    wrong_dir = tmp_path / "wrong"
    right_dir = tmp_path / "right"
    wrong_dir.mkdir()
    right_dir.mkdir()
    (wrong_dir / "blender.pdb").write_bytes(b"wrong")
    (right_dir / "blender.pdb").write_bytes(b"right")
    good_payload: dict[str, object] = _complete_extractor_payload(identity)
    bad_payload: dict[str, object] = _complete_extractor_payload(identity)
    bad_payload["pdb_guid"] = "{00000000-0000-0000-0000-000000000000}"
    calls: list[Path | None] = []

    def run_extractor(input_data: _ResolverInput) -> dict[str, object]:
        calls.append(input_data.pdb_dir)
        return bad_payload if input_data.pdb_dir == wrong_dir else good_payload

    monkeypatch.setattr(extractor, "_run_extractor", run_extractor)
    input_data = _ResolverInput(
        web_root=tmp_path / "web",
        exe_path=tmp_path / "blender.exe",
        identity=identity,
        pdb_dir=wrong_dir,
        searched_pdb_dirs=(wrong_dir, right_dir),
        tool_path=tmp_path / "extractor.exe",
        failure_key="key",
        timeout_seconds=1.0,
        force=True,
    )

    result = extractor._extract_and_cache(input_data)

    assert result.status == SymbolResolutionStatus.READY
    assert result.config is not None
    assert result.config.pdb_guid == identity.pdb_guid
    assert calls == [wrong_dir, right_dir]
    cached = _read_json(_cache_path(identity))
    assert cached["pdb_dir"] == str(right_dir)


def test_extract_and_cache_accepts_explicit_pdb_dir_without_search_candidates(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    explicit_dir = tmp_path / "explicit"
    payload: dict[str, object] = _complete_extractor_payload(identity)

    def run_extractor(input_data: _ResolverInput) -> dict[str, object]:
        assert input_data.pdb_dir == explicit_dir
        return payload

    monkeypatch.setattr(extractor, "_run_extractor", run_extractor)
    input_data = _ResolverInput(
        web_root=tmp_path / "web",
        exe_path=tmp_path / "blender.exe",
        identity=identity,
        pdb_dir=explicit_dir,
        searched_pdb_dirs=(),
        tool_path=tmp_path / "extractor.exe",
        failure_key="key",
        timeout_seconds=1.0,
        force=True,
    )

    result = extractor._extract_and_cache(input_data)

    assert result.status == SymbolResolutionStatus.READY
    cached = _read_json(_cache_path(identity))
    assert cached["pdb_dir"] == str(explicit_dir)


def test_extract_and_cache_fails_when_extractor_omits_constants(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = PeRsdsIdentity(
        pdb_guid="{12345678-1234-5678-9ABC-123456789ABC}",
        pdb_age=7,
        pdb_path="C:/Users/blender/git/blender-v510/build_release/source/creator/Release/blender_private.pdb",
    )
    payload: dict[str, object] = _complete_extractor_payload(identity)
    payload["ok"] = False
    payload["error_code"] = "missing_required_constants"
    payload.pop("constants")
    payload["constant_diagnostics"] = {}

    def run_extractor(_input: _ResolverInput) -> dict[str, object]:
        return payload

    monkeypatch.setattr(extractor, "_run_extractor", run_extractor)

    with pytest.raises(BlenderSymbolResolverError) as exc_info:
        extractor._extract_and_cache(_resolver_input_for(tmp_path, identity))

    assert exc_info.value.code is WebSessionErrorCode.SYMBOL_REQUIRED_CONSTANT_MISSING
    assert not _cache_path(identity).is_file()
