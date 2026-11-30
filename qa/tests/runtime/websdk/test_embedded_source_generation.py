"""Deterministic embedded-source carrier contracts."""

from __future__ import annotations

from pathlib import Path

import pytest

from nexus_web.build_scripts.generators import embedded_sources
from nexus_web.build_scripts.generators.embedded_sources import (
    generated_ime_probe_module_text,
    generated_preload_manifest_text,
    generated_sources_are_current,
    webui_bridge_source,
    webui_interaction_source,
)
from nexus_web.runtime.web_limits import (
    WEBUI_DRAG_RECT_MAX_COUNT,
    WEBUI_HIT_SHAPE_MAX_COUNT,
    WEBUI_MIME_MAX_LENGTH,
    WEBUI_NATIVE_SELECT_MAX_OPTIONS,
    WEBUI_PATH_POINT_MAX_COUNT,
)
from qa.tests._paths import REPO_ROOT

_REPO_ROOT = REPO_ROOT
_INTERACTION_RESOURCE = _REPO_ROOT / "nexus_web/runtime/preload_resources/webui_interaction.generated.js"
_IME_CARRIER = _REPO_ROOT / "nexus_web/runtime/input/ime/probe.py"
_PRELOAD_MANIFEST = _REPO_ROOT / "nexus_web/identity/preload_resources.json"
_BRIDGE_RESOURCE = _REPO_ROOT / "nexus_web/runtime/preload_resources/webui_bridge.generated.js"


def test_embedded_source_carriers_are_current() -> None:
    assert generated_sources_are_current()
    assert _INTERACTION_RESOURCE.read_text(encoding="utf-8") == webui_interaction_source()
    assert _IME_CARRIER.read_text(encoding="utf-8") == generated_ime_probe_module_text()
    assert _PRELOAD_MANIFEST.read_text(encoding="utf-8") == generated_preload_manifest_text()
    assert _BRIDGE_RESOURCE.read_text(encoding="utf-8") == webui_bridge_source()
    assert not (_REPO_ROOT / "nexus_web/cef/helper_src/webui_sdk_script.generated.inc").exists()
    assert not (_REPO_ROOT / "nexus_web/cef/helper_src/webui_sdk_script.h").exists()


def test_embedded_sources_render_cross_language_limits() -> None:
    bridge = webui_bridge_source()
    interaction = webui_interaction_source()

    assert f"mime.length > {WEBUI_MIME_MAX_LENGTH}" in bridge
    assert f"var maxShapes = {WEBUI_HIT_SHAPE_MAX_COUNT};" in interaction
    assert f"var maxRects = {WEBUI_DRAG_RECT_MAX_COUNT};" in interaction
    assert f"tokens.length > {WEBUI_PATH_POINT_MAX_COUNT * 2}" in interaction
    assert f"select.options.length <= {WEBUI_NATIVE_SELECT_MAX_OPTIONS}" in interaction
    assert "__NEXUS_" not in bridge + interaction


@pytest.mark.parametrize(
    "content,message",
    [(b"void 0;\x00\n", "NUL"), (b"__NEXUS_TEST_TOKEN__;\n", "unresolved template token")],
)
@pytest.mark.parametrize("kind", ["default", "bridge", "interaction"])
def test_preload_manifest_generator_rejects_invalid_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: bytes, message: str, kind: str
) -> None:
    name = {
        "default": "local_app_interaction_defaults.js",
        "bridge": "webui_bridge_core.js.in",
        "interaction": "webui_interaction_preamble.js.in",
    }[kind]
    source = tmp_path / name
    if kind == "interaction":
        content += b"__NEXUS_WEBUI_HIT_SHAPE_MAX_COUNT__ __NEXUS_WEBUI_DRAG_RECT_MAX_COUNT__\n"
    source.write_bytes(content)
    if kind == "default":
        monkeypatch.setattr(embedded_sources, "_LOCAL_APP_SOURCE", source)
    else:
        root = "_BRIDGE_SOURCE_ROOT" if kind == "bridge" else "_INTERACTION_SOURCE_ROOT"
        monkeypatch.setattr(embedded_sources, root, tmp_path)
    with pytest.raises(ValueError, match=message):
        generated_preload_manifest_text()


def test_embedded_source_generator_writes_then_accepts_current_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    interaction_output = tmp_path / "interaction.generated.js"
    ime_output = tmp_path / "probe.py"
    preload_output = tmp_path / "preload_resources.json"
    bridge_output = tmp_path / "bridge.generated.js"
    monkeypatch.setattr(embedded_sources, "_INTERACTION_OUTPUT", interaction_output)
    monkeypatch.setattr(embedded_sources, "_IME_OUTPUT", ime_output)
    monkeypatch.setattr(embedded_sources, "_PRELOAD_OUTPUT", preload_output)
    monkeypatch.setattr(embedded_sources, "_BRIDGE_OUTPUT", bridge_output)

    assert embedded_sources.main(["--check"]) == 1
    assert "carriers are stale" in capsys.readouterr().err
    assert embedded_sources.main([]) == 0
    assert "Generated embedded source carriers" in capsys.readouterr().out
    assert interaction_output.read_bytes() == webui_interaction_source().encode("utf-8")
    assert ime_output.read_bytes() == generated_ime_probe_module_text().encode("utf-8")
    assert preload_output.read_bytes() == generated_preload_manifest_text().encode("utf-8")
    assert bridge_output.read_bytes() == webui_bridge_source().encode("utf-8")

    assert embedded_sources.main(["--check"]) == 0
    assert embedded_sources.main([]) == 0
    assert capsys.readouterr().out == ""

    interaction_output.write_bytes(webui_interaction_source().replace("\n", "\r\n").encode("utf-8"))
    assert embedded_sources.main(["--check"]) == 1
    assert "carriers are stale" in capsys.readouterr().err
    assert embedded_sources.main([]) == 0
    assert interaction_output.read_bytes() == webui_interaction_source().encode("utf-8")
    bridge_output.write_text("// stale\n", encoding="utf-8")
    assert embedded_sources.main(["--check"]) == 1
    assert embedded_sources.main([]) == 0
    assert bridge_output.read_bytes() == webui_bridge_source().encode("utf-8")
