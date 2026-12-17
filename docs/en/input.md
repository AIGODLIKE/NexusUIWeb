# Window Input

This document only defines window size, host placement, transparent hit-testing, page dragging, pointer, keyboard, IME, and resize / scaling boundaries. For public entry points see `entry.md`; for resources and permissions see `resource.md`; for action request / response see `protocol.md`; for helper, native bridge, and runtime packages see `runtime.md`.

## Basic Principles

Windows and input are owned by Nexus UI Web's own host / runtime boundary:

- The Web page is responsible for content, CSS adaptation, HTML window hints, and interaction declarations of trusted local pages.
- The Web host is responsible for Blender Area ownership, the window registry, z-order, focus, hit-testing, dragging, pointer capture, and keyboard / IME forwarding.
- The runtime is responsible for visible sessions, helper surfaces, native slots, frame drawing, browser state, and the helper control protocol.
- The Web backend accesses Blender APIs such as `bpy` and `gpu`; the Web Host owns window and input handling.

Pointer, keyboard, and IME each have their own routing and state machines, but ultimately share the current platform's helper control channel. Input already owned by Web must be consumed or isolated by the host when a control command fails — it must not fall back to a Blender event; channel failure only changes helper/session health, not the established owner of the current input.

Before a Web UI enters a Blender modal interaction (for example, Demo roaming), it must settle Web pointer, keyboard, IME, and cursor state through the active provider's maintenance operation. The calling copy must neither clean up its own Host input state directly nor dynamically import an implementation from the provider's private package path.

Coordinates come in three layers:

- `rect` is the host drawing rectangle inside the host editor's `WINDOW` region, with the origin at the lower left.
- `css_viewport_size` is the CSS viewport seen by CEF / DOM, with the origin at the upper left.
- `pixel_size` is `css_viewport_size * scale_factor`, the backing texture / native surface size.

Host geometry uses one display scale: `rect` dimensions equal `pixel_size` by validation. CEF frames use ceiling after transport precision conversion and can differ by one pixel; frame readiness uses that actual-frame contract. During an edge resize, the complete image stays at its native scale and the opposite edge stays in place. Its displayed size changes when the replacement image arrives. Moving the whole window takes effect immediately.

Pointer input enters in host-local coordinates and is scaled by `rect -> css_viewport_size` when converted to CSS / CEF coordinates, with the y axis flipped.

The framework does not provide a pen-pressure channel; tablets retain the host’s existing mouse behavior.

## Size Declaration

`web.window_size((width, height), minimum=None, maximum=None, resizable=False, auto_fit=False, avoid_side_panels=None)` declares the host-side initial window size. The public `web.window(...)` takes `size=web.window_size(...)` as a required keyword; when a malformed internal declaration lacks `size`, window planning fails with a structured `invalid_size` error — the window does not open and does not fall back to page or default sizes.

Set `avoid_side_panels=True` to avoid the overlapping T toolbar and N sidebar for this window, including fixed-size windows. Use `False` for the full editor `WINDOW` region. Omitting it or passing `None` preserves the existing policy. Window size, padding and Blender panel input ownership follow their existing rules. Explicit overflow placement still honors `overflow="none"`.

User resizing is off by default. With explicit `resizable=True`, the framework provides resize cursors and left-button gestures on all four edges and corners of the entire window rectangle, including transparent margins. Edges take precedence over the title bar; the remaining title bar still moves the window. `minimum` and `maximum` constrain viewport dimensions, defaulting to 1–4096 per axis; equal limits lock an axis. Declarations must remain valid even when resizing is disabled.

```python
size=web.window_size((640, 420), minimum=(360, 260), maximum=(1200, 900), resizable=True)
```

The framework changes available space in the same page without changing browser zoom, text or button sizes, navigating, refreshing, or recreating the page. The page owns responsive layout and overflow; page-defined relative fonts and scaling still apply. Reopening plans from the initial declaration without remembering the gesture. Old embedded copies remain non-resizable even if their old declaration contains `resizable=True`; authors must upgrade their embedded framework and opt in. Reused instances retain their policy; replacements use the new policy.

Declare window size with Python's `web.window_size(...)`. A `nexus-web-window-size` meta declaration in local HTML is unsupported and rejected when opening the window.

The formal `WebPlugin.open_window(...)` does not expose a scale parameter: low-level host planning resolves a single display scale from the backend scale source of truth (`current_web_window_display_scale`), and derives both `rect` and `pixel_size` from it; callers cannot supply a contradictory drawing rectangle and device scale. The source of truth: when the target Blender window can be located, it is "UI scale preference × the display's system scale" (the window pointer with `area_key` is passed in at open time, so the first frame is correct even on mixed-DPI multi-monitor setups); when it cannot be located, fall back to the process-global `system.ui_scale` (which likewise already includes OS scaling and the user preference). `system.pixel_size` does not participate in window geometry — multiplying it by `ui_scale` would count system scaling twice (the historical Retina 4× texture defect).

## Optional dynamic space fitting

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

## Area-Filling Mode and In-Place Layout Updates

`web.window_fill(minimum=None, maximum=None, avoid_side_panels=False)` declares a host-managed Area-filling mode intended for workspace and canvas add-ons that need to occupy an editor region edge-to-edge:

```python
spec = web.window(
    web.local_app("web/index.html"),
    size=web.window_fill(avoid_side_panels=False),
)
plugin.open_window("canvas", spec)
```

An Area-filling window opens directly at the exact target `WINDOW` region dimensions without subtracting the 64-UI-unit top recovery clearance or resize corner margins, and opts out of title-bar recovery shifts and CSS window dragging. `avoid_side_panels=False` (default) fills the entire `WINDOW` region; `avoid_side_panels=True` stays clear of overlapping T toolbars and N sidebars. `web.window_fill(...)` is mutually exclusive with `placement`, `resizable=True`, and `auto_fit=True`; opening fails when no usable target editor region exists.

When Blender toggles area maximize/fullscreen, drags an editor splitter, toggles sidebars, or changes display scale, the host detects the drift inside the draw path without blocking GPU work and schedules a coalesced main-loop in-place resize (reusing the single-in-flight async resize pipeline on Windows) without closing the window, reloading the page, or recopying resources. When an Area collapses during window minimization, the last valid geometry is kept instead of sending degenerate dimensions to the runtime. Restoring a framework-hidden fill window recalculates the current Area fill geometry.

`WebPlugin.set_window_layout(window_key, *, size=None, placement=None)` updates an open window's size, fill mode, or placement in place without closing or reloading the page, while preserving automatic display-scale ownership:

- Passing only `placement` updates the draw position immediately without waiting for a new frame;
- Passing `size=(width, height)` resizes in place within the existing policy bounds (updating preferred viewport size when `auto_fit` is active);
- Passing `size=web.window_size(...)` or `size=web.window_fill(...)` switches between floating and Area-filling modes on the same live document;
- Before resolving geometry, the host reconciles Blender Area lifecycle state (so calls made right after toggling fullscreen target the migrated Area) and settles any active window drag or edge resize.

## Page-Side Size Adaptation

The initial viewport is established before the first frame. For resizable windows, prefer Grid/Flex, size constraints, wrapping, scrolling, and container queries while retaining original text and button sizes. Do not substitute root-font or whole-page `transform: scale()` scaling for responsive layout. Scaling a fixed design is appropriate only when that different behavior is explicitly intended; it changes text and control sizes.

The Chromium version used by the current runtime component supports dividing two lengths in CSS. When scaling a fixed design, `calc(100vw / 1200px)` can produce the unitless ratio that `scale()` takes. [Chromium CSS typed arithmetic](https://developer.chrome.com/blog/chrome-140-beta#css_typed_arithmetic)

If JavaScript computes the scale, the first frame may render at the initial scale. Use `visibility: hidden` to hide content until the computed scale is ready.

## Resize and Scaling

`validate_web_window_geometry(...)` requires:

- `rect.width / height` positive.
- `css_viewport_size.width / height` positive.
- `pixel_size.width / height` positive.
- `scale_factor` positive and finite.
- `pixel_size == round(css_viewport_size * scale_factor)`.
- `rect.width / height == pixel_size.width / height` (drawing rectangle and backing texture one-to-one; both the open and resize paths share this validation).

`update_visible_session_geometry(...)` applies to active visible sessions and waiting sessions that retain a valid open or rebuild intent. While waiting for a physical slot or teardown of the old surface, it stores the latest target geometry without sending resize to an absent or draining surface; once the wait ends, the surface is assembled once using that geometry. Closed or failed sessions are not reopened by geometry updates. For active visible sessions, if only `rect` changes, the session does not need to wait for a new frame; if the CSS viewport, pixel size, or scale factor changes, the runtime sends the helper `resize_surface` and the session returns to waiting for a new frame. When the **CSS viewport changes**, invalidate only layout snapshots (document metrics / hit snapshot / drag snapshot) and reject late snapshots of old dimensions. Preserve same-page text focus and popup lifecycle, so an unchanged input field remains usable. Display-scale-only changes retain CSS layout snapshots. During a resize frame transition, suppress new page presses against stale layout while settling existing captures; rectangular windows without page snapshots remain clickable after the new frame is ready. The SDK side also listens for device-scale changes and re-sends interaction snapshots, ensuring the `deviceScaleFactor` reading refreshes after a rebuild.

On Mac, screen geometry notifications after a resize follow the matching frame. Windows edge resizing uses the same ordering. Only the latest compatible position is retained while waiting, so a screen information update cannot interrupt the pending frame. On Windows, the existing control channel confirms interactive sizes asynchronously. Each window retains one sent request and the latest target, and the final target is still submitted after mouse release. The host applies geometry when the corresponding acknowledgement arrives and waits for a frame of the expected size before sending the next request. Programmatic sizing keeps its existing completion semantics.

Windows without an explicit fixed scale, including the formal `open_window` route, multi-Area opens and official demos, use one host-owned **automatic display-following** controller. First-frame planning and later updates compose the same value: the target Blender window's display scale × the window's extra multiplier, defaulting to 1. The host checks every 0.5 seconds and performs a standard geometry update only after the target has stayed stable for 0.4 seconds. The demo's Plugin Scale control submits only the extra multiplier; it does not derive another size from global `system.ui_scale` or send periodic resize requests. Repeated identical intent neither restarts settling nor rebuilds the surface.

The display-refresh watcher also checks each window's global screen position. After two identical samples, it notifies the runtime component through the existing protocol, including moves between displays with identical scale and refresh rates. Applied records are bound to the session's connection epoch, so a rebuilt surface is notified again even at an unchanged position. Notifications use only a native binding confirmed for that Blender window, without borrowing the current IME target or guessing bindings for background windows. Failed sends remain pending. This notification changes no window dimensions and adds no resize loop.

Extra multipliers are session-local entries in the active provider's host scale state, stored separately from the cross-copy `WebWindowRecord`. The multiplier is bound after a successful open, before returning to the event loop. Closed-session entries are removed on the next scale check; closing the last automatic window or uninstalling the host clears the state. Reopening submits the current preference instead of inheriting a stale session multiplier or pending update. Rescaling first flushes queued pointer movement and then derives geometry from the latest position. The registry updates rect, viewport, pixel size and scale together only after a successful runtime result matches the request.

The maintenance operation `runtime_session_set_position` accepts coordinates only; the provider reads current session dimensions and preserves the multiplier and automatic scale ownership. `runtime_session_set_scale_multiplier` changes only an automatic window's scale intent. Explicit internal `display_scale` plans and the existing `runtime_session_update_geometry` retain their fixed-geometry contract: a successful explicit update disables automatic following, while failure preserves ownership; fixed-scale windows reject automatic multiplier requests, and multi-Area reuse preserves their fixed geometry. Official demos identify their own targets by both plug-in identity and window key; one window rejecting a multiplier does not block updates to others. Ordinary add-on authors continue to use public window interfaces, not maintenance operations.

The helper resize command only carries CSS width, CSS height, and `scale_factor`; the backing pixel size is the host / runtime consistency-validation result, not an independent helper parameter.

## Host Placement

`web.window_placement(...)` declares a nine-grid position inside an Area:

- supports `top_left`, `top`, `top_right`, `left`, `center`, `right`, `bottom_left`, `bottom`, `bottom_right`.
- `top-right` is normalized to `top_right`.
- `margin` is the non-negative whitespace from the corresponding edge, either a number or `(x, y)`.
- `offset` applies a finite numeric fine-tune after the nine-grid result.
- `padding` is the non-negative safe distance reserved when `overflow="shift"`.
- `overflow` only accepts `shift` or `none`.
- `stick` must be a boolean; it is currently saved into the placement result but is not a promise of continuous edge-sticking re-layout.

`web.window_position(x, y)` is the exact-coordinate entry. Coordinates belong to the host editor's `WINDOW` region — not to the page CSS viewport, the Blender main window, or global display coordinates.

Ordinary `WebPlugin.open_window(...)` does not expose `area_key` or `container_rect`. Without `target`, the host tries to resolve an Area and `WINDOW` region size from the current editor context; when auto fitting is disabled and no container rectangle is available, placement is not resolved and the window uses the planning-stage initial `rect`; an auto-fit open instead reports an error. With `target=web.area_target(...)`, target areas are still resolved by the backend into sanitized snapshots, and the public layer only expresses `current` / `same_type`, area type, Space type, and `tree_type` filters — callers never pass Blender window / area objects. Integration-layer code that needs to pass explicit Blender window / area or container rectangles goes through `nexus_web.windowing.open_window(...)`, a low-level integration/diagnostic entry.

For `scope="same_type"` target range, type inference, and sentinel limits, see `entry.md`. The placement-relevant facts: target ordering prefers the current area first, then Blender window order and screen area order, with the current-context window ranked before other windows across windows; areas without a `WINDOW` region never become Web window targets.

Current placement only applies at open time. After the page drags a window, the new position is written to `manual_position`; continuous edge-sticking on area resize, re-placement, or persisted restoration are not promised by the current document.

Resizable windows that use automatic overflow handling keep a display-scaled gap from the editor boundary on each axis that can accommodate it. The available input area excludes overlapping sidebars and toolbars. The host shifts the window as needed when opening or dragging its title bar. After the editor geometry settles, any position recovery waits for the active drag to finish. Edge resizing keeps the opposite edge fixed and caps expansion at the available boundary. In a tight editor, the minimum size and reachable title bar take precedence. `overflow="none"` preserves explicit overflow.

Fixed windows with both edge resizing and auto-fit disabled have a separate title-bar recovery rule. For windows with no placement declaration or with `overflow="shift"`, the host applies the smallest Area-local vertical translation when initial placement finds an oversized window, while the page drags a window, and after the bound `WINDOW` region or display scale changes and settles. A non-resizable window keeps its normal initial placement. Recovery uses the interactive `WINDOW` region below Blender's two header rows. During recovery, the window top has a hard 64-UI-unit downward clearance plus the safety padding, while the bottom boundary keeps a full 64 UI units of the top drag region inside the interactive region. Width, height, CSS viewport, pixel size, and scale factor do not change; an oversized window may overflow below the Area, and growing the Area does not re-center it. `overflow="none"` explicitly preserves the original out-of-bounds behavior.

Blender's "toggle area maximize" temporarily swaps the Area shell but moves the original Area's editor content into the temporary Area as a whole. The host migrates the target Web window along with this editor-content identity: the target window keeps using the original session and original frame — it is not closed and the page is not reopened; other Areas in the same Blender window that did not enter maximize pause their display but keep their sessions. When the normal layout is restored, the target window migrates back to the original Area and the other windows resume display.

This lifecycle follows Blender's current layout and does not listen to or occupy the maximize shortcut. The migration boundary settles unfinished pointer, keyboard, and IME input to avoid stuck keys or half-finished drags. Maximizing does not automatically re-center the window or re-run placement, but an unreachable top recovery strip is repositioned according to the window’s recovery policy once the new Area settles. Truly deleting an Area, or switching to a workspace that no longer contains the original Area, is still handled as Area disappearance and closes the corresponding window.

## Transparent Hit-Testing

Trusted local HTML can declare:

```html
<meta name="nexus-web-window-transparent" content="true">
```

Transparency priority:

1. `web.window(..., transparent=True / False)`
2. local HTML `nexus-web-window-transparent`
3. default opaque

When effective transparency is `True`, session interaction enables `transparent=True`, `hit_test=VISIBLE`, `drag_region=CSS`. When effective transparency is `False`, the window is hit as a rectangle and CSS drag / no-drag snapshots never become drag-verdict entries.

When a trusted local page's main-frame context is created, the runtime installs the framework interaction resource in order. It installs observers and listeners immediately if the document root exists, otherwise at DOMContentLoaded, then directly collects and submits the first snapshot. Initialization does not wait for animation frames or fonts; later changes still coalesce through animation frames. Page teardown removes its observers, listeners and scheduled work, preserves exports replaced by page code, and prevents late tasks from collecting or sending. The interaction resource collects from the DOM:

- `data-nexus-window`: the effective hit region.
- `data-nexus-hit`: hit shape type; currently supports `rect`, `rounded`, `circle`, `ellipse`, `path`.
- `data-nexus-drag`: host drag region.
- `data-nexus-no-drag`: drag exclusion region.

`data-nexus-hit="path"` also requires `data-nexus-hit-path`, whose point list uses normalized 0..1 coordinates; a path shape that fails parsing is ignored. The collector currently collects at most 32 window hit shapes and 96 drag / no-drag rects. Drag / no-drag rects are intersected with the viewport and all clipping ancestors, excluding elements that are unrendered, invisible, fully transparent, or pointer-rejecting; descendant scrolling, size, DOM, text, font, and animation geometry changes all refresh the snapshot. Identical rects or items fully contained by others are merged, and no-drag only keeps the part intersecting drag; if the 96-item cap cannot fully express a drag region and its click exceptions, that drag region is abandoned — a control must never be turned into a drag handle by mistake.

Without `data-nexus-window`, the collector falls back to the full-page rectangle. When the hit snapshot is missing, sizes mismatch, or the hit mode is `ALPHA`, the host conservatively hits as a rectangle and does no per-pixel alpha hit-testing.

Dev servers, remote pages, and external URLs after a local page navigates away never become trusted interaction sources.

## Page Dragging

CSS dragging only participates in verdicts on effectively transparent windows. The host first checks whether the hit is visible, then drag / no-drag:

- no-drag has priority over drag.
- `button`, `input`, `textarea`, `select`, `a[href]`, and `[contenteditable]` automatically enter no-drag.
- when the sequence's first left button-down lands in a drag region, it enters drag-pending and the sequence is not sent to the helper as a page pointer down.
- dragging starts only after cumulative displacement from the original press point reaches 3 Area-local units; releasing before the threshold only ends the pending state without updating geometry.
- while dragging, only the visible session geometry and registry rect are updated — the helper is not required to regenerate a new backing frame.
- after dragging ends, the dragging state is cleaned up and the new position is saved as `manual_position`.
- right or middle buttons in the same sequence neither start a drag nor end a left-button drag early.

Regions needing right-click menus, middle-button behavior, or the page's own pointer down must not be marked `data-nexus-drag`; drag regions are host drag handles, not ordinary page interaction areas.

The correct pattern is to mark the full clickable outline as window, and the title bar or blank handle as drag:

```html
<main data-nexus-window data-nexus-hit="rounded">
  <header data-nexus-drag>...</header>
  <button>...</button>
</main>
```

Do not mark only the title bar as `data-nexus-window data-nexus-drag`, or the host will treat the title bar as the only page-hit region.

## Text Selection and Cursors

Trusted local pages are treated as native tool windows by default: ordinary display text is not selectable, avoiding web-style blue selections when dragging, double-clicking, or operating controls. Text inputs, editable content, and content marked `data-nexus-selectable` remain selectable; descendants of that marker inherit automatically. Existing page stylesheets are not replaced, and ordinary clicks are not blocked or rewritten.

Cursors in trusted local pages (virtual-localhost documents and `file://` pages recognized by compatibility rules) are driven by the real CEF state and share the same verdict as existing pointer hit-testing and sequence ownership; `dev_server`, `remote_page`, and external pages after a local window navigates away are outside this takeover. Page interaction areas belong to the page, window drag regions belong to the host, and transparent pass-through, blocking panels, and press sequences Blender already started belong to Blender. When the mouse first enters or switches to another Web Surface, a safe arrow is shown first — only new cursor states after this entry are accepted, never reusing text, grab, or zoom cursors left over from the previous hover position.

Standard cursors are mapped to existing Blender cursors first; the default arrow always uses Blender's safe `DEFAULT`, and internal leases must not expose placeholder cursors to users. On Windows, only diagonal-resize, help, and page-custom bitmap cursors that Blender cannot accurately express enter the native per-window lease; that lease is applied continuously at the target top-level window's `WM_SETCURSOR` boundary, without relying on timed repeated overrides. A platform lease only exists while Web holds the cursor and must be unbound before switching back to a Blender cursor; Surface close, page reload, Helper failure, window defocus, window destroy, and extension exit all release the lease and restore the Blender cursor.

## External File Import

This section covers host-level desktop drop, clipboard file-path paste, and the optional clipboard-bitmap host takeover. `web.resource_io(...)` is the current unified resource channel; `web.external_files(...)` remains the explicit entry when only external-file import events are needed. A window never declares both.

External file import is host-level input and does not simulate browser DOM drag/drop. The page receives no native drag hover highlight; after the user releases or pastes, the host publishes the files as Web resources and sends `nexus.external_files.import` to the page.

The drop entry first uses a Blender FileHandler to determine whether the mouse is over an accepting Web window; on a hit it picks the topmost target by window z-order and converts the release position into the page CSS `clientPoint`. The paste entry follows the currently focused Web window; when the system clipboard holds a file list, the host swallows that Cmd/Ctrl+V and does not forward the same keypress to CEF, so the page does not also insert file-name text via native paste logic. When the clipboard holds a screenshot-like raw bitmap, the host only takes over and publishes it as a Resource IO import when the window explicitly declares `paste_image`; otherwise that Ctrl+V continues to the page, and ordinary canvas / tldraw pages can handle it themselves via the browser's native paste event.

The import event's `clientPoint` has a value for drops and is `null` for pastes; the paste landing point is decided by the page itself. Multiple files are handled with a whole-batch budget: exceeding the count or total byte cap rejects the whole batch without guessing truncation. A single oversized, unreadable, or out-of-`accept` file rejects only that file.

The host identifies import types by extension. Files identified as PNG, JPEG, WebP, GIF, or HDR undergo image validation. SVG has `null` for `width` and `height`. JSON matches an `application/json` declaration, and the page kit continues to read it as text. Files with a missing or unrecognized extension import as raw `application/octet-stream` bytes, including files that contain images. A window can use `accept` to limit the allowed types.

## Resource IO Picking and Saving

The four proactive operations of `web.resource_io(...)` — `pick_files`, `import_directory`, `pick_save_target`, `pick_save_directory` — are not drop or paste gestures: an ordinary button click in the page (which does not go through the no-drag / drag verdict described in the "Page Dragging" section) triggers one wire request, and the host uniformly pops up a Blender native file browser window — not a CEF / system-native dialog, and it does not block the hosting Web window's own drawing and input. Desktop drop, clipboard file-path paste, and the optional `paste_image` bitmap takeover are import events triggered by user input gestures and never pop a picker dialog.

These four plus `commit_save` (the save landing) are collectively Resource IO operations: the wire request synchronously returns only an `operationId`, and the real pick or save result is delivered to the page asynchronously via the `nexus.resource.completed` event. Only one `pick_files` / `import_directory` / `pick_save_target` / `pick_save_directory` may be in progress at a time in the entire Blender process; `commit_save` is not limited and may run concurrently with an in-progress picker dialog. For operation and ticket release rules and the process-level mutex release boundary, see `resource.md`; for wire protocol shapes see `protocol.md`.

The `clientPoint` in an import event (whether from `pick_files`, `import_directory`, or an external-file drop / paste) decides who receives it on the page side between zero-code rendering and custom adapters:

- for a drop landing point, `clientPoint` is the CSS coordinate converted from the release position (see the "External File Import" section).
- `pick_files` / `import_directory` go through a host dialog rather than a drop, so `clientPoint` is always `null`.
- clipboard pastes likewise have no landing point, so `clientPoint` is also `null`.

The page-side `nexus-resource-io.js` uniformly falls back to the current CSS viewport center for missing, illegal, or out-of-bounds `clientPoint`, ensuring zero-code scanning and custom adapters always have a usable hit coordinate; the fallback point is provided to adapters together with the original `clientPoint`, the viewport center, and the fallback reason. Hit-testing itself (locating the landing element by the hit coordinate) is performed uniformly by the framework; adapters only convert the hit CSS coordinate into their own component's internal coordinate system (such as a scaled canvas's local coordinates) — the framework does not do this conversion for adapters.

## Pointer Input

The Blender event bridge normalizes events into Area-local facts:

- `MOUSEMOVE`, `INBETWEEN_MOUSEMOVE` -> `move`
- `LEFTMOUSE`, `RIGHTMOUSE`, `MIDDLEMOUSE` -> `down` / `up`
- `WHEELUPMOUSE`, `WHEELDOWNMOUSE`, `TRACKPADPAN` -> `wheel`

Captured Web movement and window-title-bar movement after the drag threshold share one latest-window-coordinate slot. Raw movement enters that slot before area projection or window updates. The owning Area's draw callback processes the latest position at the display cadence; recovery samples use the same slot. Drag-threshold detection still handles each move. Buttons, wheel and text retain their ordering, and a real release or confirmed missing release applies the final position before settling the button transaction. Cancellation and deactivation retain existing capture and pending-position cleanup; stale movement cannot replay in a new sequence. Display refresh determines scheduling cadence, not a guarantee of actual drawing throughput.

Ordinary hover and Blender-owned sequences pass intermediate movement straight through. Only Blender's retained latest `MOUSEMOVE` performs framework hit-testing and cursor handling; cursor decisions and pointer dispatch share one hit result per event. Panel-exit cleanup remains intact. Mac coordinate sampling reuses observed native-window bindings while still checking window visibility and reading the current scale on every sample, without repeatedly refreshing IME views during movement.

The event bridge's class registration, process-level wiring, and target window instance are three independent states. Each Blender OS window hosting a visible Web session has exactly one currently effective instance, identified by `window_pointer + generation`; ordinary ensure is idempotent, and a whole-layer reassert only retires the old generation of the same window without harming other Blender windows. A successful window opening already includes the target instance, the draw entry, and Web layer activation, so a new window receives wheel events at its current position without needing a click first.

Hit-testing searches top-down by registry z-order and only hits windows with the same `area_key`. Transparent pass-through regions continue yielding to lower Web windows or the Blender event chain.

The first physical button press fixes the sequence's single owner until all actual buttons are released:

- when it hits an ordinary Web interaction area and the `down` is sent successfully, the owner is Web; subsequent `move/down/up/wheel` are fixed to the original session without re-hitting.
- when it hits a drag region, the owner is the host window drag; only the first left button may enter drag-pending.
- with no Web hit, transparent pass-through, or a blocking panel, the owner is Blender; even if the pointer later moves over Web, events keep passing through.
- when the first Web `down` fails to send or the old target dies mid-sequence, the host consumes it; subsequent events do not leak to Blender until every real button is released.

The host keeps an independent transaction per actually pressed button, including press position, normalized click count, and whether the Web `down` was truly delivered. `physical_buttons` is derived from all transactions; the `buttons` sent to Web only include successfully delivered buttons. A real `up` settles against the original transaction without re-hitting and inherits the corresponding `down`'s click count; an orphan `up` never fakes a Web release. When only one of several buttons is released, the others and the sequence owner stay unchanged.

Blender button events remain the primary ledger; the macOS login session's current mouse-button state and Windows's foreground `GetAsyncKeyState` are only used to correct lost releases. On Windows, pointer coordinates, keys, and the input method share the same binding from the Blender window pointer to the HWND; every pointer or button sample verifies the handle is valid, belongs to the current process, and is still the corresponding foreground window — otherwise it returns unknown. Queries require an outstanding local transaction and a valid Blender window context. `None` keeps the current state; a Web or window-drag sequence requires fresh results from two different sampling moments consecutively confirming a missing key before performing a remedial release — a single zero reading, a cached value, or an unknown value can never end a sequence. Buttons confirmed missing by the system (left/right/middle) are removed in reverse order. A Web-delivered down gets one compensating `up` at the last delivered coordinates; an active window drag commits the last tracked geometry; system facts never create a down, preempt a still-pressed sequence, or synthesize a click. MOVE/WHEEL/DOWN calibrate old transactions before normal routing, and a real UP protects the current button and still settles with real coordinates; the owning window's timer of a Web/drag sequence can finish the same calibration after the user releases without moving at all. If a Blender tool consumes a release, a new press whose preceding event records that same button's release can settle the old Blender-owned transaction before routing the new press. Window defocus or input-layer unload clears both the native window binding and pending samples.

When an active Web or drag sequence crosses Areas, events also keep Blender window-space coordinates and are then converted into the original owner Area's local coordinates, avoiding misuse of the Area where the mouse currently is. When the owner Area disappears or no safe conversion exists, coordinates are never guessed: a surviving Web target gets compensating `up`s at the last delivered coordinates, then a `leave` at the out-of-viewport `(-1, -1)` coordinate, and the remaining real releases are consumed; a terminated target only has its local state cleaned up.

Defocus, host-initiated navigation/back/forward/reload, explicit close, and same-key replacement settle still-communicable pointer, keyboard, and IME input before the old page or session disappears. Forced pointer settlement sends matching `up`s in reverse press order, then a `leave`; while actual buttons are still held, the sequence enters consumption isolation and a new target must not take over a half-finished sequence. A Blender window losing OS focus, file switching, extension exit, and final shutdown reset untrusted global input state at their respective lifecycle boundaries.

The formal host currently generates `move`, `down`, `up`, `wheel`, and `leave` from Blender events. The helper protocol keeps a `click` command, but this route never synthesizes a standalone `click`; double-clicks are expressed through the paired `down` / `up` click count. When Blender retains an explicit double-click value it is used directly; when modal routing turns it into an ordinary press, the host rebuilds the count between consecutive complete clicks of the same button, same session, and same window using Blender's double-click time and the UI-scaled drag threshold. Discrete wheel events use `120` units; trackpad pan uses window-coordinate deltas. Pointer modifier keys include Shift, Ctrl, Alt, and Meta.

## Keyboard Input

The keyboard only goes to the currently focused Web window. A Web window usually gains focus when a pointer down hits it and is raised in z-order; clicking blank or pass-through areas clears Web focus.

**Focus is exclusive**: while a Web window is focused, every key that maps to a key name (letters, digits, punctuation, F keys, Esc, modifiers, combinations) is forwarded to the page — there is no whitelist exception of "some keys reserved for Blender". To operate Blender, click outside the window — that is the only rule. The only interception before routing is the file-paste takeover (see below). Events that cannot map to a key name (such as `NONE` or vertical-sync-like events) are not forwarded to the page and are handed back to Blender directly.

**Two channels**: the key channel (`key_down` / `key_up`) carries "the key's semantics" without characters; the plain text channel (`text64`) carries "the character's semantics". One letter, digit, or punctuation press normally produces one `key_down` followed by one `text64`: the helper turns the former into a raw key-down event and the immediately following plain text into a character event. This way the page can both handle standard DOM `keydown` shortcuts and prevent the same keypress from producing text via `preventDefault()`; when a shortcut opens and focuses an input box, the original keypress's character does not fall into the new input box. Enter and Space characters are reissued by the helper itself while handling `key_down`; the host does not append text commands for those two keys. Real input-method commits always use the independent `ime_commit64` and never reroute to ordinary character events.

The key-name mapping covers: letters, digits, the numpad (including an independent `numpad_enter`, not merged with the main `enter`), punctuation (US/ANSI layout), F1-F12, independent modifiers (Shift/Ctrl/Alt distinguish left and right, plus Meta), and the existing navigation and editing keys (Backspace, Tab, Enter, Space, Esc, Delete, Insert, arrow keys, Home, End, PageUp, PageDown). This table is the single source of truth shared by the host, the macOS helper, and the Windows helper; adding a key name requires syncing all three.

On Windows, page keyboard events identify physical keys with `code` and distinguish left, right and keypad positions with `location`. Editing shortcuts use the corresponding physical positions for both press and release. Character input follows the keyboard layout and text channel.

Editing shortcuts Ctrl+A/C/V/X/Y/Z and Ctrl+Shift+Z map the Ctrl modifier to Meta before forwarding. The current implementation applies this on all platforms; combinations containing Alt, an existing system-key modifier, or Shift with a key other than Z are excluded. Meta is the modifier sent to CEF, not a request for users to press a different shortcut.

Like ordinary keys, these shortcuts deliver real key-down and key-up events to the page. A page can take over the operation with `preventDefault()` in `keydown`; observing without cancellation preserves default editing. The editing command accompanies the same key-down, so the browser performs default editing only when the page has not cancelled it. This preserves ordering when a shortcut is immediately followed by typing. Key-up and character events do not execute editing commands.

**Key ledger**: the host maintains a "currently pressed key-name set" per session — a successful `key_down` enters the ledger, and a successful `key_up` leaves it. If a press event fires repeatedly (there is no `is_repeat` semantics; every press forwards an independent `key_down`), the ledger uses deduplicated set semantics and does not need a matching number of releases to balance. A key-up event is only forwarded as `key_up` when the ledger has the corresponding key name, preventing orphan releases from polluting the page's key state. Normal releases carry the current event's modifiers rather than the matching press's state; forced releases during focus loss or closure carry no modifiers.

The following paths forcibly clear the ledger and reissue a `key_up` for every key in it, so held keys never stick:

- Web window defocus, clicking outside the window, window/session close.
- Host-initiated navigation, back, forward, and page reloads (including the public ordinary reload and local-page auto-reload; reloads caused by the page's own JS navigation or `location.reload()` are not covered — the host currently cannot perceive them).
- The Blender window itself losing OS focus (`WINDOW_DEACTIVATE`): a process-level event that clears every session's ledger, not just the currently focused one.

During input-method composition, the key channel and text channel both stay silent for "raw text" keys (letters, digits, punctuation, Space, and any key that already produced a text payload), avoiding leaking candidate-stage keypresses to the page; but editing and navigation keys (Backspace, arrow keys, editing shortcuts, and so on) are unaffected by composition state and keep forwarding — during pinyin candidate selection the user should still be able to delete characters and copy. Key-up events are never gated by composition state: whenever the ledger holds a corresponding record they must pass, otherwise they would conflict with the forced-ledger-clearing mechanism above and cause stuck keys.

The file-paste takeover stays ahead of keyboard routing: when the clipboard holds file paths, Ctrl/Cmd+V is consumed by the host and turned into an import event rather than forwarded to the page; when the clipboard holds a bitmap and the window explicitly declares `paste_image`, the same takeover applies; otherwise the paste is left for the page to handle.

The helper keyboard protocol:

- `text64`: plain UTF-8 text, base64-transported; the helper sends it as a browser character event.
- `key_down` / `key_up`: named keys carrying modifier bits, sent independently and never batched.

In cross-plugin scenarios (another Blender extension on the same machine that also persistently listens to keyboard events), whether "focus is exclusive" holds depends on whether that extension knows to yield while a Web window holds focus; this cannot be unilaterally guaranteed within this repository — the other side needs to read the cross-plugin cooperation marker in its own keyboard-ownership judgment.

## Image Drags

`WebPlugin.begin_drag(window_key, preview=WebDragPreview(...), mode="release")` starts a generic image drag across editor regions in the same native Blender window. The host draws the image after Web windows, without clipping it to page bounds. This is not an operating-system file drag and does not transfer models or create scene objects.

Image movement retains only the latest window coordinates and resolves its target when the owning native window draws. Movement within one area does not force a redraw per event; crossing areas clears the old preview and requests the new area's draw. A real release or placement click uses its current coordinates. Confirmed missing releases resample the cursor and return an absent target when no valid destination can be established. Recovery sampling follows the target display's cadence without replaying old positions.

- `WebDragPreview.path` is a local image copied into a framework-owned image at start; the source file is no longer needed after success. `size=(180, 180)` bounds the proportional image size and `offset=(18, -18)` positions its top-left corner relative to the cursor, in CSS pixels. `opacity=0.65` multiplies the image alpha.
- `window_key` must identify a live window owned by this client, providing ownership and lifecycle scope. Only one image drag may be active in the process; another start fails while it is active.
- `mode="release"` continues an ongoing left-button gesture from that Web window and ends on release. A delayed start is rejected if the button has already been released. `mode="click"` supports Blender menu entry points: the next left press completes it; releasing the menu-selection click does not place anything.
- Poll `drag_state(drag_id)` for `dragging`, `dropped`, or `cancelled`; use `cancel_drag(drag_id)` to cancel. Each client retains its active or latest completed result until the next start. Other clients cannot read or cancel it.
- `target` describes the instantaneous hit. `x/y` are physical pixels in the editor WINDOW region, with a bottom-left origin. `window_pointer/area_pointer` identify the area for this operation only and must not be persisted. `area_type` identifies the editor type.
- `region_pointer` identifies the WINDOW subregion containing these coordinates. Use it for orientation and placement in quad view. Like window and area pointers, it is transient; legacy callers retain their original result shape, and unavailable region identity is `None`.
- Web content sets `over_web=True`. Only this client's windows expose `window_key` and top-left-origin `web_x/web_y` in CSS pixels. Other Web content still blocks the underlying scene. Outside editor regions or behind Blender panels, `target` is absent; never reuse a previous hit.
- `dropped` reports only the gesture ending. The plugin must validate the target, perform its operation once, and stop polling; repeated reads of a terminal result are not new drops.
- Esc, right-click, native-window deactivation, owning-window closure or host reload, file switching, and client disposal cancel the drag and release the preview. Drawing errors also cancel through the unified error channel. Held buttons remain quarantined until release, preventing click-through into the scene.

Pages call plugin handlers through existing actions; a handler can take an uploaded image and start a drag. Thumbnail generation, data preparation, accepted destinations, and failure messages belong to the plugin. Do not add a competing mouse modal operator.

## Click Placement and Temporary Hiding

Click placement accepts `hide_source=True` and `validate_target=callback`. Both require `mode="click"`; defaults retain existing drag behavior. Starting settles Web input before hiding the source. The same page session and background message processing remain alive, while the hidden window is excluded from drawing and pointer hits.

The synchronous callback receives an instantaneous `WebDragTarget | None` and returns `WebDragFeedback(allowed, label, marker, bounds)`. Do not download, import, or retain native pointers in this callback. A rejected click keeps carrying the preview, and confirmation always validates the current position. `marker` uses region pixels; `bounds` is `(left, bottom, right, top)`. Callback failures cancel the drag and enter the unified error channel.

A successful drop leaves the source hidden. Cancellation restores the same surviving page; closing the source or disposing its client never resurrects it. `is_window_hidden(window_key)` queries temporary hiding; `show_window(window_key)` cancels an active drag owned by that window and restores the page, returning whether restoration succeeded. If the original area is temporarily unavailable, restoration uses the current supported area in the same native window and fits its bounds. It does not take text focus. Ending keys remain isolated until release. Hidden-source click mode passes header mouse events through, allowing plugins to provide a restore entry in destination editor headers.

## IME

The current Web host provides a minimal formal boundary of IME commands and candidate-window geometry:

- `set_web_host_ime_composition(...)`
- `commit_web_host_ime_text(...)`
- `refresh_web_host_ime_candidate_rect(...)`

`SET_COMPOSITION` is only sent to the currently focused Web window; commit / finish / cancel prefer an existing IME session and fall back to the currently focused window when absent. IME text goes to the helper via `ime_set64`, `ime_commit64`, `ime_finish`, and `ime_cancel`.

The candidate window position comes from the CEF viewport rect published by the helper. The host converts it to Area-local coordinates by `session.rect / css_viewport_size` and flips the y axis; an old rect with an older sequence does not overwrite a newer probe result.

The platform IME capture layers live at `runtime/input/ime/platform/`. The host only binds the currently focused window via `host/input/ime/platform_binding.py` and flows platform-side composition / commit back into the Web host IME command path above. The macOS backend captures the system input method through NSTextInputClient injection; the Windows backend synchronizes candidate-window geometry with the current target HWND through TSF / IMM32.

## Native Dropdown Menus

An ordinary single-select `<select>` in a trusted local window on macOS is automatically bridged into a system menu by the framework. Page authors write no private attribute, no private JS call, and no platform check; the helper-injected interaction collector intercepts eligible `<select>` elements inside the trusted local main frame, sends the current options, the selected item, and the control rect to the browser side through an internal process message, and the macOS helper then pops the system menu above the window and writes back the selection result.

The system menu skips options and option groups with the `hidden` attribute. A hidden placeholder can supply the initial value. Choosing a visible option sets its value from the original list. If every option is hidden, the page handles clicks and key presses.

Space, Enter, Arrow Down and Alt+Arrow Down open the system menu. Other modified combinations, such as Ctrl+Enter, remain available to the page.

The current automatic bridging only covers `<select>` elements that are enabled, non-`multiple`, `size <= 1`, with `1..256` options. Disabled controls, multi-select lists, expanded lists, empty option sets, external-URL pages, and non-main frames do not enter this channel. This capability is a framework-internal input adaptation, not a public Web SDK API callable by plugin authors.
