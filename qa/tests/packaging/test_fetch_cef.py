from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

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


@pytest.mark.parametrize("outcome", ("success", "mismatch", "interrupted"))
@pytest.mark.parametrize("existing", (False, True))
def test_only_verified_downloads_replace_the_archive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, outcome: str, existing: bool
) -> None:
    target = tmp_path / "cef.tar.bz2"
    if existing:
        target.write_bytes(b"original archive")
    expected = b"complete archive"
    config = SimpleNamespace(download_url="https://example.test/cef", sha256=hashlib.sha256(expected).hexdigest())

    response: BytesIO | MagicMock
    if outcome == "interrupted":
        response = MagicMock()
        response.__enter__.return_value.read.side_effect = [b"partial", ConnectionResetError("connection closed")]
    else:
        response = BytesIO(expected if outcome == "success" else b"wrong archive")
    monkeypatch.setattr(fetch_cef, "load_cef_build_config", Mock(return_value=config))
    monkeypatch.setattr(fetch_cef, "urlopen", Mock(return_value=response))
    result = fetch_cef.main(["--platform", "macos.arm64", "--output", str(target)])
    if outcome == "success":
        assert result == 0
        assert target.read_bytes() == expected
    else:
        assert result == 1
        assert (target.read_bytes() if target.exists() else None) == (b"original archive" if existing else None)
    assert set(tmp_path.iterdir()) == ({target} if target.exists() else set())
