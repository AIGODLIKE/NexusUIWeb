# Architecture Map

Nexus UI Web is organized along the data flow from public add-on interfaces through session management, page rendering, and native drawing. This map describes directory responsibilities, dependency direction, and code ownership for framework contributors.

## The Five Execution Layers and the Provider Control Plane

```
public  → entry points and facades facing plugin authors
  ↓
provider→ process-level election, call delegation, and Host ownership switching
  ↓
host    → connects Web windows into Blender's events and drawing
  ↓
runtime → WebRuntime orchestration: sessions, helper, availability, WebUI, input, sources
  ↓
helper  → the CEF subprocess and its control protocol
  ↓
native  → platform bridging: drawing helper frames into Blender windows
```

Public execution first pins the current active endpoint through the provider, then enters the elected copy's host/runtime; it never enters the calling copy directly. Runtime package requirements submitted after plugin binding also go through provider-internal operations, and the elected Host wakes the single download controller. All other dependencies are only allowed top-down; lower layers must not depend on upper layers. Key boundaries are guarded automatically by `.importlinter`: the `runtime/session` ban on `host/backend` covers direct and indirect dependencies, `runtime/webui` must not depend on either directly, and `backend` must not depend on `host` directly or indirectly; internal `runtime_downloader` does not depend on host, backend, provider, or Blender APIs.

## Top-Level Directory Overview

```
nexus_web/
├── public layer                          ← entry points imported directly by plugin authors
│   ├── __init__.py                    package facade
│   ├── public.py                      public declaration and result types
│   ├── api.py                         declarative spec factories (window/window_size/local_app…)
│   ├── api_resource_io.py             resource_io declaration construction and validation
│   ├── app.py                         WebPlugin / WebBrowser
│   ├── area_targets.py                area resolution and real-key generation for multi-target opening
│   ├── web.py                         web.* public declaration namespace
│   ├── windowing.py                   low-level window open/close
│   ├── availability.py                public availability probe
│   ├── client_context.py              client lifecycle
│   ├── ui.py                          extension panel helpers (not re-exported from the root)
│   ├── error_reporter.py              Web exception reporting entry
│   └── _*.py                          facade-internal conversion and input normalization
│
├── contracts/                         foundation: contracts and lightweight primitives (depended on by all layers, zero business dependencies of its own)
│   ├── window/source/session/interaction/availability/browser/platform/ui.py
│   ├── codec.py / thread_affinity.py  helper control text encoding and main-thread affinity primitives
│   ├── client_context.py              client scope, binding, and type guards
│   ├── dynlib.py                      ctypes dynamic-library loading boundary
│   ├── native_surface.py              neutral frame channel and slot results
│   ├── provider.py                    cross-copy provider registry, endpoint, and deferred-wakeup constants
│   ├── types.py                       general base types (coordinates, keys…)
│   ├── json.py                        JSON type aliases
│   └── errors.py                      exceptions and error reporting
│
├── identity/                          foundation: identity
│   ├── _release_version.py            release version projection generated from the manifest
│   ├── _provider_build.py / provider_build.py   generated build identity and import-time freezing
│   ├── preload.py / preload_resources.json   preload manifest contract and matching resource metadata
│   ├── runtime.py                     release version re-export and product/package/CLI naming constants
│   ├── paths.py                       user-level runtime paths and helper data layout
│   ├── resolution.py                  import identity and cross-copy namespace
│   └── cross_copy.py                  cross-copy immutable value projection helpers
│
├── provider/                          the single provider authority and cross-copy capability boundary
│   ├── hooks.py                       active hook and endpoint validation
│   ├── codec.py                       neutral encoding of declarations, results, and errors
│   ├── callbacks.py / bridge.py       calling-copy callbacks and WebUI facade
│   ├── local_endpoint.py / local_clients.py   the elected copy's formal execution entry and local client dispatch
│   ├── convergence.py                 cold-start candidate convergence
│   ├── host_lifecycle.py              elected Host activation, deactivation, and deferred switch wakeup
│   ├── registry.py / payload_validation.py   single-table candidates, election, epochs, call resolution, and neutral payload validation
│   ├── reclamation.py                 bounded reclamation ladder for abandoned blockers
│   └── transition.py                  Host deactivation, residue recovery, and atomic switching
│
├── host/                              Blender host adaptation layer
│   └── registry/session_plan/events/pointer/keyboard/ime/draw_loop/lifecycle/warmup/session_port/layer_coordination/...
│
├── runtime/                           runtime orchestration (core)
│   ├── gateway/                       pure-operation facade for host/provider entering runtime
│   ├── manager.py / manager_protocol.py   WebRuntime singleton backend and process-slot structural contract
│   ├── native_session.py / native_teardown.py   native bridge services for session orchestration and teardown scheduling
│   ├── timing.py / geometry.py / window_target.py / web_limits.py   shared pure utilities, window runtime identity, and cross-language shared limits
│   ├── preload.py / preload_resources/   immutable provider-owned resources and external scripts/MIME data
│   ├── local_page_mime.py              bounded validation of local-page MIME data
│   ├── input/                         events → neutral input commands (pointer/keyboard/IME)
│   ├── source/                        page source validation, resource resolution, permission rules
│   ├── availability/                  availability diagnostics and runtime package discovery
│   ├── webui/                         WebUI bridge (protocol/registries/state/events/frontend injection)
│   ├── helper/                        helper process pool, leases, lifecycle, policy
│   └── session/                       session and slot ledgers, visible session transactions, draw integration
│
├── runtime_downloader/                built-in runtime package recovery (jobs, downloads, ZIP, install, and pure panel model)
├── cef/                               helper process launch arguments, control protocol, state reading
├── native/                            platform bridging (macOS arm64 / Windows x64) and Windows symbol resolution
├── backend/                           Blender Python API isolation layer (bpy/gpu/...)
│   ├── driver_state.py / environment.py / registry.py   process-level environment and registry helpers
│   ├── viewport/                      Area, drawing, and platform display metrics
│   ├── input/                         Blender event operators, pointer, and platform cursors
│   ├── resource_io/                   file drag-and-drop, dialogs, clipboard, and resource adaptation
│   ├── runtime_downloader/            download card, ZIP selection, and Blender environment facts
│   └── webui/                         built-in action, state, and interaction transform adapters
├── sharing/                           fixed process anchors, client leases, owner state, and read-only projections
├── websdk/                            packaged page-side SDK and Resource IO kit (_source is the build source)
├── build_scripts/                     build tools (shared foundation / generators / delivery / Mac / Windows)
└── bundles/                           platform bridge artifacts and manifests
```

## Dependency Direction of runtime Subdomains

Subdomains inside `runtime/` are organized in a strict one-way hierarchy; check placement before adding a module.

| Layer | Subdomains | May only depend on |
|---|---|---|
| L1 root tools | `timing` / `geometry` / `window_target` | foundation |
| L2 leaf capability domains | `input` / `source` / `availability` | foundation + L1 |
| L3 WebUI | `webui` | foundation + L1 + L2 (only `source`) |
| L4 process | `helper` | foundation + L1 + L2 + `webui` + `cef` / `native` |
| L5 session orchestration | `session` (including state / surface / visible / webui subdomain glue) | foundation + all above + `cef` / `native` / `sharing`; Blender actions only via the neutral Host port injected at construction time |
| L6 runtime backend | `manager` | all above |
| L7 operation facade | `gateway` | `manager` + necessary lightweight checks |

The in-table hierarchy only constrains dependency direction inside `runtime/`; subdomains may also directly depend on peer foundation capabilities such as `cef/`, `native/`, `sharing/`, and the public declaration module `nexus_web/public.py` (for example, `availability` reads `cef` / `native` package information, `input`'s platform IME capture uses `sharing` anchors, and `webui` reuses public declaration types). Truly forbidden reverse dependencies are guarded by `.importlinter`.

Host activation publishes the single Host port bound to the current `owner_id`, `service_epoch`, and port ABI before runtime/warmup, and installs the process-level download controller in the last failable stage. `WebRuntime` validates and pins this instance at creation, then passes it down to all session services; the port only exposes window, animation redraw, external-file flush, and Resource IO lifecycle actions, and never leaks Host or backend objects back into runtime. Only after all sessions and download tasks complete safe handover does Host remove the port by its original installation token.

The machine guardrail (`.importlinter`) turns key reverse dependencies into gate rules; when writing code or reviewing, still judge by the one-way hierarchy and avoid forming indirect reverse chains through other packages.

## Backend Domain Boundaries

`backend/` only reads or operates Blender APIs and is organized into the five domains `viewport`, `input`, `resource_io`, `runtime_downloader`, and `webui`. Platform differences are lazily selected per current platform through each domain's neutral entry point; non-current-platform implementations are not loaded at package import time. When Host window ledgers, session validation, event delivery, or downloader orchestration are needed, `host/` composes Backend capabilities or injects neutral ports; Backend must not import Host in return.

## Placement Decisions for New Code

1. **New cross-layer contracts / enums / errors / lightweight platform primitives**: put in `contracts/`, choosing among window / source / session / interaction / availability by topic; client scope goes to `client_context.py`, plain utility types to `types.py`, errors to `errors.py`, dynamic-library loading boundary to `dynlib.py`.
2. **New runtime identity constants**: `identity/runtime.py`; user-level runtime paths, config paths, and helper data layout go to `identity/paths.py`.
3. **New page-to-Python channels (such as state / event)**: `runtime/webui/`; if pushing during the session lifecycle is also needed, put the "push pump" in `runtime/session/webui/`.
4. **New Blender built-in state providers**: implementations reading `bpy` go to `backend/webui/state/`, wired and injected by `host/` into the `runtime/webui` provider registry; dirty handlers / timers go to `backend/webui/state/watchers.py`; `runtime/webui` must not import `backend` directly.
5. **New source types / source validation**: `runtime/source/`, with public declarations in `api.py`.
6. **New availability checks / runtime package formats**: `runtime/availability/`.
7. **New helper control capabilities**: protocol constants go to `cef/protocol.py`, command formatting/writing to `cef/commands.py`, Python-side typed control to `runtime/helper/control_client.py`; when only sessions need exposure, the `runtime/helper/lifecycle.py` facade forwards it.
8. **New host-side event bridges / draw hooks**: `host/`; when part of an existing small system, place in the corresponding domain subdirectory.
9. **New cross-copy public execution capabilities**: neutral encoding and endpoint access go to `provider/`; switchable execution objects go to owner-tagged state, and copy-specific dataclasses / enums must not be stored in the process control plane.
10. **New runtime package download, verification, or install behavior**: pure business and file protocols go to `runtime_downloader/`; Blender APIs, GPU, language, file pickers, and worker-process launch snapshots go to `backend/runtime_downloader/`; orchestration needing window ledgers, sessions, provider, or the runtime gateway goes to `host/runtime_downloader.py`.
11. **Unsure**: first check the assignment in "The Five Execution Layers and the Provider Control Plane" above, then the runtime subdomain dependency direction, and place into the corresponding package.

## Unbreakable Boundaries

- Top-level imports of the public layer `nexus_web` must be **import-light**: they must not pull in any heavy CEF / native / helper modules.
- The public layer and host / runtime / cef / native have **one-way dependencies**: lower layers must not import the public entry points or facades in return; the only exception is the public declaration type module `nexus_web/public.py`, which lower layers import directly as a neutral declaration foundation.
- The foundations `contracts/` and `identity/` have **zero business dependencies**: they must not import any host / runtime / cef / native. `contracts/` submodules are not all public API; the public surface is locked by the root module, `__all__`, and the public API baseline.
- Production code must not import Core (`nexus.*`).

Key boundaries are guarded by `.importlinter` rules: `runtime.session` must not depend on `host/backend` directly or indirectly, and its internal dependency direction is fixed as root boundary and `state` → `surface` / `webui` → `visible`, with `surface` and `webui` isolated from each other; `runtime.webui` must not depend on `host/backend` directly, `runtime_downloader` must not depend on `host/backend/provider` or Blender APIs, and `backend` must not depend on `host` directly or indirectly.

## The Coordinator-Form Design Decision

`WebSessionStore` and `WebUIEventPump` in `runtime/session` coordinate operations and route calls. Dedicated modules own state machines, slot allocation, snapshots, refresh budgets, state scheduling, and request handling. `INTENTIONAL_COORDINATOR` marks this division of responsibility in the source. `runtime/session/surface/lifecycle.py` manages physical surface generations, reclamation, isolation, and FIFO waiting; `VisibleSurfaceTransactions` coordinates logical sessions and external actions. Place new business logic in the relevant module and keep orchestration order explicit.

## Related Documents

- Public entry and lifecycle: [entry.md](entry.md)
- Runtime architecture details (host / runtime / helper / native internals): [runtime.md](runtime.md)
- Page ↔ Python protocol: [protocol.md](protocol.md)
- Window input: [input.md](input.md)
- Resources and permissions: [resource.md](resource.md)
- Quality gates: [gate.md](gate.md)
