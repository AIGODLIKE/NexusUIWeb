"""Small, offline upstream inputs for runtime packaging fixtures."""

from pathlib import Path

import pytest

from nexus_web.build_scripts._shared import runtime_licenses
from nexus_web.runtime.availability.package.file_operations import sha256_file


@pytest.fixture
def runtime_source_archives(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = tmp_path_factory.mktemp("runtime-upstream")
    sources: dict[str, tuple[str, str]] = {}
    for name in ("cef-macos.tar.gz", "cef-windows.tar.gz", "ffmpeg.tar.gz"):
        archive = cache / name
        archive.write_bytes(name.encode())
        sources[name] = (name, sha256_file(archive))
    monkeypatch.setattr(runtime_licenses, "_FFMPEG_ARCHIVE", sources["ffmpeg.tar.gz"])
    monkeypatch.setattr(
        runtime_licenses,
        "_CEF_ARCHIVES",
        {platform: sources[f"cef-{platform}.tar.gz"] for platform in ("macos", "windows")},
    )
    validate = runtime_licenses.third_party_archives

    def fixture_archives(directory: Path, platform: str) -> tuple[Path, ...]:
        return validate(cache if directory.parts[-2:] == ("CEF", "upstream") else directory, platform)

    monkeypatch.setattr(runtime_licenses, "third_party_archives", fixture_archives)
