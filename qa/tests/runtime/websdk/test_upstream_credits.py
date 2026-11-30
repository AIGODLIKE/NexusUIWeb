"""Admission, cancellation and bounded progress at the delivered page entry."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from qa.tests._paths import REPO_ROOT


@pytest.mark.parametrize(
    "case",
    ["startup", "coalescing", "unsent", "submitted", "waiters", "deadline", "finish", "causal", "finish_requests"],
)
def test_delivered_upstream_credits(tmp_path: Path, case: str) -> None:
    node = shutil.which("node")
    assert node is not None
    resources = REPO_ROOT / "nexus_web/runtime/preload_resources"
    sources = [
        (resources / name).read_text(encoding="utf-8") for name in ("webui_receiver.js", "webui_bridge.generated.js")
    ]
    script = tmp_path / "upstream.js"
    behavior = Path(__file__).with_name("_upstream_credits.js").read_text(encoding="utf-8")
    script.write_text("const sources = " + json.dumps(sources) + ";\n" + behavior, encoding="utf-8")
    result = subprocess.run([node, str(script), case], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == case
