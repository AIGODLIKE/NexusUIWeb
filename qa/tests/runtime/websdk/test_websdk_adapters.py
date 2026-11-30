from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from qa.tests.runtime.websdk._sdk_sources import (
    _REPO_ROOT,
    _bridge_sdk_source,
    _node_adapter_script,
)


def test_websdk_framework_adapters_follow_store_contract(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node.js is required for SDK behavior tests.")
    script = tmp_path / "websdk_adapter_behavior_test.js"
    script.write_text(_node_adapter_script(_bridge_sdk_source()), encoding="utf-8")

    completed = subprocess.run(
        [node, str(script)],
        cwd=_REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
