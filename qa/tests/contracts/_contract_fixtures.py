"""Shared builders for contract tests (same-directory import only)."""

from __future__ import annotations

from pathlib import Path

from nexus_web import web
from nexus_web.contracts.window import WebWindowSpec

__all__ = [
    "_window_spec",
    "_write_page",
]


def _write_page(root: Path, name: str = "index.html") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    page = root / name
    page.write_text("<html><head></head></html>", encoding="utf-8")
    return page


def _window_spec(path: str = "index.html") -> WebWindowSpec:
    return web.window(web.local_app(path), size=web.window_size((100, 80)))
