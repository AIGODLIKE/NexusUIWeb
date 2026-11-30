"""Maintainability metric collection for the Web static gate."""

from __future__ import annotations

import ast
import importlib
import re
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, Protocol, cast

from typing_extensions import override

from nexus_web.build_scripts.generators.embedded_sources import GENERATED_PRELOAD_RESOURCES

SourceLanguage = Literal["python", "c_family", "js_ts", "zig", "script"]
MetricName = Literal[
    "file_lines",
    "function_lines",
    "cyclomatic_complexity",
    "branch_count",
    "max_nesting_depth",
    "statement_count",
    "parameter_count",
    "function_coverage",
]


@dataclass(frozen=True)
class MaintainabilityMetric:
    """One measured value used by the maintainability ratchet."""

    path: str
    line: int
    language: SourceLanguage
    metric: MetricName
    value: int
    symbol: str | None = None


class _LizardFunctionInfo(Protocol):
    name: str
    start_line: int
    nloc: int
    length: int
    cyclomatic_complexity: int
    max_nesting_depth: int
    parameter_count: int


class _LizardFileInformation(Protocol):
    function_list: Sequence[_LizardFunctionInfo]


class _LizardAnalyzeFile(Protocol):
    def __call__(self, filename: str) -> _LizardFileInformation: ...

    def analyze_source_code(self, filename: str, code: str) -> _LizardFileInformation: ...


class _LizardModule(Protocol):
    analyze_file: _LizardAnalyzeFile


_SCAN_ROOTS: Final[tuple[str, ...]] = ("__init__.py", "nexus_web")
_IGNORED_DIR_NAMES: Final[frozenset[str]] = frozenset(
    {".git", ".venv", ".cache", ".zig-cache", "__pycache__", "CEF", "assets", "examples", "qa", "vendor"}
)
_C_FAMILY_SUFFIXES: Final[frozenset[str]] = frozenset({".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".m", ".mm"})
_JS_TS_SUFFIXES: Final[frozenset[str]] = frozenset({".js", ".jsx", ".ts", ".tsx"})
_ZIG_SUFFIXES: Final[frozenset[str]] = frozenset({".zig"})
_SCRIPT_SUFFIXES: Final[frozenset[str]] = frozenset({".bat", ".cmake", ".command", ".ps1"})
_SCRIPT_NAMES: Final[frozenset[str]] = frozenset({"CMakeLists.txt"})
_JAVASCRIPT_TEMPLATE_SUFFIX: Final[str] = ".js.in"
_PYTHON_TEMPLATE_SUFFIX: Final[str] = ".py.in"
_SUPPORTED_SUFFIXES: Final[frozenset[str]] = (
    _C_FAMILY_SUFFIXES | _JS_TS_SUFFIXES | _ZIG_SUFFIXES | _SCRIPT_SUFFIXES | {".py"}
)
_C_FAMILY_COVERAGE_LINE_MINIMUM: Final[int] = 700
_CONTROL_NODES: Final[tuple[type[ast.AST], ...]] = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncWith,
    ast.Match,
)
_BRANCH_NODES: Final[tuple[type[ast.AST], ...]] = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.Match,
)


def collect_maintainability_metrics(
    repo_root: Path,
    *,
    skip_paths: Collection[str] = (),
) -> list[MaintainabilityMetric]:
    """Collect file and function metrics for long-term product sources."""

    metrics: list[MaintainabilityMetric] = []
    lizard_module: _LizardModule | None = None
    for path in iter_maintainability_source_files(repo_root):
        relative = path.relative_to(repo_root).as_posix()
        if relative in skip_paths:
            continue
        text = path.read_text(encoding="utf-8")
        language = _language_for_path(path)
        line_count = len(text.splitlines())
        if language == "python":
            tree = ast.parse(text, filename=relative)
            metrics.extend(python_source_metrics(relative, text, tree))
            continue
        metrics.append(
            MaintainabilityMetric(
                path=relative,
                line=1,
                language=language,
                metric="file_lines",
                value=line_count,
            )
        )
        if language in {"c_family", "js_ts"}:
            if lizard_module is None:
                lizard_module = _load_lizard()
            metrics.extend(_lizard_source_metrics(path, relative, text, language, line_count, lizard_module))
        if language == "zig":
            metrics.extend(_zig_source_metrics(relative, text))
    return metrics


def iter_maintainability_source_files(repo_root: Path) -> Iterator[Path]:
    """Yield product source files covered by the maintainability ratchet."""

    generated_paths = {"nexus_web/" + path for path in GENERATED_PRELOAD_RESOURCES}
    for root_name in _SCAN_ROOTS:
        root = repo_root / root_name
        if not root.exists():
            continue
        if root.is_file():
            if _is_supported_source(root) and not _is_ignored(root.relative_to(repo_root)):
                yield root
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if path.relative_to(repo_root).as_posix() in generated_paths:
                continue
            if _is_ignored(path.relative_to(repo_root)) or not _is_supported_source(path):
                continue
            yield path


def python_source_metrics(relative: str, text: str, tree: ast.AST) -> list[MaintainabilityMetric]:
    """Return Python-only maintainability metrics for one already parsed file."""

    visitor = _PythonFunctionMetricVisitor(relative)
    visitor.visit(tree)
    return [
        MaintainabilityMetric(
            path=relative,
            line=1,
            language="python",
            metric="file_lines",
            value=len(text.splitlines()),
        ),
        *visitor.metrics,
    ]


def _load_lizard() -> _LizardModule:
    return cast(_LizardModule, importlib.import_module("lizard"))


_ZIG_FN_PATTERN: Final = re.compile(
    r"(?m)^[ \t]*(?:(?:pub|export|extern|inline|noinline)\s+)*fn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\("
)
# Decision-point keywords aligned with lizard's cyclomatic model: Zig error
# handling (catch/orelse) is propagation sugar, not a decision branch, and
# container literals (.{...}) are not control flow either.
_ZIG_BRANCH_PATTERN: Final = re.compile(r"\b(if|for|while|switch|and|or)\b")


@dataclass(frozen=True)
class _ZigFunctionSpan:
    name: str
    start: int
    body_start: int
    end: int
    parameter_count: int


def _sanitize_zig_source(text: str) -> str:
    """Blank comments and literals while preserving offsets and newlines."""

    chars = list(text)
    index = 0
    block_depth = 0
    quote: str | None = None
    escaped = False
    line_has_code = False
    while index < len(chars):
        char = chars[index]
        following = chars[index + 1] if index + 1 < len(chars) else ""
        if char == "\n":
            quote = None
            escaped = False
            line_has_code = False
            index += 1
            continue
        if block_depth:
            if char == "/" and following == "*":
                chars[index] = chars[index + 1] = " "
                block_depth += 1
                index += 2
                continue
            if char == "*" and following == "/":
                chars[index] = chars[index + 1] = " "
                block_depth -= 1
                index += 2
                continue
            chars[index] = " "
            index += 1
            continue
        if quote is not None:
            chars[index] = " "
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char == "/" and following == "/":
            while index < len(chars) and chars[index] != "\n":
                chars[index] = " "
                index += 1
            continue
        if char == "/" and following == "*":
            chars[index] = chars[index + 1] = " "
            block_depth = 1
            index += 2
            continue
        if char in {'"', "'"}:
            quote = char
            chars[index] = " "
            line_has_code = True
            index += 1
            continue
        if not line_has_code and char in " \t\r":
            index += 1
            continue
        # Zig multiline string lines start with two backslashes after indent.
        if not line_has_code and char == "\\" and following == "\\":
            while index < len(chars) and chars[index] != "\n":
                chars[index] = " "
                index += 1
            continue
        line_has_code = True
        index += 1
    return "".join(chars)


def _matching_delimiter(text: str, start: int, opening: str, closing: str) -> int | None:
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        if char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return index
    return None


def _zig_parameter_count(signature: str) -> int:
    signature = signature.strip()
    if not signature:
        return 0
    paren_depth = bracket_depth = brace_depth = 0
    count = 0
    segment_start = 0
    for index, char in enumerate(signature):
        if char == "(":
            paren_depth += 1
        elif char == ")":
            paren_depth -= 1
        elif char == "[":
            bracket_depth += 1
        elif char == "]":
            bracket_depth -= 1
        elif char == "{":
            brace_depth += 1
        elif char == "}":
            brace_depth -= 1
        elif char == "," and paren_depth == bracket_depth == brace_depth == 0:
            if signature[segment_start:index].strip():
                count += 1
            segment_start = index + 1
    return count + int(bool(signature[segment_start:].strip()))


def _zig_function_spans(sanitized: str) -> list[_ZigFunctionSpan]:
    spans: list[_ZigFunctionSpan] = []
    for match in _ZIG_FN_PATTERN.finditer(sanitized):
        open_paren = match.end() - 1
        close_paren = _matching_delimiter(sanitized, open_paren, "(", ")")
        if close_paren is None:
            continue
        cursor = close_paren + 1
        body_start: int | None = None
        while cursor < len(sanitized):
            if sanitized[cursor] == ";":
                break
            if sanitized[cursor] == "{":
                return_prefix = sanitized[close_paren + 1 : cursor].rstrip()
                if re.search(r"\b(?:struct|union|enum|opaque)$", return_prefix):
                    return_type_end = _matching_delimiter(sanitized, cursor, "{", "}")
                    if return_type_end is None:
                        break
                    cursor = return_type_end + 1
                    continue
                body_start = cursor
                break
            cursor += 1
        if body_start is None:
            continue
        end = _matching_delimiter(sanitized, body_start, "{", "}")
        if end is None:
            continue
        spans.append(
            _ZigFunctionSpan(
                name=match.group(1),
                start=match.start(),
                body_start=body_start,
                end=end,
                parameter_count=_zig_parameter_count(sanitized[open_paren + 1 : close_paren]),
            )
        )
    return spans


def _zig_source_metrics(relative: str, text: str) -> list[MaintainabilityMetric]:
    """Return bounded Zig metrics without counting comments or literals."""

    metrics: list[MaintainabilityMetric] = []
    sanitized = _sanitize_zig_source(text)
    spans = _zig_function_spans(sanitized)
    for span in spans:
        body = list(sanitized[span.body_start : span.end + 1])
        for child in spans:
            if span.start < child.start and child.end <= span.end:
                child_start = child.start - span.body_start
                child_end = child.end - span.body_start + 1
                body[child_start:child_end] = " " * (child_end - child_start)
        complexity = 1 + len(_ZIG_BRANCH_PATTERN.findall("".join(body)))
        start_line = sanitized.count("\n", 0, span.start) + 1
        end_line = sanitized.count("\n", 0, span.end) + 1
        metrics.extend(
            (
                MaintainabilityMetric(
                    relative, start_line, "zig", "function_lines", end_line - start_line + 1, span.name
                ),
                MaintainabilityMetric(relative, start_line, "zig", "cyclomatic_complexity", complexity, span.name),
                MaintainabilityMetric(relative, start_line, "zig", "parameter_count", span.parameter_count, span.name),
            )
        )
    return metrics


def _is_supported_source(path: Path) -> bool:
    return (
        path.name in _SCRIPT_NAMES
        or path.name.endswith((_JAVASCRIPT_TEMPLATE_SUFFIX, _PYTHON_TEMPLATE_SUFFIX))
        or path.suffix in _SUPPORTED_SUFFIXES
    )


def _is_ignored(path: Path) -> bool:
    return any(part in _IGNORED_DIR_NAMES for part in path.parts)


def _language_for_path(path: Path) -> SourceLanguage:
    if path.suffix == ".py" or path.name.endswith(_PYTHON_TEMPLATE_SUFFIX):
        return "python"
    if path.suffix in _C_FAMILY_SUFFIXES:
        return "c_family"
    if path.suffix in _JS_TS_SUFFIXES or path.name.endswith(_JAVASCRIPT_TEMPLATE_SUFFIX):
        return "js_ts"
    if path.suffix in _ZIG_SUFFIXES:
        return "zig"
    return "script"


def _lizard_source_metrics(
    path: Path,
    relative: str,
    text: str,
    language: SourceLanguage,
    line_count: int,
    lizard_module: _LizardModule,
) -> list[MaintainabilityMetric]:
    if path.name.endswith(_JAVASCRIPT_TEMPLATE_SUFFIX):
        info = lizard_module.analyze_file.analyze_source_code(relative.removesuffix(".in"), text)
    else:
        info = lizard_module.analyze_file(str(path))
    functions = tuple(info.function_list)
    metrics: list[MaintainabilityMetric] = []
    if language == "c_family" and line_count > _C_FAMILY_COVERAGE_LINE_MINIMUM:
        metrics.append(
            MaintainabilityMetric(
                path=relative,
                line=1,
                language=language,
                metric="function_coverage",
                value=len(functions),
            )
        )
    for function in functions:
        symbol = function.name
        line = max(function.start_line, 1)
        function_lines = function.nloc if function.nloc > 0 else function.length
        metrics.extend(
            (
                MaintainabilityMetric(relative, line, language, "function_lines", function_lines, symbol),
                MaintainabilityMetric(
                    relative,
                    line,
                    language,
                    "cyclomatic_complexity",
                    function.cyclomatic_complexity,
                    symbol,
                ),
                MaintainabilityMetric(
                    relative,
                    line,
                    language,
                    "max_nesting_depth",
                    function.max_nesting_depth,
                    symbol,
                ),
                MaintainabilityMetric(relative, line, language, "parameter_count", function.parameter_count, symbol),
            )
        )
    return metrics


@dataclass(frozen=True)
class _PythonFunctionStats:
    branch_count: int
    max_nesting_depth: int
    statement_count: int


class _PythonFunctionMetricVisitor(ast.NodeVisitor):
    def __init__(self, relative: str) -> None:
        self._relative = relative
        self._stack: list[str] = []
        self.metrics: list[MaintainabilityMetric] = []

    @override
    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._stack.append(node.name)
        self.generic_visit(node)
        self._stack.pop()

    @override
    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    @override
    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._stack.append(node.name)
        symbol = ".".join(self._stack)
        stats = _python_function_stats(node)
        line_count = (node.end_lineno or node.lineno) - node.lineno + 1
        parameter_count = _python_parameter_count(node.args)
        self.metrics.extend(
            (
                MaintainabilityMetric(self._relative, node.lineno, "python", "function_lines", line_count, symbol),
                MaintainabilityMetric(
                    self._relative,
                    node.lineno,
                    "python",
                    "cyclomatic_complexity",
                    _cyclomatic_complexity(node),
                    symbol,
                ),
                MaintainabilityMetric(
                    self._relative, node.lineno, "python", "branch_count", stats.branch_count, symbol
                ),
                MaintainabilityMetric(
                    self._relative,
                    node.lineno,
                    "python",
                    "max_nesting_depth",
                    stats.max_nesting_depth,
                    symbol,
                ),
                MaintainabilityMetric(
                    self._relative,
                    node.lineno,
                    "python",
                    "statement_count",
                    stats.statement_count,
                    symbol,
                ),
                MaintainabilityMetric(
                    self._relative,
                    node.lineno,
                    "python",
                    "parameter_count",
                    parameter_count,
                    symbol,
                ),
            )
        )
        self.generic_visit(node)
        self._stack.pop()


def _python_function_stats(node: ast.FunctionDef | ast.AsyncFunctionDef) -> _PythonFunctionStats:
    visitor = _PythonFunctionStatsVisitor()
    for child in node.body:
        visitor.visit_with_depth(child, 0)
    return _PythonFunctionStats(
        branch_count=visitor.branch_count,
        max_nesting_depth=visitor.max_nesting_depth,
        statement_count=visitor.statement_count,
    )


class _PythonFunctionStatsVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.branch_count = 0
        self.max_nesting_depth = 0
        self.statement_count = 0

    def visit_with_depth(self, node: ast.AST, depth: int) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            self.statement_count += 1
            return
        if isinstance(node, ast.stmt):
            self.statement_count += 1
        if isinstance(node, _BRANCH_NODES):
            self.branch_count += 1
        child_depth = depth
        if isinstance(node, _CONTROL_NODES):
            child_depth = depth + 1
            self.max_nesting_depth = max(self.max_nesting_depth, child_depth)
        for child in ast.iter_child_nodes(node):
            self.visit_with_depth(child, child_depth)


def _python_parameter_count(args: ast.arguments) -> int:
    return (
        len(args.posonlyargs)
        + len(args.args)
        + len(args.kwonlyargs)
        + int(args.vararg is not None)
        + int(args.kwarg is not None)
    )


def _cyclomatic_complexity(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    complexity = 1
    for item in ast.walk(node):
        if isinstance(
            item, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.Assert, ast.Match)
        ):
            complexity += 1
        elif isinstance(item, ast.BoolOp):
            complexity += max(0, len(item.values) - 1)
        elif isinstance(item, ast.comprehension):
            complexity += 1 + len(item.ifs)
    return complexity
