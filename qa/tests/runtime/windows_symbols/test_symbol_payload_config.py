from __future__ import annotations

from typing import cast

import pytest

from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.native.symbols import payload_config
from nexus_web.native.symbols.contract import REQUIRED_CONSTANT_NAMES, REQUIRED_OFFSET_NAMES
from nexus_web.native.symbols.models import BlenderSymbolResolverError
from nexus_web.native.symbols.payload import JsonObject, JsonValue


@pytest.mark.parametrize("offset_value", (-1, 0x1_0000_0000))
def test_offset_entries_rejects_values_outside_uint32(offset_value: int) -> None:
    # Prevents a same-user cache write from feeding negative or overflowing offsets
    # into native pointer arithmetic; only tracks the required-offset set.
    victim = sorted(REQUIRED_OFFSET_NAMES)[0]
    raw_offsets: dict[str, object] = {
        name: {"offset": 0x10 * (index + 1)} for index, name in enumerate(sorted(REQUIRED_OFFSET_NAMES))
    }
    raw_offsets[victim] = {"offset": offset_value}

    with pytest.raises(BlenderSymbolResolverError) as exc_info:
        payload_config._offset_entries(cast(JsonObject, cast(JsonValue, raw_offsets)))

    assert exc_info.value.code is WebSessionErrorCode.SYMBOL_REQUIRED_OFFSET_MISSING


@pytest.mark.parametrize("constant_value", (-1, 0x8000_0000))
def test_constant_entries_rejects_values_outside_int32(constant_value: int) -> None:
    # Prevents overflowing extracted constants from wrapping when copied into the
    # c_int32 native ABI field.
    victim = sorted(REQUIRED_CONSTANT_NAMES)[0]
    raw_constants: dict[str, object] = {
        name: {"value": index + 1} for index, name in enumerate(sorted(REQUIRED_CONSTANT_NAMES))
    }
    raw_constants[victim] = {"value": constant_value}

    with pytest.raises(BlenderSymbolResolverError) as exc_info:
        payload_config._constant_entries(cast(JsonObject, cast(JsonValue, raw_constants)))

    assert exc_info.value.code is WebSessionErrorCode.SYMBOL_REQUIRED_CONSTANT_MISSING
