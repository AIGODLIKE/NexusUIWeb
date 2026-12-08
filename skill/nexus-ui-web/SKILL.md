---
name: nexus-ui-web
description: "Bring an existing website or web project into Blender as an add-on. Preserve the original page. When a migration request supplies a URL without choosing a mode, ask local or live before planning. Prefer local when feasible. Also use for user add-on UI design, screenshot recreation, quick demos, continued development, scoped integration, troubleshooting, and packaging when Nexus UI Web is requested or no UI technology is specified. Choose by the requested target even inside the framework workspace. Excludes framework maintenance, traditional bpy-only UI, and tasks without a UI."
---

# Nexus UI Web Add-on Development

To adopt runtime updates from framework 0.2.9, refresh the complete embedded framework and its template file list, then release the add-on once. Later compatible component updates use Blender’s installation card. Original 0.2.8 add-ons still need their exact CEF build when used alone.

Official website: [https://nexusui.studio/](https://nexusui.studio/). Official source: [https://github.com/AIGODLIKE/NexusUIWeb](https://github.com/AIGODLIKE/NexusUIWeb). The complete Skill is in [`skill/nexus-ui-web`](https://github.com/AIGODLIKE/NexusUIWeb/tree/main/skill/nexus-ui-web); report framework issues through [GitHub Issues](https://github.com/AIGODLIKE/NexusUIWeb/issues). Follow reference 00 when obtaining framework sources; an existing add-on keeps its embedded copy unless an upgrade is authorized.

Use Nexus UI Web to bring existing websites and web projects into Blender. Preserve the original page and what people can do with it. Also use it to design new interfaces or extend user add-ons. This entry point contains the boundaries shared by all tasks. Read only the relevant topic under `references/`; do not load every reference at once.

## Applicable Targets

- Decide from the target the user requested, not from the current working directory. Use this Skill when creating or continuing a user add-on outside the framework repository, even when the session happens to be inside the framework repository; the user does not need to add that this is “a test as an add-on author.” “Make a demo” does not mean “add an official example.”
- If the user asks to maintain the Nexus UI Web framework repository itself, its root extension, official examples, documentation, quality checks, build or release process, runtime component, or this Skill, exit this Skill and follow the target repository's rules. Synchronizing the Skill after a framework change is also framework maintenance. Do not continue reading topic references, run Skill scripts, apply templates, or launch Blender.
- Every write produced by this Skill must stay outside the framework repository, including add-ons created to test the author workflow, temporary files, and diagnostics. A user add-on that embeds its own `nexus_web/` framework copy is not the framework repository. You may consult public framework interfaces and official examples read-only, but must not treat either as a write target or as the user add-on's entry point.

## When the user brings a website or web project

A migration keeps the **same** frontend in either mode. Online loads its URL. Local loads original page files on the user's machine and may still use online services. Rebuilding a similar game or interface is a separate design request.

- **A URL with “move this website into Blender” or “tell me your plan first”:** The first decision belongs to the user. Ask one question and wait, for example: “我建议优先尝试把原网页文件装到本机。你想这样做，还是在 Blender 里直接打开原站？” That is the complete first step, including for a game or a demo. After the user chooses local, establish which original files they can supply or use and whether they intend to redistribute them. If material is missing, identify it before proposing a change of product.
- **Recommendation:** Start with local files, including for a machine that has internet access. Recommend live by preference only with evidence that the actual page is lightweight and quick to become usable. If evidence is missing, leave local as the first choice. If an essential feature genuinely requires the live origin, explain the specific limitation and ask whether live is acceptable. Missing a published ZIP, convenience, and having internet access do not establish that limitation.
- **Already chosen:** “Package this web project” selects local. Local describes where the frontend lives; add a disconnected-first-launch requirement only if requested. “Open the live site inside Blender” selects online. For a website entry added to an existing Nexus add-on, open the site in that add-on’s Blender window, preserving its existing entries. Open the system browser when the user requests an external link. Proceed with the selected route without asking again. For feasibility questions, explain what the source supports before creating anything.

With the route known, use [web migration](references/14-web-migration.md). For a trusted local floating page, default to the starter's rounded outer edge and the page's original interior and interactions. After inspecting the page, offer transparency for a particular area or stage only when it would fit the content and the chosen route supports it. Preserve or adapt the outer shell when replacing the demo HTML. Keep sidebar opening feedback for local and live launches.

Use the target rules below to decide where to put the window. A request to design a new interface inspired by a site follows the design workflow.

## Core Model

- Each add-on embeds its own `nexus_web/` framework copy. The runtime component is installed in a shared per-user directory and used by every add-on.
- Use the framework's official installer for runtime downloads. It selects a package matching the platform and the framework copy's compatibility requirements from its configured manifest. See reference 00 for installation and updates.
- `register_provider()` registers the framework copy, and `bind()` returns the add-on handle. During unregister, call `dispose()` before `unregister_provider()`.
- `web.*` creates Python declarations. Open a single window with `plugin.open_window(key, spec)`. Supply `target=web.area_target(...)` to select editor areas.
- To display an external HTTPS website in Blender, pass `web.remote_page(url)` to `web.window(...)`. For a loopback HTTP(S) development server use `web.dev_server(url)`. Both run the site's own interactions without access to the Blender bridge.
- A trusted `web.local_app(...)` page receives `acquireNexusWebUI()`. Its SDK provides actions, state, resources, events, connection status, interaction methods and a command to close its own window. Basic resource access and file selection are built in. Copy additional scripts from `websdk/` for the adapters or higher-level file helpers you use (references 21, 22 and 96).
- Actions are asynchronous requests from the page to Python. Declare the affected state keys with `invalidates` to refresh them after a successful action. When other code changes their data, signal the change with `bridge.state.invalidate(key)`. Resource publication returns a reference.
- File drop and file-list paste work by default for accepted files. Import declarations can set limits, enable host handling of clipboard images, or allow recursive directory imports. A window accepts one of `external_files` and `resource_io`. The latter requires a trusted local page.
- The minimum Blender version is 5.0.0 on Apple silicon macOS and Windows x64. The shared template declares this minimum for both platforms; report actually tested versions separately and do not assume every later Blender version is compatible. Create new projects only as modern Blender extensions.
- Support follows formal releases: during 0.x, maintain only the latest formal version; each successful new formal release retires older 0.x versions, and formal 1.0 retires all 0.x. Old runtime downloads may disappear. Verify the target framework against confirmed official release information before diagnosing a missing package; follow reference 00 for an authorized upgrade. A local highest version or a missing package alone does not prove retirement.
- The framework is in 0.x: compatibility between 0.x versions or from 0.x to 1.0 is not promised. Starting with the formal public release of 1.0, later 1.x releases must preserve public-API use both when authors replace an older 1.x copy and when plugins keep older 1.x copies alongside newer ones. Do not infer compatibility from the add-on's own version; see reference 00 before an authorized framework upgrade.
- The Skill's instructions, references and scripts use Apache-2.0. Retain its [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md) when redistributing it. The Blender starter template retains its own GPL-3.0-or-later license and notice. For an add-on's licenses and corresponding-source delivery, use reference 40.

## Start a Task

### 1. Identify the Write Target First

- If the request continues work on an add-on already identified in this or an earlier turn, keep that target and modify only that project. For a project that already uses Nexus UI Web, read [32-continue-development.md](references/32-continue-development.md). For a project that does not, read [31-integrate-existing-addon.md](references/31-integrate-existing-addon.md) only when the requested integration is small and clearly bounded. Analyze and split a complex migration; do not implement it automatically.
- If “my add-on,” “this add-on,” or “the current add-on” cannot be located, or multiple candidates exist, ask one consolidated question and do not create anything. If the current workspace contains exactly one clearly identifiable user Nexus add-on and the request plainly continues it, verify its identity and continue. The framework repository and official examples are never candidates.
- A request to bring a website or web project into Blender implies a new standalone add-on when no existing target is indicated. The web project is the input. If the user wants to keep a previous edition and create another, choose a distinct add-on ID and directory. Also create a standalone add-on when the user explicitly asks to create one from scratch, or asks for a demo window—for example, “make a Blender demo window with this component library”—and the context does not point to an existing add-on or an official example. The user does not need to say “standalone add-on” or “test the Skill.” A style, library name, image, or “use your judgment” without any creation intent is not enough to create a new target.
- If neither an existing target nor an intent to create one can be confirmed, ask only which add-on to modify or whether to create one. Do not write anywhere first.
- A new add-on targets the highest launchable local Blender version meeting the current platform's minimum by default (macOS 5.0, Windows 5.0). Follow a supported version explicitly chosen by the user. Before writing, run `python3 <skill-directory>/scripts/check_target.py <absolute-new-add-on-path>` and proceed only when `ok=true`. Never overwrite an existing target through the new-add-on workflow.

### 2. Check the Environment Only When Needed

Run the environment check once per session before creating an add-on, locating or copying the framework, choosing a Blender version, installing the runtime component, or performing a real preview:

```bash
python3 <skill-directory>/scripts/check_env.py
# If the user provided a framework location, append: --extra-path <directory>
# For a known portable/nonstandard Blender, append: --blender <executable>
```

For a static review, or when editing a specified add-on without previewing it yet, work on the target code first and defer this check until one of the actions above becomes necessary. `ready` means only that the static structure is present; it does not prove the environment works in practice. Read [00-environment.md](references/00-environment.md) for routing. Installing the runtime component requires the user's explicit approval first; then use the official installation entry point reported by the environment check.

### 3. Narrow the Request

- **Continue development:** Preserve the target project's structure, toolchain, identity, and framework version. Confirm only information that changes the feature result, entry point, or interaction flow. For a large new page, a feature spanning several workflows, or an information architecture redesign, first isolate one independently verifiable objective and ask the user to confirm it.
- **Quick demo:** Enter this path after step 1 has established that the task creates a new interface demo, quick preview, or design experiment. Do not ask unrelated product questions. Default to the add-on's own Sidebar (N-panel) entry, a size driven by the content, plain HTML/JavaScript, and a local preview. Design the visual presentation together with a real Blender operation explicitly triggered by the user. Follow [11-quick-demo.md](references/11-quick-demo.md) for design, operation scope, the visual-only exception, and acceptance.
- **Image recreation:** This is a visual mode layered onto an existing task, not a reason to create an add-on. First use step 1 to decide whether to continue the same add-on or create a standalone demo, then read [13-image-recreation.md](references/13-image-recreation.md). Receiving an image must not change the target project.
- **Create a complete add-on from scratch:** Consolidate questions about the window entry point, purpose, size and visual style, Blender data exchange, and distribution only when the answers would materially change the result.
- **Limited integration, troubleshooting, or packaging:** Ask only for information necessary to locate and complete the current task; do not apply the full product questionnaire.

The complete add-on template is only for new projects. It supplies fixed provider registration, manifest, and window-opening foundations; adapt its title, content, and visuals to the current request. For a new project, first copy `assets/plugin-template/`, then use `scripts/copy_framework.py` to copy the framework according to the template manifest. Never copy the entire repository or the entire `nexus_web/` directory verbatim. Do not apply the template during continued development. During limited integration, take only the specific pieces identified in reference 31; never overwrite an existing project with the template.

### 4. Manage Downloads and Build Artifacts

When the user names a third-party library, that is authorization to obtain that library. Explain any additional dependency separately. Never install dependencies globally. Obtain confirmation before a download is expected to exceed 1 GiB. Use only [05-frontend-options.md](references/05-frontend-options.md) for third-party selection, versions, local vendoring, and licensing. The following artifact-directory rules apply across all topics:

- **Default location:** Put additional downloads, extracted files, one-off builds, diagnostics, generated or edited image assets, retained screenshots, and visual comparison results into one **artifact directory** outside the add-on. By default, create a clearly named, nonconflicting task folder on the current user's actual Desktop. Use another location only when the user explicitly chooses where these artifacts should be saved. An automatically allocated session directory or the current working directory does not count as a user-selected location. If the Desktop does not exist, is not writable, or cannot be identified, ask first; do not silently choose another location.
- **Reuse across iterations:** Reuse the established artifact directory for later iterations of the same demo instead of creating another one for each conversation turn. If older artifacts are in the wrong location, ask how to handle them; do not move or delete them unilaterally. Pass the chosen directory explicitly to download, build, image-generation, screenshot, and preview operations instead of relying on a session default. Diagnostics, assets, and screenshots may use subdirectories, but must remain under this one directory.
- **Classify contents correctly:** Separate source projects, diagnostics, assets, screenshots, and other purposes. Source, dependency manifests, and lockfiles are materials needed for continued development, not cache. Call dependencies or build outputs reproducible artifacts only when they can in fact be obtained or generated again; do not describe an entire project as “safe to delete after use.” The add-on receives only the final runtime files and must not depend on page resources inside the artifact directory.
- **Preserve existing project boundaries:** A long-lived project keeps its existing source location, package manager, lockfile, and normal build directory. Do not move it to the Desktop or create a parallel project. Only additional one-off materials follow the location rules above. Add-on and runtime installation locations, tool-managed internal caches, and short-lived intermediate files are unchanged. Download, build, and preview outputs explicitly requested by the agent are not internal-cache exceptions.
- **Report location and deletion impact:** Before preparing artifacts, state the exact directory. Before downloading or building, report the estimated space use. At the end, provide a link that opens the directory, its actual size, and the effects of deletion, distinguishing effects on the installed add-on from effects on future development. The user decides whether to delete it; never clean up these artifacts without an explicit request.

## Task Routing

| Task | Read |
|---|---|
| Bring an existing website or web project into Blender | [14-web-migration.md](references/14-web-migration.md) |
| Environment, framework source, runtime installation | [00-environment.md](references/00-environment.md) |
| Frontend approach, third-party libraries, licensing | [05-frontend-options.md](references/05-frontend-options.md) |
| Continue an existing Nexus add-on | [32-continue-development.md](references/32-continue-development.md) |
| Create a complete add-on from scratch | [10-create-addon.md](references/10-create-addon.md) |
| Create a standalone quick demo | [11-quick-demo.md](references/11-quick-demo.md) |
| Sidebar, menu, button, shortcut, or other entry points | [12-entry-points.md](references/12-entry-points.md) |
| Reference image, screenshot recreation, or high-fidelity reproduction | [13-image-recreation.md](references/13-image-recreation.md) |
| Actions and state | [20-actions-and-state.md](references/20-actions-and-state.md) |
| Images, meshes, and files entering the page | [21-resources.md](references/21-resources.md) |
| Drop, paste, import, and export | [22-file-interaction.md](references/22-file-interaction.md) |
| Size, transparency, dragging, multiple windows, and navigation | [30-windows-and-layout.md](references/30-windows-and-layout.md) |
| Limited integration into an add-on without Nexus | [31-integrate-existing-addon.md](references/31-integrate-existing-addon.md) |
| ZIP packaging and delivery | [40-packaging-and-delivery.md](references/40-packaging-and-delivery.md) |
| Development refresh and self-checks | [41-development-and-debugging.md](references/41-development-and-debugging.md) |
| Blank windows, unresponsive actions, and other failures | [50-troubleshooting.md](references/50-troubleshooting.md) |
| Events, multiple clients, and multiple instances | [90-advanced-usage.md](references/90-advanced-usage.md) |
| Python public API | [95-python-api-reference.md](references/95-python-api-reference.md) |
| Page SDK | [96-page-sdk-reference.md](references/96-page-sdk-reference.md) |
| Locate official examples | [97-example-guide.md](references/97-example-guide.md) |

## Nonnegotiable Page and API Boundaries

- Window edge resizing is opt-in and defaults off. Enable `resizable=True` only for an explicitly requested resizable window; using a component library alone is not a reason. The host owns resizing and input; the page owns responsive layout. See reference 30.
- A new Sidebar (N-panel) window button toggles the same window by default—open, close, then open again—regardless of whether the page also has a close button. Preserve the template's existing logic. Do not change it into a toggle when the user explicitly requested an open-only entry or automatic opening at startup, or when an existing entry already has established behavior. See reference 12 for wiring and reference 30 for toggle implementation and acceptance.
- For a transparent trusted local page, provide a `data-nexus-window` hit shape, a `data-nexus-drag` drag handle, and an entry that calls `webui.window.close()` by default. An explicit Python `transparent=True/False` takes precedence over the local HTML hint (reference 30). Put the close wiring in a standalone external script that does not depend on React, Vue, or another component runtime. Reference 13 defines the image-recreation exception for a source without a close control and a verified external toggle.
- Shallow native interactive elements inside a drag region are automatically excluded from dragging. A third-party control in Shadow DOM must mark its component host with `data-nexus-no-drag` or move outside the drag region. Use the corresponding `check_page.py --allow` exception only when the user explicitly rejects an obligation, or when the narrow no-page-close exception in reference 13 applies.
- The local-page CSP blocks inline executable JavaScript and inline event handlers such as `onclick`. Use external scripts for code. Inert data blocks, such as `<script type="text/plain">`, can stay in the HTML.
- Run `python3 <skill-directory>/scripts/check_page.py <add-on-directory>`. Resolve reported problems. `coverage_complete` describes the applicable local static checks. Inspect unresolved local entries manually. Verify windows listed under `nonlocal_windows` by opening and using their pages in Blender. Review `remote_resources` for network requirements and use `--offline` when the plugin must work offline. Exercise its required features offline as well.
- Use the public top-level names in `nexus_web`, the public `nexus_web.web` namespace, public panel helpers in `nexus_web.ui`, and the public runtime installation command. Keep the embedded `nexus_web/` intact and use `examples/` only for reference.

## Real Preview and Acceptance

Use this command for a normal-user preview. Isolated installation and offline first-use acceptance are separate checks under references 40 and 14.

```bash
python3 <skill-directory>/scripts/preview_blender.py start \
  --blender "<target-blender-executable>" \
  --extensions "<target-extensions-directory>" \
  --workspace "<artifact-directory-or-subdirectory>" \
  --plugin "<add-on-id>" \
  --operator "<window-open-operator-id>"
```

The five required arguments come from the checked target and the add-on itself:

- `--blender`: the selected target Blender executable. By default use `blender.recommended.app_path` from `check_env.py`; for a user-selected version, use the matching `blender_apps[].path`.
- `--extensions`: the selected target version's `extensions_dir` from the same environment report entry. It is the directory that contains `user_default/<add-on-id>/`.
- `--workspace`: the existing writable artifact directory selected under “Manage Downloads and Build Artifacts,” or one of its subdirectories.
- `--plugin`: the target add-on ID from its `blender_manifest.toml`, matching its installed directory name under `user_default/`.
- `--operator`: the `bl_idname` of the operator that opens the target window. For an add-on that also opens automatically, follow reference 12 and pass its open-only operator rather than a Sidebar toggle.

The script creates `diagnostics/` under `--workspace`, first persistently enables the target add-on in a short-lived background process, then cold-starts the normal user GUI and waits until diagnostics finish, the GUI exits early, or the operation times out. Never run the internal `_preview_worker.py` directly or temporarily enable the add-on in the final GUI.

1. If the target Blender version is already running, stop. Do not run the command, start a second normal user instance, or treat the existing session as a substitute for the scripted preview. Ask the user to close the existing instance through Blender's interface before continuing, or leave the preview to the user.
2. State that the add-on is persistently enabled in normal Blender and an open-window request succeeded only when the preview report has `verified=true` and `diag.json` simultaneously reports `ok=true`, `persistent_enabled=true`, and a successful operator result. If the GUI exits early, the operation times out, or diagnostics are incomplete, stop immediately and report according to reference 50. Do not substitute the launcher, manual enabling, or another window-opening route. Leave normal Blender and the window open after the preview. Only the user may close normal Blender through its interface.
3. With reliable visual access, inspect the window directly. With reliable interaction capability, also exercise the close path, dropdowns, dialogs, overlays, and tooltips. For a toggle entry, follow reference 30 and use the same button to open, close, and open again; closing from the page does not substitute for the button's second click. At the first sign of unexpected click-through, coordinate offset, or an uncertain result, stop and hand acceptance to the user.
4. Without reliable visual or interaction capability, do not invent screenshot or click automation. Stop after persistent enablement and a successful open-window request, and explicitly leave visual and interaction acceptance to the user.

Distinguish these five states precisely:

- The page has been generated.
- The add-on has been persistently enabled and an open-window request succeeded.
- The window was directly observed and visually inspected.
- Real interaction was verified, or explicitly remains for user acceptance.
- The release package was built, validated, and installation-checked.

For a web migration, verify the original interactions under reference 14, including a migration delivered as a demo. For other tasks, a quick interface demo follows reference 11, creation from scratch follows reference 10, continued development follows reference 32, and limited integration follows reference 31. Formal delivery of any add-on also follows reference 40. A local troubleshooting task verifies only the repaired path and its direct regression risk. Never claim the interface is complete without directly observing the window contents or receiving user confirmation. Never claim the add-on is usable or formally delivered before reaching the corresponding level.
