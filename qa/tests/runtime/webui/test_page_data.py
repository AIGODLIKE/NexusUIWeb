"""The control channel carries bounded data, never a JavaScript program."""

from __future__ import annotations

import base64
from dataclasses import replace
from typing import cast

import pytest

from nexus_web.cef.page_data import (
    PAGE_DATA_MAX_BYTES,
    PAGE_DATA_MAX_COMMAND_BYTES,
    PAGE_DATA_MAX_ITEM_BYTES,
    PageDataMessage,
    PageDataRoute,
    PageDataTarget,
    format_page_data_command,
    page_data_batches,
)


def test_page_data_round_trips_unicode_and_code_as_opaque_data() -> None:
    body = '中文 😀 " \\ \n </script> window.stolen=true;'
    payload = base64.b64encode(body.encode()).decode()
    command = format_page_data_command(
        delivery_end=16,
        deadline_ms=5000,
        sequence=2,
        surface_id="surface",
        creation_sequence=2**63 + 1,
        target=PageDataTarget("文档", "context", 2**64 - 1, 2**63 + 2),
        messages=(PageDataMessage("response", payload),),
    )
    assert body not in command
    fields = command.split()
    assert fields[:7] == ["v2", "2", "surface", "page_data", str(2**64 - 1), str(2**63 + 1), str(2**63 + 2)]
    assert base64.b64decode(fields[7]).decode() == "文档"
    assert base64.b64decode(fields[-1]).decode() == body


def test_page_data_batches_are_bounded_and_preserve_fifo() -> None:
    messages = tuple(PageDataMessage("host", base64.b64encode(str(index).encode()).decode()) for index in range(33))
    batches = list(page_data_batches(messages))
    assert list(map(len, batches)) == [16, 16, 1]
    assert tuple(message for batch in batches for message in batch) == messages
    large = PageDataMessage("response", "YWFh" * (PAGE_DATA_MAX_ITEM_BYTES // 4))
    assert list(page_data_batches((large, large))) == [(large,), (large,)]
    assert sum(len(item.payload) for item in (large, large)) > PAGE_DATA_MAX_BYTES
    command = format_page_data_command(
        delivery_end=16,
        deadline_ms=5000,
        sequence=1,
        surface_id="s" * 64,
        creation_sequence=2**64 - 1,
        target=PageDataTarget("d" * 128, "c" * 128, 2**64 - 1, 2**64 - 1),
        messages=(large,),
    )
    assert len(command.encode()) < PAGE_DATA_MAX_COMMAND_BYTES


@pytest.mark.parametrize(
    "payload",
    ["", "a", 'a"b', "AAAA=AAA", "AAAA===", "A" * (PAGE_DATA_MAX_ITEM_BYTES + 4)],
    ids=["empty", "short", "quote", "padding-middle", "padding-long", "oversized"],
)
def test_page_data_rejects_invalid_or_oversized_encoding(payload: str) -> None:
    with pytest.raises(ValueError):
        PageDataMessage("host", payload)


def test_page_data_rejects_unknown_routes_and_incomplete_identity() -> None:
    with pytest.raises(ValueError):
        PageDataMessage(cast(PageDataRoute, "eval"), "YQ==")
    target = PageDataTarget("doc", "ctx", 1, 1)
    for sequence, surface in ((2**32, "s"), (0, "s"), (1, "-")):
        with pytest.raises(ValueError):
            format_page_data_command(
                delivery_end=16,
                deadline_ms=5000,
                sequence=sequence,
                surface_id=surface,
                creation_sequence=1,
                target=target,
                messages=(PageDataMessage("host", "YQ=="),),
            )
    for bad in (
        replace(target, helper_epoch=0),
        replace(target, page_generation=-1),
        replace(target, context_token=""),
        replace(target, document_id="d" * 129),
    ):
        with pytest.raises(ValueError):
            format_page_data_command(
                delivery_end=16,
                deadline_ms=5000,
                sequence=1,
                surface_id="s",
                creation_sequence=1,
                target=bad,
                messages=(PageDataMessage("host", "YQ=="),),
            )
