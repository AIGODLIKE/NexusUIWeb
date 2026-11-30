from __future__ import annotations

import ast
import posixpath
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote

import pytest

from nexus_web.identity import runtime as runtime_identity
from qa.gate import verify, web_static_rules
from qa.gate.formal_docs import FORMAL_DOC_PATHS
from qa.tests._paths import REPO_ROOT

_PACKAGED_DYNAMIC_IMPORT_PATHS: dict[Path, frozenset[Path]] = {
    Path("nexus_web/provider/codec.py"): frozenset(
        {
            Path("nexus_web/area_targets.py"),
            Path("nexus_web/public.py"),
            Path("nexus_web/windowing.py"),
        }
    ),
    Path("nexus_web/runtime/__init__.py"): frozenset(
        {
            Path("nexus_web/runtime/gateway/__init__.py"),
            Path("nexus_web/runtime/helper/host_policy.py"),
            Path("nexus_web/runtime/manager.py"),
            Path("nexus_web/runtime/source/resource_resolver.py"),
        }
    ),
    Path("nexus_web/runtime/gateway/__init__.py"): frozenset(
        {
            Path("nexus_web/runtime/gateway/helper.py"),
            Path("nexus_web/runtime/gateway/sessions.py"),
            Path("nexus_web/runtime/gateway/source.py"),
        }
    ),
    Path("nexus_web/runtime/availability/package/__init__.py"): frozenset(
        {Path("nexus_web/runtime/availability/package/discovery.py")}
    ),
}

# The neutral provider codec explicitly accepts types from these three local
# namespaces. This is a declared runtime boundary, not a guess at arbitrary
# dynamic strings, so every Python module below them belongs to the package.
_PACKAGED_DYNAMIC_IMPORT_TREES: dict[Path, tuple[Path, ...]] = {
    Path("nexus_web/provider/codec.py"): (
        Path("nexus_web/contracts"),
        Path("nexus_web/host"),
        Path("nexus_web/runtime"),
    ),
}


def test_gate_user_visible_modes_are_precise_and_full() -> None:
    precise = verify._parse_args(["precise", "--changed-path", "nexus_web/app.py"])
    full = verify._parse_args(["full"])

    assert precise.mode == "precise"
    assert precise.changed_path == ["nexus_web/app.py"]
    assert full.mode == "full"
    with pytest.raises(SystemExit):
        verify._parse_args(["static"])


def test_full_gate_steps_cover_root_addon_entry_without_examples() -> None:
    by_name = {step.name: step.argv for step in verify._FULL_STATIC_STEPS}

    assert "__init__.py" in by_name["ruff"]
    assert by_name["ruff-format"][:3] == ("ruff", "format", "--check")
    assert "__init__.py" in by_name["ruff-format"]
    assert "__init__.py" in by_name["pyright"]
    assert "__init__.py" in by_name["mypy"]
    assert "examples" not in by_name["ruff"]
    assert "examples" not in by_name["ruff-format"]
    assert "examples" not in by_name["pyright"]
    assert "examples" not in by_name["mypy"]
    for test_path in verify._FORMAL_TEST_PATHS:
        assert test_path in by_name["ruff"]
        assert test_path in by_name["ruff-format"]
        assert test_path in by_name["pyright"]
        assert test_path in by_name["mypy"]
    assert "qa/tests/examples" not in by_name["ruff"]
    assert "qa/tests/examples" not in by_name["ruff-format"]
    assert "qa/tests/examples" not in by_name["pyright"]
    assert "qa/tests/examples" not in by_name["mypy"]


def test_provider_identity_baselines_and_legacy_samples_are_routed() -> None:
    reference = "accepted-base"
    for mode in ("full", "precise"):
        paths = [] if mode == "full" else ["--changed-path", "nexus_web/provider/registry.py"]
        args = verify._parse_args([mode, *paths, "--baseline", reference])
        assert args.baseline == [reference]
    assert verify._identity_step((reference,)).argv[-2:] == ("--baseline", reference)
    assert verify._pytest_targets(("qa/tests/contracts/fixtures/provider_legacy_registry.py.fixture",)) == (
        "qa/tests/contracts/test_provider.py",
        "qa/tests/contracts/test_provider_identity.py",
    )
    for path in ("nexus_web/identity/build_validation.py", "nexus_web/identity/provider_build.py"):
        assert verify._pytest_targets((path,)) == (
            "qa/tests/contracts",
            "qa/tests/runtime",
            "qa/tests/packaging/test_provider_build.py",
            "qa/tests/packaging/test_gate.py",
        )


def test_precise_python_checks_include_format_validation() -> None:
    path = "nexus_web/runtime/manager.py"
    by_name = {step.name: step.argv for step in verify._python_check_steps((path,))}

    assert by_name["ruff-format"] == ("ruff", "format", "--check", path)


def test_full_gate_runs_pytest_without_real_runtime_marker() -> None:
    assert [step.name for step in verify._FULL_STEPS] == ["pytest-qa"]

    if sys.platform == "darwin":
        native_step = verify._current_host_native_compile_steps("darwin")[0].argv
        assert native_step == ("python", "nexus_web/build_scripts/macos/verify_native_compile.py")
    if sys.platform == "win32":
        native_step = verify._current_host_native_compile_steps("win32")[0].argv
        assert native_step == ("python", "nexus_web/build_scripts/windows/verify_native_compile.py")

    assert verify._current_host_native_compile_steps("darwin") == (
        verify.CommandStep(
            "macos-native-compile", ("python", "nexus_web/build_scripts/macos/verify_native_compile.py")
        ),
    )
    assert verify._current_host_native_compile_steps("win32") == (
        verify.CommandStep(
            "windows-native-compile",
            ("python", "nexus_web/build_scripts/windows/verify_native_compile.py"),
        ),
    )
    assert verify._current_host_native_compile_steps("linux") == ()

    pytest_step = verify._FULL_STEPS[-1].argv
    assert pytest_step[:3] == ("python", "-m", "pytest")
    assert "qa" not in pytest_step
    # The pytest argv must carry exactly the locked suite as its qa/tests targets
    # and nothing else -- a stray hardcoded target appended to _pytest_step would
    # make this fail. Membership of _FORMAL_TEST_PATHS itself (e.g. that examples is
    # absent) is pinned by test_formal_test_paths_are_the_locked_qa_suite.
    assert tuple(arg for arg in pytest_step if arg.startswith("qa/tests/")) == verify._FORMAL_TEST_PATHS
    assert "not release_gate and not web_runtime" in pytest_step


def test_full_gate_selects_native_compile_targets_from_changed_paths() -> None:
    for platform in ("win32", "darwin"):
        assert verify._native_compile_targets_for_changed_paths(
            platform, ("nexus_web/native/include/nexus_web_page_fault.h",)
        ) == ("all",)
        assert verify._native_compile_targets_for_changed_paths(
            platform, ("nexus_web/native/src/common/nexus_web_page_fault.c",)
        ) == ("bridge",)
        assert (
            verify._native_compile_targets_for_changed_paths(
                platform, ("nexus_web/runtime/preload_resources/local_app_interaction_defaults.js",)
            )
            == ()
        )
    assert verify._native_compile_targets_for_changed_paths("win32", ("nexus_web/runtime/manager.py",)) == ()
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/cef/helper_src/windows/runtime/src/runtime/helper_runtime.cc",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/cef/helper_src/common/surface/webui_renderer_context.h",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/cef/helper_src/cursor_event_protocol.h",)
    ) == ("helper",)
    assert (
        verify._native_compile_targets_for_changed_paths(
            "win32", ("nexus_web/runtime/preload_resources/interaction/webui_interaction_preamble.js.in",)
        )
        == ()
    )
    assert (
        verify._native_compile_targets_for_changed_paths(
            "win32", ("nexus_web/runtime/preload_resources/bridge/webui_bridge_core.js.in",)
        )
        == ()
    )
    assert (
        verify._native_compile_targets_for_changed_paths(
            "win32", ("nexus_web/build_scripts/generators/embedded_sources.py",)
        )
        == ()
    )
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/build_scripts/generators/helper_protocols.py",)
    ) == ("helper",)
    assert (
        verify._native_compile_targets_for_changed_paths(
            "win32", ("nexus_web/cef/helper_src/macos/contract/protocol_versions.cmake",)
        )
        == ()
    )
    assert verify._native_compile_targets_for_changed_paths("win32", ("nexus_web/runtime/webui/protocol_base.py",)) == (
        "helper",
    )
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/cef/helper_src/common/runtime/resource_scheme.cc",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/cef/helper_src/common/contract/upstream_event_ring.h",)
    ) == ("all",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/native/src/windows/nexus_web_bridge_windows.c",)
    ) == ("bridge",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/native/include/nexus_web_bridge_contract.h",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths("win32", ("nexus_web/native/bridge_contract.py",)) == (
        "helper",
    )
    assert verify._native_compile_targets_for_changed_paths("win32", ("nexus_web/native/abi.py",)) == ("bridge",)
    assert verify._native_compile_targets_for_changed_paths("win32", ("nexus_web/native/symbols/contract.py",)) == (
        "bridge",
        "resolver",
    )
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/native/include/nexus_web_bridge.h",)
    ) == ("bridge",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/build_scripts/generators/native_contracts.py",)
    ) == ("all",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/native/symbols/blender_pdb_resolver/zig/src/symbols.zig",)
    ) == ("resolver",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/native/symbols/blender_pdb_resolver/zig/build.zig",)
    ) == ("resolver",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/native/symbols/blender_pdb_resolver/zig/toolchain.json",)
    ) == ("resolver",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/build_scripts/windows/zig_tree_identity.py",)
    ) == ("resolver",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/build_scripts/windows/zig_resolver_artifact.py",)
    ) == ("resolver",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/build_scripts/windows/pe_imports.py",)
    ) == ("resolver",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/native/symbols/blender_pdb_resolver/zig/tools/generate_targets.py",)
    ) == ("resolver",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/native/symbols/blender_pdb_resolver/zig/vendor/zydis/Zydis.c",)
    ) == ("resolver",)
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/native/symbols/blender_pdb_resolver/zig/vendor/zydis/Zydis.h",)
    ) == ("resolver",)
    assert verify._native_compile_targets_for_changed_paths("win32", ("assets/brand/nexus-web-icon.ico",)) == (
        "resolver",
    )
    assert verify._native_compile_targets_for_changed_paths(
        "win32", ("nexus_web/build_scripts/windows/verify_native_compile.py",)
    ) == ("all",)
    assert verify._native_compile_targets_for_changed_paths("darwin", ("nexus_web/build_scripts/_shared/repo.py",)) == (
        "all",
    )
    assert verify._native_compile_targets_for_changed_paths("win32", ("nexus_web/build_scripts/_shared/repo.py",)) == (
        "all",
    )
    assert verify._native_compile_targets_for_changed_paths(
        "win32",
        (
            "nexus_web/build_scripts/windows/Build-NexusWebUIRuntime.ps1",
            "nexus_web/build_scripts/windows/Build-WindowsBridgeMinimal.ps1",
        ),
    ) == ("helper", "bridge")
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/cef/helper_src/macos/probe_main_mac.mm",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/cef/helper_src/macos/mac/Info.plist.in",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths("darwin", ("assets/brand/nexus-web-macos-icon.icns",)) == (
        "helper",
    )
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/cef/helper_src/common/surface/webui_renderer_context.h",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/cef/helper_src/cursor_event_protocol.h",)
    ) == ("helper",)
    assert (
        verify._native_compile_targets_for_changed_paths(
            "darwin", ("nexus_web/runtime/preload_resources/interaction/webui_interaction_snapshot.js.in",)
        )
        == ()
    )
    assert (
        verify._native_compile_targets_for_changed_paths(
            "darwin", ("nexus_web/build_scripts/generators/embedded_sources.py",)
        )
        == ()
    )
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/build_scripts/generators/helper_protocols.py",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/cef/helper_src/macos/contract/protocol_versions.cmake",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/runtime/availability/package/metadata.py",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/cef/helper_src/common/runtime/resource_scheme.cc",)
    ) == ("helper",)
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/cef/helper_src/common/contract/upstream_event_ring.cc",)
    ) == ("all",)
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/native/src/macos/nexus_web_bridge_macos.mm",)
    ) == ("all",)
    assert verify._native_compile_targets_for_changed_paths("darwin", ("nexus_web/native/bridge_contract.py",)) == (
        "bridge",
    )
    assert verify._native_compile_targets_for_changed_paths("darwin", ("nexus_web/native/abi.py",)) == ("bridge",)
    assert verify._native_compile_targets_for_changed_paths("darwin", ("nexus_web/native/symbols/contract.py",)) == (
        "bridge",
    )
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/native/include/nexus_web_bridge.h",)
    ) == ("bridge",)
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/native/include/nexus_web_bridge_contract.h",)
    ) == ("bridge",)
    assert verify._native_compile_targets_for_changed_paths(
        "darwin", ("nexus_web/build_scripts/generators/native_contracts.py",)
    ) == ("bridge",)


def test_full_gate_can_run_targeted_native_compile_steps() -> None:
    assert verify._current_host_native_compile_steps("win32", ("helper",)) == (
        verify.CommandStep(
            "windows-cef-helper-compile",
            ("python", "nexus_web/build_scripts/windows/verify_native_compile.py", "--helper-only"),
        ),
    )
    assert verify._current_host_native_compile_steps("win32", ("bridge", "resolver")) == (
        verify.CommandStep(
            "windows-native-bridge-compile",
            ("python", "nexus_web/build_scripts/windows/verify_native_compile.py", "--bridge-only"),
        ),
        verify.CommandStep(
            "windows-pdb-resolver-zig-checks",
            ("python", "nexus_web/build_scripts/windows/zig_resolver_checks.py"),
        ),
        verify.CommandStep(
            "windows-pdb-resolver-compile",
            ("python", "nexus_web/build_scripts/windows/verify_native_compile.py", "--resolver-only"),
        ),
    )


def test_full_gate_reports_native_compile_skip_for_non_native_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(verify._FORCE_NATIVE_ENV, raising=False)

    runners = verify._full_native_compile_runners("win32", ("nexus_web/runtime/manager.py",))

    assert len(runners) == 1
    report = runners[0]()
    assert report.result.name == "native-compile-scope"
    assert report.result.passed
    assert "未检测到当前平台 native 编译输入变更" in report.result.detail


def test_git_changed_paths_preserve_native_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(verify, "_REPO_ROOT", tmp_path.resolve())
    tracked_bridge = "nexus_web/native/src/common/桥接 实现.cpp"
    staged_bridge = "nexus_web/native/src/common/暂存 实现.cpp"
    untracked_helper = "nexus_web/cef/helper_src/common/窗口 实现.cpp"
    for path in (tracked_bridge, untracked_helper):
        (tmp_path / path).parent.mkdir(parents=True)

    subprocess.run(("git", "init", "--quiet"), cwd=tmp_path, check=True)
    subprocess.run(("git", "config", "core.quotePath", "true"), cwd=tmp_path, check=True)
    (tmp_path / tracked_bridge).write_text("// initial\n", encoding="utf-8")
    (tmp_path / staged_bridge).write_text("// initial\n", encoding="utf-8")
    subprocess.run(("git", "add", "--", tracked_bridge, staged_bridge), cwd=tmp_path, check=True)
    subprocess.run(
        (
            "git",
            "-c",
            "user.name=Gate Test",
            "-c",
            "user.email=gate-test@example.invalid",
            "-c",
            "core.hooksPath=.git/no-hooks",
            "commit",
            "--quiet",
            "--no-gpg-sign",
            "-m",
            "Initial source",
        ),
        cwd=tmp_path,
        check=True,
    )
    (tmp_path / tracked_bridge).write_text("// modified\n", encoding="utf-8")
    (tmp_path / staged_bridge).write_text("// staged\n", encoding="utf-8")
    subprocess.run(("git", "add", "--", staged_bridge), cwd=tmp_path, check=True)
    (tmp_path / staged_bridge).write_text("// initial\n", encoding="utf-8")
    (tmp_path / untracked_helper).write_text("// new\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Readme\n", encoding="utf-8")
    subprocess.run(("git", "add", "--", "README.md"), cwd=tmp_path, check=True)

    changed_paths = verify._git_changed_paths()

    assert changed_paths is not None
    assert set(changed_paths) == {tracked_bridge, staged_bridge, untracked_helper, "README.md"}
    for platform in ("darwin", "win32"):
        assert verify._native_compile_targets_for_changed_paths(platform, changed_paths) == ("helper", "bridge")


def test_git_changed_paths_classify_a_symlink_by_its_git_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(verify, "_REPO_ROOT", tmp_path.resolve())
    subprocess.run(("git", "init", "--quiet"), cwd=tmp_path, check=True)
    subprocess.run(
        (
            "git",
            "-c",
            "user.name=Gate Test",
            "-c",
            "user.email=gate-test@example.invalid",
            "-c",
            "core.hooksPath=.git/no-hooks",
            "commit",
            "--allow-empty",
            "--no-gpg-sign",
            "-qm",
            "Initial source",
        ),
        cwd=tmp_path,
        check=True,
    )
    native_path = Path("nexus_web/native/src/common/bridge.cpp")
    link = tmp_path / native_path
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(tmp_path / "other.cpp")
    except OSError as exc:
        if sys.platform == "win32" and getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows symlink creation requires developer mode or an elevated account")
        raise

    assert verify._git_changed_paths() == (native_path.as_posix(),)


def test_full_gate_uses_full_native_compile_for_force_and_unknown_git(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run_command_step(step: verify.CommandStep) -> verify.StepReport:
        return verify.StepReport(verify.StepResult(step.name, True, "ok"), "")

    monkeypatch.setattr(verify, "_run_command_step", fake_run_command_step)

    monkeypatch.setenv(verify._FORCE_NATIVE_ENV, "1")
    forced_reports = [
        runner() for runner in verify._full_native_compile_runners("win32", ("nexus_web/runtime/manager.py",))
    ]
    assert [report.result.name for report in forced_reports] == ["windows-native-compile"]

    monkeypatch.delenv(verify._FORCE_NATIVE_ENV, raising=False)
    fallback_reports = [runner() for runner in verify._full_native_compile_runners("win32", None)]
    assert [report.result.name for report in fallback_reports] == ["windows-native-compile"]


def test_precise_gate_classifies_changed_paths() -> None:
    api_or_runtime_reason = "影响公开 API 或 runtime 边界"
    assert verify._first_full_upgrade_reason(("pyproject.toml",)) == "pyproject.toml 影响全局门禁或发布口径"
    for doc_path in FORMAL_DOC_PATHS:
        assert verify._first_full_upgrade_reason((doc_path,)) == f"{doc_path} 影响全局门禁或发布口径"
    assert verify._first_full_upgrade_reason(("qa/gate/verify.py",)) == "qa/gate/verify.py 影响全局门禁、构建或发布规则"
    assert verify._first_full_upgrade_reason(("__init__.py",)) == f"__init__.py {api_or_runtime_reason}"
    assert verify._first_full_upgrade_reason(("nexus_web/_public_conversion.py",)) == (
        f"nexus_web/_public_conversion.py {api_or_runtime_reason}"
    )
    assert verify._first_full_upgrade_reason(("nexus_web/_public_messages.py",)) == (
        f"nexus_web/_public_messages.py {api_or_runtime_reason}"
    )
    assert verify._first_full_upgrade_reason(("nexus_web/app.py",)) == f"nexus_web/app.py {api_or_runtime_reason}"
    assert verify._first_full_upgrade_reason(("nexus_web/public.py",)) == f"nexus_web/public.py {api_or_runtime_reason}"
    for contract_path in (
        "nexus_web/contracts/__init__.py",
        "nexus_web/contracts/availability.py",
        "nexus_web/contracts/client_context.py",
        "nexus_web/contracts/dynlib.py",
        "nexus_web/contracts/errors.py",
        "nexus_web/contracts/interaction.py",
        "nexus_web/contracts/json.py",
        "nexus_web/contracts/session.py",
        "nexus_web/contracts/source.py",
        "nexus_web/contracts/types.py",
        "nexus_web/contracts/ui.py",
        "nexus_web/contracts/window.py",
        "nexus_web/ui.py",
    ):
        assert verify._first_full_upgrade_reason((contract_path,)) == f"{contract_path} {api_or_runtime_reason}"
    assert verify._first_full_upgrade_reason(("nexus_web/py.typed",)) == f"nexus_web/py.typed {api_or_runtime_reason}"
    assert (
        verify._first_full_upgrade_reason(("nexus_web/cef/cef_version.toml",))
        == "nexus_web/cef/cef_version.toml 影响全局门禁或发布口径"
    )
    assert (
        verify._first_full_upgrade_reason(("nexus_web/native/bridge_contract.py",))
        == "nexus_web/native/bridge_contract.py 影响全局门禁或发布口径"
    )
    assert (
        verify._first_full_upgrade_reason(("nexus_web/native/include/nexus_web_bridge.h",))
        == "nexus_web/native/include/nexus_web_bridge.h 影响全局门禁或发布口径"
    )
    assert (
        verify._first_full_upgrade_reason(("nexus_web/native/include/nexus_web_bridge_contract.h",))
        == "nexus_web/native/include/nexus_web_bridge_contract.h 影响全局门禁或发布口径"
    )
    assert (
        verify._first_full_upgrade_reason(("nexus_web/native/symbols/contract.py",))
        == "nexus_web/native/symbols/contract.py 影响全局门禁或发布口径"
    )
    assert (
        verify._first_full_upgrade_reason(
            ("nexus_web/native/symbols/blender_pdb_resolver/blender_symbol_extractor.exe",)
        )
        == "nexus_web/native/symbols/blender_pdb_resolver/blender_symbol_extractor.exe 影响全局门禁、构建或发布规则"
    )
    assert verify._first_full_upgrade_reason(("nexus_web/deleted.py",)) == "nexus_web/deleted.py 是无法识别的新路径"
    assert verify._needs_no_formal_qa("examples/panel/_drawing.py")
    assert verify._needs_no_formal_qa("docs/tutorial.md")
    assert verify._first_full_upgrade_reason(("nexus_web/runtime/manager.py",)) is None
    assert verify._first_full_upgrade_reason(("examples/panel/_drawing.py", "docs/tutorial.md")) is None
    assert (
        verify._first_full_upgrade_reason(("qa/tests/examples/test_demo_assets.py",))
        == "qa/tests/examples/test_demo_assets.py 是禁止的 examples 测试路径"
    )
    assert verify._needs_web_static_rules(("qa/tests/contracts/test_demo.py",))
    assert verify._needs_web_static_rules(("nexus_web/runtime/manager.py",))
    assert not verify._needs_web_static_rules(("examples/panel/_drawing.py",))
    assert verify._python_check_paths(("nexus_web/runtime/manager.py", "examples/panel/_drawing.py")) == (
        "nexus_web/runtime/manager.py",
    )
    assert verify._pytest_targets(("nexus_web/runtime/manager.py",)) == (
        "qa/tests/runtime",
        "qa/tests/contracts",
        "qa/tests/packaging/test_gate.py",
    )
    assert verify._pytest_targets(("nexus_web",)) == verify._FORMAL_TEST_PATHS
    assert verify._pytest_targets(("nexus_web/provider/registry.py",)) == (
        "qa/tests/contracts/test_provider.py",
        "qa/tests/contracts/test_provider_identity.py",
        "qa/tests/packaging/test_gate.py",
    )
    assert verify._python_check_paths(("qa/tests/runtime/test_deleted.py",)) == ()
    assert verify._pytest_targets(("qa/tests/runtime/test_deleted.py",)) == verify._FORMAL_TEST_PATHS
    assert verify._pytest_targets(("qa/tests/runtime/host/input/keyboard/test_host_keyboard.py",)) == (
        "qa/tests/runtime/host/input/keyboard/test_host_keyboard.py",
    )
    assert verify._pytest_targets(("qa/tests/runtime/host/_host_fakes.py",)) == ("qa/tests/runtime/host",)
    assert verify._pytest_targets(("qa/tests/runtime/host/conftest.py",)) == ("qa/tests/runtime/host",)
    assert verify._pytest_targets(("nexus_web/host/lifecycle/warmup.py",)) == (
        "qa/tests/runtime",
        "qa/tests/packaging/test_gate.py",
    )
    assert verify._pytest_targets(("nexus_web/native/symbols/cache.py",)) == (
        "qa/tests/runtime/windows_symbols",
        "qa/tests/packaging",
        "qa/tests/contracts",
    )
    assert verify._pytest_targets(("nexus_web/native/loader.py",)) == (
        "qa/tests/runtime",
        "qa/tests/packaging",
        "qa/tests/contracts",
    )
    assert verify._pytest_targets(("nexus_web/cef/control.py",)) == (
        "qa/tests/runtime",
        "qa/tests/packaging",
        "qa/tests/contracts",
    )


def test_formal_test_paths_are_the_locked_qa_suite() -> None:
    # Pin the content of _FORMAL_TEST_PATHS to a literal so a dropped suite (e.g.
    # packaging silently removed) is caught; the routing assertions above only
    # verify dispatch, not membership.
    assert verify._FORMAL_TEST_PATHS == (
        "qa/tests/contracts",
        "qa/tests/runtime",
        "qa/tests/packaging",
    )


def test_precise_routes_product_changes_through_packaging_closure() -> None:
    # A product change must run the manifest import-closure check (in test_gate.py)
    # so a module newly pulled into the packaged import closure but missing from
    # blender_manifest.toml is caught in precise mode instead of only at full.
    for product_path in (
        "nexus_web/runtime/manager.py",
        "nexus_web/host/lifecycle/warmup.py",
        "nexus_web/provider/registry.py",
    ):
        assert "qa/tests/packaging/test_gate.py" in verify._pytest_targets((product_path,)), product_path
    # Native paths already route the whole packaging dir; the file-level closure
    # target must not be appended on top (no double collection of test_gate.py).
    native_targets = verify._pytest_targets(("nexus_web/native/loader.py",))
    assert "qa/tests/packaging" in native_targets
    assert "qa/tests/packaging/test_gate.py" not in native_targets


def test_execute_steps_preserves_declared_order_in_both_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    # The gate runs steps concurrently by default and serially under
    # GATE_SEQUENTIAL; both must return reports in declared order so the printed
    # output and summary stay deterministic regardless of scheduling.
    def make_runner(name: str) -> Callable[[], verify.StepReport]:
        return lambda: verify.StepReport(verify.StepResult(name, True, "ok"), f"[gate] {name}\n")

    runners = [make_runner(name) for name in ("a", "b", "c")]

    monkeypatch.delenv("GATE_SEQUENTIAL", raising=False)
    assert [report.result.name for report in verify._execute_steps(runners)] == ["a", "b", "c"]

    monkeypatch.setenv("GATE_SEQUENTIAL", "1")
    assert [report.result.name for report in verify._execute_steps(runners)] == ["a", "b", "c"]

    assert verify._execute_steps([]) == []


def test_max_step_workers_leaves_headroom_for_the_system(monkeypatch: pytest.MonkeyPatch) -> None:
    # Cap at the step count, leave 2 cores for the OS, never below 1, and tolerate
    # an unknown core count (None -> 4).
    monkeypatch.setattr(verify.os, "cpu_count", lambda: 16)
    assert verify._max_step_workers(7) == 7
    assert verify._max_step_workers(20) == 14
    monkeypatch.setattr(verify.os, "cpu_count", lambda: 4)
    assert verify._max_step_workers(7) == 2
    monkeypatch.setattr(verify.os, "cpu_count", lambda: 2)
    assert verify._max_step_workers(7) == 1
    monkeypatch.setattr(verify.os, "cpu_count", lambda: None)
    assert verify._max_step_workers(7) == 2


def _assert_extension_build_paths_are_git_tracked(repo_root: Path, build_paths: tuple[str, ...]) -> None:
    result = subprocess.run(
        ("git", "ls-files", "-z"),
        cwd=repo_root,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
    )
    tracked_paths = frozenset(result.stdout.split("\0"))
    untracked_paths = sorted(set(build_paths) - tracked_paths)

    if untracked_paths:
        raise AssertionError(
            "Extension build allowlist contains paths not tracked by Git:\n"
            + "\n".join(f"- {path}" for path in untracked_paths)
        )


def _assert_allowed_tracked_runtime_artifacts_are_packaged(build_paths: tuple[str, ...]) -> None:
    missing_paths = sorted(web_static_rules._ALLOWED_TRACKED_RUNTIME_ARTIFACT_PATHS.difference(build_paths))

    if missing_paths:
        raise AssertionError(
            "Allowed tracked runtime artifacts are missing from the extension build allowlist:\n"
            + "\n".join(f"- {path}" for path in missing_paths)
        )


def test_extension_build_manifest_uses_file_level_publish_allowlist() -> None:
    repo_root = REPO_ROOT
    manifest = tomllib.loads((repo_root / "blender_manifest.toml").read_text(encoding="utf-8"))
    build_paths = tuple(manifest["build"]["paths"])

    assert manifest["name"] == runtime_identity.PRODUCT_NAME
    assert manifest["permissions"] == {
        "network": "Download runtime and AI tools; connect to external AI services",
        "files": "Install runtime and AI tools; import and export example files",
        "clipboard": "Copy and paste text, images and files on user request",
    }

    required_paths = {
        "__init__.py",
        "nexus_web/contracts/client_context.py",
        "nexus_web/contracts/dynlib.py",
        "nexus_web/host/lifecycle/warmup.py",
        "nexus_web/identity/paths.py",
        "nexus_web/identity/_release_version.py",
        "nexus_web/identity/runtime.py",
        "nexus_web/contracts/native_surface.py",
        "nexus_web/host/session_port.py",
        "nexus_web/runtime/native_session.py",
        "nexus_web/runtime/session/host_port.py",
        "nexus_web/runtime/webui/bridge.py",
        "nexus_web/sharing/cross_host.py",
        "nexus_web/runtime/availability/package/discovery.py",
        "nexus_web/runtime/availability/package/macos.py",
        "nexus_web/runtime/availability/package/result.py",
        "nexus_web/native/symbols/blender_pdb_resolver/THIRD_PARTY_LICENSES.md",
        "assets/brand/nexus-web-logo.png",
    }
    downloader_paths = {
        path.relative_to(repo_root).as_posix() for path in (repo_root / "nexus_web/runtime_downloader").glob("*.py")
    }
    forbidden_fragments = (
        "__pycache__/",
        "nexus_web/build_scripts/",
        "nexus_web/cef/helper_src/",
        "nexus_web/cef/packaging/",
        "nexus_web/" + "runtime" + "_installer/",
        "nexus_web/native/include/",
        "nexus_web/native/src/",
        "assets/brand/logo/",
        "assets/showcase/",
        "assets/icons/",
        "assets/diagrams/",
    )

    assert required_paths.issubset(build_paths)
    assert downloader_paths.issubset(build_paths)
    assert all((repo_root / path).is_file() for path in build_paths)
    _assert_extension_build_paths_are_git_tracked(repo_root, build_paths)
    _assert_allowed_tracked_runtime_artifacts_are_packaged(build_paths)
    assert set(FORMAL_DOC_PATHS).isdisjoint(build_paths)
    assert not [path for path in build_paths if "/texture_studio/web/vendor/three/" in path]
    assert not any(path.endswith("/texture_studio/web/js/renderer3d.js") for path in build_paths)
    for runtime_suffix in (
        "/texture_studio/web/THIRD_PARTY_LICENSES.txt",
        "/texture_studio/web/js/renderer3d.bundle.js",
    ):
        assert any(path.endswith(runtime_suffix) for path in build_paths)
    assert not [path for path in build_paths if any(fragment in path for fragment in forbidden_fragments)]


def test_extension_build_allowlist_rejects_untracked_path(tmp_path: Path) -> None:
    tracked_path = tmp_path / "已跟踪.py"
    untracked_path = tmp_path / "untracked.py"
    tracked_path.write_text("", encoding="utf-8")
    untracked_path.write_text("", encoding="utf-8")
    subprocess.run(("git", "init", "--quiet"), cwd=tmp_path, check=True)
    subprocess.run(("git", "config", "core.quotePath", "true"), cwd=tmp_path, check=True)
    subprocess.run(("git", "add", tracked_path.name), cwd=tmp_path, check=True)

    with pytest.raises(AssertionError) as error:
        _assert_extension_build_paths_are_git_tracked(
            tmp_path,
            (tracked_path.name, untracked_path.name),
        )

    assert str(error.value) == (
        f"Extension build allowlist contains paths not tracked by Git:\n- {untracked_path.name}"
    )


def test_extension_build_allowlist_rejects_missing_allowed_runtime_artifacts() -> None:
    missing_paths = {
        "nexus_web/bundles/macos/arm64/bridge.json",
        "nexus_web/bundles/windows/x64/bridge.json",
    }
    build_paths = tuple(sorted(web_static_rules._ALLOWED_TRACKED_RUNTIME_ARTIFACT_PATHS - missing_paths))

    with pytest.raises(AssertionError) as error:
        _assert_allowed_tracked_runtime_artifacts_are_packaged(build_paths)

    assert str(error.value) == (
        "Allowed tracked runtime artifacts are missing from the extension build allowlist:\n"
        "- nexus_web/bundles/macos/arm64/bridge.json\n"
        "- nexus_web/bundles/windows/x64/bridge.json"
    )


def test_foundation_package_is_not_restored() -> None:
    repo_root = REPO_ROOT
    foundation_dir = repo_root / "nexus_web/foundation"

    assert not foundation_dir.exists()


def test_extension_build_manifest_covers_packaged_python_import_closure() -> None:
    repo_root = REPO_ROOT
    manifest = tomllib.loads((repo_root / "blender_manifest.toml").read_text(encoding="utf-8"))
    build_paths = frozenset(Path(path) for path in manifest["build"]["paths"])

    missing = _missing_packaged_python_imports(repo_root, build_paths)

    assert not missing, "Missing packaged Python import targets: " + ", ".join(
        path.as_posix() for path in sorted(missing)
    )


@pytest.mark.parametrize(
    ("importer", "removed_path"),
    (
        (
            Path("nexus_web/provider/codec.py"),
            Path("nexus_web/area_targets.py"),
        ),
        (
            Path("nexus_web/runtime/__init__.py"),
            Path("nexus_web/runtime/manager.py"),
        ),
        (
            Path("nexus_web/runtime/gateway/__init__.py"),
            Path("nexus_web/runtime/gateway/helper.py"),
        ),
        (
            Path("nexus_web/runtime/availability/package/__init__.py"),
            Path("nexus_web/runtime/availability/package/discovery.py"),
        ),
    ),
)
def test_packaged_dynamic_import_target_missing_from_manifest_is_rejected(
    importer: Path,
    removed_path: Path,
) -> None:
    repo_root = REPO_ROOT
    manifest = tomllib.loads((repo_root / "blender_manifest.toml").read_text(encoding="utf-8"))
    build_paths = frozenset(Path(path) for path in manifest["build"]["paths"])

    missing = _missing_packaged_python_imports(repo_root, build_paths - {removed_path})

    assert removed_path in _PACKAGED_DYNAMIC_IMPORT_PATHS[importer]
    assert removed_path in missing


@pytest.mark.parametrize(
    ("importer", "package_root", "removed_path"),
    (
        (
            Path("nexus_web/provider/codec.py"),
            Path("nexus_web/contracts"),
            Path("nexus_web/contracts/__init__.py"),
        ),
        (
            Path("nexus_web/provider/codec.py"),
            Path("nexus_web/runtime"),
            Path("nexus_web/runtime/webui/state/__init__.py"),
        ),
    ),
)
def test_packaged_dynamic_import_tree_missing_from_manifest_is_rejected(
    importer: Path,
    package_root: Path,
    removed_path: Path,
) -> None:
    repo_root = REPO_ROOT
    manifest = tomllib.loads((repo_root / "blender_manifest.toml").read_text(encoding="utf-8"))
    build_paths = frozenset(Path(path) for path in manifest["build"]["paths"])

    missing = _missing_packaged_python_imports(repo_root, build_paths - {removed_path})

    assert package_root in _PACKAGED_DYNAMIC_IMPORT_TREES[importer]
    assert removed_path in missing


@pytest.mark.parametrize(
    "importer",
    sorted(_PACKAGED_DYNAMIC_IMPORT_PATHS.keys() | _PACKAGED_DYNAMIC_IMPORT_TREES.keys()),
)
def test_packaged_dynamic_importer_missing_from_manifest_is_rejected(importer: Path) -> None:
    repo_root = REPO_ROOT
    manifest = tomllib.loads((repo_root / "blender_manifest.toml").read_text(encoding="utf-8"))
    build_paths = frozenset(Path(path) for path in manifest["build"]["paths"])

    missing = _missing_packaged_python_imports(repo_root, build_paths - {importer})

    assert importer in missing


def _missing_packaged_python_imports(repo_root: Path, build_paths: frozenset[Path]) -> set[Path]:
    missing = {
        importer
        for importer in _PACKAGED_DYNAMIC_IMPORT_PATHS.keys() | _PACKAGED_DYNAMIC_IMPORT_TREES.keys()
        if importer not in build_paths
    }
    for relative_path in sorted(path for path in build_paths if path.suffix == ".py"):
        text = (repo_root / relative_path).read_text(encoding="utf-8")
        module_names = _local_static_imports(relative_path, ast.parse(text, filename=relative_path.as_posix()))
        for module_name in module_names:
            for imported_path in _existing_module_paths(repo_root, module_name):
                if imported_path not in build_paths:
                    missing.add(imported_path)

        for imported_path in _PACKAGED_DYNAMIC_IMPORT_PATHS.get(relative_path, ()):
            if imported_path not in build_paths:
                missing.add(imported_path)

        for package_root in _PACKAGED_DYNAMIC_IMPORT_TREES.get(relative_path, ()):
            for imported_path in _existing_package_tree_paths(repo_root, package_root):
                if imported_path not in build_paths:
                    missing.add(imported_path)
    return missing


def test_packaged_import_closure_resolves_root_relative_imports() -> None:
    tree = ast.parse("from . import examples\nfrom .nexus_web import api\n")

    assert _local_static_imports(Path("__init__.py"), tree) == {
        "examples",
        "nexus_web",
        "nexus_web.api",
    }


def _local_static_imports(relative_path: Path, tree: ast.AST) -> set[str]:
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            parent_module = _resolve_import_from_module(relative_path, node)
            if parent_module is None:
                continue
            if parent_module:
                imports.add(parent_module)
                imports.update(f"{parent_module}.{alias.name}" for alias in node.names)
            else:
                imports.update(alias.name for alias in node.names)
    return {
        module
        for module in imports
        if module == "examples" or module == "nexus_web" or module.startswith(("examples.", "nexus_web."))
    }


def _resolve_import_from_module(relative_path: Path, node: ast.ImportFrom) -> str | None:
    if node.level == 0:
        return node.module
    package_parts = _module_parts_for_relative_path(relative_path)
    if node.level > len(package_parts) + 1:
        return None
    base_length = len(package_parts) - node.level + 1
    if base_length < 0:
        return None
    base_parts = package_parts[:base_length]
    if node.module is not None:
        base_parts.extend(node.module.split("."))
    return ".".join(base_parts)


def _module_parts_for_relative_path(relative_path: Path) -> list[str]:
    # A module's package is its path minus the file stem; this holds for both
    # __init__.py (the package itself) and regular modules.
    return list(relative_path.with_suffix("").parts)[:-1]


def _existing_module_paths(repo_root: Path, module_name: str) -> tuple[Path, ...]:
    module_path = Path(*module_name.split("."))
    package_initializers = tuple(
        Path(*module_path.parts[:part_count]) / "__init__.py" for part_count in range(1, len(module_path.parts))
    )
    candidates = (*package_initializers, module_path.with_suffix(".py"), module_path / "__init__.py")
    return tuple(dict.fromkeys(path for path in candidates if (repo_root / path).is_file()))


def _existing_package_tree_paths(repo_root: Path, package_root: Path) -> tuple[Path, ...]:
    module_name = ".".join(package_root.parts)
    package_paths = (*_existing_module_paths(repo_root, module_name), package_root / "__init__.py")
    tree_paths = tuple(
        path.relative_to(repo_root) for path in sorted((repo_root / package_root).rglob("*.py")) if path.is_file()
    )
    return tuple(dict.fromkeys((*package_paths, *tree_paths)))


def test_formal_doc_paths_are_shared_by_gate_and_static_scan() -> None:
    assert len(FORMAL_DOC_PATHS) == 16
    assert tuple(path for path in verify._FULL_REQUIRED_PATHS if path.startswith("docs/")) == FORMAL_DOC_PATHS
    assert tuple(path for path in web_static_rules._TEXT_SCAN_FILES if path.startswith("docs/")) == FORMAL_DOC_PATHS


_FORMAL_DOC_INDEX_PATHS: tuple[str, ...] = ("docs/README.md", "docs/en/README.md")
_MARKDOWN_FILE_LIST_ITEM = re.compile(r"^\s*-\s+\[[^]]+]\(([^)]+)\)\s*$", re.MULTILINE)
_MARKDOWN_LINK = re.compile(r"!?\[[^]\n]*]\(([^)\n]+)\)")
_INLINE_CODE = re.compile(r"`+[^`\n]*`+")


def _local_markdown_target(raw_target: str) -> str | None:
    target = raw_target.strip()
    if target.startswith("<") and ">" in target:
        target = target[1 : target.index(">")]
    else:
        target = target.split(maxsplit=1)[0]
    if target.startswith(("#", "//")) or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target):
        return None
    target = unquote(target.split("#", 1)[0].split("?", 1)[0])
    return target or None


def _formal_doc_paths_listed_in_index(index_path: str, source: str) -> frozenset[str]:
    index_parent = Path(index_path).parent.as_posix()
    listed_paths: set[str] = set()
    for raw_target in _MARKDOWN_FILE_LIST_ITEM.findall(source):
        target = _local_markdown_target(raw_target)
        if target is None or not target.endswith(".md"):
            continue
        listed_paths.add(posixpath.normpath(posixpath.join(index_parent, target)))
    return frozenset(listed_paths)


def _assert_formal_doc_index_matches(index_path: str, source: str) -> None:
    expected = frozenset(FORMAL_DOC_PATHS)
    actual = _formal_doc_paths_listed_in_index(index_path, source)
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    assert not missing and not extra, (
        f"{index_path} formal document set mismatch"
        f"\nmissing: {', '.join(missing) if missing else '(none)'}"
        f"\nextra: {', '.join(extra) if extra else '(none)'}"
    )


@pytest.mark.parametrize("index_path", _FORMAL_DOC_INDEX_PATHS)
def test_formal_doc_indexes_match_shared_file_set(index_path: str) -> None:
    source = (REPO_ROOT / index_path).read_text(encoding="utf-8")
    _assert_formal_doc_index_matches(index_path, source)


def test_formal_doc_index_mismatch_reports_missing_and_extra() -> None:
    index_path = "docs/README.md"
    source = (REPO_ROOT / index_path).read_text(encoding="utf-8")
    changed_source = source.replace("- [zh/入口边界.md](zh/入口边界.md)\n", "")
    changed_source += "\n- [extra.md](extra.md)\n"

    with pytest.raises(AssertionError) as exc_info:
        _assert_formal_doc_index_matches(index_path, changed_source)

    message = str(exc_info.value)
    assert "missing: docs/zh/入口边界.md" in message
    assert "extra: docs/extra.md" in message


def test_formal_doc_index_check_ignores_headings_and_link_labels() -> None:
    index_path = "docs/README.md"
    source = (REPO_ROOT / index_path).read_text(encoding="utf-8")
    changed_source = source.replace("# Nexus UI Web 文档", "# 文档入口", 1).replace(
        "[zh/入口边界.md](zh/入口边界.md)",
        "[入口说明](zh/入口边界.md)",
        1,
    )

    _assert_formal_doc_index_matches(index_path, changed_source)


def _markdown_without_code_examples(source: str) -> str:
    prose_lines: list[str] = []
    active_fence: str | None = None
    for line in source.splitlines():
        stripped = line.lstrip()
        fence = next((marker for marker in ("```", "~~~") if stripped.startswith(marker)), None)
        if active_fence is not None:
            if fence == active_fence:
                active_fence = None
            continue
        if fence is not None:
            active_fence = fence
            continue
        prose_lines.append(_INLINE_CODE.sub("", line))
    return "\n".join(prose_lines)


def _formal_doc_local_link_errors(repo_root: Path, source_path: str, source: str) -> tuple[str, ...]:
    errors: list[str] = []
    resolved_root = repo_root.resolve()
    source_parent = Path(source_path).parent
    for raw_target in _MARKDOWN_LINK.findall(_markdown_without_code_examples(source)):
        target = _local_markdown_target(raw_target)
        if target is None:
            continue
        resolved_target = (resolved_root / source_parent / target).resolve()
        try:
            relative_target = resolved_target.relative_to(resolved_root).as_posix()
        except ValueError:
            errors.append(f"{source_path}: link {raw_target!r} points outside the repository")
            continue
        if not (resolved_target.is_file() or resolved_target.is_dir()):
            errors.append(f"{source_path}: link {raw_target!r} target does not exist: {relative_target}")
    return tuple(errors)


def test_formal_docs_local_markdown_links_exist() -> None:
    errors = tuple(
        error
        for source_path in FORMAL_DOC_PATHS
        for error in _formal_doc_local_link_errors(
            REPO_ROOT,
            source_path,
            (REPO_ROOT / source_path).read_text(encoding="utf-8"),
        )
    )
    assert not errors, "Broken local Markdown links:\n" + "\n".join(errors)


def test_formal_doc_local_link_error_identifies_source_link_and_reason(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo with spaces"
    source_path = "docs/zh/来源.md"
    source = "[missing](<../不存在 目录/目标.md>)"

    assert _formal_doc_local_link_errors(repo_root, source_path, source) == (
        "docs/zh/来源.md: link '<../不存在 目录/目标.md>' target does not exist: docs/不存在 目录/目标.md",
    )


def test_formal_doc_local_links_handle_spaces_chinese_and_relative_paths(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo with spaces"
    target = repo_root / "docs" / "目标 目录" / "文件.md"
    target.parent.mkdir(parents=True)
    target.touch()

    assert (
        _formal_doc_local_link_errors(
            repo_root,
            "docs/zh/来源.md",
            "[target](<../目标 目录/文件.md>)",
        )
        == ()
    )


def test_formal_doc_local_link_check_ignores_external_and_example_text(tmp_path: Path) -> None:
    source = """
[external](https://example.com/missing.md)
[email](mailto:docs@example.com)
[section](#local-heading)
`[inline example](missing-inline.md)`
```markdown
[fenced example](missing-fenced.md)
```
"""

    assert _formal_doc_local_link_errors(tmp_path, "docs/example.md", source) == ()


_DOC_TRANSLATION_PAIRS: tuple[tuple[str, str], ...] = (
    ("docs/zh/入口边界.md", "docs/en/entry.md"),
    ("docs/zh/架构地图.md", "docs/en/map.md"),
    ("docs/zh/资源权限.md", "docs/en/resource.md"),
    ("docs/zh/窗口输入.md", "docs/en/input.md"),
    ("docs/zh/通信协议.md", "docs/en/protocol.md"),
    ("docs/zh/运行架构.md", "docs/en/runtime.md"),
    ("docs/zh/质量门禁.md", "docs/en/gate.md"),
)


def test_doc_translation_pairs_track_section_structure() -> None:
    for zh_path, en_path in _DOC_TRANSLATION_PAIRS:
        zh_text = (REPO_ROOT / zh_path).read_text(encoding="utf-8")
        en_text = (REPO_ROOT / en_path).read_text(encoding="utf-8")
        assert zh_text.count("\n## ") == en_text.count("\n##"), (
            f"{zh_path} / {en_path} section count drifted; update the translation together"
        )


def test_gate_docs_explain_core_web_window_boundary() -> None:
    repo_root = REPO_ROOT
    gate_text = (repo_root / "GATE.md").read_text(encoding="utf-8")
    docs_text = (repo_root / "docs" / "zh" / "质量门禁.md").read_text(encoding="utf-8")

    assert "may use both Core and Web" in gate_text
    assert "does not support mixing" in gate_text
    assert "Open separate Core and Web windows" in gate_text
    assert "同一个插件可以同时使用 Core 和 Web" in docs_text
    assert "当前不支持同一窗口混排" in docs_text
    assert "分别打开 Core 窗口和 Web 窗口" in docs_text


def test_assets_tree_tracks_only_curated_project_resources() -> None:
    repo_root = REPO_ROOT
    result = subprocess.run(
        ("git", "ls-files", "assets"),
        cwd=repo_root,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
    )

    assert set(result.stdout.splitlines()) == {
        "assets/brand/nexus-web-icon.ico",
        "assets/brand/nexus-web-macos-icon.icns",
        "assets/brand/nexus-web-logo.png",
        "assets/brand/nexus-web-logo.svg",
        "assets/readme/badges/blender.svg",
        "assets/readme/badges/license.svg",
        "assets/readme/badges/macos.svg",
        "assets/readme/badges/windows.svg",
        "assets/readme/overview-en.svg",
        "assets/readme/overview-static.svg",
        "assets/readme/overview-zh.svg",
    }


def test_full_upgrade_required_paths_still_exist() -> None:
    # The precise gate upgrades to full when a changed path matches one of these
    # exact-path lists. If a pinned file is renamed but the list is not updated,
    # the entry becomes a dead string that never matches again, silently dropping
    # the upgrade (a false negative with no alarm). Assert each entry still names
    # a real file so any rename forces a synchronized list update.
    repo_root = REPO_ROOT

    for relative in (*verify._FULL_REQUIRED_PATHS, *verify._FULL_REQUIRED_API_AND_RUNTIME_PATHS):
        assert (repo_root / relative).exists(), relative


def test_full_upgrade_required_prefixes_match_real_entries() -> None:
    # Prefixes route whole subtrees to full. An empty prefix (its directory gone
    # or renamed) would also stop matching without warning, so require each one
    # to cover at least one real file or directory.
    repo_root = REPO_ROOT

    for prefix in verify._FULL_REQUIRED_PREFIXES:
        base = repo_root / prefix.rstrip("/")
        assert base.exists(), prefix
        assert any(base.iterdir()), prefix
