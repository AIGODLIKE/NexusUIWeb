"""Image export keeps the scene settings intact, including on save failure."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus_web.backend.resource_io import images


class _ImageSettings:
    def __init__(self, file_format: str, depth: str, mode: str) -> None:
        self._file_format = file_format
        self.color_depth = depth
        self.color_mode = mode

    @property
    def file_format(self) -> str:
        return self._file_format

    @file_format.setter
    def file_format(self, value: str) -> None:
        self._file_format = value
        if value == "PNG" and self.color_depth == "32":
            self.color_depth = "16"


@pytest.mark.parametrize("file_format,depth,mode", [("JPEG", "8", "RGB"), ("OPEN_EXR", "32", "RGBA")])
@pytest.mark.parametrize("failure", [None, RuntimeError, TypeError])
def test_png_export_restores_scene_after_save(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    file_format: str,
    depth: str,
    mode: str,
    failure: type[Exception] | None,
) -> None:
    settings = _ImageSettings(file_format, depth, mode)
    scene = SimpleNamespace(render=SimpleNamespace(image_settings=settings))
    monkeypatch.setattr(images, "_current_scene", lambda: scene)
    calls: list[str] = []

    def save_render(path: str, *, scene: object | None = None) -> None:
        del scene
        calls.append(path)
        assert settings.file_format == "PNG"
        Path(path).write_bytes(b"partial" if failure else b"png payload")
        if failure:
            raise failure("controlled save failure")

    image = SimpleNamespace(save_render=save_render)
    destination = tmp_path / "image.png"
    if failure:
        with pytest.raises(failure, match="controlled save failure"):
            images.export_blender_image_png(image, destination)
        assert not destination.exists()
    else:
        images.export_blender_image_png(image, destination)
        assert destination.read_bytes() == b"png payload"
    assert len(calls) == (2 if failure is TypeError else 1)
    assert (settings.file_format, settings.color_depth, settings.color_mode) == (file_format, depth, mode)
    assert not destination.with_name(f"{destination.name}.png").exists()


def test_png_export_supports_save_without_scene_keyword(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _ImageSettings("JPEG", "8", "RGB")
    scene = SimpleNamespace(render=SimpleNamespace(image_settings=settings))
    monkeypatch.setattr(images, "_current_scene", lambda: scene)

    def save_render(path: str) -> None:
        assert settings.file_format == "PNG"
        Path(path).write_bytes(b"png payload")

    destination = tmp_path / "image.png"
    images.export_blender_image_png(SimpleNamespace(save_render=save_render), destination)
    assert destination.read_bytes() == b"png payload"
    assert settings.file_format == "JPEG"
    assert not destination.with_name(f"{destination.name}.png").exists()
