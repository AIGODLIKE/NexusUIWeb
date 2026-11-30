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
from qa.tests.runtime.backend.webui._blender_state_fixtures import (
    _FakeEdOps,
    _FakeNexusWebOps,
    _FakeOps,
    _install_fake_blender_state,
    _MutableTransformObject,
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
