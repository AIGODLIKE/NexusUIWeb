from __future__ import annotations

import struct
from pathlib import Path

import pytest

from nexus_web.build_scripts.windows.package_runtime import (
    WindowsRuntimePackagingError,
    check_helper_dependencies,
)
from nexus_web.build_scripts.windows.pe_imports import PeImportError, read_imported_dlls
from nexus_web.runtime.availability.package.windows import WINDOWS_HELPER_EXE_NAME


def _minimal_pe_with_imports(*, pe32_plus: bool, imports: tuple[str, ...]) -> bytearray:
    data = bytearray(0x700)
    pe_offset = 0x80
    optional_size = 240 if pe32_plus else 224
    data_dir_offset = 112 if pe32_plus else 96
    section_offset = pe_offset + 24 + optional_size
    section_rva = 0x1000
    section_raw_pointer = 0x200
    import_rva = section_rva + 0x100 if imports else 0
    import_offset = section_raw_pointer + 0x100
    name_rva = section_rva + 0x180
    name_offset = section_raw_pointer + 0x180

    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, pe_offset)
    data[pe_offset : pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", data, pe_offset + 4, 0x8664, 1, 0, 0, 0, optional_size, 0)
    struct.pack_into("<H", data, pe_offset + 24, 0x20B if pe32_plus else 0x10B)
    struct.pack_into("<I", data, pe_offset + 24 + data_dir_offset - 4, 16)
    struct.pack_into("<II", data, pe_offset + 24 + data_dir_offset + 8, import_rva, 0)
    data[section_offset : section_offset + 8] = b".rdata\0\0"
    struct.pack_into("<IIII", data, section_offset + 8, 0x400, section_rva, 0x400, section_raw_pointer)

    for index, dll_name in enumerate(imports):
        encoded = dll_name.encode("ascii") + b"\0"
        struct.pack_into("<IIIII", data, import_offset + index * 20, 0, 0, 0, name_rva, 0)
        data[name_offset : name_offset + len(encoded)] = encoded
        name_rva += len(encoded)
        name_offset += len(encoded)
    return data


@pytest.mark.parametrize("pe32_plus", (False, True))
def test_read_imported_dlls_reads_minimal_pe32_and_pe32_plus(tmp_path: Path, pe32_plus: bool) -> None:
    exe = tmp_path / "helper.exe"
    exe.write_bytes(_minimal_pe_with_imports(pe32_plus=pe32_plus, imports=("zlib.dll", "KERNEL32.dll")))

    assert read_imported_dlls(exe) == ("KERNEL32.dll", "zlib.dll")


def test_read_imported_dlls_returns_empty_when_import_directory_is_absent(tmp_path: Path) -> None:
    exe = tmp_path / "helper.exe"
    exe.write_bytes(_minimal_pe_with_imports(pe32_plus=True, imports=()))

    assert read_imported_dlls(exe) == ()


def test_read_imported_dlls_returns_empty_when_import_directory_index_is_absent(tmp_path: Path) -> None:
    exe = tmp_path / "helper.exe"
    data = _minimal_pe_with_imports(pe32_plus=True, imports=("zlib.dll",))
    struct.pack_into("<I", data, 0x80 + 24 + 112 - 4, 1)
    exe.write_bytes(data)

    assert read_imported_dlls(exe) == ()


def test_read_imported_dlls_rejects_optional_header_without_import_directory(tmp_path: Path) -> None:
    exe = tmp_path / "helper.exe"
    data = _minimal_pe_with_imports(pe32_plus=True, imports=("zlib.dll",))
    struct.pack_into("<H", data, 0x80 + 4 + 16, 114)
    exe.write_bytes(data)

    with pytest.raises(PeImportError, match="outside the PE optional header"):
        read_imported_dlls(exe)


def test_read_imported_dlls_rejects_optional_header_without_data_directory_count(tmp_path: Path) -> None:
    exe = tmp_path / "helper.exe"
    data = _minimal_pe_with_imports(pe32_plus=True, imports=("zlib.dll",))
    struct.pack_into("<H", data, 0x80 + 4 + 16, 110)
    exe.write_bytes(data)

    with pytest.raises(PeImportError, match="PE data directory count is outside the PE optional header"):
        read_imported_dlls(exe)


def test_read_imported_dlls_rejects_non_pe_file(tmp_path: Path) -> None:
    exe = tmp_path / "helper.exe"
    exe.write_bytes(b"NOPE")

    with pytest.raises(PeImportError, match="not a valid PE file"):
        read_imported_dlls(exe)


def test_read_imported_dlls_rejects_import_name_outside_raw_section(tmp_path: Path) -> None:
    exe = tmp_path / "helper.exe"
    data = _minimal_pe_with_imports(pe32_plus=True, imports=("zlib.dll",))
    struct.pack_into("<I", data, 0x300 + 12, 0x5000)
    exe.write_bytes(data)

    with pytest.raises(PeImportError, match="outside section raw data"):
        read_imported_dlls(exe)


def test_read_imported_dlls_rejects_truncated_import_descriptor(tmp_path: Path) -> None:
    exe = tmp_path / "helper.exe"
    data = _minimal_pe_with_imports(pe32_plus=True, imports=("zlib.dll",))
    struct.pack_into("<II", data, 0x80 + 24 + 112 + 8, 0x13F8, 0)
    exe.write_bytes(data[:0x600])

    with pytest.raises(PeImportError, match="PE import descriptor is truncated"):
        read_imported_dlls(exe)


def test_read_imported_dlls_rejects_non_terminated_import_name(tmp_path: Path) -> None:
    exe = tmp_path / "helper.exe"
    data = _minimal_pe_with_imports(pe32_plus=True, imports=("zlib.dll",))
    data[0x380:0x388] = b"bad-name"
    exe.write_bytes(data[:0x388])

    with pytest.raises(PeImportError, match="not null-terminated"):
        read_imported_dlls(exe)


def test_check_helper_dependencies_keeps_packaging_policy_errors(tmp_path: Path) -> None:
    package_root = tmp_path / "runtime"
    package_root.mkdir()
    helper = package_root / WINDOWS_HELPER_EXE_NAME
    helper.write_bytes(_minimal_pe_with_imports(pe32_plus=True, imports=("KERNEL32.dll",)))
    (package_root / "NexusWebUIRuntime.dll").write_bytes(
        _minimal_pe_with_imports(pe32_plus=True, imports=("vcruntime140.dll",))
    )

    with pytest.raises(WindowsRuntimePackagingError, match="VC\\+\\+ 运行库"):
        check_helper_dependencies(package_root)


def test_check_helper_dependencies_wraps_pe_parser_errors(tmp_path: Path) -> None:
    package_root = tmp_path / "runtime"
    package_root.mkdir()
    (package_root / WINDOWS_HELPER_EXE_NAME).write_bytes(b"NOPE")

    with pytest.raises(WindowsRuntimePackagingError, match="helper PE 依赖解析失败"):
        check_helper_dependencies(package_root)
