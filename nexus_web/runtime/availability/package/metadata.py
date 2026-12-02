"""Shared Web runtime package metadata."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Final, cast

from .file_operations import sha256_file

# protocol version negotiated between the Python host and the helper process;
# must match the value embedded in the runtime identity card and the helper binary.
CURRENT_WEB_PROTOCOL: Final = 35
DEBUG_RUNTIME_VERSION: Final = "debug-candidate"
# Windows retains its independent release and package-input representation.
RUNTIME_RELEASE_VERSION: Final = "0.2.18"
MACOS_RUNTIME_RELEASE_VERSION: Final = "0.2.20"
RUNTIME_RELEASE_FILENAME: Final = "nexus_runtime_release.json"
_RELEASE_VERSION_RE: Final = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


def release_version_key(value: str) -> tuple[int, int, int]:
    """Compare component releases without conflating them with framework versions."""
    match = _RELEASE_VERSION_RE.fullmatch(value) if len(value) <= 64 else None
    if match is None:
        raise ValueError("runtime release version must be X.Y.Z")
    return int(match[1]), int(match[2]), int(match[3])


def parse_runtime_release(text: str) -> str:
    raw: object = json.loads(text)
    if not isinstance(raw, dict):
        raise ValueError("invalid runtime release metadata")
    payload = cast(dict[str, object], raw)
    if set(payload) != {"schema_version", "version"}:
        raise ValueError("invalid runtime release metadata")
    if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
        raise ValueError("unsupported runtime release metadata")
    version = payload["version"]
    if not isinstance(version, str):
        raise ValueError("invalid runtime release version")
    release_version_key(version)
    return version


def runtime_release_relative_path(platform: str) -> Path:
    if platform == "macos":
        return Path("Contents", "Resources", RUNTIME_RELEASE_FILENAME)
    return Path(RUNTIME_RELEASE_FILENAME)


def read_runtime_release(package_root: Path, platform: str) -> str | None:
    """Read installed metadata without hashing native payloads on the hot path."""
    path = package_root / runtime_release_relative_path(platform)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    return parse_runtime_release(text)


def write_runtime_release(package_root: Path, platform: str) -> Path:
    version = MACOS_RUNTIME_RELEASE_VERSION if platform == "macos" else RUNTIME_RELEASE_VERSION
    release_version_key(version)
    path = package_root / runtime_release_relative_path(platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "version": version}) + "\n", encoding="utf-8")
    return path


def validate_runtime_release(package_root: Path, platform: str, hashes: Mapping[str, str], *, deep: bool) -> None:
    relative = runtime_release_relative_path(platform)
    version = read_runtime_release(package_root, platform)
    expected = hashes.get(relative.as_posix())
    if version is None and expected is None:
        return
    if version is None or expected is None:
        raise ValueError("runtime release metadata is missing or not covered by package integrity")
    if deep and sha256_file(package_root / relative) != expected:
        raise ValueError("runtime release metadata hash mismatch")


__all__ = [
    "CURRENT_WEB_PROTOCOL",
    "DEBUG_RUNTIME_VERSION",
]
