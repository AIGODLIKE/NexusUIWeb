# Runtime Architecture

This document describes how runtime components work with Blender: provider selection, Host registration, sessions, CEF rendering, native drawing, and runtime discovery and installation. See [entry.md](entry.md) for public usage, [protocol.md](protocol.md) for page communication, and [gate.md](gate.md) for source checks.

## Overall Model

Pages are rendered by a separate runtime component and drawn into Blender editors through the native bridge. The window-opening path is:

```text
WebPlugin.open_window()
-> active provider endpoint
-> host session plan / window record
-> WebRuntime visible session
-> native slot
-> CEF helper surface
-> platform frame handoff
-> native bridge import / draw
-> Blender draw handler (`VIEW_3D` and other bindable editors)
```

The runtime architecture has five execution layers, and the provider control plane uniformly decides which copy holds execution rights:

- public layer: `nexus_web`, `nexus_web.web`, `nexus_web.ui`, `WebPlugin`, and `WebBrowser`.
- provider control plane: process-level candidate election, client leases, service epochs, cross-copy calls, and Host ownership switching.
- host layer: window records, logical/real window keys, Area binding, placement, event bridge, owner-bound session port, draw loop, lifecycle hooks, warmup.
- runtime layer: the active owner epoch's WebRuntime, session store, helper lease, preflight, availability, browser control, WebUI pump.
- helper layer: local CEF helper processes, the platform control channel, ACK, upstream channel, browser surfaces.
- native layer: platform bridge, slots, frame import, GPU draw, Windows Blender symbol configuration.

For the import-light requirement of top-level imports, see `entry.md`. Every public execution resolves the active provider only once and pins that endpoint until the call returns; a calling copy cannot bypass it to reach its own host/runtime directly.

## Runtime Identity

The single manually maintained source of truth for the release version is `version` in `blender_manifest.toml`. The current version only accepts a stable three-part `MAJOR.MINOR.PATCH` number without prerelease or build metadata; the maintainer runs the version generator to project it into a text value and a three-integer tuple in `_release_version.py`, and `identity/runtime.py` only re-exports. Build, release, and local install entries directly reconcile the on-disk manifest against the generated file; when the projection is stale they fail before producing output and ask for regeneration first — packaging never edits the working tree by itself.

The remaining formal identities are centralized in `nexus_web/identity/runtime.py`:

- product name: `Nexus UI Web`
- Python package: `nexus_web`
- Blender extension ID: `nexus_web_ui`
- runtime name: `NexusWebUIRuntime`
- environment variable prefix: `NEXUS_WEB_UI_`
- helper CLI prefix: `--nexus-web-ui-`
- runtime package ID prefix: `nexus-web-ui-runtime-`
- macOS protocol plist key: `NexusWebUIProtocol`

`nexus_web/identity/resolution.py` only handles import identity and the cross-copy shared namespace; `nexus_web/identity/runtime.py` owns runtime, helper, runtime package, environment variable, and CLI naming.

The current Web runtime protocol and exact matching requirements are defined under [communication layering](protocol.md#layering). Local main documents use virtual-localhost origins intercepted inside the runtime component. For connections to local services, the runtime grants CEF's internal permissions only for an exact framework localhost root origin making a nonempty request limited to that platform's local-network permissions; the canonical trailing slash is accepted. Both Mac and Windows CEF 154 accept local-network, loopback-network, or their combination. Requests containing unrelated permissions and other origins retain CEF's default handling, and operating-system authorization remains separate. HTTP requests outside the framework localhost format use normal CEF networking. One-shot resource and upload capabilities use `nexus-web://resource` and `nexus-web://upload` respectively.

Framework release version, compatibility generation, runtime protocol, helper control protocol `v2`, page protocol `1`, native bridge ABI, and WebSDK version have distinct purposes. Provider election uses the framework release and compatibility generation. Runtime discovery and installation judge compatibility by platform, protocol, ABI, and file contracts. An incompatible runtime is rejected before startup and prompts installation of a compatible component. The framework version in a runtime identity card records its original build; it need not equal the current framework release. Packaging and reuse still validate native inputs and the original proof.

## Extension Registration

The root extension `register()` installs in order:

- the Web exception reporting entry.
- registers the Web provider, with provider transition activating the elected copy's Host.
- the official example panel.

Host activation's internal stages are fixed as lifecycle hooks → built-in Blender state/action → event/Resource IO bridge → owner-bound Host port → runtime warmup. The port binding contains the active `owner_id`, `service_epoch`, a fixed marker, and the port ABI; the event operator, Resource IO wire, native file dialogs, and the external-file drop FileHandler are all required capabilities. Any stage failing rolls back this Host activation; after a Blender file loads, these registrations are re-validated and restored.

Every fully successful stage enters the activation token; when a stage fails midway, real residue is still checked and recorded. A failed registration rolls back in reverse order; stages that fail during rollback or unregistration stay in the token, and later calls retry by the same token — half-installed handlers, operators, timers, or Resource IO wiring must never be forgotten. The original install/deactivate exception stays the primary error; other cleanup errors go into the unified exception reporting entry.

Root unregistration first runs a provider precheck with no side effects; when the active owner still serves foreign clients, or native Resource IO operations without their real callbacks still exist, it refuses directly and neither the panel nor the Host moves. During process exit (after exit_pre has fired) the precheck refusal is skipped and unregistration leaves the registry untouched, so every client disposes quietly against the unchanged owner and epoch. After the precheck passes: official example panel → provider unregister/transition → exception reporting entry cleanup. The Host's normal internal deactivation order is: stop warmup and new events → stop or safely hand over download tasks → close windows/sessions → remove the Host port → clean up event/Resource IO → clean up built-in state/action → remove lifecycle hooks. When windows or sessions are not fully cleaned up, the port stays; later deactivation retries with the same installation token; whenever any ownership stage is not fully cleaned up, the root transaction stops at that stage.

When an ordinary embedded add-on uses the public `register_provider()`, it idempotently installs that copy's exception reporting entry before registering the candidate; repeated registration does not reset collected errors. A registration failure with no provider residue rolls back only the reporter newly installed by that call; a remaining candidate or a failed unregistration keeps the reporter installed until the provider is successfully withdrawn. This guarantees that any elected copy can expose its own error diagnostics without depending on the root extension to install them.

Web provider registration writes the current copy's immutable identity, capability metadata, and validated endpoint into the single process-level registry. The registry also holds the candidate table, the active owner, the candidate revision, the committed service epoch, the transition state, and the latest failure diagnostics; public records are projected from this table on demand — there is no second independently writable provider authority. An elected copy must match the current Web API version, provider protocol, capability ABI, and required capability set; among compatible copies, the one with the highest release version wins. For equal release versions, the historical `priority` field is reserved for a monotonically increasing compatibility generation, so legacy selectors also yield to a newer copy that must take over. `publisher_id` and `owner_id` only remove ordering ambiguity between otherwise equivalent candidates; plugin names and load order must never choose the provider. Release version, compatibility generation, and committed service epoch are distinct identities and must not substitute for one another.

The generated build record, `identity/_provider_build.py`, holds the format, framework release, compatibility generation, and full SHA-256. Generations increase monotonically and do not reset with a release change. Each framework copy freezes its identity on first import for registration and diagnostics, without consulting its host add-on version or scanning source/native files. Fingerprints establish equality, not precedence or authenticity.

Framework runtime resources live in `runtime/preload_resources/`; their generated manifest, `identity/preload_resources.json`, is frozen during the same first-import phase as the build identity. Root import reads only bounded small metadata, without reading script bodies or starting the runtime component. At a startup preparation boundary, the active provider can read and validate ordered entries, format, UTF-8, byte lengths and full digests once. Only complete, validated immutable content is published through the existing shared anchor and retained until the provider formally exits and clears its responsibilities. Repeated access does not reread bodies, but checks the small build identity record; a legitimate build update requires a restart even when only Python changed. Update framework Python only after quitting Blender; arbitrary source overwrites without regenerated identity and concurrent writes are outside these guarantees.

Both metadata and resource bodies belong to the framework's per-file delivery list and content fingerprint. Metadata is limited to 16 KiB, with at most 32 resources, 256 KiB per resource and 512 KiB in total. The provider sends validated content through the existing control channel; the component validates it before creating trusted local pages and passes it to the renderer through CEF browser startup data. Native bindings are created first in trusted local main documents, followed by default selection, receiver, bridge and interaction resources, all before page scripts. Subframes, development servers and remote pages receive none of these installations. These resources have no embedded carrier or fallback. The six bridge fragments share one closure under `runtime/preload_resources/bridge/`; the four interaction fragments share another under `runtime/preload_resources/interaction/`. The existing generator assembles `webui_bridge.generated.js` and `webui_interaction.generated.js`. Only matching generated resources are delivered, with no startup-time assembly. The generator is a verification input; changes to framework-resource generation no longer change the native input digest.

Preload package format `3` accepts only `javascript` and `local-page-mime` entries. Exactly one MIME entry is required at `runtime/preload_resources/local_page_mime.txt`. Both Python preparation and native parsing validate the complete data before publishing immutable rules. Before preparation is acknowledged, browser state publishes the rules through one shared snapshot holder. Request handlers in new and cached contexts read that holder; each resource handler retains its own snapshot through reading or cancellation, independently of other windows closing. The renderer parses the same package again but executes only JavaScript entries. Non-framework pages retain normal networking without requiring preload preparation.

Format 3 evaluates each JavaScript resource to an installer, passes native-owned session and document identity and required private callbacks, and checks the call, exceptions and returned cleanup function. The page protocol is generated from its Python source into the bridge and interaction scripts and is excluded from native compilation inputs. Evaluation success alone is insufficient. Each resource rolls back partial installation before returning; native teardown releases completed resources in reverse order, then native bindings. Cleanup continues after errors while retaining the original failing stage through the existing fault channel. Normal window close, reset and component shutdown retire the page without creating a communication failure; actual initialization or communication failures retain their original reason. A private native-owned pagehide listener runs normal cleanup while script execution is still allowed. CEF forbids executing JavaScript in OnContextReleased; that callback only invalidates bindings and drops references. Cleanup removes only instance-owned resources and exports and invalidates queued receiver messages and handlers. The bridge rejects new requests first, settles pending requests and file operations, aborts file transfers, clears retry and reconnect timers while settling their waits, and releases subscriptions, stores, drag listeners, pointer capture and timers. Queued asynchronous results cannot restore registrations or invoke success callbacks. Page teardown sends no new cancellation requests; the host releases transactions under existing document ownership. Invalid contexts execute no JavaScript, and page V8 references are released before the context-release callback returns. No page-global success flag is used. Resource preparation, context identity, synchronous installation, DOM initialization, host handshake and first frame are distinct milestones. An identity-matched internal completion message must arrive before the context is published and buffered messages are forwarded. Public readiness still requires the host handshake; a first frame is insufficient.

The browser process reserves a fault record and starts a five-second synchronous installation deadline on creation and main-document navigation commit. Missing contexts or synchronous results terminate the page and retain the reason. Synchronous success publishes the context once and admits the existing handshake, then starts a separate five-second deadline if DOM initialization remains pending. Duplicate results do not extend it. The interaction resource starts when the document root exists, otherwise at DOMContentLoaded. After installing observers and listeners, it collects and submits the first snapshot directly, without waiting for animation frames, fonts or a first frame. Native code privately supplies a page-bound completion callback. Early results wait for the synchronous outcome; deferred success only ends its wait and never republishes the context or handshake. Deferred failure or timeout still terminates a page after handshake. Later font and layout changes refresh snapshots normally. Teardown removes observers, listeners, animation frames and select timers, and invalidates late callbacks. Canceling a reload before commit preserves the original page identity and readiness without starting a new deadline. Installation failure, timeout and renderer exit close the page, invalidate its identity and use existing host request/native-resource cleanup. Navigation commit and close invalidate old completion messages and deadlines. The deadline uses a one-shot task, without an additional polling service.

Renderer upstream ownership retains the actual CEF browser instance. Distinct instances can share a browser ID during document replacement; destruction releases only the retiring instance’s pages and preserves the new instance and its initialization.

Shared native code owns lifecycle-message classification, text-focus parsing, session/frame/runtime-protocol matching and document-identity comparison. Windows calls these pure checks; page admission, invalidation, window closure, resource ownership and scheduling remain with the existing platform implementation, without a second page-state copy.

Communication submission failures after initialization reuse the same retained page-failure record and resource teardown. The private communication-failure callback is separate from one-shot DOM initialization completion. The host distinguishes failures by helper epoch, create sequence and page generation, stops sends after failure and ends that page's transactions. Atomic-copy size and ABI remain unchanged. Submission success is not delivery, and a failed CEF channel cannot promise an exact terminal reason.

Upstream consumption on both platforms also uses native page quotas and bounded host pending. Copying a physical slot does not release page credits; bounded processing admission or actual discard returns them through the existing control channel. Refresh retains old flights. Stopped consumption or attributable reliable-envelope corruption terminates that page; unassignable shared-channel corruption terminates the component. Downstream traffic on both platforms also reserves page basics and bounds pending/CEF flights, returning credit after actual JS dispatch. Control accounting includes physical writes and native processing bodies. The protocol specifies budgets, deadlines, feedback and dispatch-gated window closing. Both platforms connect joint upstream/downstream admission, consumption feedback and retirement; window closing waits for actual dispatch of the current page’s close response. Native and full application acceptance remain distinct from source checks.

Mac single-select menu requests and cancellation reuse the existing page-ordered uplink; results return through the page ring, host and private downlink receiver without generated selection scripts. Native code tracks one actual menu; each page holds one active operation and at most one deadline-bound result. AppKit tracking starts after the CEF task returns and page invalidation actively cancels it. Request, element and option snapshots prevent late selections from affecting changed pages. Dismissal, cancellation and open failure also terminate once. Windows does not enable this capability.

Preparation is bound to the helper epoch. Repeating the same identity retains no additional snapshot; another identity cannot replace it. After a component restart, the provider retransmits its original in-memory content. Preparation, browser creation and size changes during creation collect acknowledgements in the existing processing cycle without waiting for IPC replies on Blender’s main thread. Page messages and first-frame notices remain unconsumed, and user input is not forwarded, until creation is acknowledged; existing handshake and first-frame rules then apply. Rejection, write failure or timeout terminates and cleans up the affected opening.

Election first finds the highest release and generation using existing compatibility conditions, then checks every member claiming that release/generation, including members missing required capabilities or exposing incompatible endpoints. Full fingerprint, format, protocol, capability ABI and capability set must agree; endpoint ABI, structure and required callables must also be valid before name ordering may break an equivalent tie. Conflicting content, missing new identities and unknown formats fail explicitly without arbitrary selection or downgrade; differences in lower groups do not block a valid newer group. Copies without fingerprints are recognized only within the known compatibility bounds (release no higher than `0.1.1`, generations `0–2`) and are diagnosed as unproven content. Generated identities start at generation `3`.

New elections check conflicts before reclamation, cleanup or handover. When a historical selector calls new code, Host activation validates identity before allocating resources; both the new facade and new endpoint check new bindings. Existing calls, closing windows, releasing leases and explicit residual cleanup remain available. If an old transaction already stopped the previous owner, its original owner and transaction token authorize restoration; service epochs may increase, and failed restoration retains real residual state. Removing an inactive candidate succeeds even if a remaining election conflict must be reported. Active-owner removal checks remaining candidates before destructive cleanup and validates activation against that same remaining set; the departing candidate stays registered until handover commits so failures can still roll back.

Real users and unfinished native operations still block handover. An idle provider can safely hand over to a valid target without an extra restart requirement. Diagnostics prioritize identity conflicts over waiting/restart states and identify current/highest owners, sources, releases, generations and short fingerprints. Resolve conflicting copies before fully quitting and restarting Blender; restarting alone does not repair disk conflicts, and reopening a demo is not a restart. Hot replacement is unsupported: frozen metadata cannot prevent later lazy imports from mixing changed files. Unregistered disk copies do not participate; unknown old selectors, bindings accepted by old endpoints and replay of cleared startup callbacks are outside these guarantees.

The `owner_maintenance` capability guarantees that the elected copy provides owner-bound input release, Windows symbol repair, and latest-error read operations. These calls only cross the provider endpoint and return neutral primitive values such as `None`, `bool`, and `str`; a calling copy must not use `runtime_root` to import the provider's private modules.

At cold start, copies first register provider candidates, wait for the candidate table to stabilize briefly, activate only the highest compatible version, and only then allow plugins to bind clients; this prevents load order from letting an old copy preemptively become the long-term active provider. No hot migration happens while the active provider serves clients. Each new binding compares the calling copy's release and compatibility generation with the active provider: every newer caller requires a restart, not just the name-based election winner. Older compatible copies can bind; equal-release, equal-generation copies with equivalent content and interface declarations can share the active provider without a restart caused only by name ordering. Non-equivalent same-number bindings still report an identity conflict.

During 0.x, only the latest formally released version is maintained. Once a new formal release succeeds, older 0.x versions stop receiving support and runtime packages no longer needed by the new release are removed. The formal release of 1.0 also ends support for all 0.x versions. Development commits, candidates and internal tests do not retire a formal release; packages still needed by the latest release remain available. Ending support does not uninstall users' existing add-ons or components, or remove versioned source and license materials.

Compatibility between 0.x versions, or from a plugin using an older 0.x framework to 1.0, is not promised. The 1.x compatibility commitment begins with the formal public release of 1.0; cross-major-version commitments are specified separately. These versions refer to the Nexus UI Web framework.

Later 1.x releases must preserve two uses: authors can replace an older embedded 1.x framework with a newer 1.x without changing plugin code written against the public API; plugins retaining older 1.x copies can coexist with plugins carrying newer 1.x copies, even when served by a newer provider and matching CEF runtime component, without code changes, framework replacement or repackaging of the old plugins. Their previously working public functionality must remain available, including names, parameters, results, errors, callbacks, lifecycle and forwarding from old facades to newer providers. Private interfaces, unpublished behavior and defects are excluded, and old copies need not anticipate future features. Internal implementations and CEF may change while ordinary 1.x updates preserve these effects.

The provider transition states are idle, quiescing, activating, or failed. Non-idle states reject new public execution; only the fixed endpoint holding that transition's token may read or write old-owner or tentative-owner state during lifecycle steps.

When another copy initiates an idle election handover, the active owner's published transition wake capability runs the transaction in that owner's copy, retaining its local access context. Explicit unregister keeps its selected remaining candidate and does not start another election through that wake capability. Lifecycle endpoints still validate their respective transition tokens. Client and unfinished native-operation blockers remain unchanged.

- **Stability**: as long as the active owner still has client leases, client-derived resources, or unfinished native Resource IO responsibilities, it stays stable; higher-version candidates only wait and never migrate active callbacks/sessions.
- **Abandoned reclamation**: when the same handover intent makes no progress after three consecutive elections, the control plane reclaims abandoned blockers along a fixed ladder: evict orphan leases whose owners left the candidate table and failed-state leases in claiming/dispose_failed → try one normal cooperative handover → when only the old owner's resource flags remain with no unfinished native responsibilities, skip the old copy's cooperation and execute a fenced handover (revoke capabilities, evict old-epoch leases, clear old owner state, atomically commit the new owner and epoch). When the active lease owner is still in the candidate table or unfinished native responsibilities exist, automatic reclamation never runs and keeps waiting; blocker identities are exposed via the `blocked` field of `describe_recovery_diagnostics`. When the active owner has left the candidate table, a fenced handover happens directly; a failed residue that fails three consecutive recovery attempts is likewise fenced away.
- **Page closes first**: only page delivery is terminated; native-dialog responsibility remains until the real callback returns. Once the last responsibility is released, the Host event pump triggers the deferred election.
- **Switch order**: reject new calls → clean up old client/window/session/helper → stop the old Host → clear old owner execution state → activate the new Host with a tentative epoch → atomically commit the active owner and service epoch.
- **Failure recovery**: cleanup, deactivation, or activation failures are recovered along real residue; incomplete recovery enters failed and rejects execution, retaining pending cleanup state and a single owner.

A client's `(plugin_id, client_key)` allows only one lease at process level. The lease records the calling facade copy, the provider owner, the service epoch, root, a collision-proof token, and the claiming/active/disposing/dispose_failed state. bind only publishes active after both the provider context and the facade are created successfully; dispose only releases the lease after the original provider finishes token-based cleanup. A failed dispose keeps ownership and allows releasing again; an old token cannot release a successor.

The provider registry, Web API, provider protocol, endpoint/capability ABI, capabilities, and neutral message shapes used by published facades are cross-copy contracts checked by public API baselines and cross-copy tests. Incompatible changes require maintainer review of affected versions, migration, add-on coexistence, and runtime handling. The absence of a 0.x compatibility promise does not allow an incompatible framework copy or runtime component to take over service; ordinary 1.x updates must preserve the commitments above.

## Host Layer

The host layer owns Blender-side window records and the event loop:

- `host/window/session_plan.py` turns a `WebWindowSpec` into a `WebWindowRecord` and a `WebSessionRequest`.
- `host/window/registry.py` stores window records by `(plugin_id, window_key)`; the record keeps `client_key`, session, surface, Area, z-order, and geometry.
- `host/window/display_scale.py` is the sole scale controller for automatic windows. Opening and display following share display scale plus an extra multiplier; demos submit multiplier intent only. Multipliers remain session-local to the current owner without changing cross-copy window record fields. See `input.md` for geometry, positioning and cleanup boundaries.
- `host/window/visible_session.py` registers records, registers resource roots, creates visible sessions, confirms the target Blender window's event instance, and registers the draw loop; the process-level event bridge is only installed by Host activation. When opening fails, the record, resource root, and session are rolled back.
- `host/window/auto_reload.py` maintains a non-persistent shared timer for local pages that explicitly opt in: it scans resource roots in time slices, merges settled changes, and sends cache-ignoring refreshes per window; it never creates background Python threads.
- `host/draw_loop/` owns draw-loop state, separating draw handler / timer registration transactions from the runtime tick; at runtime it filters active sessions by Area, calls runtime draw, then pumps WebUI helper events.
- `host/lifecycle/` handles window close, Area disappearance, session terminal detachment, the main runtime-shutdown cleanup, and Blender lifecycle hooks.
- `host/lifecycle/warmup.py` publishes runtime policy and pre-warms the helper through a Blender timer; when warmup confirms a missing runtime package, it wakes the existing download controller without touching the network or starting installation automatically.
- `host/lifecycle/activation.py` installs the single download controller in the final stage of Host activation; after a plugin binding commits, it wakes the existing draw loop through a provider-internal notification. No download card is shown without a successfully bound plugin.
- `host/session_port.py` is the only Blender action adapter callable by runtime sessions, carrying only current-Host window validation/close, animation redraw leases, external-file flush, and Resource IO session cleanup; the neutral Protocol and result types stay in `runtime/session`.

A host record is the Blender-window-side fact; a runtime session is the CEF/native-side fact. The two are bound by `session_id` and `surface_id` but cannot replace each other.

Multi-target opening is orchestrated between the public facade and the low-level single-instance opening: the backend first copies bindable Areas from all visible windows of the current Blender process into rich candidate snapshots, then `windowing` / `area_targets` filter, sort, generate real `window_key`s, and precheck existing-window ownership and slot capacity by `WebAreaTarget`, finally reusing the host's `open_web_window_session()` single-window transaction per instance. The window registry primary key remains the real `window_key`, and the record additionally stores `logical_window_key` for public result mapping and closing by logical group.

## Process Anchors and File Switching

Web's own shared authorities live at neutral `ModuleType` anchors with fixed names under `sys.modules`, divided into the provider/lease control plane, the owner-tagged execution plane, and the irreversible platform-infrastructure table. Anchors are only published setdefault-style with marker/schema validation first; a same-name object of a different shape fails and never overwrites. They survive until the Python interpreter exits — neither a single copy's unload nor a Blender file switch deletes them.

Rebuildable execution state must simultaneously match the active `owner_id`, `service_epoch`, an independent `state_kind`, and `state_abi`; other copies cannot dereference it directly. macOS-injected ObjC subclasses, FFI callback keepalives, and other objects that cannot be safely revoked are process infrastructure with their own kind/ABI and are not deleted on provider switches; their callbacks are owner-neutral trampolines that only resolve the currently committed epoch's IME capability. Rebuildable objects such as macOS window-pointer snapshots and Windows IME are owner execution state, symmetrically cleaned up on switch and rebuilt by the new owner.

The Blender driver namespace only keeps the existing cross-host coordination keys and no longer carries Web's own provider, lease, or execution state. On File New/Open, the active owner explicitly closes document/session resources in `load_pre` and restores the process policy in `load_post`; candidates, the active owner, client leases, and the service epoch are unchanged, and persistent handlers keep pointing at the same activation state. After Blender clears the driver namespace, cross-host coordination capabilities are republished under the original protocol.

## Runtime Singleton

`runtime/gateway/` is the internal operation facade for the elected host/provider entering runtime. `runtime/manager.py` is the WebRuntime singleton backend within the active owner's current service epoch; `get_web_runtime()` creates or returns that owner/epoch's WebRuntime, while `get_existing_web_runtime()` only reads an existing object and never creates one.

WebRuntime creation:

- resolves and validates the current owner/epoch's Host port once before the helper pool, runtime state, and cleanup side effects; when missing or identity-mismatched it reports runtime unavailable directly, with no hot replacement within the same runtime lifecycle.
- generates `web_runtime_<pid>_<uuid>`.
- obtains the process-level `WebHelperPool` and the current `HelperRegistry`.
- cleans up old runtime data older than 24 hours that belongs neither to the current process nor the current helper.
- creates `WebSessionStore` and `SurfaceBridgeCoordinator`.
- writes the `host_runtime_ready` timing event.
- creates `VisibleSessionCoordinator`.

`WebRuntime` is the runtime object of the current active owner generation; the owner that truly reuses helpers across files and runtime objects is the same generation's `WebHelperPool`. When a Blender file switch rebuilds the runtime object, the Pool creates a new `HelperRegistry` with a new `runtime_id` and reuses the same helper owner; on a provider switch, the old owner's helper state is stopped first — old execution objects are never handed to a new owner.

## Availability Probing

Availability probing defers to provider authority first:

- With an active provider, the public probe only calls that endpoint and rebuilds a neutral availability result. When the elected runtime does not exist yet, it internally takes the lightweight probe; when it exists, `WebRuntime.probe_availability()` aggregates native bridge, runtime package, helper, and session states.
- Only when the process has no provider candidate/active control plane at all does the public probe execute a lightweight probe in the calling copy, looking only at the platform and whether the public runtime package `current.json` points at a ready version.
- When the provider is switching, is failed, or has candidates but no active owner, it returns the provider diagnosis and never falls back to the calling copy's local result.

No probe starts the helper or creates a session; the lightweight probe also creates no runtime and loads no native bridge.

The main availability states include:

- `available`
- `unsupported_platform`
- `runtime_package_missing`
- `native_bridge_preparing`
- `native_bridge_unavailable`
- `helper_unavailable`
- `web_runtime_unavailable`

A missing, incompatible, damaged, or upgrade-needed runtime package maps to a runtime package blocker. Only after at least one plugin successfully `bind()`s does the built-in downloader proactively show the recovery card based on these lightweight blockers. Binding commit, file-load completion, helper-start failure, and window-opening failure wake the card only after a lightweight check confirms a runtime-package blocker; ordinary availability probing alone is not a trigger entry. A newly confirmed package incident may reopen a card that was closed earlier. Showing the card never touches the network and never reads old download manifests. native bridge, Windows symbols, GPU backend, and helper crashes each independently become blockers — "install the CEF runtime package" must not cover every unavailability reason.

## Session Layer

`WebSessionStore` is the session and slot ledger:

- The default slot cap is `8`; when the native bridge self-check provides `max_slots`, that value is adopted before session creation.
- After a session ledger is released, a slot whose native teardown is still `pending` or `terminal` cannot be reallocated; only after the native layer confirms `complete` can it be reused.
- `session_id` uses `ses_...`, and `document_id` uses `doc_...`.
- A current visible session's `surface_id` equals its `session_id`.
- The current helper key defaults to `shared`.
- The default `browser_state_key` is `plugin/<plugin_id>`; the public `web.browser_state(...)` can change it to plugin, client, window, ephemeral, or named scopes. Multi-target opening shares the same plugin-level browser state by default; `kind="window"` splits by the generated real `window_key`.
- `window_key` binds plugin-internal windows; duplicate windows fail at the session startup stage.

The main session states are:

- `new`
- `checking`
- `starting_helper`
- `starting_slot`
- `waiting_create_ack`
- `waiting_first_frame`
- `running`
- `hidden` (the session survives but the draw loop is paused: no new frames, no input)
- `closing`
- `closed`
- `error`

`create_session()` only creates a placeholder/diagnostic session: it does preflight, ensures the helper can run, and occupies the session / slot ledgers, but never starts a native receive endpoint and never creates a helper surface. `create_visible_session()` creates the visible surface: it does preflight, occupies a slot, starts the native receive endpoint, creates the helper surface, and waits for the draw loop to receive the first frame.

## Creating a Visible Window

The current transaction order of `create_visible_session()`:

1. Sync helper state and clean up failed helper bindings.
2. Validate duplicate windows, source, permissions, resource resolution, geometry, and browser state.
3. Check whether the current platform is supported.
4. Check native bridge manifest, library, ABI, structs, and slot capacity.
5. Check whether the runtime package is usable.
6. On Windows, check whether the current Blender symbol configuration is ready.
7. Advance the previous whole-bridge / slot teardown: only `complete` continues; on `pending` the session stays in `starting_slot` waiting in the physical-slot FIFO; `terminal` returns a structured error.
8. Clean up stale visible sessions with mismatched symbol identities: when the loaded bridge no longer matches the current Blender symbols, mark the related visible sessions stale and shut down the outdated bridge.
9. Create the waiting session and occupy the session slot / refresh budget.
10. Create the native receive endpoint for the current slot; on macOS, register the slot's Mach receive port through the frame broker.
11. Start or reuse a helper through the helper registry and send `create_surface` with the frame channel information.
12. After the helper surface succeeds, add the session to the visible set.
13. The draw loop pulls frames and draws; after the first frame succeeds, the session enters `running`.

When any stage fails, the current session enters a structured `error` and releases the current native slot, helper surface, WebUI pump cache, and draw diagnostics. A failure must not accidentally kill a shared helper still used by other windows.

Multi-target opening only does group-level prechecks before entering the transaction above; actual visible-session creation is still one transaction per window. A precheck failure registers no window record and creates no visible session; an unforeseeable single-instance failure after the precheck only rolls back that instance, while already-opened instances survive and are itemized in the returned result.

The macOS frame broker is `NexusWebUIRuntime.app/Contents/MacOS/NexusWebUIFrameBroker`, exposed as the fixed MachService `io.nexuswebui.framebroker.v1` by a user-level LaunchAgent. Python writes/updates the plist; when the plist content changes, the runtime must reload the LaunchAgent so no old broker process keeps serving a new runtime. The broker exits after a short debounce once the last XPC connection disconnects, and the next visible surface re-launches it on demand via the MachService.

## Helper Lifecycle

`WebHelperPool` is the process-level helper owner; `HelperRegistry` manages helper leases and session bindings by `(runtime_id, helper_key)`; `HelperLifecycle` is the outward facade, internally splitting process ownership, control commands, surface binding, event readback, and state snapshots into dedicated components.

Default policy:

- helper ready timeout: `1s`
- control ACK timeout: `1.5s`
- reset surfaces ACK timeout: `5s`
- shutdown timeout: `2s`
- helper restart limit: `2`
- extra targeted retries of surface close: `1`

The helper reuse conditions: the process is still running, the data scope matches, and the helper protocol is compatible with the current runtime package. When either side lacks version information, no forced restart happens just because version information is missing.

Helper internal responsibility boundaries:

- `process_owner.py` owns the helper subprocess, watchdog, control anchor, Windows Job, and start/stop sequencing.
- `control_client.py` translates command write results and ACKs from `cef/commands.py` into typed control results; `control_channel.py` only holds sequence numbers, ACK waiting, and ACK diagnostic writing.
- `surface_controller.py` owns surface binding, resize, close, input, browser control, and the readback entry.
- `event_readback.py` owns the incremental cursors of WebUI events and IME rects.
- `state.py` is the single state snapshot for process diagnostics and launch context; `lifecycle_policy.py` holds the ready, ACK, shutdown, and restart limit policies.

The control channel lifecycle is platform-independent in semantics but platform-split in implementation (macOS FIFO / Windows anonymous pipe, both with bounded background write queues); both implementations share `v2` command semantics but not the connection lifecycle. See `protocol.md` for protocol details.

Helper close granularity is surface-first:

- When closing a single window, send `close_surface` first and wait for the required ACK, then release the native slot and session slot. Python's `SurfaceBinding` is only a cleanup-responsibility ledger; the Helper process's status/ACK is the surface fact.
- When a close write fails, the ACK times out, or the ACK fails, the binding and readback target stay `close_pending`. Only a close-completion ACK, a successful reset, or process termination/identity change can forget a binding; a non-`RUNNING` status alone does not prove the process exited.
- With sibling sessions, a pending close is adjudicated jointly by close-completion ACK backfill (`reap_close_completions`), `poll_session_close` polling, and terminal-state isolation; `HelperRegistry.sync()` only reaps terminated helpers and never adjudicates pending bindings by status anymore.
- Without sibling sessions and with a pending close, that lease is skipped and excluded from idle stopping, and is reaped once the close fact is established.
- After the last visible session closes, when `keep_helper_alive=False`, shut down the native bridge and stop the idle helper lease.
- `runtime.gateway.stop_helper()` / `runtime.gateway.teardown()` ignore keepalive: they release visible slots, shut down the bridge, stop helpers in the registry and the Pool, and mark active sessions helper-unavailable.
- A user manually stopping the helper is a host lifecycle intent: `stop_web_runtime_helper_manually()` in `host/lifecycle/actions.py` marks warmup manual stop, then executes the `MANUAL_STOP_HELPER` shutdown.
- On file switch, active sessions are closed first, visible slots released, draw diagnostics reset, and runtime release requested; when session closing fails or the helper is not in RUNNING / STOPPED state, degrade to teardown.

Helpers can only be reused by the in-memory Pool owner. The on-disk `helper-state.json` only serves old-helper cleanup and safe shutdown — an old process must never be re-adopted as a healthy helper after the watchdog, job, or control owner is lost. Before actively terminating an old process, both the full executable and the exact process token must match; when the old state lacks a token or the command line is unreadable, conservatively refuse to terminate.

While a mouse button is held and screen geometry is ready, native code drives drag positions through a single captured-pointer sync owner (on Windows, a 2x display-rate oversampled high-resolution waitable timer so Blink coalesces cleanly into every frame without phase-boundary empty frames) using the displayed page bounds and the same viewport units and rounding as host clicks; duplicate host move events are deferred and flushed on ordering barriers (pointer up, wheel, leave, click, and keyboard/IME text input). Captured coordinates can extend beyond any page edge. Multi-button drags stay active until the last captured button releases; until screen geometry is available, host input supplies the drag position.

At startup, the Windows runtime makes a best-effort opt-out of Windows 11 non-visible timer-resolution throttling and EcoQoS execution-speed throttling (applied in separate calls for Windows 10 compatibility), and appends browser switches to disable renderer backgrounding, background timer throttling, occluded-window backgrounding, and `UseEcoQoSForBackgroundProcess`. Windows 1ms timer precision still has separately owned page-operation demands and one bounded native-pointer sampling demand. It is requested only while native code observes a physical mouse button down and a valid demand remains; ordinary latest-value messages do not request it. End, cancel, page invalidation, close and component exit release the relevant ownership. Precision ends when the last active demand ends or its activity deadline expires. Pointer sampling does not consume page-operation slots and retains its 30–144 FPS cadence. Ending one window does not stop another window’s sampling or demands. Precision requests and releases remain paired; OS scheduling remains ultimately controlled by Windows, so 1ms timing is not guaranteed.

## Helper Launch

Helper launch configuration is generated by `cef/args.py`:

- CLI and environment variable prefixes follow the `--nexus-web-ui-*` and `NEXUS_WEB_UI_*` defined in the "Runtime Identity" section.
- Every launch passes the runtime id, package path, control dir, state dir, log dir, crash dumps dir, CEF root, CEF cache, helper key, and host pid.
- Optionally passes the process token, helper protocol, host watchdog, and secure handles.
- Launch arguments never carry url, surface id, browser state key, frame channel, frame file, size, or transparency markers; this picture-level information only appears in the `create_surface` control command.
- macOS visible surfaces use the `macos_xpc` frame channel, sending the IOSurface Mach port through the frame broker; formal launches do not emit file / mmap / iosurface_info / stats frame-diagnostic files by default and never create bootstrap pages.
- Windows visible surfaces use the named shared-memory frame channel; the helper and the native bridge derive the same descriptor mapping name from `frame_channel_id` in `create_surface`, and the host passes no file path. Frame arrival is polled by the draw loop from shared state — no frame event without a waiting party is created.

Before launching a helper, Python creates the helper data path, the browser state cache path, the platform control endpoint, the control ACK log, and the host watchdog. macOS creates the control FIFO with an independent process group and watchdog pipe; Windows creates an inherited anonymous pipe with a host-process handle and a kill-on-close Job Object.

A successful launch only means the helper process survived the early ready window. A truly visible window additionally requires creating the surface, receiving the helper ACK, waiting for the first frame, and drawing through the native bridge.

## Runtime Data

The user-level root directory is platform-decided by default and can be overridden by `NEXUS_WEB_UI_HOME`, `NEXUS_WEB_UI_CONFIG_DIR`, `NEXUS_WEB_UI_DATA_DIR`, and `NEXUS_WEB_UI_CACHE_DIR`.

Current main paths:

- runtime data: `runtime_data/v1`
- runtime cache: `runtime_cache/v1`
- process-level helper data: `runtime_data/v1/processes/<process_token>/helpers/<helper_key>/`
- The CEF cache root for an installed component is `runtime_cache/v1/profiles/<32 hex digits>/`. The digest includes the original cache scope and the component’s installation path, so a rollback reopens the previous component’s directory.
- browser state cache: starting with macOS runtime 0.2.18 and Windows runtime 0.2.16, each ephemeral window uses a separate in-memory profile. Closing the window discards that state. Updating the runtime leaves browser data written by older versions on disk. For other scopes, both macOS and Windows use `bs-<stable 128-bit digest of browser_state_key>/` under that cache root, satisfying the Chromium constraint that a profile must be a direct subdirectory of `root_cache_path`; Windows additionally reserves `MAX_PATH` headroom for profile descendants. The logical isolation key remains the original `browser_state_key`, and different keys never share a request context or a persisted profile.

The tokenless compatibility layout still exists: `runtime_data/v1/runtimes/<runtime_id>/helpers/<helper_key>/`. Currently reusable helpers default to the process-token scope.

Path tokens are sanitized per `/` segment and only safe characters land on disk. Path sanitization is not a permission boundary; true resource, action, and window ownership are still decided by `plugin_id`, `client_key`, `session_id`, `document_id`, the resource ledger, and action declarations.

## Runtime Package

Runtime package checking is owned by `runtime/availability/package/discovery.py`; `runtime/availability/package/__init__.py` only keeps a lightweight facade. Formal discovery only reads `current.json` in the user-level public directory:

- macOS arm64: `~/Library/Application Support/Nexus UI Web/runtime/packages/macos-arm64/v1/current.json`
- Windows x64: `%LOCALAPPDATA%\Nexus UI Web\runtime\packages\windows-x64\v1\current.json`

`current.json` points at `versions/<package_id>/`; the target version directory must exist, must contain a ready sentinel, and the runtime package root must follow current platform conventions. At install start, historical redundancy other than `current.json` may be deleted first; the current version must be kept until the new runtime package finishes staging, verification, publishing, and active-identity commit. In the steady state after a successful install, `versions/` keeps only the single version pointed at by `current.json`. A failed old-version cleanup means the install is incomplete — never silently report success. When `current.json` is missing, return public-runtime-package-missing; bad JSON, a dangling pointer, a missing ready sentinel, or an incomplete target directory return corrupt, and a new install may overwrite-repair; there is no further fallback to old manual selection paths, the repo `CEF/` experimental package, or a bundled helper inside the plugin package.

There is no formal or diagnostic entry for manually selecting a runtime package. The repo `CEF/` only serves as SDK, build material, cache, and build output.

macOS checks:

- must be `NexusWebUIRuntime.app`.
- `Info.plist` readable.
- the bundle identifier must be `io.nexuswebui.runtime`.
- `NexusWebUIProtocol` must equal the current `CURRENT_WEB_PROTOCOL`.
- the identity card `Contents/Resources/nexus_web_ui_runtime.json` must exist and be readable; kind, OS, architecture, runtime protocol and bridge ABI must match the framework. The CEF and Chromium versions must match the artifact and its build evidence, and the runtime version and build kind must be explicitly declared by the identity card and exposed to status results.
- required files declared by the identity card must exist; key-resource SHA-256 deep verification only happens at install sync, test/distribution package install, and release acceptance.
- the main executable, the CEF framework executable, and nested helper executables must exist, be readable, and be executable.
- the CEF framework executable must be Mach-O.
- the runtime data root must be writable.

The Windows runtime check currently does lightweight pre-launch checks:

- the package root must be `nexus_web_ui_runtime`.
- the helper executable must exist and be readable.
- the runtime data root must be writable.
- the `nexus_web_ui_runtime.json` identity card must exist and be readable; kind, OS, architecture, runtime protocol and bridge ABI must match the framework. The CEF and Chromium versions must match the artifact and its build evidence.
- required files declared by the identity card must exist, including CEF resources and `licenses/`.

Startup hot paths never compute SHA-256 of helper or CEF large files — they only quickly verify the Helper EXE and `libcef.dll`. Packaging, install sync, test/distribution package install, and release acceptance use full identity verification: besides the identity card, the actual file set must exactly match `file_sha256`, and every digest is checked item by item. A Windows helper local deployment first generates the runtime package directory, then publishes it to the public runtime package `versions/<package_id>/nexus_web_ui_runtime/` and updates `current.json`; a Mac local deployment first completes the bridge, Helper, Broker, identity card, fixed-identity signing, and deep verification in a staging area, then signs again at the final fixed path with strict verification, and then publishes the runtime package, bridge, `current.json`, and the Broker LaunchAgent inside the install lock as a compensatable transaction. Mac builds require an explicitly configured, fixed project signing identity. Missing, unavailable or ad-hoc identities are rejected before building. Nested code is signed individually from the inside out, preserving identifiers and required entitlements, followed by deep strict verification. Compile-only checks neither sign code nor produce delivery candidates.

## Missing-Package Recovery and the Downloader

Starting with framework 0.2.9, authors embed the new framework and release their add-on once. Later components can update independently while they support the promised systems, interfaces and features. An original 0.2.8 add-on can continue using its installed CEF 150 when run on its own. After the download service switches to CEF 154, a fresh installation needs an updated add-on embedding framework 0.2.9 or later. If only 0.2.8 is installed, update the add-on first. When compatible old and new add-ons are both enabled, the elected newer framework can serve both through the same active CEF 154 runtime.

Add-ons share one installed component. Repair protects the existing installation even if the current add-on cannot start it. If the active pointer is missing or damaged, this check covers every recognized installation the transaction would remove. A compatible ZIP matching the SHA-256 recorded at installation can repair the component even if its release record is damaged. For any other ZIP, the installer checks the installed release number against the identity card and requires a newer compatible release. Early packages retain their original repair behavior when both the release file and its identity-card entry are absent. If the record and card disagree, the installer keeps the existing installation and asks for the original ZIP or help from the maintainer. The update prompt, installer and update confirmation also check this record. An unverifiable version cannot make an older release appear newer. Update an older add-on if it requires a lower release.

If the download source changes after an online repair fails to obtain the package or rejects it as incompatible before switching, Blender asks the user to select again. Downloading from the new source requires confirmation. Jobs reuse locally recoverable material while the original package remains eligible. A switch already in progress resumes its original transaction.

A Windows repair started in Blender keeps the original installation until the new process starts, renders a frame and completes a page message round trip. A failed start or interruption before confirmation restores the old component and its original pointer, including a missing or damaged pointer. Standalone offline installers install files only. If a first installation stops before writing `current.json`, rerun the same offline kit. The installer compares the leftover component tree with the source package. Unexpected files block the retry and are preserved. When replacing a completed installation, the script checks the release of every component it will remove and requires a higher release for numbered installations. Blender can repair the same release with the original ZIP when it has the installation receipt. For components installed by a standalone script, use a newer release or contact the maintainer.

Online and offline jobs retain their first selected artifact across retries. A resumed legacy repair still requires the exact runtime requested by the original plug-in. When a local ZIP changes, choosing a file again in Blender starts a new offline job. If a CLI repair fails before switching components, users can confirm another source or file. If the selection was rejected, they can also replace the ZIP at the same path and confirm again. Before confirming an update, Blender verifies the running process, opens a temporary local page and checks a fresh frame and a scoped message round trip. Users can cancel while waiting for a drawable area. Failure before confirmation permits rollback. Failure during confirmed cleanup retries cleanup. Separate installations have separate CEF cache directories.

macOS and Windows share one V3 download manifest. The download card and CLI installer read it from the same default source and select a runtime compatible with the current platform and framework. If the manifest is missing or contains no compatible package, the installer reports that the runtime is unavailable.

Missing-package recovery is owned by the single controller in `runtime_downloader/`. `backend/runtime_downloader/` provides Blender environment facts, the GPU card, and the ZIP picker; `host/runtime_downloader.py` composes window ledgers, sessions, provider, the runtime gateway, and Backend capabilities, and hooks into the existing activation, draw loop, timers, event operators, and lifecycle. Backend never depends back on Host.

The missing-package download card only appears when a valid plugin binding exists and lightweight checks confirm the runtime package can be repaired by reinstall. It prefers the currently drawable area, avoiding toolbars and sidebars at the actual UI scale. Drawing and hit testing share the same offset, and areas with insufficient space after excluding sidebars are not selected. When the UI is not ready or the area is invalid, the existing draw loop defers positioning or moves to another valid area. Closing the card suppresses the current prompt, while a later file-load, helper-start, or window-open event that newly confirms a package incident may show it again. Showing the missing-package card never touches the network. Only after the user clicks download does it read the stable HTTPS manifest and precisely select the single ZIP by platform, architecture and runtime protocol, and bridge ABI; the local ZIP entry is fully offline but uses the same ZIP structure, identity, extraction, deep verification, and install transaction. When a usable public runtime package and a valid plugin binding exist and Blender allows networking, short-lived background manifest checks apply to online, local ZIP, and source-development installations alike. Missing, malformed, or compatibility-mismatched provenance does not suppress checks. Runtime components have an independent `X.Y.Z` release version; framework changes do not automatically change it. The packaged `nexus_runtime_release.json` is covered by existing integrity checks and remains available after both online and local ZIP installation, without changing the truthful installation source. Known versions only offer a newer compatible component release; installation rechecks this under the lock and rejects downgrades or different packages carrying the same version. Online provenance requires increasing revisions within the same exact build series. The card shows the installed component version, available component version, download size, Later, and Download & Update. Historical packages without release metadata display Not recorded and offer a compatible installation without claiming it is newer. Identical ZIPs are not offered again. Provenance remains truthful: local or unknown installations are not assigned invented online revisions. Checks never download or install automatically. User confirmation uses the same compatible-update transaction; successful runtime startup confirmation removes the old package, and failure restores it. Network, hashing, extraction, and installation all run in an independent Python worker process; the main process only polls status through atomic job files and coordinates helper, frame broker, and runtime package occupancy before installation.

Jobs support pause, Range resume, and interrupted recovery. A read-only public-version inventory runs before download or extraction and again under the install lock. Unknown entries or added files block mutation and provide their location; a directory-name prefix alone never authorizes deletion. A directory substituted for a record file is also unknown. Before deletion, verified relative paths and file kinds are temporarily captured in public staging. Recovery can therefore finish the original scope even if deletion already removed its identity or signature inventory. Added paths or changed kinds block deletion. After complete removal, the containing directory is flushed and this temporary evidence is retired; no permanent index is retained. Original transactions take priority over fresh manifests or ZIPs: available local material finishes the original request with its original target and provenance offline. Insufficient material, conflicting identity, or outstanding real startup confirmation stops recovery instead of completing another request as the original one.

The coordinator holds the public transaction lock from service shutdown through worker installation, real startup confirmation, and cleanup. The short install lock only protects disk mutations. Recovery checks all known worker locks first; parent exit does not prove child exit. Paused downloads do not hold the public transaction lock, and a new install attempt clears the previous service-start failure display. Record retirement and worker entry share a short lifecycle lock; a late worker cannot recreate a retired record.

A competing instance re-deep-verifies current after acquiring the lock; reuse still hands off to normal parent startup and job completion. A repair that reuses worker-verified current completes after its actual startup identity is checked; without a switch it needs no new update transaction. Restart recovery still requires the original installed copy. If the installed component does not match an older plug-in’s exact repair requirement and the job has not switched components, the framework saves the failure and releases the transaction lock. Other Blender instances can read the same result and accept a newly selected package. While startup confirmation is pending, selecting the same package in another instance reports that the installation is busy and preserves the original job. If the command-line installer exits, it can resume the original selection.

Before recovering an unconfirmed transaction on either platform, stop this process's idle warmup runtime; active sessions or other users keep recovery waiting instead of forcing rollback. Windows usage leases cannot substitute for the startup handshake. Pre-confirmation failure can roll back, but requires an explicit retry with the original job, target, and provenance; a usable restored component alone cannot complete the job. Cleanup failure after confirmation only retries cleanup, never restores a partially removed old package. If component cleanup finished before job retirement, recovery checks the original prepared record, exact installed copy and provenance before retiring only the job. Another installation of the same ZIP cannot stand in for that job.

The artifact lock covers online ZIP verification through extraction reads. Cache cleanup acquires the same lock per artifact, deletes only recognized download material, and preserves lock files and carrier directories. Busy material refuses cleanup without touching other runtime caches. A 416 response inconsistent with the checkpoint, an invalid segment range or length, or a conflicting ETag or modification date during resume discards only that artifact’s checkpoint and allows one full restart with final hash verification. A rejected full request ends the attempt. Candidate files and directories are flushed before critical commits. Small records use atomic replacement with bounded Windows transient-conflict retries, without claiming hardware power-loss guarantees.

An optional failure record bound to job sequence and stage supplements existing error categories without changing strict request, state, or transaction formats or becoming recovery authority. The card offers cause-specific guidance, opening the location, and copying redacted details. Ordinary network failures do not recommend clearing cache. URL credentials and query parameters are removed from failure details.

The coordinator lock only constrains installers that understand it, which excludes already distributed legacy copies. Provider selection and cross-copy contracts remain intact. Maintenance involving legacy installers requires closing other Blender sessions, stopping leftover installer workers, and serial execution. New-lock tests do not prove arbitrary old/new installers can safely install concurrently.

The versioned manifest uses schema 3 with nullable `runtime_release_version` for already distributed historical packages; every acceptable non-negative integer must not exceed the signed 64-bit limit, each compatibility stream's new artifact must increment a positive-integer `runtime_revision`, the same revision must never change artifact identity or SHA-256, and a lower revision must never overwrite a higher one; artifact IDs, download URLs, SHA-256s, and compatibility keys must all be unique within the whole manifest. SHA-256 owns content identity and integrity; `runtime_revision` only owns publish order; the plugin release version and Git commit only serve provenance tracing. `origin.json` records the installed revision of the online source; old online sources are read as revision `0`, and when the same ZIP first appears in the versioned manifest, only the source metadata is lifted — no re-download. The installer and publisher use `v3/current.json` for both platforms. A missing manifest is reported to the user. Historical formats remain readable from explicitly configured sources.

Runtime ZIP construction and distribution are described under [Packaging Boundary](#packaging-boundary). The downloader consumes manifests and built packages; it does not select CEF versions, build, or upload artifacts.

The formal missing-package path only expresses states:

- `missing`
- `incompatible`
- `platform_mismatch`
- `corrupt`
- `download_required`
- `upgrade_required`
- `runtime_data_path_error`

These states are decided by the public runtime package `current.json`, the runtime package identity card, and availability aggregation. Without a usable runtime package, the lightweight probe returns blockers such as `runtime_package_missing`; when helper warmup fails to start, it records that the helper is not running plus the failure message and may wake the recovery card. Neither probing nor warmup ever touches the network automatically; missing-package download only creates an online job after the user confirms on the download card, and update discovery for any existing usable runtime package only starts a short-lived manifest check, regardless of installation source. No network connection or networking disabled in Blender leaves the existing runtime usable. Local ZIP installation itself remains fully offline; subsequent use can check for updates when networking is allowed.

## Command-Line Install Entry

`python -m nexus_web.runtime_downloader install` is the public install entry for add-on authors and AI tools, installing the runtime without starting Blender:

- `--online [--manifest-url URL]` installs online (the default is the release manifest URL); `--zip /abs/path.zip` installs fully offline from a local ZIP. Exactly one of them is required.
- `--yes` skips the interactive confirmation (for callers that already have user consent); `--json` keeps stdout limited to one machine-readable final JSON result. Without `--yes`, `--json` writes the confirmation prompt to stderr (normal mode writes it to stdout), and pressing `Ctrl+C` or reaching EOF at the confirmation prompt returns cancelled (exit code 1, `code: "cancelled"`).
- The entry only creates the job and allows it immediately; the existing standalone worker process performs download, verification, extraction, the install transaction, and in-use detection. When the current package is already usable, the REPAIR semantics skip the install and succeed directly.
- Success is never reported without verification: the worker error code, the `current.json` pointer, and the ready sentinel must all agree, and transaction and temporary cleanup must be complete. A runtime in use by Blender is refused through the existing `in_use` detection.
- Required JSON fields are `ok`, `code`, and `message`; optional fields `detail` and `package_id` (package identity, not a filesystem path) are included only when present. Argument-parser syntax errors (such as missing a source, passing both `--online` and `--zip`, or unknown flags) exit directly with code 2 and emit no JSON result; post-parse usage errors (such as `--manifest-url` without `--online`, or `--zip` not pointing to an existing absolute file nor matching a resumable local job) exit with code 2 and JSON `code: "usage"`.
- The stage where a failure happens can change the exit code for the same `code`, and local ZIP checks (incompatible package or ZIP changed during verification/extraction) can also return exit code 10. All 13 JSON reason codes and exit codes:

| Exit code | JSON reason code (`code`) | Stage and conditions |
| --- | --- | --- |
| `0` | `ok` | Installation succeeded and passed final verification, or the existing runtime is already usable. |
| `1` | `cancelled` | User declined confirmation, reached EOF, or pressed `Ctrl+C` during either confirmation or installation wait (interrupting an active install lets the worker finish safely). |
| `2` | `usage` (or no JSON) | Argument-parser syntax errors exit 2 with no JSON result; post-parse usage errors return `usage`. |
| `10` | `network`, `invalid_manifest`, `incompatible`, `no_package`, `target_changed` | Online access disallowed or download failed (`network`), invalid manifest (`invalid_manifest`), no package for this platform (`no_package`), or package incompatibility (`incompatible`) / target change (`target_changed`) during either online or local preparation. |
| `11` | `invalid_package` | Package validation or extraction found an invalid or corrupted archive. |
| `12` | `in_use` | The runtime component is currently in use by another Blender instance. |
| `13` | `install_failed`, `busy` | Unsupported platform, insufficient disk space, unwritable or occupied job storage, install transaction failure, unexpected worker exit, or incomplete post-install cleanup returns `install_failed`; an existing active installation job returns `busy`. |
| `14` | `start_failed`, `incompatible`, `invalid_package` | Post-install verification failed: pointer or ready sentinel failure returns `start_failed`; post-install identity mismatch against the original repair requirement or unreadable installed identity returns exit code 14 with `incompatible` or `invalid_package`. |

- Job-storage failures, including an unwritable job directory or a file occupying it or an ancestor, return `install_failed` and exit code 13. With `--json --yes`, stdout still contains one final JSON result and details use the existing redaction rules.
- The entry shares transactions and error codes with the download card but only promises file installation, never Blender startup confirmation. Outstanding startup-confirmed jobs must return to their original Blender workflow. It has no pause/resume interaction and no compatible-update channel (those belong to the card).

## Native Bridge

The native bridge is held by `native/` and `runtime/session/surface/native_bridge.py`. Python only loads the bridge once, starts slots, draws slots, stops slots, and shuts down the bridge through `SurfaceBridgeCoordinator`.

The bridge bundle root directories are:

- macOS arm64: `nexus_web/bundles/macos/arm64/`
- Windows x64: `nexus_web/bundles/windows/x64/`

Each platform must have a `bridge.json`. The manifest allows `placeholder` or `ready`:

- `placeholder` must not declare an ABI or SHA-256.
- `ready` must declare the platform-matching bridge filename, ABI, and a 64-digit hex SHA-256.

The runtime loader validates the manifest, that paths do not escape the bundle, library existence, library loadability, required C symbol presence, ABI match, ctypes struct size match, and `max_slots > 0`. The loader never reads the bridge binary to compute a hash on runtime hot paths.

`slot_stop` and `shutdown` of macOS ABI 6 and Windows ABI 10 all return `complete`, `pending`, or `terminal`: ordinary unfinished fences are advanced by the unified lifecycle coordinator on later main threads with valid GPU contexts; Python only releases the physical slot after `complete`, and terminal states such as device loss isolate the slot and report explicitly. Windows ABI 10 additionally provides a Web cursor lease held per top-level window; window destruction or bridge shutdown releases the native subclass, avoiding handle and window-procedure residue across lifecycles.

Both platform bridges also expose atomic reads of independent terminal records. The shared upstream layout and runtime protocol are checked together; an old bridge cannot be mixed with the new record layout. Retention and acknowledgement after cleanup are described in the [communication protocol](protocol.md#upstream-channel).

## Draw Loop

Visible window drawing is driven by the host draw loop:

- the draw handler only draws active window records of the current Area.
- when drawing, it calls `draw_visible_sessions(session_ids=...)` through the runtime.
- the backend sets alpha blend during drawing and restores the GPU state after the callback ends.
- the timer periodically pumps WebUI helper events and syncs Area disappearance, terminal sessions, and idle draw loops.
- a drawable new frame or a pumped message requests the corresponding Area redraw; a native draw failure only enters the diagnostic/recovery path and never drives high-frequency redraw.

Adjacent state readers share a successful helper synchronization for four milliseconds, and reentrant reads during synchronization do not start another scan. A failed synchronization immediately invalidates the previous reuse window, so the next query checks again. Draw preparation passes that same synchronization to lifecycle advancement rather than scanning twice. Pending creation, teardown and retained page faults still force refreshes; independent lifecycle timers and explicit close retain their required checks. The native per-slot page-fault reading interface remains unchanged; this layer only removes duplicate initiations.

A native bridge draw paints the current slot's latest frame per session rect. Only a successfully drawn fresh frame whose actual width and height exactly match the CEF frame size for the current CSS viewport and scale satisfies the frame wait. Once the page context is also ready, the session goes from `waiting_first_frame` to `running` and writes a timing summary. Frame sizing uses the control protocol's scale precision and Chromium's single-precision multiplication followed by rounding up. It can differ by one pixel from the Host's rounded drawing rectangle; no size tolerance is accepted. A change to the CSS viewport size, target pixel size or scale invalidates readiness from a previously received frame; changing position alone does not.

First-frame waiting has a watchdog: when waiting exceeds about `8s` and the failure is not an immediate-terminal kind, it tries rebuilding the helper surface once; when there is still no qualifying first frame after the rebuild, the session is marked as an error. Cached images or newly received frames of the old size may remain visible during the wait, but drawing them successfully neither bypasses the deadline nor resets its start time or the rebuild allowance.

During a rebuild, the Host keeps requesting the draw context needed to retire the old physical generation even while the logical window remains registered and no frames arrive. The replacement surface starts only after cleanup; rebuilding must not depend on mouse activity or new frames from other windows.

## Platform Boundary

The currently formally supported platforms are:

- macOS arm64
- Windows x64

Other platforms return unsupported and never attempt to start a helper.

Current macOS path:

- the runtime package is a `.app`.
- the helper obtains an IOSurface through a CEF offscreen surface and sends it to the host through the Mach port resolved by the frame broker.
- the host-side native bridge owns slot receiving, IOSurface import, and draw.
- file / mmap / float / iosurface_info / stats are not part of the formal macOS frame transport path.
- the render policy distinguishes the alpha policy of pre-Blender-5 Metal backends.

Current Windows path:

- the runtime package is the `nexus_web_ui_runtime/` directory with `NexusWebUIRuntime.exe`.
- the helper publishes HMAC-authenticated frame descriptors and Helper-process source-handle tokens to the host via Windows frame shared memory `v2`; formal descriptors never publish host handles or named shared-texture fallback fields.
- the token binds the Helper PID, process creation time, session, host PID, texture generation, ring slot, token sequence, and the Helper source handle value. After validating the process identity, the host claims atomically as `OFFERED -> CLAIMED`, then duplicates the handle from the Helper process and publishes `CONSUMED` after the duplication attempt ends; the Helper only revokes an unclaimed offer and never guesses the ownership of a claimed handle.
- the native bridge ABI is currently Windows x64 `10`, macOS arm64 `6`.
- the Windows native bridge picks the Vulkan or OpenGL import path per Blender's current GPU backend. Both paths keep the host-side generation source handle; a new ring or a new target texture must be fully constructed first, and on failure the old usable generation / target texture is kept.
- The Vulkan path borrows Blender's device, queue, and queue mutex without taking over their lifecycle; external image / memory import is owned by a C++ RAII transaction, and queue submit holds the lock and isolates exceptions within the same C++ call. The OpenGL path treats the GL context, HDC, and pixel format as part of the resource identity, keeping the `EXT_memory_object -> NV_DX_interop` routing order, the AMD unregister workaround, and keyed-mutex ownership semantics; a wrong context never deletes GL objects of the old context.
- Vulkan cached frames and import-failure fallbacks only draw healthy committed textures on the current logical device; source-token terminal states, device lost, unknown device lifecycles, unknown fence states, and slot retiring all fail closed. Only `VK_NOT_READY` means copy work is still pending; device lost retires in-flight work and, when the parent device is still callable, releases the bridge's own child objects while continuing to clean up Win32, mapping, HMAC, and other independent resources.
- Before a D3D11 texture's first import, external image capability is queried with format, tiling, usage, extent, and handle type homologous to `VkImageCreateInfo`; every NT handle must obtain a non-zero Win32 memory type intersecting the image requirements. Normal logical-device recreation without proof of an ordered old-device teardown is a fail-closed boundary and is not declared a supported path.
- the bridge must configure the current Blender internal symbols when truly loading.
- The Windows native frame channel uses the matching runtime component required by [communication layering](protocol.md#layering), frame shared memory `v2`, and ABI `10`. The runtime component and bridge DLL must each have build provenance matching their actual artifacts and satisfy the same native contracts; framework-only changes do not rewrite their original build commits. Shared memory `v1` is not accepted. `bridge.json` must be `ready`; a `placeholder` disables the entire Windows native bridge.

Windows symbol configuration never guesses by Blender's display version. It reads the current `blender.exe`'s PDB GUID / Age, prefers the trusted user cache, and falls back to background extraction by the pure-Zig symbol extractor with results written into the cache, yielding 20 function RVAs, 8 field offsets, and 9 internal constants. Constants must come from extractor output; when missing, fail closed.

The extractor build identifier is `zig-v3`. Texture fields are inferred from the actual signature, parameter provenance and store width, cross-checked against the base-format getter. The color enum comes from the named data table's `RGBA8` value. The shader index follows the parameter's actual call chain and range-checked indexed table. These strategies require unique candidates and complete semantic evidence; unknown signatures, code or tables fail explicitly, without version-specific values or guessed adjacent table starts. Zig tests link the same pinned Zydis as production.

Older-build caches are not reused. Ordinary cache hits do not require the PDB to remain present. A forced reread invalidates only the current identity's memory result and disk cache; ordinary probes join the same task, and failure never restores the old READY result. Automatic and manual requests for the same effective inputs do not start duplicate work. A superseded task cannot overwrite the selected result or cache. After initial background preparation, a window can open again in the same Blender process. Updating framework files or the bridge on disk still requires restarting Blender; hot updates are unsupported.

An extraction fix requires updating the add-on's embedded framework and extractor. Updating the public runtime component does not replace an older add-on's extractor. Every newly supported Blender release still needs minimal real-application confirmation; future internal layouts are not guaranteed.

A loaded Windows bridge caches the symbol identity, target set, and required set hash. When the current Blender identity or symbol set mismatches, the visible lifecycle marks the related visible sessions stale, cleans up helper surfaces / native slots / draw diagnostics, and shuts down the outdated bridge. No new visible slot may be allocated or started before the old bridge's whole-bridge shutdown reaches `complete`.

The Windows maintainer installer accepts `--prepare-only --run-root <candidate-cache-directory> --blender <absolute-executable>` to build and validate without activation. Existing bridge and resolver artifacts are reused only when their input proofs remain valid, preserving the original proofs. `--resolver-source` can select a formal resolver candidate with an adjacent `build_proof.json`. Finalize bundled native artifacts and generate the framework identity before runtime activation, so the installer cannot replace a binary after identity generation. `--prepared --run-root <original-candidate-cache-directory>` validates frozen inputs and activates without rebuilding. Combined delivery uses `--activate-to <target-checkout>` and an explicit `--changed-path` for every file. One native transaction covers those framework files, identity, native artifacts and public pointer; old versions are removed only after real Blender confirmation. Resume an interruption through the original candidate entry point with `--recover-windows --activate-to <original-target-checkout>`, rather than starting another transaction.

Installation confirmation explicitly selects Blender and Vulkan/OpenGL, isolates daily configuration and symbol caches, and checks exact loaded paths, the current session's four color pixels, page input acknowledgement, close/reopen, slot release and normal exit. Vulkan cold extraction and cache reuse in a separate process are verified separately. OpenGL does not depend on PDB files. This is maintainer delivery validation, not a daily-startup probe or a substitute for human drag and animation assessment.

## Packaging Boundary

The extension release package is decided by the file-level allowlist in `blender_manifest.toml`. What may enter the package is itemized by the manifest: formal Python, bridge manifests, approved native bridge libraries, the Windows resolver utility, documentation files, and assets.

What must not be brought in through directory-level inclusion:

- root `CEF/`
- helper app / helper build tree
- CEF SDK
- runtime zip
- download cache
- crash dumps
- logs
- PDB / obj / lib / exp / ilk and other debug or build artifacts

`nexus_web/bundles/` by default only holds approved small bridge manifests / libraries. The Windows PDB resolver's deliverables must stay under the manifest allowlist and the `.gitignore` whitelist.

Official examples are provided as source; author-created add-ons and platform runtime components are packaged separately. Maintainers can use `nexus_web/build_scripts/delivery/build_package.py` to produce a test directory containing a verification extension ZIP, the current-platform runtime component, install scripts, and instructions. `--distribution` produces only the runtime delivery directory, omitting the verification extension. Output defaults to the Desktop and can be changed with `--output-root`; both modes share runtime identity validation and installation transactions.

Building or packaging requires a current framework release projection, but an existing component's original framework release need not match it. Runtime component releases are managed independently per platform: packaged metadata and packaging results use that platform's version, and only its version enters its package-material digest. A version bump on the other platform alone does not require repackaging; shared native or package-material changes still require an impact check against each platform's actual inputs. Compatible, unchanged inputs allow discovery, installation, platform verification, delivery and formal reuse to preserve the original ZIP, identity, source snapshot, timestamp and proof. Reuse checks do not modify the artifact. Windows repackaging takes the original framework version from its build proof. A fresh native build transaction must still match its exact frozen source, external inputs and configuration.

Build and maintenance tools share actual dependency rules for native, package-material and verification inputs. External preload scripts and metadata, framework-only Python, the framework release and Git revision do not require recompilation. The script generator is a verification input; consumed protocol and ABI headers, necessary build drivers, flags and toolchains remain native inputs. Generators still reject stale outputs; bridge-only declaration changes do not rebuild the browser. After native inputs change, the old proof cannot establish a build from those new inputs, but remains valid for its original artifact's provenance. Changed licenses or application resources require repackaging as applicable; verifier changes require applicable checks without rewriting the original package or record. Offline delivery standalone installer templates and kit text helpers are not packaged inside online runtime ZIPs and are excluded from runtime package-material inputs; changing them only requires verifying standalone installation and offline delivery for the affected platform, without repackaging or republishing online runtime ZIPs. QA path classification is not the runtime reuse contract.

The actual Windows build boundaries are listed below. Bridge and runtime inputs have separate target digests, scoped by rule version, platform, target and input role:

| Target | Compiled and generated inputs | Flags and external dependencies |
| --- | --- | --- |
| Runtime executable | C++ and headers listed by Windows and common CMake, generated runtime protocol and capacity headers, native contract headers | Build-script and CMake Release, Windows/common-library C++20 and deterministic flags; CEF CMake/headers/wrapper/import library, MSVC, Windows SDK, CMake and Ninja |
| Frame bridge | C/C++ explicitly listed by the bridge build script, common and Windows native headers, generated ABI/layout/symbol headers | C17/C++17, optimization and link flags; MSVC, Windows SDK, Vulkan headers and import library |
| Symbol resolver | Zig sources, build and target generators, resources and icon, Zydis sources and headers | Fixed Windows GNU/x86_64_v2/ReleaseSafe; independently checked Zig executable and lib tree, retaining its existing independent build proof |

The three verified non-build `README.md` files in the common helper, Windows runtime and common native directories are excluded from native inputs but retained in the complete original source snapshot. This is an explicit exclusion, not an extension filter. Release-projection checks and external resource generation checks are verification dependencies. After changing the native selection, old digests still describe the old selection; an existing executable cannot be given a replacement digest. A real new build must produce the matching proof. A bridge manifest's ABI and artifact hash are not complete source provenance; reuse of unchanged targets still requires valid origin and actual-input checks.

Before Windows executable or ZIP reuse, delivery verification and formal confirmation-record reuse, maintenance tools use the target source's existing generators to compare four common runtime-protocol, capacity, ABI and bridge-contract headers. An independent Python process isolates environment import paths and old bytecode caches; it neither reads constants already imported from the main repository nor checks Mac-specific outputs. Transport constants in `cef/page_data.py` affect native inputs through generated output: changed values with stale headers fail first; after regeneration, changed header digests reject the old proof. Non-projected Python behavior in that module does not require recompilation. Ordinary add-on import, startup and offline installation do not require source generators.

Windows maintainer ZIP verification and delivery packaging compare the applicable release's project licenses and notice, Windows third-party notices, DXC license/notices and component inventory byte for byte. Release preparation uses the same check, preventing old materials from receiving a current-material record. Ordinary installation still validates the original package's integrity without repository materials. CEF `LICENSE.txt` and `CREDITS.html` are external package materials, not compiler inputs. Windows packaging and ZIP verification with an explicitly supplied `cef_root` also compare the selected external sources; changes require repackaging while preserving unchanged executables and original proofs. Without an external source, verification establishes only the packaged CEF materials' own validity. The confirmation record's repository-material digest does not cover external CEF legal sources, infer that they are unchanged, guess their location or require ordinary installers to hold a CEF SDK.

Windows build-proof schema 3 preserves the original framework release and source manifest, and separately binds native inputs, external inputs, CEF identity, configuration, bootstrap executable and runtime DLL hashes, build time and immutable build ID. Missing fields in older formats cannot imply compatibility. Windows maintainer packaging, deep ZIP verification and delivery check current native source inputs. Installation checks platform, architecture, CEF/Chromium, protocol, ABI, integrity and consistency between original proof and identity. Startup reads lightweight identities without hashing native or CEF payloads. Build and reuse verification also check the actual toolchain and external inputs, retaining or renewing applicable real-runtime evidence.

Mac maintainer builds check generated files in a fresh interpreter reading the target checkout, then freeze native, package-material and verification inputs together with the selected toolchain, macOS SDK and CEF SDK. Unrecorded compiler environment overrides are rejected; inputs must remain unchanged through the build. Cache reuse checks the complete application, symlinks, executable permissions and the source and CEF locations actually bound to the build directory. The existing CMake flow refreshes configuration and icons without rewriting valid native-build provenance. The Mac runtime source README is not a compilation input and remains in the complete source tree. The no-install path assembles the frame broker, legal files, original identity and build proofs in a separate candidate directory before signing and verification. It changes neither the public pointer nor daily services. Runtime executables, the broker and the bridge require proofs emitted by their actual builds; missing proofs require rebuilding rather than retrofitting provenance. The native proof binds frozen source, native and external inputs, configuration, original framework version, build time and whole-file hashes before signing. The assembly proof references the native build ID, original bridge proof, package materials, verification inputs and fixed signing certificate. Both proofs enter the app before its final signature seals them; whole-file and ZIP hashes after signing stay outside the app, without stripping or parsing Mach-O signatures. Material changes reassemble and sign while preserving native proofs; framework upgrades preserve original provenance and time. Ordinary installation and offline verification require only packaged proofs and system signature verification, without a checkout, private records, network or private key. Maintainer reuse additionally checks current native, toolchain, SDK and material inputs; verifier changes require revalidation only. Package validation does not replace actual-launch acceptance.

A portable `bridge.build-proof.json` accompanies each rebuilt bridge and manifest in the framework file allowlist and content identity. Mac delivery preserves the original build proof and binds the final signed file through a delivery digest; it never rewrites the pre-signing hash. Windows records actual source and compiler provenance. The runtime package retains its historical bridge proof as assembly provenance, without requiring it to match today's framework bridge. Reader-only implementation changes affect only bridge inputs; shared layout and state headers still affect both targets. Bridge-only compile checks do not build the frame broker, which belongs to runtime verification. Newly unclassified native dependencies conservatively affect the runtime rather than being silently excluded.

Maintainers prepare complete source, generated files, bridge artifacts, proofs and framework identity in a candidate checkout. Before replacing any active file, delivery snapshots the exact affected set, including originally absent files. With related processes closed, files are replaced individually and identity is written last. Unconfirmed updates restore the complete prior state; confirmed updates resume cleanup only. Loading refuses unfinished maintenance; isolated confirmation may load only after the complete set has passed validation. Independent bridge delivery uses this same file recovery flow without selecting, signing or publishing a public runtime package.

Both Mac and Windows deliver independent bridge updates through `install_local_runtime.py --framework-source <candidate> --changed-path <changed-path>`, registering every changed path; `--recover-framework` recovers an unfinished delivery. Windows confirmation starts an isolated Blender and verifies the actual candidate bridge, selected runtime and first frame before clearing recovery data. Advancing Git history does not prevent restoration of the complete previous version registered in the recovery record. Its files and identity must still match exactly, while new candidates retain normal content and history checks.

The macOS packager accepts an already signed Release component and preserves its original build identity. Source identity must include the actual frozen-content digest, allowing precisely identified uncommitted source while rejecting unknown origins. It verifies signatures before packaging and after temporary extraction and checks the actual certificate against the packaged record. Packaging and installation neither rewrite the sealed app nor access the signing private key. Both platforms atomically create local ZIPs only after verification. Default names contain source identity or build ID; publishing different content within a compatibility stream requires a new artifact identity, URL, hash and increasing revision. A new stream starts at revision 1. Component versions follow their independent release rules and do not automatically increase for framework upgrades or repackaging.

Mac installation preserves the sealed application: copies and moves never replace its broker, rewrite identity, or re-sign it; origin records stay outside the application. A local ZIP's system download marker propagates to extracted and nested applications; subsequent copies preserve each application's original marker as well, retaining system checks through extraction and copying. Ordinary ZIP installation replaces only a compatible runtime component, never the plug-in bridge. Command-line offline installation retains its existing transaction and completion conditions without a window or first-frame requirement. In-Blender installation and updates retain the startup handshake and compare the reported executable and the actual executable file reported by the kernel. A Chromium signing clone must hard-link the program selected by the pointer; a separate copy with identical contents is rejected.

Mac maintainer delivery reuses the downloader's durable update transaction and additionally snapshots the original bridge, bridge manifest, service configuration, and loaded state. After switching, it acquires an existing package occupancy lease under the install lock before releasing that lock, preventing other instances from mistaking live confirmation for an interrupted update. It uses an isolated Blender to verify a first frame and the actual runtime, loaded bridge, and on-demand broker paths before durably confirming and removing the old version. Failure or interruption before confirmation restores the original pointer, program, bridge, and service state after occupancy checks, including an originally missing or malformed pointer. Restoration is durably recorded before failed candidates and rollback data are removed; interrupted cleanup resumes without rewriting the original pointer. Restoring an old environment does not establish compatibility. Cleanup failure after durable confirmation retains the new version and recovery marker, reports the remaining cleanup-object count, and retries cleanup later without rollback or a claim of complete installation. Explicit-directory output copies only to a fresh directory and never restarts the daily service.

Mac builds use a fixed project signing identity and strict integrity checks. Current distribution uses local signing and user approval without requiring the purchase of an Apple developer certificate; a local certificate provides neither Apple notarization nor automatic trust on other computers. Builds never purchase or select another application's certificate or perform notarization automatically. Installation preserves system download quarantine attributes and never changes system security settings. After verifying the source, users personally follow the [first-time approval instructions](https://nexusui.studio/articles/guide-runtime.html?lang=en#online) to allow the specific component, then return to the open Blender download card and click Retry. When initial startup fails and the installed copy carries a download marker, the in-Blender installer retains that same unconfirmed copy and the existing rollback materials without repeated automatic starts. Only an explicit user retry and verification of the actual process identity complete installation and cleanup. Open Location reveals the directory containing the pending component. If a retry still fails and macOS continues to reject that copy, the same installation waits for the user to complete system authentication. Other startup failures, card closure or normal exit restore the previous state. Occupancy or recovery failure retains the transaction and reports an error. Interrupted cleanup after durable confirmation retains that successful result and finishes cleanup without reinstalling. Job completion is persisted before deleting temporary records so interrupted deletion only needs cleanup. Interruption before confirmation uses existing transaction recovery. Waiting for approval is never reported as success. Integrity verification, user approval and actual execution are separate acceptance steps: use a real downloaded package, preserve its quarantine attributes, and verify the actual program, bridge and rendered frame after approval. A successful local build or offline installation does not replace this check. Updates may require approval again; managed Macs may prohibit approval, and the project does not bypass that policy.

Windows uses the pinned SDK’s unmodified `bootstrap.exe`, renamed to `NexusWebUIRuntime.exe`, to load the adjacent `NexusWebUIRuntime.dll`. Browser and child processes use the same executable and require the official sandbox context; there is no separate subprocess path or unsandboxed fallback. Children enter CEF before browser-owned file or inherited-handle operations. The build proof binds both executable and DLL hashes. Build and installation grant CEF restricted app containers read/execute access only to the runtime payload directory, not user configuration, scenes or credentials. Installation recovery applies the same preparation before ready markers and pointer activation; failure follows the existing recovery transaction. CEF restricts system access according to process type; this does not replace framework resource isolation or sandbox plugin Python code.

Windows runtime components do not require a code-signing certificate by default. The system may warn about unknown or low-reputation downloads, and application control or organizational policy may prohibit execution; installers preserve these restrictions. Changes to Windows native code, protocol, ABI, or build and packaging inputs require corresponding artifacts to be built and verified on Windows. Documentation-only changes or changes that do not affect those artifacts need no rebuild.

Windows installation directories, download caches, persisted jobs and local ZIP inputs use extended-length filesystem paths consistently, so Blender and standalone installers address the same files. Recovery also recognizes ordinary absolute paths in older records without changing their location or provenance. Package data paths may exceed the traditional limit, but the current CEF component still limits its executable location: before further switching or cleanup, both new installation and recovery of older jobs check that the final executable path, including its filesystem namespace prefix, is shorter than 260 UTF-16 code units. An excessive location produces an explicit error and preserves the existing components and recovery records instead of reporting an unlaunchable installation as successful. No system long-path policy is changed.

A Windows update is only confirmed complete when the active pointer, the target ZIP source, the Helper handshake, and the actual launch path all match the target runtime package. The confirmation phase cleans up inactive versions; when cleanup fails, a recoverable marker is kept and the installation status remains incomplete. The internal status panel shows the active package, artifact and ZIP digests, the WebUI version, source and build times, and the Helper PID and actual launch path; these are diagnostic facts and never change the runtime package compatibility boundary.

The verification extension ZIP embeds no helper app, runtime zip, test/distribution directories, or install scripts; the certificate-free runtime package directory does not contain that acceptance extension either.

Changes to native source, launch protocol, bridge ABI or actual compiler inputs require rebuilding the affected programs. Package-material changes require repackaging as applicable; verifier-only changes require the corresponding checks. The current-host native compile verification in `full` is only a first-stage temporary compile: macOS outputs to `.cache/native_compile/macos/` and Windows to `.cache/native_compile/windows/` — it installs no helper, replaces no formal bundle or resolver tool, starts neither Blender nor helpers, and verifies no real GPU / Vulkan drawing.

Platform packaging entries build and verify runtime ZIPs. The macOS entry excludes resource forks, AppleDouble, and Finder metadata, then uses the product extraction path to check signatures, legal files, source identity, and SHA-256; the downloader rejects these metadata files too. The Windows entry uses the same product extraction path to verify the complete file set, individual hashes, and build attestation. Both platforms atomically publish only verified local ZIPs and remove failed temporary candidates.

The manifest transition validator checks compatibility streams and revisions: new streams begin at `1`, existing streams remain unchanged or advance, and existing streams are preserved by default. Test sources can explicitly allow stream removal. Formal releases retire only the 0.x streams excluded by the support policy above, switching after both platform candidates are ready. Later 1.x retains supported older streams. If this requires more than two packages on the company download service, publication stops until the support and distribution arrangements are confirmed. Release records preserve revision history even for retired streams; returning to a stream must not reset its revision, and a package's build version does not determine its support status. Packaging and validation entries operate on local files and do not upload or modify remote manifests.

## Source and Build Materials

Runtime components and project-owned compiled files shipped with the framework must correspond to exact source and necessary build materials. The main controlled-source entry points follow; a binary download URL or framework release number alone does not prove correspondence.

ACGGIT licenses its own code in new runtime packages solely under Apache-2.0. The first packages with this notice are macOS 0.2.16 and Windows 0.2.14. Previously distributed versions keep their original notices, including the dual license in macOS 0.2.14. CEF, Chromium and other third-party materials retain their own licenses.

Standalone runtime releases from macOS 0.2.17 and Windows 0.2.15 contain the exact third-party FFmpeg source, CEF patches and build instructions in their licenses directory. Company storage distributes the verified runtime binaries and their shared installer manifest. The [project repository](https://github.com/AIGODLIKE/NexusUIWeb) contains the framework source and its build instructions.

Retain the original notices, matching sources and build records for earlier recipients. Windows 0.2.12 corresponds to framework 0.2.2. macOS 0.2.13 and Windows 0.2.11 correspond to framework 0.2.1. macOS 0.2.14 has its own matching source archive.

When only source notices change, preserve the original build source identity, build time and Windows build proof; do not rewrite them as the release tag or a new Git commit. Prepare candidates separately from the active runtime. On macOS, update the notice in a staging copy, preserve the existing signing configuration, re-sign and deeply validate it through the [macOS packager](../../nexus_web/cef/packaging/macos/README.md). On Windows, use the [Windows packager](../../nexus_web/cef/packaging/windows/README.md) with `--no-update-helper-dir` to refresh the candidate's file hashes and check the build proof without changing the input directory. Compare the original and candidate packages to confirm that only the notice and required signatures or file hashes changed; existing native and in-application acceptance remains applicable to the unchanged program.

Local packaging neither activates the candidate nor updates online downloads. Publishing the new ZIP into an existing compatibility stream requires a new immutable file identity and an incremented runtime revision; a new stream starts at revision `1`. Perform publication separately after the required candidate checks and release authorization.

| Deliverable | Editable source and build basis |
| --- | --- |
| Mac runtime, frame broker and bridge | `nexus_web/cef/helper_src/macos/`, `helper_src/common/`, `nexus_web/native/src/macos/` and shared headers; `build_helper.py`, `build_frame_broker.py` and `build_native.py` under `nexus_web/build_scripts/macos/`, with CMake configuration and shared build modules. The bridge uses a stable `@rpath` identifier rather than a local output path |
| Windows runtime and bridge | `nexus_web/cef/helper_src/windows/`, `helper_src/common/`, `nexus_web/native/src/windows/` and shared headers; `Build-NexusWebUIRuntime.ps1`, `Build-WindowsBridgeMinimal.ps1`, CMake configuration and build-attestation modules under `nexus_web/build_scripts/windows/` |
| Windows symbol resolver | `nexus_web/native/symbols/blender_pdb_resolver/zig/`; its `toolchain.json` pins Zig and Zydis/Zycore sources and hashes. Preserve their source, licenses and `nexus_web/build_scripts/windows/zig_resolver_build.py` |
| Example web output | Each example's page source, actual build configuration, npm manifest and lockfile, and original assets; examples requiring builds use `examples/build_web_demos.py`, with component notices accompanying their web output |
| Website materials and Skill in the GitHub repository | Keep the introduction, offline manual, assets, `website/tools/` and matching template and public definition inputs for generated material. Keep the entire Skill with licenses, scripts, references and templates. |

Both platforms pin GodwinMix CEF 154.0.34 with Chromium 154.0.8037.98. Select the arm64 minimal SDK on Mac and the x64 minimal SDK on Windows. Verify the platform-specific SHA-256 in `nexus_web/cef/cef_version.toml` and build the Nexus helper with the matching headers. Mac uses C++20 and targets macOS 13. The toolchain used for this build is Xcode 27.2 with the macOS 27.2 SDK. [GodwinMix release](https://github.com/psmux/godwinmix-cef/releases/tag/cef-154.0.34) · [CEF compatibility record](https://github.com/chromiumembedded/cef/blob/14c5a089e8452874cb1a556dc3fde26ed2d87723/CHROMIUM_BUILD_COMPATIBILITY.txt) · [Package materials](../../nexus_web/cef/packaging/licenses/README.md)

Check each final runtime's identity and build attestation and each project-owned bridge's actual hash and build origin. The build-source commit may differ from the final framework commit containing generated identity, but both must be traceable. Keep the exact required upstream materials in the binary package. Preserve third-party licenses and the grants of historical versions.

## Maintainer Compile Setup

Prepare Python 3.11 and the repository environment through [base development setup](gate.md#first-time-development-setup); other source-check dependencies are needed when running the gate. Add the tools below only when modifying or verifying native code for the current platform. Documentation or pure framework changes do not by themselves require rebuilding runtime components. Run all commands from the repository root. These compile checks produce temporary artifacts without installing or replacing user-level shared runtime components.

For the Mac compile check and for Windows runtime packaging, copy the three matching source archives (`cef-*.tar.gz`, `ffmpeg-*.tar.gz`, and `godwinmix-build-*.tar.gz`) into `CEF/upstream/` at the repository root. Keep their original filenames and compressed contents. A matching runtime ZIP contains them in `NexusWebUIRuntime.app/Contents/Resources/licenses/` on Mac or `nexus_web_ui_runtime/licenses/` on Windows. The build checks all three SHA-256 digests. See the [third-party materials guide](../../nexus_web/cef/packaging/licenses/README.md) for upstream sources.

**Mac arm64.** Use full Xcode with its command-line tools and macOS SDK. Install Xcode from [Apple](https://developer.apple.com/xcode/) and complete its first launch; command-line tools alone do not replace the required full SDK. With multiple Xcode installations, check the selected version using `xcode-select -p` and switch if necessary following Apple's installation instructions. Install macOS tools from [CMake](https://cmake.org/download/) (at least 3.21) and [Ninja](https://github.com/ninja-build/ninja/releases), placing executable directories on `PATH`; CMake's application command directory is normally `/Applications/CMake.app/Contents/bin`. Confirm tool and SDK availability with `xcodebuild -version`, `xcrun --show-sdk-path`, `clang++ --version`, `cmake --version`, and `ninja --version`.

Runtime compilation also requires the pinned CEF binary SDK. The existing downloader verifies SHA-256 against `cef_version.toml`. These commands save the archive under root `CEF/Mac/` and extract its top-level contents into the compile entry's default directory. Use only an unprepared directory, without overwriting another SDK in use. The CEF SDK is a large download; confirm its size, available space, and download scope before proceeding.

```sh
.venv/bin/python3 nexus_web/build_scripts/fetch_cef.py --platform macos.arm64 --output CEF/Mac/cef-sdk.tar.bz2 &&
mkdir -p CEF/Mac/cef_macos_arm64 &&
tar -xjf CEF/Mac/cef-sdk.tar.bz2 --strip-components 1 -C CEF/Mac/cef_macos_arm64
```

The SDK root must then contain `cmake/FindCEF.cmake` and `Release/Chromium Embedded Framework.framework`.

If you compile from an extracted source ZIP, keep custom build directories outside the extracted source or under its `.cache/` so generated files stay out of the source fingerprint. Then run:

```sh
.venv/bin/python3 nexus_web/build_scripts/macos/verify_native_compile.py
```

Success means all selected checks pass with exit code `0`; outputs are under `.cache/native_compile/macos/`. Add `--bridge-only` to check just the bridge without a CEF SDK, or `--helper-only` for the runtime and frame broker. For an existing SDK elsewhere, pass `--cef-root "/actual/SDK/directory"`. Deliverable apps separately require the fixed signing identity in the [Mac build instructions](../../nexus_web/cef/helper_src/macos/README.md). Temporary compile checks do not replace signing, packaging, installation, or Blender acceptance.

**Windows x64.** Follow the [official Microsoft instructions](https://learn.microsoft.com/en-us/cpp/build/vscpp-step-0-installation?view=msvc-170) to install Visual Studio 2022 or its Build Tools, selecting "Desktop development with C++" with MSVC x64/x86, Windows SDK, and C++ CMake tools. Install [CMake](https://cmake.org/download/) (at least 3.21) and [Ninja](https://github.com/ninja-build/ninja/releases), or use the bundled Visual Studio versions, ensuring `cmake --version` and `ninja --version` work in the current PowerShell. Install the [Vulkan SDK](https://vulkan.lunarg.com/sdk/home), reopen the terminal, and confirm that `VULKAN_SDK` points to the SDK root containing `Include/vulkan/vulkan.h` and `Lib/vulkan-1.lib`.

The check entry finds Visual Studio, loads its x64 compile environment, and checks the origins of the compiler, resource compiler, and Windows SDK without manual system-path assembly. For a wrongly selected installation, pass `--vs-root "actual Visual Studio installation root"`; for Vulkan outside the default location, pass `--vulkan-sdk "actual Vulkan SDK root"`.

In Windows PowerShell, download and extract the pinned CEF SDK below. Again, confirm download size and space first, and use only an unprepared directory:

```powershell
.\.venv\Scripts\python.exe nexus_web/build_scripts/fetch_cef.py --platform windows.x64 --output CEF/Win/cef-sdk.tar.bz2
if ($?) {
    New-Item -ItemType Directory -Force -ErrorAction Stop CEF/Win/cef_windows_x64 | Out-Null
    tar -xjf CEF/Win/cef-sdk.tar.bz2 --strip-components 1 -C CEF/Win/cef_windows_x64
}
```

The SDK root must contain `cmake/FindCEF.cmake`, `Release/libcef.dll`, and `Release/libcef.lib`. The symbol resolver also requires Zig pinned in the [toolchain record](../../nexus_web/native/symbols/blender_pdb_resolver/zig/toolchain.json): download `zig.url`, verify `size` and `sha256`, and extract the complete tree under the repository's root `Zig/` directory into a subdirectory named after the archive without `.zip`, containing `zig.exe` and the complete `lib/` tree. The build entry also verifies the program version, executable hash, and library-tree hash; an arbitrary Zig from `PATH` cannot replace it. Controlled source already includes Zydis/Zycore source and licenses, with no further download needed.

When actual compile verification is needed, run:

```powershell
.\.venv\Scripts\python.exe nexus_web/build_scripts/windows/verify_native_compile.py
```

Success means all selected checks pass with exit code `0`; outputs are under `.cache/native_compile/windows/`. Select `--helper-only`, `--bridge-only`, or `--resolver-only` to prepare and check just that target. For an SDK elsewhere, pass `--cef-root "actual CEF SDK root"`. Resolve missing or mismatched inputs as reported rather than downgrading SDKs or bypassing checks. Tools, SDKs, downloaded archives, and temporary artifacts stay outside Git and the extension package. Actual component delivery still follows this document's packaging boundary.

## Hot-Path Restrictions

Blender startup, warmup, helper start, N-panel refresh, window opening, draw, resize, and file-switch recovery must never compute large-payload hashes, checksums, or fingerprints of CEF/helper/native payloads.

Deep verification belongs to:

- build
- package
- download
- install confirmation
- manual diagnostics
- release validation

Runtime only performs lightweight evidence: existence, permissions, Info.plist / identity, protocol, ABI, structs, exported symbols, runtime data writability, and necessary platform conditions.

## Support and Validation

Runtime components support macOS arm64 and Windows x64. Core and Web use separate windows and runtimes.

Installation checks file integrity and compatibility identity. A working window additionally depends on the runtime process, native bridge, GPU, and platform conditions. Source gates, platform builds, installation, and real Blender checks cover different stages; results apply to the source, artifacts, and platform checked. See [gate.md](gate.md) for validation scope.

## Source Reference

Key implementation locations:

- `__init__.py`: extension registration and unregistration order.
- `nexus_web/__init__.py`, `app.py`, `windowing.py`, `host/window/visible_session.py`: the entry chain from public window opening to host.
- `nexus_web/host/lifecycle/activation.py`, `host/session_port.py`, `host/window/registry.py`, `host/draw_loop/`, `host/lifecycle/`, `host/lifecycle/warmup.py`: Host activation, session port, host records, draw loop, file switching, lifecycle hooks, warmup, and missing-package state convergence.
- `nexus_web/runtime/manager.py`, `runtime/helper/pool.py`, `runtime/helper/registry.py`, `runtime/helper/lifecycle.py`, `runtime/helper/process_owner.py`, `runtime/helper/control_client.py`, `runtime/helper/surface_controller.py`: WebRuntime, helper pool, leases, helper facade, process ownership, control, and surface lifecycle.
- `nexus_web/runtime/session/state/store.py`, `runtime/session/visible/startup.py`, `runtime/session/visible/surface_transactions.py`, `runtime/session/surface/lifecycle.py`, `runtime/session/surface/draw_monitor.py`, `runtime/session/surface/native_bridge.py`: session store, preflight, visible surface transactions, the single physical-generation state machine, draw watchdog, and native draw.
- `nexus_web/cef/args.py`, `launcher.py`, `protocol.py`, `orphans.py` and `nexus_web/identity/paths.py`: helper launch arguments, environment, control channel, runtime paths, and old-process cleanup.
- `nexus_web/runtime/availability/package/discovery.py`, `runtime/availability/package/public_runtime.py`, `runtime/availability/package/windows.py`: the public runtime package pointer, formal runtime package discovery, and the Windows release package identity card.
- `nexus_web/runtime_downloader/`, `backend/runtime_downloader/`, `host/runtime_downloader.py`: manifest package selection, resumable download, ZIP preparation, install orchestration, on-disk job recovery, plus the Blender panel, file selection, environment facts, and Host composition.
- `nexus_web/native/abi.py`, `bridge.py`, `bridge_ffi.py`, `bridge_load_types.py`, `loader.py`, `platforms.py`, `surface_import.py`, `windows_bridge_config.py`, `native/symbols/`: bridge manifest, ABI, loading, self-check, slots, and Windows symbols.
- `nexus_web/build_scripts/generators/release_version.py`, `delivery/build_package.py`, `macos/package_runtime.py`, `windows/package_runtime.py`, `macos/runtime_transaction.py`, `windows/runtime_transaction.py`, `delivery/install_public_runtime.py`, `delivery/install_local_runtime.py`: release version projection, test/certificate-free distribution packages, platform runtime ZIPs, platform release transactions, public runtime package installation, and local deployment entry points.
- `blender_manifest.toml`, `qa/tests/packaging/`, `qa/tests/runtime/`, `qa/tests/contracts/`: source-level contracts and packaging boundaries.

Local-page creation and refresh on both platforms jointly admit fault slots, upstream CEF, shared ring and downlink basics. Pending pages own admission slots until context binding converts them into actual stage reservations. Failure rolls back only this attempt's unused occupancy; delivered old-page work remains charged until settlement. Capacity exhaustion rejects the owning page.
