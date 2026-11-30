from __future__ import annotations

import json
from pathlib import Path

import pytest

from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.identity import paths as runtime_paths
from nexus_web.identity import runtime as runtime_identity
from nexus_web.native.symbols import fsutil, pdb_dirs
from nexus_web.native.symbols import identity as symbol_identity
from nexus_web.native.symbols.models import BlenderSymbolResolverError
from nexus_web.native.symbols.payload import PeRsdsIdentity
from qa.tests.runtime.windows_symbols._symbol_fixtures import _identity


def _config_path() -> Path:
    return runtime_paths.runtime_config_dir() / "blender_pdb.json"


def _write_config(payload: object) -> Path:
    config_path = _config_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(payload), encoding="utf-8")
    return config_path


def test_configured_pdb_dirs_put_current_blender_before_manual_and_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config"
    env_dir = tmp_path / "env_pdb"
    selected_dir = tmp_path / "selected_pdb"
    exe_dir = tmp_path / "blender"
    embedded_dir = tmp_path / "embedded"
    identity = _identity(embedded_dir / "blender.pdb")
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(config_dir))
    monkeypatch.setenv("NEXUS_BLENDER_PDB_DIR", str(env_dir))
    _write_config(
        {
            "schema_version": 2,
            "selections": {
                identity.key.upper(): {
                    "pdb_dir": str(selected_dir),
                    "source": "manual",
                }
            },
        }
    )

    dirs = pdb_dirs._configured_pdb_dirs(
        identity,
        exe_dir / "blender.exe",
    )

    assert dirs == (
        exe_dir.resolve(strict=False),
        selected_dir.resolve(strict=False),
        env_dir.resolve(strict=False),
        embedded_dir.resolve(strict=False),
    )


def test_legacy_top_level_selected_pdb_dir_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config"
    env_dir = tmp_path / "env_pdb"
    selected_dir = tmp_path / "selected_pdb"
    exe_dir = tmp_path / "blender"
    embedded_dir = tmp_path / "embedded"
    identity = _identity(embedded_dir / "blender.pdb")
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(config_dir))
    monkeypatch.setenv("NEXUS_BLENDER_PDB_DIR", str(env_dir))
    _write_config(
        {
            "schema_version": 1,
            "selected_pdb_dir": str(selected_dir),
        }
    )

    dirs = pdb_dirs._configured_pdb_dirs(
        identity,
        exe_dir / "blender.exe",
    )

    assert dirs == (
        exe_dir.resolve(strict=False),
        env_dir.resolve(strict=False),
        embedded_dir.resolve(strict=False),
    )
    assert pdb_dirs.selected_pdb_dir(identity) is None


@pytest.mark.parametrize("raw_schema_version", [None, 1, 3, "2"])
def test_non_v2_config_is_empty(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    raw_schema_version: object,
) -> None:
    config_dir = tmp_path / "config"
    selected_dir = tmp_path / "selected_pdb"
    current_identity = _identity(tmp_path / "current" / "blender.pdb")
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(config_dir))
    payload: dict[str, object] = {
        "selections": {
            current_identity.key.upper(): {
                "pdb_dir": str(selected_dir),
                "source": "manual",
            }
        }
    }
    if raw_schema_version is not None:
        payload["schema_version"] = raw_schema_version
    _write_config(payload)

    assert pdb_dirs.selected_pdb_dir(current_identity) is None


def test_selection_entry_legacy_selected_pdb_dir_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config"
    selected_dir = tmp_path / "selected_pdb"
    exe_dir = tmp_path / "blender"
    embedded_dir = tmp_path / "embedded"
    current_identity = _identity(embedded_dir / "blender.pdb")
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(config_dir))
    _write_config(
        {
            "schema_version": 2,
            "selections": {
                current_identity.key.upper(): {
                    "selected_pdb_dir": str(selected_dir),
                    "source": "manual",
                }
            },
        }
    )

    dirs = pdb_dirs._configured_pdb_dirs(current_identity, exe_dir / "blender.exe")

    assert dirs == (
        exe_dir.resolve(strict=False),
        embedded_dir.resolve(strict=False),
    )
    assert pdb_dirs.selected_pdb_dir(current_identity) is None


def test_selected_pdb_dir_ignores_broken_config(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config"
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(config_dir))
    config_path = _config_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text("{broken", encoding="utf-8")

    assert pdb_dirs.selected_pdb_dir() is None


def test_selected_pdb_dir_with_identity_does_not_fall_back_to_other_selection(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config"
    other_dir = tmp_path / "other_pdb"
    current_identity = _identity(tmp_path / "current" / "blender.pdb")
    other_identity = PeRsdsIdentity(
        pdb_guid="{00000000-0000-0000-0000-000000000001}",
        pdb_age=1,
        pdb_path=str(tmp_path / "other" / "blender.pdb"),
    )
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(config_dir))
    _write_config(
        {
            "schema_version": 2,
            "selections": {
                other_identity.key.upper(): {
                    "pdb_dir": str(other_dir),
                    "source": "manual",
                }
            },
        }
    )

    assert pdb_dirs.selected_pdb_dir(current_identity) is None
    assert pdb_dirs.selected_pdb_dir() is None


def test_clear_selected_pdb_dir_removes_selection(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    current_identity = _identity(tmp_path / "current" / "blender.pdb")
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(tmp_path / "config"))
    monkeypatch.setattr(symbol_identity, "_identity_for_current_blender", lambda: current_identity)
    pdb_dirs.remember_selected_pdb_dir(tmp_path / "selected_pdb")
    assert pdb_dirs.selected_pdb_dir(current_identity) is not None

    assert pdb_dirs.clear_selected_pdb_dir() is True
    assert pdb_dirs.selected_pdb_dir(current_identity) is None
    assert pdb_dirs.clear_selected_pdb_dir() is False


def test_remember_selected_pdb_dir_requires_current_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(tmp_path / "config"))
    monkeypatch.setattr(symbol_identity, "_identity_for_current_blender", lambda: None)

    with pytest.raises(BlenderSymbolResolverError) as exc_info:
        pdb_dirs.remember_selected_pdb_dir(tmp_path / "selected_pdb")

    assert exc_info.value.code is WebSessionErrorCode.SYMBOL_PDB_IDENTITY_MISSING
    assert not _config_path().exists()


def test_remember_selected_pdb_dir_wraps_config_write_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    current_identity = _identity(tmp_path / "current" / "blender.pdb")
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(tmp_path / "config"))
    monkeypatch.setattr(symbol_identity, "_identity_for_current_blender", lambda: current_identity)

    def open_failed(*_args: object, **_kwargs: object) -> object:
        raise OSError("permission denied")

    monkeypatch.setattr(pdb_dirs, "open", open_failed, raising=False)

    with pytest.raises(BlenderSymbolResolverError) as exc_info:
        pdb_dirs.remember_selected_pdb_dir(tmp_path / "selected_pdb")

    assert exc_info.value.code is WebSessionErrorCode.SYMBOL_CACHE_WRITE_FAILED


def test_remember_selected_pdb_dir_writes_pure_v2_config(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config"
    current_dir = tmp_path / "current_pdb"
    other_dir = tmp_path / "other_pdb"
    legacy_dir = tmp_path / "legacy_pdb"
    current_identity = _identity(tmp_path / "current" / "blender.pdb")
    other_identity = PeRsdsIdentity(
        pdb_guid="{00000000-0000-0000-0000-000000000001}",
        pdb_age=1,
        pdb_path=str(tmp_path / "other" / "blender.pdb"),
    )
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(config_dir))
    monkeypatch.setattr(symbol_identity, "_identity_for_current_blender", lambda: current_identity)
    _write_config(
        {
            "schema_version": 2,
            "selected_pdb_dir": str(legacy_dir),
            "selections": {
                other_identity.key.upper(): {
                    "pdb_dir": str(other_dir),
                    "selected_pdb_dir": str(legacy_dir),
                    "source": "manual",
                    "written_at_unix_ms": 123,
                    "extra": "ignored",
                },
                "{FFFFFFFF-FFFF-FFFF-FFFF-FFFFFFFFFFFF}:1": {
                    "selected_pdb_dir": str(legacy_dir),
                    "source": "manual",
                },
            },
        }
    )

    assert pdb_dirs.remember_selected_pdb_dir(current_dir) == current_dir.resolve(strict=False)

    payload = json.loads(_config_path().read_text(encoding="utf-8"))
    assert payload["schema_version"] == 2
    assert "selected_pdb_dir" not in payload
    selections = payload["selections"]
    assert set(selections) == {current_identity.key.upper(), other_identity.key.upper()}
    assert selections[current_identity.key.upper()]["pdb_dir"] == str(current_dir.resolve(strict=False))
    assert selections[other_identity.key.upper()] == {
        "pdb_dir": str(other_dir),
        "source": "manual",
        "written_at_unix_ms": 123,
    }
    assert all("selected_pdb_dir" not in entry for entry in selections.values())


def test_clear_selected_pdb_dir_without_identity_preserves_config(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config"
    current_dir = tmp_path / "current_pdb"
    current_identity = _identity(tmp_path / "current" / "blender.pdb")
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(config_dir))
    monkeypatch.setattr(symbol_identity, "_identity_for_current_blender", lambda: None)
    config_path = _write_config(
        {
            "schema_version": 2,
            "selections": {
                current_identity.key.upper(): {
                    "pdb_dir": str(current_dir),
                    "source": "manual",
                }
            },
        }
    )
    before = config_path.read_text(encoding="utf-8")

    assert pdb_dirs.clear_selected_pdb_dir() is False
    assert config_path.read_text(encoding="utf-8") == before


def test_clear_selected_pdb_dir_preserves_other_identity_selections(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "config"
    current_dir = tmp_path / "current_pdb"
    other_dir = tmp_path / "other_pdb"
    current_identity = _identity(tmp_path / "current" / "blender.pdb")
    other_identity = PeRsdsIdentity(
        pdb_guid="{00000000-0000-0000-0000-000000000001}",
        pdb_age=1,
        pdb_path=str(tmp_path / "other" / "blender.pdb"),
    )
    monkeypatch.setenv(runtime_identity.CONFIG_DIR_ENV_NAME, str(config_dir))
    _write_config(
        {
            "schema_version": 2,
            "selections": {
                current_identity.key.upper(): {
                    "pdb_dir": str(current_dir),
                    "source": "manual",
                },
                other_identity.key.upper(): {
                    "pdb_dir": str(other_dir),
                    "source": "manual",
                },
            },
        }
    )
    monkeypatch.setattr(symbol_identity, "_identity_for_current_blender", lambda: current_identity)

    assert pdb_dirs.clear_selected_pdb_dir() is True

    assert pdb_dirs.selected_pdb_dir(current_identity) is None
    assert pdb_dirs.selected_pdb_dir(other_identity) == other_dir.resolve(strict=False)


def test_select_pdb_dir_routes_candidate_through_windows_extended_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    pdb_dir = tmp_path / "deep" / "blender"
    pdb_dir.mkdir(parents=True)
    (pdb_dir / "blender.pdb").write_bytes(b"pdb")
    extended: list[Path] = []
    real_extended = fsutil._windows_extended_path

    def spy(path: Path) -> str:
        extended.append(path)
        return real_extended(path)

    monkeypatch.setattr(fsutil, "_windows_extended_path", spy)

    assert pdb_dirs._select_pdb_dir((pdb_dir,)) == pdb_dir
    assert pdb_dirs._existing_pdb_dirs((pdb_dir,)) == (pdb_dir,)
    # The candidate's blender.pdb is stat'd through _windows_extended_path on every
    # platform; spying the transform keeps the regression detectable everywhere.
    assert pdb_dir / "blender.pdb" in extended
