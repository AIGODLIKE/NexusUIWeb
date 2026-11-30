"""Lock the macOS clipboard readers' Objective-C ownership discipline.

Blender's main thread is not a Cocoa event loop, so no ambient autorelease
pool can be assumed. Both macOS clipboard readers must own an
NSAutoreleasePool for the whole read (covering every autoreleased object they
touch), and the one +1 object in the file-list reader (the alloc/init classes
array) must be released right after the pasteboard read returns. These scans
keep that structure from silently regressing; behavior is verified on a real
machine.
"""

from __future__ import annotations

from pathlib import Path

_EXTERNAL_FILE_CLIPBOARD = Path("nexus_web/backend/resource_io/external_file_clipboard.py")
_RESOURCE_CLIPBOARD = Path("nexus_web/backend/resource_io/clipboard/macos.py")


def _function_source(path: Path, function_name: str) -> str:
    source = path.read_text(encoding="utf-8")
    marker = f"def {function_name}("
    start = source.index(marker)
    rest = source[start + len(marker) :]
    next_def = rest.find("\ndef ")
    return rest if next_def < 0 else rest[:next_def]


def test_macos_file_paths_read_owns_autorelease_pool_and_releases_classes() -> None:
    body = _function_source(_EXTERNAL_FILE_CLIPBOARD, "_macos_clipboard_file_paths")

    assert 'msg0(cls("NSAutoreleasePool"), "alloc")' in body
    assert '"drain"' in body
    assert '"release"' in body
    # The classes array must be released after readObjectsForClasses, not leaked.
    assert body.index("readObjectsForClasses:") < body.index('"release"') < body.index('"drain"')


def test_macos_bitmap_read_owns_autorelease_pool() -> None:
    body = _function_source(_RESOURCE_CLIPBOARD, "read_clipboard_bitmap_png")

    assert 'msg0(cls("NSAutoreleasePool"), "alloc")' in body
    assert '"drain"' in body
