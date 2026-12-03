# 31 Integrating an Existing Add-on

## When to use

Use this when an existing add-on has not yet integrated Nexus UI Web and the user wants to add a standalone web window or entry point, or migrate a small panel with one responsibility that can be accepted independently. For a project that already uses Nexus UI Web, go to 32. **Never copy the entire template directory over the user's files** — use the template here only as a reference and a source of parts.

When the requested window hosts an existing web project, apply [14](14-web-migration.md) to that window within the integration scope below.

### Automatic integration boundary

You can implement these directly: add a standalone web window or entry point, migrate a simple standalone panel, add a small amount of action/state/resource wiring to existing add-on functions, or fix a localized issue in a page, window, or communication path.

Stop automatic integration when any of the following applies:

- Migrating multiple panels, a complete workflow, or a large add-on as a whole;
- The existing UI and add-on logic are tightly coupled and cannot be verified independently;
- The work requires the AI to redesign the information architecture, operation flow, or complex interactions on its own;
- The goal is only a broad request such as “convert everything to Web”;
- There is no description of existing behavior, verifiable result, or manual acceptance condition.

In these cases, read and analyze the current state only, list the small units that can be migrated independently, and ask the user to choose one. Without stage-by-stage confirmation, do not delete the old UI or replace it wholesale. The user's request to continue does not by itself make the scope clear; first identify a current unit that can be accepted independently.

## Procedure

### 1. Assess first

- What format is the add-on? If it has no `blender_manifest.toml` and has only `bl_info` in `__init__.py`, it uses the legacy format. First explain that migration changes installation and packaging, then obtain the user's explicit confirmation (see step 3);
- Does the add-on already contain `nexus_web/` and complete provider registration? If so, leave this guide and use 32 for ongoing development;
- Where are the existing entry points (panel/menu/operator)? Which functions should move into the web window?
- Confirm whether the current goal is “add a standalone web window” or “migrate one clearly defined small panel.” If it cannot be narrowed to the automatic integration boundary, analyze and split it without implementing changes.

### 2. Integration checklist for a modern extension package

Check the user's project item by item and fill in only what is missing:

| # | Check | If missing |
|---|---|---|
| 1 | manifest framework path segment | Merge only the `nexus_web/` path segment from `assets/plugin-template/blender_manifest.toml` into the existing manifest; do not replace any other project fields |
| 2 | `nexus_web/` directory | After step 1, run `python3 <skill-directory>/scripts/copy_framework.py --source <recommended_framework_source> --target <existing-add-on-directory>`. `--source` must be the exact environment-report value and point to a valid formal `nexus_web/` directory; the script verifies its generated identity and complete manifest-approved file set. Do not overwrite an existing copy or upgrade it as a side effect |
| 3 | permissions declaration | Add `network`/`files` (needed for runtime component downloads and local installation packages) |
| 4 | registration discipline | Add `register_provider()` as the first line of `register()`; add `unregister_provider()` after `dispose()` at the end of `unregister()` |
| 5 | window entry point | Add a button in the user's existing panel/menu, or create an entry point, as described in 12 |
| 6 | page directory | For a bundled page, include its production files individually under `[build] paths`. A live-site window loads the URL directly |
| 7 | declarations and wiring | Declare the chosen page with `web.window`. Add action/state wiring (20) only for requested Blender interactions from a trusted local page |

### 3. Legacy format: confirm migration first

This Skill's template, manifest, and delivery flow target modern extension packages. Converting a legacy add-on to a modern extension package changes its installation, manifest, and packaging boundaries; it is not an internal detail of “adding a window.” Explain the impact to the user and obtain explicit confirmation first. Until then, do not remove `bl_info`, add a manifest, or change the add-on format.

After the user confirms migration:

1. Create `blender_manifest.toml` (adapt the template: `id`, `name`, `version`, `blender_version_min=5.0.0` for cross-platform add-ons, `permissions`, and the framework path segment). Raise the minimum when the add-on itself needs a newer Blender;
2. Remove the `bl_info` dictionary from `__init__.py`;
3. Keep the existing `register()`/`unregister()` logic and add the registration discipline from step 2;
4. Continue integration as a modern extension package after migration.

### 4. Coexistence rules

- A traditional `bpy` panel and a web window can coexist in the same add-on — **do not mix them in the same window** (native controls and web content must use separate windows);
- By default, keep the web window and old UI side by side. Delete the corresponding old entry only after the current small unit has passed real acceptance and the user explicitly decides to replace it. For a complex add-on, provide only a split-up recommendation; do not take on the full migration automatically.

### 5. Acceptance

Follow “Real Preview and Acceptance” in `SKILL.md`: the window opens, the migrated function works in Blender, existing functionality is not broken, and the user confirms the result.

## Integration snippet

Add an “open/close web panel” button to an existing Sidebar (N-panel) (minimal integration that does not change the existing entry behavior):

```python
# In the user's existing add-on __init__.py:
from pathlib import Path
from .nexus_web import bind, register_provider, unregister_provider, web  # New

_plugin = None

def _toggle_web_panel():                                  # New: toggle function
    global _plugin
    if _plugin is None or _plugin.disposed:
        _plugin = bind("existing.addon", root=Path(__file__).parent)
    closed = _plugin.close_window("main")
    if not closed.ok or closed.closed:
        return closed
    spec = web.window(web.local_app("web/index.html"), title="New Panel",
                      size=web.window_size((640, 420)))
    return _plugin.open_window("main", spec)

class EXISTING_OT_open_web(bpy.types.Operator):           # New: button operator
    bl_idname = "existing.open_web"
    bl_label = "Open/Close Web Panel"
    def execute(self, context):
        result = _toggle_web_panel()
        if not result.ok:
            self.report({"ERROR"}, result.message or "Failed to toggle the window")
            return {"CANCELLED"}
        return {"FINISHED"}

# register(): call register_provider() first, then register EXISTING_OT_open_web and other classes
# Add one line to the user's existing panel's draw(): layout.operator("existing.open_web")
# unregister(): unregister classes → dispose() → unregister_provider()
```

The new button above uses toggle semantics by default whether or not the page has a close entry. Accept the same button and reopening after a page close as described in 30. If the user explicitly requests an open-only entry or reuse of an existing open-only entry, preserve that meaning and do not apply the toggle function. If a strict recreation requires omitting the page close button, check the conditions in 13 separately.

## Common mistakes

1. **Copying the entire template directory over the user's project** — integration fills in individual items; it does not overwrite the project.
2. **Migrating a legacy add-on without confirmation** — explain the installation and packaging impact, then change the format only after the user confirms.
3. **Forgetting `register_provider()`** — `bind` fails immediately; this is the easiest integration step to miss.
4. **Mixing native controls and web content in one window** — this is unsupported; use separate windows.
5. **Failing to test old functionality after the change** — integration must not break the add-on's existing capabilities.
6. **Migrating a complex add-on wholesale because the user insists** — willingness does not replace a clear boundary; first split out a small unit that can be accepted independently.
7. **Copying the framework directory by hand** — first merge the exact framework manifest segment, then use the copy script to put the files in place; do not bring in caches or repository contents.
