"""Static Web boundary rules for Nexus Web."""

from __future__ import annotations

import ast
import re
import subprocess
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from qa.gate.formal_docs import FORMAL_DOC_PATHS
from qa.gate.maintainability_metrics import (
    MaintainabilityMetric,
    collect_maintainability_metrics,
    iter_maintainability_source_files,
)
from qa.gate.maintainability_policy import check_maintainability_policy


@dataclass(frozen=True)
class StaticViolation:
    """A single static boundary violation."""

    path: Path
    line: int
    message: str


_PYTHON_SCAN_ROOTS: Final[tuple[str, ...]] = ("__init__.py", "nexus_web")
_TEXT_SCAN_FILES: Final[tuple[str, ...]] = (
    "__init__.py",
    "blender_manifest.toml",
    "GATE.md",
    *FORMAL_DOC_PATHS,
)
_TEXT_SCAN_DIRS: Final[tuple[str, ...]] = ("nexus_web",)
_TEXT_SCAN_SUFFIXES: Final[frozenset[str]] = frozenset(
    {
        "",
        ".cc",
        ".c",
        ".cmake",
        ".cpp",
        ".h",
        ".html",
        ".in",
        ".json",
        ".md",
        ".mm",
        ".plist",
        ".ps1",
        ".py",
        ".toml",
        ".txt",
    }
)
_IGNORED_DIR_NAMES: Final[frozenset[str]] = frozenset(
    {".git", ".venv", ".cache", "__pycache__", "CEF", "assets", "examples", "qa"}
)
_QA_TEST_ROOT: Final[str] = "qa/tests"
_EXAMPLES_TEST_ALLOWED_INTERNAL_PATHS: Final[dict[str, frozenset[str]]] = {
    "qa/tests/contracts/test_static_rules.py": frozenset({"examples", "examples/panel", "examples/panel/_bad.py"}),
    "qa/tests/packaging/test_gate.py": frozenset({"examples", "examples/panel/_drawing.py"}),
}
_EXAMPLES_TEST_FORBIDDEN_PATH_PREFIXES: Final[tuple[str, ...]] = ("examples/",)
_EXAMPLES_TEST_IMPORT_MESSAGE: Final[str] = "正式 QA 不测试 examples 行为；请把可复用覆盖迁移到 nexus_web 测试。"
_EXAMPLES_TEST_PATH_MESSAGE: Final[str] = "正式 QA 不能直接检查 examples 内部工具路径；只保留 examples 边界规则测试。"

_CORE_IMPORT_ALLOWLIST: Final[frozenset[tuple[str, str]]] = frozenset()
"""No formal Nexus Web code may import Core modules."""
_CORE_BRIDGE_CALL_ALLOWLIST: Final[frozenset[tuple[str, str]]] = frozenset()
"""No ``import_nexus_module`` bridge calls are allowed in Nexus Web."""
_NEXUS_BRIDGE_IMPORT_ALLOWLIST: Final[frozenset[str]] = frozenset()
"""No Nexus Web files may import the old Core bridge."""
_FORMAL_EXTERNAL_DRAW_FORBIDDEN_FILES: Final[frozenset[str]] = frozenset(
    {
        "nexus_web/runtime/__init__.py",
        "nexus_web/runtime/manager.py",
    }
)
"""Formal runtime entry modules must not expose the legacy external-surface draw entry."""
_AVAILABILITY_RUNTIME_OPERATION_NAMES: Final[frozenset[str]] = frozenset(
    {
        "browser_operation",
        "browser_back",
        "browser_forward",
        "browser_navigate",
        "browser_reload",
        "browser_state",
        "browser_stop",
        "clear_selected_pdb_dir",
        "close_session",
        "create_session",
        "create_visible_session",
        "dispatch_ime_input",
        "dispatch_keyboard_input",
        "dispatch_pointer_input",
        "draw_visible_sessions",
        "find_active_window_session",
        "get_existing_web_runtime",
        "get_web_runtime",
        "get_web_runtime_info",
        "get_draw_diagnostics",
        "get_helper_status",
        "get_session_summary",
        "list_sessions",
        "prepare_for_file_switch",
        "pump_webui_messages",
        "read_ime_viewport_rect",
        "remember_selected_pdb_dir",
        "request_ime_viewport_rect_probe",
        "reset_draw_diagnostics",
        "set_window_key",
        "start_helper",
        "stop_helper",
        "teardown",
        "update_visible_session_geometry",
    }
)
"""Top-level availability may not grow back runtime operation entry points."""
_AVAILABILITY_RUNTIME_OPERATION_MODULES: Final[frozenset[str]] = frozenset(
    {
        "runtime",
        "runtime.gateway",
        "runtime.gateway.helper",
        "runtime.gateway.sessions",
        "runtime.manager",
        "nexus_web.runtime",
        "nexus_web.runtime.gateway",
        "nexus_web.runtime.gateway.helper",
        "nexus_web.runtime.gateway.sessions",
        "nexus_web.runtime.manager",
    }
)
"""Top-level availability may not import runtime operation modules directly."""
_AVAILABILITY_RUNTIME_OPERATION_MODULE_PREFIXES: Final[tuple[str, ...]] = (
    "runtime.gateway",
    "runtime.manager",
    "nexus_web.runtime.gateway",
    "nexus_web.runtime.manager",
)
_AVAILABILITY_RUNTIME_OPERATION_SUBMODULES: Final[frozenset[str]] = frozenset({"gateway", "manager"})
_OLD_WEB_LOWER: Final[str] = "web" + "surface"
_OLD_WEB_CAP: Final[str] = "Web" + "Surface"
_OLD_WEB_UPPER: Final[str] = "WEB" + "SURFACE"
_CORE_PROVIDER_HOOK_MODULES: Final[frozenset[str]] = frozenset(
    {
        "_web_capability",
        "_external_surface_runtime_hooks",
        "_runtime." + _OLD_WEB_LOWER + "_widget_hooks",
    }
)
"""Core provider hooks that Nexus Web provider must not publish to."""
_RUNTIME_SHARED_STORE_FILES: Final[frozenset[str]] = frozenset(
    {
        "nexus_web/runtime/manager.py",
        "nexus_web/runtime/helper/pool.py",
        "nexus_web/runtime/helper/host_policy.py",
    }
)
"""Runtime shared-state owners that must use Nexus Web sharing directly."""
_RUNTIME_PRIVATE_REVERSE_IMPORT_PREFIXES: Final[tuple[str, ...]] = (
    "nexus_web/host/",
    "nexus_web/provider/",
    "nexus_web/sharing/",
)
"""Outer Web layers must not reach into runtime private modules."""
_MESH_IMPORTER_RULE_FILES: Final[tuple[str, ...]] = ("examples/demos/texture_studio/web/js/renderer3d.js",)
_MESH_REBUILD_NORMALS_TOKEN: Final[str] = "computeVertexNormals"

_BLENDER_MODULES: Final[frozenset[str]] = frozenset({"bpy", "gpu", "gpu_extras", "blf", "mathutils"})
_BLENDER_ALLOWED_PREFIXES: Final[tuple[str, ...]] = ("nexus_web/backend/",)
_DRIVER_NAMESPACE_ALLOWED_PREFIXES: Final[tuple[str, ...]] = (
    "nexus_web/backend/",
    "nexus_web/sharing/",
)
_SELF_FILE: Final[str] = "qa/gate/web_static_rules.py"
_OLD_SHARED_KEYS: Final[tuple[str, ...]] = (
    "nexus.web.runtime",
    "nexus." + _OLD_WEB_LOWER,
    "nexus.external_surface.runtime",
)
_OBSOLETE_IME_NATIVE_SHIM_TOKENS: Final[tuple[str, ...]] = (
    "nexus_web.runtime.input.ime.native",
    "_cleanup_legacy_ime_native_state_once",
    "_LEGACY_IME_NATIVE_PACKAGE",
)
_OLD_LOCAL_RESOURCE_SCHEMES: Final[tuple[str, ...]] = ("nexus://",)
_OLD_FORMAL_ENTRY_NAMES: Final[tuple[str, ...]] = (
    _OLD_WEB_CAP + "Options",
    "ui." + "web" + "_surface",
)
_OLD_FORMAL_TEXT_ENTRY_NAMES: Final[tuple[str, ...]] = (
    "plugin.web",
    "web.shell",
)
_OLD_FORMAL_ENTRY_ALLOWED_PREFIXES: Final[tuple[str, ...]] = ("examples/",)
_WINDOW_BOUNDARY_GUIDANCE: Final[str] = (
    "同一个插件可以同时使用 Core 和 Web，但第一版不支持同一窗口混排；请分别打开 Core 窗口和 Web 窗口。"
)
_OLD_RUNTIME_IDENTITY_TOKENS: Final[tuple[str, ...]] = (
    "NexusUI" + _OLD_WEB_CAP,
    "NEXUSUI" + "_" + _OLD_WEB_UPPER,
    "NEXUS" + "_ROUTE_A" + "_FRAME",
    "NexusUI/" + _OLD_WEB_CAP,
    "com.nexusui." + _OLD_WEB_LOWER,
    "nexusui-" + _OLD_WEB_LOWER,
    "route-a-" + "frame",
    "route_a" + "_frame",
    "RouteA" + "Frame",
    "nexus-cef-" + "root-dir",
    "nexus-cache-" + "dir",
    "nexus_" + _OLD_WEB_LOWER + "_runtime",
    "NexusUI" + "WebProtocol",
    "nexus" + _OLD_WEB_CAP + "PostMessage",
    "__nexus" + _OLD_WEB_CAP + "Interaction",
    "NexusUI-" + _OLD_WEB_CAP,
)
_OLD_RUNTIME_IDENTITY_LINE_PAIRS: Final[tuple[tuple[str, str, str], ...]] = (
    ("Nexus" + "UI", "Web" + "Surface", "NexusUI/" + _OLD_WEB_CAP),
)
_SESSION_ERROR_CODE_SOURCE: Final[str] = "nexus_web/contracts/errors.py"
_SESSION_ERROR_CONSTRUCTOR_NAMES: Final[frozenset[str]] = frozenset({"WebSessionError"})
_SESSION_ERROR_CODE_KW_CALL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "_mark_visible_session_error",
        "create_error_session",
        "mark_session_error",
    }
)


def check_web_static_rules(repo_root: Path) -> list[StaticViolation]:
    """Return Web split red-line violations for the current tree."""

    violations: list[StaticViolation] = []
    session_error_codes, code_load_violations = _load_web_session_error_code_values(repo_root)
    violations.extend(code_load_violations)
    scanned_python_paths: set[str] = set()
    invalid_python_paths: set[str] = set()
    for path in _iter_python_files(repo_root):
        relative = path.relative_to(repo_root).as_posix()
        scanned_python_paths.add(relative)
        text = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(text, filename=relative)
        except SyntaxError as exc:
            invalid_python_paths.add(relative)
            violations.append(StaticViolation(Path(relative), exc.lineno or 1, f"无法解析 Python 文件：{exc.msg}。"))
            continue
        violations.extend(_check_imports(relative, tree))
        violations.extend(_check_dynamic_imports(relative, tree))
        violations.extend(_check_nexus_bridge_calls(relative, tree))
        violations.extend(_check_old_entry_attributes(relative, tree))
        violations.extend(_check_error_path_rules(relative, tree))
        violations.extend(_check_session_error_code_literals(relative, tree, session_error_codes))
        violations.extend(_check_text_rules(relative, text))
    template_syntax_violations, invalid_template_paths = _check_python_template_syntax(repo_root)
    violations.extend(template_syntax_violations)
    invalid_python_paths.update(invalid_template_paths)
    for path in _iter_text_files(repo_root):
        relative = path.relative_to(repo_root).as_posix()
        if relative in scanned_python_paths:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        violations.extend(_check_text_rules(relative, text))
    violations.extend(_check_examples_test_firewall(repo_root))
    violations.extend(_check_tracked_cef_paths(repo_root))
    violations.extend(_check_forbidden_tracked_paths(repo_root))
    violations.extend(_check_forbidden_tracked_runtime_artifacts(repo_root))
    violations.extend(_check_runtime_identity_tokens(repo_root))
    violations.extend(_check_mesh_importer_rules(repo_root))
    violations.extend(_check_repository_maintainability(repo_root, skip_paths=invalid_python_paths))
    return sorted(violations, key=lambda item: (item.path.as_posix(), item.line, item.message))


def _check_python_template_syntax(repo_root: Path) -> tuple[list[StaticViolation], set[str]]:
    violations: list[StaticViolation] = []
    invalid_paths: set[str] = set()
    for path in iter_maintainability_source_files(repo_root):
        if not path.name.endswith(".py.in"):
            continue
        relative = path.relative_to(repo_root).as_posix()
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        except SyntaxError as exc:
            invalid_paths.add(relative)
            violations.append(StaticViolation(Path(relative), exc.lineno or 1, f"无法解析 Python 模板：{exc.msg}。"))
    return violations, invalid_paths


def _iter_python_files(repo_root: Path) -> Iterator[Path]:
    for root_name in _PYTHON_SCAN_ROOTS:
        root = repo_root / root_name
        if not root.exists():
            continue
        if root.is_file():
            if root.suffix == ".py" and not _is_ignored(root.relative_to(repo_root)):
                yield root
            continue
        for path in root.rglob("*.py"):
            if _is_ignored(path.relative_to(repo_root)):
                continue
            yield path


def _is_ignored(path: Path) -> bool:
    return any(part in _IGNORED_DIR_NAMES for part in path.parts)


def _check_examples_test_firewall(repo_root: Path) -> list[StaticViolation]:
    test_root = repo_root / _QA_TEST_ROOT
    if not test_root.exists():
        return []
    violations: list[StaticViolation] = []
    for path in sorted(test_root.rglob("*.py")):
        if "__pycache__" in path.relative_to(repo_root).parts:
            continue
        relative = path.relative_to(repo_root).as_posix()
        text = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(text, filename=relative)
        except SyntaxError as exc:
            violations.append(StaticViolation(Path(relative), exc.lineno or 1, f"无法解析 QA 测试文件：{exc.msg}。"))
            continue
        violations.extend(_check_examples_test_imports(relative, tree))
        violations.extend(_check_examples_test_internal_paths(relative, tree))
    return violations


def _check_examples_test_imports(relative: str, tree: ast.AST) -> Iterator[StaticViolation]:
    importlib_module_names, import_module_names = _dynamic_import_aliases(tree)
    pytest_module_names, importorskip_names = _pytest_importorskip_aliases(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_examples_module(alias.name):
                    yield StaticViolation(Path(relative), node.lineno, _EXAMPLES_TEST_IMPORT_MESSAGE)
        elif isinstance(node, ast.ImportFrom):
            module = node.module
            if module is not None and _is_examples_module(module):
                yield StaticViolation(Path(relative), node.lineno, _EXAMPLES_TEST_IMPORT_MESSAGE)
            elif module is None:
                for alias in node.names:
                    if _is_examples_module(alias.name):
                        yield StaticViolation(Path(relative), node.lineno, _EXAMPLES_TEST_IMPORT_MESSAGE)
        elif isinstance(node, ast.Call):
            module = _examples_test_dynamic_import_module(
                node,
                importlib_module_names,
                import_module_names,
                pytest_module_names,
                importorskip_names,
            )
            if module is not None and _is_examples_module(module):
                yield StaticViolation(Path(relative), node.lineno, _EXAMPLES_TEST_IMPORT_MESSAGE)


def _examples_test_dynamic_import_module(
    node: ast.Call,
    importlib_module_names: set[str],
    import_module_names: set[str],
    pytest_module_names: set[str],
    importorskip_names: set[str],
) -> str | None:
    if _is_dynamic_import_call(node, importlib_module_names, import_module_names):
        return _first_string_arg(node, keyword_names=("name",))
    if _is_pytest_importorskip_call(node, pytest_module_names, importorskip_names):
        return _first_string_arg(node, keyword_names=("modname",))
    return None


def _pytest_importorskip_aliases(tree: ast.AST) -> tuple[set[str], set[str]]:
    pytest_module_names = {"pytest"}
    importorskip_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "pytest":
                    pytest_module_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module == "pytest":
            for alias in node.names:
                if alias.name == "importorskip":
                    importorskip_names.add(alias.asname or alias.name)
    return pytest_module_names, importorskip_names


def _is_pytest_importorskip_call(
    node: ast.Call,
    pytest_module_names: set[str],
    importorskip_names: set[str],
) -> bool:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id in importorskip_names
    if isinstance(func, ast.Attribute):
        return func.attr == "importorskip" and isinstance(func.value, ast.Name) and func.value.id in pytest_module_names
    return False


def _check_examples_test_internal_paths(relative: str, tree: ast.AST) -> Iterator[StaticViolation]:
    reported_lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            normalized = _normalize_path_literal(node.value)
            if node.lineno not in reported_lines and _is_forbidden_examples_test_path(relative, normalized):
                reported_lines.add(node.lineno)
                yield StaticViolation(Path(relative), node.lineno, _EXAMPLES_TEST_PATH_MESSAGE)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            parts = _path_join_literal_parts(node)
            if not parts:
                continue
            normalized = _normalize_path_literal("/".join(parts))
            if node.lineno not in reported_lines and _is_forbidden_examples_test_path(relative, normalized):
                reported_lines.add(node.lineno)
                yield StaticViolation(Path(relative), node.lineno, _EXAMPLES_TEST_PATH_MESSAGE)


def _path_join_literal_parts(node: ast.AST) -> tuple[str, ...]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return (*_path_join_literal_parts(node.left), *_path_join_literal_parts(node.right))
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return (node.value,)
    if isinstance(node, ast.Call) and _is_path_constructor(node):
        return tuple(arg.value for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str))
    return ()


def _is_path_constructor(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == "Path"
    if isinstance(func, ast.Attribute):
        return func.attr == "Path"
    return False


def _normalize_path_literal(value: str) -> str:
    return value.replace("\\", "/").lstrip("./")


def _is_forbidden_examples_test_path(relative: str, normalized: str) -> bool:
    allowed_paths = _EXAMPLES_TEST_ALLOWED_INTERNAL_PATHS.get(relative, frozenset())
    if normalized in allowed_paths:
        return False
    return any(_matches_path_prefix(normalized, prefix) for prefix in _EXAMPLES_TEST_FORBIDDEN_PATH_PREFIXES)


def _matches_path_prefix(path: str, prefix: str) -> bool:
    return path == prefix.rstrip("/") or path.startswith(prefix)


def _iter_text_files(repo_root: Path) -> Iterator[Path]:
    for root_name in _TEXT_SCAN_FILES:
        root = repo_root / root_name
        if root.is_file():
            yield root
    for root_name in _TEXT_SCAN_DIRS:
        root = repo_root / root_name
        if not root.exists() or not root.is_dir():
            continue
        for path in root.rglob("*"):
            relative = path.relative_to(repo_root)
            if path.is_file() and not _is_ignored(relative) and _is_text_scan_file(relative):
                yield path


def _is_text_scan_file(relative: Path) -> bool:
    if relative.name == "CMakeLists.txt":
        return True
    return relative.suffix in _TEXT_SCAN_SUFFIXES


def _load_web_session_error_code_values(repo_root: Path) -> tuple[dict[str, str], list[StaticViolation]]:
    path = repo_root / _SESSION_ERROR_CODE_SOURCE
    if not path.is_file():
        return {}, []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=_SESSION_ERROR_CODE_SOURCE)
    except (OSError, SyntaxError) as exc:
        line = exc.lineno if isinstance(exc, SyntaxError) and exc.lineno is not None else 1
        return {}, [StaticViolation(Path(_SESSION_ERROR_CODE_SOURCE), line, "无法读取 WebSessionErrorCode。")]
    return _web_session_error_code_values(tree), []


def _web_session_error_code_values(tree: ast.AST) -> dict[str, str]:
    for node in getattr(tree, "body", ()):
        if isinstance(node, ast.ClassDef) and node.name == "WebSessionErrorCode":
            values: dict[str, str] = {}
            for item in node.body:
                value = _assigned_string_value(item)
                if value is not None:
                    member_name = _assigned_name(item)
                    if member_name is not None:
                        values[value] = member_name
            return values
    return {}


def _assigned_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id
    return None


def _assigned_string_value(node: ast.AST) -> str | None:
    value: ast.AST | None
    if isinstance(node, ast.Assign):
        value = node.value
    elif isinstance(node, ast.AnnAssign):
        value = node.value
    else:
        return None
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value
    return None


def _check_session_error_code_literals(
    relative: str,
    tree: ast.AST,
    code_values: dict[str, str],
) -> Iterator[StaticViolation]:
    if not code_values:
        return
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        code = _session_error_code_literal(node)
        if code is None:
            continue
        member_name = code_values.get(code)
        if member_name is None:
            yield StaticViolation(
                Path(relative),
                node.lineno,
                f"Web session 错误码未登记到 WebSessionErrorCode：{code}。",
            )
            continue
        yield StaticViolation(
            Path(relative),
            node.lineno,
            f"Web session 错误码不能手写字符串，请使用 WebSessionErrorCode.{member_name}：{code}。",
        )


def _session_error_code_literal(node: ast.Call) -> str | None:
    call_name = _call_name(node.func)
    code_node: ast.AST | None = None
    if call_name in _SESSION_ERROR_CONSTRUCTOR_NAMES:
        code_node = _keyword_value(node, "code")
        if code_node is None and node.args:
            code_node = node.args[0]
    elif call_name in _SESSION_ERROR_CODE_KW_CALL_NAMES:
        code_node = _keyword_value(node, "code")
    if isinstance(code_node, ast.Constant) and isinstance(code_node.value, str):
        return code_node.value
    return None


def _keyword_value(node: ast.Call, name: str) -> ast.AST | None:
    for keyword in node.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _check_repository_maintainability(repo_root: Path, *, skip_paths: set[str] | None = None) -> list[StaticViolation]:
    metrics = collect_maintainability_metrics(repo_root, skip_paths=skip_paths or ())
    return list(
        _maintainability_violations_for_metrics(
            metrics,
            validate_budget_entries=_is_real_repository_root(repo_root),
        )
    )


def _maintainability_violations_for_metrics(
    metrics: list[MaintainabilityMetric],
    *,
    validate_budget_entries: bool,
) -> Iterator[StaticViolation]:
    for violation in check_maintainability_policy(metrics, validate_budget_entries=validate_budget_entries):
        yield StaticViolation(violation.path, violation.line, violation.message)


def _is_real_repository_root(repo_root: Path) -> bool:
    return (repo_root / "pyproject.toml").is_file() and (repo_root / "qa/gate/web_static_rules.py").is_file()


def _check_imports(relative: str, tree: ast.AST) -> Iterator[StaticViolation]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield from _check_imported_module(relative, node.lineno, alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                yield from _check_imported_module(relative, node.lineno, node.module)
                yield from _check_imported_symbols(relative, node)
            else:
                for alias in node.names:
                    yield from _check_imported_module(relative, node.lineno, alias.name)


def _check_imported_module(relative: str, line: int, module: str) -> Iterator[StaticViolation]:
    if _is_core_module(module) and (relative, module) not in _CORE_IMPORT_ALLOWLIST:
        yield StaticViolation(
            Path(relative),
            line,
            f"正式 Web 代码不能依赖 Core 模块：{module}。",
        )
    if _is_examples_module(module) and relative.startswith("nexus_web/"):
        yield StaticViolation(Path(relative), line, f"正式 Web 代码不能依赖 examples：{module}。")
    if _is_nexus_bridge_module(module) and relative not in _NEXUS_BRIDGE_IMPORT_ALLOWLIST:
        yield StaticViolation(Path(relative), line, f"正式 Web 代码不能依赖 Core bridge：{module}。")
    if relative.startswith("nexus_web/host/") and _is_legacy_widget_host_module(module):
        yield StaticViolation(Path(relative), line, f"正式 Web host 不能依赖 legacy widget_host：{module}。")
    if _is_outer_runtime_private_import(relative, module):
        yield StaticViolation(Path(relative), line, f"外层 Web 模块不能依赖 runtime 私有模块：{module}。")
    if _is_blender_runtime_module(module) and not _has_allowed_prefix(relative, _BLENDER_ALLOWED_PREFIXES):
        yield StaticViolation(Path(relative), line, f"Blender 运行时导入只能放在 Web backend 边界：{module}。")


def _check_imported_symbols(relative: str, node: ast.ImportFrom) -> Iterator[StaticViolation]:
    if node.module != "nexus_web":
        return
    for alias in node.names:
        if alias.name == "_nexus_bridge":
            yield from _check_imported_module(relative, node.lineno, "nexus_web._nexus_bridge")
        elif alias.name == "widget_host":
            # `from nexus_web import widget_host` names the banned package as a
            # symbol; route it through the module check so the host boundary in
            # _check_imported_module applies to this form too.
            yield from _check_imported_module(relative, node.lineno, "nexus_web.widget_host")


_ERROR_PATH_SCAN_PREFIX: Final[str] = "nexus_web/"
# The packaged root entry is formal code too; cover it like every other red line.
_ERROR_PATH_ROOT_FILE: Final[str] = "__init__.py"
# contracts.errors is the unified error path; it is the one place allowed to
# touch stdlib logging.
_LOGGING_ALLOWLIST: Final[frozenset[str]] = frozenset({"nexus_web/contracts/errors.py"})
_BROAD_EXCEPT_NAMES: Final[frozenset[str]] = frozenset({"Exception", "BaseException"})
_ERROR_PATH_PRINT_MESSAGE: Final[str] = "正式 Web 代码不能用 print，错误与诊断要走统一错误通道。"
_ERROR_PATH_LOGGING_MESSAGE: Final[str] = "正式 Web 代码不能直接用 logging，错误要走统一错误通道（contracts.errors）。"
_ERROR_PATH_WARN_MESSAGE: Final[str] = "正式 Web 代码不能用 warnings.warn，错误要走统一错误通道。"
_ERROR_PATH_TRACEBACK_MESSAGE: Final[str] = "正式 Web 代码不能用 traceback 打印异常，错误要走统一错误通道。"
_ERROR_PATH_BROAD_EXCEPT_MESSAGE: Final[str] = (
    "正式 Web 代码不能用宽 except（Exception/BaseException/裸 except），要捕获具体异常或走统一错误通道。"
)
# module name -> {forbidden attribute -> message}. Resolved through import aliases
# and from-imports so `import warnings as w; w.warn()` and `from traceback import
# print_exc` cannot evade the call-site check the way bare literals would.
_FORBIDDEN_MODULE_ATTRS: Final[dict[str, dict[str, str]]] = {
    "warnings": {"warn": _ERROR_PATH_WARN_MESSAGE},
    "traceback": {"print_exc": _ERROR_PATH_TRACEBACK_MESSAGE, "print_stack": _ERROR_PATH_TRACEBACK_MESSAGE},
    "builtins": {"print": _ERROR_PATH_PRINT_MESSAGE},
}


def _check_error_path_rules(relative: str, tree: ast.AST) -> Iterator[StaticViolation]:
    # Enforce the unified-error-path red line: formal Web code must not replace it
    # with print/logging/warnings.warn/traceback prints or broad exception catches.
    if not (relative == _ERROR_PATH_ROOT_FILE or relative.startswith(_ERROR_PATH_SCAN_PREFIX)):
        return
    module_aliases, direct_calls = _collect_error_path_aliases(tree)
    builtins_aliases = frozenset(alias for alias, module in module_aliases.items() if module == "builtins")
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            yield from _check_broad_except(relative, node, builtins_aliases)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            yield from _check_logging_import(relative, node)
        elif isinstance(node, ast.Call):
            yield from _check_error_path_call(relative, node, module_aliases, direct_calls)


def _collect_error_path_aliases(tree: ast.AST) -> tuple[dict[str, str], dict[str, str]]:
    # local module-alias name -> canonical module; local symbol name -> message.
    module_aliases: dict[str, str] = {}
    direct_calls: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _FORBIDDEN_MODULE_ATTRS:
                    module_aliases[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom):
            attrs = _FORBIDDEN_MODULE_ATTRS.get(node.module or "")
            if attrs is not None:
                for alias in node.names:
                    if alias.name in attrs:
                        direct_calls[alias.asname or alias.name] = attrs[alias.name]
    return module_aliases, direct_calls


def _check_broad_except(
    relative: str,
    node: ast.ExceptHandler,
    builtins_aliases: frozenset[str],
) -> Iterator[StaticViolation]:
    caught = node.type
    if caught is None:
        broad = True
    elif isinstance(caught, ast.Tuple):
        broad = any(_is_broad_except_type(item, builtins_aliases) for item in caught.elts)
    else:
        broad = _is_broad_except_type(caught, builtins_aliases)
    if broad:
        yield StaticViolation(Path(relative), node.lineno, _ERROR_PATH_BROAD_EXCEPT_MESSAGE)


def _is_broad_except_type(node: ast.expr, builtins_aliases: frozenset[str]) -> bool:
    # Bare ``Exception``/``BaseException`` or the ``builtins.Exception`` attribute
    # form, with the prefix resolved through import aliases exactly like the
    # ``builtins.print`` red line. A custom exception that merely shares the name
    # (``mymod.Exception``) is specific, not broad, so it is not flagged.
    if isinstance(node, ast.Name):
        return node.id in _BROAD_EXCEPT_NAMES
    if isinstance(node, ast.Attribute):
        return (
            isinstance(node.value, ast.Name) and node.value.id in builtins_aliases and node.attr in _BROAD_EXCEPT_NAMES
        )
    return False


def _check_logging_import(relative: str, node: ast.Import | ast.ImportFrom) -> Iterator[StaticViolation]:
    if relative in _LOGGING_ALLOWLIST:
        return
    if isinstance(node, ast.Import):
        modules = tuple(alias.name for alias in node.names)
    else:
        modules = (node.module,) if node.module is not None else ()
    if any(module == "logging" or module.startswith("logging.") for module in modules):
        yield StaticViolation(Path(relative), node.lineno, _ERROR_PATH_LOGGING_MESSAGE)


def _check_error_path_call(
    relative: str,
    node: ast.Call,
    module_aliases: dict[str, str],
    direct_calls: dict[str, str],
) -> Iterator[StaticViolation]:
    func = node.func
    if isinstance(func, ast.Name):
        if func.id == "print":
            yield StaticViolation(Path(relative), node.lineno, _ERROR_PATH_PRINT_MESSAGE)
        elif func.id in direct_calls:
            message = direct_calls[func.id]
            yield StaticViolation(Path(relative), node.lineno, message)
        return
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        module = module_aliases.get(func.value.id)
        if module is not None:
            attr_message = _FORBIDDEN_MODULE_ATTRS[module].get(func.attr)
            if attr_message is not None:
                yield StaticViolation(Path(relative), node.lineno, attr_message)


def _check_dynamic_imports(relative: str, tree: ast.AST) -> Iterator[StaticViolation]:
    importlib_module_names, import_module_names = _dynamic_import_aliases(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not _is_dynamic_import_call(node, importlib_module_names, import_module_names):
            continue
        # importlib.import_module / __import__ accept the module name by keyword
        # too, so a keyword call must not slip past the Core/bridge dynamic-import
        # red line.
        module = _first_string_arg(node, keyword_names=("name",))
        if module is None:
            continue
        if _is_core_module(module) and (relative, module) not in _CORE_IMPORT_ALLOWLIST:
            yield StaticViolation(Path(relative), node.lineno, f"新增 Core 动态导入：{module}。")
        if _is_nexus_bridge_module(module) and relative not in _NEXUS_BRIDGE_IMPORT_ALLOWLIST:
            yield StaticViolation(Path(relative), node.lineno, f"正式 Web 代码不能动态依赖 Core bridge：{module}。")
        if relative.startswith("nexus_web/host/") and _is_legacy_widget_host_module(module):
            yield StaticViolation(
                Path(relative), node.lineno, f"正式 Web host 不能动态依赖 legacy widget_host：{module}。"
            )
        if _is_outer_runtime_private_import(relative, module):
            yield StaticViolation(
                Path(relative), node.lineno, f"外层 Web 模块不能动态依赖 runtime 私有模块：{module}。"
            )
        if _is_blender_runtime_module(module) and not _has_allowed_prefix(relative, _BLENDER_ALLOWED_PREFIXES):
            yield StaticViolation(Path(relative), node.lineno, f"Blender 动态导入只能放在 Web backend 边界：{module}。")


def _check_nexus_bridge_calls(relative: str, tree: ast.AST) -> Iterator[StaticViolation]:
    bridge_call_names = _nexus_bridge_import_names(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Name) or node.func.id not in bridge_call_names:
            continue
        module = _first_string_arg(node)
        if module is None:
            continue
        if module.startswith("_core.") and (relative, module) not in _CORE_BRIDGE_CALL_ALLOWLIST:
            yield StaticViolation(Path(relative), node.lineno, f"不能通过 _nexus_bridge 导入 Core 基础类型：{module}。")
        if module == "_runtime.client_context":
            yield StaticViolation(Path(relative), node.lineno, "Web action bridge 不能借 Core client_context。")
        if relative.startswith("nexus_web/provider/") and module in _CORE_PROVIDER_HOOK_MODULES:
            yield StaticViolation(
                Path(relative), node.lineno, "Web provider 不能发布到 Core provider/runtime/widget hook。"
            )
        if relative in _RUNTIME_SHARED_STORE_FILES and module == "_runtime_ports":
            yield StaticViolation(
                Path(relative), node.lineno, "Web runtime/helper/policy 共享状态不能借 Core runtime ports。"
            )
        if relative == "nexus_web/runtime/helper/host_policy.py" and module == "_external_surface_policy":
            yield StaticViolation(
                Path(relative), node.lineno, "Web runtime policy 不能借 Core external surface policy。"
            )


def _nexus_bridge_import_names(tree: ast.AST) -> set[str]:
    names = {"import_nexus_module"}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.module not in {"_nexus_bridge", "nexus_web._nexus_bridge"}:
            continue
        for alias in node.names:
            if alias.name == "import_nexus_module":
                names.add(alias.asname or alias.name)
    return names


def _dynamic_import_aliases(tree: ast.AST) -> tuple[set[str], set[str]]:
    importlib_module_names = {"importlib"}
    import_module_names = {"__import__", "import_module"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "importlib":
                    importlib_module_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module == "importlib":
            for alias in node.names:
                if alias.name == "import_module":
                    import_module_names.add(alias.asname or alias.name)
    return importlib_module_names, import_module_names


def _check_old_entry_attributes(relative: str, tree: ast.AST) -> Iterator[StaticViolation]:
    top_level_node_ids: frozenset[int]
    if isinstance(tree, ast.Module):
        top_level_node_ids = frozenset(id(node) for node in tree.body)
    else:
        top_level_node_ids = frozenset()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            name = _attribute_name(node)
            if name == "plugin.web" and not relative.startswith("examples/"):
                yield StaticViolation(
                    Path(relative),
                    node.lineno,
                    f"正式代码不能新增旧 Core 入口 plugin.web。{_WINDOW_BOUNDARY_GUIDANCE}",
                )
            if name == "web.shell" and not relative.startswith("examples/"):
                yield StaticViolation(
                    Path(relative),
                    node.lineno,
                    f"正式代码不能新增旧 shell(header/footer) 入口。{_WINDOW_BOUNDARY_GUIDANCE}",
                )
        if relative == "nexus_web/availability.py":
            yield from _check_availability_runtime_operation_entry(
                node,
                relative,
                top_level=id(node) in top_level_node_ids,
            )


def _check_availability_runtime_operation_entry(
    node: ast.AST,
    relative: str,
    *,
    top_level: bool,
) -> Iterator[StaticViolation]:
    if top_level and isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        if node.name == "draw_external_surfaces":
            yield StaticViolation(
                Path(relative), node.lineno, "availability 正式门面不能暴露旧 external surface 绘制入口。"
            )
        if node.name in _AVAILABILITY_RUNTIME_OPERATION_NAMES:
            yield StaticViolation(
                Path(relative),
                node.lineno,
                f"availability 正式门面不能定义 runtime 操作入口：{node.name}。",
            )
    if isinstance(node, ast.Import):
        for alias in node.names:
            if _is_availability_runtime_operation_module(alias.name):
                yield StaticViolation(
                    Path(relative),
                    node.lineno,
                    f"availability 正式门面不能导入 runtime 操作模块：{alias.name}。",
                )
    if isinstance(node, ast.ImportFrom):
        module = _availability_import_from_module(node)
        imported_modules = _availability_runtime_operation_imported_modules(module, node.names)
        for imported_module in imported_modules:
            yield StaticViolation(
                Path(relative),
                node.lineno,
                f"availability 正式门面不能导入 runtime 操作模块：{imported_module}。",
            )
        for alias in node.names:
            imported_name = alias.name
            exposed_name = alias.asname or alias.name
            if (
                imported_name in _AVAILABILITY_RUNTIME_OPERATION_NAMES
                or exposed_name in _AVAILABILITY_RUNTIME_OPERATION_NAMES
            ):
                # Report the name that actually triggered the violation: a renamed import
                # (asname) can re-expose a runtime operation under a different bound name.
                violating_name = (
                    imported_name if imported_name in _AVAILABILITY_RUNTIME_OPERATION_NAMES else exposed_name
                )
                yield StaticViolation(
                    Path(relative),
                    node.lineno,
                    f"availability 正式门面不能导入 runtime 操作入口：{violating_name}。",
                )
    if isinstance(node, ast.Assign):
        for target in node.targets:
            yield from _check_availability_assignment_target(relative, node.lineno, target)
        yield from _check_availability_all_exports(relative, node.lineno, node.targets, node.value)
    if isinstance(node, ast.AnnAssign):
        yield from _check_availability_assignment_target(relative, node.lineno, node.target)
        yield from _check_availability_all_exports(relative, node.lineno, (node.target,), node.value)
    if isinstance(node, ast.AugAssign):
        yield from _check_availability_assignment_target(relative, node.lineno, node.target)
        yield from _check_availability_all_exports(relative, node.lineno, (node.target,), node.value)


def _check_availability_assignment_target(relative: str, line: int, target: ast.AST) -> Iterator[StaticViolation]:
    for name in _target_names(target):
        if name in _AVAILABILITY_RUNTIME_OPERATION_NAMES:
            yield StaticViolation(
                Path(relative),
                line,
                f"availability 正式门面不能绑定 runtime 操作入口：{name}。",
            )


def _availability_import_from_module(node: ast.ImportFrom) -> str:
    # ast.ImportFrom.module never carries leading dots; relative-import depth lives
    # in node.level, so the module string is identical regardless of level.
    return "" if node.module is None else node.module


def _availability_runtime_operation_imported_modules(
    module: str,
    aliases: Iterable[ast.alias],
) -> tuple[str, ...]:
    alias_tuple = tuple(aliases)
    modules: list[str] = []
    if (
        module not in {"runtime", "nexus_web.runtime"}
        and _is_availability_runtime_operation_module(module)
        and not _all_imported_names_are_runtime_operations(alias_tuple)
    ):
        modules.append(module)
    if module in {"", "nexus_web"}:
        modules.extend(
            alias.name
            for alias in alias_tuple
            if alias.name == "runtime" or alias.name in _AVAILABILITY_RUNTIME_OPERATION_MODULES
        )
    if module in {"runtime", "nexus_web.runtime"}:
        modules.extend(
            f"{module}.{alias.name}"
            for alias in alias_tuple
            if alias.name in _AVAILABILITY_RUNTIME_OPERATION_SUBMODULES
        )
    return tuple(_dedupe_strings(modules))


def _all_imported_names_are_runtime_operations(aliases: Iterable[ast.alias]) -> bool:
    names = tuple(alias.name for alias in aliases)
    return bool(names) and all(name in _AVAILABILITY_RUNTIME_OPERATION_NAMES for name in names)


def _is_availability_runtime_operation_module(module: str) -> bool:
    if module in _AVAILABILITY_RUNTIME_OPERATION_MODULES:
        return True
    return any(module.startswith(f"{prefix}.") for prefix in _AVAILABILITY_RUNTIME_OPERATION_MODULE_PREFIXES)


def _check_availability_all_exports(
    relative: str,
    line: int,
    targets: Iterable[ast.AST],
    value: ast.AST | None,
) -> Iterator[StaticViolation]:
    if value is None or not any(name == "__all__" for target in targets for name in _target_names(target)):
        return
    for name in _string_literals(value):
        if name in _AVAILABILITY_RUNTIME_OPERATION_NAMES:
            yield StaticViolation(
                Path(relative),
                line,
                f"availability 正式门面不能导出 runtime 操作入口：{name}。",
            )


def _target_names(target: ast.AST) -> tuple[str, ...]:
    if isinstance(target, ast.Name):
        return (target.id,)
    if isinstance(target, (ast.Tuple, ast.List)):
        return tuple(name for element in target.elts for name in _target_names(element))
    return ()


def _string_literals(node: ast.AST) -> tuple[str, ...]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return (node.value,)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return tuple(value for element in node.elts for value in _string_literals(element))
    return ()


def _dedupe_strings(values: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return tuple(result)


def _line_has_identifier_token(line: str, token: str) -> bool:
    # Word-boundary match, used only for entry-point names that can be a prefix
    # of a longer legitimate identifier (plugin.website, WebSurfaceOptionsBuilder).
    # The other token rules below keep plain-substring matching because their
    # shapes (compound keys, scheme terminators like "://") carry no
    # prefix-collision risk.
    return re.search(rf"\b{re.escape(token)}\b", line) is not None


def _check_text_rules(relative: str, text: str) -> Iterator[StaticViolation]:
    # Defensive self-exclusion: the scanner never lists its own file today (qa/ is
    # outside every scan root), but this keeps it from flagging the legacy-token
    # literals it stores about itself if qa/ ever enters scan scope.
    if relative == _SELF_FILE:
        return
    if relative in _FORMAL_EXTERNAL_DRAW_FORBIDDEN_FILES and "draw_external_surfaces" in text:
        yield StaticViolation(
            Path(relative),
            _first_text_line_number(text, "draw_external_surfaces"),
            "正式 runtime 门面不能暴露旧 external surface 绘制入口。",
        )
    for line_number, line in enumerate(text.splitlines(), start=1):
        for key in _OLD_SHARED_KEYS:
            if key in line:
                yield StaticViolation(Path(relative), line_number, f"不能使用旧共享 key：{key}。")
        for token in _OBSOLETE_IME_NATIVE_SHIM_TOKENS:
            if token in line:
                yield StaticViolation(
                    Path(relative),
                    line_number,
                    f"正式 IME 平台层不能保留已删除旧包兼容清理：{token}。",
                )
        for scheme in _OLD_LOCAL_RESOURCE_SCHEMES:
            if scheme in line:
                yield StaticViolation(Path(relative), line_number, f"不能使用旧本地资源 scheme：{scheme}。")
        if "driver_namespace" in line and not _has_allowed_prefix(relative, _DRIVER_NAMESPACE_ALLOWED_PREFIXES):
            yield StaticViolation(Path(relative), line_number, "driver_namespace 只能放在 backend/sharing 边界。")
        if not _has_allowed_prefix(relative, _OLD_FORMAL_ENTRY_ALLOWED_PREFIXES):
            for name in _OLD_FORMAL_ENTRY_NAMES:
                if _line_has_identifier_token(line, name):
                    yield StaticViolation(
                        Path(relative),
                        line_number,
                        f"不能新增旧 Core Web 入口：{name}。{_WINDOW_BOUNDARY_GUIDANCE}",
                    )
            if not relative.endswith(".py"):
                for name in _OLD_FORMAL_TEXT_ENTRY_NAMES:
                    if _line_has_identifier_token(line, name):
                        yield StaticViolation(
                            Path(relative),
                            line_number,
                            f"不能把旧 Core Web 入口写成当前事实：{name}。{_WINDOW_BOUNDARY_GUIDANCE}",
                        )


def _check_tracked_cef_paths(repo_root: Path) -> list[StaticViolation]:
    command = ("git", "ls-files", "CEF")
    result = subprocess.run(command, cwd=repo_root, capture_output=True, text=True, check=False)
    tracked = tuple(line for line in result.stdout.splitlines() if line)
    if result.returncode != 0:
        return [StaticViolation(Path("CEF"), 1, "无法检查 CEF 是否入库。")]
    return [StaticViolation(Path(path), 1, "CEF 运行材料不能进入 Git。") for path in tracked]


def _check_mesh_importer_rules(repo_root: Path) -> list[StaticViolation]:
    importers = [repo_root / relative for relative in _MESH_IMPORTER_RULE_FILES]
    violations: list[StaticViolation] = []
    for importer in importers:
        if not importer.is_file():
            continue
        relative = importer.relative_to(repo_root)
        text = importer.read_text(encoding="utf-8")
        violations.extend(
            StaticViolation(
                relative,
                line_number,
                "网格导入器必须使用 Blender 导出的法线，不能在网页侧重新算法线。",
            )
            for line_number, line in enumerate(text.splitlines(), start=1)
            if _MESH_REBUILD_NORMALS_TOKEN in line
        )
    return violations


_FORBIDDEN_TRACKED_PATHS: Final[tuple[tuple[str, str], ...]] = (
    ("AGENTS.md", "AGENTS.md 是本地协作规则，绝不允许进入 Git。"),
    ("samples", "根目录不保留 samples；展示、教学和维护内容统一归 examples。"),
    ("qa/tests/examples", "qa/tests 不保留 examples 测试；examples 只做手工开发验证。"),
    (
        "docs/" + "本体参考",
        "不要恢复历史 Core Web 文档目录；正式文档以 docs/README.md 列出的当前 Nexus UI Web 文档为准。",
    ),
    ("nexus_web/panel", "框架本体不自带正式 N 面板；开发面板归 examples。"),
    ("nexus_web/bundles", "nexus_web/bundles 只允许跟踪原生桥接清单、桥接库和构建证明。"),
)
_ALLOWED_TRACKED_BUNDLE_PATHS: Final[frozenset[str]] = frozenset(
    {
        "nexus_web/bundles/macos/arm64/bridge.json",
        "nexus_web/bundles/macos/arm64/bridge.build-proof.json",
        "nexus_web/bundles/macos/arm64/libnexus_web_bridge_macos_arm64.dylib",
        "nexus_web/bundles/windows/x64/bridge.json",
        "nexus_web/bundles/windows/x64/bridge.build-proof.json",
        "nexus_web/bundles/windows/x64/nexus_web_bridge_windows_x64.dll",
    }
)
_ALLOWED_TRACKED_RESOLVER_TOOL_PATHS: Final[frozenset[str]] = frozenset(
    {
        "nexus_web/native/symbols/blender_pdb_resolver/blender_symbol_extractor.exe",
    }
)
_ALLOWED_TRACKED_RUNTIME_ARTIFACT_PATHS: Final[frozenset[str]] = (
    _ALLOWED_TRACKED_BUNDLE_PATHS | _ALLOWED_TRACKED_RESOLVER_TOOL_PATHS
)
_FORBIDDEN_TRACKED_RUNTIME_SUFFIXES: Final[tuple[str, ...]] = (
    ".7z",
    ".dll",
    ".dylib",
    ".exe",
    ".exp",
    ".ilk",
    ".lib",
    ".pdb",
    ".so",
    ".tar",
    ".tar.bz2",
    ".tar.gz",
    ".tgz",
    ".zip",
)
_FORBIDDEN_TRACKED_RUNTIME_PATH_MARKERS: Final[tuple[str, ...]] = (
    ".app/",
    ".dSYM/",
    ".framework/",
    "/Debug/",
    "/Release/",
    "/build/",
    "/cache/",
    "/crash_dumps/",
    "/downloads/",
    "/logs/",
    "/out/",
    "/profile/",
)


def _check_forbidden_tracked_paths(repo_root: Path) -> list[StaticViolation]:
    command = ("git", "ls-files", *tuple(path for path, _message in _FORBIDDEN_TRACKED_PATHS))
    result = subprocess.run(command, cwd=repo_root, capture_output=True, text=True, check=False)
    tracked = tuple(line for line in result.stdout.splitlines() if line and (repo_root / line).exists())
    if result.returncode != 0:
        return [StaticViolation(Path("samples"), 1, "无法检查禁止入库路径。")]
    violations: list[StaticViolation] = []
    for tracked_path in tracked:
        if tracked_path in _ALLOWED_TRACKED_BUNDLE_PATHS:
            continue
        message = next(
            (
                forbidden_message
                for forbidden_path, forbidden_message in _FORBIDDEN_TRACKED_PATHS
                if tracked_path == forbidden_path or tracked_path.startswith(f"{forbidden_path}/")
            ),
            "禁止路径不能进入 Git。",
        )
        violations.append(StaticViolation(Path(tracked_path), 1, message))
    return violations


def _check_forbidden_tracked_runtime_artifacts(repo_root: Path) -> list[StaticViolation]:
    command = ("git", "ls-files")
    result = subprocess.run(command, cwd=repo_root, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        return [StaticViolation(Path("."), 1, "无法检查运行材料是否入库。")]
    violations: list[StaticViolation] = []
    for tracked_path in result.stdout.splitlines():
        if not tracked_path or tracked_path in _ALLOWED_TRACKED_RUNTIME_ARTIFACT_PATHS:
            continue
        if not (repo_root / tracked_path).exists():
            continue
        if _is_forbidden_tracked_runtime_artifact(tracked_path):
            violations.append(StaticViolation(Path(tracked_path), 1, "运行材料、压缩包或构建副产物不能进入 Git。"))
    return violations


def _is_forbidden_tracked_runtime_artifact(path: str) -> bool:
    # This runs only over git-tracked files, where a .py is always source, never
    # a build artifact. Exempt it so a legitimate source directory that happens
    # to be named cache/, logs/, build/, etc. doesn't trip the substring
    # path-marker check below.
    if path.endswith(".py"):
        return False
    normalized = f"/{path}"
    if any(marker in normalized for marker in _FORBIDDEN_TRACKED_RUNTIME_PATH_MARKERS):
        return True
    return path.endswith(_FORBIDDEN_TRACKED_RUNTIME_SUFFIXES)


def _check_runtime_identity_tokens(repo_root: Path) -> list[StaticViolation]:
    violations: list[StaticViolation] = []
    for path in _iter_text_files(repo_root):
        relative = path.relative_to(repo_root).as_posix()
        # Defensive self-exclusion: see _check_text_rules; unreachable today.
        if relative == _SELF_FILE:
            continue
        violations.extend(
            StaticViolation(
                Path(relative),
                1,
                f"旧 Web 运行身份不能进入正式路径：{token}。",
            )
            for token in _OLD_RUNTIME_IDENTITY_TOKENS
            if token in relative
        )
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for line_number, line in enumerate(text.splitlines(), start=1):
            violations.extend(
                StaticViolation(
                    Path(relative),
                    line_number,
                    f"旧 Web 运行身份不能拆分写入正式路径：{label}。",
                )
                for left, right, label in _OLD_RUNTIME_IDENTITY_LINE_PAIRS
                if left in line and right in line
            )
            violations.extend(
                StaticViolation(
                    Path(relative),
                    line_number,
                    f"旧 Web 运行身份不能进入正式路径：{token}。",
                )
                for token in _OLD_RUNTIME_IDENTITY_TOKENS
                if token in line
            )
    return violations


def _is_core_module(module: str) -> bool:
    return module == "nexus" or module.startswith("nexus.")


def _is_examples_module(module: str) -> bool:
    return module == "examples" or module.startswith("examples.")


def _is_nexus_bridge_module(module: str) -> bool:
    normalized = module.lstrip(".")
    return normalized == "_nexus_bridge" or normalized == "nexus_web._nexus_bridge"


def _is_legacy_widget_host_module(module: str) -> bool:
    normalized = module.lstrip(".")
    return normalized in {"widget_host", "nexus_web.widget_host"} or normalized.startswith(
        ("widget_host.", "nexus_web.widget_host.")
    )


def _is_outer_runtime_private_import(relative: str, module: str) -> bool:
    if not relative.startswith(_RUNTIME_PRIVATE_REVERSE_IMPORT_PREFIXES):
        return False
    normalized = module.lstrip(".")
    return normalized.startswith(("runtime._", "nexus_web.runtime._"))


def _is_blender_runtime_module(module: str) -> bool:
    return module in _BLENDER_MODULES or any(module.startswith(f"{item}.") for item in _BLENDER_MODULES)


def _has_allowed_prefix(relative: str, prefixes: Iterable[str]) -> bool:
    return any(relative.startswith(prefix) for prefix in prefixes)


def _is_dynamic_import_call(
    node: ast.Call,
    importlib_module_names: set[str],
    import_module_names: set[str],
) -> bool:
    if isinstance(node.func, ast.Name):
        return node.func.id in import_module_names
    return (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "import_module"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id in importlib_module_names
    )


def _first_string_arg(node: ast.Call, *, keyword_names: tuple[str, ...] = ()) -> str | None:
    if node.args:
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
    for keyword in node.keywords:
        if (
            keyword.arg in keyword_names
            and isinstance(keyword.value, ast.Constant)
            and isinstance(keyword.value.value, str)
        ):
            return keyword.value.value
    return None


def _first_text_line_number(text: str, pattern: str) -> int:
    for line_number, line in enumerate(text.splitlines(), start=1):
        if pattern in line:
            return line_number
    return 1


def _attribute_name(node: ast.Attribute) -> str | None:
    if isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    return None
