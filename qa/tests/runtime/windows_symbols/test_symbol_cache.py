from __future__ import annotations

import json
from pathlib import Path

import pytest

from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.native.symbols.cache import _cache_config, _cache_path, _failure_key
from nexus_web.native.symbols.contract import SCHEMA_VERSION, TARGET_SET
from nexus_web.native.symbols.models import _CACHE_FORMAT_VERSION, _EXTRACTOR_BUILD_VERSION
from qa.tests.runtime.windows_symbols._symbol_fixtures import _complete_extractor_payload, _identity


def test_failure_key_changes_when_later_pdb_candidate_changes(tmp_path: Path) -> None:
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    (first_dir / "blender.pdb").write_bytes(b"first")
    second_pdb = second_dir / "blender.pdb"
    second_pdb.write_bytes(b"old")

    first_key = _failure_key(
        identity=identity,
        exe_path=tmp_path / "blender.exe",
        searched_pdb_dirs=(first_dir, second_dir),
        tool_path=tmp_path / "tool.exe",
        timeout_seconds=20.0,
    )
    second_pdb.write_bytes(b"newer content")
    second_key = _failure_key(
        identity=identity,
        exe_path=tmp_path / "blender.exe",
        searched_pdb_dirs=(first_dir, second_dir),
        tool_path=tmp_path / "tool.exe",
        timeout_seconds=20.0,
    )

    assert first_key != second_key


def test_failure_key_distinguishes_auto_and_manual_timeout(tmp_path: Path) -> None:
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    pdb_dir = tmp_path / "pdb"
    pdb_dir.mkdir()
    (pdb_dir / "blender.pdb").write_bytes(b"pdb")

    auto_key = _failure_key(
        identity=identity,
        exe_path=tmp_path / "blender.exe",
        searched_pdb_dirs=(pdb_dir,),
        tool_path=tmp_path / "tool.exe",
        timeout_seconds=20.0,
    )
    manual_key = _failure_key(
        identity=identity,
        exe_path=tmp_path / "blender.exe",
        searched_pdb_dirs=(pdb_dir,),
        tool_path=tmp_path / "tool.exe",
        timeout_seconds=60.0,
    )

    assert auto_key != manual_key


@pytest.mark.parametrize("constant_source", ("source_release_table", "audit", "dia_type_graph", ""))
def test_cache_config_rejects_untrusted_constant_source(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    constant_source: str,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    payload: dict[str, object] = _complete_extractor_payload(identity)
    cache_payload: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "target_set": TARGET_SET,
        "cache_format_version": _CACHE_FORMAT_VERSION,
        "extractor_build": _EXTRACTOR_BUILD_VERSION,
        "constant_source": constant_source,
        "key": identity.key,
        "pdb_guid": identity.pdb_guid,
        "pdb_age": identity.pdb_age,
        "pdb_path": identity.pdb_path,
        "symbols": payload["symbols"],
        "offsets": payload["offsets"],
        "constants": payload["constants"],
    }
    cache_path = _cache_path(identity)
    cache_path.parent.mkdir(parents=True)
    cache_path.write_text(json.dumps(cache_payload), encoding="utf-8")

    config, warnings = _cache_config(identity)

    assert config is None
    assert warnings
    assert warnings[0].code is WebSessionErrorCode.SYMBOL_CACHE_INVALID


def test_cache_config_rejects_different_extractor_build(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("NEXUS_BLENDER_SYMBOL_CACHE_DIR", str(tmp_path / "cache"))
    identity = _identity(tmp_path / "embedded" / "blender.pdb")
    payload: dict[str, object] = _complete_extractor_payload(identity)
    cache_payload: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "target_set": TARGET_SET,
        "cache_format_version": _CACHE_FORMAT_VERSION,
        "extractor_build": "old-build",
        "constant_source": "extractor",
        "key": identity.key,
        "pdb_guid": identity.pdb_guid,
        "pdb_age": identity.pdb_age,
        "pdb_path": identity.pdb_path,
        "symbols": payload["symbols"],
        "offsets": payload["offsets"],
        "constants": payload["constants"],
    }
    cache_path = _cache_path(identity)
    cache_path.parent.mkdir(parents=True)
    cache_path.write_text(json.dumps(cache_payload), encoding="utf-8")

    config, warnings = _cache_config(identity)

    assert config is None
    assert warnings
    assert warnings[0].code is WebSessionErrorCode.SYMBOL_CACHE_INVALID


@pytest.mark.parametrize(
    "field,bad_value",
    (
        ("strategy", []),
        ("candidate_count", 2),
        ("store_bits", 64),
        ("parameter_index", 2),
        ("base_function_rva", 0),
        ("base_offset", -1),
        ("instruction_rva", 0),
    ),
)
def test_high_confidence_cannot_replace_semantic_offset_evidence(tmp_path: Path, field: str, bad_value: object) -> None:
    from typing import cast

    from nexus_web.native.symbols.payload import JsonObject, SymbolPayloadError, payload_from_extractor

    raw = _complete_extractor_payload(_identity(tmp_path / "blender.pdb"))
    entry = cast(dict[str, dict[str, object]], raw["offsets"])["vk_texture.device_format"]
    cast(dict[str, object], entry["evidence"])[field] = bad_value
    with pytest.raises(SymbolPayloadError):
        payload_from_extractor(cast(JsonObject, raw), extractor_build_version=_EXTRACTOR_BUILD_VERSION)
