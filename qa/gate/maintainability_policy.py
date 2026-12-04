"""Maintainability ratchet policy and centralized budgets."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from qa.gate.maintainability_metrics import MaintainabilityMetric, MetricName, SourceLanguage

BudgetKind = Literal["debt_budget", "structural_exception"]
MetricKey = tuple[str, str | None, MetricName]
BudgetSeed = tuple[str, str | None, MetricName, int, str]


@dataclass(frozen=True)
class MaintainabilityViolation:
    """A maintainability policy violation."""

    path: Path
    line: int
    message: str


@dataclass(frozen=True)
class MaintainabilityBudget:
    """A centralized exception or ratcheting debt budget."""

    kind: BudgetKind
    path: str
    metric: MetricName
    budget: int
    category: str
    reason: str
    symbol: str | None = None


_PYTHON_FILE_HARD_LIMIT: Final[int] = 650
_PYTHON_FILE_TARGET_LIMIT: Final[int] = 600
_C_FAMILY_FILE_HARD_LIMIT: Final[int] = 700
_JS_TS_FILE_HARD_LIMIT: Final[int] = 650
_SCRIPT_FILE_HARD_LIMIT: Final[int] = 650
_PYTHON_GLUE_PREFIXES: Final[tuple[str, ...]] = (
    "nexus_web/build_scripts/",
    "nexus_web/cef/",
    "nexus_web/host/",
    "nexus_web/native/",
    "nexus_web/runtime/availability/",
    "nexus_web/runtime/input/",
    "nexus_web/runtime/session/",
    "nexus_web/runtime/source/",
    "nexus_web/runtime/webui/",
)
_PYTHON_GLUE_FILES: Final[frozenset[str]] = frozenset(
    {
        "nexus_web/_bridge_resource_facade.py",
        "nexus_web/api.py",
        "nexus_web/app.py",
        "nexus_web/public.py",
        "nexus_web/provider/hooks.py",
        "nexus_web/web.py",
    }
)
_C_FAMILY_PLATFORM_PREFIXES: Final[tuple[str, ...]] = (
    "nexus_web/cef/helper_src/",
    "nexus_web/native/",
)
_JS_SDK_PREFIXES: Final[tuple[str, ...]] = (
    "nexus_web/runtime/preload_resources/bridge/",
    "nexus_web/runtime/preload_resources/interaction/",
    "nexus_web/websdk/",
)

_DEBT_REASON: Final[str] = "当前已有历史可维护性债务；新变更不得增加，下降后必须同步降低预算。"
_STRUCTURAL_REASONS: Final[dict[str, str]] = {
    "nexus_web/app.py": "内部 callable 门面必须与公开 WebBridgeState Protocol 保持同形，避免运行时签名漂移。",
    "nexus_web/native/src/macos/nexus_web_bridge_macos.mm": "macOS 零拷贝桥接同时连接 IOSurface、Metal、Mach、Blender GPU 和 C ABI；文件级冻结。",
    "nexus_web/native/src/windows/nexus_web_bridge_windows_gl.c": "Windows OpenGL 导入/绘制单元，GL 符号表与桥接状态高度耦合；文件级冻结。",
    "nexus_web/public.py": "WebBridgeState 是公开且由 API baseline 锁定的 Protocol，调用签名必须保持稳定。",
    "nexus_web/runtime/input/ime/platform/windows/tsf_text_store_get_text.py": "ITextStoreACP::GetText ctypes 回调参数由 Windows COM ABI 和 vtable 绑定固定。",
    "nexus_web/runtime/manager.py": "进程共享运行时薄门面；公开方法与独立 Protocol 保持对应，继续拆分会削弱主入口可读性。",
}
_STRUCTURAL_BUDGET_SEEDS: Final[tuple[BudgetSeed, ...]] = (
    ("nexus_web/app.py", "_WebBridgeStateFacade.__call__", "parameter_count", 12, "public_facade"),
    ("nexus_web/native/src/macos/nexus_web_bridge_macos.mm", None, "file_lines", 1251, "platform_bridge"),
    ("nexus_web/native/src/windows/nexus_web_bridge_windows_gl.c", None, "file_lines", 1678, "platform_bridge"),
    ("nexus_web/public.py", "WebBridgeState.__call__", "parameter_count", 12, "public_facade"),
    (
        "nexus_web/runtime/input/ime/platform/windows/tsf_text_store_get_text.py",
        "_TextStoreGetTextMixin._get_text",
        "parameter_count",
        11,
        "ime_runtime",
    ),
    ("nexus_web/runtime/manager.py", None, "file_lines", 511, "runtime_facade"),
)
_DEBT_BUDGET_SEEDS: Final[tuple[BudgetSeed, ...]] = ()


def _build_debt_budgets(seeds: tuple[BudgetSeed, ...]) -> tuple[MaintainabilityBudget, ...]:
    return tuple(
        MaintainabilityBudget(
            kind="debt_budget",
            path=path,
            symbol=symbol,
            metric=metric,
            budget=budget,
            category=category,
            reason=_DEBT_REASON,
        )
        for path, symbol, metric, budget, category in seeds
    )


def _build_maintainability_budgets() -> tuple[MaintainabilityBudget, ...]:
    structural_budgets = tuple(
        MaintainabilityBudget(
            kind="structural_exception",
            path=path,
            symbol=symbol,
            metric=metric,
            budget=budget,
            category=category,
            reason=_STRUCTURAL_REASONS[path],
        )
        for path, symbol, metric, budget, category in _STRUCTURAL_BUDGET_SEEDS
    )
    debt_budgets = _build_debt_budgets(_DEBT_BUDGET_SEEDS)
    return (*structural_budgets, *debt_budgets)


_MAINTAINABILITY_BUDGETS: Final[tuple[MaintainabilityBudget, ...]] = _build_maintainability_budgets()


def check_maintainability_policy(
    metrics: list[MaintainabilityMetric],
    *,
    validate_budget_entries: bool,
) -> list[MaintainabilityViolation]:
    """Check measured metrics against the maintainability ratchet."""

    violations: list[MaintainabilityViolation] = []
    metrics_by_key = _metrics_by_key(metrics)
    budget_by_key = _budgets_by_key(violations)

    if validate_budget_entries:
        violations.extend(_check_budget_entries(metrics_by_key, budget_by_key))

    for metric in metrics:
        key = _metric_key(metric)
        budget = budget_by_key.get(key)
        if metric.metric == "function_coverage":
            if metric.value == 0 and (budget is None or budget.kind != "structural_exception"):
                violations.append(
                    MaintainabilityViolation(
                        Path(metric.path),
                        metric.line,
                        "跨语言函数级指标缺口：lizard 未解析出函数，请拆小文件或登记结构性覆盖例外。",
                    )
                )
            continue

        limit = _hard_limit_for_metric(metric)
        if limit is None or metric.value <= limit or budget is not None:
            continue
        violations.append(
            MaintainabilityViolation(
                Path(metric.path),
                metric.line,
                _over_limit_message(metric, limit),
            )
        )
    return sorted(violations, key=lambda item: (item.path.as_posix(), item.line, item.message))


def maintainability_budgets() -> tuple[MaintainabilityBudget, ...]:
    return _MAINTAINABILITY_BUDGETS


def _metrics_by_key(metrics: list[MaintainabilityMetric]) -> dict[MetricKey, MaintainabilityMetric]:
    result: dict[MetricKey, MaintainabilityMetric] = {}
    for metric in metrics:
        result[_metric_key(metric)] = metric
    return result


def _budgets_by_key(violations: list[MaintainabilityViolation]) -> dict[MetricKey, MaintainabilityBudget]:
    result: dict[MetricKey, MaintainabilityBudget] = {}
    for budget in _MAINTAINABILITY_BUDGETS:
        key = _budget_key(budget)
        if key in result:
            violations.append(
                MaintainabilityViolation(
                    Path(budget.path),
                    1,
                    f"可维护性预算重复登记：{_metric_label(budget.metric, budget.symbol)}。",
                )
            )
            continue
        result[key] = budget
    return result


def _check_budget_entries(
    metrics_by_key: dict[MetricKey, MaintainabilityMetric],
    budget_by_key: dict[MetricKey, MaintainabilityBudget],
) -> list[MaintainabilityViolation]:
    violations: list[MaintainabilityViolation] = []
    for budget in budget_by_key.values():
        if not budget.reason.strip():
            violations.append(MaintainabilityViolation(Path(budget.path), 1, "可维护性预算缺少原因。"))
            continue
        metric = metrics_by_key.get(_budget_key(budget))
        if metric is None:
            violations.append(
                MaintainabilityViolation(
                    Path(budget.path),
                    1,
                    f"可维护性预算指向不存在的指标：{_metric_label(budget.metric, budget.symbol)}。",
                )
            )
            continue
        if budget.metric == "function_coverage":
            if budget.kind == "structural_exception" and metric.value > budget.budget:
                violations.append(
                    MaintainabilityViolation(
                        Path(metric.path),
                        metric.line,
                        f"跨语言函数级覆盖例外已失效：当前解析出 {metric.value} 个函数；请删除覆盖例外。",
                    )
                )
            continue
        if metric.value > budget.budget:
            verb = "结构性例外增长" if budget.kind == "structural_exception" else "可维护性历史预算增长"
            violations.append(
                MaintainabilityViolation(
                    Path(metric.path),
                    metric.line,
                    f"{verb}：{_metric_label(metric.metric, metric.symbol)} 当前 {metric.value}>预算 {budget.budget}。",
                )
            )
            continue
        cleanup_limit = _cleanup_limit_for_metric(metric)
        if budget.kind == "debt_budget" and metric.value < budget.budget:
            violations.append(
                MaintainabilityViolation(
                    Path(metric.path),
                    metric.line,
                    f"可维护性历史预算已下降：{_metric_label(metric.metric, metric.symbol)} 当前 {metric.value}<预算 {budget.budget}；请同步降低预算。",
                )
            )
        elif budget.kind == "debt_budget" and cleanup_limit is not None and metric.value <= cleanup_limit:
            violations.append(
                MaintainabilityViolation(
                    Path(metric.path),
                    metric.line,
                    f"可维护性历史预算已回到目标线：{_metric_label(metric.metric, metric.symbol)} 当前 {metric.value}<={cleanup_limit}；请删除预算。",
                )
            )
    return violations


def _hard_limit_for_metric(metric: MaintainabilityMetric) -> int | None:
    if metric.metric == "file_lines":
        return _file_line_hard_limit(metric.language)
    if metric.metric == "function_lines":
        if metric.language == "python":
            return 90 if _is_python_glue_path(metric.path) else 75
        if metric.language == "c_family":
            return 180 if _is_c_family_platform_path(metric.path) else 120
        if metric.language == "js_ts":
            return 140 if _is_js_sdk_path(metric.path) else 90
        if metric.language == "zig":
            return 180 if _is_c_family_platform_path(metric.path) else 120
    if metric.metric == "cyclomatic_complexity":
        if metric.language == "c_family":
            return 25 if _is_c_family_platform_path(metric.path) else 15
        if metric.language in {"python", "js_ts"}:
            if metric.language == "python" and _is_python_glue_path(metric.path):
                return 15
            if metric.language == "js_ts" and _is_js_sdk_path(metric.path):
                return 18
            return 12
        if metric.language == "zig":
            return 25 if _is_c_family_platform_path(metric.path) else 15
    if metric.metric == "branch_count" and metric.language == "python":
        return 15 if _is_python_glue_path(metric.path) else 12
    if metric.metric == "max_nesting_depth":
        # Zig has no supported parser in lizard. Do not manufacture a nesting
        # number from raw braces: container literals and anonymous return
        # types would turn that into a false-positive-prone pseudo-metric.
        if metric.language in {"python", "c_family"}:
            if metric.language == "c_family" and _is_c_family_platform_path(metric.path):
                return 5
            return 4
    if metric.metric == "statement_count" and metric.language == "python":
        return 60 if _is_python_glue_path(metric.path) else 50
    if metric.metric == "parameter_count":
        if metric.language == "python":
            return 10 if _is_python_glue_path(metric.path) else 8
        if metric.language == "c_family":
            return 15 if _is_c_family_platform_path(metric.path) else 8
        if metric.language == "js_ts":
            return 12 if _is_js_sdk_path(metric.path) else 8
        if metric.language == "zig":
            return 8
    return None


def _cleanup_limit_for_metric(metric: MaintainabilityMetric) -> int | None:
    if metric.metric == "file_lines" and metric.language in {"python", "js_ts", "script"}:
        return _PYTHON_FILE_TARGET_LIMIT
    return _hard_limit_for_metric(metric)


def _file_line_hard_limit(language: SourceLanguage) -> int:
    if language == "python":
        return _PYTHON_FILE_HARD_LIMIT
    if language == "c_family":
        return _C_FAMILY_FILE_HARD_LIMIT
    if language == "js_ts":
        return _JS_TS_FILE_HARD_LIMIT
    if language == "zig":
        return _C_FAMILY_FILE_HARD_LIMIT
    return _SCRIPT_FILE_HARD_LIMIT


def _is_python_glue_path(path: str) -> bool:
    return path in _PYTHON_GLUE_FILES or path.startswith(_PYTHON_GLUE_PREFIXES)


def _is_c_family_platform_path(path: str) -> bool:
    return path.startswith(_C_FAMILY_PLATFORM_PREFIXES)


def _is_js_sdk_path(path: str) -> bool:
    return path.startswith(_JS_SDK_PREFIXES)


def _metric_key(metric: MaintainabilityMetric) -> MetricKey:
    return (metric.path, metric.symbol, metric.metric)


def _budget_key(budget: MaintainabilityBudget) -> MetricKey:
    return (budget.path, budget.symbol, budget.metric)


def _metric_label(metric: MetricName, symbol: str | None) -> str:
    if symbol is None:
        return metric
    return f"{symbol} {metric}"


def _over_limit_message(metric: MaintainabilityMetric, limit: int) -> str:
    if metric.metric == "file_lines":
        return f"文件行数超过可维护性棘轮：{metric.value}>{limit}；请拆分或登记预算。"
    symbol = metric.symbol or "<module>"
    metric_name = {
        "function_lines": "函数行数",
        "cyclomatic_complexity": "函数复杂度",
        "branch_count": "函数分支数",
        "max_nesting_depth": "函数嵌套深度",
        "statement_count": "函数语句数",
        "parameter_count": "函数参数数",
        "function_coverage": "函数覆盖",
        "file_lines": "文件行数",
    }[metric.metric]
    return f"{metric_name}超过可维护性棘轮：{symbol} {metric.value}>{limit}；请拆分或登记预算。"
