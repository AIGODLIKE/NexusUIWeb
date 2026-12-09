"""Small, offline upstream inputs for runtime packaging fixtures."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from nexus_web.build_scripts._shared import runtime_licenses
from nexus_web.build_scripts.windows import runtime_components
from nexus_web.runtime.availability.package.file_operations import sha256_file


@pytest.fixture
def runtime_source_archives(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = tmp_path_factory.mktemp("runtime-upstream")
    sources: dict[str, tuple[str, str]] = {}
    for name in (
        "cef-macos.tar.gz",
        "cef-windows.tar.gz",
        "ffmpeg.tar.gz",
        "cef154.tar.gz",
        "ffmpeg154.tar.gz",
        "godwinmix.tar.gz",
    ):
        archive = cache / name
        archive.write_bytes(name.encode())
        sources[name] = (name, sha256_file(archive))
    monkeypatch.setattr(runtime_licenses, "_FFMPEG_ARCHIVE", sources["ffmpeg.tar.gz"])
    monkeypatch.setattr(
        runtime_licenses,
        "_GODWINMIX_ARCHIVES",
        tuple(sources[name] for name in ("cef154.tar.gz", "ffmpeg154.tar.gz", "godwinmix.tar.gz")),
    )
    monkeypatch.setattr(
        runtime_licenses,
        "_CEF_ARCHIVES",
        {platform: sources[f"cef-{platform}.tar.gz"] for platform in ("macos", "windows")},
    )
    validate = runtime_licenses.third_party_archives

    def fixture_archives(directory: Path, platform: str, *, godwinmix: bool = True) -> tuple[Path, ...]:
        return validate(
            cache if directory.parts[-2:] == ("CEF", "upstream") else directory, platform, godwinmix=godwinmix
        )

    monkeypatch.setattr(runtime_licenses, "third_party_archives", fixture_archives)


@pytest.fixture
def windows_component_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin miniature SDK payloads while retaining the production inventory and notice checks."""
    original = runtime_components.WINDOWS_COMPONENT_MANIFEST_SOURCE
    original_bytes = original.read_bytes()
    inventory = json.loads(original_bytes)
    for record in inventory["components"]:
        data = record["package_path"].encode("utf-8")
        record.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    miniature = tmp_path / "fixture-components.json"
    miniature.write_text(json.dumps(inventory), encoding="utf-8")
    load = runtime_components._load_manifest

    def fixture_manifest(path: Path) -> Mapping[str, object]:
        return load(miniature if path.name == original.name and path.read_bytes() == original_bytes else path)

    monkeypatch.setattr(runtime_components, "_load_manifest", fixture_manifest)
