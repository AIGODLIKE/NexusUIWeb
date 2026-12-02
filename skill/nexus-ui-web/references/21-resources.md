# 21 Sending Data to the Web Page

## When to use

Use this to send Blender-side content to the page for display or download: textures, render results, meshes, or exported files. Publish it with **`bridge().resource`**. The page receives a **resource reference** (not the file itself) and then retrieves the content through that reference.

## Procedure

### 1. Publish a resource from Python

```python
res = plugin.bridge().resource   # Four publication methods:

ref1 = res.bytes("my-text", data=b"hello", mime="text/plain", kind="text")  # In-memory text
ref2 = res.file("my-config", path="/abs/path/data.json", mime="application/json")  # Disk file
ref3 = res.image("my-tex", image=bpy.data.images["Grid"])                  # Blender image
ref4 = res.mesh("my-mesh", object=bpy.context.active_object)               # Blender object → mesh
```

- The returned `ref` is a dict (a resource reference) that can be returned directly from an action or sent to the page as a state field;
- `ttl_seconds` controls expiry of the resource token. Expiry makes its URL unusable. Cache cleanup may later reclaim the underlying record and data. Use `window_key` to restrict the resource to one window;
- The four `image` sources are mutually exclusive: choose exactly one of `data=` / `path=` / `image=` / `source=`; `mesh` allows at most 500,000 triangles by default (`max_triangles` can change the limit).
- For Blender `image=`, relative paths resolve against the image’s linked library, or the main file for unlinked images. An unavailable original uses the existing PNG export fallback; a same-named file beside the main file does not replace a missing linked original.
- PNG export fallback uses PNG encoding regardless of the scene output format, retains scene color management, and restores scene format, color mode, and bit depth after success or failure without changing image settings. Temporary export files are cleaned up.
- Publish PNG, JPEG, GIF, WebP or HDR bytes with `image(data=..., mime=...)`. `bytes()` and `file()` publish binary or text resources and reject these supported image types; they do not bypass image validation.

### 2. Retrieve it on the page

The trusted page's injected SDK provides these methods directly.

```js
const webui = window.acquireNexusWebUI();

// Turn it into a displayable URL (works for images and download links)
const { url } = await webui.resource.url(ref);
document.querySelector("img").src = url;

// Or retrieve the bytes directly (use this when you need to parse them yourself)
const buf = await webui.resource.arrayBuffer(ref);
```

### 3. Typical combination: return a reference from an action

```python
def _preview(payload, context):
    img = bpy.data.images.get("Render Result")
    if img is None:
        return {"ok": False}
    ref = plugin.bridge().resource.image("render-preview", image=img, ttl_seconds=300)
    return {"ok": True, "ref": ref}

plugin.bridge().action("plugin.my_addon.preview", _preview)
```

```js
const r = await webui.action.call("plugin.my_addon.preview");
if (r.ok) {
  const { url } = await webui.resource.url(r.ref);
  imgEl.src = url;
}
```

## Combined example

Display the current render result on the page when the user clicks “Refresh Preview”:

Python (put the handler at module scope; register it after `_get_plugin()` completes `bind()`):

```python
def _render_preview(payload, context):
    rr = bpy.data.images.get("Render Result")
    if rr is None or not rr.has_data:
        return {"ok": False, "message": "No render result is available yet."}
    ref = _get_plugin().bridge().resource.image(
        "render-preview", image=rr, ttl_seconds=300)
    return {"ok": True, "ref": ref}

# In _get_plugin(), after _plugin = bind(...):
_plugin.bridge().action("plugin.my_addon.render_preview", _render_preview)
```

Page:

```js
async function refreshPreview() {
  const webui = window.acquireNexusWebUI();
  const r = await webui.action.call("plugin.my_addon.render_preview");
  if (!r.ok) { showHint(r.message); return; }
  const { url } = await webui.resource.url(r.ref);
  document.getElementById("preview").src = url;
}
```

### 4. Reverse direction: send a file from the page to Python

The page uploads bytes as an action attachment, and the Python handler reads them:

```js
const bytes = new TextEncoder().encode("hello");
await webui.action.callWithResource("plugin.my_addon.upload", { resource: bytes, mime: "text/plain" });
```

```python
def _upload(payload, context):
    taken = context.resource.take((payload or {}).get("resourceId", ""))  # The key is camelCase: resourceId
    text = taken.path.read_text(encoding="utf-8")   # taken contains path/mime/byte_length
    return {"received": len(text)}

# take requires explicit write permission at registration (both permissions are required):
plugin.bridge().action("plugin.my_addon.upload", _upload,
                       permissions=("nexus_web.action.plugin.call", "nexus_web.resource.write"))
```

Note: `take` is one-time only (a given `resourceId` can be taken only once). The framework deletes the staged file after the handler returns; if you need to keep it, read or copy it from inside the handler.

## Common mistakes

An uploaded thumbnail can start `WebPlugin.begin_drag` from inside the action handler, before the temporary upload file is deleted. Model or other business bytes must be read/copied separately when they need to outlive the action. See [30 Windows and Layout](30-windows-and-layout.md) for the drag lifecycle.

1. **Sending a file path directly to the page** — the page cannot read a disk path; publish a resource and retrieve it through the reference.
2. **Reusing an expired URL** — request `webui.resource.url(ref)` again. The framework can issue a fresh URL while the record and data remain, the revision matches and the document has enough capacity. If cleanup removed the resource or the original revision is gone, obtain a fresh reference from its publisher.
3. **Making a mesh too large** — exceeding `max_triangles` fails; decimate a large model first or increase the budget.
4. **Filling in multiple image sources** — `data=`/`path=`/`image=`/`source=` are mutually exclusive; fill in only one.
5. **Displaying bytes retrieved from the page as text** — `arrayBuffer` contains binary data; use `resource.url` to display an image.

## Native video playback

For trusted virtual-local pages using the runtime component matched to the embedded framework, request
`webui.resource.url(ref, {mode: "media"})` and assign its URL directly to a video
element. Only authorized `video/*` media reads are accepted. Do not fetch the
media URL into a full buffer. Reserve `/.nexus-web/media/` within the page root.
Both platforms retain official CEF binaries. Codec support is independent of
range support and must be tested with the actual runtime. The tested Mac package
plays WebM but rejects the H.264 MP4 sample as unsupported.

Tokens are reused before expiry. On expired-URL read failure, the business owner
combines renewal/republishing for one page and asset version, then shares the new
descriptor with waiting players. Track selection and each reload independently,
preserve the current pause intent, and stop automatic retries after one recovery
round. Buffered content is not erased by token expiry or revocation.
See the two-player maintenance page in `examples/maintenance/media/`.
