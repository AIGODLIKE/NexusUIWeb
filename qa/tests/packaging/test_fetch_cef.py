from __future__ import annotations

from pathlib import Path

import pytest

from nexus_web.build_scripts import fetch_cef


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    (
        ("darwin", "arm64", "macos.arm64"),
        ("darwin", "aarch64", "macos.arm64"),
        ("darwin", "x86_64", ""),
        ("win32", "AMD64", "windows.x64"),
        ("win32", "ARM64", ""),
    ),
)
def test_platform_key_only_selects_configured_host_architectures(
    monkeypatch: pytest.MonkeyPatch,
    system: str,
    machine: str,
    expected: str,
) -> None:
    monkeypatch.setattr(fetch_cef.sys, "platform", system)
    monkeypatch.setattr(fetch_cef.platform, "machine", lambda: machine)

    assert fetch_cef._platform_key() == expected


@pytest.mark.parametrize(
    ("system", "machine", "expected_message"),
    (
        ("darwin", "x86_64", "Intel Macs and other macOS x86_64 environments are not supported"),
        ("win32", "ARM64", "Unsupported host architecture 'win32'/'arm64'"),
    ),
)
def test_fetch_rejects_unsupported_host_before_downloading(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    system: str,
    machine: str,
    expected_message: str,
) -> None:
    monkeypatch.setattr(fetch_cef.sys, "platform", system)
    monkeypatch.setattr(fetch_cef.platform, "machine", lambda: machine)

    def unexpected_download(_url: str, _target: Path) -> str:
        raise AssertionError("download must not start on an unsupported host")

    monkeypatch.setattr(fetch_cef, "_download", unexpected_download)

    output = tmp_path / "cef.tar.bz2"
    assert fetch_cef.main(["--output", str(output)]) == 2
    assert not output.exists()
    assert expected_message in capsys.readouterr().out
