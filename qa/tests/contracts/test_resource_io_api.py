from __future__ import annotations

import pytest

from nexus_web import WebOperationError, web
from nexus_web.contracts.window import (
    WebResourceExportsSpec,
    WebResourceImportsSpec,
    WebResourceIOSpec,
)


def test_resource_imports_normalizes_policy() -> None:
    policy = web.resource_imports(
        accept=("IMAGE/PNG; charset=utf-8", " image/svg+xml "),
        sources=("drop", "drop", "paste_image"),
        max_files=3,
        max_file_bytes=1024,
        max_batch_bytes=4096,
        directory_recursive=True,
        max_directory_files=10,
    )

    assert policy == WebResourceImportsSpec(
        accept=("image/png", "image/svg+xml"),
        sources=("drop", "paste_image"),
        max_files=3,
        max_file_bytes=1024,
        max_batch_bytes=4096,
        directory_recursive=True,
        max_directory_files=10,
    )


def test_resource_imports_rejects_invalid_policy() -> None:
    with pytest.raises(WebOperationError, match="non-empty tuple"):
        web.resource_imports(accept=())
    with pytest.raises(WebOperationError, match="known Resource IO source"):
        web.resource_imports(sources=("hover",))  # type: ignore[arg-type]
    with pytest.raises(WebOperationError, match="greater than or equal"):
        web.resource_imports(max_file_bytes=8, max_batch_bytes=7)


def test_resource_exports_normalizes_policy() -> None:
    policy = web.resource_exports(
        accept=(" APPLICATION/JSON ",),
        max_file_bytes=2048,
        max_batch_bytes=8192,
        overwrite="RENAME",  # type: ignore[arg-type]
    )

    assert policy == WebResourceExportsSpec(
        accept=("application/json",),
        max_file_bytes=2048,
        max_batch_bytes=8192,
        overwrite="rename",
    )


def test_resource_exports_enforces_upload_limits() -> None:
    with pytest.raises(WebOperationError, match="64 MiB upload limit"):
        web.resource_exports(max_file_bytes=64 * 1024 * 1024 + 1)
    with pytest.raises(WebOperationError, match="upload batch budget"):
        web.resource_exports(max_batch_bytes=256 * 1024 * 1024 + 1)
    with pytest.raises(WebOperationError, match="greater than or equal"):
        web.resource_exports(max_file_bytes=4096, max_batch_bytes=2048)
    with pytest.raises(WebOperationError, match="confirm"):
        web.resource_exports(overwrite="silent")  # type: ignore[arg-type]


def test_resource_io_requires_at_least_one_side() -> None:
    with pytest.raises(WebOperationError, match="requires imports"):
        web.resource_io()


def test_resource_io_combines_sides() -> None:
    imports = web.resource_imports()
    exports = web.resource_exports()
    io = web.resource_io(imports=imports, exports=exports)

    assert io == WebResourceIOSpec(imports=imports, exports=exports)


def test_window_rejects_external_files_and_resource_io_conflict() -> None:
    with pytest.raises(WebOperationError, match="cannot declare both"):
        web.window(
            web.local_app("index.html"),
            size=web.window_size((100, 80)),
            external_files=web.external_files(),
            resource_io=web.resource_io(imports=web.resource_imports()),
        )


def test_window_accepts_resource_io() -> None:
    io = web.resource_io(imports=web.resource_imports())
    spec = web.window(
        web.local_app("index.html"),
        size=web.window_size((100, 80)),
        resource_io=io,
    )

    assert spec.resource_io == io
    assert spec.external_files is None
