"""Shader node editor context menu entry for local Web demos."""

from __future__ import annotations

from ..shared._constants import _SHOW_TEXTURE_STUDIO_OPERATOR_IDNAME
from . import _actions

_NODE_CONTEXT_MENU_CLASS_NAMES = (
    "NODE_MT_context_menu",
    "NODE_MT_node_context_menu",
)
_installed_menu_classes: list[object] = []


def draw_shader_node_demo_menu(self: object, context: object) -> None:
    """Draw the Texture Studio entry in Shader Editor context menus."""

    if not _actions.is_shader_node_editor_context(context):
        return
    layout = getattr(self, "layout", None)
    operator = getattr(layout, "operator", None)
    if not callable(operator):
        return
    operator(_SHOW_TEXTURE_STUDIO_OPERATOR_IDNAME, text="Open Texture Studio", icon="IMAGE_DATA")


def register_shader_node_context_menu(bpy: object) -> None:
    """Prepend the Texture Studio entry to available node context menus."""

    types = getattr(bpy, "types", None)
    seen_menu_ids: set[int] = set()
    installed_now: list[object] = []
    try:
        for class_name in _NODE_CONTEXT_MENU_CLASS_NAMES:
            menu_cls = getattr(types, class_name, None)
            if id(menu_cls) in seen_menu_ids or menu_cls in _installed_menu_classes:
                continue
            prepend = getattr(menu_cls, "prepend", None)
            if not callable(prepend):
                continue
            seen_menu_ids.add(id(menu_cls))
            _installed_menu_classes.append(menu_cls)
            installed_now.append(menu_cls)
            prepend(draw_shader_node_demo_menu)
    except (RuntimeError, TypeError, ValueError) as install_error:
        cleanup_errors = _remove_menu_classes(tuple(reversed(installed_now)))
        for cleanup_error in cleanup_errors:
            install_error.add_note(f"Node menu rollback failed: {cleanup_error}")
        if isinstance(install_error, RuntimeError):
            raise
        raise RuntimeError("Shader node context menu registration failed.") from install_error


def unregister_shader_node_context_menu() -> None:
    """Remove the Texture Studio entry from node context menus."""

    cleanup_errors = _remove_menu_classes(tuple(reversed(_installed_menu_classes)))
    if cleanup_errors:
        for cleanup_error in cleanup_errors[1:]:
            cleanup_errors[0].add_note(f"Additional node menu cleanup failed: {cleanup_error}")
        raise cleanup_errors[0]


def _remove_menu_classes(menu_classes: tuple[object, ...]) -> tuple[RuntimeError, ...]:
    errors: list[RuntimeError] = []
    for menu_cls in menu_classes:
        remove = getattr(menu_cls, "remove", None)
        if not callable(remove):
            errors.append(RuntimeError("Shader node context menu remove callback is unavailable."))
            continue
        try:
            remove(draw_shader_node_demo_menu)
        except ValueError:
            _installed_menu_classes.remove(menu_cls)
            continue
        except RuntimeError as exc:
            errors.append(exc)
            continue
        except TypeError:
            errors.append(RuntimeError("Shader node context menu removal failed."))
            continue
        _installed_menu_classes.remove(menu_cls)
    return tuple(errors)
