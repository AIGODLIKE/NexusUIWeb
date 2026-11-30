"""Register and unregister Blender classes for the Nexus UI Web development panel."""

from __future__ import annotations

from dataclasses import dataclass

from ..demos import _bridge as _demo_bridge
from ..demos.voxel_world.logic import roam as _voxel_world_roam
from ..i18n import native as _i18n
from ..maintenance.status import _performance, _refresh
from ..shared import _blender
from ..shared._blender_protocols import BpyModuleLike, BpyPropsLike
from ..shared._constants import (
    _CALIBRATE_VISIBLE_POSITION_OPERATOR_IDNAME,
    _CLEAR_PDB_OPERATOR_IDNAME,
    _PANEL_CATEGORY,
    _PANEL_IDNAME,
    _PANEL_LABEL,
    _PANEL_ORDER,
    _POSITION_PANEL_IDNAME,
    _POSITION_PANEL_LABEL,
    _POSITION_PANEL_ORDER,
    _RESOLVE_SYMBOLS_OPERATOR_IDNAME,
    _RETRY_OPERATOR_IDNAME,
    _SELECT_PDB_OPERATOR_IDNAME,
    _SHOW_DEMO_OPERATOR_IDNAME,
    _SHOW_TEXTURE_STUDIO_OPERATOR_IDNAME,
    _START_HELPER_OPERATOR_IDNAME,
    _STATUS_PANEL_IDNAME,
    _STATUS_PANEL_LABEL,
    _STATUS_PANEL_ORDER,
    _STOP_HELPER_OPERATOR_IDNAME,
)
from . import _actions, _drawing, _node_menu, _preferences, _shutdown

_registered = False
_registered_classes: tuple[type[object], ...] = ()


@dataclass(slots=True)
class _PanelRegistrationToken:
    translations_cleanup_pending: bool = False
    classes_cleanup_pending: bool = False
    debug_property_cleanup_pending: bool = False
    node_menu_cleanup_pending: bool = False
    shutdown_hooks_cleanup_pending: bool = False
    web_client_cleanup_pending: bool = False
    panel_refresh_cleanup_pending: bool = False

    @property
    def cleanup_complete(self) -> bool:
        return not (
            self.translations_cleanup_pending
            or self.classes_cleanup_pending
            or self.debug_property_cleanup_pending
            or self.node_menu_cleanup_pending
            or self.shutdown_hooks_cleanup_pending
            or self.web_client_cleanup_pending
            or self.panel_refresh_cleanup_pending
        )


_registration_token: _PanelRegistrationToken | None = None


def _make_debug_properties_class(property_group_base: type[object], props: BpyPropsLike) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Nexus UI Web development-only properties.",
        "__annotations__": {
            "scale_factor": props.FloatProperty(name="Plugin Scale", default=1.0, min=0.5, max=3.0),
        },
    }
    return type("NEXUS_WEB_UI_PG_examples_debug", (property_group_base,), namespace)


def _make_panel_class(panel_base: type[object]) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Nexus UI Web development panel.",
        "bl_label": _PANEL_LABEL,
        "bl_idname": _PANEL_IDNAME,
        "bl_space_type": "VIEW_3D",
        "bl_region_type": "UI",
        "bl_category": _PANEL_CATEGORY,
        "bl_order": _PANEL_ORDER,
        "draw": _drawing.draw_blender_panel,
    }
    return type("NEXUS_WEB_UI_PT_webui_panel", (panel_base,), namespace)


def _make_status_info_panel_class(panel_base: type[object]) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Nexus UI Web development status information panel.",
        "bl_label": _STATUS_PANEL_LABEL,
        "bl_idname": _STATUS_PANEL_IDNAME,
        "bl_space_type": "VIEW_3D",
        "bl_region_type": "UI",
        "bl_category": _PANEL_CATEGORY,
        "bl_order": _STATUS_PANEL_ORDER,
        "bl_options": {"DEFAULT_CLOSED"},
        "draw": _drawing.draw_status_info_panel,
    }
    return type("NEXUS_WEB_UI_PT_status_info", (panel_base,), namespace)


def _make_position_panel_class(panel_base: type[object]) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Nexus UI Web demo position calibration panel.",
        "bl_label": _POSITION_PANEL_LABEL,
        "bl_idname": _POSITION_PANEL_IDNAME,
        "bl_space_type": "VIEW_3D",
        "bl_region_type": "UI",
        "bl_category": _PANEL_CATEGORY,
        "bl_order": _POSITION_PANEL_ORDER,
        "bl_options": {"DEFAULT_CLOSED"},
        "draw": _drawing.draw_position_calibration_panel,
    }
    return type("NEXUS_WEB_UI_PT_position_calibration", (panel_base,), namespace)


def _make_retry_operator_class(operator_base: type[object]) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Refresh the Web runtime capability state without starting the helper.",
        "bl_idname": _RETRY_OPERATOR_IDNAME,
        "bl_label": "Retry",
        "execute": _actions.execute_retry_detection,
    }
    return type("NEXUS_WEB_UI_OT_webui_retry_detection", (operator_base,), namespace)


def _make_resolve_symbols_operator_class(operator_base: type[object]) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Resolve Blender symbols for the current Windows host.",
        "bl_idname": _RESOLVE_SYMBOLS_OPERATOR_IDNAME,
        "bl_label": "Resolve Current Blender",
        "execute": _actions.execute_resolve_symbols,
    }
    return type("NEXUS_WEB_UI_OT_webui_resolve_symbols", (operator_base,), namespace)


def _make_select_pdb_operator_class(operator_base: type[object], props: BpyPropsLike) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Select a matching blender.pdb file for Windows symbol resolution.",
        "__annotations__": {
            "directory": props.StringProperty(subtype="DIR_PATH"),
            "filepath": props.StringProperty(subtype="FILE_PATH"),
        },
        "bl_idname": _SELECT_PDB_OPERATOR_IDNAME,
        "bl_label": "Select blender.pdb",
        "execute": _actions.execute_select_pdb_file,
        "invoke": _actions.invoke_select_pdb_file,
    }
    return type("NEXUS_WEB_UI_OT_webui_select_pdb_file", (operator_base,), namespace)


def _make_clear_pdb_operator_class(operator_base: type[object]) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Clear the manually selected blender.pdb directory and re-resolve.",
        "bl_idname": _CLEAR_PDB_OPERATOR_IDNAME,
        "bl_label": "Clear Selected PDB",
        "execute": _actions.execute_clear_selected_pdb,
    }
    return type("NEXUS_WEB_UI_OT_webui_clear_selected_pdb", (operator_base,), namespace)


def _make_start_helper_operator_class(operator_base: type[object]) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Start the shared Web helper lazily.",
        "bl_idname": _START_HELPER_OPERATOR_IDNAME,
        "bl_label": "Start Background Process",
        "execute": _actions.execute_start_helper,
    }
    return type("NEXUS_WEB_UI_OT_webui_start_helper", (operator_base,), namespace)


def _make_stop_helper_operator_class(operator_base: type[object]) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Stop the shared Web helper.",
        "bl_idname": _STOP_HELPER_OPERATOR_IDNAME,
        "bl_label": "Stop Background Process",
        "execute": _actions.execute_stop_helper,
    }
    return type("NEXUS_WEB_UI_OT_webui_stop_helper", (operator_base,), namespace)


def _make_show_demo_operator_class(operator_base: type[object], props: BpyPropsLike) -> type[object]:
    """Single generic operator that toggles any catalog demo by window_key."""

    namespace: dict[str, object] = {
        "__doc__": "Open or close one catalog demo window by window_key.",
        "__annotations__": {"window_key": props.StringProperty(default="")},
        "bl_idname": _SHOW_DEMO_OPERATOR_IDNAME,
        "bl_label": "Toggle Example Window",
        "execute": _actions.execute_show_demo,
    }
    return type("NEXUS_WEB_UI_OT_webui_show_demo", (operator_base,), namespace)


def _make_show_texture_studio_operator_class(operator_base: type[object]) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Open Texture Studio in the current Shader Editor area.",
        "bl_idname": _SHOW_TEXTURE_STUDIO_OPERATOR_IDNAME,
        "bl_label": "Open Texture Studio",
        "bl_description": "",
        "bl_options": {"REGISTER"},
        "poll": classmethod(_actions.poll_shader_node_editor),
        "execute": _actions.execute_show_texture_studio,
    }
    return type("NEXUS_WEB_UI_OT_webui_show_texture_studio", (operator_base,), namespace)


def _make_calibrate_visible_position_operator_class(operator_base: type[object], props: BpyPropsLike) -> type[object]:
    namespace: dict[str, object] = {
        "__doc__": "Place the active Web demo position.",
        "__annotations__": {
            "action": props.StringProperty(default="place"),
            "placement": props.StringProperty(default="center"),
        },
        "bl_idname": _CALIBRATE_VISIBLE_POSITION_OPERATOR_IDNAME,
        "bl_label": "Calibrate Example Window Position",
        "execute": _actions.execute_calibrate_visible_position,
    }
    return type("NEXUS_WEB_UI_OT_webui_calibrate_visible_position", (operator_base,), namespace)


def register() -> None:
    """Register the development plugin and bind its Web client at enable time."""
    global _registered  # noqa: PLW0603 - module-local registration flag mirrors Blender add-on hooks.
    global _registered_classes  # noqa: PLW0603 - Blender classes must be remembered for unregister.
    global _registration_token
    if _registered:
        return
    if _registration_token is not None:
        cleanup_errors = _cleanup_panel_registration(_registration_token, _blender.load_bpy_module())
        if cleanup_errors:
            raise cleanup_errors[0]
        _registration_token = None

    bpy = _blender.load_bpy_module()
    token = _PanelRegistrationToken()
    _registration_token = token
    try:
        if bpy is not None:
            _i18n.register(bpy)
            token.translations_cleanup_pending = True
            debug_properties_class = _make_debug_properties_class(bpy.types.PropertyGroup, bpy.props)
            classes = (
                debug_properties_class,
                _preferences.make_preferences_class(bpy.types.AddonPreferences),
                _make_retry_operator_class(bpy.types.Operator),
                _make_resolve_symbols_operator_class(bpy.types.Operator),
                _make_select_pdb_operator_class(bpy.types.Operator, bpy.props),
                _make_clear_pdb_operator_class(bpy.types.Operator),
                _make_start_helper_operator_class(bpy.types.Operator),
                _make_stop_helper_operator_class(bpy.types.Operator),
                _make_show_demo_operator_class(bpy.types.Operator, bpy.props),
                _make_show_texture_studio_operator_class(bpy.types.Operator),
                _make_calibrate_visible_position_operator_class(bpy.types.Operator, bpy.props),
                _voxel_world_roam.make_operator_class(bpy.types.Operator),
                _make_panel_class(bpy.types.Panel),
                _make_status_info_panel_class(bpy.types.Panel),
                _make_position_panel_class(bpy.types.Panel),
            )
            for cls in classes:
                bpy.utils.register_class(cls)
                # Only track classes Blender actually accepted; registering a
                # class that failed leaves RNA-less entries whose rollback
                # unregister masks the real error ("missing bl_rna").
                _registered_classes = (*_registered_classes, cls)
                token.classes_cleanup_pending = True
            token.debug_property_cleanup_pending = _bind_debug_property(bpy, debug_properties_class)
            _node_menu.register_shader_node_context_menu(bpy)
            token.node_menu_cleanup_pending = True
            _shutdown.install_shutdown_hooks(bpy)
            token.shutdown_hooks_cleanup_pending = True
        _demo_bridge.register_demo_webui_client()
        token.web_client_cleanup_pending = True
        _refresh.set_panel_registered(True)
        token.panel_refresh_cleanup_pending = True
    except (RuntimeError, TypeError, ValueError) as install_error:
        cleanup_errors = _cleanup_panel_registration(token, bpy)
        register_error = (
            install_error
            if isinstance(install_error, RuntimeError)
            else RuntimeError("Development panel registration failed.")
        )
        for cleanup_error in cleanup_errors:
            register_error.add_note(f"Development panel rollback failed: {cleanup_error}")
        if token.cleanup_complete:
            _registration_token = None
        if isinstance(install_error, RuntimeError):
            raise
        raise register_error from install_error
    _registered = True


def _bind_debug_property(
    bpy: BpyModuleLike,
    debug_properties_class: type[object],
) -> bool:
    property_name = _blender._examples_debug_property_name()
    window_manager_type = bpy.types.WindowManager
    if hasattr(window_manager_type, property_name):
        context = getattr(bpy, "context", None)
        window_manager = getattr(context, "window_manager", None)
        if _blender.examples_debug_props_from_window_manager(window_manager) is None:
            raise RuntimeError("Existing Blender development debug property is incompatible.")
        return False
    setattr(
        window_manager_type,
        property_name,
        bpy.props.PointerProperty(type=debug_properties_class),
    )
    return True


def unregister() -> None:
    """Unregister the development plugin and release its Web client."""
    global _registered  # noqa: PLW0603 - module-local registration flag mirrors Blender add-on hooks.
    global _registration_token
    bpy = _blender.load_bpy_module()
    if _registered:
        _shutdown.shutdown_web_runtime(remove_refresh_timer=False)
    token = _registration_token
    if token is not None:
        cleanup_errors = _cleanup_panel_registration(token, bpy)
        if cleanup_errors:
            for cleanup_error in cleanup_errors[1:]:
                cleanup_errors[0].add_note(f"Additional development panel cleanup failed: {cleanup_error}")
            raise cleanup_errors[0]
        _registration_token = None
    _performance.reset_draw()
    _registered = False


def _cleanup_panel_registration(
    token: _PanelRegistrationToken,
    bpy: BpyModuleLike | None,
) -> tuple[RuntimeError, ...]:
    errors: list[RuntimeError] = []
    if token.panel_refresh_cleanup_pending:
        refresh_errors = _cleanup_panel_refresh(bpy)
        errors.extend(refresh_errors)
        if not refresh_errors:
            token.panel_refresh_cleanup_pending = False
    if token.web_client_cleanup_pending:
        try:
            _demo_bridge.unregister_demo_webui_client()
        except RuntimeError as exc:
            errors.append(exc)
        else:
            token.web_client_cleanup_pending = False
    if token.shutdown_hooks_cleanup_pending:
        try:
            _shutdown.uninstall_shutdown_hooks(bpy)
        except RuntimeError as exc:
            errors.append(exc)
        else:
            token.shutdown_hooks_cleanup_pending = False
    if token.node_menu_cleanup_pending:
        try:
            _node_menu.unregister_shader_node_context_menu()
        except RuntimeError as exc:
            errors.append(exc)
        else:
            token.node_menu_cleanup_pending = False
    if token.debug_property_cleanup_pending:
        property_errors = _cleanup_debug_property(bpy)
        errors.extend(property_errors)
        if not property_errors:
            token.debug_property_cleanup_pending = False
    if token.classes_cleanup_pending and not token.debug_property_cleanup_pending:
        class_errors = _cleanup_registered_classes(bpy)
        errors.extend(class_errors)
        if not _registered_classes:
            token.classes_cleanup_pending = False
    if token.translations_cleanup_pending and not (
        token.panel_refresh_cleanup_pending
        or token.classes_cleanup_pending
        or token.debug_property_cleanup_pending
        or token.node_menu_cleanup_pending
        or token.shutdown_hooks_cleanup_pending
        or token.web_client_cleanup_pending
    ):
        if bpy is None:
            errors.append(RuntimeError("Blender is unavailable while examples translations remain registered."))
        else:
            try:
                _i18n.unregister(bpy)
            except RuntimeError as exc:
                errors.append(exc)
            else:
                token.translations_cleanup_pending = False
    return tuple(errors)


def _cleanup_debug_property(bpy: BpyModuleLike | None) -> tuple[RuntimeError, ...]:
    if bpy is None:
        return (RuntimeError("Blender is unavailable while the development debug property remains registered."),)
    try:
        delattr(bpy.types.WindowManager, _blender._examples_debug_property_name())
    except AttributeError:
        return ()
    except RuntimeError as exc:
        return (exc,)
    except TypeError:
        return (RuntimeError("Development debug property cleanup failed."),)
    return ()


def _cleanup_panel_refresh(bpy: BpyModuleLike | None) -> tuple[RuntimeError, ...]:
    errors: list[RuntimeError] = []
    _refresh.set_panel_registered(False)
    if bpy is None:
        return ()
    for cleanup in (_refresh.remove_visible_refresh_timer, _refresh.remove_panel_refresh_timer):
        try:
            cleanup(bpy)
        except RuntimeError as exc:
            errors.append(exc)
    return tuple(errors)


def _cleanup_registered_classes(bpy: BpyModuleLike | None) -> tuple[RuntimeError, ...]:
    global _registered_classes

    if bpy is None and _registered_classes:
        return (RuntimeError("Blender is unavailable while development panel classes remain registered."),)
    if bpy is None:
        return ()
    errors: list[RuntimeError] = []
    for cls in reversed(_registered_classes):
        try:
            bpy.utils.unregister_class(cls)
        except (RuntimeError, TypeError, ValueError) as exc:
            is_registered = getattr(bpy.utils, "is_registered_class", None)
            registered_status: bool | None = None
            if callable(is_registered):
                try:
                    registered_status = bool(is_registered(cls))
                except (RuntimeError, TypeError, ValueError):
                    registered_status = None
            if registered_status is False:
                _registered_classes = tuple(item for item in _registered_classes if item is not cls)
                continue
            if isinstance(exc, RuntimeError):
                errors.append(exc)
            else:
                errors.append(RuntimeError("Development panel class cleanup failed."))
            continue
        _registered_classes = tuple(item for item in _registered_classes if item is not cls)
    return tuple(errors)


def is_registered() -> bool:
    """Return whether the lightweight panel shell has been registered."""
    return _registered


def has_registration_residual() -> bool:
    """Return whether registration stages still need exact cleanup."""

    return _registration_token is not None and not _registered
