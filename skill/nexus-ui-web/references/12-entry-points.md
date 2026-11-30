# 12 Entry Registration

## When to use

Use this reference when an entry for opening a window must be added or adjusted. During continued development, preserve and reuse the project’s existing entry whenever possible; add a new location only when the user explicitly requests one. For a new add-on, use one of the recipes below according to the user’s choice or the default.

The target add-on registers and unregisters its own entries, and each operator corresponds to the add-on identity. For a new add-on, a Sidebar (N-panel) entry uses the new add-on’s display name as `bl_category` and `bl_label` by default, creating its own tab and panel. Do not borrow the official Nexus UI Web tab, example directory, or example operator, even when the add-on directory is standalone. An existing user add-on keeps its own entry and category; follow a user-specified location, but do not thereby merge the user add-on into the framework’s official examples.

First determine the entry semantics, then reuse the corresponding function: a new Sidebar button is a toggle by default, using the template or the project’s existing `toggle_main_window()`. Preserve an explicitly requested open-only entry, automatic startup opening, or established behavior of an existing entry. All entries share the add-on handle, window declaration, and actual window-opening logic; do not duplicate `bind + web.window + open_window`, and do not connect an open-only entry to the toggle function merely because the underlying logic is shared. During continued development, find the existing implementation first. See reference 30 for toggle rules and reference 10 for the complete from-scratch template.

## Steps

**General discipline:** call `register_provider()` before registering entries in `register()`; tear them down in reverse order in `unregister()` (entry → dispose → unregister_provider). Each recipe includes paired teardown code; omitting teardown causes reload errors.

## Recipe 1: Sidebar (N-panel) button (the default for a new add-on, least disruptive)

The new-add-on template implements a real toggle: the same button opens on the first click and closes on the next, without using `replace_existing=True` to fake a toggle. The entry alone is shown below. `my_addon.open_window` should connect to the template’s toggle operator; do not rewrite it as open-only merely because its name contains `open_window`.

```python
class MYADDON_PT_panel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "My Addon"      # Sidebar tab name
    bl_label = "My Addon"

    def draw(self, context):
        ui.draw_web_runtime_notice(self.layout)   # Show the reason when the runtime component is missing (requires `from .nexus_web import ui`)
        self.layout.operator("my_addon.open_window", icon="WINDOW")

# register: bpy.utils.register_class(MYADDON_PT_panel)
# unregister: bpy.utils.unregister_class(MYADDON_PT_panel)
```

## Recipe 2: Top-bar menu

```python
class MYADDON_MT_top_menu(bpy.types.Menu):
    bl_label = "My Addon"

    def draw(self, context):
        self.layout.operator("my_addon.open_window", icon="WINDOW")

def _draw_menu(self, context):
    self.layout.menu("MYADDON_MT_top_menu")

# register: bpy.types.TOPBAR_MT_editor_menus.append(_draw_menu)
# unregister: bpy.types.TOPBAR_MT_editor_menus.remove(_draw_menu)
```

Note: this attaches to the entire top bar and suits a tool-oriented add-on. The menu class must be registered with `register_class` first.

## Recipe 3: 3D Viewport header button

```python
def _draw_header(self, context):
    self.layout.operator("my_addon.open_window", text="", icon="WINDOW")

# register: bpy.types.VIEW_3D_HT_header.append(_draw_header)
# unregister: bpy.types.VIEW_3D_HT_header.remove(_draw_header)
```

Note: `text=""` shows only the icon and takes no space; fill in `text` when a label is wanted.

## Recipe 4: Keyboard shortcut

```python
_addon_keymaps = []

def register():
    register_provider()
    # ...register classes...
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        kmi = km.keymap_items.new("my_addon.open_window", type="J", value="PRESS", ctrl=True, shift=True)
        _addon_keymaps.append((km, kmi))

def unregister():
    for km, kmi in _addon_keymaps:
        km.keymap_items.remove(kmi)
    _addon_keymaps.clear()
    # ...unregister classes, dispose, unregister_provider()...
```

Note: choose a combination that few people use (Ctrl+Shift+letter), avoid Blender’s built-in shortcuts, and tell users in the documentation that they can change it in Preferences.

## Recipe 5: Context menu

```python
def _draw_context(self, context):
    self.layout.operator("my_addon.open_window", icon="WINDOW")

# register: bpy.types.VIEW_3D_MT_object_context_menu.append(_draw_context)
# unregister: bpy.types.VIEW_3D_MT_object_context_menu.remove(_draw_context)
```

Note: this is the object-mode right-click menu. Other editors have their own context-menu classes (such as `NODE_MT_context_menu`); choose the menu class for the target area.

## Recipe 6: Open at startup (no entry required; opening on enable)

Use this only when the user explicitly requests automatic window opening. In this example, `open_main_window()` is the project’s open-only function. It reuses the existing window declaration and reports failures; do not call the Sidebar toggle operator directly, or an already open window could be closed.

Automatic opening and preview may request the same window one after the other: when the same window for this add-on is already open, the open-only function must leave it unchanged; it must not close, replace, or change the key. Report all other failures. The [`--operator` argument in the real-preview command](../SKILL.md#real-preview-and-acceptance) calls an operator one additional time, so this type of add-on should pass an operator that reuses the open-only function rather than the Sidebar toggle; there is no need to add a panel button or temporarily close the automatic window. An ordinary demo without automatic opening still uses the template operator and does not split it further.

```python
def _find_view3d():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                return window, area
    return None, None

def register():
    register_provider()
    # ...register classes...
    if not bpy.app.timers.is_registered(_open_once):
        bpy.app.timers.register(_open_once, first_interval=1.0)

def _open_once():
    window, area = _find_view3d()
    if window is None:
        return 0.5            # The interface is not ready; try again later
    with bpy.context.temp_override(window=window, area=area):
        open_main_window()
    return None

def unregister():
    if bpy.app.timers.is_registered(_open_once):
        bpy.app.timers.unregister(_open_once)
    # ...unregister classes, dispose, unregister_provider()...
```

Note: do not open the window directly in `register()`—the interface may not be ready, causing the error "Visible WebWindow requires a resolved Blender window/Area key" (there is no window context). A timer callback also has no reliable window context, so wait until `VIEW_3D` appears, then call the window-opening function with `temp_override`, and unregister a timer that has not yet run when the add-on is unloaded. This recipe covers opening automatically when Blender starts or the add-on is enabled. Add paired registration and removal of a `load_post` handler only when the user explicitly requests reopening every time a `.blend` file loads. For AI-driven acceptance, follow the single command and boundaries in [SKILL.md “Real Preview and Acceptance”](../SKILL.md#real-preview-and-acceptance).

## Common mistakes

1. **Appending without removing** — reloading the add-on reports "already registered" or leaves a ghost entry behind.
2. **Conflicting with a built-in shortcut** — choose a Ctrl+Shift+letter combination and explain in the documentation how users can change it.
3. **Putting automatic opening directly in `register()`** — the interface may not be ready and the operation will fail; use a delayed timer.
4. **Attaching to the wrong context menu** — a `VIEW_3D` menu does not appear in another editor; choose the menu class for the location the user wants.
5. **Confusing toggle and open-only semantics when reusing an entry** — copy only the entry portion and connect it to the function with the matching semantics. Share the underlying declaration and opening logic; do not copy the entire implementation.
