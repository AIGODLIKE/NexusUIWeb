"""Native bridge source contract invariants."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from nexus_web.build_scripts.generators import native_contracts as native_contract_generator
from nexus_web.build_scripts.generators.native_contracts import generate_bridge_header, generate_header
from nexus_web.contracts.availability import WebRuntimeBlockerCode
from nexus_web.native import abi
from nexus_web.native.abi import expected_bridge_filename, supported_bridge_abi
from nexus_web.native.bridge_contract import (
    WINDOWS_FRAME_SLOT_FALLBACK,
    WINDOWS_SHARED_FRAME_CHANNEL_PREFIX,
    RouteAImportStatus,
    RouteAReceiveStatus,
    RouteAStatus,
    WindowsImportStatus,
)
from nexus_web.native.bridge_load_types import NativeBridgeLoadErrorCode
from nexus_web.native.symbols import contract as symbol_contract
from nexus_web.runtime.availability.checks import full as availability_full
from qa.tests._paths import REPO_ROOT

_REPO_ROOT = REPO_ROOT
_BRIDGE_HEADER = _REPO_ROOT / "nexus_web/native/include/nexus_web_bridge.h"
_BRIDGE_CONTRACT_HEADER = _REPO_ROOT / "nexus_web/native/include/nexus_web_bridge_contract.h"
_WINDOWS_BRIDGE_BUILD = _REPO_ROOT / "nexus_web/build_scripts/windows/Build-WindowsBridgeMinimal.ps1"
_WINDOWS_BRIDGE_SYMBOL_HEADER = _REPO_ROOT / "nexus_web/native/src/windows/nexus_web_bridge_windows_vk_internal.h"
_WINDOWS_ZIG_PUBLIC_TARGETS = _REPO_ROOT / "nexus_web/native/symbols/blender_pdb_resolver/zig/src/targets_public.zig"


def _bridge_header() -> str:
    return _BRIDGE_HEADER.read_text(encoding="utf-8")


def _bridge_contract_header() -> str:
    return _BRIDGE_CONTRACT_HEADER.read_text(encoding="utf-8")


def _header_enum_int(source: str, name: str) -> int:
    match = re.search(rf"\b{name}\s*=\s*(0x[0-9A-Fa-f]+|\d+)u?,?", source)
    assert match is not None, name
    return int(match.group(1), 0)


def _header_define_str(source: str, name: str) -> str:
    match = re.search(rf'#define\s+{name}\s+"([^"]*)"', source)
    assert match is not None, name
    return match.group(1)


def _header_uint64_macro(source: str, name: str) -> int:
    match = re.search(rf"#define\s+{name}\s+UINT64_C\((0x[0-9A-Fa-f]+)\)", source)
    assert match is not None, name
    return int(match.group(1), 0)


def test_generated_bridge_contract_header_matches_python_source() -> None:
    assert _bridge_contract_header() == generate_header()


def test_generated_bridge_header_matches_python_source() -> None:
    assert _bridge_header() == generate_bridge_header()


def test_contract_generator_custom_contract_output_does_not_write_bridge_header(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contract_output = tmp_path / "contract.h"
    bridge_output = tmp_path / "bridge.h"
    monkeypatch.setattr(native_contract_generator, "_BRIDGE_HEADER_PATH", bridge_output)

    assert native_contract_generator.main(["--output", str(contract_output)]) == 0

    assert contract_output.read_bytes() == generate_header().encode("utf-8")
    assert not bridge_output.exists()


def test_contract_generator_custom_bridge_output_does_not_write_contract_header(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contract_output = tmp_path / "contract.h"
    bridge_output = tmp_path / "bridge.h"
    monkeypatch.setattr(native_contract_generator, "_CONTRACT_HEADER_PATH", contract_output)

    assert native_contract_generator.main(["--bridge-output", str(bridge_output)]) == 0

    assert bridge_output.read_bytes() == generate_bridge_header().encode("utf-8")
    assert not contract_output.exists()


def test_contract_generator_rejects_and_repairs_crlf_outputs(tmp_path: Path) -> None:
    contract_output = tmp_path / "contract.h"
    bridge_output = tmp_path / "bridge.h"
    contract_output.write_bytes(generate_header().replace("\n", "\r\n").encode("utf-8"))
    bridge_output.write_bytes(generate_bridge_header().replace("\n", "\r\n").encode("utf-8"))

    assert not native_contract_generator.native_contract_header_is_current(contract_output)
    assert not native_contract_generator.native_bridge_header_is_current(bridge_output)
    assert native_contract_generator.write_native_contract_header(contract_output)
    assert native_contract_generator.write_native_bridge_header(bridge_output)
    assert contract_output.read_bytes() == generate_header().encode("utf-8")
    assert bridge_output.read_bytes() == generate_bridge_header().encode("utf-8")


def test_bridge_contract_header_matches_python_constants() -> None:
    header = _bridge_contract_header()

    assert (
        _header_define_str(header, "NEXUS_WEB_WINDOWS_SHARED_FRAME_CHANNEL_PREFIX")
        == WINDOWS_SHARED_FRAME_CHANNEL_PREFIX
    )
    assert _header_define_str(header, "NEXUS_WEB_WINDOWS_FRAME_SLOT_FALLBACK") == WINDOWS_FRAME_SLOT_FALLBACK
    for route_status in RouteAStatus:
        assert _header_enum_int(header, f"NEXUS_WEB_ROUTE_A_STATUS_{route_status.name}") == int(route_status)
    for receive_status in RouteAReceiveStatus:
        assert _header_enum_int(header, f"NEXUS_WEB_ROUTE_A_RECEIVE_STATUS_{receive_status.name}") == int(
            receive_status
        )
    for route_import_status in RouteAImportStatus:
        assert _header_enum_int(header, f"NEXUS_WEB_ROUTE_A_IMPORT_STATUS_{route_import_status.name}") == int(
            route_import_status
        )
    for windows_import_status in WindowsImportStatus:
        assert _header_enum_int(header, f"NEXUS_WEB_WINDOWS_IMPORT_STATUS_{windows_import_status.name}") == int(
            windows_import_status
        )


def test_bridge_header_transport_constants_match_python_mirror() -> None:
    header = _bridge_header()

    assert _header_enum_int(header, "NEXUS_WEB_FRAME_TRANSPORT_NONE") == abi.NEXUS_WEB_FRAME_TRANSPORT_NONE
    assert _header_enum_int(header, "NEXUS_WEB_FRAME_TRANSPORT_MACOS_XPC") == abi.NEXUS_WEB_FRAME_TRANSPORT_MACOS_XPC
    assert (
        _header_enum_int(header, "NEXUS_WEB_FRAME_TRANSPORT_WINDOWS_SHARED_MEMORY")
        == abi.NEXUS_WEB_FRAME_TRANSPORT_WINDOWS_SHARED_MEMORY
    )


def test_bridge_header_teardown_statuses_match_python_contract() -> None:
    header = _bridge_header()

    for status in abi.NativeTeardownStatus:
        assert _header_enum_int(header, f"NEXUS_WEB_BRIDGE_TEARDOWN_{status.name}") == int(status)


def test_bridge_header_abi_constants_match_python_contracts() -> None:
    header = _bridge_header()

    assert _header_enum_int(header, "NEXUS_WEB_BRIDGE_ABI_VERSION") == supported_bridge_abi("macos", "arm64")
    assert _header_enum_int(header, "NEXUS_WEB_BRIDGE_WINDOWS_ABI_VERSION") == supported_bridge_abi("windows", "x64")
    assert _header_enum_int(header, "NEXUS_WEB_BRIDGE_MESSAGE_SIZE") == abi.NEXUS_WEB_BRIDGE_MESSAGE_SIZE
    assert (
        _header_enum_int(header, "NEXUS_WEB_BRIDGE_BLENDER_PDB_GUID_SIZE") == abi.NEXUS_WEB_BRIDGE_BLENDER_PDB_GUID_SIZE
    )


def test_windows_symbol_contract_matches_bridge_header() -> None:
    header = _bridge_header()

    assert _header_enum_int(header, "NEXUS_WEB_BRIDGE_BLENDER_SYMBOL_SCHEMA_VERSION") == symbol_contract.SCHEMA_VERSION
    assert _header_enum_int(header, "NEXUS_WEB_BRIDGE_BLENDER_TARGET_SET_ID") == symbol_contract.TARGET_SET_ID
    assert _header_enum_int(header, "NEXUS_WEB_BRIDGE_BLENDER_REQUIRED_SYMBOL_COUNT") == len(
        symbol_contract.REQUIRED_SYMBOLS
    )
    assert _header_enum_int(header, "NEXUS_WEB_BRIDGE_BLENDER_REQUIRED_OFFSET_COUNT") == len(
        symbol_contract.REQUIRED_OFFSETS
    )
    assert _header_enum_int(header, "NEXUS_WEB_BRIDGE_BLENDER_REQUIRED_CONSTANT_COUNT") == len(
        symbol_contract.REQUIRED_CONSTANTS
    )
    assert (
        _header_uint64_macro(header, "NEXUS_WEB_BRIDGE_BLENDER_REQUIRED_SET_HASH") == symbol_contract.REQUIRED_SET_HASH
    )


def test_windows_symbol_ids_and_pdb_targets_match_python_contract() -> None:
    native_header = _WINDOWS_BRIDGE_SYMBOL_HEADER.read_text(encoding="utf-8")
    # The Zig public target module is the checked-in artifact generated from
    # contract.py (reconciled by tools/generate_targets.py --check); reading
    # its ordered name list independently re-verifies that contract mapping.
    generated = _WINDOWS_ZIG_PUBLIC_TARGETS.read_text(encoding="utf-8")
    target_block = generated.split("pub const symbols = [_]PublicSymbol{", maxsplit=1)[1].split("};", maxsplit=1)[0]
    extracted_targets = re.findall(r'\.name = "([^"]+)"', target_block)

    assert extracted_targets == [symbol.name for symbol in symbol_contract.REQUIRED_SYMBOLS]
    for symbol in symbol_contract.REQUIRED_SYMBOLS:
        enum_suffix = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", symbol.name)
        enum_suffix = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", enum_suffix).upper()
        enum_suffix = re.sub(r"(?<=[A-Z])(?=\d)", "_", enum_suffix)
        assert _header_enum_int(native_header, f"NEXUS_BLENDER_SYMBOL_{enum_suffix}") == symbol.id


def test_windows_bridge_build_manifest_constants_match_python_contracts() -> None:
    script = _WINDOWS_BRIDGE_BUILD.read_text(encoding="utf-8")

    assert f'bridge_filename = "{expected_bridge_filename("windows", "x64")}"' in script
    match = re.search(r"\bbridge_abi\s*=\s*(\d+)", script)
    assert match is not None
    assert int(match.group(1)) == supported_bridge_abi("windows", "x64")


def test_native_bridge_load_error_codes_have_availability_blockers() -> None:
    mapped = availability_full._NATIVE_BRIDGE_BLOCKER_CODES
    expected = {item.value for item in NativeBridgeLoadErrorCode}
    blocker_value_overrides = {
        NativeBridgeLoadErrorCode.MANIFEST_MISSING.value: WebRuntimeBlockerCode.NATIVE_BRIDGE_MANIFEST_MISSING.value,
        NativeBridgeLoadErrorCode.MANIFEST_INVALID.value: WebRuntimeBlockerCode.NATIVE_BRIDGE_MANIFEST_INVALID.value,
    }

    assert set(mapped) == expected
    assert set(mapped.values()).issubset(set(WebRuntimeBlockerCode))
    for loader_code, blocker_code in mapped.items():
        assert blocker_code.value == blocker_value_overrides.get(loader_code, loader_code)


def test_native_bridge_loader_code_names_match_native_bridge_values() -> None:
    for code in NativeBridgeLoadErrorCode:
        if code.value.startswith("native_bridge_"):
            assert code.name == code.value.upper()
