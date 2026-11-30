from __future__ import annotations

import ast
import threading

from nexus_web.contracts.thread_affinity import (
    WebThreadAffinityError,
    assert_main_thread,
    is_main_thread,
)
from qa.tests._paths import REPO_ROOT

# WebRuntime lives at a fixed location in the repo; read its source straight from
# the filesystem rather than through inspect.getsource(WebRuntime). The latter
# resolves the class via sys.modules[...].__file__, which the full test suite can
# invalidate (the packaging closure check reimports nexus_web under zipimport),
# leaving the class looking "built-in". Reading the file is import-state-proof.
_MANAGER_SOURCE = REPO_ROOT / "nexus_web" / "runtime" / "manager.py"

# WebRuntime public methods that legitimately run without the main-thread guard:
# `create` is a construction factory and `info` reads only immutable identity.
# Every other public method mutates or reads confined session/native state and
# must guard.
_EXEMPT_METHODS = frozenset({"create", "info"})


def test_assert_main_thread_passes_on_main_thread() -> None:
    assert is_main_thread()
    assert_main_thread("WebRuntime", "create_session")  # must not raise


def test_assert_main_thread_raises_off_thread() -> None:
    captured: list[WebThreadAffinityError] = []

    def worker() -> None:
        try:
            assert_main_thread("WebRuntime", "create_session")
        except WebThreadAffinityError as exc:
            captured.append(exc)

    thread = threading.Thread(target=worker, name="web-test-worker")
    thread.start()
    thread.join()

    assert len(captured) == 1
    error = captured[0]
    assert error.component == "WebRuntime"
    assert error.operation == "create_session"
    assert "web-test-worker" in str(error)


def _public_webruntime_methods() -> dict[str, ast.FunctionDef]:
    assert _MANAGER_SOURCE.exists(), f"manager.py not found at {_MANAGER_SOURCE}"
    tree = ast.parse(_MANAGER_SOURCE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "WebRuntime":
            return {
                item.name: item
                for item in node.body
                if isinstance(item, ast.FunctionDef) and not item.name.startswith("_")
            }
    raise AssertionError("WebRuntime class not found in manager.py")


def _calls_assert_main_thread(node: ast.FunctionDef) -> bool:
    # Require the guard as a direct top-level statement of the method body, not
    # merely present somewhere reachable by ast.walk (a nested closure or an
    # `if False:` block), so a guard that cannot run on the call path does not
    # count as protection.
    return any(
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and isinstance(stmt.value.func, ast.Name)
        and stmt.value.func.id == "assert_main_thread"
        for stmt in node.body
    )


def test_every_public_webruntime_method_is_classified() -> None:
    methods = _public_webruntime_methods()
    guarded = {name for name, node in methods.items() if _calls_assert_main_thread(node)}
    exempt = set(methods) - guarded
    # A newly added public method must land in exactly one bucket: it either
    # guards the main-thread invariant, or it is consciously added to
    # _EXEMPT_METHODS with a documented reason. This fails loudly otherwise.
    assert exempt == _EXEMPT_METHODS


def test_guarded_methods_keep_their_assertion() -> None:
    methods = _public_webruntime_methods()
    for name, node in methods.items():
        if name in _EXEMPT_METHODS:
            continue
        assert _calls_assert_main_thread(node), f"{name} lost its assert_main_thread guard"
