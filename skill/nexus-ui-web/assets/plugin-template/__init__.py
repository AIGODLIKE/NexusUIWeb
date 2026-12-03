# SPDX-FileCopyrightText: 2026 ACGGIT
# SPDX-License-Identifier: GPL-3.0-or-later

"""Minimal Nexus UI Web demo add-on."""

from pathlib import Path

import bpy

from ._opening import OpeningFeedback
from .nexus_web import WebOperationError, bind, register_provider, ui, unregister_provider, web

PLUGIN_ID = "nexus_starter"
WINDOW_KEY = "main"

_plugin = None
_opening = OpeningFeedback()


def _scene_info(payload, context):
    """Return a small snapshot of the current scene for the demo page."""
    del context
    missing = payload.get("missingResources") if isinstance(payload, dict) else None
    if missing:
        print(f"[{PLUGIN_ID}] Self-check: page resources failed to load {missing}", flush=True)
    else:
        print(f"[{PLUGIN_ID}] scene_info called by the page (page JavaScript connected to the bridge)", flush=True)
    scene = bpy.context.scene
    if scene is None:
        return {"scene": "", "objects": 0, "frame": 0}
    return {
        "scene": scene.name,
        "objects": len(scene.objects),
        "frame": scene.frame_current,
    }


def _get_plugin():
    """Bind this add-on lazily and register its bridge actions once."""
    global _plugin
    if _plugin is None or _plugin.disposed:
        _plugin = bind(PLUGIN_ID, root=Path(__file__).parent)
        _plugin.bridge().action("plugin.nexus_starter.scene_info", _scene_info)
    return _plugin


def _open_page(plugin):
    spec = web.window(
        # For live page reload during development, pass auto_reload=True here (off by default).
        web.local_app("web/index.html"),
        title="Nexus Starter Demo Window",
        size=web.window_size((640, 420)),
        placement=web.window_placement("center"),
        transparent=True,  # CSS drag regions only apply to transparent windows
    )
    return plugin.open_window(WINDOW_KEY, spec)


class NEXUS_STARTER_OT_open_window(bpy.types.Operator):
    """Toggle the Nexus UI Web demo window."""

    bl_idname = "nexus_starter.open_window"
    bl_label = "Open/Close Demo Window"
    bl_description = "Open or close the Nexus UI Web demo window"

    sidebar_feedback: bpy.props.BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        # Long errors can be clipped in a narrow sidebar.
        return _opening.message if properties.sidebar_feedback and _opening.failed else cls.bl_description

    def execute(self, context):
        # Only the sidebar opts into deferred startup. Other callers get the open result immediately.
        interactive = self.sidebar_feedback and context.window and context.area and context.region
        if _opening.cancel_queued():
            return {"FINISHED"}
        retry = interactive and _opening.failed
        _opening.clear()
        operation = "close"
        try:
            plugin = _get_plugin()
            closed = plugin.close_window(WINDOW_KEY)
            if not closed.ok:
                detail = closed.message or "Failed to close the window"
                if closed.hint:
                    detail = f"{detail} ({closed.hint})"
                self.report({"ERROR"}, detail)
                return {"CANCELLED"}
            if closed.closed and not retry:
                return {"FINISHED"}

            operation = "open"
            if interactive:
                _opening.start(context, lambda: _open_page(plugin), plugin.browser(WINDOW_KEY))
                return {"FINISHED"}
            result = _open_page(plugin)
        except WebOperationError as exc:
            detail = exc.info.message or f"Failed to {operation} the window"
            if exc.info.hint:
                detail = f"{detail} ({exc.info.hint})"
            self.report({"ERROR"}, detail)
            return {"CANCELLED"}
        if not result.ok:
            detail = result.message or "Failed to open the window"
            if result.hint:
                detail = f"{detail} ({result.hint})"
            self.report({"ERROR"}, detail)
            return {"CANCELLED"}
        return {"FINISHED"}


class NEXUS_STARTER_PT_panel(bpy.types.Panel):
    """Sidebar (N-panel) entry hosting the demo window button."""

    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Nexus Starter"
    bl_label = "Nexus Starter"

    def draw(self, context):
        del context
        # Show the reason when the runtime component is missing; the button stays visible
        # because clicking it surfaces the runtime component download card.
        ui.draw_web_runtime_notice(self.layout)
        button = self.layout.operator(
            NEXUS_STARTER_OT_open_window.bl_idname,
            text="Retry" if _opening.failed else NEXUS_STARTER_OT_open_window.bl_label,
            icon="WINDOW",
        )
        button.sidebar_feedback = True
        if _opening.message:
            self.layout.label(text=_opening.message, icon="ERROR" if _opening.failed else "TIME")


_CLASSES = (
    NEXUS_STARTER_OT_open_window,
    NEXUS_STARTER_PT_panel,
)


@bpy.app.handlers.persistent
def _before_file_load(_unused):
    _opening.clear()


def register() -> None:
    # The embedded framework copy must join the provider election before bind()
    # can work; unregister_provider() below is its symmetric counterpart.
    register_provider()
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_pre.append(_before_file_load)


def unregister() -> None:
    global _plugin
    _opening.clear()
    if _before_file_load in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_before_file_load)
    for cls in reversed(_CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
    if _plugin is not None:
        _plugin.dispose()
        _plugin = None
    unregister_provider()
