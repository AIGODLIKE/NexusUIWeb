"""Preload snapshot, bounded preparation, and provider ownership contracts."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from typing import cast

import pytest

from nexus_web.build_scripts.generators.embedded_sources import generated_preload_manifest_text, local_app_ui_source
from nexus_web.identity import provider_build
from nexus_web.identity.build_validation import BUILD_RECORD, identity_text
from nexus_web.identity.preload import (
    LOCAL_PAGE_MIME_PATH,
    MAX_PRELOAD_ENTRIES,
    MAX_PRELOAD_MANIFEST_BYTES,
    MAX_PRELOAD_RESOURCE_BYTES,
    MAX_PRELOAD_TOTAL_BYTES,
    PRELOAD_MANIFEST_PATH,
    PreloadResourceError,
    parse_preload_manifest,
)
from nexus_web.provider import registry as provider_registry
from nexus_web.runtime import preload
from nexus_web.runtime.local_page_mime import validate_local_page_mime
from nexus_web.sharing import clear_owned_states, list_owned_state_metadata
from qa.tests._paths import REPO_ROOT


@pytest.fixture
def resource_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    manifest = parse_preload_manifest(generated_preload_manifest_text().encode("utf-8"))
    for entry in manifest.resources:
        resource = tmp_path / entry.path
        resource.parent.mkdir(parents=True, exist_ok=True)
        resource.write_bytes((REPO_ROOT / "nexus_web" / entry.path).read_bytes())
    record = tmp_path / BUILD_RECORD
    record.parent.mkdir(parents=True)
    record.write_text(identity_text(provider_build.frozen_identity()), encoding="utf-8", newline="\n")
    (tmp_path / PRELOAD_MANIFEST_PATH).write_text(generated_preload_manifest_text(), encoding="utf-8", newline="\n")
    monkeypatch.setattr(preload, "_FRAMEWORK_ROOT", tmp_path)
    monkeypatch.setattr(provider_build, "_FRAMEWORK_ROOT", tmp_path)
    monkeypatch.setattr(provider_build, "_FROZEN_PRELOAD", manifest)
    return tmp_path


def _metadata() -> dict[str, object]:
    return cast(dict[str, object], json.loads(generated_preload_manifest_text()))


def test_generated_preload_metadata_matches_the_only_source() -> None:
    text = generated_preload_manifest_text()
    assert generated_preload_manifest_text() == text
    manifest = parse_preload_manifest(text.encode("utf-8"))
    source = local_app_ui_source().encode("utf-8")
    assert manifest.resources[0].sha256 == hashlib.sha256(source).hexdigest()
    assert len(manifest.resources) == 5
    assert manifest.total_bytes == sum(entry.byte_length for entry in manifest.resources)
    for entry in manifest.resources:
        content = (REPO_ROOT / "nexus_web" / entry.path).read_bytes()
        assert entry.byte_length == len(content)
        assert entry.sha256 == hashlib.sha256(content).hexdigest()
    assert not (REPO_ROOT / "nexus_web/cef/helper_src/webui_js/webui_receiver.js").exists()
    assert not (REPO_ROOT / "nexus_web/cef/helper_src/webui_js/local_app_interaction_defaults.js").exists()


def test_page_protocol_changes_both_framework_script_resources(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus_web.build_scripts.generators import embedded_sources

    before = (embedded_sources.webui_bridge_source(), embedded_sources.webui_interaction_source())
    monkeypatch.setattr(embedded_sources, "WEBUI_PROTOCOL_VERSION", 73, raising=False)
    after = (embedded_sources.webui_bridge_source(), embedded_sources.webui_interaction_source())
    for original, changed in zip(before, after, strict=True):
        assert original != changed
        assert "protocolVersion: 73" in changed


@pytest.mark.parametrize(
    "before,after",
    [
        ("local-page-mime 1", "local-page-mime 2"),
        ("mappings 37", "mappings 36"),
        ("mappings 37", "mappings 257"),
        ("mappings 37", "mappings 037"),
        ("js text/javascript", "HTML text/javascript"),
        ("js text/javascript", "HTML text/html"),
        ("js text/javascript", "../js text/javascript"),
        ("js text/javascript", "js text/javascript;charset=utf-8"),
        ("js text/javascript", "js */javascript"),
        ("utf8 text/*", "utf8 text/* TEXT/*"),
        ("utf8 text/*", "utf8 text/**"),
        ("utf8 text/*", "charset text/*"),
        ("utf8 text/*", "utf8 text/*\t"),
        ("fallback application/octet-stream", "fallback application/octet-stream\r"),
    ],
)
def test_invalid_mime_data_is_rejected_before_publication(
    resource_root: Path, monkeypatch: pytest.MonkeyPatch, before: str, after: str
) -> None:
    path = resource_root / LOCAL_PAGE_MIME_PATH
    original = path.read_bytes()
    content = original.replace(before.encode(), after.encode())
    assert content != original
    path.write_bytes(content)
    manifest = provider_build.frozen_preload_manifest()
    entries = tuple(
        replace(entry, byte_length=len(content), sha256=hashlib.sha256(content).hexdigest())
        if entry.path == LOCAL_PAGE_MIME_PATH
        else entry
        for entry in manifest.resources
    )
    monkeypatch.setattr(provider_build, "_FROZEN_PRELOAD", replace(manifest, resources=entries))
    with pytest.raises(PreloadResourceError, match="Restart Blender"):
        preload.prepare_preload_resources()
    assert not list_owned_state_metadata()


def test_mime_data_has_bounded_records_and_case_insensitive_suffixes() -> None:
    content = (REPO_ROOT / "nexus_web" / LOCAL_PAGE_MIME_PATH).read_bytes()
    assert len(content.decode().splitlines()[5:]) == 37
    validate_local_page_mime(content.replace(b"js text/javascript", b"JS TEXT/JAVASCRIPT"))
    for invalid in (content[:-1], content + b"\n", b"x" * (32 * 1024 + 1), content.replace(b"text/html", b"text/\xff")):
        with pytest.raises(PreloadResourceError):
            validate_local_page_mime(invalid)


def test_manifest_requires_mime_category_at_its_fixed_path() -> None:
    data = _metadata()
    entries = cast(list[dict[str, object]], data["resources"])
    mime = entries[-1]
    for changed in (dict(mime, format="javascript"), dict(mime, path="runtime/preload_resources/other.txt")):
        data["resources"] = [*entries[:-1], changed]
        with pytest.raises(PreloadResourceError):
            parse_preload_manifest(json.dumps(data).encode())
    data["resources"] = entries[:-1]
    with pytest.raises(PreloadResourceError, match="category"):
        parse_preload_manifest(json.dumps(data).encode())


@pytest.mark.parametrize("change", ["missing", "short", "long", "digest", "utf8"])
def test_first_prepare_rejects_changed_resources_without_publishing(resource_root: Path, change: str) -> None:
    path = resource_root / provider_build.frozen_preload_manifest().resources[0].path
    original = path.read_bytes()
    if change == "missing":
        path.unlink()
    else:
        data = {
            "short": original[:-1],
            "long": original + b" ",
            "digest": b" " + original[1:],
            "utf8": b"\xff" + original[1:],
        }[change]
        path.write_bytes(data)
    with pytest.raises(PreloadResourceError, match="Restart Blender"):
        preload.prepare_preload_resources()
    assert not list_owned_state_metadata()


def test_prepared_content_is_immutable_and_not_reread(resource_root: Path) -> None:
    first = preload.prepare_preload_resources()
    (resource_root / first.resources[0].entry.path).unlink()
    (resource_root / PRELOAD_MANIFEST_PATH).write_bytes(b"invalid new metadata")
    assert preload.prepare_preload_resources() is first
    assert first.resources[0].content == local_app_ui_source().encode("utf-8")
    with pytest.raises(FrozenInstanceError):
        first.__setattr__("resources", ())
    with pytest.raises(FrozenInstanceError):
        first.resources[0].__setattr__("content", b"changed")


@pytest.mark.parametrize("prepared", [False, True])
def test_python_only_build_update_rejects_even_unchanged_scripts(resource_root: Path, prepared: bool) -> None:
    if prepared:
        preload.prepare_preload_resources()
    original = provider_build.frozen_identity()
    updated = replace(original, generation=original.generation + 1, fingerprint="f" * 64)
    (resource_root / BUILD_RECORD).write_text(identity_text(updated), encoding="utf-8", newline="\n")
    assert provider_build.frozen_identity() == original
    with pytest.raises(PreloadResourceError, match="changed after import"):
        preload.prepare_preload_resources()


def test_oversized_identity_is_rejected_on_import_and_startup(resource_root: Path) -> None:
    record = resource_root / BUILD_RECORD
    record.write_bytes(record.read_bytes() + b"#" + b" " * 4096)
    snapshot = provider_build._freeze()
    assert isinstance(snapshot, str) and "byte limit" in snapshot
    with pytest.raises(PreloadResourceError, match="Restart Blender"):
        preload.prepare_preload_resources()
    assert not list_owned_state_metadata()


def test_failed_second_resource_does_not_publish_first(resource_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = provider_build.frozen_preload_manifest()
    missing = replace(first.resources[0], order=1, path="runtime/preload_resources/missing.js")
    monkeypatch.setattr(
        provider_build,
        "_FROZEN_PRELOAD",
        replace(first, resources=(*first.resources, missing), total_bytes=first.total_bytes * 2),
    )
    with pytest.raises(PreloadResourceError, match="Cannot read"):
        preload.prepare_preload_resources()
    assert not list_owned_state_metadata()


def test_only_current_owner_may_prepare_and_owner_exit_releases(resource_root: Path) -> None:
    first = preload.prepare_preload_resources()
    state = provider_registry._registry()
    state["active_owner_id"] = "another_copy"
    with pytest.raises(RuntimeError, match="another active provider"):
        preload.prepare_preload_resources()
    state.update(
        active_owner_id="nexus_web",
        transition_state="quiescing",
        transition_token="preload_test_exit",
        transition_old_owner_id="nexus_web",
    )
    assert clear_owned_states(owner_id="nexus_web", service_epoch=1, transition_token="preload_test_exit")
    assert not list_owned_state_metadata()
    state.update(transition_state="idle", service_epoch=2)
    assert preload.prepare_preload_resources() is not first


@pytest.mark.parametrize(
    "field,value",
    [("format_version", 1), ("format_version", True), ("total_bytes", 0), ("resources", []), ("unexpected", 1)],
)
def test_invalid_manifest_fields_are_rejected(field: str, value: object) -> None:
    data = _metadata()
    data[field] = value
    with pytest.raises(PreloadResourceError):
        parse_preload_manifest(json.dumps(data).encode())


@pytest.mark.parametrize(
    "field,value",
    [
        ("order", 1),
        ("order", False),
        ("path", "../outside.js"),
        ("path", "runtime/preload_resources/../outside.js"),
        ("path", "runtime/preload_resources/invalid\x00.js"),
        ("format", "unknown"),
        ("byte_length", True),
        ("byte_length", MAX_PRELOAD_RESOURCE_BYTES + 1),
        ("sha256", "1234"),
    ],
)
def test_invalid_manifest_entries_are_rejected(field: str, value: object) -> None:
    data = _metadata()
    entries = cast(list[dict[str, object]], data["resources"])
    entries[0][field] = value
    with pytest.raises(PreloadResourceError):
        parse_preload_manifest(json.dumps(data).encode())


@pytest.mark.parametrize("failure", ["count", "total", "duplicate", "order"])
def test_manifest_aggregate_bounds_and_order(failure: str) -> None:
    data = _metadata()
    entries = cast(list[dict[str, object]], data["resources"])
    entry = entries[0]
    mime_entry = next(item for item in entries if item["format"] == "local-page-mime")
    count = MAX_PRELOAD_ENTRIES + 1 if failure == "count" else 3
    length = MAX_PRELOAD_RESOURCE_BYTES if failure == "total" else cast(int, entry["byte_length"])
    resources = [
        dict(entry, order=index, path=f"runtime/preload_resources/item{index}.js", byte_length=length)
        for index in range(count - 1)
    ]
    resources.append(dict(mime_entry, order=count - 1))
    if failure == "duplicate":
        resources[1]["path"] = resources[0]["path"]
    if failure == "order":
        resources.reverse()
    total = sum(cast(int, resource["byte_length"]) for resource in resources)
    data.update(resources=resources, total_bytes=total)
    if failure == "total":
        assert total > MAX_PRELOAD_TOTAL_BYTES
    with pytest.raises(PreloadResourceError):
        parse_preload_manifest(json.dumps(data).encode())


@pytest.mark.parametrize(
    "data",
    [b"{}" * MAX_PRELOAD_MANIFEST_BYTES, b"\xff", b'{"resources":[],"resources":[]}'],
    ids=["oversize", "invalid-utf8", "duplicate-fields"],
)
def test_manifest_byte_and_encoding_bounds(data: bytes) -> None:
    with pytest.raises(PreloadResourceError):
        parse_preload_manifest(data)


def test_root_import_freezes_only_metadata_without_runtime_or_native_loading() -> None:
    script = """
import ctypes
import io
from pathlib import Path
import sys
original_open = Path.open
class BoundedMetadata(io.BytesIO):
    def read(self, size=-1):
        assert 0 < size <= 16 * 1024 + 1, 'unbounded root metadata read'
        return super().read(size)
def guarded_open(path, *args, **kwargs):
    assert '/runtime/preload_resources/' not in path.as_posix()
    if path.name in ('_provider_build.py', 'preload_resources.json'):
        with original_open(path, *args, **kwargs) as source:
            return BoundedMetadata(source.read())
    return original_open(path, *args, **kwargs)
def forbidden_load(*args, **kwargs):
    raise AssertionError('native library loaded during root import')
Path.open = guarded_open
ctypes.CDLL = forbidden_load
import nexus_web
from nexus_web.identity.provider_build import frozen_preload_manifest
assert frozen_preload_manifest().resources
assert 'nexus_web.runtime.preload' not in sys.modules
assert 'nexus_web.runtime.manager' not in sys.modules
"""
    result = subprocess.run([sys.executable, "-B", "-c", script], cwd=REPO_ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
