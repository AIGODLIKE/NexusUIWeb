# 97 Example Guide

## When to use

When you want to see a "complete, real implementation" of a capability—the official example add-on in the repository's `examples/` directory contains 10 demos. **Rule: read only; never import or copy code that depends on them.** They are not the public API or a copy target. Skip this reference when the repository is not available on the user's machine.

## Steps

Find the demo that matches what you want to learn, then read its code (look at the `.py` files in its directory for the Python side and the `web/` subdirectory for the page side):

| What you want to learn | Example | Notes |
|---|---|---|
| Minimal window opening and floating-panel shape | floating_ui | Minimal demo |
| Basic action / state usage | framework_tour | Framework tour and bridge introduction |
| Scene-data synchronization (state in practice) | scene_sync | Blender data streamed to the page in real time |
| Textures, resources, dragging, and file interaction | texture_studio | Most complete resource and file-interaction example |
| Integrating a large third-party library (Excalidraw) | infinite_canvas | Complete local-vendoring example |
| Canvas interaction and input | interaction_lab | Pointer and dragging interaction experiment |
| Supporting tools for a node editor | node_studio | Scenario for a specific editor type |
| Visual effects card | holographic_card | Visual-effects demo |
| AI agent conversation UI | nexus_agent | Reference for a service-integration shape |
| Mesh generation and delivery through `resource` | voxel_world | Practical mesh-resource example |

Example location: `examples/demos/<name-from-the-table>/`.

The optional AI assistant needs `uv` before its preparation button can install
Python 3.11 and locked dependencies in a separate user cache. The user supplies
a Chat Completions-compatible API base URL, their own key and a model ID; no
provider is preconfigured. Get models only contacts the entered service after
a click, and manual model entry remains available. Once configured, the composer's model button fetches the current list and saves the selected model directly. Short labels preserve version digits; unversioned names remain intact. Provider aliases do not establish the actual served version. Display labels never change request IDs. A returned model list does
not establish chat or tool-call support. Changing the URL requires entering
its key again. Fees follow the chosen provider’s terms.
Regular chat does not require Blender MCP. Scene tools need both the
Blender add-on and a separate local connection process launched by this
example; installing the add-on alone does not connect the assistant. Prepare
the Blender lab MCP source, its add-on and an explicitly configured `mcp/`
directory; do not assume a maintainer's local path exists. Follow
`examples/panel/help-en.html#agent` in the complete source for setup and data
disclosures. Repair must finish environment cleanup before claiming readiness;
concurrent preparation of the same cache waits for the active process.
Settings shows the actual aiohttp version and the recommended locked version.
Working older environments can be updated explicitly from Settings; checking
is local and preparation downloads only after confirmation. Updates preserve
settings, the system-vault key, tool connections and in-memory chats, then
acquire the restarted service’s new session capability. A failed preparation
or switch keeps or restores the complete old environment. After verified
activation, cleanup failures keep the new copy and retry cleanup without
restoring a partial backup. Chat and continuation context stay in window memory.
Stopped or failed turns remain visible but are excluded from later service
requests; only completed turns and the new prompt enter continuation context.
Stopping cancels subsequent
requests but does not undo scene operations already dispatched or fees that
may have arisen under the provider's terms.

## Reading an example

To learn how state continuously pushes Blender data to a page:

1. Read the Python and page code under `examples/demos/scene_sync/`;
2. Use the state section in reference 20 to understand it;
3. Reimplement it in your own add-on using the public API (do not copy the example's internal helper code).

## Common mistakes

1. **Importing code from `examples`** — unsupported boundary; examples contain shared helper layers that are not public API.
2. **Copying an example as a template** — examples are for reading only; start a new add-on from `assets/plugin-template/` and follow the existing project structure during development.
3. **Continuing to search when the repository is not on the user's machine** — examples are distributed with the repository; a framework copy alone is not enough to use this reference.
4. **Copying maintenance scaling into a user add-on** — normal public windows already follow the display scale. Official demos submit only an extra multiplier to the same host controller; their maintenance entry is not public API. Do not copy it or add a competing timer that rewrites size or device scale (see reference 30).
