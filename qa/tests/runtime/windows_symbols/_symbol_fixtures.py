from __future__ import annotations

from pathlib import Path
from typing import cast

from nexus_web.native.symbols.contract import (
    REQUIRED_CONSTANT_NAMES,
    REQUIRED_OFFSET_NAMES,
    REQUIRED_SYMBOL_NAMES,
)
from nexus_web.native.symbols.models import _EXTRACTOR_BUILD_VERSION
from nexus_web.native.symbols.payload import PINNED_STABLE_CONSTANT_NAMES, JsonObject, PeRsdsIdentity

__all__ = (
    "_complete_extractor_payload",
    "_identity",
)


def _identity(pdb_path: Path) -> PeRsdsIdentity:
    return PeRsdsIdentity(
        pdb_guid="{12345678-1234-5678-9ABC-123456789ABC}",
        pdb_age=7,
        pdb_path=str(pdb_path),
    )


def _complete_extractor_payload(identity: PeRsdsIdentity) -> dict[str, object]:
    # Reuse the production pinned-constant set so this fixture cannot drift from
    # what payload_from_extractor accepts for pinned_stable_enum evidence.
    pinned_constants = PINNED_STABLE_CONSTANT_NAMES
    symbols: dict[str, JsonObject] = {
        name: {
            "rva": 0x1000 + index,
            "confidence": "high",
            "evidence": {"source": "pdb", "strategy": "pdb_symbol_rva", "candidate_count": 1},
        }
        for index, name in enumerate(sorted(REQUIRED_SYMBOL_NAMES))
    }
    offsets: dict[str, JsonObject] = {
        name: {
            "offset": 0x10 * (index + 1),
            "offset_hex": hex(0x10 * (index + 1)),
            "confidence": "high",
            "evidence": {"source": "binary", "strategy": "test", "candidate_count": 1},
        }
        for index, name in enumerate(sorted(REQUIRED_OFFSET_NAMES))
    }
    constants: dict[str, JsonObject] = {
        name: {
            "value": index,
            "confidence": "medium" if name in pinned_constants else "high",
            "evidence": {
                "source": "pinned_stable_enum" if name in pinned_constants else "binary",
                "strategy": "test",
                "candidate_count": 1,
            },
        }
        for index, name in enumerate(sorted(REQUIRED_CONSTANT_NAMES))
    }
    for name in ("vk_texture.device_format", "vk_texture.image"):
        entry = offsets[name]
        entry.update(
            candidate_count=1, strategy="vktexture_argument_store", function_rva=0x1000, instruction_rva=0x1010
        )
        cast(JsonObject, entry["evidence"]).update(
            strategy="vktexture_argument_store",
            function_rva=0x1000,
            instruction_rva=0x1010,
            base_offset=0x2C,
            base_function_rva=0x2000,
            store_bits=64 if name.endswith("image") else 8,
            parameter_index=2 if name.endswith("image") else 4,
        )
    for name, strategy in (
        ("texture_format_unorm_8_8_8_8", "texture_format_named_data"),
        ("gpu_shader_3d_image", "shader_name_dispatch"),
    ):
        entry = constants[name]
        entry.update(candidate_count=1, strategy=strategy, function_rva=0x1000, instruction_rva=0x1010)
        cast(JsonObject, entry["evidence"]).update(
            strategy=strategy, function_rva=0x1000, instruction_rva=0x1010, table_rva=0x3000, table_entries=64
        )
    payload: dict[str, object] = {
        "ok": True,
        "extractor_build": _EXTRACTOR_BUILD_VERSION,
        "pdb_guid": identity.pdb_guid,
        "pdb_age": identity.pdb_age,
        "symbols": symbols,
        "offsets": offsets,
        "constants": constants,
    }
    return payload
