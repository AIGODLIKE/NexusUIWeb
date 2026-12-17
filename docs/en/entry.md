# Entry Boundary

This document only defines Nexus UI Web's public entry points, lifecycle ownership, and the boundary with Core. Resources and permissions, window input, the communication protocol, runtime architecture, and quality gates are each covered in their own companion documents.

## Positioning

Nexus UI Web is a standalone Blender Web window runtime library:

- The Blender extension ID is `nexus_web_ui`.
- The Python package is `nexus_web`.
- The product display name is `Nexus UI Web`.
- It provides standalone Web windows and lifecycle management for add-on authors.

Nexus UI Web works independently of NexusUI (Core). Each framework manages its own interfaces and runtime.

A single Blender plugin may use both Core and Web, but each framework needs its own window. One window cannot mix Core widgets, Core layout trees, Core popups, legacy Core Web content, and Nexus UI Web content.

## Minimal Example

A plugin window's page entry is a packaged local static web page, not a Node.js / Vite / React / Vue development project itself. Developers may build the UI with any frontend toolchain, provided the shipped output consists of browser-openable `index.html`, JavaScript, CSS, and assets placed inside the plugin resource root for `web.local_app(...)` to load.

The main document uses a virtual-localhost `http://<local_origin>/<relative path>` address intercepted internally by the runtime component, without starting a server or listening on a port. Modern builds, including `type="module"` entries and static chunks, load directly. A default Vite `dist/` can serve directly as the `web.local_app()` resource root and load its `index.html`; when the entry is below a wider resource root, Vite's default `base: "/"` points at that wider root, so use `base: "./"` for entry-relative resources.

This fragment runs inside an add-on package that embeds the framework and uses relative imports. It assumes the add-on has registered its provider as described in "Extension Lifecycle" and runs from an operator callback after the Blender interface is ready:

```python
from pathlib import Path

from .nexus_web import bind, web

web_plugin = bind("my.addon", root=Path(__file__).parent)
spec = web.window(
    web.local_app("ui/index.html"),
    title="My Web Window",
    size=web.window_size((640, 420)),
    placement=web.window_placement("top_right", margin=(24, 24)),
)
web_plugin.open_window("main", spec)
```

When the page needs to call back into Blender-side actions, register an action with the same `web_plugin.bridge()`; when you need to control page navigation, use the same `web_plugin.browser("main")`. Call `web_plugin.dispose()` when the plugin is unloaded or reloaded. The plugin must also register its provider candidate from its own `register()` / `unregister()`; see the "Extension Lifecycle" section.

To narrow accepted types / gestures, declare a window policy explicitly on the local page (without a declaration the framework default policy applies):

```python
spec = web.window(
    web.local_app("canvas/index.html"),
    size=web.window_size((960, 640)),
    external_files=web.external_files(
        accept=("image/png", "image/jpeg", "image/webp", "image/gif", "image/svg+xml"),
        gestures=("drop", "paste"),
    ),
)
```

## Recommended Entry

The recommended entry for plugin authors is:

```python
from .nexus_web import bind, web
```

Top-level imports of `nexus_web` must stay lightweight: importing declaration objects and facades is allowed; starting the helper, loading CEF, loading the native bridge, and creating a WebRuntime are not. The runtime, host, browser control, and WebUI bridge are entered lazily only when a concrete capability is called.

`web` is the declaration namespace; its functions only construct immutable declarations and never open windows:

- `web.local_app(...)`: declares a plugin local page; when `root` is not passed explicitly it relies on `bind(..., root=...)` for the default resource root; during development, `auto_reload=True` gives an automatic full-page refresh once resource changes settle.
- `web.dev_server(...)`: declares a loopback dev-server page; the page renders as an ordinary browser page without WebUI bridge injection.
- `web.remote_page(...)`: declares a remote HTTPS page; the page renders as an ordinary browser page without WebUI bridge injection.
- `web.window_size(...)`: declares the initial viewport and size bounds. User resizing defaults off; explicit `resizable=True` enables edge gestures on the window rectangle. Independent `auto_fit=True` enables dynamic fitting to editor space and defaults off; see [window input](input.md#optional-dynamic-space-fitting).
- `web.window_fill(...)`: declares a host-managed fill-area mode that occupies the editor `WINDOW` region from the first frame and resizes in place across fullscreen toggles, area splitter drags, sidebar toggles, and display-scale changes; `avoid_side_panels` defaults to `False` and can be set to `True` to stay clear of overlapping T/N panels. Mutually exclusive with `placement`, `resizable`, and `auto_fit`; see [window input](input.md#area-filling-mode-and-in-place-layout-updates).
- `web.window_placement(...)`: declares a nine-grid placement intent inside an Area.
- `web.window_position(...)`: declares host-local coordinates.
- `WebPlugin.set_window_layout(...)`: updates an open window's size, fill mode, or placement in place without closing the window or reloading the page, preserving automatic display scaling and reconciling fullscreen Area ownership first.
- `web.browser_state(...)`: declares the browser-state reuse scope; current scopes are `plugin`, `client`, `window`, `ephemeral`, and `named`.
- `web.area_target(...)`: declares the target-area strategy of one window-opening action; current scopes are `current` and `same_type`, and the existing-instance policy is `error` or `reuse`.
- `web.external_files(...)`: optionally narrows a window to an explicit whitelist of drop / paste gestures and types; without it, the window accepts drop / paste under the framework default policy. A window never declares both `external_files` and `resource_io`; see the "Resource IO" section.
- `web.resource_imports(...)` / `web.resource_exports(...)` / `web.resource_io(imports=..., exports=...)`: optionally customize a window's local resource import / save policy (accept lists and size budgets), covering host-initiated file picking, directory import, and save-as file / directory; without a declaration, the framework default allows them. See the "Resource IO" section for how to write these.
- `web.window(...)`: combines the page source, required size, position, transparency, resource policy, and debug label into a `WebWindowSpec`.

When a declaration value is illegal, the public `web` namespace raises `WebOperationError`, giving plugin authors a coarse error category via `WebErrorKind`; internal `nexus_web.api` and runtime validation keep fine-grained error codes for diagnostics and testing. The `message` / `reason` in public exceptions, results, and statuses only carry sanitized short text — never sessions, surfaces, documents, slots, helper/native internal phase details, paths, tracebacks, or internal fine-grained error codes.

The public error categories only express actions a plugin author can take: fix the input, add permissions, create the missing target, use a unique key, close the existing window or retry later, install or update the runtime, restart the Web runtime, wait for drawing to recover, switch to an allowed navigation address, or read internal diagnostics.

The top level does not re-export individual declaration functions, low-level window open/close functions, or UI drawing helpers. Ordinary plugin business code uses the `WebPlugin` returned by `bind()`, and declaration objects come from the `web` namespace, so windows, resource roots, actions, and cleanup all fall under the same client ownership. Low-level integration entry points still live in internal/extension modules such as `nexus_web.windowing`; callers must pass full identity themselves and get no lifecycle protection of the current client — they likewise only hand the call to the current active provider and never enter the calling copy's own Host/runtime directly.

The top-level availability entry points are `probe_web_runtime_availability()` and `require_web_runtime_available()`. `probe_web_runtime_availability()` returns a small `WebRuntimeStatus` containing only availability, a public coarse-grained status, a sanitized reason, a suggestion, and whether it is retryable; `require_web_runtime_available()` raises the public `WebOperationError` when unavailable. Neither probe path starts the helper, creates a session, or loads the native bridge; the provider routing and fallback rules of probing are in the "Availability Probing" section of `runtime.md`.

Runtime components are managed through the download card or public CLI installer; add-on business code does not need its own installation flow. After a plugin successfully `bind()`s, if the public runtime package is missing, damaged, or incompatible, the Host proactively shows the built-in download card without requiring `open_window()` first; showing the card itself never touches the network, and the user can choose an online download or a fully offline local ZIP install. When a usable runtime package exists and Blender allows networking, all installation sources can check for compatible updates. Components have independent release versions. Known versions only offer a newer compatible release; online provenance additionally requires increasing revisions. Identical ZIPs are not offered again. Historical missing versions display Not recorded and let the user choose a compatible installation. See `runtime.md` for the card trigger conditions, download jobs, and install transactions.

`nexus_web.ui` is a formal extension panel helper module, not part of the ordinary plugin-author path, and is not re-exported from the root module. It exports `WebUINotice`, `WebUINoticeSeverity`, `web_runtime_notice(...)`, `draw_web_runtime_notice(...)`, `ui_notice(...)`, `draw_ui_notice(...)`, `draw_ui_message(...)`, and `wrap_ui_text(...)`; runtime notices accept only the public `WebRuntimeStatus`, or run the public availability probe when omitted. The module must stay lightweight — no `bpy` import, no runtime creation, no helper start, no native bridge loading.

Internal runtime operations do not belong to top-level availability. When host and provider need to start the helper, create sessions, dispatch input, draw, control browsers, or read session diagnostics, they must go through `runtime.gateway`; actions with host intent, such as a user manually stopping the helper, must go through host lifecycle (`host/lifecycle/actions.py`).

## Binding Identity

`bind(plugin_id, *, root=None, client_key=None)` binds a plugin identity to the Web facade:

- `plugin_id` is the plugin-level tenant identity and must be non-empty.
- `client_key` defaults to `plugin_id`; pass it explicitly only when one plugin needs multiple independent clients, and it must not contain NUL.
- `root` is the default resource root for local pages; `web.local_app(..., root=...)` can override a single page's root.
- The same `(plugin_id, client_key)` and same `root` reuse the existing `WebPlugin`.
- The same `(plugin_id, client_key)` cannot switch to another `root` before being released.
- Every bound client holds a unique lease in the process-level control plane, recording the facade copy, the active provider, and its service epoch; another package copy cannot take the same scope.
- After the first binding commit, an internal runtime-package requirement notification is sent to the active provider; when a package is missing, the notification only decides whether to show the download card, and with any usable runtime package and networking allowed in Blender, it may trigger one short-lived compatible-update check regardless of installation source, without automatically downloading or installing; this never changes public return values.
- Illegal identities or duplicate-binding conflicts raise the public `WebOperationError` with an error category from `WebErrorKind`.

`client_key` is the Web client instance boundary within one plugin; the runtime derives scope keys from `(plugin_id, client_key)` to isolate the WebUI bridge, resource roots, cleanup, and request budgets. Old pages, old actions/states, or old resource roots cannot reach a new client across the client lifecycle, nor reach another plugin's same-named client.

`web.browser_state(...)` declares the browser-state reuse scope; the default scope is `plugin`, and only the `named` scope takes a name, which must be explicitly non-empty. The reuse scope does not participate in permission determination for actions, sessions, documents, or resource roots — see `resource.md`.

`WebPlugin.dispose()` is the release entry point when a plugin is unloaded or reloaded. It first marks the facade and lease as disposing, rejecting every operation except another dispose, then has the original provider clean up windows, the WebUI bridge, and the context by client token. Only after full success is the lease released and re-`bind()` under the same identity allowed. If provider cleanup fails, the facade and lease stay in a retryable dispose_failed state, and the lease remains held; an old token cannot clean up a later client. If the lease was already reclaimed by the control plane under the abandonment rules (see the provider transition state machine in the "Extension Registration" section of `runtime.md`), dispose notifies the current provider on a best-effort basis, finishes the local wrap-up directly, and can then re-`bind()` normally.

## Extension Lifecycle

An add-on embedding Nexus UI Web must register its copy's provider candidate from the extension's own `register()` / `unregister()`, otherwise `bind()` cannot work:

```python
def register():
    nexus_web.register_provider()  # or register_provider() from the relative import
    ...

def unregister():
    ...
    web_plugin.dispose()  # release this add-on's clients first
    nexus_web.unregister_provider()
```

- `register_provider()` idempotently installs this copy's exception reporting entry, registers the copy as a provider candidate, and starts the cold-start election; the election holds a short candidate-stability window, and a `bind()` during that window fails with a retryable public error. Repeated calls do not clear existing error records.
- `unregister_provider()` withdraws this copy's candidate and enters the existing handover flow, uninstalling this copy's exception reporting entry only after successful withdrawal; `dispose()` all of this add-on's clients first. When this copy is the active provider still serving other add-ons' clients, the existing preflight rules refuse the withdrawal and keep reporting available.
- Calling `bind()` without registration fails with a public error whose hint points at calling `register_provider()` from `register()`.

## Window Entry

`WebPlugin.open_window(window_key, spec, *, target=None, replace_existing=False)` opens one or more standalone Web windows and returns a small `WebWindowOpenResult`.

Basic mental model:

- `window_key` is the plugin-internal window identifier and must be non-empty.
- `spec` comes from `web.window(...)`.
- Without `target`, single-window semantics apply: with `replace_existing=False`, an already-registered same window key under the same plugin fails; with `replace_existing=True`, only windows owned by the current client itself may be replaced.
- With `target`, `replace_existing` must stay at the default `False`; the existing-instance policy is decided by `target.existing`.
- `target=web.area_target(scope="current")` only targets the current context area, and the real `window_key` remains the original key.
- `target=web.area_target(scope="same_type")` matches bindable editor areas of the same type across all visible windows of the current Blender process; when `area_type`, `space_type`, or `tree_type` are not given explicitly, each is inferred from the current area. For example, when the current area is the shader editor, omitting `tree_type` infers `ShaderNodeTree` and does not match geometry nodes. When the current area has no node tree type, set both `area_type="NODE_EDITOR"` and `space_type="NODE_EDITOR"` and omit `tree_type` to match bindable node editors across tree types. There is no public switch to ignore an inferred tree type.
- `target.existing="reuse"` only reuses an instance of the same client, same logical window key, same Area, and a still-living session; if any condition fails it is treated as an existing-window conflict, never secretly using another logical group's window.
- Real keys for `same_type` multi-instances are deterministically generated by the framework, shaped like `logical#area-<opaque>`; they are not promised stable across Blender restarts, file switches, or area rebuilds.
- The six summary fields aggregate instance state: `ok` is the conjunction of all instances, `window_key` and `state` come from the primary instance, and `error`, `message`, and `hint` come from the first failed instance; `logical_window_key` and `instances` expose the mapping from logical keys to real keys. The result never exposes host records, sessions, surfaces, Blender pointers, or placement details.

Real window opening has two layers:

1. `WebPlugin.open_window()` binds `plugin_id`, `client_key`, the default resource root, and client ownership.
2. `nexus_web.windowing.open_window()` captures the current active provider once, has the elected copy generate the session plan, registers the host window record, then creates the visible session.

The window registry's primary key is `(plugin_id, window_key)`, and the record still keeps `client_key`. So another client of the same plugin cannot control, close, or replace windows it does not own.

An open operation succeeds only after the visible session is bound, the target Blender OS window's event instance is running, the draw loop is ready, and the whole Web layer is activated; any required step failing closes the new session and revokes this record/source. `existing="reuse"` also re-confirms these entries first, and a failed re-confirmation only reports this reuse failure without closing the original session.

Multi-instance opening resolves all targets, generates real keys, and checks existing-window ownership and available slots first; if the precheck fails, no instance opens at all. After the precheck passes, instances reuse the single-instance opening transaction one by one; if an unforeseeable failure happens midway, already-opened instances survive and failed items are marked with `ok=False` in `result.instances`.

Multi-instance business state should be keyed by real `window_key`:

```python
result = web_plugin.open_window(
    "texture_studio",
    spec,
    target=web.area_target(scope="same_type", tree_type="ShaderNodeTree", existing="reuse"),
)
active_sources = {item.window_key: None for item in result.instances if item.ok}
```

Browser state defaults to `web.browser_state(kind="plugin")`, so multiple instances of one add-on reuse a browser profile and cache; cookies and localStorage still follow browser domain and origin isolation rules. A local page’s default resource-root identity includes the real window identity. Reopening the same window can therefore reuse its origin and storage, but different local windows do not share localStorage merely because they use the same disk directory. Use public state APIs or other suitable APIs for cross-window business data. To isolate browser profiles per real window as well, explicitly declare `web.browser_state(kind="window")` in the `spec`.

`WebPlugin.close_window(window_key)` closes one real window owned by the current client. `WebPlugin.close_windows(logical_window_key)` closes the same logical window group owned by the current client. `nexus_web.windowing.close_window(...)` and `nexus_web.windowing.close_windows(...)` are lower-level integration entry points requiring the caller to provide plugin and window identity explicitly.

`WebPlugin.close_window(window_key)` and `WebPlugin.browser(window_key)` only accept real window keys and never treat a logical key as a window group. To close a group of multi-instance windows, call `WebPlugin.close_windows(logical_window_key)`; the framework matches exactly by the `logical_window_key` stored in records — no string-prefix scanning, and never closing another client's windows. When no registered instance is found, it returns `ok=True`, `closed=False`, and empty `instances`.

`WebPlugin.close_window(...)` returns a small `WebWindowCloseResult` expressing only success, whether closed, the window key, the public error category, a message, and a suggestion. `WebPlugin.close_windows(...)` reuses the same result type and additionally expresses each real window's close result via `logical_window_key` and `instances`. The full host lifecycle result belongs only to the internal host/diagnostics chain.

When a trusted local page needs to close the window it lives in, it uses the injected SDK's `webui.window.close()`. This page API only expresses the intent "close the current window" — the page cannot pass a window key, session, document, surface, or cross-window target; the host decides the real window from the registry record bound to the current session. Success only resolves `{ closed: true }`; failures uniformly reject a structured error. Plugin authors do not need to register a business action for window closing.

## Browser Control

`WebPlugin.browser(window_key)` returns that window's browser controller. The controller only acts on windows that are registered, session-bound, and owned by the current client.

Current public methods:

- `state()`
- `navigate(url)`
- `back()`
- `forward()`
- `reload()`
- `stop()`

The host confirms the window exists and is session-bound before executing a control command, and confirms the target session has not unexpectedly changed after the command returns. URL permissions, navigation normalization, and browser state events belong to `protocol.md` and `resource.md`.

These methods return a small `WebWindowState` containing only state, URL, title, loading, back/forward capability, the public error category, a sanitized message, and a suggestion; they never expose session, slot, helper, surface, document, browser id, or interaction snapshots. Control failures raise the public `WebOperationError` whose `kind` comes from the `WebErrorKind` categories.

## Action Bridge

`WebPlugin.bridge()` returns the current client's WebUI bridge. It registers small actions and `plugin.*` state for trusted local pages:

- the bridge binds Web's own client context, never borrowing a Core context.
- actions are cleaned up with the client lifecycle.
- multiple calls on the same `WebPlugin` reuse the same bridge.
- The bridge stops accepting work when `dispose()` starts. If cleanup fails, keep the original bridge and call `dispose()` again. Once cleanup succeeds, use `web_plugin.bridge()` to obtain a new bridge.
- the small context a handler receives only contains `origin`, `user_initiated`, `window_key`, and the action-scoped `resource` sub-facade; runtime identities such as session, document, and surface are only used for internal protocol validation and diagnostics.
- action registration or removal failures raise the public `WebOperationError` without exposing internal WebUI protocol exceptions.
- `bridge.state(...)` registers the current client's `plugin.*` state provider, and `bridge.state.invalidate(...)` triggers a refresh of existing subscriptions.

The current WebUI bridge is a local trusted communication link, accepting only document requests from the current local app source that have not navigated away from the source. Dev-server pages, remote pages, and external URLs after a local page navigates away can never be action/state sources. Request / response, session / document validation, error sanitization, the state protocol, and declaration fields are written in `protocol.md`.

## Resource IO

`web.resource_io(imports=..., exports=...)` is the optional customization entry for local resource interaction, covering host-initiated file picking, directory import, and save-as file / directory export. Resource interaction is zero-declaration: without a `resource_io` declaration, windows are allowed by the framework default policy, and declarations can restrict file types and size budgets, enable host handling of clipboard bitmaps, or allow recursive directory import. Declarations can only be placed on `web.local_app(...)` pages; placing them on `web.dev_server(...)` or `web.remote_page(...)` windows is rejected at window-planning time, not discovered at runtime. A single `web.window(...)` never declares both `external_files` and `resource_io`.

`web.resource_imports(sources=...)` keeps the five source literals `"drop"`, `"paste_files"`, `"paste_image"`, `"pick_files"`, `"import_directory"` for customizing accept / budgets; `sources` does not gate entry points, and ordinary gestures and picking entries are allowed by the framework default without itemized listing. Of these sources, only host handling of clipboard bitmaps needs explicit declaration (`paste_image`): once declared, the host takes over screenshot bitmaps into the Resource IO resource ledger and import events; when undeclared, Ctrl+V is left to the page's ordinary web paste logic. See `resource.md` for the acceptance policy, permission model, and lifecycle; see `protocol.md` for wire protocol details.

Among the packaged `nexus_web/websdk/` files, `nexus-resource-io.js` is the page-side consumption entry; `nexus-resource-dom.js` is the optional zero-code attribute and adapter layer — without it, DOM capabilities such as `registerAdapter` stay as unavailable stubs; both must load before `nexus-resource-kit.js`, which is the only auto-attach entry point and needs no extra `enableDOM()` call. Plugin authors can combine the four styles below.

**Plain HTML (zero code)**: only `data-nexus-*` attributes, not a line of JS.

```html
<canvas id="board" width="800" height="600"></canvas>
<div id="gallery" data-nexus-import="images" data-nexus-import-mode="append"></div>

<button data-nexus-pick="images" data-nexus-accept="image/*" data-nexus-target="#gallery">Import images</button>
<button data-nexus-save="image" data-nexus-source="#board" data-nexus-name="board.png">Save canvas</button>

<script src="nexus-resource-io.js"></script>
<script src="nexus-resource-dom.js"></script>
<script src="nexus-resource-kit.js"></script>
```

A bare `<canvas>` needs no `data-nexus-*` marker to be taken over by the built-in pixel adapter for drop / paste rendering; other landing containers must be explicitly marked `data-nexus-import`. Declaring `data-nexus-import="event"` or `data-nexus-import-mode="event"` on either an ordinary container or a `<canvas>` skips built-in rendering and canvas drawing while keeping import event notifications.

When `data-nexus-accept` is omitted, `data-nexus-pick="images"` defaults to `image/*` filtering, matching `resourceIO.pickImages()`. A pick button with `data-nexus-target` uses only the built-in DOM or canvas importer: explicit `data-nexus-import*` attributes on the button take precedence, then the target container's declarations, and finally inference from the button kind; if the placement point falls outside the target `<canvas>`, the built-in canvas adapter falls back to the canvas pixel center. A `data-nexus-save` button stays silent when cancelled and shows one visible failure notice on real errors such as name conflict, unreadable source, invalid configuration, or write failure.

**Standard Web entries**: ordinary `<input type="file">` and `<a download>`, no proprietary attributes or JS.

```html
<input type="file" accept="image/png,image/jpeg" multiple>
<a href="blob:..." download="export.png">Download</a>
```

The page SDK connects these standard HTML entries to Resource IO, using Blender file dialogs for picking and saving. See [protocol.md](protocol.md#standard-web-entries) for the takeover scripts and loading requirements. Alternatively, use `data-nexus-pick` / `data-nexus-save` attributes or call `resourceIO.pickFiles(...)` / `saveFile(...)`.

**Complex components (adapters)**: when a component has its own coordinate system or object model (such as a canvas library), the generic pixel / DOM landing strategy does not apply — register an adapter instead:

```js
webui.resourceIO.registerAdapter({
  id: "my-canvas-adapter",
  priority: 20,
  canHandle(ctx) { /* decide whether the landing point is inside this component */ },
  import(ctx) { /* convert via ctx.localPoint(...) into the component's own coordinates and place */ },
})
```

Only `id`, `canHandle(ctx)`, and `import(ctx)` are required; optional fields are `priority` (default `50`; the built-in canvas adapter is `10`), `export(ctx)`, and `dispose()`. The packaged `nexus-resource-adapter-fabric.js` is a reference fabric.js adapter implementation. When an adapter or its dependency library is missing, landing points are silently left unhandled without throwing; `registerAdapter` itself only rejects an `unsupported_feature` error when the zero-code script is not loaded.

Registering the same `id` replaces the previous adapter. Replacement, calling the returned handle’s `unregister()`, or calling `resourceIO.dispose()` ends the corresponding registration and calls its optional `dispose()` exactly once. Repeatedly unregistering an old handle leaves its replacement and other adapters available. An adapter that unregisters before its import handler starts is skipped. New registrations participate from the next import. A closed resource instance rejects registration with `cancelled`, leaving cleanup to the caller. To resume importing, obtain a new instance with `NexusResourceKit.attach(webui).resourceIO`.

**Custom business**: skip zero-code scanning and call `resourceIO` directly to handle import events or proactively pick / save:

```js
const webui = window.acquireNexusWebUI()
webui.resourceIO.onImages((event, meta) => {
  if (meta.subscriptionId === null) return
  event.images.forEach((entry) => document.body.appendChild(entry.image))
})

const picked = await webui.resourceIO.pickFiles({ accept: "image/*" })
if (picked) {
  picked.images.forEach((entry) => document.body.appendChild(entry.image))
}

const bytes = new TextEncoder().encode("hello nexus")
const saved = await webui.resourceIO.saveFile(bytes, { name: "hello.txt", mime: "text/plain" })
if (saved.ok) {
  console.log("saved as", saved.fileName)
}
```

`pickFiles` resolves `null` when the user cancels the picker, without rejection. `saveFile` / `saveFiles` return results with `cancelled: true` for normal selection or commit cancellation, and `ok: false` for business failures such as name conflicts. Upload or communication failures still reject; high-level saves and standard download takeover revoke destination tickets not yet taken by a commit. Cleanup failures preserve the original save error and enter SDK diagnostics.

All four import callbacks, `onImport`, `onFiles`, `onImages`, and `onText`, receive the event and a second argument, `meta`. Subscribed events such as drops and pastes preserve the underlying `name`, `subscriptionId`, and `dropped` values. `dropped: true` means the host dropped older events for that subscription. A completed pick still notifies matching callbacks with `name` set to `nexus.external_files.import`, `subscriptionId` set to `null`, and `dropped` set to `false`. TypeScript callers should check for `null` before using the subscription ID. The example uses that check so the picker result is handled once through the direct return value.

The pick/save `accept` option only filters the native dialog display: omitting it or including a full-match wildcard (such as `*`, `*/*`, or `application/octet-stream`) leaves the dialog unfiltered; supported MIME types map to their extensions (such as `application/vnd.excalidraw+json` → `.excalidraw`, `image/vnd.radiance` / `image/hdr` / `image/x-radiance` → `.hdr`, `text/markdown` → `.md`, while preserving the existing `image/*` and `text/plain` expansions), and explicit extensions such as `.csv` are supported. File picking (`resource.pickFiles`, `resourceIO.pickFiles`, `resourceIO.pickImages`) also accepts an optional boolean `multiple` (defaults to `true` for multi-select; `false` opens a single-file picker; directory and save pickers do not support it). Ordinary file inputs and `resourceIO` use the same conversion; actual reads and writes remain subject to the window's resource permissions.

## Extension Registration

The Blender extension root `register()` is the plugin lifecycle entry, not a plugin-author API. It installs in order: the Web exception reporting entry → the Web provider (with provider transition activating the elected copy's Host) → the official example panel; unregistration first runs a side-effect-free precheck, then cleans up step by step in the opposite direction.

For the capability list installed by Host activation, the retryable-transaction semantics of registration/unregistration, precheck refusal conditions, and the provider transition order, see the "Extension Registration" section of `runtime.md`.

## Code Boundary

Production Web code must stay independent of Core's private stack:

- no dependency on `nexus.*`, Core private modules, Core runtime ports, or old host paths.
- never publish from the Web provider into Core provider / runtime / widget hooks.
- never scatter Blender runtime imports into product modules; `bpy`, `gpu`, `gpu_extras`, `blf`, and `mathutils` may only stay at the Web backend boundary.
- Web's own provider, leases, and owner-tagged execution state use fixed neutral process anchors in `sys.modules`; file switches do not clear this control plane. Only the three neutral slots of cross-extension layer coordination keep using the Blender driver namespace: the top marker `nexus_viewport_cohost.top` and the two reassert capability slots. They do not belong to the `nexus_web` namespace and are shared with the standalone Core extension (see "Cross-Extension Layer Coordination").

These boundaries are guarded jointly by import-linter, the Web static red lines, and contract tests. `qa/` may adapt additionally for testing, but that must never flow back into production entry points.

## Cross-Extension Layer Coordination

Core and Web each draw in the same Blender editor; when both coexist, a neutral contract in the Blender process-level driver namespace coordinates "which whole layer is on top and which layer receives pointer events first":

- The marker key is `nexus_viewport_cohost.top`, byte-identical on both sides; values are only the two layer labels `"core"` / `"web"`, never carrying versions or identities.
- The capability keys are `nexus_viewport_cohost.reassert.web` and `nexus_viewport_cohost.reassert.core`; slot values only hold an owner token and a module-top callback. Web publishes its own capability and reads the optional Core capability; when the installed Core copy does not provide that capability, Web still works independently but cannot unilaterally fix event-order changes caused by Core in its own recovery path.
- Explicitly opening or reusing a Web window, and one left button-down consumed by Web, both activate the whole Web layer. Activation first raises all Web draw handlers and advances the event-instance generation independently per active Blender window; only after full success is `top="web"` written. Failures never write a false marker, and the original top capability is called on a best-effort basis to restore the actual order.
- After Web rebuilds its own event instances or draw handlers, it restores the declared layer per the current top; full two-way recovery needs Core to publish its capability under the same contract and hook it into its recovery path. Recovery only fixes the actual order — it never changes the logical top unilaterally and never forms recursive calls between the two sides.
- Whole-layer topping only happens on left button-down; right and middle buttons on a Web window are still consumed but never switch layers.
- Topping failures triggered by a left click uniformly go into the exception sink and never lose an already-sent click; topping failures triggered by open/reuse are hard failures of the opening transaction.
- All three slots are neutral and advisory, participating in neither side's provider election nor the ordinary shared namespace. The owner token only guarantees an old copy's unload will not clear a new copy's capability. After File New/Open clears the driver namespace, the connected side re-publishes its capability, and the next explicit activation rebuilds top.
