from __future__ import annotations

import struct
import uuid
from pathlib import Path

import pytest

from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.native.symbols import payload


def _write_minimal_pe_with_rsds(path: Path, *, pe32_plus: bool) -> uuid.UUID:
    guid = uuid.UUID("{12345678-1234-5678-9ABC-123456789ABC}")
    data = bytearray(0x500)
    pe_offset = 0x80
    optional_size = 240 if pe32_plus else 224
    data_dir_offset = 112 if pe32_plus else 96
    section_offset = pe_offset + 24 + optional_size
    debug_rva = 0x1100
    debug_file_offset = 0x300
    codeview_pointer = 0x340
    codeview = b"RSDS" + guid.bytes_le + struct.pack("<I", 7) + b"C:/build/blender.pdb\0"

    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, pe_offset)
    data[pe_offset : pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", data, pe_offset + 4, 0x8664, 1, 0, 0, 0, optional_size, 0)
    struct.pack_into("<H", data, pe_offset + 24, 0x20B if pe32_plus else 0x10B)
    struct.pack_into("<II", data, pe_offset + 24 + data_dir_offset + 6 * 8, debug_rva, 28)
    data[section_offset : section_offset + 8] = b".rdata\0\0"
    struct.pack_into("<IIII", data, section_offset + 8, 0x300, 0x1000, 0x300, 0x200)
    struct.pack_into("<IIHHIIII", data, debug_file_offset, 0, 0, 0, 0, 2, len(codeview), 0, codeview_pointer)
    data[codeview_pointer : codeview_pointer + len(codeview)] = codeview
    path.write_bytes(data)
    return guid


@pytest.mark.parametrize("pe32_plus", (False, True))
def test_read_pe_rsds_reads_minimal_pe32_and_pe32_plus(tmp_path: Path, pe32_plus: bool) -> None:
    exe = tmp_path / "blender.exe"
    guid = _write_minimal_pe_with_rsds(exe, pe32_plus=pe32_plus)

    identity = payload.read_pe_rsds(exe)

    assert identity.pdb_guid == "{" + str(guid).upper() + "}"
    assert identity.pdb_age == 7
    assert identity.pdb_path == "C:/build/blender.pdb"


def test_rva_to_file_offset_rejects_virtual_only_section_tail() -> None:
    sections = [
        {
            "virtual_address": 0x1000,
            "virtual_size": 0x300,
            "raw_size": 0x100,
            "raw_pointer": 0x200,
        }
    ]

    assert payload.rva_to_file_offset(sections, 0x10F0) == 0x2F0
    assert payload.rva_to_file_offset(sections, 0x1100) is None


def test_read_pe_rsds_wraps_malformed_optional_header(tmp_path: Path) -> None:
    exe = tmp_path / "blender.exe"
    data = bytearray(0x100)
    pe_offset = 0x40
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, pe_offset)
    data[pe_offset : pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", data, pe_offset + 4, 0x8664, 1, 0, 0, 0, 2, 0)
    struct.pack_into("<H", data, pe_offset + 24, 0x20B)
    exe.write_bytes(data)

    with pytest.raises(payload.SymbolPayloadError) as exc_info:
        payload.read_pe_rsds(exe)

    assert exc_info.value.code is WebSessionErrorCode.SYMBOL_PDB_IDENTITY_MISSING
