# 22 File Interaction

## When to use
Host-to-page completion backpressure keeps the unadmitted result for a later pump without spending write-failure retries. Once admitted, the transport owns bounded delivery; never replay the save or import. A page transport failure terminates its pending operations.


Use this when a window needs to work with the user's local files: drag in an image, paste a file, click a button to choose a file for import, or save page content to disk.

**Remember these three framework characteristics first**:

1. **File drop and file-list paste are enabled by default** for accepted file types. Import declarations can adjust types and budgets, enable host handling of clipboard bitmaps, and enable recursive directory import;
2. **`external_files` and `resource_io` are mutually exclusive** — choose one per window; `resource_io` can be used only for local-page windows;
3. **Desktop drag-and-drop is host-level input** — it is not browser HTML5 drag-and-drop: the page does not receive `dragover` highlighting, and after the drop the framework sends the file to the page as a resource. **Do not write HTML5 drag-and-drop code**; use the page SDK below.

## Procedure

For a plugin-owned image following the cursor between page content and Blender scene space, use `WebPlugin.begin_drag`, `drag_state`, and `cancel_drag` as described in [30 Windows and Layout](30-windows-and-layout.md). That interaction uses plugin actions and business data, separately from the operating-system file import gestures described here.

Preview movement is coalesced by the host until drawing; terminal gestures resolve their current destination. An absent final target must not fall back to a previous preview hit.

### 1. Choose the file API and its scripts

For basic operations, the injected `webui.resource` already provides `url`, `arrayBuffer` and `pickFiles`. For the higher-level `webui.resourceIO` helpers and declarative controls below, copy the scripts you use from the embedded `nexus_web/websdk/` to the page directory (for example, `web/vendor/`) and load them in this order:

```html
<script src="vendor/nexus-resource-io.js"></script>   <!-- Core: resource events and calls -->
<script src="vendor/nexus-resource-dom.js"></script>  <!-- Optional: zero-code attribute layer -->
<script src="vendor/nexus-resource-kit.js"></script>  <!-- Automatic mounting entry point; must be last -->
```

The load order is mandatory: `io`/`dom` must come before `kit`. For canvas-based components, you can also add `nexus-resource-adapter-fabric.js` (a reference implementation of a `fabric.js` adapter).

Resource transfers and pending file operations belong to the current page. Closing or reloading it ends their page-side promises and aborts active transfers; late results must not update the replacement page. Handle promise rejection in the page, and acquire its fresh bridge after navigation instead of retaining old bridge or subscription objects.

Call `resourceIO.dispose()` when its owner is finished. Pending subscription handles are released when they arrive, and late file reads no longer notify listeners or start DOM dispatch. Reads already underway still report their receipts; shared host listeners owned by other instances remain active.

### 2. Choose an approach

**Tier 1: zero-code attributes (simplest)** — write only HTML attributes:

```html
<div id="gallery" data-nexus-import="images" data-nexus-import-mode="append"></div>
<button data-nexus-pick="images" data-nexus-accept="image/*" data-nexus-target="#gallery">Import Images</button>
<button data-nexus-save="image" data-nexus-source="#board" data-nexus-name="board.png">Save Canvas</button>
```

Give the gallery a visible, hit-testable area in the page's stylesheet; an empty container has no useful drop area:

```css
#gallery {
  min-height: 120px;
  border: 1px dashed currentColor;
}
```

Drop targeting uses the drop location. Paste targeting uses the event position; the current host supplies no paste coordinates, so it falls back to the viewport center rather than the mouse position. That point must hit a marked region for automatic rendering. Picker buttons use their explicit `data-nexus-target`; use import callbacks when business logic must choose another target.

A bare `<canvas>` needs no marker; the built-in adapter handles pixel rendering when the drop or paste placement hits it, and falls back to the canvas pixel center when a placement point falls outside the canvas. Setting `data-nexus-import="event"` or `data-nexus-import-mode="event"` on either a `<canvas>` or an ordinary container skips built-in rendering while preserving import event callbacks.

When `data-nexus-accept` is omitted, `data-nexus-pick="images"` defaults to `image/*` filtering, matching `resourceIO.pickImages()`. A `data-nexus-save` button stays silent when cancelled and shows a visible alert on real failures such as name conflict, broken image source, invalid configuration, or write failure.

**Tier 2: standard web entry points** — ordinary `<input type="file">` and `<a download>` work directly, with no declarations. Include the two takeover scripts (`vendor/nexus-file-input-takeover.js` and `vendor/nexus-download-takeover.js`) with ordinary `script` tags. The scripts are enabled by default; when you explicitly need to disable or re-enable them temporarily, call `NexusFileInputTakeover.disable()`/`enable()` and `NexusDownloadTakeover.disable()`/`enable()` respectively.

Disabled file inputs do not open a picker. Both programmatic `.click()` (including detached controls and controls inside closed Shadow DOM) and real clicks (including inside open Shadow DOM) run the page's own click handlers once before takeover: handlers can clear previous values, update attributes or download links, stop propagation, or cancel with `preventDefault()` / `return false`, while download takeover retains the final Blob even when the URL is revoked immediately during or after the click. Single-select file inputs forward `multiple: false` to open a single-file picker without overwrite checks. A successful selection fires `input` followed by `change`. Canceling fires `cancel`. All three events bubble, and only `input` crosses a Shadow DOM boundary.

**Tier 3: component adapter** — register an adapter when a component has its own coordinate system (for example, a canvas library):

```js
webui.resourceIO.registerAdapter({
  id: "my-canvas-adapter",
  priority: 20,
  canHandle(ctx) { /* Whether the drop point is inside my component */ },
  import(ctx) { /* Place it after converting coordinates with ctx.localPoint(...) */ },
});
```

Required fields: `id`, `canHandle(ctx)`, and `import(ctx)`; optional fields are `priority` (default 50; the built-in canvas is 10), `export(ctx)`, and `dispose()`.

**Tier 4: custom JavaScript** — take full control yourself:

```js
const webui = window.acquireNexusWebUI();
webui.resourceIO.onImages((event, meta) => {
  if (meta.subscriptionId === null) return;
  event.images.forEach((entry) => document.body.appendChild(entry.image));
});
const picked = await webui.resourceIO.pickFiles({ accept: "image/*" });   // User cancellation → null
const text = await webui.resourceIO.pickFiles({ accept: "text/plain" });  // .txt and .text files
const dir = await webui.resourceIO.importDirectory();                    // Import an entire directory (cancellation → null)
if (dir?.rejected.length) console.warn("Some or all files could not be imported", dir.rejected);
const saved = await webui.resourceIO.saveFile(bytes, { name: "a.txt", mime: "text/plain" });
if (saved.ok) console.log("saved as", saved.fileName);                    // Cancellation/failure → result object
```

A pick button with `data-nexus-target` writes only to that target through the built-in DOM or canvas importer, once, and still sends normal import notifications. Explicit `data-nexus-import*` attributes on the button take precedence, followed by the target element's declarations, and finally inference from the button kind. The target is resolved after import notifications; a missing match never redirects the import to the viewport center. `targetElement` in notifications retains its hit-test meaning. Picks without an explicit target retain automatic hit-test dispatch.

The four import callbacks (`onImport`, `onFiles`, `onImages`, and `onText`) take `(event, meta)`. Host subscriptions preserve `name`, `subscriptionId`, and `dropped`. A completed file or directory pick, including a pick button, also notifies matching callbacks with `name` set to `nexus.external_files.import`, `subscriptionId` set to `null`, and `dropped` set to `false`. In TypeScript, check `meta.subscriptionId` for `null` before using it as a string. When processing a picker result directly, use the check in the example to avoid handling it twice.

When the user cancels, `pickFiles`/`pickImages`/`importDirectory` resolve to `null`; `saveFile` / `saveFiles` return results with `cancelled=true` for normal selection or commit cancellation. These normal cancellations do not reject. Upload or communication failures still reject; high-level saves and standard download takeover revoke destination tickets not yet taken by a commit. Cleanup failures preserve the original save error and enter SDK diagnostics. Read the full return value from `importDirectory` or listen for `onImport`. `files` contains received resources, including images or text that may subsequently fail decoding and also appear in `rejected`. Check `images`, `texts`, and `binaries` for the classified results; binary references still need application-specific reading and parsing. `onFiles` only means `files` is nonempty, not that the contents are usable. Candidates found while scanning the directory remain subject to the existing file-count, size, and type policies; a successful scan does not mean every file will be accepted.

The file APIs accept `timeoutMs` to wait for each request response. High-level saves apply it separately to selection, each upload ticket request, and the commit start response. After the start response, the page waits for the completion event regardless of how long the dialog stays open or the host spends writing. A `timeout` rejection leaves the outcome unknown, including which files the host already wrote. Keep that error distinct from normal cancellation and avoid replaying the call automatically.

For low-level save selections, cancelling the original selection operation also revokes its unclaimed destination ticket after the result has been delivered. The cancellation must belong to the same page binding. Once a save batch has taken the ticket, cancel that batch itself; cancelling the earlier selection does not stop it or delete successfully saved files.

The resource IO kit batches compatible image/text read receipts within the complete wire-message limits. Successful reads and failed reads remain distinct; unread binary references are not acknowledged. Unconfirmed receipts stay queued after a send failure and are tried on the next import or disposal flush, without a background retry loop. Session cleanup and lease expiry remain the cleanup backstop.

The first successful import subscription is confirmed before the host delivers still-valid buffered imports. The kit reads concurrently, but successful `images` and `texts` each keep their relative order from `files`, including when other reads fail. The classifications cannot be aligned by array index.

### 3. Configure file sources, limits and optional behavior (Python side)

Omitting `accept` leaves the native dialog unfiltered; supported MIME types map to their extensions (`image/*` keeps `.png`/`.jpg`/`.jpeg`/`.gif`/`.webp`, `image/jpeg` / `image/jpg` maps to `.jpg` and `.jpeg`, `text/plain` maps to `.txt` and `.text`, `text/markdown` maps to `.md`, `image/vnd.radiance` / `image/hdr` / `image/x-radiance` map to `.hdr`, `application/vnd.excalidraw+json` maps to `.excalidraw`), explicit extensions such as `.csv` are also supported, and any list containing a full-match token (`*`, `*/*`, `application/octet-stream`, etc.) yields `*`. File picking (`resource.pickFiles`, `resourceIO.pickFiles`, `resourceIO.pickImages`) also accepts an optional boolean `multiple` (defaults to `true` for multi-select compatibility; `false` opens a single-file picker; non-boolean values are rejected). Directory and save pickers do not support `multiple`. This display filter does not replace the host's declared resource permissions. The same filtering applies to ordinary file inputs and custom JavaScript pick/save calls.

The host matches an import declaration against the MIME inferred from the file extension. Use `application/json` to allow `.json` imports, which the page kit reads into `texts`. A missing or unrecognized extension is treated as `application/octet-stream` and appears in `binaries` when accepted, even if the file contains an image.

```python
spec = web.window(
    web.local_app("web/index.html"),
    size=web.window_size((960, 640)),
    external_files=web.external_files(accept=("image/png", "image/jpeg")),  # Accept only these two image types
)
```

To have the framework import a pasted clipboard bitmap (for example, a copied screenshot), explicitly include `paste_image`. Otherwise the page receives ordinary browser paste input. For directory picks that should include subdirectories, set `directory_recursive=True` on `web.resource_imports(...)`.

```python
resource_io=web.resource_io(imports=web.resource_imports(sources=("drop", "paste_files", "paste_image")))
```

Export declarations are enforced by the host for every save route, including standard downloads. `resource_io=web.resource_io(exports=web.resource_exports(...))` limits the upload's registered MIME type and subtype (`accept`, ignoring case and parameters), verified single-file bytes (`max_file_bytes`), and total successfully saved bytes per submission (`max_batch_bytes`). This is not content-security scanning. Without `exports`, existing unrestricted-type saves remain available within upload budgets. Batch saves return outcomes in request order; an oversized item can fail while later items that fit still succeed. Check `ok` and `code` (`type_not_allowed`, `file_too_large`, `batch_too_large`); successful files are not rolled back.

For a file destination, save planning starts from the full path selected in the save dialog. For a directory destination, the host sanitizes each suggested name and fills in a missing extension when it recognizes the uploaded MIME type.

Standard download links open the Blender save dialog. If the file exists and the window allows replacement, the page shows its name and asks whether to replace it. Windows configured to rename or reject duplicates apply that policy directly. A new name remains protected if another writer creates it during the save. A failed commit shows an alert on the page. If a removable drive cannot safely publish a new file, save on the computer first, then copy it to the drive.

For conflicts found during save planning or final publication, a window's `overwrite="error"` rejects the save; `overwrite="rename"` forces renaming unless the page requests rejection. A page's `onConflict:"error"` is always respected. Otherwise, `confirm` and `overwrite` declarations preserve the page request: default `confirm` returns `name_conflict`, and the trusted page handles confirmation. To retry, pick a fresh destination and upload again, then request `overwrite` or `rename`; the window's stricter rules still apply. Do not reuse consumed upload or destination references. Files created by another writer during copying are also protected: only explicit overwrite can replace them; rename tries another available name. If the destination filesystem cannot atomically publish without replacement, the save fails instead of overwriting.

## Combined example

An image collection region: use the gallery styles above so it has an initial drop area. Drops onto the region and imports from the button enter the gallery; automatic paste display requires the placement point to hit it. Add separate image or canvas save controls when needed, as described above.

```html
<div id="gallery" data-nexus-import="images" data-nexus-import-mode="append"></div>
<button data-nexus-pick="images" data-nexus-accept="image/*" data-nexus-target="#gallery">Import Images</button>
<script src="vendor/nexus-resource-io.js"></script>
<script src="vendor/nexus-resource-dom.js"></script>
<script src="vendor/nexus-resource-kit.js"></script>
```

On the Python side, no declaration is needed — it works directly. To accept screenshots, declare `paste_image` as shown above.

## Common mistakes

1. **Writing HTML5 `dragover`/`drop` code** — host-level drag-and-drop does not dispatch those events; use the framework SDK.
2. **Loading the SDK in the wrong order** — `kit` must come after `io`/`dom`; with the wrong order, capabilities such as `registerAdapter` are unavailable.
3. **Referencing a missing helper script** — copy each helper referenced by the page from `websdk/` to the path used by its script tag. Basic `webui.resource` methods are already injected.
4. **Declaring `external_files` and `resource_io` together** — they are mutually exclusive; window planning rejects this immediately.
5. **Attaching `resource_io` to `dev_server`/a remote page** — only local pages are allowed; window planning rejects this.
6. **Waiting for screenshots without a declaration** — Ctrl+V bitmap input requires an explicit `paste_image`; otherwise it is handled as ordinary web paste input.

File operations reserve bounded waiting responsibility before starting. A completion arriving before its start response still resolves the same operation once. `rate_limited` can reject excess pending starts; refresh or page close releases pending operations. Do not replay a save or import merely because its response is missing.

Binary uploads and reads share 32 active transfer slots, reserved before reading a Blob or starting a request and retained across read retries. Reduce concurrency on `rate_limited`; completion or failure frees the slot, and page disposal aborts transfers. Uploads above the existing 64 MiB limit fail before the SDK reads the body.

Transform operation identity is managed by the framework. Reusing an explicit `interactionId` after an operation finishes does not reuse its internal operation key; late updates or cancellation from the earlier operation cannot affect the new one. Keep using the public transform API and do not call the internal native transport directly.

### Click-to-place from a hidden page

Use `plugin.begin_drag(key, preview=WebDragPreview(path), mode="click", hide_source=True, validate_target=validate)` for click-to-pick-up placement. The synchronous validator returns `WebDragFeedback`: reject unsupported targets without ending the gesture, and supply an optional label, region-pixel marker, or bounds. Use the transient `target.region_pointer` to select the actual WINDOW subregion in quad view. Prepare files and previews before starting; import exactly once after a `dropped` result. The framework does not create Blender content.

Cancellation restores the surviving page without text focus; a successful drop leaves it hidden. Provide a reachable Blender header entry that checks `plugin.is_window_hidden(key)` and calls `plugin.show_window(key)` instead of reopening or closing the page. Restoration cancels that window's active drag and may relocate the same page to the current supported area if its original area is temporarily unavailable. Closing the page remains destructive to its drag. Do not use framework internals or another modal operator for hiding or placement.

## Video preview after import

For authorized video snapshots, use the media URL mode described in
[resource handling](21-resources.md#native-video-playback). Import/upload size
limits, actual codec decoding and byte-range playback are separate contracts.
This mode neither expands accepted import formats nor adds transcoding.
