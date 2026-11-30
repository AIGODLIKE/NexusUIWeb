from __future__ import annotations

from pathlib import Path

import pytest

from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.native.symbols import fsutil
from qa.tests._paths import REPO_ROOT


def test_stage_tool_file_routes_paths_through_windows_extended_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "installed" / "blender_symbol_extractor.exe"
    destination = tmp_path / "stage" / "blender_symbol_extractor.exe"
    source.parent.mkdir()
    source.write_bytes(b"tool")
    extended: list[Path] = []
    real_extended = fsutil._windows_extended_path

    def spy(path: Path) -> str:
        extended.append(path)
        return real_extended(path)

    monkeypatch.setattr(fsutil, "_windows_extended_path", spy)

    fsutil._stage_tool_file(source, destination, missing_code=WebSessionErrorCode.SYMBOL_EXTRACTOR_MISSING)

    # Staging must route both the source stat and the copy through
    # _windows_extended_path on every platform; spying the transform (rather than
    # comparing resolved strings) keeps the regression detectable on non-symlinked
    # CI filesystems too. The \\?\ prefix it adds is Windows-only.
    assert destination.is_file()
    assert source in extended
    assert destination in extended


def test_tool_root_points_at_packaged_symbols_resolver_dir() -> None:
    web_root = Path("nexus_web")

    assert fsutil._tool_root(web_root) == web_root / "native" / "symbols" / "blender_pdb_resolver"


def test_tool_root_resolves_to_existing_resolver_deliverables() -> None:
    repo_root = REPO_ROOT

    tool_root = fsutil._tool_root(repo_root / "nexus_web")

    assert (tool_root / "blender_symbol_extractor.exe").is_file()
    assert not (tool_root / "msdia140.dll").exists()
