from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from qa.tests.runtime.websdk._sdk_sources import (
    _REPO_ROOT,
    _interaction_sdk_source,
    _node_drag_snapshot_script,
    _node_local_app_interaction_defaults_script,
    _node_native_select_script,
)


def test_interaction_script_intercepts_native_select_with_internal_channel(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node.js is required for SDK behavior tests.")
    script = tmp_path / "native_select_behavior_test.js"
    script.write_text(_node_native_select_script(_interaction_sdk_source()), encoding="utf-8")

    completed = subprocess.run(
        [node, str(script)],
        cwd=_REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_drag_snapshot_uses_visible_geometry_and_preserves_capacity(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node.js is required for SDK behavior tests.")
    script = tmp_path / "drag_snapshot_behavior_test.js"
    script.write_text(_node_drag_snapshot_script(_interaction_sdk_source()), encoding="utf-8")

    completed = subprocess.run(
        [node, str(script)],
        cwd=_REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_local_app_interaction_defaults_preserve_selection_behavior(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node.js is required for SDK behavior tests.")
    script = tmp_path / "local_app_interaction_defaults_test.js"
    script.write_text(_node_local_app_interaction_defaults_script(), encoding="utf-8")

    completed = subprocess.run(
        [node, str(script)],
        cwd=_REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
