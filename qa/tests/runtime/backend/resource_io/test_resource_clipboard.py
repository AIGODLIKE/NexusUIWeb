"""Pure-logic tests for resource_clipboard_windows.py.

Only the BITMAPINFOHEADER parsing and DIB -> .bmp-file-bytes wrapping are
covered here: no bpy, no system clipboard, no ctypes/COM calls. The
macOS NSPasteboard path (in resource_clipboard.py) and the Windows WIC
conversion pipeline require a real system clipboard / COM runtime and are
left to real-machine verification (see the module docstring in
resource_clipboard_windows.py).
"""

from __future__ import annotations

import struct

from nexus_web.backend.resource_io.clipboard import windows_dib as clipboard_module

_BITMAPINFOHEADER_FORMAT = "<IiiHHIIiiII"
_BITMAPINFOHEADER_SIZE = struct.calcsize(_BITMAPINFOHEADER_FORMAT)


def _pack_bitmapinfoheader(**overrides: int) -> bytes:
    fields: dict[str, int] = {
        "header_size": _BITMAPINFOHEADER_SIZE,
        "width": 2,
        "height": 3,
        "planes": 1,
        "bit_count": 24,
        "compression": 0,
        "size_image": 0,
        "x_pels_per_meter": 0,
        "y_pels_per_meter": 0,
        "clr_used": 0,
        "clr_important": 0,
    }
    fields.update(overrides)
    return struct.pack(
        _BITMAPINFOHEADER_FORMAT,
        fields["header_size"],
        fields["width"],
        fields["height"],
        fields["planes"],
        fields["bit_count"],
        fields["compression"],
        fields["size_image"],
        fields["x_pels_per_meter"],
        fields["y_pels_per_meter"],
        fields["clr_used"],
        fields["clr_important"],
    )


# ---------------------------------------------------------------------------
# parse_dib_info_header
# ---------------------------------------------------------------------------


def test_parse_dib_info_header_reads_known_fields() -> None:
    header_bytes = _pack_bitmapinfoheader(width=4, height=-3, bit_count=32, compression=0)

    header = clipboard_module.parse_dib_info_header(header_bytes)

    assert header is not None
    assert header.header_size == _BITMAPINFOHEADER_SIZE
    assert header.width == 4
    assert header.height == -3  # negative => top-down DIB
    assert header.planes == 1
    assert header.bit_count == 32
    assert header.compression == 0


def test_parse_dib_info_header_rejects_short_buffer() -> None:
    assert clipboard_module.parse_dib_info_header(b"\x00" * 10) is None


def test_parse_dib_info_header_rejects_invalid_bit_count() -> None:
    header_bytes = _pack_bitmapinfoheader(bit_count=7)

    assert clipboard_module.parse_dib_info_header(header_bytes) is None


def test_parse_dib_info_header_rejects_non_positive_width() -> None:
    assert clipboard_module.parse_dib_info_header(_pack_bitmapinfoheader(width=0)) is None
    assert clipboard_module.parse_dib_info_header(_pack_bitmapinfoheader(width=-1)) is None


def test_parse_dib_info_header_rejects_zero_height() -> None:
    assert clipboard_module.parse_dib_info_header(_pack_bitmapinfoheader(height=0)) is None


def test_parse_dib_info_header_rejects_unexpected_plane_count() -> None:
    assert clipboard_module.parse_dib_info_header(_pack_bitmapinfoheader(planes=2)) is None


def test_parse_dib_info_header_rejects_header_size_smaller_than_bitmapinfoheader() -> None:
    assert clipboard_module.parse_dib_info_header(_pack_bitmapinfoheader(header_size=12)) is None


def test_parse_dib_info_header_rejects_when_declared_header_size_exceeds_buffer() -> None:
    header_bytes = _pack_bitmapinfoheader(header_size=_BITMAPINFOHEADER_SIZE + 16)

    assert clipboard_module.parse_dib_info_header(header_bytes) is None


def test_parse_dib_info_header_accepts_extended_header_size_with_matching_buffer() -> None:
    # BITMAPV4HEADER (108 bytes) only appends fields after the classic 40-byte
    # prefix, so as long as the buffer actually holds that many bytes the
    # classic-prefix fields must still parse correctly.
    header_bytes = _pack_bitmapinfoheader(header_size=108) + b"\x00" * (108 - _BITMAPINFOHEADER_SIZE)

    header = clipboard_module.parse_dib_info_header(header_bytes)

    assert header is not None
    assert header.header_size == 108


# ---------------------------------------------------------------------------
# _dib_pixel_array_offset
# ---------------------------------------------------------------------------


def test_dib_pixel_array_offset_no_palette_for_high_bit_depth() -> None:
    header = clipboard_module.parse_dib_info_header(_pack_bitmapinfoheader(bit_count=24))
    assert header is not None

    assert clipboard_module._dib_pixel_array_offset(header) == _BITMAPINFOHEADER_SIZE


def test_dib_pixel_array_offset_defaults_palette_size_from_bit_count() -> None:
    # clr_used == 0 means "use the default palette size", i.e. 1 << bit_count.
    header = clipboard_module.parse_dib_info_header(_pack_bitmapinfoheader(bit_count=8, clr_used=0))
    assert header is not None

    assert clipboard_module._dib_pixel_array_offset(header) == _BITMAPINFOHEADER_SIZE + 256 * 4


def test_dib_pixel_array_offset_uses_explicit_clr_used() -> None:
    header = clipboard_module.parse_dib_info_header(_pack_bitmapinfoheader(bit_count=8, clr_used=5))
    assert header is not None

    assert clipboard_module._dib_pixel_array_offset(header) == _BITMAPINFOHEADER_SIZE + 5 * 4


def test_dib_pixel_array_offset_accounts_for_bitfields_masks() -> None:
    header = clipboard_module.parse_dib_info_header(_pack_bitmapinfoheader(bit_count=16, compression=3))
    assert header is not None

    assert clipboard_module._dib_pixel_array_offset(header) == _BITMAPINFOHEADER_SIZE + 3 * 4


def test_dib_pixel_array_offset_accounts_for_alpha_bitfields_masks() -> None:
    header = clipboard_module.parse_dib_info_header(_pack_bitmapinfoheader(bit_count=32, compression=6))
    assert header is not None

    assert clipboard_module._dib_pixel_array_offset(header) == _BITMAPINFOHEADER_SIZE + 4 * 4


def test_dib_pixel_array_offset_bitfields_masks_only_apply_to_plain_header_size() -> None:
    # Extended headers (V2+) embed the channel masks as header fields instead
    # of trailing DWORDs, so no extra bytes should be added here.
    header_bytes = _pack_bitmapinfoheader(header_size=52, bit_count=16, compression=3) + b"\x00" * 12
    header = clipboard_module.parse_dib_info_header(header_bytes)
    assert header is not None

    assert clipboard_module._dib_pixel_array_offset(header) == 52


# ---------------------------------------------------------------------------
# build_bmp_file_bytes
# ---------------------------------------------------------------------------


def test_build_bmp_file_bytes_wraps_24bpp_dib_with_no_palette() -> None:
    header_bytes = _pack_bitmapinfoheader(width=1, height=1, bit_count=24)
    pixel_bytes = b"\x11\x22\x33\x00"  # one BGR pixel padded to a 4-byte row stride
    dib_bytes = header_bytes + pixel_bytes

    bmp_bytes = clipboard_module.build_bmp_file_bytes(dib_bytes)

    assert bmp_bytes is not None
    assert bmp_bytes[:2] == b"BM"
    (file_size,) = struct.unpack_from("<I", bmp_bytes, 2)
    assert file_size == 14 + len(dib_bytes)
    (pixel_data_offset,) = struct.unpack_from("<I", bmp_bytes, 10)
    assert pixel_data_offset == 14 + _BITMAPINFOHEADER_SIZE  # file header + BITMAPINFOHEADER, no palette
    assert bmp_bytes[pixel_data_offset:] == pixel_bytes
    assert bmp_bytes[14:] == dib_bytes


def test_build_bmp_file_bytes_accounts_for_8bpp_palette() -> None:
    header_bytes = _pack_bitmapinfoheader(width=1, height=1, bit_count=8, clr_used=2)
    palette_bytes = b"\x00\x00\x00\x00" + b"\xff\xff\xff\x00"  # 2 RGBQUAD entries
    pixel_bytes = b"\x01\x00\x00\x00"  # 1 index byte padded to a 4-byte row stride
    dib_bytes = header_bytes + palette_bytes + pixel_bytes

    bmp_bytes = clipboard_module.build_bmp_file_bytes(dib_bytes)

    assert bmp_bytes is not None
    (pixel_data_offset,) = struct.unpack_from("<I", bmp_bytes, 10)
    assert pixel_data_offset == 14 + _BITMAPINFOHEADER_SIZE + len(palette_bytes)


def test_build_bmp_file_bytes_accounts_for_bitfields_masks() -> None:
    header_bytes = _pack_bitmapinfoheader(width=1, height=1, bit_count=16, compression=3)
    masks = struct.pack("<III", 0xF800, 0x07E0, 0x001F)  # 565 bitfield masks
    pixel_bytes = b"\x00\x00"
    dib_bytes = header_bytes + masks + pixel_bytes

    bmp_bytes = clipboard_module.build_bmp_file_bytes(dib_bytes)

    assert bmp_bytes is not None
    (pixel_data_offset,) = struct.unpack_from("<I", bmp_bytes, 10)
    assert pixel_data_offset == 14 + _BITMAPINFOHEADER_SIZE + 12


def test_build_bmp_file_bytes_accepts_top_down_negative_height() -> None:
    header_bytes = _pack_bitmapinfoheader(width=1, height=-1, bit_count=24)
    dib_bytes = header_bytes + b"\x11\x22\x33\x00"

    bmp_bytes = clipboard_module.build_bmp_file_bytes(dib_bytes)

    assert bmp_bytes is not None
    assert bmp_bytes[:2] == b"BM"


def test_build_bmp_file_bytes_rejects_truncated_payload() -> None:
    # clr_used=1 claims a palette entry that never actually follows the header.
    header_bytes = _pack_bitmapinfoheader(width=1, height=1, bit_count=8, clr_used=1)

    assert clipboard_module.build_bmp_file_bytes(header_bytes) is None


def test_build_bmp_file_bytes_rejects_invalid_dib_bytes() -> None:
    assert clipboard_module.build_bmp_file_bytes(b"not a dib") is None


def test_build_bmp_file_bytes_with_preparsed_header_matches_auto_parse() -> None:
    header_bytes = _pack_bitmapinfoheader(width=1, height=1, bit_count=24)
    dib_bytes = header_bytes + b"\x11\x22\x33\x00"
    header = clipboard_module.parse_dib_info_header(dib_bytes)
    assert header is not None

    assert clipboard_module.build_bmp_file_bytes(dib_bytes, header=header) == clipboard_module.build_bmp_file_bytes(
        dib_bytes
    )
