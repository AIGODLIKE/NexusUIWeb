from __future__ import annotations

from dataclasses import replace

import pytest

from nexus_web.build_scripts.delivery.verify_manifest_transition import (
    RuntimeManifestTransitionError,
    supported_release_manifest,
    validate_manifest_transition,
)
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime_downloader.transfer import RemoteArtifact, RuntimeManifest
from nexus_web.runtime_downloader.update_model import compatibility_identity


def _artifact(
    *,
    runtime_revision: int,
    artifact_id: str = "runtime-r1",
    url: str = "https://packages.test/runtime-r1.zip",
    sha256: str = "a" * 64,
    platform: str = "macos",
    arch: str = "arm64",
) -> RemoteArtifact:
    return RemoteArtifact(
        artifact_id=artifact_id,
        platform=platform,
        arch=arch,
        cef_version="cef-1",
        chromium_version="chr-1",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=1,
        runtime_revision=runtime_revision,
        nexus_web_ui_version="0.1.0",
        url=url,
        size_bytes=100,
        unpacked_size_bytes=200,
        sha256=sha256,
    )


def _manifest(schema_version: int, *artifacts: RemoteArtifact) -> RuntimeManifest:
    return RuntimeManifest(schema_version=schema_version, packages=artifacts)


def test_legacy_stream_bootstraps_at_revision_one_without_repackaging() -> None:
    legacy = _artifact(runtime_revision=0)
    versioned = replace(legacy, runtime_revision=1)

    validate_manifest_transition(_manifest(1, legacy), _manifest(2, versioned))

    with pytest.raises(RuntimeManifestTransitionError, match="immutable artifact metadata"):
        validate_manifest_transition(
            _manifest(1, legacy),
            _manifest(2, replace(versioned, nexus_web_ui_version="0.2.0")),
        )


@pytest.mark.parametrize("reused_field", ("artifact_id", "url"))
def test_changed_legacy_artifact_requires_new_identity(reused_field: str) -> None:
    legacy = _artifact(runtime_revision=0)
    changed = replace(
        legacy,
        runtime_revision=1,
        artifact_id="runtime-r2",
        url="https://packages.test/runtime-r2.zip",
        sha256="b" * 64,
    )
    changed = (
        replace(changed, artifact_id=legacy.artifact_id)
        if reused_field == "artifact_id"
        else replace(changed, url=legacy.url)
    )

    with pytest.raises(RuntimeManifestTransitionError, match="new artifact_id and URL"):
        validate_manifest_transition(_manifest(1, legacy), _manifest(2, changed))


@pytest.mark.parametrize("reused_field", ("artifact_id", "url"))
def test_changed_artifact_requires_higher_revision_and_new_identity(reused_field: str) -> None:
    previous = _artifact(runtime_revision=4, artifact_id="runtime-r4", url="https://packages.test/r4.zip")
    candidate = replace(
        previous,
        runtime_revision=5,
        artifact_id="runtime-r5",
        url="https://packages.test/r5.zip",
        sha256="b" * 64,
    )

    validate_manifest_transition(_manifest(2, previous), _manifest(2, candidate))

    with pytest.raises(RuntimeManifestTransitionError, match="increase runtime_revision"):
        validate_manifest_transition(
            _manifest(2, previous),
            _manifest(2, replace(candidate, runtime_revision=4)),
        )
    with pytest.raises(RuntimeManifestTransitionError, match="new artifact_id and URL"):
        validate_manifest_transition(
            _manifest(2, previous),
            _manifest(
                2,
                replace(candidate, artifact_id=previous.artifact_id)
                if reused_field == "artifact_id"
                else replace(candidate, url=previous.url),
            ),
        )


def test_unchanged_artifact_cannot_advance_or_mutate_metadata() -> None:
    previous = _artifact(runtime_revision=7)

    validate_manifest_transition(_manifest(2, previous), _manifest(2, previous))

    with pytest.raises(RuntimeManifestTransitionError, match="keep its revision"):
        validate_manifest_transition(
            _manifest(2, previous),
            _manifest(2, replace(previous, runtime_revision=8)),
        )


def test_new_stream_starts_at_one_and_existing_stream_cannot_disappear() -> None:
    previous = _artifact(runtime_revision=3)
    new_windows = _artifact(
        runtime_revision=1,
        artifact_id="windows-r1",
        url="https://packages.test/windows-r1.zip",
        sha256="b" * 64,
        platform="windows",
        arch="x64",
    )

    validate_manifest_transition(_manifest(2, previous), _manifest(2, previous, new_windows))

    with pytest.raises(RuntimeManifestTransitionError, match="start at runtime_revision 1"):
        validate_manifest_transition(
            _manifest(2, previous),
            _manifest(2, previous, replace(new_windows, runtime_revision=2)),
        )
    with pytest.raises(RuntimeManifestTransitionError, match="removed compatibility streams"):
        validate_manifest_transition(_manifest(2, previous, new_windows), _manifest(2, previous))

    validate_manifest_transition(
        _manifest(2, previous, new_windows),
        _manifest(2, previous),
        allow_removed_streams=True,
    )


@pytest.mark.parametrize("reused_field", ("artifact_id", "url"))
def test_changed_artifact_cannot_reuse_another_stream_identity(reused_field: str) -> None:
    macos = _artifact(runtime_revision=3)
    windows = _artifact(
        runtime_revision=2,
        artifact_id="windows-r2",
        url="https://packages.test/windows-r2.zip",
        sha256="b" * 64,
        platform="windows",
        arch="x64",
    )
    changed_macos = replace(
        macos,
        runtime_revision=4,
        artifact_id="runtime-r4",
        url="https://packages.test/runtime-r4.zip",
        sha256="d" * 64,
    )
    changed_windows = replace(
        windows,
        runtime_revision=3,
        artifact_id="windows-r3",
        url="https://packages.test/windows-r3.zip",
        sha256="c" * 64,
    )
    changed_windows = (
        replace(changed_windows, artifact_id=macos.artifact_id)
        if reused_field == "artifact_id"
        else replace(changed_windows, url=macos.url)
    )

    with pytest.raises(RuntimeManifestTransitionError, match="reused an identity"):
        validate_manifest_transition(
            _manifest(2, macos, windows),
            _manifest(2, changed_macos, changed_windows),
        )


def test_candidate_manifest_must_use_versioned_schema() -> None:
    artifact = _artifact(runtime_revision=0)

    with pytest.raises(RuntimeManifestTransitionError, match="schema_version 2"):
        validate_manifest_transition(_manifest(1, artifact), _manifest(1, artifact))


def _windows() -> RemoteArtifact:
    return _artifact(
        runtime_revision=1,
        artifact_id="windows",
        url="https://packages.test/windows.zip",
        sha256="b" * 64,
        platform="windows",
        arch="x64",
    )


@pytest.mark.parametrize("release", ("0.3.0", "1.0.0"))
def test_release_retires_only_unused_zero_series_packages(release: str) -> None:
    macos, windows = _artifact(runtime_revision=1), _windows()
    unused = replace(macos, bridge_abi=2, artifact_id="unused", url="https://packages.test/unused.zip", sha256="c" * 64)
    previous = _manifest(2, macos, windows, unused)
    candidate = supported_release_manifest(previous, (macos, windows), previous_release="0.2.0", release=release)
    assert candidate.packages == (macos, windows)
    # A reused package retains its real build version and immutable identity.
    assert candidate.packages[0].nexus_web_ui_version == "0.1.0"


def test_later_one_series_keeps_stream_even_when_package_was_built_during_zero_series() -> None:
    old, windows = _artifact(runtime_revision=1), _windows()
    new = replace(old, bridge_abi=2, artifact_id="new", url="https://packages.test/new.zip", sha256="c" * 64)
    candidate = supported_release_manifest(
        _manifest(2, old, windows), (new, windows), previous_release="1.0.0", release="1.1.0"
    )
    assert candidate.packages == (old, new, windows)


@pytest.mark.parametrize("selected", ((), (_artifact(runtime_revision=1),), (_windows(), _windows())))
def test_release_requires_both_platforms(selected: tuple[RemoteArtifact, ...]) -> None:
    with pytest.raises(RuntimeManifestTransitionError, match="requires one macOS"):
        supported_release_manifest(_manifest(2), selected, previous_release=None, release="0.2.0")


@pytest.mark.parametrize("prior, target", (("1.0.0", "0.9.0"), ("0.3.0", "0.2.0"), ("1.1.0", "2.0.0")))
def test_release_rejects_downgrade_and_unapproved_major_policy(prior: str, target: str) -> None:
    with pytest.raises(RuntimeManifestTransitionError, match="unsupported major version or release downgrade"):
        supported_release_manifest(
            _manifest(2), (_artifact(runtime_revision=1), _windows()), previous_release=prior, release=target
        )


def test_scoped_retirement_does_not_allow_deleting_the_other_platform() -> None:
    macos, windows = _artifact(runtime_revision=1), _windows()
    with pytest.raises(RuntimeManifestTransitionError, match="removed compatibility streams"):
        validate_manifest_transition(
            _manifest(2, macos, windows), _manifest(2), retired_streams=frozenset({compatibility_identity(macos)})
        )


def test_retired_stream_history_preserves_revision_order_and_identity() -> None:
    macos, windows = _artifact(runtime_revision=4), _windows()
    history = _manifest(2, macos, windows)
    changed = replace(macos, artifact_id="r5", url="https://packages.test/r5.zip", sha256="c" * 64, runtime_revision=5)
    validate_manifest_transition(_manifest(2, windows), _manifest(2, changed, windows), history=history)
    with pytest.raises(RuntimeManifestTransitionError, match="increase runtime_revision"):
        validate_manifest_transition(
            _manifest(2, windows), _manifest(2, replace(changed, runtime_revision=1), windows), history=history
        )
    with pytest.raises(RuntimeManifestTransitionError, match="keep its revision"):
        validate_manifest_transition(
            _manifest(2, windows), _manifest(2, replace(macos, nexus_web_ui_version="0.3.0"), windows), history=history
        )


def test_existing_stable_packages_require_stable_release_record() -> None:
    macos = replace(_artifact(runtime_revision=1), nexus_web_ui_version="1.0.0")
    with pytest.raises(RuntimeManifestTransitionError, match="require a previous release record"):
        supported_release_manifest(_manifest(2, macos), (macos, _windows()), previous_release=None, release="1.0.0")


def test_build_series_can_share_history_but_must_offer_one_forward_update() -> None:
    old = replace(_artifact(runtime_revision=1), runtime_release_version="0.2.1")
    new = replace(
        old,
        cef_version="cef-2",
        chromium_version="chr-2",
        artifact_id="next",
        url="https://packages.test/next.zip",
        sha256="b" * 64,
        runtime_release_version="0.2.2",
    )
    history = _manifest(3, old, new)
    validate_manifest_transition(_manifest(3, new), _manifest(3, new), history=history)
    with pytest.raises(RuntimeManifestTransitionError, match="same host interface"):
        validate_manifest_transition(_manifest(3, old), history)
    with pytest.raises(RuntimeManifestTransitionError, match="runtime_release_version"):
        validate_manifest_transition(_manifest(3, new), _manifest(3, old), history=history, allow_removed_streams=True)
    with pytest.raises(RuntimeManifestTransitionError, match="same ZIP"):
        validate_manifest_transition(
            _manifest(3, old), _manifest(3, replace(new, sha256=old.sha256)), allow_removed_streams=True
        )


@pytest.mark.parametrize("field", ("artifact_id", "url"))
def test_current_manifest_cannot_reuse_a_retired_platform_identity(field: str) -> None:
    macos, retired_windows = _artifact(runtime_revision=1), _windows()
    current = replace(
        macos, runtime_revision=2, artifact_id="mac-r2", url="https://packages.test/mac-r2.zip", sha256="c" * 64
    )
    current = replace(current, **{field: getattr(retired_windows, field)})
    with pytest.raises(RuntimeManifestTransitionError, match="reused an identity"):
        validate_manifest_transition(
            _manifest(2, current), _manifest(2, current), history=_manifest(2, macos, retired_windows)
        )


def test_legacy_current_manifest_preserves_the_recorded_revision() -> None:
    recorded = _artifact(runtime_revision=4)
    legacy = replace(recorded, runtime_revision=0)
    validate_manifest_transition(_manifest(1, legacy), _manifest(2, recorded), history=_manifest(2, recorded))
    with pytest.raises(RuntimeManifestTransitionError):
        validate_manifest_transition(
            _manifest(1, legacy), _manifest(2, replace(recorded, runtime_revision=1)), history=_manifest(2, recorded)
        )


@pytest.mark.parametrize("version", ("0.2.0", "0.2.1", None))
def test_changed_component_requires_new_release_version(version: str | None) -> None:
    old = replace(_artifact(runtime_revision=2), runtime_release_version="0.2.1")
    new = replace(
        old,
        runtime_revision=3,
        artifact_id="next",
        url="https://packages.test/next.zip",
        sha256="b" * 64,
        runtime_release_version=version,
    )
    with pytest.raises(RuntimeManifestTransitionError, match="runtime_release_version"):
        validate_manifest_transition(_manifest(3, old), _manifest(3, new))
    validate_manifest_transition(_manifest(3, old), _manifest(3, replace(new, runtime_release_version="0.2.2")))
