from __future__ import annotations

import re

from qa.tests._paths import REPO_ROOT

_REPO_ROOT = REPO_ROOT
_COMMON_ROOT = _REPO_ROOT / "nexus_web/cef/helper_src/common"


# INTENTIONAL_KEEP: Source reads stay local to this standalone contract test.
def _source(path: str) -> str:
    return (_REPO_ROOT / path).read_text(encoding="utf-8")


def test_helper_common_sources_do_not_import_platform_boundaries() -> None:
    forbidden_tokens = (
        "#include <windows.h>",
        "#include <bcrypt.h>",
        "#include <CommonCrypto/",
        "#include <sys/",
        "#include <mach/",
        "#import ",
        "OS_WIN",
        "OS_MAC",
        "_WIN32",
        "__APPLE__",
    )
    platform_include = re.compile(r'#include\s+["<][^">]*(?:macos|windows)/')
    common_sources = tuple(path for path in _COMMON_ROOT.rglob("*") if path.suffix in {".cc", ".h", ".hh", ".hpp"})
    assert common_sources
    for path in common_sources:
        text = path.read_text(encoding="utf-8")
        assert not platform_include.search(text), path
        for token in forbidden_tokens:
            assert token not in text, (path, token)


def test_helper_common_business_rules_have_one_source_path() -> None:
    migrated_paths = (
        "contract/base64.cc",
        "contract/base64.h",
        "contract/control_protocol.cc",
        "contract/control_protocol.h",
        "runtime/resource_budget.cc",
        "runtime/resource_identity_registry.h",
        "runtime/resource_identity_registry.cc",
        "runtime/resource_manifest.cc",
        "runtime/resource_scheme.cc",
        "runtime/resource_store.cc",
        "surface/browser_state_tracker.cc",
        "surface/local_document_resource.h",
        "surface/local_document_resource.cc",
    )
    for relative in migrated_paths:
        assert (_COMMON_ROOT / relative).is_file()
        assert not (_REPO_ROOT / "nexus_web/cef/helper_src/macos" / relative).exists()
        assert not (_REPO_ROOT / "nexus_web/cef/helper_src/windows/runtime/src" / relative).exists()
    for suffix in (".cc", ".h"):
        assert not (_REPO_ROOT / f"nexus_web/cef/helper_src/macos/runtime/resource_identity_table{suffix}").exists()


def test_helper_common_library_links_only_real_helper_consumers() -> None:
    macos_cmake = _source("nexus_web/cef/helper_src/macos/CMakeLists.txt")
    windows_cmake = _source("nexus_web/cef/helper_src/windows/runtime/CMakeLists.txt")
    common_cmake = _source("nexus_web/cef/helper_src/common/CMakeLists.txt")

    assert "add_library(NexusWebHelperCommon STATIC" in common_cmake
    assert "file(GLOB" not in common_cmake
    assert 'add_subdirectory("${CMAKE_CURRENT_SOURCE_DIR}/../common" helper_common)' in macos_cmake
    assert 'add_subdirectory("${CMAKE_CURRENT_SOURCE_DIR}/../../common" helper_common)' in windows_cmake
    assert macos_cmake.count("NexusWebHelperCommon") == 2
    assert "NexusWebHelperCommon\n  libcef_lib" in windows_cmake
    assert "runtime/resource_scheme.h" not in macos_cmake

    broker_link = re.search(
        r"target_link_libraries\(\$\{NEXUS_FRAME_BROKER_TARGET\}(.*?)\)",
        macos_cmake,
        re.DOTALL,
    )
    assert broker_link is not None
    assert "NexusWebHelperCommon" not in broker_link.group(1)


def test_macos_native_select_results_use_bounded_structured_delivery() -> None:
    native_select = _source("nexus_web/cef/helper_src/macos/surface/surface_client_context_native_select.cc")
    assert "AppendPageEvent" in native_select
    assert "PageUpstreamMessageJson" in native_select
    assert "native_select_deadline_" in native_select
    assert "ExecuteMainFrameScript" not in native_select
    assert "JavaScriptStringLiteral" not in native_select


def test_helper_common_behavior_checks_are_part_of_both_build_entries() -> None:
    common_cmake = _source("nexus_web/cef/helper_src/common/CMakeLists.txt")
    windows_build = _source("nexus_web/build_scripts/windows/Build-NexusWebUIRuntime.ps1")
    macos_build = _source("nexus_web/build_scripts/macos/build_helper.py")

    assert "add_custom_target(NexusWebHelperCommonCheck" in common_cmake
    assert '"--target", "NexusWebHelperCommonCheck"' in windows_build
    assert '"NexusWebHelperCommonCheck"' in macos_build
