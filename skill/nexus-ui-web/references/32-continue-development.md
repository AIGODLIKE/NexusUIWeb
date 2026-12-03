# 32 Ongoing Development

## When to use

Use this when the target project already uses Nexus UI Web and the user wants to add functionality, change the page, connect Blender data, troubleshoot, or prepare a delivery. For an add-on that has not integrated Nexus UI Web yet, use 31. For an explicitly new project, use 10/11.

## 1. Keep using the same target

- Prefer the project the user named explicitly and the target confirmed earlier in the same conversation. Later requests such as “continue,” “change it a little more,” “add,” or “fix” refer to that project by default;
- Without an explicit path, continue only when the current workspace contains one user Nexus add-on whose identity can be confirmed and the request clearly continues that project;
- If the user says “my,” “this,” or “the current add-on” but it cannot be located, or if multiple candidate projects exist, ask only for the target location; do not create a new add-on;
- The Nexus UI Web framework repository, official examples, and framework copy sources never become the user add-on target automatically.

To confirm a project, inspect at least its add-on manifest, add-on ID, embedded `nexus_web/`, page entry point, and current window registrations. After the target is confirmed, do not run new-add-on target checks or copy a new template.

## 2. Maintain one source of truth

First distinguish development source from the Blender-installed copy:

- If the project has a separate source repository, modify the source repository and then build, sync, or install it using the project's existing method; do not edit the installed copy at the same time;
- If it has no separate source repository, a user-specified installed add-on directory can be the source of truth; state clearly that subsequent changes will use this location;
- If you cannot determine the source of truth, confirm first. Do not make the same change in both copies or overwrite newer code with an older copy.

Before modifying anything, read the target project's rules and current uncommitted changes, and keep only context relevant to this task. Existing user changes are not template residue; do not overwrite or clean them up.

A confirmed demo frontend remains the source of truth even when its source lives in an artifact directory; do not discard it as a cache or replace it with a rewritten compressed artifact. Handle the locations and deletion guidance for artifact-directory reuse, additional downloads, diagnostics, and screenshots according to [“Manage downloads and build artifacts” in `SKILL.md`](../SKILL.md#4-manage-downloads-and-build-artifacts); this does not change the long-term source or normal build location of the project.

## 3. Preserve project choices

- Keep the existing directory structure, add-on ID, display name, window entries, naming, and frontend technology;
- For an existing site or web project being added to this add-on, follow [14](14-web-migration.md) for the page and its acceptance.
- When adjusting a port's transparency or which areas receive mouse input, use the [interior transparency guidance](14-web-migration.md#decide-whether-an-interior-background-should-be-transparent) and its Blender checks for the affected states. Continue with the existing add-on and its chosen delivery mode.
- When the user requests design from a reference image, continue modifying the same add-on and apply [13](13-image-recreation.md) as well. The image changes the visual constraints of the current UI; it does not trigger a template, new add-on, or new frontend project;
- Continue using an existing React, Vue, Svelte, Vite, or other toolchain. Do not introduce Node or a frontend framework into a plain HTML/CSS/JS project for an ordinary change;
- Without the user's explicit request, do not upgrade the embedded framework, replace build tools, change the add-on format, or recreate the add-on;
- Check the support boundary in reference 00 when an older 0.x copy affects this task. If confirmed retired, proactively explain the upgrade needed and obtain authorization for that scope. A local UI change does not authorize replacing the framework, and a missing runtime download alone does not establish retirement;
- Before modifying a build artifact, locate its corresponding source. When maintainable source exists, do not maintain compressed JavaScript or CSS directly over the long term;
- If only compressed artifacts exist and the source cannot be found, do not treat speculative reverse engineering as ongoing development; explain the limitation and ask the user to provide the source.

Read only the pages, window entry points, action/state/resource wiring, and Blender-side logic modules connected to the target function. Do not expand a local request into a whole-project refactor or audit.

## 4. Implement incrementally within the existing boundary

- The page handles presentation and interaction; action/state/resource form the connection layer; existing Blender functions and data models remain the source of truth;
- Wiring should call existing add-on capabilities instead of copying a second implementation into the page or handler;
- Prefer extending existing windows, modules, and build entry points. Add a file or window only when its responsibility is genuinely independent;
- For a large new page, multiple workflows, complex information architecture, or unclear product behavior, analyze and split out a small target that can be accepted independently, then ask the user to confirm it.

Ongoing development does not mean designing the entire product automatically. For users who do not write code, confirm only decisions that change the result, such as the function's effect, entry point, and interaction flow; determine API, directory, and wiring details from the project's current structure.

“Build another demo window” in this add-on keeps its existing target. If the demo brings in an existing website, carry forward its original interactions under reference 14. For an interface design demo, keep the goal and confirmed Blender operations from reference 11. Ordinary page changes, troubleshooting, and ongoing feature development do not inherit a demo feature count; preserve existing functionality and connect only the functionality needed for this request.

## 5. Validate affected paths

1. Run the target project's existing relevant checks or build command; do not create a parallel checking system.
2. For page changes, run `python3 <skill-directory>/scripts/check_page.py <add-on-directory>`; for a project with a frontend build, first generate the actual page artifact with the existing command, then check that artifact.
3. For Python wiring changes, check syntax and the directly affected action/state/resource behavior; run regression checks only for the paths touched by this change.
4. When a real window opening is needed, follow the preview boundaries in `SKILL.md`; if the target Blender is already running, do not start a second normal user instance.
5. For packaging or distribution, read 40 again; completing development does not automatically mean formal delivery.

Report the facts separately: source changed, build artifacts updated, static checks passed, a real window opened, real interaction verified, and a formal package delivered. For Blender operations, page feedback does not substitute for an actual object change. Without authorization, do not perform scene changes for the user; state clearly which operations and expected results remain unverified and must be accepted by the user.

## Common mistakes

1. **Treating a short request as a new add-on** — once the target is identified, continue inside the original project.
2. **Editing the source and installed copy at the same time** — keep one source of truth and update the other side through the existing sync or installation process.
3. **Rebuilding an existing project from a template** — templates are for new projects; ongoing development preserves the existing structure.
4. **Upgrading the framework or frontend route as a side effect** — those are separate decisions and require an explicit request.
5. **Rewriting add-on logic in the wiring layer** — existing Blender logic continues to own the core behavior; Web wiring only adapts it.
6. **Treating a large feature as one local edit** — first split out a small target that can be accepted independently and obtain confirmation.
