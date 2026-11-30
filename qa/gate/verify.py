#!/usr/bin/env python3
"""Minimal gate entry for Nexus UI Web."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from qa.gate.formal_docs import FORMAL_DOC_PATHS


@dataclass(frozen=True)
class CommandStep:
    name: str
    argv: tuple[str, ...]


@dataclass(frozen=True)
class StepResult:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class StepReport:
    """One gate step's outcome plus the output to print for it.

    Steps run concurrently, so each captures its own output into ``output``
    instead of streaming to stdout; the runner prints reports in declared order
    afterwards to keep output deterministic and un-interleaved.
    """

    result: StepResult
    output: str


_FORMAL_TEST_PATHS: tuple[str, ...] = (
    "qa/tests/contracts",
    "qa/tests/runtime",
    "qa/tests/packaging",
)
_FULL_PYTHON_PATHS: tuple[str, ...] = (
    "__init__.py",
    "nexus_web",
    "qa/gate",
    *_FORMAL_TEST_PATHS,
)

_FULL_STATIC_STEPS: tuple[CommandStep, ...] = (
    CommandStep("ruff", ("ruff", "check", *_FULL_PYTHON_PATHS)),
    CommandStep("ruff-format", ("ruff", "format", "--check", *_FULL_PYTHON_PATHS)),
    CommandStep("pyright", ("pyright", *_FULL_PYTHON_PATHS)),
    CommandStep(
        "mypy",
        (
            "mypy",
            *_FULL_PYTHON_PATHS,
        ),
    ),
    CommandStep("lint-imports", ("lint-imports", "--config", ".importlinter")),
)


NativeCompileTarget = Literal["all", "helper", "bridge", "resolver"]
_NATIVE_TARGET_ORDER: tuple[NativeCompileTarget, ...] = ("helper", "bridge", "resolver")
_NATIVE_BRIDGE_CONTRACT_INPUTS: frozenset[str] = frozenset(
    {
        "nexus_web/native/bridge_contract.py",
        "nexus_web/native/include/nexus_web_bridge_contract.h",
    }
)
_NATIVE_BRIDGE_ABI_HEADER_INPUTS: frozenset[str] = frozenset(
    {
        "nexus_web/native/abi.py",
        "nexus_web/native/include/nexus_web_bridge.h",
        "nexus_web/native/symbols/contract.py",
    }
)
_HELPER_COMMON_ALL_NATIVE_INPUTS: frozenset[str] = frozenset(
    {
        "nexus_web/cef/helper_src/common/contract/upstream_event_ring.cc",
        "nexus_web/cef/helper_src/common/contract/upstream_event_ring.h",
    }
)
_HELPER_ROOT_NATIVE_INPUTS: frozenset[str] = frozenset(
    {
        "nexus_web/cef/helper_src/cursor_event_protocol.h",
    }
)
_HELPER_PROTOCOL_SHARED_INPUTS: frozenset[str] = frozenset(
    {
        "nexus_web/build_scripts/generators/helper_protocols.py",
        "nexus_web/cef/helper_src/common/contract/protocol_versions.h",
        "nexus_web/runtime/availability/package/metadata.py",
        "nexus_web/runtime/webui/protocol_base.py",
    }
)
_HELPER_PROTOCOL_MACOS_INPUTS: frozenset[str] = frozenset(
    {
        *_HELPER_PROTOCOL_SHARED_INPUTS,
        "nexus_web/cef/helper_src/macos/contract/protocol_versions.cmake",
    }
)


def _current_host_native_compile_steps(
    platform_name: str, targets: tuple[NativeCompileTarget, ...] = ("all",)
) -> tuple[CommandStep, ...]:
    if not targets:
        return ()
    if "all" in targets:
        if platform_name == "darwin":
            return (
                CommandStep(
                    "macos-native-compile",
                    ("python", "nexus_web/build_scripts/macos/verify_native_compile.py"),
                ),
            )
        if platform_name == "win32":
            return (
                CommandStep(
                    "windows-native-compile",
                    ("python", "nexus_web/build_scripts/windows/verify_native_compile.py"),
                ),
            )
        return ()
    if platform_name == "darwin":
        mac_steps: list[CommandStep] = []
        if "bridge" in targets:
            mac_steps.append(
                CommandStep(
                    "macos-native-bridge-compile",
                    ("python", "nexus_web/build_scripts/macos/verify_native_compile.py", "--bridge-only"),
                )
            )
        if "helper" in targets:
            mac_steps.append(
                CommandStep(
                    "macos-cef-helper-compile",
                    ("python", "nexus_web/build_scripts/macos/verify_native_compile.py", "--helper-only"),
                )
            )
        return tuple(mac_steps)
    if platform_name == "win32":
        windows_steps: list[CommandStep] = []
        if "helper" in targets:
            windows_steps.append(
                CommandStep(
                    "windows-cef-helper-compile",
                    ("python", "nexus_web/build_scripts/windows/verify_native_compile.py", "--helper-only"),
                )
            )
        if "bridge" in targets:
            windows_steps.append(
                CommandStep(
                    "windows-native-bridge-compile",
                    ("python", "nexus_web/build_scripts/windows/verify_native_compile.py", "--bridge-only"),
                )
            )
        if "resolver" in targets:
            windows_steps.append(
                CommandStep(
                    "windows-pdb-resolver-zig-checks",
                    ("python", "nexus_web/build_scripts/windows/zig_resolver_checks.py"),
                )
            )
            windows_steps.append(
                CommandStep(
                    "windows-pdb-resolver-compile",
                    ("python", "nexus_web/build_scripts/windows/verify_native_compile.py", "--resolver-only"),
                )
            )
        return tuple(windows_steps)
    return ()


def _pytest_step(targets: tuple[str, ...]) -> CommandStep:
    return CommandStep(
        "pytest-qa",
        (
            "python",
            "-m",
            "pytest",
            *targets,
            "-q",
            "-m",
            "not release_gate and not web_runtime",
        ),
    )


_PYTEST_QA_STEP = _pytest_step(_FORMAL_TEST_PATHS)
_FULL_STEPS: tuple[CommandStep, ...] = (_PYTEST_QA_STEP,)
_NATIVE_COMPILE_CODE_SUFFIXES: tuple[str, ...] = (
    ".c",
    ".cc",
    ".cpp",
    ".cxx",
    ".m",
    ".mm",
    ".h",
    ".hh",
    ".hpp",
    ".zig",
    ".cmake",
    ".ico",
    ".in",
    ".inc",
    ".rc",
)
_FORCE_NATIVE_ENV = "GATE_FORCE_NATIVE"
_FULL_REQUIRED_PATHS: tuple[str, ...] = (
    ".importlinter",
    ".python-version",
    "GATE.md",
    "blender_manifest.toml",
    *FORMAL_DOC_PATHS,
    "nexus_web/cef/cef_version.toml",
    "nexus_web/cef/version_config.py",
    "nexus_web/native/abi.py",
    "nexus_web/native/bridge_contract.py",
    "nexus_web/native/include/nexus_web_bridge.h",
    "nexus_web/native/include/nexus_web_bridge_contract.h",
    "nexus_web/native/symbols/contract.py",
    "nexus_web/runtime/availability/package/windows.py",
    "pyproject.toml",
)
_FULL_REQUIRED_API_AND_RUNTIME_PATHS: tuple[str, ...] = (
    "__init__.py",
    "qa/tests/contracts/public_api_baseline.txt",
    "qa/tests/contracts/test_public_api_surface.py",
    "nexus_web/__init__.py",
    "nexus_web/_public_conversion.py",
    "nexus_web/_public_messages.py",
    "nexus_web/api.py",
    "nexus_web/app.py",
    "nexus_web/availability.py",
    "nexus_web/public.py",
    "nexus_web/contracts/availability.py",
    "nexus_web/contracts/client_context.py",
    "nexus_web/client_context.py",
    "nexus_web/contracts/__init__.py",
    "nexus_web/contracts/dynlib.py",
    "nexus_web/contracts/errors.py",
    "nexus_web/contracts/interaction.py",
    "nexus_web/contracts/json.py",
    "nexus_web/contracts/session.py",
    "nexus_web/contracts/source.py",
    "nexus_web/contracts/ui.py",
    "nexus_web/provider/__init__.py",
    "nexus_web/py.typed",
    "nexus_web/host/lifecycle/actions.py",
    "nexus_web/runtime/__init__.py",
    "nexus_web/runtime/gateway/__init__.py",
    "nexus_web/runtime/gateway/helper.py",
    "nexus_web/runtime/gateway/manager_access.py",
    "nexus_web/runtime/gateway/sessions.py",
    "nexus_web/runtime/gateway/source.py",
    "nexus_web/runtime/helper/host_policy.py",
    "nexus_web/runtime/source/resource_resolver.py",
    "nexus_web/runtime/source/value_validation.py",
    "nexus_web/runtime/source/window_source.py",
    "nexus_web/identity/paths.py",
    "nexus_web/identity/runtime.py",
    "nexus_web/contracts/types.py",
    "nexus_web/contracts/window.py",
    "nexus_web/ui.py",
    "nexus_web/web.py",
    "nexus_web/windowing.py",
)
_FULL_REQUIRED_PREFIXES: tuple[str, ...] = (
    "qa/gate/",
    "nexus_web/build_scripts/",
    "nexus_web/bundles/",
    "nexus_web/cef/packaging/",
    "nexus_web/native/symbols/blender_pdb_resolver/",
)
_NO_FORMAL_QA_PREFIXES: tuple[str, ...] = (
    "assets/",
    "examples/",
    "docs/",
)
_PRECISE_PRODUCT_PREFIXES: tuple[str, ...] = ("nexus_web/",)
_PRECISE_TEST_PREFIXES: tuple[str, ...] = ("qa/tests/",)
_FORBIDDEN_TEST_PREFIXES: tuple[str, ...] = ("qa/tests/examples/",)
# The packaged import-closure check lives here; precise mode routes product
# changes to it so a new module missing from blender_manifest.toml is caught
# without waiting for full.
_PACKAGING_CLOSURE_TARGET: str = "qa/tests/packaging/test_gate.py"


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    expected = (_REPO_ROOT / ".python-version").read_text(encoding="ascii").strip()
    actual = f"{sys.version_info.major}.{sys.version_info.minor}"
    if actual != expected:
        print(
            f"源码检查需要 Python {expected}，当前为 {actual}。"
            "请在项目根目录运行 uv sync --locked --dev，再用项目环境重试。",
            file=sys.stderr,
        )
        return 2
    if args.mode == "precise":
        return _run_precise(tuple(args.changed_path), tuple(args.baseline))
    if args.mode == "full":
        return _run_full(references=tuple(args.baseline))
    raise AssertionError(f"Unknown mode: {args.mode}")


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="qa/gate/verify.py",
        description="Run Nexus UI Web gate checks.",
    )
    subparsers = parser.add_subparsers(dest="mode", required=True)
    precise_parser = subparsers.add_parser("precise", help="Run checks for changed paths.")
    precise_parser.add_argument(
        "--changed-path",
        action="append",
        required=True,
        help="Changed repository path. Pass once per changed path.",
    )
    full_parser = subparsers.add_parser("full", help="Run the current full gate without real runtime coverage.")
    for mode_parser in (precise_parser, full_parser):
        mode_parser.add_argument(
            "--baseline", action="append", default=[], help="Accepted/merge identity baseline; repeatable."
        )
    return parser.parse_args(argv)


def _run_precise(changed_path_args: tuple[str, ...], references: tuple[str, ...] = ()) -> int:
    _print_env_note()
    normalized_paths = tuple(_normalize_changed_path(path) for path in changed_path_args)
    if any(path is None for path in normalized_paths):
        print("[precise] 发现仓库外路径，升级到 full。")
        return _run_full(env_note=False, references=references)
    changed_paths = tuple(path for path in normalized_paths if path is not None)
    full_reason = _first_full_upgrade_reason(changed_paths)
    if full_reason is not None:
        print(f"[precise] {full_reason}，升级到 full。")
        return _run_full(env_note=False, references=references)
    if all(_needs_no_formal_qa(path) for path in changed_paths):
        reports = [_scope_skip_report()]
    else:
        reports = _execute_steps(_precise_step_runners(changed_paths, references)) or [_scope_skip_report()]
    return _report_outcome(reports)


def _run_full(*, env_note: bool = True, references: tuple[str, ...] = ()) -> int:
    if not os.path.lexists(_REPO_ROOT / ".git"):
        print(
            "The full check requires a Git clone to verify tracked files and commit history. "
            "Run git clone https://github.com/AIGODLIKE/NexusUIWeb.git and follow GATE.md. "
            "To check framework files in a source ZIP after setup, run "
            "uv run --locked --no-sync python nexus_web/build_scripts/generators/provider_build.py --check",
            file=sys.stderr,
        )
        return 2
    if env_note:
        _print_env_note()
    return _report_outcome(_execute_steps(_full_step_runners(references)))


def _report_outcome(reports: list[StepReport]) -> int:
    _print_reports(reports)
    results = [report.result for report in reports]
    _print_summary(results)
    return 0 if all(result.passed for result in results) else 1


def _identity_step(references: tuple[str, ...]) -> CommandStep:
    baseline_args = tuple(value for reference in references for value in ("--baseline", reference))
    return CommandStep(
        "provider-build-identity",
        (
            "python",
            "nexus_web/build_scripts/generators/provider_build.py",
            "--check",
            *baseline_args,
        ),
    )


def _full_step_runners(references: tuple[str, ...] = ()) -> list[Callable[[], StepReport]]:
    runners: list[Callable[[], StepReport]] = [partial(_run_command_step, step) for step in _FULL_STATIC_STEPS]
    runners.append(partial(_run_command_step, _identity_step(references)))
    runners.append(_run_web_static_rules)
    runners.extend(_full_native_compile_runners(sys.platform, _git_changed_paths()))
    runners.extend(partial(_run_command_step, step) for step in _FULL_STEPS)
    return runners


def _full_native_compile_runners(
    platform_name: str, changed_paths: tuple[str, ...] | None
) -> list[Callable[[], StepReport]]:
    all_native_steps = _current_host_native_compile_steps(platform_name)
    if not all_native_steps:
        return []
    if _force_native_requested():
        return [partial(_run_command_step, step) for step in all_native_steps]
    if changed_paths is None:
        return [partial(_run_command_step, step) for step in all_native_steps]
    targets = _native_compile_targets_for_changed_paths(platform_name, changed_paths)
    if not targets:
        return [
            partial(
                _native_compile_scope_report,
                "未检测到当前平台 native 编译输入变更；如需强制编译，设置 GATE_FORCE_NATIVE=1。",
            )
        ]
    return [partial(_run_command_step, step) for step in _current_host_native_compile_steps(platform_name, targets)]


def _precise_step_runners(
    changed_paths: tuple[str, ...], references: tuple[str, ...] = ()
) -> list[Callable[[], StepReport]]:
    runners: list[Callable[[], StepReport]] = []
    python_paths = _python_check_paths(changed_paths)
    if python_paths:
        runners.extend(partial(_run_command_step, step) for step in _python_check_steps(python_paths))
    if any(_is_product_path(path) for path in changed_paths):
        runners.append(partial(_run_command_step, _identity_step(references)))
        runners.append(
            partial(_run_command_step, CommandStep("lint-imports", ("lint-imports", "--config", ".importlinter")))
        )
    if _needs_web_static_rules(changed_paths):
        runners.append(_run_web_static_rules)
    test_targets = _pytest_targets(changed_paths)
    if test_targets:
        runners.append(partial(_run_command_step, _pytest_step(test_targets)))
    return runners


def _call_step_runner(runner: Callable[[], StepReport]) -> StepReport:
    return runner()


def _max_step_workers(runner_count: int) -> int:
    # Cap concurrent steps at the step count, but leave 2 cores for the OS so a
    # low-core host (CI, 2-4 cores) does not thrash launching every heavy step at
    # once; never drop below 1. This bounds step-level concurrency only -- a
    # single step (e.g. cmake --build --parallel) can still use all cores
    # internally, so it is system headroom, not a hard core reservation.
    return min(runner_count, max(1, (os.cpu_count() or 4) - 2))


def _execute_steps(runners: list[Callable[[], StepReport]]) -> list[StepReport]:
    if not runners:
        return []
    if _sequential_requested():
        return [runner() for runner in runners]
    # Threads are enough: each command step blocks on its subprocess (the GIL is
    # released while waiting) and the in-process red-line scan overlaps the rest.
    # pool.map preserves input order, so reports stay in declared order.
    with ThreadPoolExecutor(max_workers=_max_step_workers(len(runners))) as pool:
        return list(pool.map(_call_step_runner, runners))


def _sequential_requested() -> bool:
    # Escape hatch: GATE_SEQUENTIAL=1 runs steps one at a time (low-core hosts,
    # deterministic scheduling, or debugging a single step).
    return os.environ.get("GATE_SEQUENTIAL", "") not in {"", "0"}


def _scope_skip_report() -> StepReport:
    return StepReport(StepResult("precise-scope", True, "无需正式 QA"), "")


def _native_compile_scope_report(detail: str) -> StepReport:
    return StepReport(StepResult("native-compile-scope", True, detail), f"[gate] native-compile-scope\n{detail}\n")


def _force_native_requested() -> bool:
    return os.environ.get(_FORCE_NATIVE_ENV, "") not in {"", "0"}


def _print_env_note() -> None:
    if not (_REPO_ROOT / ".venv").exists():
        print("[env] 未找到仓库 .venv；本次会使用 PATH 上的工具。")


def _run_command_step(step: CommandStep) -> StepReport:
    header = f"[gate] {step.name}\n"
    executable = _resolve_executable(step.argv[0])
    if executable is None:
        return StepReport(StepResult(step.name, False, f"缺少工具：{step.argv[0]}"), header)
    command = (executable, *step.argv[1:])
    completed = subprocess.run(
        command,
        cwd=_REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = header + completed.stdout + completed.stderr
    if completed.returncode == 0:
        return StepReport(StepResult(step.name, True, "通过"), output)
    return StepReport(StepResult(step.name, False, f"失败，退出码 {completed.returncode}"), output)


def _resolve_executable(name: str) -> str | None:
    if name in {"python", "python3"}:
        return sys.executable
    for venv_dir_name in ("Scripts", "bin"):
        venv_dir = _REPO_ROOT / ".venv" / venv_dir_name
        for candidate_name in _executable_candidate_names(name):
            venv_tool = venv_dir / candidate_name
            if venv_tool.exists():
                return str(venv_tool)
    return shutil.which(name)


def _executable_candidate_names(name: str) -> tuple[str, ...]:
    if sys.platform != "win32":
        return (name,)
    if Path(name).suffix:
        return (name,)
    return (name, f"{name}.exe", f"{name}.cmd", f"{name}.bat")


def _git_changed_paths() -> tuple[str, ...] | None:
    git = _resolve_executable("git")
    if git is None:
        return None
    diff = (git, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=ACDMRTUXB")
    staged = _git_name_output((*diff, "--cached", "HEAD", "--"))
    unstaged = _git_name_output((*diff, "--"))
    if staged is None or unstaged is None:
        return None
    untracked = _git_name_output((git, "ls-files", "-z", "--others", "--exclude-standard"))
    if untracked is None:
        return None
    # Git already reports repository-relative paths. Resolving them would
    # classify a changed symlink by its target instead of its tracked name.
    return _dedupe((*staged, *unstaged, *untracked))


def _git_name_output(command: tuple[str, ...]) -> tuple[str, ...] | None:
    completed = subprocess.run(
        command,
        cwd=_REPO_ROOT,
        check=False,
        capture_output=True,
    )
    if completed.returncode != 0:
        return None
    paths = completed.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    return tuple(path for path in paths if path)


def _run_web_static_rules() -> StepReport:
    from qa.gate.web_static_rules import check_web_static_rules

    violations = check_web_static_rules(_REPO_ROOT)
    header = "[gate] web-red-lines\n"
    if not violations:
        return StepReport(StepResult("web-red-lines", True, "通过"), header)
    body = "".join(f"{violation.path}:{violation.line}: {violation.message}\n" for violation in violations)
    return StepReport(StepResult("web-red-lines", False, f"发现 {len(violations)} 个红线问题"), header + body)


def _print_reports(reports: list[StepReport]) -> None:
    for report in reports:
        if report.output:
            print(report.output, end="" if report.output.endswith("\n") else "\n")


def _print_summary(results: list[StepResult]) -> None:
    print("[summary]")
    for result in results:
        mark = "PASS" if result.passed else "FAIL"
        print(f"{mark} {result.name}: {result.detail}")


def _normalize_changed_path(path_text: str) -> str | None:
    if not path_text:
        return None
    path = Path(path_text)
    absolute = path.resolve(strict=False) if path.is_absolute() else (_REPO_ROOT / path).resolve(strict=False)
    try:
        relative = absolute.relative_to(_REPO_ROOT)
    except ValueError:
        return None
    normalized = relative.as_posix()
    if normalized in {"", "."}:
        return "."
    return normalized


def _first_full_upgrade_reason(changed_paths: tuple[str, ...]) -> str | None:
    for path in changed_paths:
        if path == ".":
            return "无法识别仓库根路径变更"
        if path in _FULL_REQUIRED_PATHS:
            return f"{path} 影响全局门禁或发布口径"
        if path in _FULL_REQUIRED_API_AND_RUNTIME_PATHS:
            return f"{path} 影响公开 API 或 runtime 边界"
        if _has_prefix(path, _FULL_REQUIRED_PREFIXES):
            return f"{path} 影响全局门禁、构建或发布规则"
        if _has_prefix(path, _FORBIDDEN_TEST_PREFIXES):
            return f"{path} 是禁止的 examples 测试路径"
        if _needs_no_formal_qa(path) or _is_precise_supported_path(path):
            continue
        return f"{path} 是无法识别的新路径"
    return None


def _native_compile_targets_for_changed_paths(
    platform_name: str, changed_paths: tuple[str, ...]
) -> tuple[NativeCompileTarget, ...]:
    targets: list[NativeCompileTarget] = []
    for path in changed_paths:
        if platform_name == "win32" and path in {
            "nexus_web/native/symbols/contract.py",
            "nexus_web/native/symbols/blender_pdb_resolver/zig/tools/generate_targets.py",
        }:
            # These inputs affect the resolver in addition to any existing
            # bridge target selected below.
            targets.append("resolver")
        target = _native_compile_target_for_path(platform_name, path)
        if target == "all":
            return ("all",)
        if target is not None:
            targets.append(target)
    return _dedupe_native_targets(tuple(targets))


def _native_compile_target_for_path(platform_name: str, path: str) -> NativeCompileTarget | None:
    if platform_name not in {"darwin", "win32"}:
        return None
    if path == "nexus_web/native/include/nexus_web_page_fault.h":
        return "all"
    if path.startswith("nexus_web/native/src/common/") and _is_native_compile_input(path):
        return "bridge"
    if path in {
        "nexus_web/build_scripts/_shared/native_compile.py",
        "nexus_web/build_scripts/_shared/repo.py",
    }:
        return "all"
    if platform_name == "darwin":
        return _macos_native_compile_target_for_path(path)
    if platform_name == "win32":
        return _windows_native_compile_target_for_path(path)
    return None


def _macos_native_compile_target_for_path(path: str) -> NativeCompileTarget | None:
    if path == "nexus_web/build_scripts/macos/build_frame_broker.py":
        return "helper"
    if path in _HELPER_PROTOCOL_MACOS_INPUTS:
        return "helper"
    if path in _HELPER_ROOT_NATIVE_INPUTS:
        return "helper"
    if path in _HELPER_COMMON_ALL_NATIVE_INPUTS:
        return "all"
    if _has_prefix(path, ("nexus_web/cef/helper_src/common/",)) and _is_native_compile_input(path):
        return "helper"
    if path == "nexus_web/build_scripts/macos/verify_native_compile.py":
        return "all"
    if path == "nexus_web/build_scripts/generators/native_contracts.py":
        return "bridge"
    if path in _NATIVE_BRIDGE_CONTRACT_INPUTS:
        return "bridge"
    if path in _NATIVE_BRIDGE_ABI_HEADER_INPUTS:
        return "bridge"
    if path == "nexus_web/build_scripts/macos/build_helper.py":
        return "helper"
    if path == "assets/brand/nexus-web-macos-icon.icns":
        return "helper"
    if path == "nexus_web/build_scripts/macos/build_native.py":
        return "bridge"
    if _has_prefix(path, ("nexus_web/cef/helper_src/macos/",)) and _is_native_compile_input(path):
        return "helper"
    if _has_prefix(path, ("nexus_web/native/src/macos/", "nexus_web/native/include/")) and _is_native_compile_input(
        path
    ):
        return "all"
    return None


def _windows_native_compile_target_for_path(path: str) -> NativeCompileTarget | None:
    if path == "assets/brand/nexus-web-icon.ico":
        return "resolver"
    if path in _HELPER_PROTOCOL_SHARED_INPUTS:
        return "helper"
    if path in _HELPER_ROOT_NATIVE_INPUTS:
        return "helper"
    if path in _HELPER_COMMON_ALL_NATIVE_INPUTS:
        return "all"
    if _has_prefix(path, ("nexus_web/cef/helper_src/common/",)) and _is_native_compile_input(path):
        return "helper"
    if path == "nexus_web/build_scripts/windows/verify_native_compile.py":
        return "all"
    if path == "nexus_web/build_scripts/generators/native_contracts.py":
        return "all"
    if path in _NATIVE_BRIDGE_CONTRACT_INPUTS:
        return "helper"
    if path in _NATIVE_BRIDGE_ABI_HEADER_INPUTS:
        return "bridge"
    if path == "nexus_web/build_scripts/windows/Build-NexusWebUIRuntime.ps1":
        return "helper"
    if path == "nexus_web/build_scripts/windows/Build-WindowsBridgeMinimal.ps1":
        return "bridge"
    if _has_prefix(path, ("nexus_web/cef/helper_src/windows/runtime/",)) and _is_native_compile_input(path):
        return "helper"
    if _has_prefix(path, ("nexus_web/native/src/windows/", "nexus_web/native/include/")) and _is_native_compile_input(
        path
    ):
        return "bridge"
    if _has_prefix(path, ("nexus_web/native/symbols/blender_pdb_resolver/zig/",)):
        if _is_native_compile_input(path) or path.endswith(".json"):
            return "resolver"
        return None
    if path in {
        "nexus_web/build_scripts/windows/zig_resolver_build.py",
        "nexus_web/build_scripts/windows/zig_resolver_checks.py",
        "nexus_web/build_scripts/windows/zig_resolver_artifact.py",
        "nexus_web/build_scripts/windows/zig_resolver_errors.py",
        "nexus_web/build_scripts/windows/zig_tree_identity.py",
        "nexus_web/build_scripts/windows/pe_imports.py",
    }:
        return "resolver"
    return None


def _is_native_compile_input(path: str) -> bool:
    name = Path(path).name
    return name == "CMakeLists.txt" or path.endswith(_NATIVE_COMPILE_CODE_SUFFIXES)


def _dedupe_native_targets(targets: tuple[NativeCompileTarget, ...]) -> tuple[NativeCompileTarget, ...]:
    return tuple(target for target in _NATIVE_TARGET_ORDER if target in targets)


def _needs_no_formal_qa(path: str) -> bool:
    return _has_prefix(path, _NO_FORMAL_QA_PREFIXES)


def _is_precise_supported_path(path: str) -> bool:
    if _has_prefix(path, _PRECISE_TEST_PREFIXES):
        return True
    if _is_product_path(path):
        candidate = _REPO_ROOT / path
        return candidate.exists() and (candidate.is_dir() or path.endswith(".py"))
    return False


def _is_product_path(path: str) -> bool:
    return _has_prefix(path, _PRECISE_PRODUCT_PREFIXES)


def _needs_web_static_rules(changed_paths: tuple[str, ...]) -> bool:
    return any(_is_product_path(path) or _has_prefix(path, ("qa/tests/",)) for path in changed_paths)


def _python_check_paths(changed_paths: tuple[str, ...]) -> tuple[str, ...]:
    paths: list[str] = []
    for path in changed_paths:
        if _has_prefix(path, ("qa/tests/", "nexus_web/")):
            candidate = _REPO_ROOT / path
            if candidate.is_dir() or (candidate.is_file() and path.endswith(".py")):
                paths.append(path)
    return _dedupe(paths)


def _python_check_steps(paths: tuple[str, ...]) -> tuple[CommandStep, ...]:
    return (
        CommandStep("ruff", ("ruff", "check", *paths)),
        CommandStep("ruff-format", ("ruff", "format", "--check", *paths)),
        CommandStep("pyright", ("pyright", *paths)),
        CommandStep("mypy", ("mypy", *paths)),
    )


def _pytest_targets(changed_paths: tuple[str, ...]) -> tuple[str, ...]:
    targets: list[str] = []
    for path in changed_paths:
        targets.extend(_pytest_targets_for_path(path))
    deduped = list(_dedupe(targets))
    # Any product change can pull a new module into the packaged import closure,
    # but per-path routing for runtime/host/backend/provider only points at
    # runtime/contracts. Add the closure check so precise catches an unlisted
    # module without escalating to full. Skip only when the closure test itself
    # or the whole packaging directory is already included.
    if any(_is_product_path(path) for path in changed_paths) and not any(
        target in {"qa/tests/packaging", _PACKAGING_CLOSURE_TARGET} for target in deduped
    ):
        deduped.append(_PACKAGING_CLOSURE_TARGET)
    return tuple(deduped)


def _pytest_targets_for_path(path: str) -> tuple[str, ...]:
    if path.startswith("qa/tests/contracts/fixtures/provider_legacy_"):
        return ("qa/tests/contracts/test_provider.py", "qa/tests/contracts/test_provider_identity.py")
    if _has_prefix(path, _PRECISE_TEST_PREFIXES):
        candidate = _REPO_ROOT / path
        if not candidate.exists():
            return _FORMAL_TEST_PATHS
        if candidate.is_dir() or _is_collectable_test_module(path):
            return (path,)
        # Shared fixtures, conftest, and other non-test modules collect no tests
        # on their own; run the enclosing directory so their dependent tests run.
        return (Path(path).parent.as_posix(),)
    if path == "nexus_web":
        return _FORMAL_TEST_PATHS
    if path in {"nexus_web/identity/build_validation.py", "nexus_web/identity/provider_build.py"}:
        return ("qa/tests/contracts", "qa/tests/runtime", "qa/tests/packaging/test_provider_build.py")
    if _has_prefix(path, ("nexus_web/host/", "nexus_web/backend/")):
        return ("qa/tests/runtime",)
    if _has_prefix(path, ("nexus_web/runtime/",)):
        return ("qa/tests/runtime", "qa/tests/contracts")
    if _has_prefix(path, ("nexus_web/native/symbols/",)):
        # The symbol subsystem's behavioral tests live under windows_symbols, but
        # its cache-dir/identity contract lives in contracts (test_runtime_identity),
        # so route the whole contracts dir like the generic native branch. The
        # blender_pdb_resolver/ tool dir already escalates to full before here.
        return ("qa/tests/runtime/windows_symbols", "qa/tests/packaging", "qa/tests/contracts")
    if _has_prefix(path, ("nexus_web/native/", "nexus_web/cef/")):
        # cef/native Python control logic is covered by the runtime suite and the
        # contract import-side-effect checks, not only by packaging/static rules.
        return ("qa/tests/runtime", "qa/tests/packaging", "qa/tests/contracts")
    # provider/registry.py keeps an explicit narrow mapping to its contract test;
    # every other public-surface file with a dedicated contract test is pinned in
    # _FULL_REQUIRED_API_AND_RUNTIME_PATHS and escalates to full before reaching
    # here. provider/hooks.py (the sibling that defines the re-exported provider
    # classes) is not pinned to full and falls through to the generic product
    # branch below, which already runs the whole contracts dir.
    if path == "nexus_web/provider/registry.py":
        return ("qa/tests/contracts/test_provider.py", "qa/tests/contracts/test_provider_identity.py")
    if _is_product_path(path):
        return ("qa/tests/contracts", "qa/tests/runtime")
    return ()


def _is_collectable_test_module(path: str) -> bool:
    name = Path(path).name
    return name.startswith("test_") and name.endswith(".py")


def _has_prefix(path: str, prefixes: tuple[str, ...]) -> bool:
    return any(path == prefix.rstrip("/") or path.startswith(prefix) for prefix in prefixes)


def _dedupe(paths: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for path in paths:
        if path not in seen:
            seen.add(path)
            result.append(path)
    return tuple(result)


if __name__ == "__main__":
    raise SystemExit(main())
