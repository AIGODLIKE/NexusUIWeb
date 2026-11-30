"""Deterministic Helper protocol projection contracts."""

from __future__ import annotations

from pathlib import Path

import pytest

from nexus_web.build_scripts.generators import helper_protocols
from nexus_web.build_scripts.generators.helper_protocols import (
    generated_macos_protocol_cmake_text,
    generated_protocol_header_text,
    generated_webui_limits_header_text,
    helper_protocol_outputs_are_current,
)
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime.web_limits import WEBUI_MIME_MAX_LENGTH, WEBUI_NATIVE_SELECT_MAX_OPTIONS


def test_generated_helper_protocol_projections_are_current() -> None:
    assert helper_protocol_outputs_are_current()
    assert f"kNexusWebUIBinaryProtocol = {CURRENT_WEB_PROTOCOL}" in generated_protocol_header_text()
    assert "kNexusWebUIPageProtocol" not in generated_protocol_header_text()
    assert f"kWebUIMimeMaxLength = {WEBUI_MIME_MAX_LENGTH}" in generated_webui_limits_header_text()
    assert f"kWebUINativeSelectMaxOptions = {WEBUI_NATIVE_SELECT_MAX_OPTIONS}" in generated_webui_limits_header_text()
    assert f"NEXUS_WEB_UI_WEB_PROTOCOL {CURRENT_WEB_PROTOCOL}" in generated_macos_protocol_cmake_text()


def test_helper_protocol_generator_writes_then_accepts_current_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    header = tmp_path / "protocol_versions.h"
    limits_header = tmp_path / "webui_limits.h"
    cmake = tmp_path / "protocol_versions.cmake"
    monkeypatch.setattr(helper_protocols, "_HEADER_OUTPUT", header)
    monkeypatch.setattr(helper_protocols, "_LIMITS_HEADER_OUTPUT", limits_header)
    monkeypatch.setattr(helper_protocols, "_MACOS_CMAKE_OUTPUT", cmake)

    assert helper_protocols.main(["--check"]) == 1
    assert "projections are stale" in capsys.readouterr().err
    assert helper_protocols.main([]) == 0
    assert "Generated Helper protocol projections" in capsys.readouterr().out
    assert header.read_bytes() == generated_protocol_header_text().encode("utf-8")
    assert limits_header.read_bytes() == generated_webui_limits_header_text().encode("utf-8")
    assert cmake.read_bytes() == generated_macos_protocol_cmake_text().encode("utf-8")

    assert helper_protocols.main(["--check"]) == 0
    assert helper_protocols.main([]) == 0
    assert capsys.readouterr().out == ""

    header.write_bytes(generated_protocol_header_text().replace("\n", "\r\n").encode("utf-8"))
    assert helper_protocols.main(["--check"]) == 1
    assert "projections are stale" in capsys.readouterr().err
    assert helper_protocols.main([]) == 0
    assert header.read_bytes() == generated_protocol_header_text().encode("utf-8")
