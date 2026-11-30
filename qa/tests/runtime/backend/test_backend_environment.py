from __future__ import annotations

import subprocess
import sys

from qa.tests._paths import REPO_ROOT


def test_backend_import_does_not_load_platform_leaves() -> None:
    code = """
import sys
import nexus_web.backend

forbidden = (
    "nexus_web.backend.input.pointer.macos",
    "nexus_web.backend.input.pointer.windows",
    "nexus_web.backend.resource_io.clipboard.macos",
    "nexus_web.backend.resource_io.clipboard.windows",
    "nexus_web.backend.resource_io.clipboard.windows_memory",
    "nexus_web.backend.resource_io.clipboard.windows_wic",
    "nexus_web.backend.viewport.display.macos",
    "nexus_web.backend.viewport.display.windows",
)
loaded = [name for name in forbidden if name in sys.modules]
assert not loaded, loaded
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
