"""Install the Nexus Agent bridge dependencies outside ``examples``."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

from bridge.agent_bridge.local_paths import (  # noqa: E402
    SESSION_TOKEN_ENV,
    _NexusAgentLocalPaths,
    environment_preparation_lock,
    locked_aiohttp_version,
    nexus_agent_local_paths,
)

_BRIDGE_ROOT = Path(__file__).resolve().parent / "bridge"


def _environment_python(environment_dir: Path) -> Path:
    if sys.platform == "win32":
        return environment_dir / "Scripts" / "python.exe"
    return environment_dir / "bin" / "python3"


def _remove_cache_entry(path: Path, *, cache_dir: Path) -> None:
    if path.parent.resolve(strict=False) != cache_dir.resolve(strict=False):
        raise RuntimeError(f"拒绝清理 Nexus Agent 缓存目录之外的路径：{path}")
    if not os.path.lexists(path):
        return
    if path.is_symlink() or path.is_file():
        path.unlink()
        return
    shutil.rmtree(path)


def _verify_environment(python_path: Path, *, env: dict[str, str], version: str | None = None) -> None:
    subprocess.run(
        [str(python_path), "-m", "agent_bridge.server", "--check-environment", version or locked_aiohttp_version()],
        check=True,
        cwd=_BRIDGE_ROOT,
        env={**env, SESSION_TOKEN_ENV: secrets.token_urlsafe(32)},
        timeout=15,
    )


def _write_preparation_state(paths: _NexusAgentLocalPaths, *, phase: str, had_active: bool) -> None:
    # Written before renames, then before deletion: a partial backup is never
    # mistaken for the complete copy retained during an unfinished switch.
    temporary = paths.preparation_state_path.with_suffix(".tmp")
    try:
        temporary.write_text(
            json.dumps({"phase": phase, "hadActive": had_active, "aiohttpVersion": locked_aiohttp_version()}),
            encoding="utf-8",
        )
        temporary.replace(paths.preparation_state_path)
    finally:
        temporary.unlink(missing_ok=True)


def _finish_cleanup(paths: _NexusAgentLocalPaths) -> None:
    _remove_cache_entry(paths.previous_env_dir, cache_dir=paths.cache_dir)
    _remove_cache_entry(paths.staging_env_dir, cache_dir=paths.cache_dir)
    paths.preparation_state_path.with_suffix(".tmp").unlink(missing_ok=True)
    paths.preparation_state_path.unlink(missing_ok=True)


def _activate_environment(paths: _NexusAgentLocalPaths, *, base_env: dict[str, str]) -> None:
    active_dir, backup_dir = paths.bridge_env_dir, paths.previous_env_dir
    had_active = os.path.lexists(active_dir)
    _write_preparation_state(paths, phase="switching", had_active=had_active)
    if had_active:
        active_dir.replace(backup_dir)
    try:
        paths.staging_env_dir.replace(active_dir)
        active_env = {**base_env, "VIRTUAL_ENV": str(active_dir)}
        _verify_environment(_environment_python(active_dir), env=active_env)
        _write_preparation_state(paths, phase="verified", had_active=had_active)
    except (OSError, subprocess.SubprocessError) as exc:
        try:
            _remove_cache_entry(active_dir, cache_dir=paths.cache_dir)
            if had_active:
                backup_dir.replace(active_dir)
            paths.preparation_state_path.unlink(missing_ok=True)
        except OSError as rollback_error:
            exc.add_note(f"恢复原 Nexus Agent 环境失败：{rollback_error}")
        raise
    # Activation is complete only after the previous environment is removed.
    # A partially deleted backup cannot safely replace the verified new copy.
    _finish_cleanup(paths)


def _recover_preparation(paths: _NexusAgentLocalPaths, *, env: dict[str, str]) -> bool:
    """Recover an interrupted switch or finish deletion after verified activation."""
    state_path = paths.preparation_state_path
    if state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state["phase"] == "verified":
            _verify_environment(paths.bridge_python_path(), env=env, version=state["aiohttpVersion"])
            _finish_cleanup(paths)
            return state["aiohttpVersion"] == locked_aiohttp_version()
        if state["phase"] != "switching" or not isinstance(state["hadActive"], bool):
            raise ValueError("无法识别 Nexus Agent 环境准备记录，未修改环境。")
        if os.path.lexists(paths.previous_env_dir):
            _remove_cache_entry(paths.bridge_env_dir, cache_dir=paths.cache_dir)
            paths.previous_env_dir.replace(paths.bridge_env_dir)
        elif not state["hadActive"]:
            _remove_cache_entry(paths.bridge_env_dir, cache_dir=paths.cache_dir)
        _remove_cache_entry(paths.staging_env_dir, cache_dir=paths.cache_dir)
        state_path.unlink()
    elif os.path.lexists(paths.previous_env_dir):
        # Legacy setup left no phase record. Never restore a possibly partially
        # deleted backup; only an independently verified active copy may win.
        _verify_environment(paths.bridge_python_path(), env=env)
        _write_preparation_state(paths, phase="verified", had_active=True)
        _finish_cleanup(paths)
        return True
    return False


def main() -> int:
    uv = os.environ.get("NEXUS_AGENT_UV_PATH") or shutil.which("uv")
    if uv is None:
        raise RuntimeError("找不到 uv，无法安装 Nexus Agent 转接层环境。")

    paths = nexus_agent_local_paths()
    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    with environment_preparation_lock(paths) as acquired:
        if not acquired:
            raise RuntimeError("Nexus Agent 环境正在由另一个进程准备，请等待完成。")
        _prepare_environment(uv, paths)
    print(f"Nexus Agent 转接层环境已就绪：{paths.bridge_env_dir}")
    return 0


def _prepare_environment(uv: str, paths: _NexusAgentLocalPaths) -> None:
    active_dir = paths.bridge_env_dir
    staging_dir = paths.staging_env_dir
    try:
        with socket.create_connection(("127.0.0.1", 37621), timeout=0.15):
            raise RuntimeError("本地聊天服务仍被占用，未修改 Nexus Agent 环境。")
    except OSError:
        pass
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if _recover_preparation(paths, env={**env, "VIRTUAL_ENV": str(active_dir)}):
        return
    _remove_cache_entry(staging_dir, cache_dir=paths.cache_dir)
    try:
        subprocess.run(
            [uv, "venv", str(staging_dir), "--python", "3.11", "--relocatable"],
            check=True,
        )
        env["VIRTUAL_ENV"] = str(staging_dir)
        subprocess.run(
            [
                uv,
                "sync",
                "--active",
                "--no-install-project",
                "--frozen",
                "--project",
                str(_BRIDGE_ROOT),
            ],
            check=True,
            env=env,
        )
        _verify_environment(_environment_python(staging_dir), env=env)
        _activate_environment(paths, base_env=env)
    finally:
        _remove_cache_entry(staging_dir, cache_dir=paths.cache_dir)


if __name__ == "__main__":
    raise SystemExit(main())
