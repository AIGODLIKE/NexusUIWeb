# Resources and Permissions

This document only defines page sources, resource roots, navigation validation, Resource IO (import / read / upload / save), and the WebUI trust boundary. For public entry points see `entry.md`; for window size and input see `input.md`; for action request / response and the Resource IO wire protocol see `protocol.md`; for helper, native bridge, and runtime packages see `runtime.md`.

## Basic Principles

Nexus UI Web's resource model is fail closed:

- Illegal URLs, illegal local paths, missing resource roots, files escaping the root, and mismatched clients must all be rejected.
- Resource resolution and validation use Web-owned resource roots and shared state; failed validation returns a structured error.
- Local sources are resolved to virtual-localhost `http://<local_origin>/<relative path>` addresses before entering the helper; remote sources must pass URL shape validation first; plugin identity, WebUI capabilities, and resource roots belong to the Web host / runtime boundary.

There are three page source types:

- `web.local_app(...)`: a plugin-owned local page.
- `web.dev_server(...)`: a local loopback development server.
- `web.remote_page(...)`: a remote HTTPS page.

Local-page MIME and UTF-8 decisions come from framework preload data at `runtime/preload_resources/local_page_mime.txt`, with no native table or fallback to an old table. The ASCII/LF format contains, in order, `local-page-mime 1`, `fallback <MIME>`, `extensionless-main <MIME>`, `utf8 <rule>...`, `mappings <count>`, and that many `<suffix> <MIME>` lines. Fields use single spaces and the file ends with one newline. Limits are 32 KiB, 256 mappings and 32 UTF-8 declarations; suffixes contain 1–32 ASCII letters/digits and MIME values have at most 127 characters, without parameters, controls or invalid types. MIME values and suffixes are ASCII case insensitive; duplicate suffixes or declarations are rejected. UTF-8 rules accept only a complete MIME type or a type-family wildcard such as `text/*`, not arbitrary charsets, headers or permissions. The existing 37 mappings remain unchanged. Unknown suffixes use `application/octet-stream`; only an extensionless main document uses `text/html`, never subresources. All `text/` types plus `application/json`, `application/xml` and `image/svg+xml` use UTF-8. Missing, malformed or unsupported data rejects preparation. GET, HEAD, Range, chunked reading, cancellation, access isolation, CSP and `nosniff` retain their existing semantics; capability-resource MIME does not use this table. Local requests retain their original Range in the request-owned handler and remove it before CEF transport processing, so the same handler controls seeking, clipped response length and range errors. Other HTTP requests retain CEF handling.

## Local Pages

`web.local_app(path, *, root=None, auto_reload=False)` declares a plugin local page. `path` must be a relative resource path; when `root` is omitted, the default resource root from `bind(..., root=...)` is used, and a single page can override it explicitly via `web.local_app(..., root=...)`. If neither place has a resource root, opening the window fails. `auto_reload` must be a boolean and defaults to off.

What `web.local_app()` loads is the local web page entry delivered to CEF / Chromium for execution. Plugin authors may use Node.js frontend toolchains during development, such as Vite, esbuild, Rollup, React, Vue, Tailwind, or component libraries; but the entry handed to Nexus UI Web must be files a browser can open locally, typically `index.html` plus the necessary local startup resources. Local pages may access HTTPS APIs, CDNs, online images, fonts, media, and scripts at runtime; authors are responsible for the availability of their online dependencies. Local files shipped with the plugin must still be explicitly included by `blender_manifest.toml`; pages must not rely on absolute paths from the author's machine, bare imports, import maps, or dynamically guessed local paths.

Author-side `web.local_app()` uses ordinary relative paths. Low-level local resource resolution supports `nexus-web://<root_id>/<path>`.

At runtime a local page's main-document address is `http://<local_origin>/<page relative path>`. The runtime component (helper) serves the main document, scripts, styles, and other same-root resources internally from the bound resource root without starting an HTTP server, listening on a port, or accessing the network. `local_origin` is not the raw `root_id`; it is a stable lowercase ASCII host computed as a SHA-256 digest over the unambiguous combination of the plugin client scope (`plugin_id + client_key`) and `root_id`, shaped like `local-<first 32 hex>.<last 32 hex>.localhost`: the same client scope and resource root yield the same origin across window reopen, Blender restart, and framework upgrades; different plugins, clients, or roots always yield different origins. URLs only carry the stable origin and a percent-encoded relative path — never the disk path, `client_key`, or raw `root_id`; query and fragment never participate in file addressing or the trusted-document identity. Only strict framework localhost origins can be local main documents; `nexus-web://resource` and `nexus-web://upload` remain one-shot resource capabilities. `localStorage` is origin-scoped: data under `file://` or `nexus-web://<local_origin>` is not visible under the virtual-localhost origin. The framework does not automatically migrate or delete caches belonging to other origins.

Local paths at declaration time must satisfy:

- non-empty.
- no scheme, netloc, query, or fragment.
- no backslashes.
- not an absolute path.
- no empty segments, `.`, or `..`.

Before opening a window they must also satisfy:

- the resolved path stays inside the registered resource root directory.
- the target exists and is a file.

Resource roots must satisfy:

- `client_key` is non-empty and contains no NUL.
- `plugin_id` is non-empty and must match the registered root's `plugin_id` at resolution time.
- `root_id` is non-empty and contains no NUL, slashes, or backslashes; `resource` and `upload` are reserved hosts of the `nexus-web://` resource channel, and case variants of them cannot serve as plugin local resource roots either.
- `root_path` must exist and be a directory.

Local pages read HTML window hints such as transparent. Dev-server and remote pages do not read local HTML hints; these hints cannot be used to declare window size, plugin identity, resource roots, browser state, host display scaling, or device ratio.

The helper forcibly attaches a Content Security Policy to local main documents. Virtual-localhost main documents use `'self'` as the source for their own scripts, styles, workers, and plain resources; legacy `file://` main documents keep the `file:` allow-set. Key points:

- Local and network egress: the policy allows local sources (`'self'`, or `file:` for legacy documents) for scripts, styles, images, fonts, and media; network egress is broadly open — `script-src`, `style-src`, `img-src`, `font-src`, `media-src`, and `connect-src` all allow `http:` and `https:`, with `connect-src` additionally allowing `ws:` and `wss:`, so local pages can directly access local loopback services (such as `http://127.0.0.1:<port>`).
- Resource capability URLs: images, fonts, media, and connections explicitly allow the two reserved hosts `nexus-web://resource` and `nexus-web://upload` per directive (never the broad `nexus-web:` scheme in place of origin isolation), plus `data:` and `blob:`, so the capability URLs returned by `resource.url` can be read by images, media, fonts, or fetch / XHR, and the upload URLs returned by `resource.upload` can be POSTed to.
- Workers and inline styles: `worker-src` allows `'self'` (legacy `file:` documents keep `file:`) and `blob:`; styles allow inline style attributes for compatibility with existing local UI writing.
- Inline JavaScript cannot execute. External code can read inert HTML script data blocks such as plain text or JSON. The policy also blocks `eval`, frames, objects, form submissions, and external base URLs; `nexus-web:` enters neither `script-src` nor `worker-src`.

The policy covers `.html`, `.htm`, `.xhtml`, and extensionless local main document entries.

`auto_reload=True` only watches the local resource root already registered for that page. After ordinary files in the root are added, deleted, replaced, or modified and stable for about one second, windows still displaying that root's virtual-localhost document perform one full-page refresh ignoring the browser cache; HTML, CSS, JavaScript, images, and so on are all re-read. A full refresh rebuilds the DOM, and input values, scroll positions, and JavaScript in-memory state may be lost; no fixed delay is promised. Reload eligibility requires the current URL to match the session's initial local source by scheme, host, and path while ignoring query and fragment, and safely projects the URL-relative path onto the resource root retained by the window record. No refresh happens after the page navigates to another HTTP/HTTPS address, or while the window is loading or hidden; it is handled once the window returns to a refreshable state. `web.dev_server(...)` and `web.remote_page(...)` do not participate in this capability.

An identical normalized resource root is scanned only once per process, but each window records pending changes independently; all valid roots share the scan budget of a single timer callback and advance in turn, so the number of roots does not linearly amplify the per-tick main-thread budget. Scanning covers dotfiles, does not follow symlinked directories or Windows reparse points, and never reads or hashes file contents. When a resource root temporarily disappears, is unreadable, or hits a scan race, the last successful snapshot is kept and retried with backoff without closing the current page. When enabling auto-reload, narrow `root` to the page's own resource directory so plugin code, build caches, or unrelated files do not trigger refreshes.

The entry HTML passes strict window-hint validation again before every refresh. When the file is unreadable, not valid UTF-8, contains unsupported size declarations, or has duplicate or illegal declarations, that refresh is paused; if transparency is HTML-controlled and the effective transparency value changed, the existing surface cannot be rebuilt by a full-page refresh, and the window must be closed and reopened. When an explicit `WebWindowSpec.transparent` already decides the surface, HTML transparency declaration changes do not affect the structural judgment.

## Resource Root Lifecycle

Local resource roots are registered under a scope key derived from `(plugin_id, client_key, root_id)`, while the record still keeps the original `plugin_id` and `client_key`. This means another plugin using the same `client_key` and `root_id` cannot read, overwrite, or clean up the current plugin's local resource root.

Window-derived resource-root and browser-state identities use collision-free escaping; distinct valid names, including punctuation, percent signs, and Chinese characters, remain distinct. Window uniqueness is still scoped to `(plugin_id, window_key)`, and browser state still follows its selected sharing scope.

Existing plain identities that required no escaping and passed native validation remain unchanged, including valid mixed Chinese and ASCII names. Special names previously transformed by lossy encoding now use independent identities; after upgrading, they may use new browser storage. Old storage is not automatically migrated or deleted.

The window-opening path has four stages:

1. `create_window_source_plan(...)` only generates the source plan; it validates local files and reads HTML hints but does not register the resource root.
2. `plan_web_window_session(...)` generates the source plan and validates window size, display geometry, and external-file declarations before opening.
3. `open_web_window_session(...)` registers the local resource root after the host record is registered; dev server and remote page do not register resource roots.
4. runtime startup validates the source shape again and resolves the local source into a helper-intercepted `http://<local_origin>/<relative path>` URL; the resource root travels to the helper through the authenticated control channel with the create message, never in the page URL, command line, or environment.

Closing, replacing, rolling back, and plugin `dispose()` all clean up the local resource roots of the corresponding `(plugin_id, client_key)`. When replacing a window, if the old and new records use the same `(plugin_id, client_key, root_id)`, the resource root that must survive is not deleted by mistake; if they differ, the replaced or failed root is cleaned up.

Shared resource-root storage must go through Nexus UI Web's own sharing boundary. A malformed shared-slot shape or an exceptional cross-copy write must fail; it must not fall back to a single-copy local dictionary or borrow a Core runtime port.

`web.browser_state(...)` decides browser-profile and CEF-cache reuse; it does not participate in resource-root, action, or page-source determination. Cookies and localStorage still follow browser domain and origin isolation rules. The default resource-root identity is derived from the real window identity, so different windows have different default origins even with the same disk directory; reopening the same window can reuse its origin.

## Development Server

`web.dev_server(url)` is for local development. It only accepts `http` or `https`, and the host must be loopback.

Loopback includes:

- `localhost`
- `127.0.0.0/8`
- `::1`

Dev-server pages load as ordinary web pages for testing interactions and local service requests. Verify Blender actions and state subscriptions that require the WebUI bridge on a trusted local page.

## Remote Pages

`web.remote_page(url)` is for remote HTTPS pages. It only accepts HTTPS; local loopback development entries should use `web.dev_server(...)`.

Remote pages reject:

- `http`
- `file:`
- `data:`
- `javascript:`
- empty scheme
- userinfo
- illegal ports or port 0
- URLs longer than 2048 characters
- ordinary loopback hosts: `localhost`, `127.0.0.0/8`, `::1`

Remote pages load as ordinary browser pages: no WebUI bridge is injected, and action requests are not accepted.

## Navigation Control

`WebPlugin.browser(window_key).navigate(url)` only accepts ordinary browser HTTP(S) navigation targets — no local files, script URLs, or data URLs.

Navigation URL rules:

- bare domains default to HTTPS.
- bare loopback addresses default to HTTP.
- neither HTTPS nor HTTP requires a source permission token.
- `file:`, `data:`, `javascript:`, and other schemes are not browser navigation entries.
- userinfo, illegal ports, NUL, overlong URLs, and illegal hosts must be rejected.

When the browser page navigates by itself, browser state reflects the current URL; but WebUI trust does not expand along with external pages.

## WebUI Trust Boundary

Ordinary browser popups created by a page use a separate client. They are not registered as plugin surface windows and do not inherit the opener's session, initialization, WebUI bridge, preload scripts or resource capabilities. Chromium's same-origin policy, navigation, browser storage and `window.opener` / `postMessage` semantics still apply; those web relationships do not grant framework privileges. Popup navigation, load failure and closure do not terminate the surface. Closing the surface also cleans up its open and pending popups; the runtime waits for cleanup before exiting.

The framework manages window lifetimes and does not guarantee that a third party permits embedded authorization. [Google's OAuth policy](https://developers.google.com/identity/protocols/oauth2/policies) prohibits authorization in an application-controlled embedded user-agent. Plugins requiring such login must design external-browser authorization and result delivery; simply opening the existing popup URL externally does not guarantee its original callback can complete. The framework does not recognize specific providers, exchange credentials or bypass provider restrictions.

The WebUI bridge belongs only to the current client's trusted local pages:

- the session source must be `LOCAL_PLUGIN`.
- the current document must still be the same local document: virtual-localhost sources are matched by scheme, host, and path (legacy `file://` pages keep the same semantics); query and fragment count only as page state and do not participate in the WebUI trust identity.
- every time the renderer creates a main-frame JavaScript context, it generates a new `document_id` and internal `context_token`; the host only accepts the current helper generation and token, and cleans up request budgets, subscriptions, and resource manifests of old documents.
- action requests must match the current `session_id` and `document_id`.
- actions are only looked up in the scope registry of the current `(plugin_id, client_key)`.
- trusted local pages can use registered action, state, event, resource, and interaction by default. `resource.upload` only allows trusted local pages to claim a ticket and upload bytes into the Web runtime staging area — it does not imply permission to write Blender data blocks; only when an action's registered `permissions` declare `nexus_web.resource.write` may its handler consume an uploaded resource via `context.resource.take(resourceId)`. When an action declares `state_guard_keys`, the host validates which `plugin.*` state snapshot the page based its call on; when `nexus_web.resource.write` is also declared, the write-back payload must additionally carry `targetId`, `targetIds`, or `targetRef.id(s)`, and the target IDs must belong to member IDs of the guard snapshot.

Runtime images published by the host to pages must go through `bridge.resource.image(...)`; real disk paths or `file://` must not be handed to pages as a long-term channel.

- The four sources are mutually exclusive: `data=`, `path=`, `image=`, and the compatible `source=`. `data=` validates MIME and file headers for PNG / JPEG / GIF / WebP / Radiance HDR; `path=` and `image=` snapshot into runtime resources at publish time, so later changes to the original file do not alter the issued `resourceRef`, and only publishing again under the same key advances the revision. When the original file succeeds for `image=`, the ref carries `publishSource="original"`; for the export fallback it carries `publishSource="export"`, and when the original file failed validation it also carries a sanitized `originalSourceError`.
- Blender-relative paths supplied through `image=` resolve against the image’s linked library; unlinked images resolve against the current main file, and absolute paths retain their meaning. An unavailable linked original uses the existing export fallback, never a same-named image beside the main file.
- The PNG export fallback for `image=` is independent of the scene output format and retains the current scene color management. Success or failure restores the scene format, color mode, and bit depth without changing image settings; temporary export files are then removed.
- The image entry always produces `kind="image"`; Radiance HDR must use `mime="image/vnd.radiance"` (compatible aliases `image/hdr` and `image/x-radiance` are normalized to it) with a `#?RADIANCE` file header.
- Non-image large files or large bytes are published with `bridge.resource.file(...)` / `bridge.resource.bytes(...)`; MIME must be given explicitly and `kind` may only be `binary` or `text`; image MIME types, extensions, and file headers already supported by `image(...)` are rejected there. Formats not covered by the image decoding contract — EXR, TIFF, BMP, ICO, AVIF, SVG, TGA, and so on — can only be consumed as raw binary or text resources.
- Resource publication budgets are enforced uniformly by the ledger; single-resource and per-document overruns map to the public resource-exhausted error. An expired reference may be re-signed before grooming if its revision still matches, but it must fit within the document’s live-resource byte budget again. Insufficient capacity makes `resource.url` return `resource_not_available` without changing the stored record, files, or token. A valid unexpired URL is reused without counting its bytes twice.
- When a session closes or a client is disposed, the ledger removes in-memory records immediately on the main thread (revoking host access at once) and hands disk deletion of manifest and data files to a serialized background queue that removes manifests before data files (with bounded backoff retries on transient Windows file locks and existing cache grooming as fallback), avoiding Blender main-thread stalls.

External-file drop / paste only belongs to local pages with an active trusted document. Zero-declaration windows accept files under the framework default import policy; `external_files` can narrow gesture sources, types, and budgets, and `resource_io.imports` can narrow types and budgets. The host FileHandler is registered as a required capability at Host activation; when a drop hits, it re-resolves the current window, session, surface, document, and connection generation, and cancels without delivering to a stale page if any identity has changed. The host only turns desktop files into lease-based `resourceRef`s (see the import lease below) and sends the `nexus.external_files.import` event; it performs no content security audit and never hands the original disk path to the page. SVG goes through the generic binary resource, bitmaps through the image resource, and text through the text resource; after reading a resource, the page's own business logic decides how to parse and present it.

These session / document / surface identities are internal wire-validation and diagnostic material, not exposed to ordinary action handler contexts. The handler only sees `origin`, `user_initiated`, the plugin window identity `window_key`, and the action-scoped `context.resource.take(resourceId)`. `take` only allows actions declaring `nexus_web.resource.write` to consume uploaded resources, returns only a one-shot staging file available to the current handler, and the framework deletes taken files whether the handler returns or raises; tokens, upload manifest file names, cache path rules, and cross-document bindings are never given to pages or plugin business code.

Resource write-back boilerplate must be declared by the business plugin itself: the write action declares `nexus_web.resource.write` to allow `context.resource.take(resourceId)`, and constrains which `plugin.*` snapshot the page based its write-back on via `state_guard_keys`. The payload submitted by the page must contain framework-verifiable target IDs and the subscription guard; the handler can only obtain one-shot staging files within the current action scope. Pages cannot designate write-back targets by name, index, or arbitrary `bpy` paths.

For page-side resource consumption, prefer the packaged `nexus_web/websdk/nexus-resource-kit.js`. Copy the kit files into the page's own resource root and reference them with same-origin relative `<script>` tags; they do not relax CSP and cannot be loaded as scripts from `nexus-web://resource` capability URLs. `loadImage` defaults to `arrayBuffer -> data URL -> <img>`, falling back to a Blob URL only when data-URL construction or browser decoding fails. The kit encapsulates resource-expiry handling, image decoding, and canvas export. The kit writes request summaries, its version, the `protocolVersion` / `wireRevision` / features returned by ready, and CSP violations into the page receiver diagnostics, which the debug panel then reads and displays.

Dev servers, remote pages, and external URLs reached from a local page have no WebUI action/state capability. The framework does not provide remote bridging or cross-origin authorization.

## Resource IO

`web.resource_io(imports=web.resource_imports(...), exports=web.resource_exports(...))` uniformly declares a window's local resource interaction policy, covering four directions:

- **Import**: desktop drop (`drop`), clipboard file-path paste (`paste_files`), host-initiated file picking (`pick_files`), directory import (`import_directory`), and the optional clipboard-bitmap host takeover (`paste_image`).
- **Read**: import results are read like resources published via `bridge.resource.*`, through `resource.url` / `resource.arrayBuffer` or the packaged `loadImage`; see "WebUI Trust Boundary" above.
- **Upload**: before saving, page-side bytes are first ticketed and staged via `resource.upload`, exactly the same mechanism as the existing upload channel; see "WebUI Trust Boundary" above.
- **Save**: host-initiated save-target picking (`pick_save_target` / `pick_save_directory`), followed by committing the staged bytes to disk (`commit_save`).

`resource_io` can only be declared on `web.local_app(...)` windows; declaring it on `web.dev_server(...)` or `web.remote_page(...)` is rejected at window-planning time, not discovered at runtime. A window declares only one of `external_files` or `resource_io`.

`web.resource_imports(sources=...)` may declare the five source literals `"drop"`, `"paste_files"`, `"paste_image"`, `"pick_files"`, `"import_directory"`; ordinary entries are available by default, and declarations mainly narrow the accept list, file count, and byte budget. `"drop"`, `"paste_files"`, `"pick_files"`, and `"import_directory"` need not be remembered or listed item by item. `"paste_image"` only means the host actively takes over screenshot-like clipboard bitmaps: when declared, the host reads the bitmap, normalizes it to PNG, and publishes it as a Resource IO import; when not declared, Ctrl+V is not swallowed by the host and continues to the page's own browser paste event. This boundary keeps the ordinary frontend experience for beginner pages while letting advanced pages opt into the unified resource channel for screenshot bitmaps.

Pages never see real disk paths during import / save: imports produce `resourceRef`s (reusing the same ledger and JSON shape behind `bridge.resource.*`, with `resourceId` an opaque random value, not a key chosen by the plugin author); save targets produce `destinationRef`s carrying only the opaque `destinationId` and `kind` (`"file"` or `"directory"`), with the real path kept only in host memory.

When the page first subscribes to file imports, the host sends the success response before delivering still-valid imports buffered for that document; existing buffer capacity and expiry limits still apply. The page kit reads images and text concurrently. Successful `images` and `texts` each retain their relative order from the original `files` list. Failed reads are omitted from the successful classifications, while `files` retains the received entries; do not align different classifications by array index.

**Scope and lifecycle of operations, destinationRef tickets, and import leases:**

- Each `pick_files` / `import_directory` / `pick_save_target` / `pick_save_directory` / `commit_save` is one operation; only one of the first four may be in progress at a time in the entire Blender process, while `commit_save` is not subject to this limit. Operations have no wall-clock business timeout (the user may stay in the native file browser arbitrarily long); completion results are delivered asynchronously via the `nexus.resource.completed` event described in `protocol.md`. Normal completion releases the operation record and the process-level occupancy; when the page gives up proactively, it calls `cancelOperation`. Window close, page reload, or connection loss marks the page's operations invalid and cleans up page-derived resources; an already-open native dialog keeps a minimal terminal record and process-level responsibility until the real callback returns. A late callback only releases the native responsibility and triggers a deferred provider election — no result is delivered to an invalid page. When cleanup fails, the unreleased handles and ledger records are kept and retried along the same terminal record later.
- `destinationRef` tickets have no wall-clock TTL: they are released only when a save commit ends (whether it succeeded, failed writing, or was abandoned at the planning stage), when the page explicitly calls `cancelOperation`, or when the owning session is cleaned up. A file ticket may only be attempted by the first item of its batch; a directory ticket may be used by multiple items of its batch in sequence. Once a ticket is taken by a batch, other concurrent batches cannot take it again. After the selection result has been delivered, cancelling the original selection still revokes unclaimed tickets and must match the original operation’s full document binding. Once a batch has taken the ticket, cancelling the selection does not affect that batch; cancel the save batch itself instead. Successfully written user files are not deleted by cancellation.
- Every successfully published import item registers an independent 600-second lease with no renewal entry. Images and text are released early via `resource_loaded` after the page kit has actually read them; binary imports only deliver a lazy-read reference first, so `resource_loaded` does not release them — the page may call `resource.arrayBuffer` within the lease, and the obtained `ArrayBuffer` no longer depends on the staging file. `failed` / `released` release any type; binaries not explicitly released are revoked by lease expiry or session cleanup. A missing or already-released item does not block the rest of the batch; `traceId` is for diagnostics only and does not participate in release decisions.

When a page uses `nexus-file-input-takeover.js` to handle a standard file input, the script calls `reportImport` to release each file’s temporary storage as soon as it has copied the bytes into a standalone `File`. Skipped files can be released immediately, and a failed read releases its item with a failure receipt. When the same input is used again, a slower earlier read cannot overwrite the newer selection. The page can still use any `File` it has already received. If an older bridge lacks receipt support or a receipt never reaches the host, the host reclaims the remaining resources when the lease expires or the session ends.

The default image route reuses the existing `loadImage`: `arrayBuffer -> data URL -> <img>`, falling back to a Blob URL only when data-URL construction or browser decoding fails. SVG is the exception: imports produce `resourceRef.kind` fixed as `binary` (not `image`); the zero-code rendering path inserts a pure data URL into `<img>` (without going through `innerHTML`, avoiding potential script execution) and does not participate in the Blob fallback; pages consuming SVG bytes themselves must call `resource.arrayBuffer`.

Use `timeoutMs` to set the response wait for an individual request. The wait for a pick or save commit ends when the page receives its operation ID. High-level saves apply the same budget separately to selection, each upload ticket request, and the commit start response. The dialog, upload body, and disk writes follow their own lifecycles. A `timeout` rejection leaves the outcome unknown. The host may have accepted the request and a save may already have written some or all of its files. The SDK cleans up late responses by operation ID and never replays a pick, upload, or commit after a timeout. Delivered imports the page never reads and unused uploads still follow existing lease or session cleanup.

For a file destination, the full path selected in the save dialog is the initial target. For a directory destination, the host sanitizes each suggested name and fills in a missing extension when it recognizes the uploaded MIME type.

Save commits (`commitSaveResource` / `commitSaveResources`) write to a temporary file in the target directory. The temporary name stays short even when the target name is long. The host writes bytes in slices on Blender app timers, verifies the byte count, then publishes the complete file atomically and cleans up the temporary file on failure. The ticket, upload ledger, and operation registries require main-thread access, so commits run on the main thread. Slicing reduces the time a single callback occupies the main thread on ordinary disks. A single slice or final publish can still block on a slow or unresponsive disk.

At submission start, the host reads the window's `resource_io.exports` and enforces it before each item begins writing. Without an `exports` declaration, no additional window-level type or byte restrictions apply; upload-channel budgets remain in force. `accept` matches the type and subtype of the MIME recorded in the upload ledger, ignoring case and parameters after the semicolon just as the window declaration does. It does not check the filename extension or perform content-security inspection. `max_file_bytes` uses the verified actual file size. `max_batch_bytes` limits the combined bytes successfully written across all destinations in one submission. Items are processed in request order: an item exceeding the remaining budget fails, while later items that fit can still succeed. Failed items spend no budget, successful files are not rolled back, and separate submissions have separate totals. Policy rejections use the existing per-item outcome with `type_not_allowed`, `file_too_large`, or `batch_too_large`, and release the consumed upload file; destination tickets follow their existing consumption rules.

During save planning, filename conflicts combine the window declaration with the page request:

| Window `overwrite` declaration | Relationship to page `onConflict` |
| --- | --- |
| Undeclared, `confirm`, or `overwrite` | Preserve the page request: default `confirm` returns `name_conflict` on a clash, explicit `overwrite` permits replacement, `rename` adds a numeric suffix, and `error` rejects |
| `rename` | Reject when the page requests `error`; otherwise rename automatically, never force an overwrite |
| `error` | Always reject a clash; the page cannot relax this rule |

The trusted page remains responsible for the second confirmation in `confirm` mode; the host neither opens another prompt nor verifies a click. After confirmation, pick a new destination ticket, upload the content again, and retry with `overwrite` or `rename`; window declarations of `error` or `rename` still apply as shown above.

The current state of the standard `<input type="file">` / `<a download>` entries, the DOM zero-code attributes, and the adapter style are in `entry.md`; wire request / response shapes and the injection seam are in `protocol.md`.

## In-page translation of remote pages

An add-on can use `plugin.browser(key).page_translation(...)` on its own top-level HTTPS `remote_page`. The framework extracts readable HTML text, skipping forms, editable or hidden sections, code, child frames and text marked untranslatable. Links and elements stay in place. The add-on selects the translation service, names it before the user agrees to send text, respects Blender's online-access preference and offers cancellation and restoration.

Start with `begin` and keep the returned task ID. Use `poll` to read progress. For a `batch`, return plain translations with their original IDs via `apply`. After `applied` or `more`, call `next`. Pass the original task ID to each of these follow-up calls. Stop on `complete`, `partial` or error. Discard late results after reload, navigation or closure. Use `cancel` to stop subsequent batches. Use `restore` and poll its new task ID for the number of restored nodes. Text changed by the page is skipped.
