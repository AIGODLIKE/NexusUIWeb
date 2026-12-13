"""Deterministic standalone Web SDK generation contracts."""

from __future__ import annotations

from pathlib import Path

import pytest

from nexus_web.build_scripts.generators import websdk
from nexus_web.build_scripts.generators.websdk import generated_websdk_sources, websdk_outputs_are_current
from nexus_web.runtime.web_limits import WEBUI_RESOURCE_COMMIT_MAX_ITEMS


def test_generated_websdk_files_are_current_and_standalone() -> None:
    assert websdk_outputs_are_current()
    for filename, source in generated_websdk_sources().items():
        assert (websdk._WEBSDK_ROOT / filename).read_text(encoding="utf-8") == source
        assert "@include" not in source
        assert "__NEXUS_" not in source
    assert (
        f"var MAX_COMMIT_ITEMS = {WEBUI_RESOURCE_COMMIT_MAX_ITEMS};"
        in generated_websdk_sources()["nexus-resource-io.js"]
    )
    mime_globs = websdk._mime_filter_globs()
    assert mime_globs["application/vnd.excalidraw+json"] == ["*.excalidraw"]
    assert mime_globs["image/vnd.radiance"] == ["*.hdr"]
    assert mime_globs["image/hdr"] == ["*.hdr"]
    assert mime_globs["image/x-radiance"] == ["*.hdr"]
    assert mime_globs["text/markdown"] == ["*.md"]
    assert mime_globs["image/*"] == ["*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp"]
    assert mime_globs["text/plain"] == ["*.txt", "*.text"]
    assert mime_globs["application/octet-stream"] == "*"


def test_websdk_generator_writes_then_accepts_current_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(websdk, "_WEBSDK_ROOT", tmp_path)

    assert websdk.main(["--check"]) == 1
    assert "files are stale" in capsys.readouterr().err
    assert websdk.main([]) == 0
    assert "Generated standalone Web SDK files" in capsys.readouterr().out
    for filename, source in generated_websdk_sources().items():
        assert (tmp_path / filename).read_bytes() == source.encode("utf-8")

    assert websdk.main(["--check"]) == 0
    assert websdk.main([]) == 0
    assert capsys.readouterr().out == ""

    filename, source = next(iter(generated_websdk_sources().items()))
    output = tmp_path / filename
    output.write_bytes(source.replace("\n", "\r\n").encode("utf-8"))
    assert websdk.main(["--check"]) == 1
    assert "files are stale" in capsys.readouterr().err
    assert websdk.main([]) == 0
    assert output.read_bytes() == source.encode("utf-8")
