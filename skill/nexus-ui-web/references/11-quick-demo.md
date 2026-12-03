# 11 Quick Demo

## When to use

After “Determine the write target” in `SKILL.md` confirms that this is a new demo, quick preview, or one-time interface experiment, use this reference. When no existing target exists, “Make a demo window in Blender with this component library” already expresses the intent to create one; the user does not need to say “standalone add-on.”

When the user wants to try an existing site or web project inside Blender, “demo” describes the delivery scope. Follow [14](14-web-migration.md) for that task. Use the design and scene-operation defaults below when creating a new interface demo.

Core principle: **standalone add-on, ask only what is necessary, move quickly, and see the result before iterating**. A quick demo is a visible preview; it does not automatically become a full product or a formal delivery.

When the user provides only a style, component-library name, or “you decide,” without an intent to create anything, do not trigger this reference by itself. When the request points to an existing add-on, leave this reference and route through `SKILL.md` to reference 32 or 31; do not create another demo. When the user explicitly asks to add it to the official examples, leave the Skill and handle it as framework maintenance.

When the user provides a reference image, this reference determines only the demo target and budget. Apply the visual and interaction rules in [reference 13, “Image Recreation”](13-image-recreation.md) as well; receiving an image does not change the target already chosen and does not by itself express intent to create a new add-on.

## 1. Separate the source from the target

1. Run `python3 <skill-directory>/scripts/check_env.py`; handle any missing framework or runtime component according to reference 00.
2. Use `recommended_framework_source` only to copy `nexus_web/`; it is not the write location.
3. Generate an add-on ID related to the request that does not conflict with an existing ID. If the user has not specified a version, create the standalone add-on at `blender.recommended.extensions_dir/user_default/<add-on-id>/`, the highest launchable version meeting the current platform's minimum (macOS 5.0, Windows 5.0). The Blender instance currently running does not change the target version. Even when the current working directory is the Nexus UI Web framework itself, treat it only as a read source.
4. Before writing:

```bash
python3 <skill-directory>/scripts/check_target.py <absolute-path-to-new-add-on>
```

Continue only when `ok=true`. Do not overwrite an existing target; choose another unique ID for a quick demo. If the user explicitly asks to modify an existing add-on, leave this reference and route through `SKILL.md` to reference 32 or 31.

**Hard boundary:** this process does not modify the Nexus UI Web framework itself, `examples/`, showcase panels, formal documentation, manifests, or project gate configuration. When the user explicitly asks to add an official example, switch to framework maintenance; this process does not make an exception.

## 2. Default skeleton

| Default item | Value |
|---|---|
| Deliverable | Standalone Blender add-on |
| Window entry | A dedicated tab and toggle button in the 3D Viewport Sidebar (N-panel), registered under the ownership rules in reference 12 |
| Size | Determine from composition, content, and available target-screen space; a simple small window may start at 640×420, but do not remove thematic content merely to use this size |
| Frontend path | Plain HTML/JS with no build; a named third-party library overrides this according to reference 05 |
| Blender interaction | By default, demonstrate real Blender operations related to the theme and provide result feedback; see section 3 for scope and exceptions |
| Delivery level | Visible local preview, not packaged |

Copy `assets/plugin-template/` to the checked new target, change the ID, name, title, and page content, then run `python3 <skill-directory>/scripts/copy_framework.py --source <recommended_framework_source> --target <new-add-on-directory>`. It copies only the official framework files listed by the template manifest; do not copy `nexus_web/` or the whole repository unchanged, and keep the manifest’s framework path section exactly as in the template.

The template’s Sidebar button toggles the same window: the first click opens it, the next click closes it, and it can be opened again afterward. Do not switch back to replacing and reopening the window every time just to reset page state.

## 3. Design the visual presentation and real operations together

Lightweight limits the feature and engineering scope; it does not mean that the interface should be bare. Before writing the page, state the “design intent” in one sentence. Combine the style characteristics selected under reference 05, organize the visual focus, content hierarchy, and relationships between regions, then integrate real Blender operations into suitable controls. When no component library is named, organize the result around the user’s purpose and style; do not introduce a library just because one exists.

For example, a hand-drawn theme can make the shell, control outlines, and illustration reinforce one another instead of merely displaying a “hand-drawn” heading. Use existing assets or add theme content with SVG or HTML/CSS as needed; do not present custom decoration as a library capability. Follow an explicitly requested minimalist interface; do not impose an illustration, task list, card layout, or component count. Visual constraints from a reference image still follow reference 13.

Third-party component libraries usually cover only part of the visual. Before implementation, quickly distinguish these three layers:

| Layer | What to confirm |
|---|---|
| Window shell | Whether the background, outer edge, and overall composition match the design intent |
| Library components | Whether buttons, cards, inputs, and so on are actually rendered by that library and show the expected style |
| Host behavior | Whether transparent hit testing, dragging, and closing remain intact, and how theme controls operate Blender and show real results |

By default, choose one or two low-risk real Blender operations related to the theme, such as selecting an object or adjusting the scale or rotation of a selected object. This limit applies to the feature scope, not to the number of controls or content items on the page. Do not require the user to name an API or enumerate every feature; when one complete operation proves the direction, do not add more merely to increase the count. Complete obvious controls from a reference image according to reference 13.

- Theme color changes, expand/collapse, inputs, dialogs, and decorative feedback can remain page interactions without calling Blender; provide real visible state changes according to their meaning, and do not make purely decorative elements clickable by force. Let content serve the theme rather than piling on unrelated features or using fewer controls or assets as a substitute for design decisions;
- A control responsible for Blender-side work must call the corresponding add-on logic through `action` and update the page with the actual return value or `state`; in-page color changes, simulated success messages, read-only scene summaries, and a window toggle cannot replace a scene operation demonstration. Wiring and small examples are in [reference 20, “Bidirectional Connection”](20-actions-and-state.md);
- Building an operation entry does not grant permission to execute it automatically: loading, refreshing, and opening the window may only read data. A user must actively trigger changes to the scene or selection. Explain the target and effect in the interface, verify before execution that the object still exists and is operable, and show a prompt when no suitable object exists; do not create or substitute an object without authorization;
- Prefer operations that can be toggled back. When modifying models, transforms, or materials, provide reliable undo or recovery; calling Blender does not by itself promise that an operation is undoable. By default, do not delete data or overwrite saved files;
- Follow the user’s constraint when they want only the visual, only a Web Component showcase, or no scene changes. For a strict recreation, follow reference 13 and do not add buttons merely to demonstrate capability or guess at behavior; explain which parts are page feedback only. The template’s read-only self-check may remain as connection evidence, but it is not evidence that a real operation has been implemented.

## 4. When a third-party library is named

Use reference 05 to handle the official source, visual character, implementation path, version, local vendoring, and lightweight license assessment; do not create a separate license process here. Use the artifact directory determined by [SKILL.md “Managing Downloads and Build Artifacts”](../SKILL.md#4-manage-downloads-and-build-artifacts) for downloads, builds, diagnostics, and screenshots. Keep a quick demo on the lightest suitable path; do not create a long-term frontend project just to add a small library.

After replacing the whole page, preserve or rebuild the three transparent-window obligations: `data-nexus-window`, `data-nexus-drag`, and a close entry. If a strict recreation’s source image has no close control, reference 13 allows the already wired Sidebar toggle to serve as the close path; then run the page check with `--allow no-close` and keep real toggle acceptance as a hard gate. Do not merely delete the page button. A third-party library’s style does not automatically cover an ordinary HTML shell; handle the shell separately according to the design intent.

## 5. Installation and quick acceptance

Place the standalone add-on in the target extension directory and confirm that no add-on with the same name conflicts. The acceptance budget for a quick demo is fixed:

1. Before writing, confirm that `scripts/check_target.py` reports a target outside the framework and no existing directory was overwritten. After generation, check the add-on’s own manifest, identity, and entry registration; verify that the panel follows the ownership rules in reference 12, and confirm that this task did not modify the framework or official examples. A directory check does not replace an entry-ownership check;
2. Run `python3 <skill-directory>/scripts/check_page.py <add-on-directory>`, resolve errors and manually verify any unresolved local entries when `coverage_complete=false`. Open pages listed under `nonlocal_windows` in Blender to verify their interactions. Use `--allow no-close` for the reference 13 exception with no page close button;
3. Follow the single command template and acceptance rules in [SKILL.md “Real Preview and Acceptance”](../SKILL.md#real-preview-and-acceptance);
4. When reliable visual capability is available, compare the result in normal Blender with the chosen official showcase or design target. Check theme recognizability, visual focus, content hierarchy, text legibility, and obvious emptiness, crowding, clipping, or custom styling that erases the library’s character. When a clear gap appears, make one concentrated refinement pass and review the result; fix or report issues that still affect use, and do not iterate endlessly on subjective polish. Do not copy the official example layout or introduce extra screenshot tools. Image recreation uses the comparison in reference 13 and does not add a second process. Without reliable visual capability, leave this item to the user and do not claim to have seen or visually refined the page;
5. When reliable interaction capability is available, use reference 30 to verify open, close, and reopen through the same Sidebar button; when the page has a close button, also check that both paths work together. For an entry the user explicitly chose to open only or open automatically at startup, verify its established behavior instead. For image recreation, operate each obviously interactive control in the image according to reference 13; for other demos, operate the core controls for this task and any dropdowns, dialogs, overlays, and tooltips added, confirming visible feedback and nonempty, operable hidden content. Without reliable interaction capability, clearly mark these items as “pending user acceptance” and leave Blender and the window open; static markers, no-404 resources, or pixel statistics must not be presented as completed interaction.

For a demo with a Blender operation, verify one complete path: page trigger → the specified object changes as expected in Blender → the page shows the real result. Check any promised undo or recovery at the same time. A read-only self-check proves only the query path, and a static page check does not prove that an action runs. For a demo whose purpose is opening a remote site, verify the requested site interaction inside Blender. Follow the visual-only exception in section 3 when applicable.

By default, a quick demo does not use the full project gate, build a ZIP, install in a clean environment, or exercise the complete error model. An ordinary demo does not require testing every static button; the per-control sweep for image recreation follows reference 13. A reliable close path and any hidden interface actually added are window-availability hard gates and are not optional.

Stop as soon as a synthesized click first produces unexpected passthrough, coordinate drift, or an uncertain result. Development authorization is not permission for AI to modify the user’s scene; without explicit authorization, do not operate controls that change the scene or selection. Do not attempt such operations when authorization exists but reliable interaction capability does not. Give the user any unverified concrete operation, expected Blender change, and recovery steps to test; do not create another automation. This does not lower the implementation requirement, but it must be marked “Blender operation pending user acceptance.”

When finished, report each fact separately: (1) “Page generated”; (2) say “persistently enabled in everyday Blender and successfully requested a window” only when the preview report has `verified=true` and `diag.json` satisfies the stated conditions; (3) add “visual check completed” only after seeing the result yourself; (4) state which window toggle, page controls, and Blender operations were actually verified and which remain for the user to accept—do not use “interaction passed” as a blanket label for untested items; and (5) say “extension package delivered” only after completing reference 40. Leave Blender for the user to continue testing. When artifacts are produced, follow `SKILL.md` to provide the directory, actual disk usage, and deletion impact; do not simply say that they were left in the task directory.

## 6. Iteration

After the preview, ask once, “What would you like to change?” Continue visual, limited-feature, and stabilization work in the same add-on through reference 32; switch to reference 40 only when packaging or distribution is requested. “Make another demo window” keeps this reference’s showcase target and confirmed limits; do not create another add-on or fall back to a page-only showcase. Changing the frontend path means redoing the interface portion, so explain it and obtain confirmation first.

## Decision example

The user says: “I like the style of wired-elements. Make a demo window in Blender.”

Correct execution: when no existing target exists, create a standalone add-on with its own Sidebar (N-panel) tab → review the official style showcase and vendor only the library files the demo needs → organize the shell, content, and page interactions around the hand-drawn theme, incorporating real object selection and result feedback → preserve dragging and closing → open the window normally, then refine the visual and verify the interactions as far as the available capabilities allow. Even when the session is in the framework repository, do not add an official example; opening the window must not change the scene automatically, and acceptance of the real operation follows section 5. Do not build a formal extension package.

## Common mistakes

1. **Treating the current repository as the default target** — the working directory is context only; a new demo must be standalone and pass the target check first.
2. **Adding a demo to the official showcase entry** — a standalone demo does not belong there. When the user explicitly requests a new official example, leave this Skill and handle it as framework maintenance.
3. **Equating lightweight with bare, or piling on components** — control the feature and engineering scope, organize the visual and interaction around the theme, and do not measure quality by quantity.
4. **Writing that the interface has a style the screenshot does not show** — visual claims must be supported by the final image.
5. **Assuming that a styled library component styles the ordinary shell** — confirm what the third-party library actually covers, then complete the shell.
6. **Treating a feature entry as permission for automatic execution** — users actively trigger real operations; AI must not operate controls without authorization and must stop immediately when clicks are unreliable.
7. **Calling a preview complete a formal release** — report the actual acceptance level accurately.
