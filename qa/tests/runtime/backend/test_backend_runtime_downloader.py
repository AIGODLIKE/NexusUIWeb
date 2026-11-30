from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from nexus_web import backend as blender_backend
from nexus_web.backend import (
    environment as backend_environment,
)
from nexus_web.backend.runtime_downloader import picker as backend_runtime_downloader


def test_current_blender_binary_path_returns_app_binary_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    blender_exe = tmp_path / "blender.exe"
    module = ModuleType("bpy")
    module.__dict__["app"] = SimpleNamespace(binary_path=str(blender_exe))
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: module)

    assert blender_backend.current_blender_binary_path() == blender_exe


def test_runtime_zip_picker_uninstall_clears_pending_callback_and_is_repeatable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_class = type("FirstRuntimeZipPicker", (), {})
    second_class = type("SecondRuntimeZipPicker", (), {})
    chosen: list[Path | None] = []
    unregistered: list[type[object]] = []
    monkeypatch.setattr(backend_runtime_downloader, "_picker_callbacks", {"pending": chosen.append})
    monkeypatch.setattr(backend_runtime_downloader, "_picker_operator_class", first_class)
    monkeypatch.setattr(backend_runtime_downloader, "unregister_blender_class", unregistered.append)

    backend_runtime_downloader.uninstall_runtime_zip_picker()
    backend_runtime_downloader._finish_zip_picker("pending", "/tmp/runtime.zip")
    backend_runtime_downloader.uninstall_runtime_zip_picker()

    assert chosen == []
    assert unregistered == [first_class]
    assert backend_runtime_downloader._picker_operator_class is None

    backend_runtime_downloader._picker_operator_class = second_class
    backend_runtime_downloader.uninstall_runtime_zip_picker()
    assert unregistered == [first_class, second_class]
    assert backend_runtime_downloader._picker_operator_class is None


def test_runtime_zip_picker_registration_rolls_back_partially_registered_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    operator_class = type("RuntimeZipPicker", (), {})
    registered: list[type[object]] = []
    monkeypatch.setattr(backend_runtime_downloader, "_picker_operator_class", None)

    def register_then_fail(cls: type[object]) -> None:
        registered.append(cls)
        raise RuntimeError("picker registration failed")

    def unregister(cls: type[object]) -> None:
        registered.remove(cls)

    monkeypatch.setattr(backend_runtime_downloader, "register_blender_class", register_then_fail)
    monkeypatch.setattr(backend_runtime_downloader, "unregister_blender_class", unregister)

    with pytest.raises(RuntimeError, match="picker registration failed"):
        backend_runtime_downloader._register_runtime_zip_picker_class(operator_class)

    assert registered == []
    assert backend_runtime_downloader._picker_operator_class is None


def test_runtime_zip_picker_uninstall_retains_registered_class_for_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    operator_class = type("RuntimeZipPicker", (), {})
    monkeypatch.setattr(backend_runtime_downloader, "_picker_callbacks", {"pending": object()})
    monkeypatch.setattr(backend_runtime_downloader, "_picker_operator_class", operator_class)

    def fail_unregister(_cls: type[object]) -> None:
        raise RuntimeError("picker cleanup failed")

    def class_is_registered(_cls: type[object]) -> bool:
        return True

    monkeypatch.setattr(backend_runtime_downloader, "unregister_blender_class", fail_unregister)
    monkeypatch.setattr(backend_runtime_downloader, "is_blender_class_registered", class_is_registered)

    with pytest.raises(RuntimeError, match="picker cleanup failed"):
        backend_runtime_downloader.uninstall_runtime_zip_picker()

    assert backend_runtime_downloader._picker_callbacks == {}
    assert backend_runtime_downloader._picker_operator_class is operator_class


def test_runtime_zip_picker_uninstall_accepts_unregister_error_after_class_is_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    operator_class = type("RuntimeZipPicker", (), {})
    monkeypatch.setattr(backend_runtime_downloader, "_picker_callbacks", {})
    monkeypatch.setattr(backend_runtime_downloader, "_picker_operator_class", operator_class)

    def fail_unregister(_cls: type[object]) -> None:
        raise RuntimeError("late unregister error")

    def class_is_registered(_cls: type[object]) -> bool:
        return False

    monkeypatch.setattr(backend_runtime_downloader, "unregister_blender_class", fail_unregister)
    monkeypatch.setattr(backend_runtime_downloader, "is_blender_class_registered", class_is_registered)

    backend_runtime_downloader.uninstall_runtime_zip_picker()

    assert backend_runtime_downloader._picker_operator_class is None
