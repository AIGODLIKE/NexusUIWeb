from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from qa.tests.runtime.websdk._sdk_sources import (
    _REPO_ROOT,
    _node_resource_kit_script,
)


def test_resource_kit_behaviors(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node.js is required for resource kit behavior tests.")
    script = tmp_path / "resource_kit_behavior_test.js"
    script.write_text(_node_resource_kit_script(), encoding="utf-8")

    completed = subprocess.run(
        [node, str(script)],
        cwd=_REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
