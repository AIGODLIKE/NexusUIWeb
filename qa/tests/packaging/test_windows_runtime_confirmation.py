from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web.build_scripts.windows import runtime_confirmation as confirmation


def test_confirmation_creates_all_blender_isolation_roots_before_launch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(confirmation, "os", SimpleNamespace(name="nt", environ=confirmation.os.environ))

    def read_identity(path: Path) -> SimpleNamespace:
        return SimpleNamespace(key="test:1")

    monkeypatch.setattr(confirmation, "read_pe_rsds", read_identity)
    shared = tmp_path / "shared"
    shared.mkdir()
    recovery = shared / "quit.blend"
    recovery.write_bytes(b"previous session")
    monkeypatch.setenv("TEMP", str(shared))
    monkeypatch.setenv("TMP", str(shared))

    @contextmanager
    def launch(command: tuple[str, ...], **kwargs: object) -> Iterator[SimpleNamespace]:
        environment = cast(dict[str, str], kwargs["env"])
        config = json.loads(Path(command[-1]).read_text())
        root = Path(config["result"]).parent
        for key in ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_EXTENSIONS", "TEMP", "TMP"):
            path = Path(environment[key])
            assert path.is_dir() and path.is_relative_to(root)
            assert path != shared
        assert config["config_root"] == environment["BLENDER_USER_CONFIG"]

        def communicate(*, timeout: float) -> tuple[str, str]:
            assert timeout > 0
            Path(config["result"]).write_text('{"ok":true}')
            return "", ""

        yield SimpleNamespace(pid=123, returncode=0, communicate=communicate)

    monkeypatch.setattr(confirmation.subprocess, "Popen", launch)

    def stopped(root: Path, pid: int, runtime: Path) -> None:
        return None

    monkeypatch.setattr(confirmation, "_stop_probe_helpers", stopped)
    confirmation.confirm_windows_runtime(tmp_path / "runtime", repo_root=tmp_path, blender=tmp_path / "blender.exe")
    assert recovery.read_bytes() == b"previous session"
