from __future__ import annotations

import json
import os
import runpy
import shutil
import subprocess
import sys
import tomllib
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Callable, cast

import pytest

from nexus_web.build_scripts.delivery import build_package
from nexus_web.build_scripts.generators.provider_build import check_build, generate_build
from nexus_web.build_scripts.generators.provider_history import history_baselines
from nexus_web.build_scripts.generators.release_version import write_release_version
from nexus_web.identity.build_validation import (
    BUILD_RECORD,
    BuildIdentityError,
    check_delivery,
    check_delivery_reader,
    content_fingerprint,
    framework_paths,
    identity_text,
    parse_identity,
)
from qa.tests._paths import REPO_ROOT


def _git(root: Path, *args: str, data: str | None = None) -> str:
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="fixture",
        GIT_AUTHOR_EMAIL="fixture@invalid",
        GIT_COMMITTER_NAME="fixture",
        GIT_COMMITTER_EMAIL="fixture@invalid",
    )
    output = subprocess.check_output(
        ["git", "-C", str(root), *args],
        input=None if data is None else data.encode("utf-8"),
        env=env,
    )
    return output.decode("utf-8").strip()


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def _commit(root: Path, *parents: str) -> str:
    # Synthetic histories only, without a staging index or commits in the workspace.
    def tree(directory: Path) -> str:
        entries: list[str] = []
        for path in sorted(directory.iterdir()):
            if path.name == ".git":
                continue
            if path.is_dir():
                entries.append(f"040000 tree {tree(path)}\t{path.name}\n")
            else:
                blob = _git(root, "hash-object", "-w", str(path))
                entries.append(f"100644 blob {blob}\t{path.name}\n")
        return _git(root, "mktree", data="".join(entries))

    commit = _git(
        root, "commit-tree", tree(root), *(arg for parent in parents for arg in ("-p", parent)), data="fixture\n"
    )
    _git(root, "update-ref", "HEAD", commit)
    return commit


@pytest.fixture
def source_tree(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    _git(root, "init", "-q")
    files = {
        "__init__.py": b"# framework\n",
        "provider/registry.py": b"_COMPATIBILITY_GENERATION = 2\n",
        "payload.py": b"VALUE = 1\n",
        "page.js": b"const value = 1;\n",
        "config.json": b'{"value":1}\n',
        "bundles/macos/arm64/bridge.json": b'{"abi":1}\n',
        "bundles/macos/arm64/bridge.dylib": b"\x00\x01binary\r\n",
        "bundles/windows/x64/bridge.dll": b"\x00\x02binary\r\n",
        "identity/build_validation.py": (REPO_ROOT / "nexus_web/identity/build_validation.py").read_bytes(),
    }
    for relative, data in files.items():
        path = root / "nexus_web" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    paths = [*files, BUILD_RECORD, "identity/_release_version.py"]
    _write_text(
        root / "blender_manifest.toml",
        'version = "0.1.1"\n[build]\npaths = [\n' + "".join(f'"nexus_web/{path}",\n' for path in paths) + "]\n",
    )
    write_release_version(repo_root=root)
    _commit(root)
    return root


def test_initial_generation_noop_and_history_reporting(source_tree: Path) -> None:
    identity = generate_build(source_tree)
    assert identity.generation == 3  # Fixed migration boundary, not today's production number.
    path = source_tree / "nexus_web" / BUILD_RECORD
    before = path.stat().st_mtime_ns
    assert generate_build(source_tree) == identity
    assert path.stat().st_mtime_ns == before
    checked, commits = check_build(source_tree)
    assert checked == identity and commits


def test_manifest_uses_utf8_with_a_legacy_default_encoding(source_tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = source_tree / "blender_manifest.toml"
    _write_text(manifest, "# UTF-8 manifest: 中文说明\n" + manifest.read_text(encoding="utf-8"))
    read_text = Path.read_text

    def legacy_read_text(path: Path, encoding: str | None = None, errors: str | None = None) -> str:
        return read_text(path, encoding=encoding or "ascii", errors=errors)

    monkeypatch.setattr(Path, "read_text", legacy_read_text)
    identity = generate_build(source_tree)
    assert check_build(source_tree)[0] == identity


@pytest.mark.parametrize(
    "relative",
    [
        "payload.py",
        "page.js",
        "config.json",
        "bundles/macos/arm64/bridge.json",
        "bundles/macos/arm64/bridge.dylib",
        "bundles/windows/x64/bridge.dll",
    ],
)
def test_every_delivered_kind_requires_new_identity(source_tree: Path, relative: str) -> None:
    identity = generate_build(source_tree)
    source = source_tree / "nexus_web" / relative
    source.write_bytes(source.read_bytes() + b"changed\n")
    with pytest.raises(BuildIdentityError, match="Stale"):
        check_build(source_tree)
    assert generate_build(source_tree).generation == identity.generation + 1


def test_paths_and_raw_lf_bytes_are_part_of_identity(source_tree: Path) -> None:
    identity = generate_build(source_tree)
    root = source_tree / "nexus_web"
    paths = framework_paths(tomllib.loads((source_tree / "blender_manifest.toml").read_text()))

    def read(path: str) -> bytes:
        return (root / path).read_bytes()

    (root / "renamed.py").write_bytes((root / "payload.py").read_bytes())
    renamed = tuple("renamed.py" if path == "payload.py" else path for path in paths)
    assert content_fingerprint(renamed, read) != identity.fingerprint
    assert content_fingerprint((*paths, "renamed.py"), read) != identity.fingerprint
    assert content_fingerprint(tuple(path for path in paths if path != "payload.py"), read) != identity.fingerprint
    (root / "payload.py").write_bytes(b"VALUE = 1\r\n")
    with pytest.raises(BuildIdentityError, match="LF"):
        content_fingerprint(paths, read)


def test_committed_rewrite_is_compared_with_parent_and_repaired_by_new_number(source_tree: Path) -> None:
    identity = generate_build(source_tree)
    parent = _git(source_tree, "rev-parse", "HEAD")
    accepted = _commit(source_tree, parent)
    _write_text(source_tree / "nexus_web/payload.py", "VALUE = 2\n")
    legitimate = generate_build(source_tree)
    rewritten = replace(legitimate, generation=identity.generation)
    _write_text(source_tree / "nexus_web" / BUILD_RECORD, identity_text(rewritten))
    _commit(source_tree, accepted)
    with pytest.raises(BuildIdentityError, match="Same generation"):
        check_build(source_tree)
    fixed = generate_build(source_tree)
    assert fixed.generation == legitimate.generation
    assert check_build(source_tree, (accepted,))[0] == fixed


def test_merge_checks_every_parent_and_explicit_baselines(source_tree: Path) -> None:
    initial = _git(source_tree, "rev-parse", "HEAD")
    identity = generate_build(source_tree)
    first = _commit(source_tree, initial)
    _write_text(source_tree / "nexus_web/payload.py", "VALUE = 2\n")
    newer = generate_build(source_tree)
    other = _commit(source_tree, initial)
    merge = _commit(source_tree, first, other)
    baselines = history_baselines(source_tree, (first,))
    assert {value.commit for value in baselines} == {merge, first, other}
    assert newer.generation > identity.generation
    assert check_build(source_tree)[0] == newer
    # A collision against another accepted branch requires max+1 even if local content is current.
    conflicting = replace(newer, fingerprint="b" * 64)
    _write_text(source_tree / "nexus_web" / BUILD_RECORD, identity_text(conflicting))
    conflict_commit = _commit(source_tree, first)
    _git(source_tree, "update-ref", "HEAD", merge)
    _write_text(source_tree / "nexus_web" / BUILD_RECORD, identity_text(newer))
    assert generate_build(source_tree, (conflict_commit,)).generation == newer.generation + 1


def test_deleted_record_shallow_history_and_missing_reference_never_initialize(source_tree: Path) -> None:
    generate_build(source_tree)
    accepted = _commit(source_tree, _git(source_tree, "rev-parse", "HEAD"))
    record = source_tree / "nexus_web" / BUILD_RECORD
    data = record.read_bytes()
    record.unlink()
    with pytest.raises(BuildIdentityError, match="missing"):
        generate_build(source_tree)
    _commit(source_tree, accepted)
    with pytest.raises(BuildIdentityError, match="deleted"):
        generate_build(source_tree)
    record.write_bytes(data)
    with pytest.raises(BuildIdentityError):
        generate_build(source_tree, ("nonexistent-accepted-baseline",))
    _write_text(source_tree / ".git/shallow", _git(source_tree, "rev-parse", "HEAD") + "\n")
    with pytest.raises(BuildIdentityError, match="Shallow"):
        generate_build(source_tree)


def test_source_archive_only_checks_bytes_and_never_numbers(source_tree: Path, tmp_path: Path) -> None:
    generate_build(source_tree)
    archive = tmp_path / "archive"
    shutil.copytree(source_tree, archive, ignore=shutil.ignore_patterns(".git"))
    assert check_build(archive)[1] == ()
    with pytest.raises(BuildIdentityError, match="Git"):
        generate_build(archive)


def test_broken_git_metadata_cannot_be_reported_as_a_source_archive(source_tree: Path, tmp_path: Path) -> None:
    generate_build(source_tree)
    broken = tmp_path / "broken-checkout"
    shutil.copytree(source_tree, broken, ignore=shutil.ignore_patterns(".git"))
    _write_text(broken / ".git", "gitdir: missing-worktree-metadata\n")
    with pytest.raises(BuildIdentityError, match="Git"):
        check_build(broken)


def test_generation_and_release_rollback_are_rejected(source_tree: Path) -> None:
    identity = generate_build(source_tree)
    _commit(source_tree, _git(source_tree, "rev-parse", "HEAD"))
    _write_text(source_tree / "nexus_web/payload.py", "VALUE = 2\n")
    newer = generate_build(source_tree)
    _commit(source_tree, _git(source_tree, "rev-parse", "HEAD"))
    record = source_tree / "nexus_web" / BUILD_RECORD
    _write_text(record, identity_text(replace(newer, generation=identity.generation)))
    with pytest.raises(BuildIdentityError, match="generation rollback"):
        check_build(source_tree)
    assert generate_build(source_tree).generation == newer.generation + 1
    manifest = source_tree / "blender_manifest.toml"
    _write_text(manifest, manifest.read_text().replace('version = "0.1.1"', 'version = "0.1.0"'))
    write_release_version(repo_root=source_tree)
    with pytest.raises(BuildIdentityError, match="rolled-back"):
        generate_build(source_tree)


def test_runtime_identity_is_frozen_at_import(source_tree: Path) -> None:
    generate_build(source_tree)
    package = source_tree / "nexus_web"
    (package / "identity/provider_build.py").write_bytes(
        (REPO_ROOT / "nexus_web/identity/provider_build.py").read_bytes()
    )
    (package / "identity/preload.py").write_bytes((REPO_ROOT / "nexus_web/identity/preload.py").read_bytes())
    (package / "identity/preload_resources.json").write_bytes(
        (REPO_ROOT / "nexus_web/identity/preload_resources.json").read_bytes()
    )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from pathlib import Path; "
            "from nexus_web.identity.provider_build import frozen_identity, frozen_preload_manifest; "
            "identity = frozen_identity(); metadata = frozen_preload_manifest(); "
            "Path('nexus_web/identity/_provider_build.py').write_text('broken'); "
            "Path('nexus_web/identity/preload_resources.json').write_text('broken'); "
            "assert frozen_identity() == identity; assert frozen_preload_manifest() is metadata",
        ],
        cwd=source_tree,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "bad_path",
    ["../escape.py", "/absolute.py", "nexus_web/../escape.py", "nexus_web//payload.py", "nexus_web/./payload.py"],
)
def test_manifest_paths_cannot_escape_or_alias(bad_path: str) -> None:
    with pytest.raises(BuildIdentityError):
        framework_paths(
            {"build": {"paths": ["nexus_web/" + BUILD_RECORD, "nexus_web/identity/_release_version.py", bad_path]}}
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("FORMAT_VERSION", True),
        ("FORMAT_VERSION", 99),
        ("COMPATIBILITY_GENERATION", True),
        ("CONTENT_SHA256", "f" * 12),
        ("RELEASE_VERSION", "1.0"),
        pytest.param("RELEASE_VERSION", "9" * 5000 + ".0.0", id="oversized-release"),
    ],
)
def test_identity_record_rejects_invalid_fixed_literals(source_tree: Path, field: str, value: object) -> None:
    identity = generate_build(source_tree)
    text = identity_text(identity)
    altered = "\n".join(f"{field} = {value!r}" if line.startswith(field + " =") else line for line in text.splitlines())
    with pytest.raises(BuildIdentityError):
        parse_identity(altered.encode())


def test_delivery_is_independent_of_location_order_and_host_plugin_version(source_tree: Path, tmp_path: Path) -> None:
    identity = generate_build(source_tree)
    root = source_tree / "nexus_web"
    paths = framework_paths(tomllib.loads((source_tree / "blender_manifest.toml").read_text()))
    copied = tmp_path / "unrelated-plugin/nexus_web"
    shutil.copytree(root, copied)
    _write_text(copied.parent / "blender_manifest.toml", 'version="9.0.0"\n')
    assert check_delivery(copied, reversed(paths), expected=identity, exact_files=True) == identity
    output = tmp_path / "out.zip"
    with zipfile.ZipFile(output, "w") as archive:
        for path in reversed(paths):
            archive.write(root / path, path)
    with zipfile.ZipFile(output) as archive:
        assert check_delivery_reader(paths, archive.read, expected=identity) == identity


@pytest.mark.parametrize("changed_part", ["identity", "release", "non_framework_paths"])
def test_zip_checks_frozen_identity_and_preserves_existing_outputs(
    source_tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed_part: str
) -> None:
    generate_build(source_tree)
    monkeypatch.setattr(build_package, "_REPO_ROOT", source_tree)
    monkeypatch.setattr(build_package, "websdk_outputs_are_current", lambda: True)
    manifest = tomllib.loads((source_tree / "blender_manifest.toml").read_text())
    original = zipfile.ZipFile.write
    changed = False

    def write(
        archive: zipfile.ZipFile,
        filename: str | os.PathLike[str],
        arcname: str | None = None,
        compress_type: int | None = None,
        compresslevel: int | None = None,
    ) -> None:
        nonlocal changed
        if not changed:
            changed = True
            if changed_part == "identity":
                _write_text(source_tree / "nexus_web/payload.py", "VALUE = 8\n")
                generate_build(source_tree)
            elif changed_part == "release":
                manifest_path = source_tree / "blender_manifest.toml"
                _write_text(
                    manifest_path,
                    manifest_path.read_text().replace('version = "0.1.1"', 'version = "9.0.0"'),
                )
            else:
                manifest_path = source_tree / "blender_manifest.toml"
                _write_text(manifest_path, manifest_path.read_text().replace("paths = [", 'paths = ["extra.txt",'))
        original(archive, filename, arcname, compress_type, compresslevel)

    monkeypatch.setattr(zipfile.ZipFile, "write", write)
    output = tmp_path / "extension.zip"
    with pytest.raises(BuildIdentityError, match="changed during delivery"):
        build_package._write_extension_zip(output, manifest=manifest)
    assert not output.exists()
    assert not list(tmp_path.glob(".nexus-extension-*"))
    output.write_bytes(b"existing delivery")
    with pytest.raises(build_package.PackageBuildError, match="overwrite"):
        build_package._write_extension_zip(output, manifest=manifest)
    assert output.read_bytes() == b"existing delivery"


@pytest.mark.parametrize("host", ["win32", "darwin"])
@pytest.mark.parametrize("tampered", [False, True])
def test_extension_bridge_proof_is_portable_but_still_checks_content(
    source_tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str, tampered: bool
) -> None:
    from nexus_web.build_scripts.macos import bridge_delivery
    from nexus_web.native.abi import expected_bridge_filename

    relative = "nexus_web/bundles/macos/arm64/"
    names = ("bridge.json", "bridge.build-proof.json", expected_bridge_filename("macos", "arm64"))
    for name in names:
        shutil.copy2(REPO_ROOT / relative / name, source_tree / relative / name)
    proof_path = source_tree / relative / "bridge.build-proof.json"
    if tampered:
        proof = json.loads(proof_path.read_text())
        proof["sha256"] = "0" * 64
        proof_path.write_text(json.dumps(proof))
    manifest_path = source_tree / "blender_manifest.toml"
    manifest_path.write_text(
        manifest_path.read_text().replace(
            "paths = [", "paths = [" + "".join(f'"{relative}{name}",' for name in names[1:])
        )
    )
    generate_build(source_tree)
    signatures: list[Path] = []

    def verify_signature(bridge: Path, _signer: str) -> None:
        if host != "darwin":
            raise OSError("codesign is unavailable on this host")
        signatures.append(bridge)

    monkeypatch.setattr(bridge_delivery, "verify_signed_code", verify_signature)
    monkeypatch.setattr(build_package, "_REPO_ROOT", source_tree)
    monkeypatch.setattr(build_package, "websdk_outputs_are_current", lambda: True)
    manifest = tomllib.loads(manifest_path.read_text())
    output = tmp_path / "extension.zip"
    with monkeypatch.context() as host_patch:
        host_patch.setattr(sys, "platform", host)
        if tampered:
            with pytest.raises(ValueError, match="actual Mac library"):
                build_package._write_extension_zip(output, manifest=manifest)
            assert not output.exists()
        else:
            build_package._write_extension_zip(output, manifest=manifest)
    if not tampered:
        with zipfile.ZipFile(output) as archive:
            assert archive.read(relative + "bridge.build-proof.json") == proof_path.read_bytes()
        assert len(signatures) == (1 if host == "darwin" else 0)


def test_copy_checks_frozen_identity_without_importing_framework(
    source_tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_text(
        source_tree / "nexus_web/__init__.py", "raise AssertionError('copy must not import source framework')\n"
    )
    identity = generate_build(source_tree)
    module = runpy.run_path(str(REPO_ROOT / "skill/nexus-ui-web/scripts/copy_framework.py"))
    copy = cast(Callable[[Path, Path, tuple[str, ...]], dict[str, object]], module["_copy_framework"])
    paths = tuple(
        "nexus_web/" + path
        for path in framework_paths(tomllib.loads((source_tree / "blender_manifest.toml").read_text()))
    )
    target = tmp_path / "target"
    target.mkdir()
    package = source_tree / "nexus_web"
    source_files = {path.relative_to(package): path.read_bytes() for path in package.rglob("*") if path.is_file()}
    previous_validator = sys.modules.get("_nexus_build_validation")
    result = copy(source_tree / "nexus_web", target, paths)
    assert result["content_sha256"] == identity.fingerprint
    assert sys.modules.get("_nexus_build_validation") is previous_validator
    assert {
        path.relative_to(package): path.read_bytes() for path in package.rglob("*") if path.is_file()
    } == source_files
    original = shutil.copy2
    changed = False

    def copy_file(src: str | os.PathLike[str], dst: str | os.PathLike[str], *, follow_symlinks: bool = True) -> str:
        nonlocal changed
        if not changed:
            changed = True
            _write_text(source_tree / "nexus_web/payload.py", "VALUE = 7\n")
            generate_build(source_tree)
        return original(src, os.fspath(dst), follow_symlinks=follow_symlinks)

    monkeypatch.setattr(shutil, "copy2", copy_file)
    second = tmp_path / "second"
    second.mkdir()
    with pytest.raises(RuntimeError, match="changed during delivery"):
        copy(source_tree / "nexus_web", second, paths)
    assert not list(second.iterdir())
    assert sys.modules.get("_nexus_build_validation") is previous_validator


def test_copy_manifest_alignment_compares_file_sets_not_order(tmp_path: Path) -> None:
    module = runpy.run_path(str(REPO_ROOT / "skill/nexus-ui-web/scripts/copy_framework.py"))
    align = cast(Callable[[Path, Path], tuple[str, ...]], module["_validate_manifest_alignment"])
    paths = ("nexus_web/" + BUILD_RECORD, "nexus_web/identity/_release_version.py")
    template = tmp_path / "template.toml"
    target = tmp_path / "target.toml"
    _write_text(template, "[build]\npaths = " + str(list(paths)))
    _write_text(target, "[build]\npaths = " + str(list(reversed(paths))))
    assert align(target, template) == paths


def test_real_framework_copy_delivers_and_binds_preload_resources(tmp_path: Path) -> None:
    from nexus_web.identity.preload import PRELOAD_MANIFEST_PATH, parse_preload_manifest

    source = REPO_ROOT / "nexus_web"
    paths = framework_paths(tomllib.loads((REPO_ROOT / "blender_manifest.toml").read_text(encoding="utf-8")))
    manifest = parse_preload_manifest((source / PRELOAD_MANIFEST_PATH).read_bytes())
    resource_paths = (PRELOAD_MANIFEST_PATH, *(entry.path for entry in manifest.resources))
    assert set(resource_paths) <= set(paths)
    module = runpy.run_path(str(REPO_ROOT / "skill/nexus-ui-web/scripts/copy_framework.py"))
    copy = cast(Callable[[Path, Path, tuple[str, ...]], dict[str, object]], module["_copy_framework"])
    copy(source, tmp_path, tuple("nexus_web/" + path for path in paths))
    copied = tmp_path / "nexus_web"
    for path in resource_paths:
        original = (source / path).read_bytes()
        assert (copied / path).read_bytes() == original
        (copied / path).write_bytes(original + b" ")
        with pytest.raises(BuildIdentityError, match="Stale"):
            check_delivery(copied, paths)
        (copied / path).write_bytes(original)


@pytest.mark.parametrize("alias", ["nexus_web/./payload.py", "nexus_web//payload.py"])
def test_copy_rejects_noncanonical_paths_before_normalizing(source_tree: Path, tmp_path: Path, alias: str) -> None:
    generate_build(source_tree)
    module = runpy.run_path(str(REPO_ROOT / "skill/nexus-ui-web/scripts/copy_framework.py"))
    copy = cast(Callable[[Path, Path, tuple[str, ...]], dict[str, object]], module["_copy_framework"])
    paths = tuple(
        alias if path == "payload.py" else "nexus_web/" + path
        for path in framework_paths(tomllib.loads((source_tree / "blender_manifest.toml").read_text()))
    )
    target = tmp_path / "target"
    target.mkdir()
    with pytest.raises(RuntimeError, match="Non-canonical"):
        copy(source_tree / "nexus_web", target, paths)
    assert not list(target.iterdir())
