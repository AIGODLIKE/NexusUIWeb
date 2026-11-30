from __future__ import annotations

__all__ = [
    "_FailingForeachSource",
    "_FakeDType",
    "_FakeForeachSource",
    "_FakeMemmap",
    "_FlushFailingMemmap",
    "_ledger",
    "_session",
]

import struct
from collections.abc import Callable
from pathlib import Path
from typing import cast

from typing_extensions import override

from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect
from nexus_web.runtime.webui.resource.ledger import (
    WebResourceLedger,
)


class _FakeDType:
    def __init__(self, *, name: str = "float32", itemsize: int = 4, byteorder: str = "<") -> None:
        self.name = name
        self.itemsize = itemsize
        self.byteorder = byteorder


class _FakeFlags:
    def __init__(self, *, c_contiguous: bool = True) -> None:
        self.c_contiguous = c_contiguous


class _FakeClose:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _FakeMemmap:
    def __init__(
        self,
        path: Path,
        shape: tuple[int, ...],
        *,
        dtype: _FakeDType | None = None,
        flags: _FakeFlags | None = None,
    ) -> None:
        self.path = path
        self.dtype = dtype or _FakeDType()
        self.flags = flags or _FakeFlags()
        self.shape = shape
        self.nbytes = shape[0] * self.dtype.itemsize
        self._data = [0.0] * shape[0]
        self._mmap = _FakeClose()

    def __len__(self) -> int:
        return len(self._data)

    def __setitem__(self, index: int, value: float) -> None:
        self._data[index] = value

    def flush(self) -> None:
        self.path.write_bytes(struct.pack("<" + "f" * len(self._data), *self._data))


class _FlushFailingMemmap(_FakeMemmap):
    @override
    def flush(self) -> None:
        super().flush()
        raise OSError("flush failed")


class _FakeForeachSource:
    def __init__(self, values: tuple[float, ...]) -> None:
        self.values = values
        self.attributes: list[str] = []

    def foreach_get(self, attribute: str, target: object) -> None:
        self.attributes.append(attribute)
        memmap = cast(_FakeMemmap, target)
        for index, value in enumerate(self.values):
            memmap[index] = value


class _FailingForeachSource:
    def foreach_get(self, attribute: str, target: object) -> None:
        del attribute, target
        raise RuntimeError("foreach_get failed")


def _ledger(tmp_path: Path, *, clock: Callable[[], float] | None = None) -> WebResourceLedger:
    return WebResourceLedger(cache_root=tmp_path / "resources", store={}, clock=clock)


def _session(
    *,
    plugin_id: str = "plugin.resource",
    client_key: str = "client.resource",
) -> WebSessionInfo:
    return WebSessionInfo(
        session_id="session.resource",
        plugin_id=plugin_id,
        client_key=client_key,
        helper_key="helper.resource",
        browser_state_key="runtime/default",
        surface_id="surface.resource",
        source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        status=WebSessionStatus.RUNNING,
        slot=WebSlotInfo(slot_id=None, status=WebSlotStatus.EMPTY, message="empty"),
        rect=WebWindowRect(x=0, y=0, width=16, height=16),
        css_viewport_size=WebViewportSize(width=16, height=16),
        pixel_size=WebBackingPixelSize(width=16, height=16),
        scale_factor=1.0,
        browser_id=1,
        document_id="document.resource",
        current_url="file:///tmp/index.html",
        title=None,
        can_go_back=False,
        can_go_forward=False,
        loading=False,
        hidden=False,
        debug_name=None,
        created_at_monotonic=0.0,
        updated_at_monotonic=0.0,
        error_code=None,
        message="running",
        window_key="main",
        connection_epoch=1,
    )
