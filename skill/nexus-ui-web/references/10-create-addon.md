# 10 Create an Add-on

## When to use

Use this reference for the Blender extension scaffolding when the requested target is a new add-on. For an existing website or web project, use [14](14-web-migration.md) for the content, window source and acceptance. Route an existing Nexus project to reference 32; route an existing add-on that has not yet integrated Nexus to reference 31 for a limited modification; route a new demo to reference 11. Determine whether this is a new add-on according to `SKILL.md`, not by request length or by whether the user says “standalone add-on.”

## Steps

### 1. Prerequisites

When environment facts are unclear or may have changed, follow reference 00 first to confirm the target Blender, framework source, and runtime component status. Follow “Narrow the Request” in `SKILL.md`.

### 2. Copy the template and rename it

Use the new target established in `SKILL.md`, including an implicit standalone target for a web migration. The current working directory provides context only; it does not automatically become the write target. In particular, do not write into the Nexus UI Web framework repository or its `examples/`. If the user has not specified a version, use `blender.recommended.extensions_dir/user_default/<add-on-id>/` from the environment report: the highest launchable version meeting the current platform's minimum (macOS 5.0, Windows 5.0). The Blender instance currently running does not change the new add-on’s version; if the framework repository is installed there too, the new add-on is placed beside it.

Before writing any file, run:

```bash
python3 <skill-directory>/scripts/check_target.py <absolute-path-to-new-add-on>
```

Copy `assets/plugin-template/` only when `ok=true`. Do not overwrite an existing target. If the user explicitly wants to update an existing add-on, route again through `SKILL.md` to reference 32 or 31; otherwise choose another new ID. Rename consistently:

| Placeholder | Appears in | Change to |
|---|---|---|
| nexus_starter | Directory name (= Python module name), `blender_manifest.toml` `id`, and `PLUGIN_ID` in `__init__.py` | Add-on ID: lowercase letters / numbers / underscores |
| NEXUS_STARTER | Python class prefixes | Uppercase underscore form of the add-on ID |
| Nexus Starter | Manifest `name`, panel category, and window title | Add-on display name |
| Your Name | Manifest `maintainer` | The person or team maintaining the new add-on |
| Open/Close Demo Window | Button text | The user’s button text |
| plugin.nexus_starter.scene_info | Action name on both the Python and page sides | `plugin.<new-id>.<action-name>` |

Rename rules: the directory name must match the ID (lowercase, underscores). Action names follow the `plugin.<add-on-id>.<action>` convention, and page call sites must be updated to match. The template assets retain only runnable code; follow this reference for specific modifications. After instantiation, `check_page.py` reports leftover old IDs, class prefixes, display names, default maintainers, or `TEMPLATE:` comments as problems.

Preserve the ACGGIT copyright line and GPL identifier in the copied template. Add a separate attribution for your own contributions and mark changes with their dates when distributing the modified add-on.

### 3. Add the framework copy

After copying and renaming the template, use the manifest-driven script to copy the framework:

```bash
python3 <skill-directory>/scripts/copy_framework.py \
  --source <recommended_framework_source> \
  --target <new-add-on-directory>
```

The script copies only the official files allowed by the template manifest and validates the source, target manifest, and complete file set before writing them. `__pycache__`, `.pyc`, debug symbols, and local build content do not enter the add-on. The source is not the target; if the target already has `nexus_web/`, the script refuses to overwrite it. The resulting add-on structure is:

```
my_addon/
├── blender_manifest.toml
├── _opening.py       ← sidebar startup feedback
├── __init__.py
├── LICENSE
├── NOTICE.md
├── nexus_web/          ← framework copy
└── ui/ or web/         ← page (the template uses web/)
```

### 4. Check the manifest

The template’s `blender_manifest.toml` already contains per-file paths for the framework and the template’s four `web/` files. Note:

- If the page directory is renamed (for example, `web/` → `ui/`), update each affected file path in the manifest too;
- Add each new Python file and production page resource individually under `[build] paths`; a directory entry does not recursively include its files. Inspect the ZIP contents after building;
- The shared template declares `blender_version_min = "5.0.0"` and `platforms = ["macos-arm64", "windows-x64"]`. Keep these defaults for cross-platform add-ons, raising the minimum if the add-on needs a newer Blender. Report actually tested versions separately; a minimum version does not promise compatibility with every later Blender release.
- Retain `network` / `files` purposes for runtime downloads and local installation. Extend their short descriptions to cover the add-on's actual online services and file import/export, and declare `clipboard` when the add-on uses copy/paste. Do not add camera or microphone declarations without a real use. Permission declarations describe purpose; they do not implement network consent or data disclosure.
- Use the add-on's actual owner, maintainer and confirmed website/feedback links. Keep ACGGIT's upstream attribution in the supplied notice; do not present the framework author's identity or official example links as support for the user's add-on. If links are unknown, omit them rather than inventing addresses.
- Keep the template's root `LICENSE` and `NOTICE.md`, the framework legal files and any added third-party notices in the per-file allowlist. Complete the separate corresponding-source delivery described in reference 40 when distributing.

### 5. Registration discipline (already built into the template; preserve it after instantiation)

```python
def register() -> None:
    register_provider()
    for cls in _CLASSES:
        bpy.utils.register_class(cls)

def unregister() -> None:
    global _plugin
    for cls in reversed(_CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
    if _plugin is not None:
        _plugin.dispose()
        _plugin = None
    unregister_provider()
```

What happens when the order is wrong: calling `bind()` without registering first produces a clear error with guidance; reversing the order can leave residual state.

If the active provider is still serving clients from another framework copy, `unregister_provider()` raises and keeps the provider registered. Once those clients are released, call `unregister()` again. It skips the classes and handle already removed and retries provider withdrawal.

### 6. Declare and wire the window

Declare window properties with `web.window(...)`. A trusted local page may also declare transparency in its HTML if Python leaves the setting unspecified (reference 30). The template’s Sidebar (N-panel) entry is a toggle: first call `close_window()` to check for and close an existing window, then call `open_window()` only when no window actually exists. Do not switch back to `replace_existing=True` to reopen it every time. Add `action` / `state` as needed (reference 20), file interaction (reference 22), and so on. After loading, the template page automatically calls `scene_info` once and displays the result: the result shown on the page and the Blender log can prove the JavaScript-to-action path, `check_page.py` checks static resource completeness, and a screenshot proves only what was visible at that moment; delete this self-check if it is not needed.

For windows that must fit smaller editors or follow display changes, opt in with `auto_fit=True` and a page-tested `minimum` in `web.window_size(...)`. For full-editor canvases or workspaces that should fill the editor edge-to-edge across fullscreen and splitter changes, use `size=web.window_fill(...)` instead of closing and reopening the window. To resize or reposition an open window in place, use `plugin.set_window_layout(...)`. Edge resizing remains a separate opt-in. Follow reference 30; keep responsive content and overlays inside the page rather than running a host resize timer.

### 7. Install, enable, and accept (see “Real Preview and Acceptance” in `SKILL.md`)

**Check for conflicts first:** if the target extension directory already contains a same-named directory, or an add-on with the same ID is already installed, ask the user whether to update or stop; do not overwrite it directly.

Use the single command template and all acceptance rules in [SKILL.md “Real Preview and Acceptance”](../SKILL.md#real-preview-and-acceptance). Use it for previews in the normal user environment. Offline first-use and ZIP installation checks use the isolated conditions in references 14 and 40.

Before delivery, check the add-on’s own manifest, identity, and entry registration, verify that the panel follows the ownership rules in reference 12, and confirm that this task did not modify the framework or official examples. Run `python3 <skill-directory>/scripts/check_page.py <add-on-directory>` and resolve reported errors. Check unresolved local entries manually if `coverage_complete=false`. For a declared remote or development-server page, open the window and exercise its controls in Blender.

## Core integration snippet

The template’s `__init__.py` handles registration, the panel, the toggle and teardown. Its sibling `_opening.py` supplies native startup feedback and is included in the template manifest. Keep both files when adapting the starter. The excerpt below illustrates synchronous calls from scripts. When creating an add-on, adapt the template’s page declaration and keep its operator and panel together: only its sidebar button opts into deferred startup. The same button retries an unsuccessful opening.

```python
from pathlib import Path
import bpy
from .nexus_web import bind, register_provider, ui, unregister_provider, web

PLUGIN_ID = "my_addon"
WINDOW_KEY = "main"
_plugin = None

def _get_plugin():
    global _plugin
    if _plugin is None or _plugin.disposed:
        _plugin = bind(PLUGIN_ID, root=Path(__file__).parent)
        _plugin.bridge().action("plugin.my_addon.scene_info", _scene_info)
    return _plugin

class MYADDON_OT_open_window(bpy.types.Operator):
    bl_idname = "my_addon.open_window"
    bl_label = "Open/Close Window"

    def execute(self, context):
        plugin = _get_plugin()
        closed = plugin.close_window(WINDOW_KEY)
        if not closed.ok:
            self.report({"ERROR"}, closed.message or "Failed to close the window")
            return {"CANCELLED"}
        if closed.closed:
            return {"FINISHED"}
        spec = web.window(
            web.local_app("web/index.html"),
            title="My Window",
            size=web.window_size((640, 420)),
            placement=web.window_placement("center"),
        )
        result = plugin.open_window(WINDOW_KEY, spec)
        if not result.ok:
            detail = result.message or "Failed to open the window"
            if result.hint:
                detail = f"{detail} ({result.hint})"
            self.report({"ERROR"}, detail)
            return {"CANCELLED"}
        return {"FINISHED"}
```

## Common mistakes

1. **Forgetting `register_provider()`** — `bind()` reports an error; it is already built into the template and is most often omitted in a hand-written skeleton.
2. **Copying `nexus_web/` or the whole repository unchanged** — use `copy_framework.py` with the template manifest; caches, `CEF/`, `docs/`, `qa/`, and similar content must never enter the add-on.
3. **Using the wrong page path** — resolve the entry relative to the explicit `local_app` root or, if omitted, the `bind` root. For example, with the root bound to the add-on's `web/` directory, use `local_app("index.html")`. The file must be inside that root.
4. **Overwriting an existing add-on during direct installation** — a same-named directory or same-ID conflict must be presented to the user first.
5. **Using the wrong teardown order** — call `dispose()` before `unregister_provider()`; reversing them can leave residual state.
6. **Renaming the page directory without updating the manifest** — each page file path must match its actual location.
7. **Using the current repository or recommended framework source as the add-on target** — the current directory is not user authorization; a new add-on must pass `check_target.py` first.
