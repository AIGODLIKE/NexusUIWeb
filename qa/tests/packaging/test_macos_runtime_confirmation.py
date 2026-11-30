from __future__ import annotations

import ast
import json
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web.build_scripts.macos import runtime_confirmation as confirmation
from nexus_web.cef import process_control
from nexus_web.cef.helper_state import HelperStateIdentity, write_helper_state
from nexus_web.runtime.availability.package.install_model import PublicRuntimeInstallError
from qa.tests.runtime._runtime_fixtures import _helper_paths


def test_confirmation_isolates_blender_recovery_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(confirmation.sys, "platform", "darwin")
    shared = tmp_path / "shared"
    shared.mkdir()
    recovery = shared / "quit.blend"
    recovery.write_bytes(b"previous Blender session")
    monkeypatch.setenv("TMPDIR", str(shared))
    private: list[Path] = []

    @contextmanager
    def launch(command: tuple[str, ...], **kwargs: object) -> Iterator[SimpleNamespace]:
        environment = cast(dict[str, str], kwargs["env"])
        config = json.loads(Path(command[-1]).read_text())
        temporary = Path(environment["TMPDIR"])
        assert temporary.is_dir()
        assert temporary.is_relative_to(Path(config["result"]).parent)
        assert temporary != shared
        for key in ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_EXTENSIONS"):
            assert Path(environment[key]).is_dir()
            assert Path(environment[key]).is_relative_to(Path(config["result"]).parent)
        assert Path(config["config_root"]) == Path(environment["BLENDER_USER_CONFIG"])
        assert "-noaudio" in command and "--noaudio" not in command
        private.append(temporary)

        def communicate(*, timeout: float) -> tuple[str, str]:
            assert timeout > 0
            (temporary / "quit.blend").write_bytes(b"verification session")
            Path(config["result"]).write_text('{"ok": true}')
            return "", ""

        yield SimpleNamespace(pid=123, returncode=0, communicate=communicate)

    monkeypatch.setattr(confirmation.subprocess, "Popen", launch)

    confirmation.confirm_macos_runtime(tmp_path / "selected.app", repo_root=tmp_path, blender=tmp_path / "Blender")

    assert private and all(not path.exists() for path in private)
    assert recovery.read_bytes() == b"previous Blender session"


def test_confirmation_rejects_non_macos_before_launch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(confirmation.sys, "platform", "win32")
    with pytest.raises(PublicRuntimeInstallError, match="requires macOS"):
        confirmation.confirm_macos_runtime(tmp_path / "selected.app", repo_root=tmp_path)


def test_optimized_probe_still_rejects_wrong_runtime_before_native_loading(tmp_path: Path) -> None:
    tree = ast.parse(confirmation._PROBE)
    finish = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "finish")
    result = tmp_path / "result.json"
    loaded: list[str] = []

    def native_library(name: str) -> None:
        loaded.append(name)
        raise AssertionError("wrong process must be rejected first")

    def old_executable(_pid: int) -> str:
        return "/old/NexusWebUIRuntime"

    namespace: dict[str, object] = {
        "Path": Path,
        "json": json,
        "traceback": traceback,
        "config": {"app": str(tmp_path / "selected.app"), "result": str(result)},
        "plugin": None,
        "get_helper_status": lambda: SimpleNamespace(pid=123),
        "macos_process_executable": old_executable,
        "ctypes": SimpleNamespace(CDLL=native_library),
        "stop_helper": lambda: None,
        "nexus_web": SimpleNamespace(unregister_provider=lambda: None),
        "bpy": SimpleNamespace(ops=SimpleNamespace(wm=SimpleNamespace(quit_blender=lambda: None))),
    }
    exec(compile(ast.Module(body=[finish], type_ignores=[]), "installation-probe.py", "exec", optimize=2), namespace)
    cast(Callable[[], None], namespace["finish"])()
    payload = json.loads(result.read_text())
    assert payload["ok"] is False
    assert "Runtime executable does not match" in payload["error"]
    assert not loaded


@pytest.mark.parametrize("host_matches, executable_matches", ((True, True), (False, True), (True, False)))
def test_probe_cleanup_stops_only_its_verified_helper_group(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, host_matches: bool, executable_matches: bool
) -> None:
    data = tmp_path / "data"
    paths = _helper_paths(data / "runtime_data/v1/processes/probe/helpers/shared")
    app = tmp_path / "selected.app"
    write_helper_state(
        paths,
        HelperStateIdentity(
            runtime_id="probe",
            helper_pid=789,
            helper_process_group=789,
            host_pid=123 if host_matches else 456,
            executable=app / "Contents/MacOS/NexusWebUIRuntime" if executable_matches else tmp_path / "other",
        ),
    )
    stopped: list[int] = []

    def stop(_paths: object, state: object, *, dry_run: bool) -> bool:
        assert not dry_run
        stopped.append(789)
        return True

    monkeypatch.setattr(process_control, "stop_state_process", stop)
    if host_matches and executable_matches:
        confirmation._stop_probe_helpers(data, 123, app)
        assert stopped == [789]
    else:
        with pytest.raises(PublicRuntimeInstallError, match="identity could not be verified"):
            confirmation._stop_probe_helpers(data, 123, app)
        assert not stopped
