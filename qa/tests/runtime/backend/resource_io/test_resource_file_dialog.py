# pyright: reportUnusedFunction=false

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from nexus_web.backend import environment as backend_environment
from nexus_web.backend.resource_io import file_dialog as dialog_module


@pytest.fixture(autouse=True)
def _reset_dialog_module_state() -> Iterator[None]:
    dialog_module._installed_dialog_classes = None
    dialog_module._pending_dialog_callbacks.clear()
    yield
    dialog_module._installed_dialog_classes = None
    dialog_module._pending_dialog_callbacks.clear()


def _fake_string_property(**kwargs: object) -> tuple[str, dict[str, object]]:
    return ("string", dict(kwargs))


def _fake_bool_property(**kwargs: object) -> tuple[str, dict[str, object]]:
    return ("bool", dict(kwargs))


def _fake_collection_property(**kwargs: object) -> tuple[str, dict[str, object]]:
    return ("collection", dict(kwargs))


class _FakeFileListElement:
    pass


class _FakeOperatorBase:
    pass


def _fake_parts() -> dialog_module._DialogRegistrationParts:
    return dialog_module._DialogRegistrationParts(
        operator_base=_FakeOperatorBase,
        bool_property=_fake_bool_property,
        string_property=_fake_string_property,
        collection_property=_fake_collection_property,
        file_list_element=_FakeFileListElement,
    )


# ---------------------------------------------------------------------------
# Pure logic: path combination helpers.
# ---------------------------------------------------------------------------


def test_combine_directory_file_names_joins_paths() -> None:
    result = dialog_module._combine_directory_file_names("/tmp/pics", ["a.png", "b.png"])

    assert result == (str(Path("/tmp/pics/a.png")), str(Path("/tmp/pics/b.png")))


def test_combine_directory_file_names_empty_when_missing_inputs() -> None:
    assert dialog_module._combine_directory_file_names("", ["a.png"]) == ()
    assert dialog_module._combine_directory_file_names("/tmp/pics", []) == ()


def test_collection_item_names_reads_names_and_skips_blank() -> None:
    items = (SimpleNamespace(name="a.png"), SimpleNamespace(name=""), SimpleNamespace(name="b.png"))

    assert dialog_module._collection_item_names(items) == ("a.png", "b.png")


def test_collection_item_names_handles_none() -> None:
    assert dialog_module._collection_item_names(None) == ()


# ---------------------------------------------------------------------------
# Dynamic operator class shape (mirrors test_external_file_drop.py's
# operator-properties-match-contract test).
# ---------------------------------------------------------------------------


def test_make_dialog_operator_class_pick_file_shape() -> None:
    operator_class = dialog_module._make_dialog_operator_class(_fake_parts(), dialog_module._PICK_FILE_SPEC)

    assert operator_class.bl_idname == "nexus_web.resource_pick_file"  # type: ignore[attr-defined]
    assert operator_class.bl_options == {"INTERNAL"}  # type: ignore[attr-defined]
    assert operator_class.__annotations__ == {
        "operation_id": ("string", {"options": {"HIDDEN", "SKIP_SAVE"}}),
        "filepath": ("string", {"subtype": "FILE_PATH"}),
        "filter_glob": ("string", {"options": {"HIDDEN"}}),
    }


def test_make_dialog_operator_class_pick_files_shape() -> None:
    operator_class = dialog_module._make_dialog_operator_class(_fake_parts(), dialog_module._PICK_FILES_SPEC)

    assert operator_class.bl_idname == "nexus_web.resource_pick_files"  # type: ignore[attr-defined]
    assert operator_class.bl_options == {"INTERNAL"}  # type: ignore[attr-defined]
    assert operator_class.__annotations__ == {
        "operation_id": ("string", {"options": {"HIDDEN", "SKIP_SAVE"}}),
        "directory": ("string", {"subtype": "DIR_PATH"}),
        "files": ("collection", {"type": _FakeFileListElement, "options": {"HIDDEN", "SKIP_SAVE"}}),
        "filter_glob": ("string", {"options": {"HIDDEN"}}),
    }


def test_make_dialog_operator_class_pick_directory_shape() -> None:
    operator_class = dialog_module._make_dialog_operator_class(_fake_parts(), dialog_module._PICK_DIRECTORY_SPEC)

    assert operator_class.bl_idname == "nexus_web.resource_pick_directory"  # type: ignore[attr-defined]
    assert operator_class.__annotations__ == {
        "operation_id": ("string", {"options": {"HIDDEN", "SKIP_SAVE"}}),
        "directory": ("string", {"subtype": "DIR_PATH"}),
    }


def test_make_dialog_operator_class_save_file_shape() -> None:
    operator_class = dialog_module._make_dialog_operator_class(_fake_parts(), dialog_module._SAVE_FILE_SPEC)

    assert operator_class.bl_idname == "nexus_web.resource_save_file"  # type: ignore[attr-defined]
    assert operator_class.__annotations__ == {
        "operation_id": ("string", {"options": {"HIDDEN", "SKIP_SAVE"}}),
        "check_existing": ("bool", {"default": True, "options": {"HIDDEN", "SKIP_SAVE"}}),
        "filepath": ("string", {"subtype": "FILE_PATH"}),
        "filter_glob": ("string", {"options": {"HIDDEN"}}),
    }


# ---------------------------------------------------------------------------
# _operator_selected_paths per dialog kind.
# ---------------------------------------------------------------------------


def test_operator_selected_paths_pick_file_returns_only_files(tmp_path: Path) -> None:
    sample_file = tmp_path / "sample.png"
    sample_file.write_bytes(b"png")

    assert dialog_module._operator_selected_paths(
        SimpleNamespace(filepath=str(sample_file)), spec=dialog_module._PICK_FILE_SPEC
    ) == (str(sample_file),)
    assert dialog_module._operator_selected_paths(
        SimpleNamespace(filepath=r"C:\pics\sample.png"), spec=dialog_module._PICK_FILE_SPEC
    ) == (r"C:\pics\sample.png",)
    assert dialog_module._operator_selected_paths(
        SimpleNamespace(filepath="C:/pics/sample.png"), spec=dialog_module._PICK_FILE_SPEC
    ) == ("C:/pics/sample.png",)
    assert dialog_module._operator_selected_paths(
        SimpleNamespace(filepath=r"\\server\share\sample.png"), spec=dialog_module._PICK_FILE_SPEC
    ) == (r"\\server\share\sample.png",)

    for non_file in (
        "",
        "/",
        "\\",
        "/tmp/pics/",
        r"C:\pics\\",
        r"C:\pics" + "\\",
        "C:\\",
        "C:/",
        "C:",
        r"\\server\share",
        ".",
        "..",
        "/tmp/pics/..",
        str(tmp_path),
    ):
        assert (
            dialog_module._operator_selected_paths(
                SimpleNamespace(filepath=non_file), spec=dialog_module._PICK_FILE_SPEC
            )
            == ()
        ), f"expected empty selection for non-file path {non_file!r}"


def test_initial_single_file_path_handles_posix_and_windows_directories(tmp_path: Path) -> None:
    sample_file = tmp_path / "nested.txt"
    sample_file.write_text("hi", encoding="utf-8")

    assert dialog_module._initial_single_file_path(None) == ""
    assert dialog_module._initial_single_file_path("") == ""
    assert dialog_module._initial_single_file_path("/") == "/"
    assert dialog_module._initial_single_file_path("/tmp/pics") == "/tmp/pics/"
    assert dialog_module._initial_single_file_path("/tmp/pics/") == "/tmp/pics/"
    assert dialog_module._initial_single_file_path("C:") == "C:\\"
    assert dialog_module._initial_single_file_path("C:\\") == "C:\\"
    assert dialog_module._initial_single_file_path("C:/") == "C:/"
    assert dialog_module._initial_single_file_path(r"C:\pics") == "C:\\pics\\"
    assert dialog_module._initial_single_file_path("C:\\pics\\") == "C:\\pics\\"
    assert dialog_module._initial_single_file_path("C:/pics") == "C:/pics/"
    assert dialog_module._initial_single_file_path(r"\\server\share") == "\\\\server\\share\\"
    assert dialog_module._initial_single_file_path(str(sample_file)) == f"{tmp_path}{os.sep}"
    assert dialog_module._initial_single_file_path("/tmp/bad\x00path") == "/tmp/bad\x00path/"


def test_operator_selected_paths_pick_files_combines_directory_and_files() -> None:
    operator = SimpleNamespace(directory="/tmp/pics", files=(SimpleNamespace(name="a.png"),))

    paths = dialog_module._operator_selected_paths(operator, spec=dialog_module._PICK_FILES_SPEC)

    assert paths == (str(Path("/tmp/pics/a.png")),)


def test_operator_selected_paths_pick_directory_returns_directory() -> None:
    operator = SimpleNamespace(directory="/tmp/pics")

    paths = dialog_module._operator_selected_paths(operator, spec=dialog_module._PICK_DIRECTORY_SPEC)

    assert paths == ("/tmp/pics",)


def test_operator_selected_paths_save_file_returns_filepath() -> None:
    operator = SimpleNamespace(filepath="/tmp/pics/out.png")

    paths = dialog_module._operator_selected_paths(operator, spec=dialog_module._SAVE_FILE_SPEC)

    assert paths == ("/tmp/pics/out.png",)


def test_operator_selected_paths_empty_when_field_missing() -> None:
    operator = SimpleNamespace(directory="")

    assert dialog_module._operator_selected_paths(operator, spec=dialog_module._PICK_DIRECTORY_SPEC) == ()


# ---------------------------------------------------------------------------
# One-shot callback completion.
# ---------------------------------------------------------------------------


def test_finish_dialog_operator_completes_once_with_selected_paths() -> None:
    calls: list[tuple[str, ...] | None] = []
    dialog_module._pending_dialog_callbacks["op-1"] = calls.append
    operator = SimpleNamespace(operation_id="op-1", directory="/tmp/pics", files=(SimpleNamespace(name="a.png"),))

    assert dialog_module._finish_dialog_operator(operator, spec=dialog_module._PICK_FILES_SPEC) == {"FINISHED"}
    assert calls == [(str(Path("/tmp/pics/a.png")),)]
    assert "op-1" not in dialog_module._pending_dialog_callbacks

    dialog_module._finish_dialog_operator(operator, spec=dialog_module._PICK_FILES_SPEC)
    assert len(calls) == 1


def test_finish_dialog_operator_skips_missing_operation_id() -> None:
    calls: list[tuple[str, ...] | None] = []
    dialog_module._pending_dialog_callbacks["op-1"] = calls.append

    assert dialog_module._finish_dialog_operator(
        SimpleNamespace(operation_id="", directory="/tmp/pics", files=()),
        spec=dialog_module._PICK_FILES_SPEC,
    ) == {"FINISHED"}
    assert calls == []


def test_cancel_dialog_operator_completes_once_with_cancel() -> None:
    calls: list[tuple[str, ...] | None] = []
    dialog_module._pending_dialog_callbacks["op-2"] = calls.append
    operator = SimpleNamespace(operation_id="op-2")

    dialog_module._cancel_dialog_operator(operator)
    dialog_module._cancel_dialog_operator(operator)

    assert calls == [None]
    assert "op-2" not in dialog_module._pending_dialog_callbacks


# ---------------------------------------------------------------------------
# Registration rollback.
# ---------------------------------------------------------------------------


def test_register_dialog_classes_rolls_back_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    registration_attempts: list[type[object]] = []
    registered: set[type[object]] = set()
    unregistration_attempts: list[type[object]] = []

    class First:
        pass

    class Second:
        pass

    def fake_register(cls: type[object]) -> None:
        registration_attempts.append(cls)
        if cls is Second:
            raise RuntimeError("boom")
        registered.add(cls)

    def fake_unregister(cls: type[object]) -> None:
        unregistration_attempts.append(cls)
        if cls not in registered:
            raise RuntimeError("class is not registered")
        registered.remove(cls)

    monkeypatch.setattr(dialog_module, "register_blender_class", fake_register)
    monkeypatch.setattr(dialog_module, "unregister_blender_class", fake_unregister)
    monkeypatch.setattr(dialog_module, "is_blender_class_registered", registered.__contains__)

    with pytest.raises(RuntimeError, match="boom"):
        dialog_module._register_dialog_classes((First, Second))

    assert registration_attempts == [First, Second]
    assert unregistration_attempts == [Second, First]
    assert registered == set()


def test_register_dialog_classes_retains_failed_rollback_class_for_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unregistration_attempts: list[type[object]] = []
    registered: set[type[object]] = set()

    class First:
        pass

    class Second:
        pass

    def fake_register(cls: type[object]) -> None:
        if cls is Second:
            raise RuntimeError("register failed")
        registered.add(cls)

    def fake_unregister(cls: type[object]) -> None:
        unregistration_attempts.append(cls)
        if cls not in registered:
            raise RuntimeError("class is not registered")
        if cls is First and unregistration_attempts.count(First) == 1:
            raise RuntimeError("rollback failed")
        registered.remove(cls)

    monkeypatch.setattr(dialog_module, "register_blender_class", fake_register)
    monkeypatch.setattr(dialog_module, "unregister_blender_class", fake_unregister)
    monkeypatch.setattr(dialog_module, "is_blender_class_registered", registered.__contains__)

    with pytest.raises(RuntimeError, match="register failed"):
        dialog_module._register_dialog_classes((First, Second))

    assert dialog_module._installed_dialog_classes == (First,)

    dialog_module.uninstall_resource_file_dialog()

    assert unregistration_attempts == [Second, First, First]
    assert dialog_module._installed_dialog_classes is None


def test_unregister_dialog_classes_continues_and_retains_only_failed_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts: list[type[object]] = []

    class First:
        pass

    class Second:
        pass

    class Third:
        pass

    dialog_module._installed_dialog_classes = (First, Second, Third)

    def fake_unregister(cls: type[object]) -> None:
        attempts.append(cls)
        if cls is Second:
            raise RuntimeError("second cleanup failed")

    monkeypatch.setattr(dialog_module, "unregister_blender_class", fake_unregister)

    with pytest.raises(RuntimeError, match="second cleanup failed"):
        dialog_module.uninstall_resource_file_dialog()

    assert attempts == [Third, Second, First]
    remaining_classes = dialog_module._installed_dialog_classes
    assert remaining_classes is not None
    assert [operator_class.__name__ for operator_class in remaining_classes] == ["Second"]

    def unregister_remaining(_cls: type[object]) -> None:
        return None

    monkeypatch.setattr(dialog_module, "unregister_blender_class", unregister_remaining)
    dialog_module.uninstall_resource_file_dialog()

    assert dialog_module._installed_dialog_classes is None


# ---------------------------------------------------------------------------
# Invoke-context / operator-result pure helpers.
# ---------------------------------------------------------------------------


def test_dialog_invoke_context_ready() -> None:
    assert dialog_module._dialog_invoke_context_ready(SimpleNamespace(window=object(), window_manager=object())) is True
    assert dialog_module._dialog_invoke_context_ready(SimpleNamespace(window=None, window_manager=object())) is False
    assert dialog_module._dialog_invoke_context_ready(SimpleNamespace(window=object(), window_manager=None)) is False


def test_operator_poll_context_missing_window() -> None:
    assert dialog_module._operator_poll_context_missing_window(RuntimeError("poll() failed, context.window is None"))
    assert not dialog_module._operator_poll_context_missing_window(RuntimeError("some other failure"))


def test_operator_result_contains() -> None:
    assert dialog_module._operator_result_contains({"RUNNING_MODAL"}, "RUNNING_MODAL") is True
    assert dialog_module._operator_result_contains({"CANCELLED"}, "RUNNING_MODAL") is False
    assert dialog_module._operator_result_contains(None, "RUNNING_MODAL") is False


# ---------------------------------------------------------------------------
# invoke_pick_files / invoke_pick_directory / invoke_save_file wiring.
# ---------------------------------------------------------------------------


class _FakeDialogOps:
    def __init__(self, *, result: set[str] | None = None) -> None:
        self.calls: list[dict[str, object]] = []
        self._result = result if result is not None else {"RUNNING_MODAL"}

    def _record(self, operator_name: str, execution_context: str, **kwargs: object) -> set[str]:
        self.calls.append({"operator": operator_name, "execution_context": execution_context, **kwargs})
        return self._result

    def resource_pick_file(self, execution_context: str, **kwargs: object) -> set[str]:
        return self._record("resource_pick_file", execution_context, **kwargs)

    def resource_pick_files(self, execution_context: str, **kwargs: object) -> set[str]:
        return self._record("resource_pick_files", execution_context, **kwargs)

    def resource_pick_directory(self, execution_context: str, **kwargs: object) -> set[str]:
        return self._record("resource_pick_directory", execution_context, **kwargs)

    def resource_save_file(self, execution_context: str, **kwargs: object) -> set[str]:
        return self._record("resource_save_file", execution_context, **kwargs)


def _fake_bpy_module(ops: _FakeDialogOps, *, has_window: bool = True) -> ModuleType:
    module = ModuleType("bpy")
    context = SimpleNamespace(window=object() if has_window else None, window_manager=object())
    module.__dict__["context"] = context
    module.__dict__["ops"] = SimpleNamespace(nexus_web=ops)
    return module


def _ignore_completion(_paths: tuple[str, ...] | None) -> None:
    pass


def test_invoke_pick_files_calls_operator_with_expected_kwargs(monkeypatch: pytest.MonkeyPatch) -> None:
    ops = _FakeDialogOps()
    monkeypatch.setattr(dialog_module, "require_bpy_module", lambda: _fake_bpy_module(ops))

    assert (
        dialog_module.invoke_pick_files(
            operation_id="op-1",
            on_complete=_ignore_completion,
            filter_glob="*.png",
            initial_directory="/tmp/pics",
        )
        is True
    )
    assert ops.calls == [
        {
            "operator": "resource_pick_files",
            "execution_context": "INVOKE_DEFAULT",
            "operation_id": "op-1",
            "directory": "/tmp/pics",
            "filter_glob": "*.png",
        }
    ]


def test_invoke_pick_files_single_select_uses_pick_file_operator(monkeypatch: pytest.MonkeyPatch) -> None:
    ops = _FakeDialogOps()
    monkeypatch.setattr(dialog_module, "require_bpy_module", lambda: _fake_bpy_module(ops))

    assert (
        dialog_module.invoke_pick_files(
            operation_id="op-single-1",
            on_complete=_ignore_completion,
            filter_glob="*.excalidraw",
            initial_directory="/tmp/boards",
            multiple=False,
        )
        is True
    )
    assert (
        dialog_module.invoke_pick_files(
            operation_id="op-single-win",
            on_complete=_ignore_completion,
            filter_glob="*.hdr",
            initial_directory=r"C:\textures",
            multiple=False,
        )
        is True
    )
    assert (
        dialog_module.invoke_pick_files(
            operation_id="op-single-empty-dir",
            on_complete=_ignore_completion,
            filter_glob="*",
            initial_directory=None,
            multiple=False,
        )
        is True
    )
    assert ops.calls == [
        {
            "operator": "resource_pick_file",
            "execution_context": "INVOKE_DEFAULT",
            "operation_id": "op-single-1",
            "filepath": "/tmp/boards/",
            "filter_glob": "*.excalidraw",
        },
        {
            "operator": "resource_pick_file",
            "execution_context": "INVOKE_DEFAULT",
            "operation_id": "op-single-win",
            "filepath": "C:\\textures\\",
            "filter_glob": "*.hdr",
        },
        {
            "operator": "resource_pick_file",
            "execution_context": "INVOKE_DEFAULT",
            "operation_id": "op-single-empty-dir",
            "filepath": "",
            "filter_glob": "*",
        },
    ]


def test_invoke_pick_directory_calls_operator_with_expected_kwargs(monkeypatch: pytest.MonkeyPatch) -> None:
    ops = _FakeDialogOps()
    monkeypatch.setattr(dialog_module, "require_bpy_module", lambda: _fake_bpy_module(ops))

    assert dialog_module.invoke_pick_directory(operation_id="op-2", on_complete=_ignore_completion) is True
    assert ops.calls == [
        {
            "operator": "resource_pick_directory",
            "execution_context": "INVOKE_DEFAULT",
            "operation_id": "op-2",
            "directory": "",
        }
    ]


def test_invoke_save_file_calls_operator_with_expected_kwargs(monkeypatch: pytest.MonkeyPatch) -> None:
    ops = _FakeDialogOps()
    monkeypatch.setattr(dialog_module, "require_bpy_module", lambda: _fake_bpy_module(ops))

    assert (
        dialog_module.invoke_save_file(
            operation_id="op-3",
            on_complete=_ignore_completion,
            filter_glob="*.json",
            initial_filepath="/tmp/out.json",
        )
        is True
    )
    assert ops.calls == [
        {
            "operator": "resource_save_file",
            "execution_context": "INVOKE_DEFAULT",
            "operation_id": "op-3",
            "filepath": "/tmp/out.json",
            "filter_glob": "*.json",
        }
    ]


def test_invoke_dialog_operator_returns_false_without_operation_id(monkeypatch: pytest.MonkeyPatch) -> None:
    ops = _FakeDialogOps()
    monkeypatch.setattr(dialog_module, "require_bpy_module", lambda: _fake_bpy_module(ops))

    assert dialog_module.invoke_pick_files(operation_id="", on_complete=_ignore_completion) is False
    assert ops.calls == []


def test_invoke_dialog_operator_returns_false_when_window_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    ops = _FakeDialogOps()
    monkeypatch.setattr(dialog_module, "require_bpy_module", lambda: _fake_bpy_module(ops, has_window=False))

    assert dialog_module.invoke_pick_files(operation_id="op-1", on_complete=_ignore_completion) is False
    assert ops.calls == []
    assert dialog_module._pending_dialog_callbacks == {}


def test_invoke_dialog_operator_returns_false_when_poll_context_missing_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _RaisingOps:
        def resource_pick_files(self, execution_context: str, **kwargs: object) -> set[str]:
            del execution_context, kwargs
            raise RuntimeError("Operator bpy.ops.nexus_web.resource_pick_files.poll() failed, context.window is None")

    module = ModuleType("bpy")
    module.__dict__["context"] = SimpleNamespace(window=object(), window_manager=object())
    module.__dict__["ops"] = SimpleNamespace(nexus_web=_RaisingOps())
    monkeypatch.setattr(dialog_module, "require_bpy_module", lambda: module)

    assert dialog_module.invoke_pick_files(operation_id="op-1", on_complete=_ignore_completion) is False
    assert dialog_module._pending_dialog_callbacks == {}


def test_invoke_dialog_operator_reraises_unrelated_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class _RaisingOps:
        def resource_pick_files(self, execution_context: str, **kwargs: object) -> set[str]:
            del execution_context, kwargs
            raise RuntimeError("unrelated failure")

    module = ModuleType("bpy")
    module.__dict__["context"] = SimpleNamespace(window=object(), window_manager=object())
    module.__dict__["ops"] = SimpleNamespace(nexus_web=_RaisingOps())
    monkeypatch.setattr(dialog_module, "require_bpy_module", lambda: module)

    with pytest.raises(RuntimeError, match="unrelated failure"):
        dialog_module.invoke_pick_files(operation_id="op-1", on_complete=_ignore_completion)
    assert dialog_module._pending_dialog_callbacks == {}


def test_invoke_dialog_operator_does_not_overwrite_duplicate_operation_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ops = _FakeDialogOps()
    monkeypatch.setattr(dialog_module, "require_bpy_module", lambda: _fake_bpy_module(ops))
    first_calls: list[tuple[str, ...] | None] = []
    second_calls: list[tuple[str, ...] | None] = []

    assert dialog_module.invoke_pick_files(operation_id="op-1", on_complete=first_calls.append) is True
    assert dialog_module.invoke_pick_files(operation_id="op-1", on_complete=second_calls.append) is False
    dialog_module._complete_dialog(operation_id="op-1", paths=("/tmp/a.png",))

    assert first_calls == [("/tmp/a.png",)]
    assert second_calls == []


# ---------------------------------------------------------------------------
# install_resource_file_dialog / uninstall_resource_file_dialog wiring.
# ---------------------------------------------------------------------------


def _fake_registration_bpy_module() -> ModuleType:
    module = ModuleType("bpy")
    module.__dict__["types"] = SimpleNamespace(Operator=_FakeOperatorBase, OperatorFileListElement=_FakeFileListElement)
    module.__dict__["props"] = SimpleNamespace(
        BoolProperty=_fake_bool_property,
        StringProperty=_fake_string_property,
        CollectionProperty=_fake_collection_property,
    )
    module.__dict__["utils"] = SimpleNamespace()
    return module


def test_install_resource_file_dialog_registers_four_classes_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered: list[type[object]] = []
    module = _fake_registration_bpy_module()
    module.utils.register_class = registered.append
    module.utils.unregister_class = lambda cls: None  # pyright: ignore[reportUnknownLambdaType]
    monkeypatch.setattr(dialog_module, "load_bpy_module", lambda: module)
    # register_blender_class()/unregister_blender_class() (in registry.py) go
    # through environment.require_bpy_module() directly, not through this
    # module's own load_bpy_module import, so it needs patching too.
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: module)

    assert dialog_module.install_resource_file_dialog() is True
    assert len(registered) == 4
    assert {getattr(cls, "bl_idname", None) for cls in registered} == {
        "nexus_web.resource_pick_file",
        "nexus_web.resource_pick_files",
        "nexus_web.resource_pick_directory",
        "nexus_web.resource_save_file",
    }

    # Calling install again while already installed is a no-op.
    assert dialog_module.install_resource_file_dialog() is True
    assert len(registered) == 4


def test_install_resource_file_dialog_returns_false_without_bpy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dialog_module, "load_bpy_module", lambda: None)

    assert dialog_module.install_resource_file_dialog() is False


def test_uninstall_resource_file_dialog_unregisters_and_resets_state(monkeypatch: pytest.MonkeyPatch) -> None:
    registered: list[type[object]] = []
    unregistered: list[type[object]] = []
    module = _fake_registration_bpy_module()
    module.utils.register_class = registered.append
    module.utils.unregister_class = unregistered.append
    monkeypatch.setattr(dialog_module, "load_bpy_module", lambda: module)
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: module)
    dialog_module.install_resource_file_dialog()

    dialog_module.uninstall_resource_file_dialog()

    assert list(reversed(unregistered)) == registered
    assert dialog_module._installed_dialog_classes is None

    # Uninstalling again is a no-op, not an error.
    dialog_module.uninstall_resource_file_dialog()
    assert unregistered == list(reversed(registered))


def test_uninstall_cancels_every_pending_callback_before_class_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []

    class DialogClass:
        pass

    def first(_paths: tuple[str, ...] | None) -> None:
        order.append("first")
        raise RuntimeError("callback failed")

    def second(paths: tuple[str, ...] | None) -> None:
        assert paths is None
        order.append("second")

    def unregister(_operator_class: type[object]) -> None:
        order.append("unregister")

    dialog_module._pending_dialog_callbacks.update({"first": first, "second": second})
    dialog_module._installed_dialog_classes = (DialogClass,)
    monkeypatch.setattr(dialog_module, "unregister_blender_class", unregister)

    with pytest.raises(RuntimeError, match="callback failed"):
        dialog_module.uninstall_resource_file_dialog()

    assert order == ["first", "second", "unregister"]
    assert dialog_module._pending_dialog_callbacks == {}
    assert dialog_module._installed_dialog_classes is None
