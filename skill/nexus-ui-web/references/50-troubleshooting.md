# 50 Troubleshooting

For image drags, an absent target means there is no usable editor hit; a foreign Web window reports `over_web=True` without exposing its key. A release-mode start after asynchronous work fails if the original left press has ended. Prepare business data before the gesture, keep the thumbnail small, and do not retry a released gesture as a fresh drag. A cancelled drag never triggers a copy. Inspect the existing error channel if the preview failed to draw; do not add a competing modal handler or a page-clipped ghost.

High mouse report rates are handled by retaining the latest captured, title-bar or image-preview position; ordinary hover skips Blender's superseded intermediate moves. Mac sampling retains live scale and visibility checks without refreshing the IME view per move. Cross-display notification also covers unchanged scale and refresh rate. Verify actual smoothness on the user's displays; scheduling cadence and source checks alone do not prove achieved FPS.

Downstream communication on both platforms reserves capacity per page and fails a stopped consumer within five seconds. The private host receiver holds at most 128 messages / 512 KiB and waits at most one second for a missing framework handler. Malformed reliable data, overflow or framework receiver failure terminates that page; user callback exceptions remain isolated. Do not inject replacement receivers, increase limits or replay business operations to hide the failure.


On macOS, supported single-select elements use the system menu. Refresh, page closure, element removal, disabled state or option changes cancel the old operation; a late selection must not change the replacement element. Dismissal and cancellation leave its value unchanged. Keep standard select/option state accurate, including disabled option groups; do not inject internal commit callbacks, replay menu requests or bypass page communication limits. Windows keeps its existing select behavior.

A runtime component may truthfully show an older original framework version. That difference alone does not require replacement. Follow the installer’s actual compatibility result; never change identity metadata, proofs or checks to make an incompatible package pass. A page initialization failure or timeout terminates that page and is reported through the framework error channel, even after the page closes; do not add page-side retries to conceal it. A bounded failure stage may distinguish binding, resource evaluation, installer invocation, or cleanup failure. The host receiver is part of the framework resource set; never inject a second copy or retain its internal handlers across page release.

Page sends and request waiters are bounded on both platforms. Treat `rate_limited` as a pre-admission rejection: reduce burst/concurrent calls and keep interaction snapshots coalesced through the managed SDK. The SDK reserves space for the latest unsent complete layout snapshot and for finish traffic within the existing local capacity, including before DOM initialization or the first handshake. Excess business calls are rejected before admission rather than terminating initialization. Do not call the native binding or add an IPC/retry loop. A request timeout removes an unsent request, but a submitted write may still execute; do not automatically replay it. A transport failure after local acceptance terminates that page, so end/cancel recovery must follow the existing error and lifecycle paths. Closing or refreshing does not create fresh credit for unknown old in-flight data. At most twelve pages on either platform are admitted in one runtime process.

Initialize multiple state subscriptions or stores in sequence. For a store, wait for its first non-loading, error-free snapshot before creating the next. `store.subscribe()` and `store.select()` return listener cleanup handles, not initialization promises; passing those handles to `Promise.all()` does not wait for data or propagate subscription errors. Forward both the snapshot and subscription metadata to the renderer; metadata is needed by guarded actions. A successful `ready()` handshake does not prove that later subscriptions succeeded. Mark the page fully connected only while the connection is live and all required initial snapshots have succeeded. Surface store errors and stop starting further subscriptions after a required store fails. Neither reconnection nor a late action result should hide incomplete or failed initialization. A bounded list's `items.length` is not an exact total when `truncated` is true.

Bind an in-progress numeric edit to the object that opened it. Cancel that edit when the active object changes or disappears; never apply its value to the replacement object. An asynchronous drag completion may refill local detail only if it still belongs to the captured target; preserve any replacement object's authoritative snapshot. Keep drag echo suppression, local previews and cancel/error restoration scoped to that captured target, so switching objects preserves the new active object's displayed values. Compare unchanged input with the displayed initial value, so merely confirming a rounded display does not write a rounded value back into the scene.

Read-retry backoff also consumes the SDK's request budget. If a subscription handle's `release()` is rejected with `rate_limited` before admission, retain that handle and retry after load subsides. Once admitted, do not replay the release; failed cleanup uses the page lifecycle error path. An old connection's cleanup failure must not terminate its replacement connection.

## When to use

Use this reference to match an add-on problem to the right remedy. Start with the symptom that looks closest, then follow the "cause → check → fix" path. If none match, run through the checklist in reference 41.

## Steps (indexed by symptom)

On Windows Vulkan, resizing may briefly keep the previous image while a GPU copy finishes. The framework retries through its normal draw loop and retains the existing first-frame timeout; a pending copy alone is not a bridge-symbol failure. Add-ons should not reopen the page or add their own resize/retry loop for this wait.

### Symptom 1: Clicking the button does not open the window

| Possible cause | Check | Fix |
|---|---|---|
| Forgot to register it | The error guidance mentions `register_provider` | Add `register_provider()` as the first line of `register()` |
| Runtime component is missing | The missing-package notice in the panel; the `runtime` field from `check_env.py` | Choose the installation route in reference 00 that matches the material on hand |
| Windows runtime sandbox permission preparation fails | Installation could not grant the restricted CEF processes read/execute access to the component payload | Keep the existing component and retry the official installer after resolving the reported filesystem restriction; do not disable the sandbox, edit the active pointer, or grant access to unrelated directories |
| Windows reports that the runtime installation location is too long | New installation and recovery of older tasks reject the final executable location before further switching or cleanup; this differs from a missing file or corrupt ZIP | Use a shorter runtime home through the existing configuration in reference 00, then retry the existing installer. Do not rename package identities, edit pointers, move live installations or relax validation. Long ZIP and package-data paths are handled by the installer; changing Windows system policy is unnecessary |
| macOS cannot verify `NexusWebUIRuntime` | The downloaded component has not been notarized; this warning differs from a corrupt-package error | Follow the user-operated approval steps in reference 00, keep Blender open, then click Retry on the original download card. Closing the card or quitting while awaiting approval attempts to cancel and restore the previous state; blocked recovery retains its information and reports an error. Preserve quarantine attributes and system protection |
| Framework resource preparation fails or times out | Opening diagnostics report invalid preload content, an incompatible runtime component, or a preparation/creation timeout | Keep the framework's generated metadata and runtime resources together; use a compatible runtime component and fully restart Blender after a framework update. Do not load internal scripts from the page, add retries, or block Blender while waiting for creation |
| Page path is wrong | Resolve the entry against the explicit `local_app` root, or the `bind` root when omitted | Check the resolved root and entry file |
| Window-name conflict, or a second click only reopens it | Check the entry point's semantics and actual call; look for a missing close branch or an accidental `replace_existing=True` | Fix the default Sidebar (N-panel) toggle as described in reference 30; do not use replacement reopen or change the key on every click to hide the problem. Keep an established open-only entry point's semantics, and use `replace_existing=True` only when replacement is explicitly required |
| Error asks you to restart Blender (`restart_required`) | An add-on enabled mid-session carries a framework version or compatibility generation higher than the current provider, while the existing service is still in use; every newer calling copy must wait, and completely equivalent copies must not require a restart merely because their names sort differently | Cleanly restart Blender (the election takes effect once at startup); do not repeatedly enable the add-on in the session hoping it will work; upgrading an older framework copy is a separate task and requires an explicit user request |
| The first window occasionally fails, then succeeds on a retry | The add-on was enabled and a window was opened immediately in the same session, during the provider convergence window | Follow [“Real Preview and Acceptance”](../SKILL.md#real-preview-and-acceptance); do not repeatedly enable it in the current session |

An identity conflict takes priority over a "registering" or ordinary restart notice. When `provider identity conflict` appears, read the diagnostics for the current provider, highest candidate, source, version, compatibility generation, and short fingerprint. Have the maintainer fix same-generation/different-content, unknown-format, missing-identity, or endpoint interface inconsistencies first, then fully quit and restart Blender. A simple restart cannot repair a disk conflict; closing and reopening the demo is not a full restart. Existing windows and disposal operations should remain usable during the conflict, but new bindings are rejected. After the conflict is removed, an old startup callback may already have been cleared, so automatic recovery is not guaranteed; do not add retries or replay callbacks. When only an older copy exists, it does not automatically gain the new rules, and other add-ons must not be modified automatically.

If copying or packaging reports an expired identity, do not edit the digest or compatibility generation and do not bypass the check. Have the framework maintainer generate a new identity from a trusted Git baseline and provide the source again. The host add-on version and framework version may differ; that alone does not indicate a conflict.

For macOS or Windows IME range problems, record the input method and test supplementary characters (emoji or supplementary CJK) inside the actual composition, including selection, replacement and commit. The framework converts native UTF-16 ranges at its boundaries; page code should not compensate for offsets. An emoji already present elsewhere on the page or a direct bridge invocation does not verify the input method’s composition behavior.

For an extra space after Windows candidate confirmation, test confirmation and the next deliberate Space separately, including a held Space and a focus change. The framework retains native press ownership until the corresponding host release, even when composition has already ended; pages must not trim spaces or swallow the next Space. If diagnostics report that native and host Space cycles no longer align, refocus the text field and retain the diagnostic for investigation.

### Symptom 1.5: The window is "open" but completely invisible (not even a frame)

| Possible cause | Check | Fix |
|---|---|---|
| Transparent window + page did not render (empty content makes the whole window invisible) | Check the explicit Python transparency setting or, when omitted, the local HTML hint. Open the page in an ordinary browser to check whether it renders | Fix a broken page according to symptom 2. Turn transparency off if it is unnecessary |
| Page was dragged outside the area or moved from a large display to a small one | An ordinary fixed-size window recovers its top edge vertically. With automatic overflow handling, resizable and auto-fit windows can also recover horizontally. Auto-fit adjusts the viewport within its bounds | After the area stabilizes, use a reachable edge or drag region. If the page is still invisible, check its rendered content |

**Key clue**: with a transparent window, "empty content = completely invisible"—there is not even an opportunity to show an error. Suspect this before suspecting a blank page.

### Symptom 2: The window opens but shows a blank page

| Possible cause | Check | Fix |
|---|---|---|
| SDK script returned 404 | Whether the `nexus-*.js` referenced by the page is in the page directory | Copy it from `websdk/` |
| Inline script blocked by CSP | The local page contains executable JavaScript in a script tag or HTML event handler such as `onclick` | Load executable code from an external script. An inert data block such as `<script type="text/plain">` can stay inline |
| Frontend build artifact path is wrong | JavaScript and CSS paths referenced by `index.html` | Open it in an ordinary browser and fix the paths |
| JavaScript error stopped execution | Add an error fallback display to the page (reference 41) | Fix the reported error |
| Third-party library failed to load from a CDN | Whether the environment is offline or on an intranet | Vendor it locally |
| A dropdown or modal frame appears but its content is blank | The first screenshot may not show it; open the hidden interface in the running app and check whether the component initialized at zero size while hidden, relies on a delayed redraw, or is a prerelease version | Switch to a stable version or replace the component; use its official refresh API only when you know that public API, and do not rely on private internals |

If macOS installation reports that startup confirmation failed, retain its recovery evidence and report whether the original environment was restored; an older restored runtime may still be incompatible with the current framework. A confirmed update with incomplete cleanup keeps the new runtime and reports the remaining objects. Retry through the existing installer recovery; never remove system download markers, re-sign installed applications, or delete the confirmed version to force a green status.

### Symptom 3: Opening the window immediately reports an error (three common errors)

| Error text | Cause | Fix |
|---|---|---|
| `WebUI state fields must be declared` | The registered state did not declare `fields` (`fields` is required) | Add a schema for every returned field: `fields={"name": {"type": "string"}}` (see reference 20) |
| `Visible WebWindow requires a resolved Blender window/Area key` | The window was opened from a startup script or an early timer, before the interface was ready and before a window context existed | Delay opening until the interface is ready; for automated acceptance, follow [“Real Preview and Acceptance”](../SKILL.md#real-preview-and-acceptance) |
| The page cannot connect to the local service | macOS denied or has not yet shown permission for first-time local-network access | Handle the system permission dialog first; if it was previously denied, enable Nexus UI Web under Privacy & Security → Local Network. Browser-internal network permission and macOS permission are separate; a terminal-launched test alone does not prove normal application access |

If the first frame does not arrive within eight seconds, the framework permits one surface rebuild. Waiting for asynchronous teardown does not renew that retry allowance; a second first-frame timeout ends the session with an error. Only a successfully drawn fresh frame matching the exact CEF frame dimensions for the current CSS viewport and scale, together with the ready page context, completes the wait and clears the recovery attempt. Fractional scaling follows Chromium's frame rounding, so a valid frame can be one pixel larger than the Host's drawing rectangle. This is an exact calculation, not a tolerance for old frames. Cached images or newly received frames of the old size may remain visible but do not bypass the deadline or reset the timer or rebuild allowance. A finished session also clears the recovery attempt.

Rebuilding keeps the Host draw loop active for old-generation GPU cleanup even when the registered window produces no frames. It must progress without mouse movement or activity in another window; do not add a plugin redraw timer to work around a stalled rebuild.

Normal window close is not a page communication failure. A `Web page communication failed: ...` error means the runtime terminated that page because installation failed, its synchronous installation or deferred DOM initialization deadline expired (five seconds each), or its renderer exited. Default text-selection rules install before page scripts; public readiness still requires the host handshake. Canceling a reload before navigation commits preserves the existing page and must not cause an initialization timeout. Read the retained reason in the existing session diagnostics even if the window has already closed. Fix the reported resource or context failure before reopening; a first frame alone does not prove that page communication is ready. A successful handshake does not hide later DOM initialization failure: required observers and the first interaction snapshot must also succeed. Initial snapshot collection does not wait for animation frames or fonts.

A locally rejected request reports `transport_failed` and clears its own waiter immediately. A later transport failure can terminate the entire page, including subscriptions, file operations and active transforms. Use the retained session reason and reopen only after fixing the cause; do not retry writes or send cleanup requests through the failed page. A successful submit or handshake does not prove later delivery. Renderer exit or whole-channel failure may provide only a disconnect result. User callback exceptions retain their normal isolation and are not classified as transport failures.

If the same document reconnects, the SDK restores retained subscriptions without duplicating bindings that already recovered. Rejected file operations stay rejected; old transform handles and pointer gestures end locally. Active binary uploads and reads also fail with `transport_failed`; their fetches are aborted, and late Blob preparation or ticket responses cannot resume the old transfer after reconnection. An upload-and-action call keeps the same ownership until its action completes, preventing an old upload from continuing into an action through the new connection. Start a new user operation after recovery instead of reusing an old handle or automatically replaying a write. A second disconnect during recovery must finish its own recovery before `reconnected` is emitted; this defensive path does not promise seamless recovery from arbitrary transport failures.

Ordinary latest-value traffic does not enable Windows timer precision. Transform and native pointer demands are independently released on completion, cancellation, page loss and timeout; one window finishing does not release another window’s active demand. Source checks do not establish drag feel or exact timer accuracy.

If an object moves farther than the pointer at higher UI scales, check the embedded framework and the installed runtime component. For ordinary DOM drags, use viewport coordinates from the pointer event directly. Test from a point away from the page origin, including movement past an edge and release.

The host also coalesces high-rate mouse movement during active title-bar drags at the owning display's cadence, using the same latest-position path as captured Web movement. If dragging still slows down, confirm the updated framework is loaded after a normal Blender restart and compare actual draw throughput on the target display. Do not add another mouse handler or redraw loop, lower the runtime frame-rate target, or treat a brief FPS reading as sustained throughput.

Transform updates may change individual declared target/property pairs; the SDK sends their accumulated snapshot. Final values must still cover every begin target. An empty end-callback result uses the accumulated preview only when complete; an explicit incomplete result reports an error and cancels. Oversized previews retain the preceding accepted values. If end/cancel is rejected before admission, its handle stays active for explicit cleanup; after admission, failure or timeout terminates the page. Never replay a commit automatically.

The framework supplies the communication bridge before the page's own scripts run. Closing or reloading the page releases its subscriptions, state stores, retry timers and active drag listeners. A bridge retained from the old page cannot be reused; pending operations may reject with `cancelled` or `session_closed`. Do not retry those operations against the old bridge.

If disposal of the Python bridge from `web_plugin.bridge()` fails, keep that bridge and retry its `dispose()` after the cleanup error is resolved. The bridge stops accepting work as soon as disposal starts.

**When an error is swallowed**: if the operator reports only the exact text `操作失败（查看内部诊断）` ("Operation failed; see internal diagnostics"), read `diagnostics/diag.json` in the preview task directory. It contains the Blender PID, persistent-enable state, provider status and summary, exception type, `kind`/`message`/`hint`, and the full stack trace. If the JSON still contains only a generic sentence such as "Nexus Web operation failed", then read the `[NexusWeb:*]` lines in `blender.log` in the same directory. Attribute the problem to a copy switch only when there is explicit `restart_required` evidence.

### Symptom 4: The action does nothing

Follow the action checklist in reference 41 (names differ → not registered → not a trusted page → permission → handler exception).

### Symptom 5: A transparent window cannot be clicked / clicks pass through

| Possible cause | Fix |
|---|---|
| Hit shape is not marked | Without `data-nexus-window`, the whole page rectangle receives clicks; mark both `data-nexus-window` and the correct `data-nexus-hit` so only the specified shape receives clicks and rounded-corner areas pass through |
| The click is outside the shape | Clicks outside the reported shape can reach Blender as intended. If a control passes clicks through unexpectedly, check that its active area is included in the hit shapes, including when a popup opens |

### Symptom 6: Dragging the title bar does not work

| Possible cause | Fix |
|---|---|
| Transparency is off | `web.window(..., transparent=True)` |
| Marker is incorrect | Mark the shape with `data-nexus-window` and the handle with `data-nexus-drag` |
| The intended drag area is a native button | Shallow native controls are automatically excluded from dragging; use another area as the handle |
| A third-party button in the title bar cannot be clicked / turns into a window drag | A Web Component's internal button is in Shadow DOM, so automatic no-drag cannot see it; add `data-nexus-no-drag` to the component host, or use a native `button` or move it outside the drag area, then click it once in the running interface |
| Markers were lost after replacing the whole page (a skin or build artifact overwrote the original page shell) | Run `python3 <skill-directory>/scripts/check_page.py <add-on-directory>` for a static check, then rebuild the `data-nexus-window` shape and `data-nexus-drag` handle (see reference 30) |

### Symptom 6.5: The whole window repeatedly grows and shrinks, sometimes losing clicks

Check whether add-on or copied maintenance code continuously rewrites host size or device scale while the framework also follows the display. Remove a confirmed competing writer from user-owned code and retain the public window-opening route described in reference 30. Do not hide the conflict by repeatedly reopening the window, disabling input, or adding another corrective timer. If the add-on uses only public interfaces, preserve a minimal reproduction and handle the confirmed framework defect as framework maintenance. Record the actual Blender version, UI-scale setting and display arrangement; verify reopening and scale changes. Screenshots or a browser preview cannot establish that continuous flicker is gone.

### Symptom 6.6: The window or an open menu is clipped in a small editor

If a window extends below a small editor, consider `auto_fit=True` with a tested `minimum` (reference 30). Below that minimum, enlarge the editor. If only content or an already-open menu is clipped, fix page layout and overlay bounds; do not reduce root fonts or add a resize loop. Automatic shrinking must not replace the user’s preferred size.

### Symptom 7: State data does not update

Check whether the action declares the affected key in `invalidates`. If another entry point changed the data, verify its notification calls `bridge().state.invalidate(key)`.

### Symptom 8: The page cannot retrieve a resource (image does not display)

| Possible cause | Fix |
|---|---|
| URL expired | Request a fresh URL for the same reference while the matching record and data remain and capacity allows. Obtain a fresh reference from the publisher if they are gone |
| Resource was never published | Publish it with `resource` first to obtain a ref, then call `resource.url(ref)` |
| A disk path was sent directly | A page cannot read a disk path; publish the resource first |

Expired resource references can be re-signed before cache grooming when their revision still matches and the document has enough live-resource capacity. Renewal uses the same byte budget as publication. If `resource.url` returns `resource_not_available` because capacity is exhausted, the stored record, files, and token remain unchanged; retry only after capacity is available. Valid unexpired URLs are reused without counting their bytes twice.

### Symptom 9: Runtime component installation failed / the card was missed

| Situation | Fix |
|---|---|
| The card was closed and no longer appears | Restart Blender, then open the add-on window again |
| No runtime update prompt | Confirm Blender allows networking and a Nexus add-on is bound. All installation sources can check; the same ZIP is not offered again. Components use independent X.Y.Z versions, shown as installed and available versions in the card. Missing historical versions display Not recorded and offer a compatible installation without claiming it is newer. A manifest/network failure leaves the installed runtime usable. After choosing Later, restart Blender to check again |
| Online installation failed | Read the error first. Check connectivity for transport failures; if no matching package exists, verify the embedded framework and official support status using reference 00. A confirmed retired 0.x release needs an authorized framework upgrade; otherwise report the missing package without guessing. An official matching local ZIP can be installed offline when available |
| AI-assisted installation reports `in_use` | Close every Blender instance currently using it, then retry |
| AI-assisted installation reports `entry_missing` | Check the target copy's installer entry and support status. Use its card if available; propose an authorized framework upgrade when needed. Do not silently switch the embedded framework to the recommended copy |

**When automated acceptance cannot open the window or reports an error**, use the single command template, success criteria, terminal-state handling, and existing-Blender boundary in [SKILL.md “Real Preview and Acceptance”](../SKILL.md#real-preview-and-acceptance). Do not switch to the Blender launcher, manually enable the add-on, run `_preview_worker.py` directly, or use another window-opening route; missing final diagnostics do not prove a framework failure.

Known acceptance pitfalls: `document.title` does not appear as the system window title (a borderless window's title is always empty), so do not use it as a signal channel. A leftover `Add-on not loaded` entry in the startup log is a trace of an add-on removed from preferences, not an error. Do not use `blender -b` headless mode to verify bridge or action code—the background process only persists enablement; real windows must be opened through the normal GUI. Two instances must not modify the same Blender user configuration at the same time. If the target version is already running, stop; ask the user to close it through Blender's interface before retrying the scripted preview, or leave the preview to the user.

## Troubleshooting flow example

The standard troubleshooting flow (using a blank page as the example):

1. Check all three environment components first:

   ```bash
   python3 <skill-directory>/scripts/check_env.py
   ```

2. Read the project's existing error messages and diagnostic logs first; if they are still not visible, follow reference 41 and add the smallest temporary diagnostic, then reopen the window to see the original error;
3. Fix each row of the table for symptom 2 in order;
4. Perform a real verification after the fix through [“Real Preview and Acceptance”](../SKILL.md#real-preview-and-acceptance); a visible window alone does not prove that the original behavior works.

## Common mistakes

1. **Saying it is fixed without real verification** — verify each fix against the behavior actually observed by the user.
2. **Changing the embedded framework inside the add-on to work around a problem** — first prove whether the boundary is the add-on or the environment; when evidence really points to the framework, keep the smallest reproduction and leave this Skill, then handle it as a framework task.
3. **Guessing when environment facts are unknown** — versions, framework sources, and runtime component state can change, so run `check_env` first.
4. **Repeatedly enabling/disabling the add-on in a session as a "refresh"** — on a multi-copy machine this triggers provider election and creates `restart_required`; cleanly restart Blender after changing add-on code.

If file completion appears stuck, preserve the original error and confirm the page is still active. The `timeoutMs` budget covers the start response and, for high-level saves, each upload ticket response. After the start response, completion can take as long as the dialog or save requires. A `timeout` rejection leaves the file outcome unknown, so avoid automatically repeating a save or import. A communication failure requires reopening the page after correcting its cause.

On either platform, a page that stops consuming upstream work retains its own bounded credits and ends after its transport deadline; other normally serviced pages retain basic capacity. Reopen a failed page after addressing the blocked host work. Copying ring slots or reading another window's cursor/IME does not acknowledge that page's business completion.

On either platform, creation or refresh can be rejected when basic page capacity cannot be reserved, including unsettled work from retired pages. Close failed pages and let known completion/discard feedback settle; repeated refresh does not reset credits. A quota rejection concerns its page; a shared component pipe failure still requires recovery of the affected sessions.

## Interrupted installation and shared components

Resume an unfinished installation through its original card or CLI command. Local prepared or published material can finish offline without the original ZIP; missing recovery material or a conflicting target requires resolving the original operation first. Do not delete job records, recovery markers, or unfamiliar version directories to force a new install. Cleanup may temporarily retain verified path/type evidence outside the package being deleted; preserve it until recovery completes. A partial deletion must not erase the evidence needed to finish safely. Added files still block cleanup. Use the card's location and redacted-details actions to explain blocked cleanup. Clearing download cache only removes recognized, unlocked download material and keeps lock files and empty carrier directories. Ordinary network failures do not call for clearing cache.

Both platforms require a real startup handshake for in-Blender installation. Recovery stops its own idle warmup component before restoring an unconfirmed transaction; active windows or other users keep recovery waiting. An explicit repair retry may reuse the worker-verified current component after actual startup identity checks; this does not relax exact-copy matching during restart recovery. A rolled-back retry still follows the original target; confirmed cleanup failure keeps the confirmed component and retries cleanup. CLI success only verifies file installation. It must not confirm a pending Blender startup operation.

Different embedded framework copies may include older installers that ignore newer coordinator locks. Keep provider selection and public contracts intact; close other Blender sessions and stop leftover installer workers before serial maintenance involving older copies. Do not claim arbitrary mixed versions are safe for concurrent installation.

Windows Vulkan prepares Blender symbols in the background on first use. Once preparation finishes, open the window again in the same Blender process. A forced reread replaces the current identity's cache; ordinary probes wait for that task, and a failed reread does not restore its old successful result. If the cache is missing and Blender reports a missing or mismatched PDB, use **Select blender.pdb** in the official examples’ Web panel to select the file from the exact Blender build in use. A valid ordinary cache remains usable without PDB files. Unsupported binary layouts fail explicitly. OpenGL does not need PDB resolution.

When fixing an older embedded extractor, replace the add-on's embedded framework, including the extractor, with the matching current framework and restart Blender. Installing only a public runtime component cannot replace code embedded in an add-on. Do not copy numerical offsets or color constants from another Blender version, weaken evidence checks, or introduce plugin-side retries. The minimum Blender version is 5.0 on both supported platforms; confirm every additional version actually tested instead of promising all future releases.
