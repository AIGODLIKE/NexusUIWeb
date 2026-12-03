# 05 Frontend Selection

## When to use

- Choose an implementation path before writing a page;
- The user names a UI library, visual style, or frontend framework;
- Third-party frontend dependencies need to be downloaded, included in an extension package, or vendored locally.

For a web migration, start with [14](14-web-migration.md). A live site runs its own frontend. When bundling, keep the original project’s toolchain or usable production build. The choices below apply when selecting or adding frontend technology.

## Three paths

### Path 1: Plain HTML, CSS, and JavaScript (default)

No build step is required. This is the best fit for demos and ordinary small windows. During continued development, edit the project’s existing maintainable pages directly; start from `assets/plugin-template/web/` only for a new task. Do not replace an existing page with the template or introduce a frontend toolchain for a handful of components.

### Path 2: Directly deployable third-party files

Choose this path only when the library’s official distribution provides CSS, classic scripts, or an ES module build that browsers can use directly. Put explicitly versioned files and their actual dependencies in the page directory’s `vendor/`, and reference them from the page with local relative paths.

- Read the official installation documentation, package entry points, and dependency notes first; do not infer from a library name that it has a UMD or global-variable build;
- Vendor fonts, icons, and images referenced by CSS locally as well; check `pointer-events` on decorative overlays;
- Configure a Chinese fallback font for a Chinese interface;
- Do not use an `empty` loader to swallow CSS, and do not use duplicate CSS to hide a resource-path error.

### Path 3: Frontend project build

Use this path when a library requires bundling or when the project already uses a frontend toolchain such as React, Vue, Svelte, or Vite. First distinguish the task type:

- **Continued development**: Keep using the project’s existing source directory, package manager, lockfile, build configuration, and output directory; do not create a temporary replacement project or rebuild from the Skill template.
- **A long-term new project explicitly adopting a frontend toolchain**: Keep maintainable source, dependency manifests, the lockfile, and build configuration, and make the production build output to the add-on’s page resource directory. The source project may remain in the development project, but it must not enter the Blender ZIP.
- **A quick demo or one-time build**: First determine the artifact directory according to [SKILL.md “Managing Downloads and Build Artifacts”](../SKILL.md#4-manage-downloads-and-build-artifacts), then copy `assets/frontend-template/` into its `build/`; the add-on receives only the final static output.

The one-time build commands for the Skill template are:

```bash
npm ci
npm run build
```

The template pins the Node version range, Vite version, and lockfile. When adding a dependency, use an explicit version and update the lockfile. Wherever the source lives, `web.local_app(...)` may point only to production static pages that browsers can open directly; it must not point to frontend source, a development server, or a bare package import. `node_modules/`, build caches, and development source must not enter the release ZIP. Global dependency installation is forbidden.

Trusted local pages support classic scripts and ES modules, but not bare package-name imports; the build tool must bundle dependencies into the output. When Vite or similar output is deployed in a resource-root subdirectory, keep a relative resource base (for example, `base: "./"`) so resources resolve relative to the entry point. When maintainable source exists, edit the source first and rebuild; do not maintain minified output directly over the long term.

When a library has only a module entry point but does not require a long-term project, you may also create a minimal one-time bundling directory in the artifact directory above and use an explicitly versioned esbuild to produce browser output. Handle the location, disk usage, and deletion impact according to `SKILL.md`; do not put one-time toolchains in the add-on.

## How to choose a library

Do not maintain a list of “default recommended libraries.” Frontend ecosystems and distribution formats change, so decide from the current requirements:

1. Prioritize a library the user named; locate its official repository or documentation first, and ask the user for a link if you cannot find it.
2. Choose a stable version by default. If only a prerelease meets the requirements, explain that to the user first and include any affected hidden UI in real acceptance checks.
3. Determine the browser entry point, styles and assets, `peerDependencies`, whether a build is required, bundle size, and license.
4. Pin direct dependencies to explicit versions and keep the lockfile; pin transitive dependencies separately only when a real compatibility failure proves it necessary.
5. Choose the lightest path that meets the requirements. Do not introduce a heavy framework merely because it is popular.

The framework’s page adapters are in `nexus_web/websdk/` within the framework copy: Vue, React, and Svelte state adapters, plus the Fabric.js resource adapter. Copy them into the page directory only when the corresponding framework or resource type is actually used; use `references/96-page-sdk-reference.md` for the available names.

## Understanding visual character

When the user names a component library for its style, look at the official showcase before writing the page, then read the design guidelines or official style Skill as needed. Installation instructions and the parameters of a few components are not enough to understand its visual language. Study only the material relevant to this page; do not traverse every component or create a library-specific catalog.

- From the overall composition, typography, signature components, textures or illustrations, and state feedback, select representative characteristics suited to this use and organize the page around them rather than merely changing the colors; using every component is not required. During continued development, adjust only the interface changes approved for this task.
- Verify components, properties, and assets against the actual version in use. Prefer the library’s theme variables and component combinations to retain its character, and avoid custom styling that erases its silhouette, texture, or state feedback; design the shell and theme content separately when the library does not cover them.
- Upstream style materials are references for design and component usage. They do not override the user’s requirements, add-on ownership, local page resources, or host-window rules, and they do not require installing another Skill. When no usable showcase or visual capability is available, implement from verifiable documentation and mark what was not verified; do not invent library characteristics or switch libraries without authorization.

## Third-party library integration steps

1. **Confirm source and style**: Verify the official organization, domain, and package name. When visual style is involved, understand the visual character as described above instead of checking installation instructions alone. Do not treat repository webpage HTML as source code to download.
2. **Confirm the distribution format**: Read the official installation instructions, release package, and `package.json` `exports`, `browser`, `module`, and `peerDependencies` before choosing one of the paths above.
3. **Prepare dependencies**: For continued development, use the project’s existing dependency directory and lockfile; put additional one-time downloads and builds in the artifact directory above. Record the exact versions of new direct dependencies and required peer dependencies.
4. **Keep the host shell**: A third-party library is responsible only for the part it actually renders. Even after replacing the whole page, satisfy the transparent-window hit, drag, and close requirements defined in reference 30; when the page has a close button, keep its wiring in a separate external script so it still works if the application framework fails. If a strict recreation’s source image has no close control, switch to the explicit implementation in reference 13 and perform the required real acceptance check for the external toggle.
5. **Static check**: Run `python3 <skill-directory>/scripts/check_page.py <add-on-directory>`. Resolve errors, review `remote_resources` for network requirements and manually verify any unresolved local entries. `coverage_complete` refers to applicable local static checks. Use `--offline` for an offline deliverable and confirm its required interactions offline.
6. **Real check**: Confirm that the window actually presents the library’s visual character. Open the dropdowns, dialogs, overlays, and tooltips used in this task, and verify that their contents are nonempty and clickable. Close the window through the current close path and open it again.

When a Web Component is placed inside a `data-nexus-drag` region, add `data-nexus-no-drag` to the component host. Prefer a native `button` for critical entries such as closing the window, so the host can recognize the interactive area without depending on Shadow DOM internals.

## License boundaries

Keep demo handling lightweight: review the official license and retain any attribution and license text required upstream. If commercial use is explicitly restricted, mark the result as a local noncommercial demo. Stop only when the license explicitly forbids the intended use. When the user requests an extension package or distribution, switch to reference 40 for delivery checks; do not create another license process in other topics.

Prefer locally bundled, explicitly versioned page dependencies for offline use and reproducible previews, including quick demos. This is an authoring recommendation, not a framework ban on online resources: trusted local pages can load online scripts, styles, fonts, media and APIs within the existing page policy. If the requested feature depends on online resources, state its network requirements and verify them; do not promise offline operation. Keep upstream licenses with any files actually bundled.

## Third-party library wiring example

```html
<link rel="stylesheet" href="vendor/library.css">
<main data-nexus-window>
  <header data-nexus-drag>
    <span>Window Title</span>
    <button id="close" type="button" data-nexus-no-drag>×</button>
  </header>
  <section id="app"></section>
</main>
<script src="vendor/library.js"></script>
<script src="host.js"></script>
<script src="app.js"></script>
```

`host.js` handles only critical host behavior such as closing; `app.js` initializes the third-party library and application interface. This is the default form with a page close button; do not fabricate one when the narrow exception in reference 13 applies. Tags, global names, or module imports for a specific library must come from its current official documentation; do not copy this placeholder literally.

## Common mistakes

1. **Assuming from memory that a library has a global build** — verify its current official distribution format first.
2. **Using a frontend source project as the page entry point** — `local_app` accepts only static output that can be opened directly; long-term projects still keep the source project on the development side.
3. **Treating a successful build as proof that resources are complete** — also check the real entry-point resource closure and what is actually rendered.
4. **Letting the application framework own the close button** — if initialization fails, the window may then be impossible to close; load host wiring separately.
5. **Looking only at the initial screenshot** — actually open hidden menus, dialogs, and overlays.
6. **Using a CDN in a demo to save one step** — network access, version drift, and CSP can all change the result; vendor dependencies locally from the start.
7. **Editing minified output when source exists** — the change cannot be rebuilt reliably; return to the source of truth and run the existing production build.
