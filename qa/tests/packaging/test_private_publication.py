"""Exercise the optional maintainer tools against an in-memory object store."""

from __future__ import annotations

import hashlib
import importlib
import json
import sys
import zipfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, cast

import pytest

from nexus_web.build_scripts._shared import runtime_inputs
from nexus_web.cef.version_config import load_cef_build_config
from nexus_web.native.abi import supported_bridge_abi
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime_downloader.transfer import RemoteArtifact, RuntimeManifest, manifest_payload

_PRIVATE = Path(__file__).resolve().parents[3] / "发布维护"
if not (_PRIVATE / "manage.py").is_file():
    pytest.skip("Private maintainer tools are not distributed with source archives.", allow_module_level=True)
_IMPORT_PATH = sys.path[:]
_DONT_WRITE_BYTECODE = sys.dont_write_bytecode
sys.path.insert(0, str(_PRIVATE))
try:
    _publication = importlib.import_module("publication")
    _formal = importlib.import_module("public_release")
    _records = importlib.import_module("artifact_records")
    _privacy = importlib.import_module("package_privacy")
    _release = importlib.import_module("release")
    _manage = importlib.import_module("manage")
    _service = importlib.import_module("service")
finally:
    sys.path[:] = _IMPORT_PATH
    sys.dont_write_bytecode = _DONT_WRITE_BYTECODE

_BUILD = {"version": "0.2.0", "generation": 26, "sha256": "a" * 64}
_BASE = "https://packages.test/runtime"
_CHECK_NATIVE_GENERATED = runtime_inputs.assert_windows_native_generated_sources_current


@dataclass(frozen=True)
class _Asset:
    path: str
    size: int
    modified: str


@dataclass(frozen=True)
class _Response:
    status: int
    headers: dict[str, str]
    size: int
    sha256: str
    body: bytes


@dataclass(frozen=True)
class _Settings:
    api_base: str = "https://admin.test"
    public_base: str = _BASE


class _Store:
    def __init__(self) -> None:
        self.settings = _Settings()
        self.files: dict[str, bytes] = {}
        self.modified: dict[str, str] = {}
        self.writes: list[str] = []
        self.deletes: list[str] = []
        self.full_reads: list[str] = []
        self.reads: list[str] = []
        self.fail_upload: str | None = None
        self.fail_delete: str | None = None

    def put(self, path: str, data: bytes) -> None:
        self.files[path] = data
        self.modified[path] = str(int(self.modified.get(path, "0")) + 1)

    def require_private_record_writes(self) -> None:
        """In-memory records are private to the current test."""

    def reserve_check(self, size: int) -> None:
        assert size < 1024**3

    def url(self, path: str) -> str:
        return f"{_BASE}/{path}"

    def path_from_url(self, url: str) -> str:
        assert url.startswith(_BASE + "/")
        return url[len(_BASE) + 1 :]

    def listing(self, path: str = "") -> tuple[list[_Asset], list[str]]:
        return (
            [
                _Asset(name, len(data), self.modified[name])
                for name, data in self.files.items()
                if name.startswith(path + "/")
            ],
            [],
        )

    def find(self, path: str) -> _Asset | None:
        return _Asset(path, len(self.files[path]), self.modified[path]) if path in self.files else None

    def read_file(self, path: str, *, limit: int, public: bool = False, capture: bool = False) -> _Response:
        self.reads.append(path)
        data = self.files.get(path, b"")
        assert len(data) <= limit
        if path.endswith(".zip"):
            self.full_reads.append(path)
        return _Response(200 if path in self.files else 404, {}, len(data), hashlib.sha256(data).hexdigest(), data)

    def request(
        self, method: str, url: str, *, auth: bool, headers: dict[str, str] | None = None, limit: int = 0
    ) -> _Response:
        assert not auth
        data = self.files[self.path_from_url(url)]
        if method == "HEAD":
            return _Response(200, {"content-length": str(len(data))}, 0, "", b"")
        assert headers is not None and headers["Range"].startswith("bytes=0-")
        count = int(headers["Range"].split("-")[-1]) + 1
        assert count <= limit
        part = data[:count]
        return _Response(
            206,
            {"content-range": f"bytes 0-{count - 1}/{len(data)}"},
            len(part),
            hashlib.sha256(part).hexdigest(),
            part,
        )

    def upload(self, path: str, source: Path) -> None:
        self.put(path, source.read_bytes())
        self.writes.append(path)
        if self.fail_upload == path:
            self.fail_upload = None
            raise RuntimeError("lost response after upload")

    def remote_facts(self, asset: _Asset) -> dict[str, Any]:
        self.full_reads.append(asset.path)
        data = self.files[asset.path]
        return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    def api(self, method: str, endpoint: str, *, data: dict[str, str]) -> dict[str, Any]:
        assert (method, endpoint) == ("POST", "/api/delete")
        path = data["path"]
        if self.fail_delete == path:
            self.fail_delete = None
            raise RuntimeError("delete interrupted")
        self.files.pop(path, None)
        self.deletes.append(path)
        return {}


def _artifact(platform: str, revision: int = 1, *, component: str = "0.2.1") -> tuple[RemoteArtifact, bytes]:
    arch = "arm64" if platform == "macos" else "x64"
    cef = load_cef_build_config(f"{platform}.{arch}")
    data = (f"{platform}:{revision}" * 200).encode()
    sha = hashlib.sha256(data).hexdigest()
    name = f"nexus-{platform}-{arch}-{sha[:24]}-r{revision}"
    return RemoteArtifact(
        artifact_id=name,
        platform=platform,
        arch=arch,
        cef_version=cef.cef_version,
        chromium_version=cef.chromium_version,
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=supported_bridge_abi(platform, arch),
        runtime_revision=revision,
        runtime_release_version=component,
        nexus_web_ui_version="0.2.0",
        url=f"{_BASE}/packages/{name}.zip",
        size_bytes=len(data),
        unpacked_size_bytes=len(data) * 2,
        sha256=sha,
    ), data


def _put_artifact(store: _Store, artifact: RemoteArtifact, data: bytes) -> None:
    store.put(store.path_from_url(artifact.url), data)


def _put_manifests(store: _Store, artifacts: tuple[RemoteArtifact, ...]) -> None:
    manifest = RuntimeManifest(3, artifacts)
    store.put("v3/current.json", _publication.json_bytes(manifest_payload(manifest)))


@pytest.fixture(autouse=True)
def source_identity(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for module in (_publication, _formal, _release):
        monkeypatch.setattr(module, "build_identity", lambda: dict(_BUILD))

    # Store transactions use synthetic package/source identities; generation has its own real-source regression.
    def accept_synthetic_source(_root: Path) -> None:
        return None

    monkeypatch.setattr(runtime_inputs, "assert_windows_native_generated_sources_current", accept_synthetic_source)
    from nexus_web.build_scripts.macos import build_inputs, build_proof
    from nexus_web.runtime.availability.package import macos_build_proof as proof_model
    from qa.tests.runtime._runtime_fixtures import _write_macos_app

    monkeypatch.setattr(build_inputs, "assert_macos_generated_sources_current", accept_synthetic_source)

    def accept_synthetic_inputs(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(build_proof, "validate_macos_proof_inputs", accept_synthetic_inputs)
    app = tmp_path / "proof-fixture" / "NexusWebUIRuntime.app"
    _write_macos_app(app, nexus_web_ui_version="0.2.0")
    native = proof_model.read_proof_object(proof_model.proof_path(app))
    native["config"] = "Release"
    native["build_id"] = proof_model.native_build_id(native)
    package = proof_model.read_proof_object(proof_model.proof_path(app, proof_model.PACKAGE_PROOF_FILENAME))
    package["native_build_id"] = native["build_id"]

    def synthetic_proof(_archive: Path) -> dict[str, Any]:
        return {"native": dict(native), "package": dict(package)}

    monkeypatch.setattr(_records, "_macos_proof_from_archive", synthetic_proof)


@pytest.fixture
def store(tmp_path: Path) -> _Store:
    result = _Store()
    artifacts: list[RemoteArtifact] = []
    for platform in ("macos", "windows"):
        artifact, data = _artifact(platform)
        _put_artifact(result, artifact, data)
        artifacts.append(artifact)
    _put_manifests(result, tuple(artifacts))
    # Current Mac records require native proof; only Windows can adopt legacy evidence.
    macos, data = _artifact("macos")
    archive = tmp_path / "accepted-macos.zip"
    archive.write_bytes(data)
    _records.save_native(result, macos, archive, dict(_BUILD), inputs=_records.runtime_inputs("macos"))
    result.writes.clear()
    return result


def _prepare(store: _Store, path: Path, *ids: str, initial: bool = False) -> dict[str, Any]:
    return cast(dict[str, Any], _formal.prepare(store, list(ids), path, accept_internal=initial))


def _publish(store: _Store, path: Path) -> dict[str, Any]:
    preview = _formal.publish(store, path, apply=False, expect_plan=None)
    return cast(dict[str, Any], _formal.publish(store, path, apply=True, expect_plan=preview["plan_id"]))


def _first_release(store: _Store, root: Path) -> None:
    plan = root / "first.json"
    macos, _ = _artifact("macos")
    record = _records.read(store, macos.artifact_id)
    record["inputs"] = _records.runtime_inputs("macos")
    store.put(_records.record_path(macos.artifact_id), _publication.json_bytes(record))
    _prepare(store, plan, initial=True)
    _publish(store, plan)
    store.writes.clear()
    store.deletes.clear()
    store.full_reads.clear()


def _stage_record(store: _Store, artifact: RemoteArtifact, data: bytes, root: Path) -> None:
    archive = root / f"{artifact.artifact_id}.zip"
    archive.write_bytes(data)
    _put_artifact(store, artifact, data)
    _records.save_native(store, artifact, archive, dict(_BUILD), inputs=_records.runtime_inputs(artifact.platform))


def test_first_release_adopts_explicitly_accepted_internal_packages_without_repeated_downloads(
    store: _Store, tmp_path: Path
) -> None:
    path = tmp_path / "plan.json"
    before = dict(store.files)
    with pytest.raises(_service.MaintenanceError, match="缺少自动确认记录"):
        _prepare(store, path)
    _prepare(store, path, initial=True)
    plan = json.loads(path.read_text())
    endpoints = {"v3/current.json"}
    assert set(plan["previous"]) == set(plan["candidates"]) == endpoints
    assert store.files == before
    result = _publish(store, path)
    assert result["published"] and result["cleanup_complete"]
    assert not result["full_public_download_verified"] and not store.full_reads
    record = _release.release_state(store)["record"]
    assert record["phase"] == "complete" and set(record["manifests"]) == endpoints
    assert _publish(store, path)["published"]
    assert {"current.json", "v2/current.json"}.isdisjoint(store.reads + store.writes + store.deletes)


def test_completed_release_with_retired_manifest_validates_only_live_v3(store: _Store, tmp_path: Path) -> None:
    _first_release(store, tmp_path)
    record = json.loads(store.files[_release.RELEASE_STATE])
    record["manifests"]["v2/current.json"] = "a" * 64
    store.put(_release.RELEASE_STATE, _publication.json_bytes(record))
    store.reads.clear()

    state = _release.release_state(store)
    snapshots, _ = _release.manifests(store)
    _release.check_release_manifests(snapshots, state)
    assert "v2/current.json" not in store.reads

    store.put("v3/current.json", store.files["v3/current.json"] + b" ")
    changed, _ = _release.manifests(store)
    with pytest.raises(_service.MaintenanceError, match="不一致"):
        _release.check_release_manifests(changed, state)


@pytest.mark.parametrize("platform", ("macos", "windows"))
def test_single_platform_update_keeps_other_package_and_cleans_only_replaced_artifact(
    store: _Store, tmp_path: Path, platform: str
) -> None:
    _first_release(store, tmp_path)
    other = "windows" if platform == "macos" else "macos"
    old, _ = _artifact(platform)
    unchanged, _ = _artifact(other)
    other_path = store.path_from_url(unchanged.url)
    other_bytes, other_modified = store.files[other_path], store.modified[other_path]
    fresh, data = _artifact(platform, 2, component="0.2.2")
    _stage_record(store, fresh, data, tmp_path)
    path = tmp_path / "update.json"
    _prepare(store, path, fresh.artifact_id)
    result = _publish(store, path)
    assert result["removed_packages"] == [store.path_from_url(old.url)]
    assert store.files[other_path] == other_bytes and store.modified[other_path] == other_modified
    assert _records.read(store, old.artifact_id) is None
    manifest = _publication.model(json.loads(store.files["v3/current.json"]))
    assert next(p for p in manifest.packages if p.platform == other) == unchanged
    assert set(store.full_reads) == {store.path_from_url(old.url)}


@pytest.mark.parametrize("failure", ("releases/current.json", "v3/current.json", "cleanup", "record_cleanup"))
def test_interrupted_cutover_resumes_original_plan(store: _Store, tmp_path: Path, failure: str) -> None:
    _first_release(store, tmp_path)
    fresh, data = _artifact("macos", 2, component="0.2.2")
    _stage_record(store, fresh, data, tmp_path)
    path = tmp_path / "update.json"
    _prepare(store, path, fresh.artifact_id)
    old, _ = _artifact("macos")
    if failure == "cleanup":
        store.fail_delete = store.path_from_url(old.url)
    elif failure == "record_cleanup":
        store.fail_delete = _records.record_path(old.artifact_id)
    else:
        store.fail_upload = failure
    with pytest.raises(RuntimeError, match="interrupted|lost response"):
        _publish(store, path)
    assert (store.path_from_url(old.url) in store.files) == (failure != "record_cleanup")
    with pytest.raises(_service.MaintenanceError, match="尚未完成"):
        _prepare(store, tmp_path / "other.json")
    assert _publish(store, path)["cleanup_complete"]


def test_replaced_remote_package_invalidates_saved_checks(store: _Store, tmp_path: Path) -> None:
    path = tmp_path / "plan.json"
    _prepare(store, path, initial=True)
    artifact, data = _artifact("windows")
    store.put(store.path_from_url(artifact.url), data)
    with pytest.raises(_service.MaintenanceError, match="变化或消失"):
        _publish(store, path)
    assert not store.writes


def test_other_writer_manifest_change_stops_without_deleting(store: _Store, tmp_path: Path) -> None:
    path = tmp_path / "plan.json"
    _prepare(store, path, initial=True)
    store.put("v3/current.json", store.files["v3/current.json"] + b" ")
    with pytest.raises(_service.MaintenanceError, match="其它操作"):
        _publish(store, path)
    assert not store.writes and not store.deletes


def test_current_source_change_invalidates_prepared_plan(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "plan.json"
    _prepare(store, path, initial=True)
    monkeypatch.setattr(_formal, "build_identity", lambda: _BUILD | {"sha256": "b" * 64})
    with pytest.raises(_service.MaintenanceError, match="源码已变化"):
        _publish(store, path)


def test_record_reuse_preserves_its_original_verification_source(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _first_release(store, tmp_path)
    for module in (_formal, _release):
        monkeypatch.setattr(module, "build_identity", lambda: _BUILD | {"version": "0.3.0", "sha256": "b" * 64})
    path = tmp_path / "next.json"
    _prepare(store, path)
    payload = json.loads(path.read_text())
    assert payload["build"]["version"] == "0.3.0"
    assert all(r["build"]["version"] == "0.2.0" for r in payload["records"])
    assert _publish(store, path)["published"]


def test_incompatible_other_platform_blocks_publication(store: _Store, tmp_path: Path) -> None:
    macos, _ = _artifact("macos")
    windows, _ = _artifact("windows")
    _put_manifests(store, (macos, replace(windows, web_protocol=CURRENT_WEB_PROTOCOL - 1)))
    with pytest.raises(_service.MaintenanceError, match="兼容要求"):
        _prepare(store, tmp_path / "plan.json", initial=True)
    assert not store.writes


def test_formal_source_rejects_internal_mode_and_bootstrap(store: _Store, tmp_path: Path) -> None:
    _first_release(store, tmp_path)
    with pytest.raises(_service.MaintenanceError, match="不能再使用内部"):
        _release.require_internal_source(store)
    with pytest.raises(_service.MaintenanceError, match="首次正式准备"):
        _prepare(store, tmp_path / "new.json", initial=True)


@pytest.mark.parametrize("path", ("releases", "releases/current.json", "releases/artifacts/pkg.json"))
def test_ordinary_file_operations_cannot_overwrite_release_records(path: str) -> None:
    with pytest.raises(_service.MaintenanceError, match="发布记录"):
        _release.protected(path, set())


def test_cli_selects_one_candidate_without_receipt_files() -> None:
    args = _manage.parser().parse_args(["prepare-public-release", "--candidate", "macos-next", "--output", "plan.json"])
    assert args.candidate == ["macos-next"] and not args.accept_internal
    assert not hasattr(args, "macos") and not hasattr(args, "windows")


def _local_plan(
    store: _Store, root: Path, monkeypatch: pytest.MonkeyPatch, channel: str, platform: str
) -> tuple[Path, RemoteArtifact, list[str]]:
    from nexus_web.runtime_downloader import platform_identity
    from nexus_web.runtime_downloader.update_model import compatibility_identity

    artifact, data = _artifact(platform, 2, component="0.2.2")
    archive = root / "local.zip"
    archive.write_bytes(data)
    facts = asdict(artifact)
    for name in ("artifact_id", "runtime_revision", "url"):
        facts.pop(name)

    def archive_facts(_path: Path) -> dict[str, Any]:
        return dict(facts)

    monkeypatch.setattr(_publication, "archive_facts", archive_facts)
    monkeypatch.setattr(platform_identity, "current_compatibility_identity", lambda: compatibility_identity(artifact))
    checks: list[str] = []

    def verify(_path: Path, value: RemoteArtifact) -> None:
        checks.append(value.artifact_id)

    for module in (_publication, _formal):
        monkeypatch.setattr(module, "_deep_verify", verify)
    path = root / "candidate.json"
    _publication.prepare_plan(store, archive, path, channel)
    return path, artifact, checks


@pytest.mark.parametrize("platform", ("macos", "windows"))
def test_internal_upload_automatically_saves_reusable_record(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    path, artifact, checks = _local_plan(store, tmp_path, monkeypatch, "internal", platform)
    preview = _publication.publish(store, path, apply=False, expect_plan=None)
    result = _publication.publish(store, path, apply=True, expect_plan=preview["plan_id"])
    assert result["published"] and result["cleanup_complete"]
    assert checks and _records.read(store, artifact.artifact_id)["verification"] == "native_upload"
    assert store.full_reads.count(store.path_from_url(artifact.url)) == 1
    assert not result["full_public_download_verified"]


def test_staging_saves_record_without_switching_and_retry_does_not_download_again(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, artifact, checks = _local_plan(store, tmp_path, monkeypatch, "public", "macos")
    before = store.files["v3/current.json"]
    preview = _formal.stage(store, path, apply=False, expect_plan=None)
    result = _formal.stage(store, path, apply=True, expect_plan=preview["plan_id"])
    assert result["staged"] and not result["published"]
    assert store.files["v3/current.json"] == before and not store.deletes
    reads, native_checks = len(store.full_reads), len(checks)
    assert _formal.stage(store, path, apply=True, expect_plan=preview["plan_id"])["staged"]
    assert len(store.full_reads) == reads and len(checks) == native_checks
    assert _records.read(store, artifact.artifact_id) is not None


def test_new_candidate_skips_revision_already_served_by_an_unselected_package(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan, first, _ = _local_plan(store, tmp_path, monkeypatch, "public", "macos")
    preview = _formal.stage(store, plan, apply=False, expect_plan=None)
    _formal.stage(store, plan, apply=True, expect_plan=preview["plan_id"])
    newer, data = _artifact("macos", first.runtime_revision + 1, component="0.2.3")
    archive = tmp_path / "next.zip"
    archive.write_bytes(data)
    facts = asdict(newer)
    for name in ("artifact_id", "runtime_revision", "url"):
        facts.pop(name)

    def archive_facts(_path: Path) -> dict[str, Any]:
        return facts

    monkeypatch.setattr(_publication, "archive_facts", archive_facts)
    prepared = _publication.prepare_plan(store, archive, tmp_path / "next.json", "public")
    assert prepared["artifact"]["runtime_revision"] == first.runtime_revision + 1


def test_corrupt_record_is_not_treated_as_absent(store: _Store, tmp_path: Path) -> None:
    artifact, _ = _artifact("windows")
    store.put(_records.record_path(artifact.artifact_id), b"{}")
    with pytest.raises(_service.MaintenanceError, match="格式不正确"):
        _prepare(store, tmp_path / "initial.json", initial=True)


def test_first_release_cannot_omit_windows(store: _Store, tmp_path: Path) -> None:
    macos, _ = _artifact("macos")
    _put_manifests(store, (macos,))
    with pytest.raises(_service.MaintenanceError, match="两个平台"):
        _prepare(store, tmp_path / "initial.json", initial=True)


def test_old_publication_cannot_rewrite_same_framework_version(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _first_release(store, tmp_path)
    monkeypatch.setattr(_formal, "build_identity", lambda: _BUILD | {"sha256": "b" * 64})
    with pytest.raises(_service.MaintenanceError, match="不能原地改写"):
        _prepare(store, tmp_path / "rewrite.json")


def test_changed_component_inputs_block_reusing_other_platform_record(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _first_release(store, tmp_path)

    def changed_inputs(platform: str) -> dict[str, str | int]:
        return {"schema_version": 1, "native": "f" * 64, "package": "a" * 64, "verification": "b" * 64}

    monkeypatch.setattr(_records, "runtime_inputs", changed_inputs)
    with pytest.raises(_service.MaintenanceError, match="原生源码输入已变化"):
        _prepare(store, tmp_path / "stale.json")
    assert not store.writes


def test_native_input_changes_are_scoped_by_existing_platform_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = (
        "nexus_web/cef/helper_src/macos/example.mm",
        "nexus_web/cef/helper_src/windows/runtime/example.cpp",
        "nexus_web/cef/helper_src/common/example.cc",
        "nexus_web/cef/packaging/licenses/NEXUS_UI_WEB_NOTICE.txt",
        "nexus_web/identity/_provider_build.py",
    )
    for name in paths:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("original\n")

    monkeypatch.setattr(_records, "REPO", tmp_path)
    before = {platform: _records.runtime_inputs(platform) for platform in ("macos", "windows")}
    (tmp_path / paths[0]).write_text("changed Mac native source\n")
    assert _records.runtime_inputs("macos") != before["macos"]
    assert _records.runtime_inputs("windows") == before["windows"]
    (tmp_path / paths[4]).write_text("new framework identity\n")
    assert _records.runtime_inputs("windows") == before["windows"]
    (tmp_path / paths[2]).write_text("changed shared source\n")
    assert _records.runtime_inputs("windows") != before["windows"]


@pytest.mark.parametrize("channel", ("internal", "public"))
def test_candidate_cannot_bless_changed_packaging_inputs(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, channel: str
) -> None:
    path, artifact, _ = _local_plan(store, tmp_path, monkeypatch, channel, "macos")
    current_inputs = _records.runtime_inputs

    def changed_inputs(platform: str) -> dict[str, str | int]:
        inputs: dict[str, str | int] = current_inputs(platform)
        return inputs | {"package": "f" * 64}

    monkeypatch.setattr(_records, "runtime_inputs", changed_inputs)
    run = _publication.publish if channel == "internal" else _formal.stage
    plan_id = _publication.digest(json.loads(path.read_text()))
    with pytest.raises(_service.MaintenanceError, match="输入|源码"):
        run(store, path, apply=True, expect_plan=plan_id)
    assert not store.writes
    assert _records.read(store, artifact.artifact_id) is None


def test_source_change_during_publication_stops_before_writing(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "plan.json"
    _prepare(store, path, initial=True)

    def change_source(size: int) -> None:
        monkeypatch.setattr(_formal, "build_identity", lambda: _BUILD | {"sha256": "b" * 64})

    monkeypatch.setattr(store, "reserve_check", change_source)
    with pytest.raises(_service.MaintenanceError, match="源码已变化"):
        _publish(store, path)
    assert not store.writes and not store.deletes


def test_windows_component_inventory_invalidates_only_windows_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "nexus_web/cef/packaging/windows/runtime_components.json"
    path = tmp_path / name
    path.parent.mkdir(parents=True)
    path.write_text("original\n")
    monkeypatch.setattr(_records, "REPO", tmp_path)

    before = {platform: _records.runtime_inputs(platform) for platform in ("macos", "windows")}
    path.write_text("updated bundled component inventory\n")
    assert _records.runtime_inputs("windows") != before["windows"]
    assert _records.runtime_inputs("macos") == before["macos"]


def test_windows_record_reuse_rejects_stale_native_outputs_from_target_source(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from qa.tests.packaging.test_runtime_build_inputs import _PAGE_DATA, _create_source_tree

    monkeypatch.setattr(runtime_inputs, "assert_windows_native_generated_sources_current", _CHECK_NATIVE_GENERATED)
    source = _create_source_tree(tmp_path / "source")
    monkeypatch.setattr(_records, "REPO", source)
    _first_release(store, tmp_path)
    original_files = dict(store.files)
    page_data = source / _PAGE_DATA
    page_data.write_text(page_data.read_text().replace("PAGE_DATA_MAX_ITEMS = 17", "PAGE_DATA_MAX_ITEMS = 18"))
    with pytest.raises(_service.MaintenanceError, match="native generated outputs are stale"):
        _prepare(store, tmp_path / "stale.json")
    assert store.files == original_files
    assert not store.writes and not store.deletes


@pytest.mark.usefixtures("runtime_source_archives")
@pytest.mark.skipif(sys.platform != "win32", reason="Windows maintainer package validation")
def test_prepare_rejects_old_materials_before_recording_current_inputs(tmp_path: Path) -> None:
    from qa.tests.packaging.test_windows_runtime_package import _write_runtime_zip

    store = _Store()
    archive, plan = tmp_path / "original.zip", tmp_path / "plan.json"
    _write_runtime_zip(archive, project_notice_content=b"previous project notice")
    original = archive.read_bytes()
    with pytest.raises(_service.MaintenanceError, match="repackage the runtime"):
        _publication.prepare_plan(store, archive, plan, "internal")
    assert not plan.exists() and not store.files and not store.writes and not store.deletes
    assert archive.read_bytes() == original


def test_verification_changes_recheck_the_original_package_without_rewriting_its_record(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _first_release(store, tmp_path)
    artifact, data = _artifact("windows")
    record = _records.read(store, artifact.artifact_id)
    original_files = dict(store.files)
    inputs = _records.runtime_inputs("windows") | {"verification": "e" * 64}
    original_inputs = _records.runtime_inputs

    def current_inputs(platform: str) -> dict[str, str | int]:
        return cast(dict[str, str | int], inputs if platform == "windows" else original_inputs(platform))

    monkeypatch.setattr(_records, "runtime_inputs", current_inputs)
    with pytest.raises(_service.MaintenanceError, match="仅检查工具输入已变化"):
        _prepare(store, tmp_path / "unverified.json")
    calls: list[tuple[Path, RemoteArtifact]] = []

    def verify_archive(archive: Path, selected: RemoteArtifact) -> None:
        calls.append((archive, selected))

    monkeypatch.setattr(_release, "_deep_verify", verify_archive)
    archive = tmp_path / "original.zip"
    archive.write_bytes(data)
    with pytest.raises(_service.MaintenanceError, match="许可复查拒绝"):
        with monkeypatch.context() as check:

            def reject(_path: Path, _platform: str) -> None:
                raise _service.MaintenanceError("许可复查拒绝")

            check.setattr(_records, "inspect_archive", reject)
            _records.save_native(store, artifact, archive, dict(_BUILD), inputs=inputs)
    assert store.files == original_files
    inspected: list[tuple[Path, str]] = []

    def record_inspection(path: Path, platform: str) -> None:
        inspected.append((path, platform))

    monkeypatch.setattr(_records, "inspect_archive", record_inspection)
    _records.save_native(store, artifact, archive, dict(_BUILD), inputs=inputs)
    _records.save_native(store, artifact, archive, dict(_BUILD), inputs=inputs)
    assert inspected == [(archive, "windows")] and calls == [(archive, artifact)]
    assert all(store.files[path] == content for path, content in original_files.items())
    assert _records.read(store, artifact.artifact_id) == record
    _prepare(store, tmp_path / "rechecked.json")
    assert not store.full_reads
    replacement, replacement_data = _artifact("windows", 2, component="0.2.2")
    _stage_record(store, replacement, replacement_data, tmp_path)
    plan = tmp_path / "replacement.json"
    _prepare(store, plan, replacement.artifact_id)
    _publish(store, plan)
    assert not any(f"/{artifact.artifact_id}/checks/" in path for path in store.files)


@pytest.mark.parametrize(("role", "message"), (("native", "重建"), ("package", "重新打包")))
def test_changed_materials_and_native_inputs_cannot_be_blessed_by_a_recheck(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role: str, message: str
) -> None:
    _first_release(store, tmp_path)
    artifact, data = _artifact("windows")
    original = _records.runtime_inputs
    changed = original("windows") | {role: "f" * 64}

    def current_inputs(platform: str) -> dict[str, str | int]:
        return cast(dict[str, str | int], changed if platform == "windows" else original(platform))

    monkeypatch.setattr(_records, "runtime_inputs", current_inputs)
    archive = tmp_path / "original.zip"
    archive.write_bytes(data)
    with pytest.raises(_service.MaintenanceError, match=message):
        _records.save_native(store, artifact, archive, dict(_BUILD), inputs=changed)
    assert not store.writes


def test_old_confirmation_record_cannot_gain_missing_input_evidence(store: _Store, tmp_path: Path) -> None:
    _first_release(store, tmp_path)
    artifact, _ = _artifact("windows")
    record = _records.read(store, artifact.artifact_id)
    record["schema_version"] = 1
    with pytest.raises(_service.MaintenanceError, match="旧记录不能推定兼容"):
        _records.validate(store, record)


@pytest.mark.parametrize("channel", ("internal", "public"))
def test_source_change_during_upload_cannot_create_verification_record(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, channel: str
) -> None:
    path, artifact, _ = _local_plan(store, tmp_path, monkeypatch, channel, "macos")
    original_upload = store.upload
    previous = store.files["v3/current.json"]

    def changed_inputs(platform: str) -> dict[str, str | int]:
        return {"schema_version": 1, "native": "f" * 64, "package": "a" * 64, "verification": "b" * 64}

    def upload(target: str, source: Path) -> None:
        original_upload(target, source)
        monkeypatch.setattr(_records, "runtime_inputs", changed_inputs)

    monkeypatch.setattr(store, "upload", upload)
    run = _publication.publish if channel == "internal" else _formal.stage
    plan_id = _publication.digest(json.loads(path.read_text()))
    with pytest.raises(_service.MaintenanceError, match="输入|源码"):
        run(store, path, apply=True, expect_plan=plan_id)
    assert _records.read(store, artifact.artifact_id) is None
    assert store.files["v3/current.json"] == previous and not store.deletes


def test_lost_staging_record_response_reuses_saved_verification(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, artifact, checks = _local_plan(store, tmp_path, monkeypatch, "public", "macos")
    plan_id = _publication.digest(json.loads(path.read_text()))
    store.fail_upload = _records.record_path(artifact.artifact_id)
    with pytest.raises(RuntimeError, match="lost response"):
        _formal.stage(store, path, apply=True, expect_plan=plan_id)
    reads, native_checks = len(store.full_reads), len(checks)
    assert _formal.stage(store, path, apply=True, expect_plan=plan_id)["staged"]
    assert len(store.full_reads) == reads and len(checks) == native_checks


def test_lost_completion_response_resumes_without_rewriting(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "first.json"
    _prepare(store, path, initial=True)
    original_upload = store.upload

    def upload(target: str, source: Path) -> None:
        original_upload(target, source)
        if target == "releases/current.json" and json.loads(source.read_text())["phase"] == "complete":
            raise RuntimeError("lost completion response")

    monkeypatch.setattr(store, "upload", upload)
    with pytest.raises(RuntimeError, match="lost completion"):
        _publish(store, path)
    writes = list(store.writes)
    assert _publish(store, path)["published"]
    assert store.writes == writes


def test_conflicting_retired_record_stops_before_deleting_old_package(store: _Store, tmp_path: Path) -> None:
    _first_release(store, tmp_path)
    fresh, data = _artifact("macos", 2, component="0.2.2")
    _stage_record(store, fresh, data, tmp_path)
    path = tmp_path / "update.json"
    _prepare(store, path, fresh.artifact_id)
    old, _ = _artifact("macos")
    record_path = _records.record_path(old.artifact_id)
    record = json.loads(store.files[record_path])
    record["artifact"]["sha256"] = "f" * 64
    store.put(record_path, _publication.json_bytes(record))
    with pytest.raises(_service.MaintenanceError, match="确认记录与原清单不一致"):
        _publish(store, path)
    assert not store.deletes
    assert store.path_from_url(old.url) in store.files


@pytest.mark.usefixtures("runtime_source_archives")
def test_native_deep_verification_accepts_original_package_after_framework_upgrade(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus_web.build_scripts.windows import package_runtime
    from nexus_web.runtime_downloader import platform_identity
    from nexus_web.runtime_downloader.update_model import compatibility_identity
    from qa.tests.packaging.test_windows_runtime_package import _write_runtime_zip

    artifact, _data = _artifact("windows")
    monkeypatch.setattr(platform_identity, "current_compatibility_identity", lambda: compatibility_identity(artifact))
    monkeypatch.setattr(_release.sys, "platform", "win32")
    monkeypatch.setattr(package_runtime, "_release_version_text", lambda: "0.3.0")
    archive = tmp_path / "runtime.zip"
    _write_runtime_zip(archive, framework_version="0.1.0")
    original = archive.read_bytes()
    artifact = replace(artifact, **_release.archive_facts(archive))
    _release._deep_verify(archive, artifact)
    assert archive.read_bytes() == original
    assert artifact.nexus_web_ui_version == "0.1.0"
    with pytest.raises(_service.MaintenanceError):
        _release._deep_verify(archive, replace(artifact, web_protocol=CURRENT_WEB_PROTOCOL + 1))


def test_mac_record_cannot_adopt_a_program_without_its_original_proof(store: _Store) -> None:
    artifact, _ = _artifact("macos")
    before = dict(store.files)
    with pytest.raises(_service.MaintenanceError, match="缺少包内原始构建证明"):
        _records.make(store, artifact, archive=None, build=dict(_BUILD), inputs=_records.runtime_inputs("macos"))
    assert store.files == before and not store.writes


@pytest.mark.parametrize("wrong_abi", (False, True))
def test_mac_record_preserves_independent_bridge_origin(tmp_path: Path, wrong_abi: bool) -> None:
    from nexus_web.runtime.availability.package import macos_build_proof as proof_model

    artifact, _ = _artifact("macos")
    value = _records._macos_proof_from_archive(tmp_path / "fixture.zip")
    bridge = proof_model.native_proof_payload(proof_model.parse_package_build_proof(value["package"]).bridge)
    bridge.update(cef_version="140.0.0+g1234567+chromium-140.0.0.0", chromium_version="140.0.0.0", web_protocol=1)
    if wrong_abi:
        bridge["bridge_abi"] = artifact.bridge_abi + 1
    bridge["build_id"] = proof_model.native_build_id(bridge)
    value["package"]["bridge_build_proof"] = bridge
    if wrong_abi:
        with pytest.raises(_service.MaintenanceError, match="原始构建证明不一致"):
            _records._validate_macos_proof(value, artifact)
    else:
        _, package = _records._validate_macos_proof(value, artifact)
        assert proof_model.native_proof_payload(package.bridge) == bridge


def test_mac_record_reuse_checks_external_native_and_material_inputs(
    store: _Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact, _ = _artifact("macos")
    record = _records.read(store, artifact.artifact_id)

    def changed_external(_proof: dict[str, Any]) -> None:
        raise _service.MaintenanceError("Mac 原生或随包外部输入已变化")

    monkeypatch.setattr(_records.sys, "platform", "darwin")
    monkeypatch.setattr(_records, "_check_macos_proof_inputs", changed_external)
    with pytest.raises(_service.MaintenanceError, match="外部输入已变化"):
        _records.check_record_inputs(store, record)
    assert not store.writes


def test_public_storage_rejects_project_content_before_any_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _service.Client(_service.Settings("https://admin.invalid", _BASE, "unused"))

    def unexpected_request(*_args: object, **_kwargs: object) -> None:
        pytest.fail("The publication guard attempted a network request")

    monkeypatch.setattr(client, "request", unexpected_request)
    source = tmp_path / "source.zip"
    source.write_bytes(b"fixture")
    for arguments, reason in (
        (["upload", str(source), "sources/source.zip"], "项目资料只能通过 GitHub"),
        (["acl", "sources/source.zip", "public-read"], "开放下载必须使用正式发布流程"),
        (["publish-release", "candidate", "--apply"], "禁止内测上传"),
    ):
        with pytest.raises(_service.MaintenanceError, match=reason):
            _manage.dispatch(client, _manage.parser().parse_args(arguments))
    for path, reason in (
        ("sources/source.zip", "公司存储不接受项目资料"),
        ("packages/source.zip", "公司存储不接受项目资料"),
        ("releases/current.json", "无法在写入时保护私有发布记录"),
    ):
        with pytest.raises(_service.MaintenanceError, match=reason):
            client.upload(path, source)
    for name in ("stage-release", "publish-public-release"):
        for flags, reason in (
            ([], "正式分发需要当次授权"),
            (["--publish-downloads"], "无法在写入时保护私有发布记录"),
        ):
            with pytest.raises(_service.MaintenanceError, match=reason):
                _manage.dispatch(client, _manage.parser().parse_args([name, "candidate", "--apply", *flags]))


def test_public_file_list_enforces_exact_names_and_link_targets(tmp_path: Path) -> None:
    listing = tmp_path / "files.txt"
    listing.write_text("runtime/data\nruntime/link\tdata\n", encoding="utf-8")
    archive = tmp_path / "sample.zip"
    link = zipfile.ZipInfo("runtime/link")
    link.create_system = 3
    link.external_attr = 0o120777 << 16
    for extra, target, message in ((False, "data", ""), (True, "data", "未批准"), (False, "other", "链接")):
        with zipfile.ZipFile(archive, "w") as package:
            package.writestr("runtime/data", "sample")
            package.writestr(link, target)
            if extra:
                package.writestr("runtime/notes.txt", "sample")
        with zipfile.ZipFile(archive) as package:
            if message:
                with pytest.raises(_service.MaintenanceError, match=message):
                    _privacy.check_file_list(package, listing)
            else:
                _privacy.check_file_list(package, listing)


def test_resumed_stage_checks_existing_public_object_before_recording(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, artifact, _ = _local_plan(store, tmp_path, monkeypatch, "public", "windows")
    archive = Path(json.loads(path.read_text())["archive"])
    _put_artifact(store, artifact, archive.read_bytes())
    plan_id = _formal.stage(store, path, apply=False, expect_plan=None)["plan_id"]

    def reject(candidate: Path, platform: str) -> None:
        assert candidate.read_bytes() == archive.read_bytes() and platform == "windows"
        raise _service.MaintenanceError("文件清单不符")

    monkeypatch.setattr(_formal, "inspect_archive", reject)
    with pytest.raises(_service.MaintenanceError, match="文件清单不符"):
        _formal.stage(store, path, apply=True, expect_plan=plan_id)
    assert _records.read(store, artifact.artifact_id) is None


def test_staging_rejects_a_different_public_download_before_switching(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, artifact, _ = _local_plan(store, tmp_path, monkeypatch, "public", "windows")
    current = store.files["v3/current.json"]
    original_read = store.read_file

    def read(key: str, **kwargs: Any) -> _Response:
        result = original_read(key, **kwargs)
        if kwargs.get("public") and key == store.path_from_url(artifact.url):
            return replace(result, sha256="0" * 64)
        return result

    monkeypatch.setattr(store, "read_file", read)
    plan_id = _formal.stage(store, path, apply=False, expect_plan=None)["plan_id"]
    with pytest.raises(_service.MaintenanceError, match="匿名下载的完整安装包"):
        _formal.stage(store, path, apply=True, expect_plan=plan_id)
    assert _records.read(store, artifact.artifact_id) is None
    assert store.files["v3/current.json"] == current


@pytest.mark.skipif(sys.platform != "darwin", reason="The production release client runs on macOS.")
def test_mac_publication_archives_before_delete_and_counts_private_remote_files(
    store: _Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _first_release(store, tmp_path)
    old, original = _artifact("macos")
    other, _ = _artifact("windows")
    fresh, data = _artifact("macos", 2, component="0.2.2")
    _stage_record(store, fresh, data, tmp_path)
    path = tmp_path / "update.json"
    plan_id = _prepare(store, path, fresh.artifact_id)["plan_id"]
    old_key = store.path_from_url(old.url)
    private = tmp_path / "history"
    private.mkdir(mode=0o700)
    client = _manage.LocalReleaseClient(store.settings)
    monkeypatch.setattr(client, "require_private_record_writes", lambda: private)
    for key in list(store.files):
        if key.startswith("releases/"):
            dest = private / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(store.files.pop(key))
            dest.chmod(0o600)

    def api(method: str, endpoint: str, *, query: Any = None, data: Any = None) -> Any:
        if endpoint == "/api/delete":
            return store.api(method, endpoint, data=data)
        assert (method, endpoint) == ("GET", "/api/list")
        parent = query["path"]
        prefix = parent + "/" if parent else ""
        files: list[dict[str, str | int]] = []
        folders: set[str] = set()
        for key, content in store.files.items():
            if key.startswith(prefix):
                name = key[len(prefix) :]
                if "/" in name:
                    folders.add(prefix + name.split("/")[0])
                else:
                    files.append({"path": key, "size": len(content), "lastModified": store.modified[key]})
        return {"path": parent, "folders": [{"path": folder} for folder in sorted(folders)], "files": files}

    def read_remote(
        _client: object, key: str, *, sink: Any = None, limit: int, public: bool = False, capture: bool = False
    ) -> _Response:
        result = store.read_file(key, limit=limit, public=public, capture=capture)
        if sink is not None and result.status == 200:
            sink.write(result.body)
        return result

    def unavailable(key: str) -> None:
        assert key == old_key and key not in store.files

    monkeypatch.setattr(client, "api", api)
    monkeypatch.setattr(client, "request", store.request)
    monkeypatch.setattr(client, "_verify_retired_link", unavailable)
    monkeypatch.setattr(_service.Client, "read_file", read_remote)

    def upload_remote(_client: object, key: str, src: Path) -> None:
        store.upload(key, src)

    monkeypatch.setattr(_service.Client, "upload", upload_remote)
    current = store.files["v3/current.json"]
    unknown = "releases/unrelated.json"
    store.put(unknown, b"private remote file")
    with pytest.raises(_service.MaintenanceError, match="unrelated.json"):
        _formal.publish(client, path, apply=True, expect_plan=plan_id)
    assert store.files["v3/current.json"] == current and old_key in store.files and unknown in store.files
    store.files.pop(unknown)

    store.put(old_key, bytes(len(original)))
    with pytest.raises(_service.MaintenanceError, match="与发布记录不一致"):
        _formal.publish(client, path, apply=True, expect_plan=plan_id)
    archived = private / "旧安装包" / Path(old_key).name
    assert old_key in store.files and not archived.exists()
    assert _release.release_state(client)["record"]["phase"] == "pending"
    store.put(old_key, original)

    def interrupted_after_delete(key: str) -> None:
        unavailable(key)
        store.put(unknown, b"arrived during cleanup")

    monkeypatch.setattr(client, "_verify_retired_link", interrupted_after_delete)
    with pytest.raises(_service.MaintenanceError, match="unrelated.json"):
        _formal.publish(client, path, apply=True, expect_plan=plan_id)
    assert archived.read_bytes() == original and old_key not in store.files
    assert _records.read(client, old.artifact_id) is not None
    assert _release.release_state(client)["record"]["phase"] == "pending"
    store.files.pop(unknown)

    monkeypatch.setattr(client, "_verify_retired_link", unavailable)
    assert _formal.publish(client, path, apply=True, expect_plan=plan_id)["cleanup_complete"]
    assert store.deletes.count(old_key) == 1
    assert set(store.files) == {"v3/current.json", store.path_from_url(fresh.url), store.path_from_url(other.url)}
    assert _release.release_state(client)["record"]["phase"] == "complete"
