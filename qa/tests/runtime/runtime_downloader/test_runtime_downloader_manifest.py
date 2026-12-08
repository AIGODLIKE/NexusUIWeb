from __future__ import annotations

import json
import runpy
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web.contracts import platform as platform_module
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime_downloader import artifact_download as artifact_download_module
from nexus_web.runtime_downloader import download_cache as download_cache_module
from nexus_web.runtime_downloader import model
from nexus_web.runtime_downloader import transfer as transfer_module
from nexus_web.runtime_downloader.download_cache import (
    PartMetadata,
    read_part_metadata,
    write_part_metadata,
)
from nexus_web.runtime_downloader.transfer import (
    DEFAULT_MANIFEST_URL,
    TransferError,
    TransferHooks,
    fetch_manifest,
    parse_manifest_text,
    select_artifact,
)
from nexus_web.runtime_downloader.update_model import parse_identity_fields
from qa.tests.runtime.runtime_downloader._transfer_fixtures import (
    _artifact,
    _hooks,
    _identity,
    _manifest_text,
    _script,
    _ScriptedHTTPServer,
    _server_url,
)
from qa.tests.runtime.runtime_downloader._transfer_fixtures import http_server as http_server


def test_manifest_selects_single_exact_compatibility_match() -> None:
    matching = _artifact()
    other_platform = _artifact(
        artifact_id="nexus-runtime-windows-x64-0.1.0",
        platform="windows",
        arch="x64",
        url="https://packages.test/windows-x64.zip",
        sha256="b" * 64,
    )
    manifest = parse_manifest_text(_manifest_text(other_platform, matching))

    selected = select_artifact(manifest, _identity())

    assert selected == matching


def test_manifest_rejects_duplicate_compat_key_even_across_source_versions() -> None:
    first = _artifact(nexus_web_ui_version="0.1.0")
    second = _artifact(artifact_id="nexus-runtime-macos-arm64-0.0.9", nexus_web_ui_version="0.0.9")

    with pytest.raises(TransferError, match="duplicate"):
        parse_manifest_text(_manifest_text(first, second))


def test_manifest_rejects_duplicate_artifact_url_across_compatibility_streams() -> None:
    first = _artifact()
    second = _artifact(
        artifact_id="nexus-runtime-windows-x64-0.1.0",
        platform="windows",
        arch="x64",
        url=first.url,
        sha256="b" * 64,
    )

    with pytest.raises(TransferError, match="duplicate"):
        parse_manifest_text(_manifest_text(first, second))


def test_manifest_rejects_duplicate_artifact_hash_across_compatibility_streams() -> None:
    first = _artifact()
    second = _artifact(
        artifact_id="nexus-runtime-windows-x64-0.1.0",
        platform="windows",
        arch="x64",
        url="https://packages.test/windows-x64.zip",
        sha256=first.sha256,
    )

    with pytest.raises(TransferError, match="duplicate"):
        parse_manifest_text(_manifest_text(first, second))


def test_manifest_selection_ignores_source_version_order() -> None:
    older_only = _artifact(artifact_id="nexus-runtime-macos-arm64-0.0.1", nexus_web_ui_version="0.0.1")
    manifest = parse_manifest_text(_manifest_text(older_only))

    assert select_artifact(manifest, _identity()) == older_only

    with pytest.raises(TransferError) as excinfo:
        select_artifact(manifest, model.RuntimeCompatibilityIdentity("windows", "x64", "cef-1", "chr-1", 12, 1))
    assert excinfo.value.code is model.ErrorCode.NO_PACKAGE


def test_flat_identity_parser_ignores_unrelated_fields_and_keeps_exact_identity() -> None:
    payload: dict[str, object] = {
        "schema_version": 2,
        "artifact_id": "runtime-1",
        "platform": "macos",
        "arch": "arm64",
        "cef_version": "cef-1",
        "chromium_version": "chr-1",
        "web_protocol": CURRENT_WEB_PROTOCOL,
        "bridge_abi": 1,
        "unrelated": "preserved by the owning schema",
    }

    identity = parse_identity_fields(payload, error=ValueError)

    assert identity == _identity()


@pytest.mark.parametrize("durable", (False, True))
def test_part_metadata_uses_shared_atomic_writer_without_changing_flat_schema(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    durable: bool,
) -> None:
    calls: list[tuple[Path, str, bool]] = []
    metadata = PartMetadata(
        artifact_id="runtime-1",
        url="https://packages.test/runtime.zip",
        sha256="a" * 64,
        size_bytes=100,
        downloaded_bytes=40,
        etag='"etag"',
        last_modified=None,
        source_key="source-key",
        runtime_revision=3,
        nexus_web_ui_version="0.1.0",
        identity=_identity(),
    )

    def record_atomic_write(path: Path, text: str, *, durable: bool) -> None:
        calls.append((path, text, durable))

    monkeypatch.setattr(download_cache_module, "write_json_text_atomic", record_atomic_write)

    path = tmp_path / "artifact.part.json"
    write_part_metadata(path, metadata, durable=durable)

    assert len(calls) == 1
    written_path, text, written_durable = calls[0]
    assert written_path == path
    assert written_durable is durable
    assert json.loads(text) == {
        "schema_version": 2,
        "artifact_id": metadata.artifact_id,
        "url": metadata.url,
        "sha256": metadata.sha256,
        "size_bytes": metadata.size_bytes,
        "downloaded_bytes": metadata.downloaded_bytes,
        "etag": metadata.etag,
        "last_modified": metadata.last_modified,
        "source_key": metadata.source_key,
        "platform": metadata.identity.platform,
        "arch": metadata.identity.arch,
        "cef_version": metadata.identity.cef_version,
        "chromium_version": metadata.identity.chromium_version,
        "web_protocol": metadata.identity.web_protocol,
        "bridge_abi": metadata.identity.bridge_abi,
        "runtime_revision": metadata.runtime_revision,
        "nexus_web_ui_version": metadata.nexus_web_ui_version,
    }


def test_part_metadata_flat_identity_round_trips(tmp_path: Path) -> None:
    metadata = PartMetadata(
        artifact_id="runtime-1",
        url="https://packages.test/runtime.zip",
        sha256="a" * 64,
        size_bytes=100,
        downloaded_bytes=40,
        etag=None,
        last_modified=None,
        source_key="source-key",
        runtime_revision=3,
        nexus_web_ui_version="0.1.0",
        identity=_identity(),
    )
    path = tmp_path / "artifact.part.json"

    write_part_metadata(path, metadata, durable=False)

    assert read_part_metadata(path) == metadata


@pytest.mark.parametrize(
    "payload",
    (
        pytest.param(b"\xff\xfe\xfa", id="invalid-utf8"),
        pytest.param(b"{", id="malformed-json"),
        pytest.param(("[" * 2000 + "]" * 2000).encode("ascii"), id="excessive-json-nesting"),
        pytest.param(b"9" * 5000, id="oversized-json-integer"),
    ),
)
def test_part_metadata_rejects_unreadable_json(payload: bytes, tmp_path: Path) -> None:
    path = tmp_path / "artifact.part.json"
    path.write_bytes(payload)

    assert read_part_metadata(path) is None


def test_part_metadata_rejects_oversized_file(tmp_path: Path) -> None:
    path = tmp_path / "artifact.part.json"
    path.write_bytes(b" " * (download_cache_module._PART_METADATA_MAX_BYTES + 1))

    assert read_part_metadata(path) is None


def test_artifact_hash_uses_shared_hash_with_verify_control_callback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    stages: list[model.WorkStage] = []
    expected = "a" * 64

    def fake_sha256_file(path: Path, *, check_control: Callable[[], None] | None = None) -> str:
        assert path == tmp_path / "runtime.zip"
        assert check_control is not None
        check_control()
        return expected

    monkeypatch.setattr(artifact_download_module, "sha256_file", fake_sha256_file)
    hooks = TransferHooks(
        check_control=stages.append,
        report_stage=lambda _stage: None,
        report_progress=lambda _downloaded, _total, _speed: None,
        report_lock_wait=lambda: None,
        sleep=lambda _seconds: None,
        monotonic=time.monotonic,
    )

    assert artifact_download_module._hash_matches(tmp_path / "runtime.zip", expected, hooks)
    assert stages == [model.WorkStage.VERIFY]


def test_manifest_strict_rejections() -> None:
    valid = _manifest_text(_artifact())
    payload = json.loads(valid)

    with pytest.raises(TransferError, match="schema_version"):
        parse_manifest_text(json.dumps(dict(payload, schema_version=4)))
    with pytest.raises(TransferError, match="schema_version.*integer"):
        parse_manifest_text(json.dumps(dict(payload, schema_version=True)))
    with pytest.raises(TransferError, match="unknown fields"):
        parse_manifest_text(json.dumps(dict(payload, extra=1)))
    with pytest.raises(TransferError, match="duplicate JSON key"):
        parse_manifest_text('{"schema_version": 1, "schema_version": 1, "packages": []}')
    with pytest.raises(TransferError, match="not valid JSON"):
        parse_manifest_text("{broken")
    with pytest.raises(TransferError, match="root must be an object"):
        parse_manifest_text("[1]")

    entry = payload["packages"][0]
    with pytest.raises(TransferError, match="incomplete"):
        parse_manifest_text(
            json.dumps({"schema_version": 2, "packages": [{k: v for k, v in entry.items() if k != "runtime_revision"}]})
        )
    for mutated, match in (
        (dict(entry, artifact_id="bad id"), "artifact_id"),
        (dict(entry, url="http://packages.test/x.zip"), "HTTPS"),
        (dict(entry, url="ftp://packages.test/x.zip"), "HTTPS"),
        (dict(entry, size_bytes=0), "positive"),
        (dict(entry, size_bytes=1.5), "integer"),
        (dict(entry, size_bytes=True), "integer"),
        (dict(entry, unpacked_size_bytes=-2), "positive"),
        (dict(entry, sha256="ab12"), "64 hex"),
        (dict(entry, web_protocol=0), "positive"),
        (dict(entry, runtime_revision=0), "positive"),
        (dict(entry, nexus_web_ui_version="x" * 65), "1-64"),
        (dict(entry, unknown_field=1), "unknown fields"),
    ):
        with pytest.raises(TransferError, match=match):
            parse_manifest_text(json.dumps({"schema_version": 2, "packages": [mutated]}))

    many = [dict(entry, artifact_id=f"artifact-{index}") for index in range(65)]
    with pytest.raises(TransferError, match="at most 64"):
        parse_manifest_text(json.dumps({"schema_version": 2, "packages": many}))

    with pytest.raises(TransferError, match="duplicate"):
        parse_manifest_text(_manifest_text(_artifact(), _artifact()))


@pytest.mark.parametrize(
    "text",
    (
        pytest.param('{"schema_version":' + "9" * 4301 + ',"packages":[]}', id="oversized-integer"),
        pytest.param(
            # CPython versions impose different nesting limits in their JSON decoders.
            '{"schema_version":2,"packages":' + "[" * 10_000 + "0" + "]" * 10_000 + "}",
            id="excessive-nesting",
        ),
    ),
)
def test_manifest_rejects_json_decoder_resource_limits(text: str) -> None:
    with pytest.raises(TransferError, match="not valid JSON") as excinfo:
        parse_manifest_text(text)
    assert excinfo.value.code is model.ErrorCode.NO_PACKAGE


def test_manifest_integer_range_is_bounded_for_downstream_consumers() -> None:
    payload = json.loads(_manifest_text(_artifact()))
    entry = payload["packages"][0]
    entry["size_bytes"] = transfer_module._TRANSFER_INTEGER_MAX

    manifest = parse_manifest_text(json.dumps(payload))
    assert manifest.packages[0].size_bytes == transfer_module._TRANSFER_INTEGER_MAX

    entry["size_bytes"] += 1
    with pytest.raises(TransferError, match="signed 64-bit range") as excinfo:
        parse_manifest_text(json.dumps(payload))
    assert excinfo.value.code is model.ErrorCode.NO_PACKAGE


def test_legacy_manifest_maps_artifacts_to_revision_zero() -> None:
    manifest = parse_manifest_text(_manifest_text(_artifact(runtime_revision=99), schema_version=1))

    assert manifest.schema_version == 1
    assert manifest.packages[0].runtime_revision == 0


@pytest.mark.parametrize("url", (DEFAULT_MANIFEST_URL, "https://packages.test/custom.json"))
@pytest.mark.parametrize("status", (200, 403, 404))
def test_manifest_uses_only_selected_endpoint(monkeypatch: pytest.MonkeyPatch, url: str, status: int) -> None:
    calls: list[str] = []

    def fetch_text(requested: str, _hooks: TransferHooks) -> str:
        calls.append(requested)
        if status != 200:
            raise TransferError(model.ErrorCode.NETWORK, f"HTTP {status}", http_status=status)
        return json.dumps(transfer_module.manifest_payload(transfer_module.RuntimeManifest(3, (_artifact(),))))

    monkeypatch.setattr(transfer_module, "_fetch_manifest_text", fetch_text)
    if status == 200:
        assert fetch_manifest(url, _hooks()).schema_version == 3
    else:
        with pytest.raises(TransferError, match=f"HTTP {status}") as excinfo:
            fetch_manifest(url, _hooks())
        assert excinfo.value.http_status == status
    assert calls == [url]


@pytest.mark.parametrize(
    ("macos", "base_url"),
    [
        (True, "https://acggit-addon.oss-cn-beijing.aliyuncs.com/nexusui"),
        (False, "https://acggit-addon.oss-cn-beijing.aliyuncs.com/nexusui"),
    ],
)
def test_resolve_manifest_url_prefers_environment_override(
    monkeypatch: pytest.MonkeyPatch, macos: bool, base_url: str
) -> None:
    monkeypatch.setattr(platform_module, "is_macos", lambda: macos)
    candidate = runpy.run_path(str(transfer_module.__file__), run_name=transfer_module.__name__)
    env_name = "NEXUS_WEB_UI_RUNTIME_MANIFEST_URL"
    assert candidate["resolve_manifest_url"]({}) == f"{base_url}/v3/current.json"
    assert (
        candidate["resolve_manifest_url"]({env_name: "http://127.0.0.1:9000/manifest.json"})
        == "http://127.0.0.1:9000/manifest.json"
    )


def test_fetch_manifest_over_loopback_and_selects_package(http_server: _ScriptedHTTPServer) -> None:
    script = _script(http_server)
    artifact = _artifact(url=_server_url(http_server, "/runtime.zip"))
    script.manifest_text = _manifest_text(artifact)

    manifest = fetch_manifest(_server_url(http_server, "/manifest.json"), _hooks())

    selected = select_artifact(manifest, _identity())
    assert selected == artifact


def test_fetch_manifest_rejects_oversized_manifest(http_server: _ScriptedHTTPServer) -> None:
    script = _script(http_server)
    artifact = _artifact(artifact_id="a" * 90, url=_server_url(http_server, "/runtime.zip"))
    script.manifest_text = _manifest_text(*([artifact] * 60))

    with pytest.raises(TransferError) as excinfo:
        fetch_manifest(_server_url(http_server, "/manifest.json"), _hooks())
    assert excinfo.value.code is model.ErrorCode.INVALID_MANIFEST


def test_fetch_manifest_rejects_non_200_success_response(http_server: _ScriptedHTTPServer) -> None:
    script = _script(http_server)
    script.statuses = [206]

    with pytest.raises(TransferError) as excinfo:
        fetch_manifest(_server_url(http_server, "/manifest.json"), _hooks())
    assert excinfo.value.code is model.ErrorCode.NETWORK


def test_component_manifest_preserves_legacy_projection() -> None:
    from dataclasses import replace

    from nexus_web.runtime_downloader.transfer import RuntimeManifest, manifest_payload

    artifact = replace(_artifact(), runtime_release_version="0.2.1")
    current = RuntimeManifest(3, (artifact,))
    assert parse_manifest_text(json.dumps(manifest_payload(current))).packages == (artifact,)
    old = manifest_payload(current, schema_version=2)
    assert parse_manifest_text(json.dumps(old)).packages == (replace(artifact, runtime_release_version=None),)
    payload = json.loads(json.dumps(manifest_payload(current)))
    for invalid in ("0.2.1-rc.1", "01.2.3", 1, "0.2"):
        payload["packages"][0]["runtime_release_version"] = invalid
        with pytest.raises(TransferError):
            parse_manifest_text(json.dumps(payload))


def test_consumer_uses_interface_but_legacy_request_keeps_exact_build() -> None:
    from nexus_web.runtime_downloader.update_model import runtime_requirement

    original = _artifact()
    changed = replace(
        original,
        artifact_id="updated-sdk",
        url="https://packages.test/new.zip",
        sha256="a" * 64,
        cef_version="cef-2",
        chromium_version="chr-2",
    )
    requirement = runtime_requirement(_identity())
    manifest = parse_manifest_text(_manifest_text(changed))
    assert select_artifact(manifest, requirement) == changed
    with pytest.raises(TransferError) as legacy:
        select_artifact(manifest, _identity())
    assert legacy.value.code is model.ErrorCode.INCOMPATIBLE
    with pytest.raises(TransferError) as ambiguous:
        select_artifact(parse_manifest_text(_manifest_text(original, changed)), requirement)
    assert ambiguous.value.code is model.ErrorCode.INVALID_MANIFEST
    for mismatch in (replace(requirement, web_protocol=99), replace(requirement, bridge_abi=99)):
        with pytest.raises(TransferError) as incompatible:
            select_artifact(manifest, mismatch)
        assert incompatible.value.code is model.ErrorCode.INCOMPATIBLE
    with pytest.raises(TransferError) as missing:
        select_artifact(manifest, replace(requirement, arch="other"))
    assert missing.value.code is model.ErrorCode.NO_PACKAGE
