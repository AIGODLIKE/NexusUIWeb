from __future__ import annotations

from typing import cast

import pytest

from nexus_web.backend import environment as backend_environment
from nexus_web.backend.webui.interaction_transform import BlenderInteractionTransformBackend
from nexus_web.runtime.webui.interaction.transform_backend import (
    InteractionTransformPreviewValue,
    InteractionTransformTargetSpec,
)
from nexus_web.runtime.webui.protocol_base import (
    WebUIErrorCode,
    WebUIProtocolError,
)
from nexus_web.runtime.webui.state.registry import get_state_snapshot
from qa.tests.runtime.backend.webui._blender_state_fixtures import (
    _FakeEdOps,
    _FakeNexusWebOps,
    _FakeOps,
    _install_fake_blender_state,
    _MutableTransformObject,
    _query,
    _SequenceOnlyVector,
)


def test_blender_interaction_transform_backend_writes_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    backend = BlenderInteractionTransformBackend()

    baselines = backend.read_baselines((InteractionTransformTargetSpec("obj:101", "location"),))
    errors = backend.apply_preview_values(
        (
            InteractionTransformPreviewValue(
                target_id="obj:101",
                property_path="location",
                value=(8.0, 9.0, 10.0),
            ),
        )
    )
    screen = fake.data.window_managers[0].windows[0].screen
    assert screen is not None
    area = screen.areas[0]
    cube = fake.data.objects[0]

    assert baselines[0].value == (1.0, 2.0, 3.0)
    assert errors == ()
    assert cube.location == (8.0, 9.0, 10.0)
    assert area.redraws == 1


def test_blender_interaction_transform_preview_smoothing_is_disabled() -> None:
    backend = BlenderInteractionTransformBackend()

    assert backend.preview_smoothing_tau_seconds() == 0.0


def test_blender_interaction_transform_backend_reads_sequence_like_mathutils_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    cube = cast(_MutableTransformObject, fake.data.objects[0])
    cube.location = _SequenceOnlyVector(1.0, 2.0, 3.0)
    cube.rotation_euler = _SequenceOnlyVector(0.1, 0.2, 0.3)
    cube.scale = _SequenceOnlyVector(1.0, 1.5, 2.0)
    backend = BlenderInteractionTransformBackend()

    baselines = backend.read_baselines(
        (
            InteractionTransformTargetSpec("obj:101", "location"),
            InteractionTransformTargetSpec("obj:101", "rotation_euler"),
            InteractionTransformTargetSpec("obj:101", "scale"),
        )
    )

    assert [baseline.value for baseline in baselines] == [
        (1.0, 2.0, 3.0),
        (0.1, 0.2, 0.3),
        (1.0, 1.5, 2.0),
    ]


def test_blender_interaction_transform_backend_commits_with_undo(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    fake.ops = _FakeOps(ed=_FakeEdOps(undo_messages=[]))
    backend = BlenderInteractionTransformBackend()

    result = backend.commit_transform_values(
        (
            InteractionTransformPreviewValue(
                target_id="obj:101",
                property_path="location",
                value=(8.0, 9.0, 10.0),
            ),
        ),
        undo_label="Nexus Web Transform",
    )
    cube = fake.data.objects[0]

    assert result.errors == ()
    assert result.undo_pushed is True
    assert result.undo_error_code is None
    assert cube.location == (8.0, 9.0, 10.0)
    assert fake.ops.ed.undo_messages == ["Nexus Web Transform"]


def test_blender_interaction_transform_backend_falls_back_to_internal_undo_operator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    marker = _FakeNexusWebOps()
    fake.ops = _FakeOps(ed=_FakeEdOps(undo_messages=[], fail=True), nexus_web=marker)
    backend = BlenderInteractionTransformBackend()

    result = backend.commit_transform_values(
        (
            InteractionTransformPreviewValue(
                target_id="obj:101",
                property_path="location",
                value=(8.0, 9.0, 10.0),
            ),
        ),
        undo_label="Nexus Web Transform",
    )

    assert result.errors == ()
    assert result.undo_pushed is True
    assert result.undo_error_code is None
    assert marker.undo_marker_calls == 1


def test_blender_interaction_transform_backend_restores_without_undo(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    fake.ops = _FakeOps(ed=_FakeEdOps(undo_messages=[]))
    backend = BlenderInteractionTransformBackend()

    errors = backend.restore_transform_values(
        (
            InteractionTransformPreviewValue(
                target_id="obj:101",
                property_path="location",
                value=(1.0, 2.0, 3.0),
            ),
        )
    )
    cube = fake.data.objects[0]

    assert errors == ()
    assert cube.location == (1.0, 2.0, 3.0)
    assert fake.ops.ed.undo_messages == []


def test_blender_interaction_transform_backend_reports_unavailable_bpy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: None)
    backend = BlenderInteractionTransformBackend()

    with pytest.raises(WebUIProtocolError) as exc:
        backend.read_baselines((InteractionTransformTargetSpec("obj:101", "location"),))
    errors = backend.apply_preview_values(
        (
            InteractionTransformPreviewValue(
                target_id="obj:101",
                property_path="location",
                value=(8.0, 9.0, 10.0),
            ),
        )
    )

    assert exc.value.code is WebUIErrorCode.BRIDGE_NOT_READY
    assert len(errors) == 1
    assert errors[0].code == WebUIErrorCode.BRIDGE_NOT_READY.value


class _FakeMathutilsQuaternion:
    def __init__(self, first: object, angle: float | None = None) -> None:
        if angle is not None:
            axis = cast(tuple[float, float, float], first)
            self._values = (float(angle), float(axis[0]), float(axis[1]), float(axis[2]))
            self._kind = "axis_angle"
        else:
            raw = cast(tuple[float, float, float, float], first)
            self._values = (float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3]))
            self._kind = "quaternion"

    def __iter__(self) -> object:
        return iter(self._values)

    def to_euler(self, order: str) -> tuple[float, float, float]:
        assert order == "XYZ"
        if self._kind == "axis_angle":
            angle, ax, ay, az = self._values
            return (angle * ax, angle * ay, angle * az)
        _w, x, y, z = self._values
        return (abs(x), abs(y), abs(z))

    def to_axis_angle(self) -> tuple[tuple[float, float, float], float]:
        w, x, y, z = self._values
        return ((x, y, z), w)


class _FakeMathutilsEuler:
    def __init__(self, angles: tuple[float, float, float], order: str) -> None:
        assert order == "XYZ"
        self._angles = angles

    def to_quaternion(self) -> _FakeMathutilsQuaternion:
        rx, ry, rz = self._angles
        return _FakeMathutilsQuaternion((1.0, rx, ry, rz))


class _FakeMathutilsModule:
    Euler = _FakeMathutilsEuler
    Quaternion = _FakeMathutilsQuaternion


def test_blender_interaction_transform_mode_aware_rotation_preserves_raw_baselines_and_legacy_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    monkeypatch.setattr(backend_environment, "load_mathutils_module", lambda: _FakeMathutilsModule)
    cube = fake.data.objects[0]
    cube.rotation_mode = "QUATERNION"
    cube.rotation_euler = (0.9, 0.8, 0.7)
    cube.rotation_quaternion = (-0.5, -0.1, -0.2, -0.3)
    backend = BlenderInteractionTransformBackend()

    snapshot = get_state_snapshot(
        "blender.activeObject",
        _query(),
        plugin_id="plugin.rotation_mode",
        client_key="client.rotation_mode",
        origin="local",
        window_key="main",
    )
    item = cast(dict[str, object], snapshot.snapshot["item"])
    assert item["rotation"] == [0.9, 0.8, 0.7]
    assert item["rotationMode"] == "QUATERNION"
    assert item["rotationEffective"] == [0.1, 0.2, 0.3]

    baselines = backend.read_baselines((InteractionTransformTargetSpec("obj:101", "rotation"),))
    baseline = baselines[0]
    assert baseline.value == (0.1, 0.2, 0.3)
    assert baseline.rotation_baseline is not None
    assert baseline.rotation_baseline.rotation_mode == "QUATERNION"
    assert baseline.rotation_baseline.raw_value == (-0.5, -0.1, -0.2, -0.3)

    assert (
        backend.apply_preview_values(
            (
                InteractionTransformPreviewValue(
                    target_id="obj:101",
                    property_path="rotation",
                    value=(0.4, 0.5, 0.6),
                    rotation_baseline=baseline.rotation_baseline,
                ),
            )
        )
        == ()
    )
    assert cube.rotation_quaternion == (1.0, 0.4, 0.5, 0.6)
    assert cube.rotation_euler == (0.9, 0.8, 0.7)

    # Cancel restores exact raw quaternion sign and components.
    assert (
        backend.restore_transform_values(
            (
                InteractionTransformPreviewValue(
                    target_id="obj:101",
                    property_path="rotation",
                    value=baseline.value,
                    rotation_baseline=baseline.rotation_baseline,
                ),
            )
        )
        == ()
    )
    assert cube.rotation_quaternion == (-0.5, -0.1, -0.2, -0.3)

    # Legacy rotation_euler keeps writing rotation_euler directly.
    assert (
        backend.apply_preview_values(
            (
                InteractionTransformPreviewValue(
                    target_id="obj:101", property_path="rotation_euler", value=(1.0, 2.0, 3.0)
                ),
            )
        )
        == ()
    )
    assert cube.rotation_euler == (1.0, 2.0, 3.0)
    assert cube.rotation_quaternion == (-0.5, -0.1, -0.2, -0.3)

    # Zero-angle axis-angle preserves its original axis on cancel.
    cube.rotation_mode = "AXIS_ANGLE"
    cube.rotation_axis_angle = (0.0, 0.0, 1.0, 0.0)
    aa_baseline = backend.read_baselines((InteractionTransformTargetSpec("obj:101", "rotation"),))[0]
    assert aa_baseline.value == (0.0, 0.0, 0.0)
    assert aa_baseline.rotation_baseline is not None
    assert aa_baseline.rotation_baseline.raw_value == (0.0, 0.0, 1.0, 0.0)
    assert (
        backend.apply_preview_values(
            (
                InteractionTransformPreviewValue(
                    target_id="obj:101",
                    property_path="rotation",
                    value=(0.2, 0.3, 0.4),
                    rotation_baseline=aa_baseline.rotation_baseline,
                ),
            )
        )
        == ()
    )
    assert cube.rotation_axis_angle == (1.0, 0.2, 0.3, 0.4)
    assert (
        backend.restore_transform_values(
            (
                InteractionTransformPreviewValue(
                    target_id="obj:101",
                    property_path="rotation",
                    value=aa_baseline.value,
                    rotation_baseline=aa_baseline.rotation_baseline,
                ),
            )
        )
        == ()
    )
    assert cube.rotation_axis_angle == (0.0, 0.0, 1.0, 0.0)


def test_blender_interaction_transform_external_mode_switch_preserves_user_edit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    fake.ops = _FakeOps(ed=_FakeEdOps(undo_messages=[]))
    monkeypatch.setattr(backend_environment, "load_mathutils_module", lambda: _FakeMathutilsModule)
    cube = fake.data.objects[0]
    cube.rotation_mode = "QUATERNION"
    cube.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
    backend = BlenderInteractionTransformBackend()

    baseline = backend.read_baselines((InteractionTransformTargetSpec("obj:101", "rotation"),))[0]
    cube.rotation_mode = "ZYX"
    cube.rotation_euler = (0.3, -0.4, 0.5)

    assert backend.stale_rotation_targets((baseline,)) == (("obj:101", "rotation"),)

    preview_errors = backend.apply_preview_values(
        (
            InteractionTransformPreviewValue(
                target_id="obj:101",
                property_path="rotation",
                value=(1.0, 1.0, 1.0),
                rotation_baseline=baseline.rotation_baseline,
            ),
        )
    )
    commit_result = backend.commit_transform_values(
        (
            InteractionTransformPreviewValue(
                target_id="obj:101",
                property_path="rotation",
                value=(1.0, 1.0, 1.0),
                rotation_baseline=baseline.rotation_baseline,
            ),
        ),
        undo_label="Nexus Web Transform",
    )
    restore_errors = backend.restore_transform_values(
        (
            InteractionTransformPreviewValue(
                target_id="obj:101",
                property_path="rotation",
                value=baseline.value,
                rotation_baseline=baseline.rotation_baseline,
            ),
        )
    )

    assert [error.code for error in preview_errors] == [WebUIErrorCode.RESYNC_REQUIRED.value]
    assert [error.code for error in commit_result.errors] == [WebUIErrorCode.RESYNC_REQUIRED.value]
    assert commit_result.undo_pushed is False
    assert fake.ops.ed.undo_messages == []
    assert [error.code for error in restore_errors] == [WebUIErrorCode.RESYNC_REQUIRED.value]
    assert cube.rotation_mode == "ZYX"
    assert cube.rotation_euler == (0.3, -0.4, 0.5)
