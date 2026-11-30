from __future__ import annotations

import ast
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from qa.gate import maintainability_policy, web_static_rules
from qa.gate.maintainability_metrics import (
    MaintainabilityMetric,
    _zig_source_metrics,
    collect_maintainability_metrics,
    iter_maintainability_source_files,
    python_source_metrics,
)
from qa.gate.maintainability_policy import MaintainabilityBudget, check_maintainability_policy, maintainability_budgets
from qa.gate.web_static_rules import StaticViolation
from qa.tests._paths import REPO_ROOT


def _violations_for_source(relative: str, source: str) -> list[StaticViolation]:
    tree = ast.parse(source, filename=relative)
    session_error_codes = web_static_rules._web_session_error_code_values(
        ast.parse((REPO_ROOT / "nexus_web/contracts/errors.py").read_text(encoding="utf-8"))
    )
    violations: list[StaticViolation] = []
    violations.extend(web_static_rules._check_imports(relative, tree))
    violations.extend(web_static_rules._check_dynamic_imports(relative, tree))
    violations.extend(web_static_rules._check_nexus_bridge_calls(relative, tree))
    violations.extend(web_static_rules._check_old_entry_attributes(relative, tree))
    violations.extend(web_static_rules._check_error_path_rules(relative, tree))
    violations.extend(web_static_rules._check_session_error_code_literals(relative, tree, session_error_codes))
    violations.extend(
        StaticViolation(violation.path, violation.line, violation.message)
        for violation in check_maintainability_policy(
            python_source_metrics(relative, source, tree),
            validate_budget_entries=False,
        )
    )
    violations.extend(web_static_rules._check_text_rules(relative, source))
    return violations


def _metrics_with_budget_value(budget: MaintainabilityBudget, value: int) -> list[MaintainabilityMetric]:
    result: list[MaintainabilityMetric] = []
    replaced = False
    for metric in collect_maintainability_metrics(REPO_ROOT):
        if metric.path == budget.path and metric.symbol == budget.symbol and metric.metric == budget.metric:
            result.append(
                MaintainabilityMetric(metric.path, metric.line, metric.language, metric.metric, value, metric.symbol)
            )
            replaced = True
            continue
        result.append(metric)
    assert replaced
    return result


def test_rejects_new_core_import_outside_legacy_allowlist() -> None:
    violations = _violations_for_source(
        "nexus_web/new_runtime_path.py",
        "from nexus._core.geometry import Rect\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能依赖 Core 模块：nexus._core.geometry。"
    ]


def test_rejects_core_client_context_bridge_call() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/webui/action/registry.py",
        "from nexus_web._nexus_bridge import import_nexus_module\n"
        "ctx = import_nexus_module('_runtime.client_context')\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能依赖 Core bridge：nexus_web._nexus_bridge。",
        "Web action bridge 不能借 Core client_context。",
    ]


def test_rejects_provider_core_hook_bridge_call() -> None:
    legacy_hook = "_runtime." + "web" + "surface" + "_widget_hooks"
    violations = _violations_for_source(
        "nexus_web/provider/registry.py",
        f"from nexus_web._nexus_bridge import import_nexus_module\nhooks = import_nexus_module('{legacy_hook}')\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能依赖 Core bridge：nexus_web._nexus_bridge。",
        "Web provider 不能发布到 Core provider/runtime/widget hook。",
    ]


def test_rejects_runtime_shared_store_core_ports_bridge_call() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "from nexus_web._nexus_bridge import import_nexus_module\nports = import_nexus_module('_runtime_ports')\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能依赖 Core bridge：nexus_web._nexus_bridge。",
        "Web runtime/helper/policy 共享状态不能借 Core runtime ports。",
    ]


def test_rejects_runtime_policy_core_policy_bridge_call() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/helper/host_policy.py",
        "from nexus_web._nexus_bridge import import_nexus_module\n"
        "policy = import_nexus_module('_external_surface_policy')\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能依赖 Core bridge：nexus_web._nexus_bridge。",
        "Web runtime policy 不能借 Core external surface policy。",
    ]


def test_rejects_availability_legacy_external_surface_draw_entry() -> None:
    violations = _violations_for_source(
        "nexus_web/availability.py",
        "def draw_external_surfaces(descriptors):\n    return ()\n",
    )

    assert [violation.message for violation in violations] == [
        "availability 正式门面不能暴露旧 external surface 绘制入口。"
    ]


def test_rejects_availability_runtime_operation_entry() -> None:
    violations = _violations_for_source(
        "nexus_web/availability.py",
        "def start_helper():\n    return None\n",
    )

    assert [violation.message for violation in violations] == [
        "availability 正式门面不能定义 runtime 操作入口：start_helper。"
    ]


def test_rejects_availability_async_runtime_operation_entry() -> None:
    violations = _violations_for_source(
        "nexus_web/availability.py",
        "async def reset_draw_diagnostics():\n    return None\n",
    )

    assert [violation.message for violation in violations] == [
        "availability 正式门面不能定义 runtime 操作入口：reset_draw_diagnostics。"
    ]


def test_rejects_availability_runtime_operation_import() -> None:
    violations = _violations_for_source(
        "nexus_web/availability.py",
        "from .runtime.gateway import start_helper\n",
    )

    assert [violation.message for violation in violations] == [
        "availability 正式门面不能导入 runtime 操作入口：start_helper。"
    ]


def test_rejects_availability_runtime_gateway_module_import() -> None:
    violations = _violations_for_source(
        "nexus_web/availability.py",
        "from .runtime import gateway\n",
    )

    assert [violation.message for violation in violations] == [
        "availability 正式门面不能导入 runtime 操作模块：runtime.gateway。"
    ]


def test_rejects_availability_absolute_runtime_gateway_module_import() -> None:
    violations = _violations_for_source(
        "nexus_web/availability.py",
        "import nexus_web.runtime.gateway\n",
    )

    assert [violation.message for violation in violations] == [
        "availability 正式门面不能导入 runtime 操作模块：nexus_web.runtime.gateway。"
    ]


def test_rejects_availability_runtime_operation_alias() -> None:
    violations = _violations_for_source(
        "nexus_web/availability.py",
        "from .runtime import gateway\nstart_helper = gateway.start_helper\n",
    )

    assert [violation.message for violation in violations] == [
        "availability 正式门面不能导入 runtime 操作模块：runtime.gateway。",
        "availability 正式门面不能绑定 runtime 操作入口：start_helper。",
    ]


def test_rejects_availability_runtime_operation_all_export() -> None:
    violations = _violations_for_source(
        "nexus_web/availability.py",
        '__all__ = ["probe_web_runtime_availability", "get_web_runtime_info"]\n',
    )

    assert [violation.message for violation in violations] == [
        "availability 正式门面不能导出 runtime 操作入口：get_web_runtime_info。"
    ]


def test_rejects_host_legacy_widget_host_import() -> None:
    legacy_controller = "Web" + "Surface" + "SessionController"
    violations = _violations_for_source(
        "nexus_web/host/window_host.py",
        f"from nexus_web.widget_host.session_controller import {legacy_controller}\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web host 不能依赖 legacy widget_host：nexus_web.widget_host.session_controller。"
    ]


def test_rejects_host_legacy_widget_host_package_symbol_import() -> None:
    violations = _violations_for_source(
        "nexus_web/host/window_host.py",
        "from nexus_web import widget_host\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web host 不能依赖 legacy widget_host：nexus_web.widget_host。"
    ]


def test_rejects_outer_runtime_private_import() -> None:
    violations = _violations_for_source(
        "nexus_web/provider/registry.py",
        "from nexus_web.runtime._thread_affinity import assert_main_thread\n",
    )

    assert [violation.message for violation in violations] == [
        "外层 Web 模块不能依赖 runtime 私有模块：nexus_web.runtime._thread_affinity。"
    ]


def test_rejects_legacy_local_resource_scheme() -> None:
    legacy_scheme = "nexus" + "://"
    violations = _violations_for_source(
        "nexus_web/runtime/source/resource_resolver.py",
        f'LEGACY_SCHEME = "{legacy_scheme}"\n',
    )

    assert [violation.message for violation in violations] == [f"不能使用旧本地资源 scheme：{legacy_scheme}。"]


def test_rejects_obsolete_ime_native_cleanup_shim() -> None:
    old_package = "nexus_web.runtime.input.ime.native"
    package_constant = "_LEGACY_IME_NATIVE_PACKAGE"
    cleanup_entry = "_cleanup_legacy_ime_native_state_once"
    violations = _violations_for_source(
        "nexus_web/runtime/input/ime/platform/__init__.py",
        f'{package_constant} = "{old_package}"\ndef {cleanup_entry}() -> None:\n    return None\n',
    )

    assert [violation.message for violation in violations] == [
        f"正式 IME 平台层不能保留已删除旧包兼容清理：{old_package}。",
        f"正式 IME 平台层不能保留已删除旧包兼容清理：{package_constant}。",
        f"正式 IME 平台层不能保留已删除旧包兼容清理：{cleanup_entry}。",
    ]


def test_rejects_old_formal_entry_names_in_api_docs() -> None:
    old_entry_name = "Web" + "Surface" + "Options"
    violations = _violations_for_source(
        "nexus_web/api.py",
        f'DOC = "Do not expose {old_entry_name} here."\n',
    )

    assert [violation.message for violation in violations] == [
        f"不能新增旧 Core Web 入口：{old_entry_name}。"
        "同一个插件可以同时使用 Core 和 Web，但第一版不支持同一窗口混排；请分别打开 Core 窗口和 Web 窗口。"
    ]


def test_rejects_old_formal_entry_names_ui_web_surface() -> None:
    old_entry_name = "ui." + "web" + "_surface"
    violations = _violations_for_source(
        "nexus_web/api.py",
        f'DOC = "Do not expose {old_entry_name} here."\n',
    )

    assert [violation.message for violation in violations] == [
        f"不能新增旧 Core Web 入口：{old_entry_name}。"
        "同一个插件可以同时使用 Core 和 Web，但第一版不支持同一窗口混排；请分别打开 Core 窗口和 Web 窗口。"
    ]


def test_rejects_old_plugin_web_entry_with_window_boundary_guidance() -> None:
    violations = _violations_for_source(
        "nexus_web/new_entry.py",
        "plugin.web.open_window()\n",
    )

    assert [violation.message for violation in violations] == [
        "正式代码不能新增旧 Core 入口 plugin.web。"
        "同一个插件可以同时使用 Core 和 Web，但第一版不支持同一窗口混排；请分别打开 Core 窗口和 Web 窗口。"
    ]


def test_rejects_old_plugin_web_entry_in_stable_text_docs() -> None:
    violations = list(
        web_static_rules._check_text_rules(
            "docs/README.md",
            "Use plugin.web for current Web windows.\n",
        )
    )

    assert [violation.message for violation in violations] == [
        "不能把旧 Core Web 入口写成当前事实：plugin.web。"
        "同一个插件可以同时使用 Core 和 Web，但第一版不支持同一窗口混排；请分别打开 Core 窗口和 Web 窗口。"
    ]


def test_old_formal_entry_names_match_whole_identifier_not_prefix() -> None:
    old_entry_name = "Web" + "Surface" + "Options"

    # The exact entry name is still flagged...
    assert _violations_for_source("nexus_web/api.py", f'DOC = "{old_entry_name}"\n')
    # ...but a longer identifier that merely starts with it is not.
    assert not _violations_for_source("nexus_web/api.py", f'DOC = "{old_entry_name}Builder"\n')


def test_old_plugin_web_text_entry_matches_whole_identifier_not_prefix() -> None:
    forbidden = "plugin." + "web"

    # The exact dotted entry is still flagged in stable text docs...
    assert list(web_static_rules._check_text_rules("docs/README.md", f"Use {forbidden} here.\n"))
    # ...but plugin.website (a longer identifier) is not.
    assert not list(web_static_rules._check_text_rules("docs/README.md", f"Use {forbidden}site here.\n"))


def test_rejects_blender_import_outside_backend_boundary() -> None:
    violations = _violations_for_source("nexus_web/runtime/not_backend.py", "import bpy\n")

    assert [violation.message for violation in violations] == ["Blender 运行时导入只能放在 Web backend 边界：bpy。"]


def test_rejects_old_shared_key() -> None:
    old_key = "nexus." + "web.runtime"
    violations = _violations_for_source(
        "nexus_web/runtime/not_sharing.py",
        f'KEY = "{old_key}"\n',
    )

    assert [violation.message for violation in violations] == [f"不能使用旧共享 key：{old_key}。"]


def test_rejects_web_shell_entry_attribute_in_python_code() -> None:
    violations = _violations_for_source(
        "nexus_web/new_shell.py",
        "web.shell.open_window()\n",
    )

    assert [violation.message for violation in violations] == [
        "正式代码不能新增旧 shell(header/footer) 入口。"
        "同一个插件可以同时使用 Core 和 Web，但第一版不支持同一窗口混排；请分别打开 Core 窗口和 Web 窗口。"
    ]


def test_rejects_web_shell_entry_in_stable_text_docs() -> None:
    violations = list(
        web_static_rules._check_text_rules(
            "docs/README.md",
            "Use web.shell for current Web chrome.\n",
        )
    )

    assert [violation.message for violation in violations] == [
        "不能把旧 Core Web 入口写成当前事实：web.shell。"
        "同一个插件可以同时使用 Core 和 Web，但第一版不支持同一窗口混排；请分别打开 Core 窗口和 Web 窗口。"
    ]


def test_rejects_driver_namespace_outside_backend_sharing_boundary() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "STATE = driver_namespace\n",
    )

    assert [violation.message for violation in violations] == ["driver_namespace 只能放在 backend/sharing 边界。"]


def test_allows_driver_namespace_inside_backend_boundary() -> None:
    violations = _violations_for_source(
        "nexus_web/backend/driver_state.py",
        "STATE = driver_namespace\n",
    )

    assert violations == []


def test_rejects_runtime_external_surface_draw_entry_text() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "def draw_external_surfaces(descriptors):\n    return ()\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 runtime 门面不能暴露旧 external surface 绘制入口。"
    ]


def test_rejects_examples_import_in_formal_web_code() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "from examples.panel import MyPanel\n",
    )

    assert [violation.message for violation in violations] == ["正式 Web 代码不能依赖 examples：examples.panel。"]


def test_rejects_print_in_formal_web_code() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "def handle() -> None:\n    print('debug')\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能用 print，错误与诊断要走统一错误通道。"
    ]


def test_rejects_direct_logging_in_formal_web_code() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "import logging\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能直接用 logging，错误要走统一错误通道（contracts.errors）。"
    ]


def test_allows_logging_in_unified_error_path() -> None:
    violations = _violations_for_source(
        "nexus_web/contracts/errors.py",
        "import logging\nlogger = logging.getLogger('web')\n",
    )

    assert violations == []


def test_rejects_warnings_warn_in_formal_web_code() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "import warnings\nwarnings.warn('x')\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能用 warnings.warn，错误要走统一错误通道。"
    ]


def test_rejects_traceback_print_in_formal_web_code() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "import traceback\ntraceback.print_exc()\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能用 traceback 打印异常，错误要走统一错误通道。"
    ]


def test_rejects_broad_except_in_formal_web_code() -> None:
    broad_message = (
        "正式 Web 代码不能用宽 except（Exception/BaseException/裸 except），要捕获具体异常或走统一错误通道。"
    )
    for source in (
        "try:\n    work()\nexcept Exception:\n    pass\n",
        "try:\n    work()\nexcept BaseException:\n    pass\n",
        "try:\n    work()\nexcept:\n    pass\n",
    ):
        violations = _violations_for_source("nexus_web/runtime/manager.py", source)
        assert [violation.message for violation in violations] == [broad_message]


def test_allows_specific_exception_tuple() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "try:\n    work()\nexcept (RuntimeError, ValueError):\n    pass\n",
    )

    assert violations == []


def test_rejects_warnings_warn_via_alias_or_from_import() -> None:
    warn_message = "正式 Web 代码不能用 warnings.warn，错误要走统一错误通道。"
    for source in (
        "import warnings as ww\nww.warn('x')\n",
        "from warnings import warn\nwarn('x')\n",
        "from warnings import warn as w2\nw2('x')\n",
    ):
        violations = _violations_for_source("nexus_web/runtime/manager.py", source)
        assert [violation.message for violation in violations] == [warn_message]


def test_rejects_traceback_print_via_alias_or_from_import() -> None:
    traceback_message = "正式 Web 代码不能用 traceback 打印异常，错误要走统一错误通道。"
    for source in (
        "import traceback as tb\ntb.print_exc()\n",
        "from traceback import print_exc\nprint_exc()\n",
    ):
        violations = _violations_for_source("nexus_web/runtime/manager.py", source)
        assert [violation.message for violation in violations] == [traceback_message]


def test_rejects_print_via_builtins_module() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "import builtins\nbuiltins.print('x')\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能用 print，错误与诊断要走统一错误通道。"
    ]


def test_allows_traceback_format_exc_for_building_messages() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "import traceback\nmessage = traceback.format_exc()\n",
    )

    assert violations == []


def test_error_path_rule_covers_packaged_root_entry() -> None:
    violations = _violations_for_source("__init__.py", "print('x')\n")

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能用 print，错误与诊断要走统一错误通道。"
    ]


def test_error_path_allowlisted_files_exist() -> None:
    repo_root = REPO_ROOT

    for relative in web_static_rules._LOGGING_ALLOWLIST:
        assert (repo_root / relative).is_file(), relative


def test_rejects_unregistered_web_session_error_code_literal() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/session/new_path.py",
        "from nexus_web.contracts.errors import WebSessionError\nraise WebSessionError('not_registered', 'bad')\n",
    )

    assert [violation.message for violation in violations] == [
        "Web session 错误码未登记到 WebSessionErrorCode：not_registered。"
    ]


def test_rejects_unregistered_session_store_error_code_literal() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/session/new_path.py",
        "def fail(store):\n    return store.mark_session_error('session', code='not_registered', message='bad')\n",
    )

    assert [violation.message for violation in violations] == [
        "Web session 错误码未登记到 WebSessionErrorCode：not_registered。"
    ]


def test_rejects_registered_web_session_error_code_literal() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/session/new_path.py",
        "from nexus_web.contracts.errors import WebSessionError\n"
        "raise WebSessionError('invalid_session_request', 'bad')\n",
    )

    assert [violation.message for violation in violations] == [
        "Web session 错误码不能手写字符串，请使用 WebSessionErrorCode.INVALID_SESSION_REQUEST：invalid_session_request。"
    ]


def test_allows_web_session_error_code_member() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/session/new_path.py",
        "from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode\n"
        "raise WebSessionError(WebSessionErrorCode.INVALID_SESSION_REQUEST, 'bad')\n",
    )

    assert violations == []


def test_rejects_new_file_above_maintainability_line_ratchet() -> None:
    source = "VALUE = 1\n" * 651

    violations = _violations_for_source("nexus_web/runtime/new_big_file.py", source)

    assert [violation.message for violation in violations] == ["文件行数超过可维护性棘轮：651>650；请拆分或登记预算。"]


def test_rejects_new_function_above_maintainability_line_ratchet() -> None:
    body = "\n".join(f"    value_{index} = {index}" for index in range(76))
    source = f"def long_function():\n{body}\n"

    violations = _violations_for_source("nexus_web/runtime/new_long_function.py", source)

    assert "函数行数超过可维护性棘轮：long_function 77>75；请拆分或登记预算。" in [
        violation.message for violation in violations
    ]


def test_rejects_new_function_above_maintainability_complexity_ratchet() -> None:
    branches = "\n".join(f"    if value == {index}:\n        return {index}" for index in range(16))
    source = f"def branchy(value):\n{branches}\n    return value\n"

    violations = _violations_for_source("nexus_web/runtime/new_branchy_function.py", source)

    assert [violation.message for violation in violations] == [
        "函数分支数超过可维护性棘轮：branchy 16>12；请拆分或登记预算。",
        "函数复杂度超过可维护性棘轮：branchy 17>12；请拆分或登记预算。",
    ]


def test_rejects_cross_language_file_above_maintainability_ratchet(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    native_path = tmp_path / "nexus_web" / "native" / "new_bridge.c"
    native_path.parent.mkdir(parents=True)
    native_path.write_text("int value;\n" * 701, encoding="utf-8")

    violations = web_static_rules.check_web_static_rules(tmp_path)

    assert [(violation.path, violation.line, violation.message) for violation in violations] == [
        (
            Path("nexus_web/native/new_bridge.c"),
            1,
            "文件行数超过可维护性棘轮：701>700；请拆分或登记预算。",
        ),
        (
            Path("nexus_web/native/new_bridge.c"),
            1,
            "跨语言函数级指标缺口：lizard 未解析出函数，请拆小文件或登记结构性覆盖例外。",
        ),
    ]


def test_maintainability_scan_includes_cross_language_sources() -> None:
    repo_root = REPO_ROOT
    observed = {path.relative_to(repo_root).as_posix() for path in iter_maintainability_source_files(repo_root)}

    assert "nexus_web/native/src/windows/nexus_web_bridge_windows_vk.c" in observed
    assert "nexus_web/native/src/windows/nexus_web_bridge_windows_vk_transaction.cpp" in observed
    assert "nexus_web/native/src/windows/nexus_web_bridge_windows_symbols.c" in observed
    assert "nexus_web/runtime/preload_resources/webui_receiver.js" in observed
    assert "nexus_web/websdk/nexus-resource-kit.js" in observed
    assert "nexus_web/runtime/preload_resources/webui_bridge.generated.js" not in observed
    assert "nexus_web/runtime/preload_resources/webui_interaction.generated.js" not in observed
    assert {
        "nexus_web/runtime/preload_resources/interaction/native_select.js.in",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_core.js.in",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_lifecycle.js.in",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_state.js.in",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_subscriptions.js.in",
        "nexus_web/runtime/preload_resources/bridge/webui_bridge_transform.js.in",
        "nexus_web/runtime/preload_resources/interaction/webui_interaction_geometry.js.in",
        "nexus_web/runtime/preload_resources/interaction/webui_interaction_preamble.js.in",
        "nexus_web/runtime/preload_resources/interaction/webui_interaction_snapshot.js.in",
        "nexus_web/build_scripts/macos/templates/runtime_installer.py.in",
        "nexus_web/build_scripts/macos/templates/runtime_installer.command",
        "nexus_web/build_scripts/windows/templates/runtime_installer.bat",
    } <= observed


def test_maintainability_scan_uses_template_languages_and_script_scope(tmp_path: Path) -> None:
    product_root = tmp_path / "nexus_web"
    product_root.mkdir()
    (product_root / "template.js.in").write_text(
        "const jsTemplate = (value) => value ? value : null;\n",
        encoding="utf-8",
    )
    (product_root / "template.py.in").write_text("def python_template(value):\n    return value\n", encoding="utf-8")
    (product_root / "install.command").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (product_root / "install.bat").write_text("@echo off\nexit /b 0\n", encoding="utf-8")
    generated_root = product_root / "runtime/preload_resources"
    generated_root.mkdir(parents=True)
    (generated_root / "webui_bridge.generated.js").write_text("// generated\n" * 651, encoding="utf-8")
    (generated_root / "unlisted.generated.js").write_text("// generated\n" * 651, encoding="utf-8")

    metrics = collect_maintainability_metrics(tmp_path)
    metrics_by_path: dict[str, list[MaintainabilityMetric]] = {}
    for metric in metrics:
        metrics_by_path.setdefault(metric.path, []).append(metric)

    assert "nexus_web/runtime/preload_resources/webui_bridge.generated.js" not in metrics_by_path
    assert metrics_by_path["nexus_web/runtime/preload_resources/unlisted.generated.js"][0].value == 651

    assert {metric.language for metric in metrics_by_path["nexus_web/template.js.in"]} == {"js_ts"}
    assert any(metric.symbol == "jsTemplate" for metric in metrics_by_path["nexus_web/template.js.in"])
    assert {metric.language for metric in metrics_by_path["nexus_web/template.py.in"]} == {"python"}
    assert any(metric.symbol == "python_template" for metric in metrics_by_path["nexus_web/template.py.in"])
    for relative in ("nexus_web/install.command", "nexus_web/install.bat"):
        assert [(metric.language, metric.metric) for metric in metrics_by_path[relative]] == [("script", "file_lines")]


def test_zig_metrics_ignore_literals_comments_and_measure_nested_functions() -> None:
    source = r"""
fn sample(
    value: []const u8,
    callback: *const fn (u8, u8) void,
) void {
    const url = "https://example.invalid/if/while";
    /* switch { /* nested if */ } */
    if (value.len > 0) callback(1, 2);
}

pub extern fn declaration(value: u8) void;

fn elapsed() struct { ms: i64, us: i64 } {
    return .{ .ms = 1, .us = 2 };
}

pub fn Writer() type {
    return struct {
        pub fn raw(self: *@This(), bytes: []const u8) void {
            _ = self;
            _ = bytes;
        }
    };
}
"""
    metrics = _zig_source_metrics("nexus_web/example.zig", source)
    by_symbol_and_metric = {(metric.symbol, metric.metric): metric.value for metric in metrics}

    assert by_symbol_and_metric[("sample", "cyclomatic_complexity")] == 2
    assert by_symbol_and_metric[("sample", "parameter_count")] == 2
    assert by_symbol_and_metric[("elapsed", "function_lines")] == 3
    assert by_symbol_and_metric[("Writer", "cyclomatic_complexity")] == 1
    assert by_symbol_and_metric[("raw", "parameter_count")] == 2
    assert not any(metric.symbol == "declaration" for metric in metrics)


def test_embedded_webui_templates_use_websdk_complexity_limit() -> None:
    metric = MaintainabilityMetric(
        "nexus_web/runtime/preload_resources/bridge/template.js.in",
        1,
        "js_ts",
        "cyclomatic_complexity",
        18,
        "templateFunction",
    )

    assert check_maintainability_policy([metric], validate_budget_entries=False) == []
    violations = check_maintainability_policy(
        [replace(metric, value=19)],
        validate_budget_entries=False,
    )

    assert [violation.message for violation in violations] == [
        "函数复杂度超过可维护性棘轮：templateFunction 19>18；请拆分或登记预算。"
    ]


def test_maintainability_budgets_match_current_tree() -> None:
    repo_root = REPO_ROOT
    metrics = collect_maintainability_metrics(repo_root)

    assert check_maintainability_policy(metrics, validate_budget_entries=True) == []


def _synthetic_debt_budget(monkeypatch: pytest.MonkeyPatch) -> MaintainabilityBudget:
    measured = next(
        metric
        for metric in collect_maintainability_metrics(REPO_ROOT)
        if metric.path == "nexus_web/native/src/windows/nexus_web_bridge_windows.c"
        and metric.symbol is None
        and metric.metric == "file_lines"
    )
    budget = MaintainabilityBudget(
        kind="debt_budget",
        path=measured.path,
        symbol=measured.symbol,
        metric=measured.metric,
        budget=measured.value,
        category="test_fixture",
        reason="synthetic debt budget for ratchet behavior",
    )
    monkeypatch.setattr(
        maintainability_policy,
        "_MAINTAINABILITY_BUDGETS",
        (*maintainability_budgets(), budget),
    )
    return budget


def test_maintainability_debt_budget_growth_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    budget = _synthetic_debt_budget(monkeypatch)
    metrics = _metrics_with_budget_value(budget, budget.budget + 1)
    label = f"{budget.symbol} {budget.metric}" if budget.symbol else budget.metric

    violations = check_maintainability_policy(metrics, validate_budget_entries=True)

    assert [violation.message for violation in violations] == [
        f"可维护性历史预算增长：{label} 当前 {budget.budget + 1}>预算 {budget.budget}。"
    ]


def test_maintainability_debt_budget_drop_requires_budget_update(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    budget = _synthetic_debt_budget(monkeypatch)
    metrics = _metrics_with_budget_value(budget, budget.budget - 1)
    label = f"{budget.symbol} {budget.metric}" if budget.symbol else budget.metric

    violations = check_maintainability_policy(metrics, validate_budget_entries=True)

    assert [violation.message for violation in violations] == [
        f"可维护性历史预算已下降：{label} 当前 {budget.budget - 1}<预算 {budget.budget}；请同步降低预算。"
    ]


def test_maintainability_structural_exception_allows_drop() -> None:
    budget = next(
        item
        for item in maintainability_budgets()
        if item.kind == "structural_exception" and item.metric == "file_lines"
    )
    metrics = _metrics_with_budget_value(budget, budget.budget - 1)

    assert check_maintainability_policy(metrics, validate_budget_entries=True) == []


def test_maintainability_structural_exception_growth_fails() -> None:
    budget = next(
        item
        for item in maintainability_budgets()
        if item.kind == "structural_exception" and item.metric == "file_lines"
    )
    metrics = _metrics_with_budget_value(budget, budget.budget + 1)

    violations = check_maintainability_policy(metrics, validate_budget_entries=True)

    assert [violation.message for violation in violations] == [
        f"结构性例外增长：{budget.metric} 当前 {budget.budget + 1}>预算 {budget.budget}。"
    ]


def test_maintainability_coverage_exception_becomes_stale_when_lizard_recovers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    budget = MaintainabilityBudget(
        kind="structural_exception",
        path="nexus_web/native/src/macos/synthetic_bridge.mm",
        metric="function_coverage",
        budget=0,
        category="test_fixture",
        reason="Synthetic parser-gap fixture.",
    )
    monkeypatch.setattr(
        maintainability_policy,
        "_MAINTAINABILITY_BUDGETS",
        (*maintainability_budgets(), budget),
    )
    metrics = [
        *collect_maintainability_metrics(REPO_ROOT),
        MaintainabilityMetric(
            budget.path,
            1,
            "c_family",
            "function_coverage",
            1,
            None,
        ),
    ]

    violations = check_maintainability_policy(metrics, validate_budget_entries=True)

    assert [violation.message for violation in violations] == [
        "跨语言函数级覆盖例外已失效：当前解析出 1 个函数；请删除覆盖例外。"
    ]


def test_maintainability_rejects_cross_language_coverage_gap_without_exception() -> None:
    metric = MaintainabilityMetric(
        "nexus_web/native/src/macos/new_bridge.mm",
        1,
        "c_family",
        "function_coverage",
        0,
    )

    violations = check_maintainability_policy([metric], validate_budget_entries=False)

    assert [violation.message for violation in violations] == [
        "跨语言函数级指标缺口：lizard 未解析出函数，请拆小文件或登记结构性覆盖例外。"
    ]


def test_static_scan_reports_python_syntax_error_without_crashing(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    bad_path = tmp_path / "nexus_web" / "bad.py"
    bad_path.parent.mkdir(parents=True)
    bad_path.write_text("def broken(:\n", encoding="utf-8")

    violations = web_static_rules.check_web_static_rules(tmp_path)

    assert [(violation.path, violation.line, violation.message) for violation in violations] == [
        (Path("nexus_web/bad.py"), 1, "无法解析 Python 文件：invalid syntax。")
    ]


def test_static_scan_reports_python_template_syntax_error_without_crashing(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    bad_path = tmp_path / "nexus_web" / "build_scripts" / "templates" / "bad.py.in"
    bad_path.parent.mkdir(parents=True)
    bad_path.write_text("def broken(:\n", encoding="utf-8")

    violations = web_static_rules.check_web_static_rules(tmp_path)

    assert [(violation.path, violation.line, violation.message) for violation in violations] == [
        (bad_path.relative_to(tmp_path), 1, "无法解析 Python 模板：invalid syntax。")
    ]


def test_static_scan_excludes_qa_and_examples(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    product_path = tmp_path / "nexus_web" / "runtime" / "ok.py"
    product_path.parent.mkdir(parents=True)
    product_path.write_text("VALUE = 1\n", encoding="utf-8")
    examples_path = tmp_path / "examples" / "panel" / "_bad.py"
    examples_path.parent.mkdir(parents=True)
    examples_path.write_text("import bpy\n", encoding="utf-8")
    qa_path = tmp_path / "qa" / "tests" / "test_bad.py"
    qa_path.parent.mkdir(parents=True)
    qa_path.write_text("from nexus._core.geometry import Rect\n", encoding="utf-8")

    assert web_static_rules.check_web_static_rules(tmp_path) == []


def test_rejects_examples_imports_in_formal_tests(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    qa_path = tmp_path / "qa" / "tests" / "contracts" / "test_demo.py"
    qa_path.parent.mkdir(parents=True)
    qa_path.write_text("from examples.panel import _drawing\nfrom . import examples\n", encoding="utf-8")

    violations = web_static_rules.check_web_static_rules(tmp_path)

    assert [(violation.path, violation.line, violation.message) for violation in violations] == [
        (
            Path("qa/tests/contracts/test_demo.py"),
            1,
            "正式 QA 不测试 examples 行为；请把可复用覆盖迁移到 nexus_web 测试。",
        ),
        (
            Path("qa/tests/contracts/test_demo.py"),
            2,
            "正式 QA 不测试 examples 行为；请把可复用覆盖迁移到 nexus_web 测试。",
        ),
    ]


def test_rejects_dynamic_examples_imports_in_formal_tests(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    qa_path = tmp_path / "qa" / "tests" / "runtime" / "test_demo.py"
    qa_path.parent.mkdir(parents=True)
    qa_path.write_text(
        "import importlib\nlogic = importlib.import_module('examples.demos.texture_studio.logic')\n",
        encoding="utf-8",
    )

    violations = web_static_rules.check_web_static_rules(tmp_path)

    assert [(violation.path, violation.line, violation.message) for violation in violations] == [
        (
            Path("qa/tests/runtime/test_demo.py"),
            2,
            "正式 QA 不测试 examples 行为；请把可复用覆盖迁移到 nexus_web 测试。",
        )
    ]


def test_rejects_aliased_dynamic_examples_imports_in_formal_tests(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    qa_path = tmp_path / "qa" / "tests" / "runtime" / "test_demo.py"
    qa_path.parent.mkdir(parents=True)
    qa_path.write_text(
        "from importlib import import_module as load_module\n"
        "from pytest import importorskip as maybe_import\n"
        "panel = load_module(name='examples.panel')\n"
        "maybe_import(modname='examples.demos.texture_studio.logic')\n",
        encoding="utf-8",
    )

    violations = web_static_rules.check_web_static_rules(tmp_path)

    assert [(violation.path, violation.line, violation.message) for violation in violations] == [
        (
            Path("qa/tests/runtime/test_demo.py"),
            3,
            "正式 QA 不测试 examples 行为；请把可复用覆盖迁移到 nexus_web 测试。",
        ),
        (
            Path("qa/tests/runtime/test_demo.py"),
            4,
            "正式 QA 不测试 examples 行为；请把可复用覆盖迁移到 nexus_web 测试。",
        ),
    ]


def test_rejects_examples_internal_paths_in_formal_tests(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    qa_path = tmp_path / "qa" / "tests" / "packaging" / "test_demo.py"
    qa_path.parent.mkdir(parents=True)
    qa_path.write_text(
        "from pathlib import Path\nDEMO_ROOT = Path('examples') / 'demos' / 'normal_map'\n",
        encoding="utf-8",
    )

    violations = web_static_rules.check_web_static_rules(tmp_path)

    assert [(violation.path, violation.line, violation.message) for violation in violations] == [
        (
            Path("qa/tests/packaging/test_demo.py"),
            2,
            "正式 QA 不能直接检查 examples 内部工具路径；只保留 examples 边界规则测试。",
        )
    ]


def test_rejects_examples_root_paths_in_formal_tests(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    qa_path = tmp_path / "qa" / "tests" / "contracts" / "test_demo.py"
    qa_path.parent.mkdir(parents=True)
    qa_path.write_text(
        "from pathlib import Path\nEXAMPLES_ROOT = Path('examples')\n",
        encoding="utf-8",
    )

    violations = web_static_rules.check_web_static_rules(tmp_path)

    assert [(violation.path, violation.line, violation.message) for violation in violations] == [
        (
            Path("qa/tests/contracts/test_demo.py"),
            2,
            "正式 QA 不能直接检查 examples 内部工具路径；只保留 examples 边界规则测试。",
        )
    ]


def test_static_scan_uses_stable_docs_allowlist(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    product_path = tmp_path / "nexus_web" / "runtime" / "ok.py"
    product_path.parent.mkdir(parents=True)
    product_path.write_text("VALUE = 1\n", encoding="utf-8")
    docs_readme = tmp_path / "docs" / "README.md"
    docs_readme.parent.mkdir(parents=True)
    old_key = "nexus." + "web.runtime"
    docs_readme.write_text(f"Do not document {old_key} as current state.\n", encoding="utf-8")
    boundary_doc = tmp_path / "docs" / "zh" / "入口边界.md"
    boundary_doc.parent.mkdir(parents=True)
    boundary_doc.write_text(f"Do not document {old_key} as current state.\n", encoding="utf-8")
    draft_doc = tmp_path / "docs" / "draft.md"
    draft_doc.write_text(f"Draft notes mention {old_key}.\n", encoding="utf-8")

    violations = web_static_rules.check_web_static_rules(tmp_path)

    assert [(violation.path, violation.message) for violation in violations] == [
        (Path("docs/README.md"), f"不能使用旧共享 key：{old_key}。"),
        (Path("docs/zh/入口边界.md"), f"不能使用旧共享 key：{old_key}。"),
    ]


def test_rejects_tracked_cef_paths(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    cef_readme = tmp_path / "CEF" / "README.md"
    cef_readme.parent.mkdir()
    cef_readme.write_text("tracked runtime payload\n", encoding="utf-8")
    subprocess.run(("git", "add", "-f", "CEF/README.md"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)

    violations = web_static_rules._check_tracked_cef_paths(tmp_path)

    assert [violation.message for violation in violations] == ["CEF 运行材料不能进入 Git。"]
    assert violations[0].path == Path("CEF/README.md")


def test_rejects_tracked_samples_paths(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    sample_placeholder = tmp_path / "samples" / ".gitkeep"
    sample_placeholder.parent.mkdir()
    sample_placeholder.write_text("", encoding="utf-8")
    subprocess.run(("git", "add", "-f", "samples/.gitkeep"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)

    violations = web_static_rules._check_forbidden_tracked_paths(tmp_path)

    assert [violation.message for violation in violations] == [
        "根目录不保留 samples；展示、教学和维护内容统一归 examples。"
    ]
    assert violations[0].path == Path("samples/.gitkeep")


def test_rejects_tracked_examples_tests(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    examples_test = tmp_path / "qa" / "tests" / "examples" / "test_demo.py"
    examples_test.parent.mkdir(parents=True)
    examples_test.write_text("def test_demo():\n    pass\n", encoding="utf-8")
    subprocess.run(
        ("git", "add", "-f", "qa/tests/examples/test_demo.py"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL
    )

    violations = web_static_rules._check_forbidden_tracked_paths(tmp_path)

    assert [violation.message for violation in violations] == [
        "qa/tests 不保留 examples 测试；examples 只做手工开发验证。"
    ]
    assert violations[0].path == Path("qa/tests/examples/test_demo.py")


def test_allows_tracked_native_bridge_bundle_paths(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    allowed_paths = (
        "nexus_web/bundles/macos/arm64/bridge.json",
        "nexus_web/bundles/macos/arm64/bridge.build-proof.json",
        "nexus_web/bundles/macos/arm64/libnexus_web_bridge_macos_arm64.dylib",
        "nexus_web/bundles/windows/x64/bridge.json",
        "nexus_web/bundles/windows/x64/bridge.build-proof.json",
        "nexus_web/bundles/windows/x64/nexus_web_bridge_windows_x64.dll",
    )
    for relative in allowed_paths:
        bundle_file = tmp_path / relative
        bundle_file.parent.mkdir(parents=True, exist_ok=True)
        bundle_file.write_bytes(b"tracked native bridge test artifact")
        subprocess.run(("git", "add", "-f", relative), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)

    violations = web_static_rules._check_forbidden_tracked_paths(tmp_path)

    assert violations == []
    assert web_static_rules._check_forbidden_tracked_runtime_artifacts(tmp_path) == []


def test_rejects_tracked_unapproved_native_bundle_paths(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    bundle_file = tmp_path / "nexus_web" / "bundles" / "macos" / "arm64" / "helper" / "Info.plist"
    bundle_file.parent.mkdir(parents=True)
    bundle_file.write_text("helper runtime payload\n", encoding="utf-8")
    subprocess.run(
        ("git", "add", "-f", "nexus_web/bundles/macos/arm64/helper/Info.plist"),
        cwd=tmp_path,
        check=True,
        stdout=subprocess.DEVNULL,
    )

    violations = web_static_rules._check_forbidden_tracked_paths(tmp_path)

    assert [violation.message for violation in violations] == [
        "nexus_web/bundles 只允许跟踪原生桥接清单、桥接库和构建证明。"
    ]
    assert violations[0].path == Path("nexus_web/bundles/macos/arm64/helper/Info.plist")


def test_rejects_tracked_runtime_zip_payload(tmp_path: Path) -> None:
    subprocess.run(("git", "init"), cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    zip_file = tmp_path / "nexus_web" / "bundles" / "windows" / "x64" / "runtime.zip"
    zip_file.parent.mkdir(parents=True)
    zip_file.write_bytes(b"runtime payload")
    subprocess.run(
        ("git", "add", "-f", "nexus_web/bundles/windows/x64/runtime.zip"),
        cwd=tmp_path,
        check=True,
        stdout=subprocess.DEVNULL,
    )

    violations = web_static_rules._check_forbidden_tracked_runtime_artifacts(tmp_path)

    assert [violation.message for violation in violations] == ["运行材料、压缩包或构建副产物不能进入 Git。"]
    assert violations[0].path == Path("nexus_web/bundles/windows/x64/runtime.zip")


def test_rejects_old_runtime_identity_tokens_in_helper_sources(tmp_path: Path) -> None:
    source_path = tmp_path / "nexus_web" / "cef" / "helper_src" / "macos" / "probe_app.cc"
    source_path.parent.mkdir(parents=True)
    old_bridge = "nexus" + "Web" + "Surface" + "PostMessage"
    source_path.write_text(f'auto bridge = "{old_bridge}";\n', encoding="utf-8")

    violations = web_static_rules._check_runtime_identity_tokens(tmp_path)

    assert [violation.message for violation in violations] == [f"旧 Web 运行身份不能进入正式路径：{old_bridge}。"]
    assert violations[0].path == Path("nexus_web/cef/helper_src/macos/probe_app.cc")


def test_rejects_old_runtime_identity_tokens_in_c_and_cpp_sources(tmp_path: Path) -> None:
    cpp_path = tmp_path / "nexus_web" / "cef" / "helper_src" / "windows" / "runtime.cpp"
    c_path = tmp_path / "nexus_web" / "native" / "src" / "windows" / "bridge.c"
    cpp_path.parent.mkdir(parents=True)
    c_path.parent.mkdir(parents=True)
    old_bridge = "nexus" + "Web" + "Surface" + "PostMessage"
    old_identity = "NEXUSUI" + "_" + "WEB" + "SURFACE"
    cpp_path.write_text(f'auto bridge = "{old_bridge}";\n', encoding="utf-8")
    c_path.write_text(f'const char *identity = "{old_identity}";\n', encoding="utf-8")

    violations = web_static_rules._check_runtime_identity_tokens(tmp_path)
    observed = sorted((violation.path, violation.message) for violation in violations)

    assert observed == [
        (Path("nexus_web/cef/helper_src/windows/runtime.cpp"), f"旧 Web 运行身份不能进入正式路径：{old_bridge}。"),
        (Path("nexus_web/native/src/windows/bridge.c"), f"旧 Web 运行身份不能进入正式路径：{old_identity}。"),
    ]


def test_rejects_split_legacy_user_directory_identity(tmp_path: Path) -> None:
    source_path = tmp_path / "nexus_web" / "native" / "symbols" / "cache.py"
    source_path.parent.mkdir(parents=True)
    left = "Nexus" + "UI"
    right = "Web" + "Surface"
    source_path.write_text(f'CACHE = Path.home() / "{left}" / "{right}"\n', encoding="utf-8")

    violations = web_static_rules._check_runtime_identity_tokens(tmp_path)

    assert [violation.message for violation in violations] == [f"旧 Web 运行身份不能拆分写入正式路径：{left}/{right}。"]
    assert violations[0].path == Path("nexus_web/native/symbols/cache.py")


def test_rejects_old_runtime_identity_tokens_in_bridge_metadata(tmp_path: Path) -> None:
    metadata_path = tmp_path / "nexus_web" / "bundles" / "windows" / "x64" / "bridge.json"
    metadata_path.parent.mkdir(parents=True)
    old_identity = "NEXUSUI" + "_" + "WEB" + "SURFACE"
    metadata_path.write_text(f'{{"runtime": "{old_identity}"}}\n', encoding="utf-8")

    violations = web_static_rules._check_runtime_identity_tokens(tmp_path)

    assert [violation.message for violation in violations] == [f"旧 Web 运行身份不能进入正式路径：{old_identity}。"]
    assert violations[0].path == Path("nexus_web/bundles/windows/x64/bridge.json")


def test_runtime_package_check_does_not_compute_content_fingerprint() -> None:
    repo_root = REPO_ROOT
    assert not (repo_root / "nexus_web" / "runtime" / "availability" / "package_fingerprint.py").exists()
    assert not (repo_root / "nexus_web" / "runtime" / "availability" / "package" / "fingerprint.py").exists()
    source = (repo_root / "nexus_web" / "runtime" / "availability" / "package" / "discovery.py").read_text(
        encoding="utf-8"
    )

    assert "from .package_fingerprint import runtime_package_fingerprint" not in source
    assert "from .fingerprint import runtime_package_fingerprint" not in source
    assert "runtime_package_fingerprint(" not in source


def _imports_hashlib(tree: ast.AST) -> bool:
    """Report any import that pulls in a content-hashing facility.

    A plain ``"import hashlib" in source`` substring check is trivially bypassed
    by ``from hashlib import sha256``, ``import hashlib as h``, or the C
    accelerator ``import _hashlib``. Walking the AST catches every import form.
    """

    hashing_modules = {"hashlib", "_hashlib"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in hashing_modules:
                    return True
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.split(".", 1)[0] in hashing_modules:
                return True
    return False


def _reads_file_bytes(tree: ast.AST) -> bool:
    """Report any ``<expr>.read_bytes()`` call.

    Hashing a CEF/helper/native payload at runtime means first slurping the file
    into memory; ``Path.read_bytes()`` is the idiom these hot paths must avoid.
    Flagging the read itself is stricter than pinning one specific receiver name,
    so renaming the variable cannot slip a content read past the gate.
    """

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "read_bytes"
            and not node.args
        ):
            return True
    return False


def _hashes_file_contents(source: str, *, filename: str) -> bool:
    """Report code that could hash file contents at runtime.

    True only when the module both imports a hashing facility *and* reads a file
    into bytes; either alone is allowed (e.g. hashing an in-memory constant, or
    reading bytes for a non-hashing reason).
    """

    tree = ast.parse(source, filename=filename)
    return _imports_hashlib(tree) and _reads_file_bytes(tree)


def test_ast_hash_helpers_catch_import_bypasses() -> None:
    # Every import form that the old substring check missed must be caught.
    for source in (
        "import hashlib\n",
        "import hashlib as h\n",
        "from hashlib import sha256\n",
        "from hashlib import sha256 as digest\n",
        "import _hashlib\n",
        "import _hashlib as fast\n",
    ):
        assert _imports_hashlib(ast.parse(source)), source

    # Unrelated imports and non-hashing code stay clear.
    assert not _imports_hashlib(ast.parse("import json\nfrom pathlib import Path\n"))
    assert not _reads_file_bytes(ast.parse("data = path.read_text()\n"))

    # The combined check fires only when a hash import and a byte read coexist.
    assert _hashes_file_contents(
        "from hashlib import sha256\nsha256(path.read_bytes())\n",
        filename="probe.py",
    )
    assert not _hashes_file_contents("import hashlib\nx = 1\n", filename="probe.py")
    assert not _hashes_file_contents("blob = path.read_bytes()\n", filename="probe.py")


def test_native_bridge_loader_does_not_hash_bridge_binary_at_runtime() -> None:
    repo_root = REPO_ROOT
    loader = repo_root / "nexus_web" / "native" / "loader.py"
    source = loader.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(loader))

    assert not _imports_hashlib(tree)
    assert not _reads_file_bytes(tree)


def test_windows_symbol_cache_does_not_hash_tool_file_contents() -> None:
    repo_root = REPO_ROOT
    symbol_package = repo_root / "nexus_web" / "native" / "symbols"
    # Cover the symbol-cache modules plus the bundled blender_pdb_resolver tool
    # scripts; exclude contract.py (hashes only the in-memory TARGET_SET, not
    # file contents) and payload.py (no file IO). Globbing only symbols/*.py used
    # to miss the resolver tool dir, which is exactly where a content hash could
    # creep back in.
    excluded = {"contract.py", "payload.py"}
    source_paths = sorted(
        path
        for path in (*symbol_package.glob("*.py"), *symbol_package.glob("blender_pdb_resolver/*.py"))
        if path.name not in excluded
    )
    assert source_paths
    assert any(path.parent.name == "blender_pdb_resolver" for path in source_paths), (
        "the blender_pdb_resolver tool scripts must be in scope"
    )

    for path in source_paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        assert not _imports_hashlib(tree), path
        assert not _reads_file_bytes(tree), path


def test_rejects_dynamic_core_import_via_keyword_arg() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "import importlib\nmod = importlib.import_module(name='nexus.core')\n",
    )

    assert [violation.message for violation in violations] == ["新增 Core 动态导入：nexus.core。"]


def test_rejects_broad_except_via_builtins_attribute() -> None:
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "import builtins\ntry:\n    work()\nexcept builtins.Exception:\n    pass\n",
    )

    assert [violation.message for violation in violations] == [
        "正式 Web 代码不能用宽 except（Exception/BaseException/裸 except），要捕获具体异常或走统一错误通道。"
    ]


def test_allows_specific_attribute_exception_from_other_module() -> None:
    # A custom exception that merely shares the name is specific, not broad: the
    # attribute prefix must resolve to ``builtins`` to count as a broad except.
    violations = _violations_for_source(
        "nexus_web/runtime/manager.py",
        "import mymod\ntry:\n    work()\nexcept mymod.Exception:\n    pass\n",
    )

    assert violations == []


def test_rejects_normal_map_mesh_importer_normal_rebuild(tmp_path: Path) -> None:
    importer = tmp_path / web_static_rules._MESH_IMPORTER_RULE_FILES[0]
    importer.parent.mkdir(parents=True)
    importer.write_text("geometry.computeVertexNormals();\n", encoding="utf-8")

    violations = web_static_rules._check_mesh_importer_rules(tmp_path)

    assert violations == [
        StaticViolation(
            Path(web_static_rules._MESH_IMPORTER_RULE_FILES[0]),
            1,
            "网格导入器必须使用 Blender 导出的法线，不能在网页侧重新算法线。",
        )
    ]
