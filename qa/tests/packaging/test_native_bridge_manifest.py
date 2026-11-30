from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from nexus_web.native.abi import (
    BRIDGE_MANIFEST_FILENAME,
    BridgeManifestError,
    load_bridge_manifest,
    parse_bridge_manifest_payload,
    supported_bridge_abi,
)
from qa.tests._paths import REPO_ROOT


@pytest.mark.parametrize("platform_name,arch", [("macos", "arm64"), ("windows", "x64")])
def test_real_ready_bridge_manifests_match_bundle_files(platform_name: str, arch: str) -> None:
    bundles_root = REPO_ROOT / "nexus_web" / "bundles"
    manifest_path = bundles_root / platform_name / arch / BRIDGE_MANIFEST_FILENAME
    assert manifest_path.is_file(), "expected a tracked bridge manifest for each supported platform"
    bundle_root = manifest_path.parent
    manifest = load_bridge_manifest(manifest_path)
    if manifest.status != "ready":
        return

    bridge_path = bundle_root / manifest.bridge_filename
    assert bridge_path.is_file()
    assert manifest.bridge_abi == supported_bridge_abi(manifest.platform, manifest.arch)
    assert manifest.sha256 == hashlib.sha256(bridge_path.read_bytes()).hexdigest()


def test_ready_bridge_manifest_seals_platform_abi_and_hash() -> None:
    payload: dict[str, object] = {
        "schema_version": 1,
        "status": "ready",
        "platform": "windows",
        "arch": "x64",
        "bridge_filename": "nexus_web_bridge_windows_x64.dll",
        "bridge_abi": 10,
        "sha256": "a" * 64,
    }

    manifest = parse_bridge_manifest_payload(payload)

    assert manifest.platform == "windows"
    assert manifest.arch == "x64"
    assert manifest.bridge_filename == "nexus_web_bridge_windows_x64.dll"
    # Literal, not supported_bridge_abi(...): the parser already enforces equality,
    # so re-deriving it here would tautologically pass. Pin the payload value so
    # a parser that silently dropped or rewrote it would fail.
    assert manifest.bridge_abi == 10
    assert manifest.sha256 == "a" * 64


def test_placeholder_bridge_manifest_cannot_claim_ready_metadata() -> None:
    payload: dict[str, object] = {
        "schema_version": 1,
        "status": "placeholder",
        "platform": "macos",
        "arch": "arm64",
        "bridge_filename": "libnexus_web_bridge_macos_arm64.dylib",
        "bridge_abi": None,
        "sha256": None,
    }

    manifest = parse_bridge_manifest_payload(payload)
    assert manifest.bridge_abi is None
    assert manifest.sha256 is None

    payload["bridge_abi"] = 1
    with pytest.raises(BridgeManifestError, match="placeholder bridge manifest must not declare bridge_abi"):
        parse_bridge_manifest_payload(payload)


def test_bridge_manifest_rejects_invalid_platform_abi_hash_and_duplicates(tmp_path: Path) -> None:
    bad_hash_payload: dict[str, object] = {
        "schema_version": 1,
        "status": "ready",
        "platform": "windows",
        "arch": "x64",
        "bridge_filename": "nexus_web_bridge_windows_x64.dll",
        "bridge_abi": 10,
        "sha256": "not-a-sha",
    }
    bad_abi_payload = {**bad_hash_payload, "bridge_abi": 2, "sha256": "a" * 64}
    unsupported_platform_payload = {**bad_hash_payload, "platform": "linux", "arch": "x64", "sha256": "a" * 64}
    duplicate_manifest = tmp_path / BRIDGE_MANIFEST_FILENAME
    duplicate_manifest.write_text(
        '{"schema_version":1,"schema_version":1,"status":"placeholder"}\n',
        encoding="utf-8",
    )

    with pytest.raises(BridgeManifestError, match="64-character hex sha256"):
        parse_bridge_manifest_payload(bad_hash_payload)
    with pytest.raises(BridgeManifestError, match="requires bridge_abi"):
        parse_bridge_manifest_payload(bad_abi_payload)
    with pytest.raises(BridgeManifestError, match="platform/arch is unsupported"):
        parse_bridge_manifest_payload(unsupported_platform_payload)
    with pytest.raises(BridgeManifestError, match="duplicate field"):
        load_bridge_manifest(duplicate_manifest)


def test_bridge_manifest_reports_missing_and_bad_manifest_file(tmp_path: Path) -> None:
    missing_manifest = tmp_path / "missing.json"
    bad_manifest = tmp_path / BRIDGE_MANIFEST_FILENAME
    bad_manifest.write_text("{", encoding="utf-8")

    with pytest.raises(BridgeManifestError, match="bridge manifest cannot be read"):
        load_bridge_manifest(missing_manifest)
    with pytest.raises(BridgeManifestError, match="bridge manifest cannot be read"):
        load_bridge_manifest(bad_manifest)
