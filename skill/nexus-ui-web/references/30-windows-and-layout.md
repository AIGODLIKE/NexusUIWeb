# 30 Windows and Layout

## When to use
A page window-close request waits for actual dispatch of its successful response before the host closes the window. Queue admission alone is insufficient. A stopped receiver fails within the transport deadline; do not add timers to force a successful close or replay the request.


Use this to adjust a window's appearance and behavior: size, position, transparency, a draggable title bar, multiple windows, multiple area instances, and page navigation control.

## Procedure

### Size and position (declare both in `web.window(...)`)

```python
spec = web.window(
    web.local_app("web/index.html"),
    size=web.window_size((640, 420), minimum=(360, 260)),   # Initial viewport is required; edge resizing defaults off
    placement=web.window_placement("top_right", margin=(24, 24)),  # 3 × 3 anchor placement
    # Or exact coordinates: placement=web.window_position(100, 80),
    transparent=True,     # Enable the page's hit shape and draggable title bar
)
```

Available grid positions: `top_left` / `top` / `top_right` / `left` / `center` / `right` / `bottom_left` / `bottom` / `bottom_right`.

### Opt-in edge resizing

Keep resizing off unless the author or task explicitly needs it. A component library does not imply opt-in. Enable it per window with:

```python
size=web.window_size((640, 420), minimum=(360, 260), maximum=(1200, 900), resizable=True)
```

The host owns cursors and gestures on all edges and corners of the entire rectangle, including transparent margins. Bounds are viewport units (1–4096 per axis when omitted); equal bounds lock an axis. The same browser page receives new available space without reload or whole-page scaling. Use responsive Grid/Flex, wrapping and overflow while keeping text and controls at their original sizes; do not add DOM edge handlers, root-font scaling or periodic host resizing. Existing title-bar markers still move the window outside its narrow resize border. With automatic overflow handling, the host leaves room to grab the edges inside the Blender editor, outside overlapping sidebars and toolbars, and limits expansion at the available boundary. Explicit `overflow="none"` allows edges to leave the editor. Old embedded copies retain their non-resizable behavior even when their old declaration says True; upgrade the framework before opting in. Reuse retains the existing policy; reopening plans from the initial declaration without persisting the last gesture.

### Opt-in dynamic space fitting

Use `avoid_side_panels=False` for the full editor WINDOW region or `True` to avoid overlapping side panels. Omit it to retain the existing behavior. This option also works on fixed-size windows.

`auto_fit=True` limits each viewport axis to the available editor space before first visibility and after settled changes to editor size, sidebars, display scale or display. It defaults off and is independent of `resizable`; all four combinations work. Single-window opens and `target=web.area_target(...)` share this capability.

```python
spec = web.window(
    web.local_app("web/index.html"),
    size=web.window_size((960, 640), minimum=(640, 400), auto_fit=True, resizable=True),
    placement=web.window_placement("center"),
)
plugin.open_window("main", spec)
```

`initial` is the preferred size, not a gesture maximum. Automatic shrinking preserves that preference and restores it when space returns. Successful manual resizing changes only the axes actually adjusted; a deliberately smaller window stays smaller on a larger display. Moving does not change size preference. Reuse retains policy and preference; closing clears them and reopening plans from the new declaration. Delayed Windows acknowledgements use the existing completion flow rather than recording stale geometry at pointer release.

Bounds constrain automatic and manual changes. The framework cannot infer page usability: authors must choose a meaningful `minimum`. Below that minimum, preserve the bounds and title reachability while allowing necessary overflow; not every control can remain visible. Explicit `overflow="none"` conflicts with auto fitting and is rejected before opening. A new auto-fit window requires a valid target editor region; temporarily unavailable measurements leave an existing window unchanged.

Fitting reuses the host display watcher, toolbar/sidebar boundaries and margins. Do not implement a competing resize timer or change page fonts or user scale settings. Restoring an entire framework-hidden window recalculates its geometry; hiding page elements internally is separate. Geometry changes keep the same document: pages must adapt their content, menus and overlays to the real viewport while retaining content, selection, pan and zoom. Moving across displays means moving the Blender window; Web windows remain embedded in their editor and are not automatically tiled. Explicit fixed-geometry maintenance disables automatic display following and fitting; position-only maintenance preserves both.

### Area-filling mode and in-place layout updates

For full-editor canvases, workspaces, or asset browsers that should fill the Blender editor edge-to-edge without closing and reopening on fullscreen or area splitter changes, use `web.window_fill(...)`:

```python
spec = web.window(
    web.local_app("web/index.html"),
    size=web.window_fill(avoid_side_panels=False),  # True stays clear of overlapping T/N sidebars
)
plugin.open_window("canvas", spec)
```

`web.window_fill(...)` opens at the exact editor `WINDOW` region size (no 64px top clearance or border gap), tracks Blender fullscreen toggles, splitter drags, sidebar toggles, and display-scale shifts in place without reloading the page or recopying resources, and opts out of CSS window dragging and title-bar shifts. Do not combine `web.window_fill(...)` with `placement`, `resizable=True`, or `auto_fit=True`.

To resize, move, or switch an already-open window between floating and fill mode without closing or reloading it, call `plugin.set_window_layout(window_key, *, size=..., placement=...)`:

```python
plugin.set_window_layout("main", size=(960, 640))
plugin.set_window_layout("main", placement=web.window_placement("top_right", margin=(16, 16)))
plugin.set_window_layout("main", size=web.window_fill(avoid_side_panels=False))
plugin.set_window_layout("main", size=web.window_size((720, 480)), placement=web.window_placement("center"))
```

### Draggable title bar (three-marker pattern)

The host coalesces active title-bar movement and captured Web movement to the latest position at the owning display's cadence. Drag-threshold detection and final release retain their ordering. Do not add a mouse handler, redraw timer or page-side position loop to compensate for high mouse report rates. Display cadence does not guarantee the same actual drawing rate.

Ordinary hover skips Blender's superseded intermediate moves and shares one hit result between cursor handling and pointer dispatch. Blender-owned input still passes through, including panel-exit cleanup.

A middle-button drag that begins over an unmarked gap goes to the window below or to Blender. While a transparent window is waiting for its panel layout, a new middle-button press follows the same route. The gesture keeps its owner through release.

Transparent local windows use these page markers. An explicit Python `transparent=True` or `False` takes priority. If omitted or set to `None`, the local entry HTML can enable transparency with `<meta name="nexus-web-window-transparent" content="true">`. The default is opaque with rectangular hit testing. Use this markup for a transparent local window:

```html
<main data-nexus-window data-nexus-hit="rounded">   <!-- Complete clickable shape -->
  <header data-nexus-drag>
    Title bar (drag to move the window)
    <button>Shallow native buttons are excluded automatically</button>
    <my-close-button data-nexus-no-drag>×</my-close-button>
  </header>
</main>
```

- `data-nexus-window`: the active hit region; `data-nexus-hit` supports shapes such as `rounded` and `circle`;
- `data-nexus-drag`: the host drag handle; `data-nexus-no-drag`: an excluded region;
- Automatic exclusions cover only shallow `button`, `input`, `textarea`, `select`, `a[href]`, and `[contenteditable]` elements on the current page. Buttons inside a third-party Web Component's Shadow DOM are not covered; the component host must explicitly set `data-nexus-no-drag`, or a click is treated as a drag;
- Do not mark the title bar with both `window` and `drag` (then only the title bar can be clicked);
- Dragging sets the manual position. When the available area changes, an ordinary fixed-size window moves vertically as needed to keep its top drag region reachable. With automatic overflow handling, a resizable or auto-fit window can also shift horizontally to keep its edges accessible. With `auto_fit=True`, its viewport can shrink and expand within the declared bounds;
- Replacing the entire page (including frontend build output) is the easiest way to lose these three markers. After replacement, check it statically with `scripts/check_page.py`; a complete static result requires both `ok=true` and `coverage_complete=true` (a screenshot cannot show whether dragging works).

### Visual shape and click shape

These are two separate things that must be checked: CSS, SVG, or a component library draws the **visual shape**; `data-nexus-window` and `data-nexus-hit` tell the host where to receive clicks, which is the **click shape**. A third-party component library usually draws its own components and does not automatically change the ordinary page shell or the host hit region.

- If the design intent emphasizes the window's outer edge, the final screenshot must make that feature directly visible; a claim based only on copy or a few asymmetric corner-radius values is not enough;
- The click shape should be stable, easy to operate, and broadly consistent with the visual outline. It does not need to track every tiny fluctuation in a decorative line;
- `scripts/check_page.py` can find static markers, resources, and common cases where a third-party control in the drag region was not excluded. It cannot prove that dynamically generated content matches the visual and click outlines; inspect the visual outline in a screenshot, then close and hide the UI and perform real interaction according to the current acceptance level.

### Keyboard shortcuts

Normal key releases retain the current event’s modifiers, even when they differ from the matching press. Forced releases on focus loss or window closure clear modifiers.

Editing shortcuts Ctrl+A/C/V/X/Y/Z and Ctrl+Shift+Z arrive as real `keydown` / `keyup` events with the existing Meta mapping. Handle the operation and call `preventDefault()` in `keydown` to replace default editing; observing without cancellation preserves it. The editing command travels with the key-down and is applied as browser default handling, keeping fast shortcut/typing sequences in order. Key-up never executes it. Host file-list paste takes over by default; bitmap takeover requires an explicit `paste_image` declaration. Other paste input stays with the browser; see reference 22.

### Display scaling

The framework derives physical window size from the declared CSS viewport and the target Blender window's display scale. Public windows automatically follow display and Blender UI-scale changes. A window waiting for a physical slot or for its previous surface to finish teardown retains its open or rebuild intent and uses the latest host-derived geometry when it starts; closed or failed windows remain terminated. Do not multiply dimensions by `system.ui_scale` or `system.pixel_size`, change device scale, or add a timer that rewrites host geometry. Official examples have a maintenance-only extra multiplier; it is not a public add-on interface. Use responsive page layout for content adaptation. If the entire window repeatedly grows and shrinks, follow the scaling symptom in reference 50.

The existing display watcher also notifies the runtime component after a native window's screen position settles, including moves between displays with identical scale and refresh rates. It uses that window's observed native binding and does not resize it. Add-ons need no parallel cross-display watcher.

### Multiple windows and multiple instances

Page-created browser popups are ordinary CEF windows with a separate lifecycle, not plugin surface windows. They inherit no framework session, initialization, bridge, preload scripts or resource capabilities. Chromium still handles navigation, storage, same-origin rules and opener messaging. A popup failure or close leaves its surface running; surface closure cleans up its live and pending popups. Google prohibits authorization in application-controlled embedded browsers: the add-on must implement an appropriate external-browser authorization flow and result delivery. Do not hardcode provider detection in the framework or assume opening a Firebase popup URL externally preserves its callback.

```python
plugin.open_window("settings", spec_a)     # Different keys = different windows
plugin.open_window("preview", spec_b)

# Multiple area instances: open one for each editor area of the type
result = plugin.open_window(
    "studio", spec,
    target=web.area_target(scope="same_type", tree_type="ShaderNodeTree", existing="reuse"),
)
for item in result.instances:      # For multiple instances, use the real key from instances
    print(item.ok, item.window_key)
```

- Without `target`: single-window semantics; opening the same key again fails, while `replace_existing=True` replaces your existing window;
- For `same_type`, the framework generates real keys (in the form `logical#area-xxx`); close the group with `plugin.close_windows("logical key")`, and close one instance with `close_window("real key")`;
- Browser profiles are reused within an add-on by default; cookies and localStorage still follow browser domain and origin rules. Local pages in different real windows have different default origins even when they use the same disk directory. Reopening the same window can reuse its storage. Use public state APIs for cross-window business data. To isolate browser profiles per window as well, add `browser_state=web.browser_state(kind="window")` to the spec.
- Distinct valid window keys remain independent even when they contain punctuation, percent signs, or Chinese characters. Their resource roots and window-scoped browser state do not merge through name encoding; closing one window does not clear another window's root.
- On upgrade, special names previously encoded lossily use independent browser-state identities; old storage is not automatically migrated or deleted, while existing native-valid plain identities remain unchanged.

### Page navigation and closing

```python
browser = plugin.browser("main")
browser.state()                 # Current state (url, title, loading, and so on)
browser.navigate("https://...") # Also back()/forward()/reload()/stop()
```

To open a website directly, use `web.remote_page("https://…")` as the window's page source with a non-loopback HTTPS address. To change an open window's page, use `browser.navigate(url)`. Navigation supports HTTP(S) and can complete a bare host with the appropriate scheme. External pages run their own scripts and interactions. Only a trusted local document can call the Blender bridge, including after navigation.

The page can close itself (trusted local page):

```js
await webui.window.close();     // Can close only the window it is in; cannot name a target
```

### Toggle a window from an add-on entry point

A newly added Sidebar (N-panel) window button uses toggle semantics by default, independently of whether the page has a close button. Do not change the established behavior of an entry that the user specified as open-only, that opens automatically at startup, or that already has a defined behavior. For a single window, reuse the same add-on handle and fixed window key. On every click, use the framework's close result to decide what happens next; do not store a separate “is open” boolean or change the key on each click:

```python
closed = plugin.close_window("main")
if not closed.ok:
    ...                         # Report the close failure and do not continue opening
elif closed.closed:
    return {"FINISHED"}        # It was open and this click closed it
else:
    result = plugin.open_window("main", spec)  # It was not open and this click opens it
```

Report a close failure and stop. A successful close result with `closed=True` means this click just closed the window. Finish the operation. With `closed=False`, the window was already absent, so open it. Use `replace_existing=True` only when the requested behavior is to reopen the window immediately. For a multi-area window, use `close_windows()` with the logical key. A Sidebar toggle does not automatically exempt the page from having a close entry; when the reference image has no close control, use 13 to determine whether omitting it is allowed.

When reliable interaction is available, first confirm the initial state. If the window is already open in the preview, close it with the same Sidebar button. Then, starting closed, verify that the button opens, closes, and opens the window again in sequence; confirm that the second click really makes the window disappear and does not immediately reopen it. Do not substitute a page close or a direct close call for this step. If the page has a close button, close it from the page and open it once with the Sidebar button, confirming that the two close paths do not desynchronize state. Verify other toggle entries the same way. Without reliable interaction capability, explicitly leave this acceptance step to the user; source code or a screenshot cannot prove that a toggle works.

## Combined window example

A transparent tool window with a draggable title bar (only the declaration and open call are shown below; the Sidebar button must still use the toggle flow above):

```python
spec = web.window(
    web.local_app("web/index.html"),
    title="Toolbox",
    size=web.window_size((420, 560)),
    placement=web.window_placement("right", margin=16),
    transparent=True,
)
result = plugin.open_window("toolbox", spec)
if not result.ok:
    ...
```

```html
<main class="card" data-nexus-window data-nexus-hit="rounded">
  <header data-nexus-drag><span>Toolbox</span><button id="x" type="button">×</button></header>
  <section>…Content…</section>
</main>
<script src="host.js"></script>
<script src="app.js"></script>
```

```js
// host.js — loaded directly by HTML and independent of the application framework
const closeButton = document.getElementById("x");
closeButton.addEventListener("click", async () => {
  try {
    await window.acquireNexusWebUI().window.close();
  } catch (error) {
    closeButton.title = "Close failed: " + (error?.message || String(error));
  }
});
```

`app.js` handles the application UI. The local-page CSP blocks executable inline JavaScript and inline HTML event handlers. Keep executable code in external files.

## Dragging content across a page boundary

Use the public image-drag API for content copied between a Web window and a Blender editor. Keep model conversion and destination rules in the add-on; the framework supplies a cursor-following image, hit positions and lifecycle cleanup.

```python
from .nexus_web import WebDragPreview

# plugin is already bound and "viewer" is open. preview_path is a prepared local image.
drag = plugin.begin_drag("viewer", preview=WebDragPreview(preview_path), mode="click")
state = plugin.drag_state(drag.drag_id)
# Poll with the add-on's existing timer; process a terminal result exactly once.
# plugin.cancel_drag(drag.drag_id) cancels explicitly.
```

Use `mode="release"` from a page action while the initiating left button is still held; an already-released gesture is rejected. `mode="click"` finishes on the next left press, suitable for Blender menus. Esc, right-click, window deactivation/close, host reload, file load and client disposal cancel. The preview file is read during start and can then be removed. Size and offset use CSS pixels; opacity multiplies image alpha.

The host keeps only the latest preview position until drawing and resamples recovery movement at the owning display's cadence. Final release or placement uses its fresh position; an unknown or out-of-editor point yields no target. Do not add a second preview timer or replay a previous valid destination.

`state.target` can be absent. Native `x/y` use WINDOW-region physical pixels with a bottom-left origin; area/window pointers are transient. `over_web` prevents treating covered content as scene space. A same-client Web hit also exposes its real `window_key` and top-left CSS `web_x/web_y`; foreign Web windows expose no key. A `dropped` result does not authorize a destination: validate it before copying. Only the active or latest completed result is retained per client. One drag can run in the process at a time. Do not start a second mouse modal handler.

## Common mistakes

1. **Adding drag markers to an opaque window** — enable transparency in the window declaration or the local HTML as described above. An explicit Python `False` overrides the HTML hint.
2. **Marking only the title bar as `window`** — the rest of the window cannot receive clicks; mark the complete shape as `window` and the title bar as `drag`.
3. **Closing one multi-instance window with a logical key** — `close_window` accepts only the real key; close the group with `close_windows(logical key)`.
4. **Assuming `placement` keeps the window attached to an edge** — placement sets the opening position. After a drag, the host uses the manual position and applies the recovery or auto-fit policy described above when editor space changes.
5. **Putting `target` inside `web.window(...)`** — `target` is an argument to `open_window`, not part of the spec.

### Restore a temporarily hidden placement source

A click drag started with `hide_source=True` keeps its browser session alive while its owning native Blender window exists, including temporary area hiding or maximization. Closing that native window releases the hidden page and its session. Use `is_window_hidden(key)` to distinguish hiding from closing. `show_window(key)` restores the same page without navigation or text focus and cancels its active drag. Keep a restore entry reachable in the Blender editors where users can drop content; do not implement restore by closing and opening the page.
