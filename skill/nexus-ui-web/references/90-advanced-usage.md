# 90 Advanced Usage

## When to use

Come here only when the main capabilities in 20/21/22/30 are not enough: Python actively pushing messages to the page, isolating window storage, multiple clients, multi-instance inference rules, or advanced state queries. Most add-ons do not need these features; do not use them just for the sake of using them.

## Procedure

### 1. event: push a message from Python to the page

`state` is for a “data snapshot”; `event` is for “something happened” (such as notifying the page that a background job finished):

```python
plugin.bridge().event.emit("plugin.my_addon.job_done", {"name": "Export"})
```

```js
const handle = await webui.event.on("plugin.my_addon.job_done", (payload) => {
  toast(payload.name + " completed");
});
```

### 2. Five `browser_state` scopes

`web.window(..., browser_state=web.browser_state(kind=...))` controls cookie and storage reuse across windows:

| kind | Effect |
|---|---|
| plugin (default) | Shared by all windows of the same add-on |
| client | Shared by the same client |
| window | Independent for each real window |
| ephemeral | Each window starts with fresh storage. Storage stays in memory on macOS runtime 0.2.18+ and Windows runtime 0.2.16+. |
| named | Shared by an explicit name (`kind="named"` requires a non-empty `name`) |

### 3. Multiple clients

When one add-on needs two independent bridges (isolated action/state/resource roots), pass different `client_key` values to `bind()`:

```python
plugin_b = bind("my.addon", root=Path(__file__).parent, client_key="second")
```

### 4. Inference rules for multiple `area_target` instances

When `web.area_target(scope="same_type")` has no filters, it infers from the current area: `area_type`, `space_type`, and `tree_type` are each inferred from the current area. If the current area is a Shader Editor and `tree_type` is omitted, it infers `ShaderNodeTree`; **it will not** match Geometry Nodes. The current API cannot express a match across all node editors (there is no sentinel for “explicitly do not infer”).

`existing="reuse"` reuses only an instance with the same client, logical key, and Area, whose session is still active. A real key is not guaranteed to remain stable across restarts or file changes; use the real keys in `result.instances` as the authoritative identifiers when tracking instance state.

### 5. Advanced state

```python
bridge.state("plugin.my_addon.files", handler,
             shape="list",
             fields={"name": {"type": "string"}, "kind": {"type": "string"}, "mtime": {"type": "number"}},
             filterable=("kind",), sortable=("name", "mtime"),
             default_limit=50, max_limit=200)
```

Query from the page with `webui.state.get(key, { filter: {kind: "tex"}, sort: ["name"], limit: 50 })`. Custom `plugin.*` states accept only `fields`, `filter`, `sort`, and `limit`; they do not accept `cursor`, `offset`, or `page`. The handler must apply filtering and sorting; the framework validates the query, projects fields, and limits the returned list. Read results from `result.snapshot`; a list may be truncated, so its length is not necessarily the full record count. Field-level schemas (the `fields` parameter) can declare `type`/`nullable`/`enum`/`sensitivity`. An action that declares `state_guard_keys` requires the page to include the current subscription guard; a mismatch returns `resync_required`. Obtain a fresh valid snapshot, confirm the intended target, and then decide whether to retry.

### 6. `dev_server` / `remote_page` boundaries

Both render as ordinary browser pages and **do not inject the bridge** (action/state/resource are all unavailable). `dev_server` is limited to a loopback address; `remote_page` must use HTTPS, and that direction is frozen. New add-ons should not depend on it.

## Common mistakes

1. **Using `event` as `state`** — use `state` for status data and `event` for transient notifications.
2. **Omitting a name for the `named` scope** — declaration validation rejects it immediately.
3. **Expecting a multi-instance real key to remain stable forever** — it can change after a restart or file change; use the value returned in `instances`.
4. **Making a new add-on depend on `remote_page`** — this direction is frozen; do not plan around it.
