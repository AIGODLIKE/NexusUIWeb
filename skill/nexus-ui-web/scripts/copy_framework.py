#!/usr/bin/env python3
"""Copy manifest-approved Nexus UI Web framework files into a prepared add-on.

The destination add-on must contain a manifest whose ``nexus_web/`` file list
matches the Skill template and must not already contain ``nexus_web``.  This
supports both a new add-on created from the template and a small retrofit whose
existing manifest has received only that framework path segment.  Only the
explicit file list is copied, so caches and local build artifacts cannot leak
into the add-on.

Usage:
  python3 copy_framework.py --source /path/to/nexus_web --target /path/to/add-on
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path


def _json_out(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _manifest_framework_paths(manifest: Path) -> tuple[str, ...]:
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    raw_paths = data.get("build", {}).get("paths", ())
    if not isinstance(raw_paths, list):
        raise ValueError(f"Manifest is missing [build].paths: {manifest}")
    framework_paths = tuple(value for value in raw_paths if isinstance(value, str) and value.startswith("nexus_web/"))
    if not framework_paths:
        raise ValueError(f"Manifest contains no nexus_web/ files: {manifest}")
    if len(framework_paths) != len(set(framework_paths)):
        raise ValueError(f"Manifest contains duplicate nexus_web/ files: {manifest}")
    for value in framework_paths:
        relative = Path(value).relative_to("nexus_web")
        if not relative.parts or ".." in relative.parts or value.endswith("/"):
            raise ValueError(f"The framework manifest may contain only explicit files: {value}")
    return framework_paths


def _validate_manifest_alignment(target_manifest: Path, template_manifest: Path) -> tuple[str, ...]:
    expected = _manifest_framework_paths(template_manifest)
    actual = _manifest_framework_paths(target_manifest)
    if set(actual) != set(expected):
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        raise ValueError(
            f"The target add-on's framework manifest does not match the Skill template; "
            f"{len(missing)} missing, {len(extra)} extra."
        )
    return expected


def _copy_framework(source: Path, target_root: Path, paths: tuple[str, ...]) -> dict:
    destination = target_root / "nexus_web"
    if destination.exists():
        raise FileExistsError(f"The target already exists; refusing to overwrite: {destination}")

    source_root = source.resolve(strict=True)
    validation_path = source_root / "identity" / "build_validation.py"
    spec = importlib.util.spec_from_file_location("_nexus_build_validation", validation_path)
    if spec is None or spec.loader is None:
        raise ValueError(
            "The source is missing the standalone build-identity validator; use a framework copy with generated "
            "identity."
        )
    validator = importlib.util.module_from_spec(spec)
    previous_validator = sys.modules.get(spec.name)
    sys.modules[spec.name] = validator
    try:
        # Loading source directly avoids reading or writing bytecode in the source tree.
        exec(compile(validation_path.read_bytes(), str(validation_path), "exec"), validator.__dict__)
    finally:
        if previous_validator is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = previous_validator
    frozen_paths = validator.checked_paths(value.removeprefix("nexus_web/") for value in paths)
    identity = validator.check_delivery(source_root, frozen_paths)
    source_files: list[tuple[Path, Path]] = []
    for value in frozen_paths:
        relative = Path(value)
        source_file = source_root / relative
        resolved = source_file.resolve(strict=True)
        if not resolved.is_relative_to(source_root) or not resolved.is_file():
            raise ValueError(
                f"The framework source is not a regular file or escapes the source directory: {source_file}"
            )
        source_files.append((resolved, relative))

    temporary = Path(tempfile.mkdtemp(prefix=".nexus-web-copy-", dir=target_root))
    try:
        for source_file, relative in source_files:
            destination_file = temporary / relative
            destination_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_file, destination_file)

        validator.check_delivery(temporary, frozen_paths, expected=identity, exact_files=True)
        total_bytes = sum(path.stat().st_size for path in temporary.rglob("*") if path.is_file())
        if destination.exists():
            raise FileExistsError(f"The target already exists; refusing to overwrite: {destination}")
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)

    return {
        "source": str(source_root),
        "destination": str(destination),
        "files": len(source_files),
        "bytes": total_bytes,
        "exact_manifest_match": True,
        "content_verified": True,
        "release_version": identity.release_version,
        "generation": identity.generation,
        "content_sha256": identity.fingerprint,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", required=True)
    args = parser.parse_args(argv[1:])

    source = Path(args.source).expanduser()
    target_root = Path(args.target).expanduser().resolve(strict=True)
    if source.name != "nexus_web" or not (source / "__init__.py").is_file():
        raise ValueError("--source must point to a valid nexus_web/ directory.")
    if not target_root.is_dir():
        raise ValueError("--target must point to an add-on directory with a prepared compatible manifest.")

    target_manifest = target_root / "blender_manifest.toml"
    template_manifest = Path(__file__).resolve().parents[1] / "assets" / "plugin-template" / "blender_manifest.toml"
    paths = _validate_manifest_alignment(target_manifest, template_manifest)
    result = _copy_framework(source, target_root, paths)
    _json_out({"schema": 1, "tool": "nexus-web-copy-framework", "ok": True, **result})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:
        _json_out(
            {
                "schema": 1,
                "tool": "nexus-web-copy-framework",
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
        )
        sys.exit(2)
