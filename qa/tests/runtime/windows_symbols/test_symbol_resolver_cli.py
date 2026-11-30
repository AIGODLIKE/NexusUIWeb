from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import cast

import pytest

from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.native.symbols.blender_pdb_resolver import resolve_blender_symbols


def test_resolver_cli_pdb_path_diagnostic_preserves_extractor_failure_payload(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    payload = {
        "ok": False,
        "error_code": "missing_pdb",
        "message": "blender.pdb was not found",
    }

    def run(
        command: list[str],
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        assert "--pdb-path" in command
        return subprocess.CompletedProcess(command, 2, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(resolve_blender_symbols.subprocess, "run", run)

    raw = resolve_blender_symbols.run_extractor(
        None,
        None,
        tmp_path,
        pdb_path=tmp_path / "missing.pdb",
        allow_failure_payload=True,
    )

    assert raw == payload


def test_resolver_cli_emit_failure_uses_registered_fallback_code(capsys: pytest.CaptureFixture[str]) -> None:
    resolve_blender_symbols.emit_failure(resolve_blender_symbols.ResolverError("plain failure"), started=0.0)

    payload = json.loads(capsys.readouterr().out)

    assert payload["error_code"] == WebSessionErrorCode.SYMBOL_RESOLUTION_FAILED.value


def test_resolver_cli_extractor_timeout_uses_registered_error_code(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def run(
        command: list[str],
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(command, 1)

    monkeypatch.setattr(resolve_blender_symbols.subprocess, "run", run)

    with pytest.raises(resolve_blender_symbols.ResolverError) as exc_info:
        resolve_blender_symbols.run_extractor(tmp_path / "blender.exe", tmp_path, tmp_path)

    assert exc_info.value.code == WebSessionErrorCode.SYMBOL_EXTRACTOR_TIMEOUT.value


def test_resolver_cli_offsets_from_raw_accepts_complete_extractor_offsets() -> None:
    from qa.tests.runtime.windows_symbols._symbol_fixtures import _complete_extractor_payload, _identity

    raw = cast(resolve_blender_symbols.JsonDict, _complete_extractor_payload(_identity(Path("blender.pdb"))))
    offsets = resolve_blender_symbols.offsets_from_raw(raw)
    assert set(offsets) == resolve_blender_symbols.REQUIRED_OFFSET_NAMES
    assert offsets["vk_backend.device"] == {"offset": 0x10, "offset_hex": "0x10"}


def test_resolver_cli_offsets_from_raw_rejects_missing_extractor_offset() -> None:
    raw_offsets: resolve_blender_symbols.JsonDict = {
        name: {
            "offset": index + 1,
            "confidence": "high",
            "evidence": {"source": "binary", "strategy": "test", "candidate_count": 1},
        }
        for index, name in enumerate(sorted(resolve_blender_symbols.REQUIRED_OFFSET_NAMES))
        if name != "vk_backend.device"
    }
    raw: resolve_blender_symbols.JsonDict = {
        "offsets": cast(resolve_blender_symbols.JsonValue, raw_offsets),
    }

    with pytest.raises(resolve_blender_symbols.ResolverError):
        resolve_blender_symbols.offsets_from_raw(raw)
