# 20 Bidirectional Connection

## When to use

Use this when the page and Blender need to communicate in both directions:
- Page → Blender: click a button to perform an operation (create an object, change a parameter, or run add-on logic);
- Blender → page: display Blender data on the page (scene object lists, progress, or status).

There are two channels: **action** (the page actively calls Python) and **state** (Python publishes data and the page subscribes). Event pushes (`event`) are advanced usage; see 90.

## Procedure

### action: call Python from the page

Register on the Python side (once, after `bind()`):

```python
def _handle_create(payload, context):
    name = (payload or {}).get("name", "Cube") if isinstance(payload, dict) else "Cube"
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.active_object
    if obj:
        obj.name = name
    return {"created": obj.name if obj else None}   # The page awaits this return value

plugin.bridge().action("plugin.my_addon.create_cube", _handle_create)
```

Call from the page (trusted local page; the bridge is injected automatically; this function is called from a user click event, not during page load):

```js
const webui = window.acquireNexusWebUI();
async function createCubeFromUserClick() {
  const result = await webui.action.call("plugin.my_addon.create_cube", { name: "Box" });
  console.log(result.created);
}
```

Key points:
- An action is an **asynchronous request**: the page must await it, and the Python handler's return value becomes the result returned to the page (it must contain JSON-compatible data only);
- The handler signature is `(payload, context)`: `payload` contains parameters from the page; `context` contains `origin`, `user_initiated`, and `window_key`;
- Action names conventionally use `plugin.<add-on-id>.<action>`; the name must match on both the page and Python sides;
- The handler runs on Blender's main thread: **do not do heavy work** (long-running operations will block the UI); split heavy work into smaller pieces or schedule it.

The handler's `context` is bridge context, not `bpy.context`. In a quick demo, connect scene operations only to user action events and keep page loading read-only; during ongoing development, preserve the trigger the user has already chosen and do not add automatic operations. Reuse the target add-on's existing logic and undo behavior for changes to transforms, materials, and similar data; an action does not itself promise Blender undo support. When choosing a demo feature freely, use the reversible toggle below if the recovery behavior is unclear; this does not authorize replacing a function the user explicitly requested.

### state: publish data from Python and subscribe on the page

Publish on the Python side:

```python
def _objects_query(query, context):
    return [{"id": o.name, "type": o.type} for o in bpy.context.scene.objects]

state = plugin.bridge().state
# fields is required: declare the schema for every field (type can be string/number/integer/boolean/object/array/null);
# default_fields is optional; when omitted, all declared fields are returned.
state("plugin.my_addon.objects", _objects_query, shape="list",
      fields={"id": {"type": "string"}, "type": {"type": "string"}})
```

Subscribe on the page (changes are pushed automatically):

```js
const sub = await webui.state.subscribe("plugin.my_addon.objects", null, (snapshot) => {
  if (snapshot) renderList(snapshot.items);
});
// When no longer needed: webui.state.unsubscribe(sub)
```

For a one-time read, use `await webui.state.get("plugin.my_addon.objects", null)` (it returns `{ snapshot }`; for list-shaped state, use `snapshot.items`).

For changes made outside a registered action, use the project's change notification to call `plugin.bridge().state.invalidate("plugin.my_addon.objects")`. For changes made by an action, declare its affected state keys as shown below. Both routes refresh subscribed pages.

### Linked refresh (refresh state after an action changes data)

When registering an action, use `invalidates` to declare which state entries it affects:

```python
plugin.bridge().action("plugin.my_addon.create_cube", _handle_create,
                       invalidates=("plugin.my_addon.objects",))
```

After the action succeeds, these state entries are invalidated and a new snapshot is pushed automatically, so you do not need to call `invalidate` yourself.

## Combined example: toggle the selection state of a real object

The page lists objects in the current view layer. When the user clicks an object, Blender selects or deselects it and the page displays the actual result. Clicking again toggles it back. The example does not create or delete objects, change transforms, or change the selection state of other objects; it does not change the active object or promise integration with Blender's undo stack.

Put the following Python in the add-on's own logic module (where `bpy` has already been imported), and call `setup_bridge(plugin)` once after `bind()`. Replace `my_addon` in the action/state names with the target add-on ID. Ongoing development should reuse existing add-on logic rather than copy a second implementation; this combined example replaces the same-name state registration above, so do not register it twice.

```python
def _list_objects(query, context):
    layer = bpy.context.view_layer
    return [
        {"id": obj.name, "selected": obj.select_get(view_layer=layer)}
        for obj in layer.objects
    ]


def _toggle_selection(payload, context):
    name = payload.get("name") if isinstance(payload, dict) else None
    if not isinstance(name, str) or not name:
        return {"ok": False, "message": "Specify an object."}
    if bpy.context.mode != "OBJECT":
        return {"ok": False, "message": "Switch to Object Mode first."}
    layer = bpy.context.view_layer
    obj = layer.objects.get(name)
    if obj is None:
        return {"ok": False, "message": "The object was removed, renamed, or is not in the current view layer."}
    if obj.hide_select or not obj.visible_get(view_layer=layer):
        return {"ok": False, "message": "The object is hidden or cannot be selected."}
    selected = not obj.select_get(view_layer=layer)
    obj.select_set(selected, view_layer=layer)
    actual = obj.select_get(view_layer=layer)
    if actual != selected:
        return {"ok": False, "message": "Selection did not change. Check the object's or collection's selection restrictions."}
    return {"ok": True, "name": obj.name, "selected": actual}


def setup_bridge(plugin):
    bridge = plugin.bridge()
    bridge.state("plugin.my_addon.objects", _list_objects, shape="list",
                 fields={"id": {"type": "string"}, "selected": {"type": "boolean"}})
    bridge.action("plugin.my_addon.selection.toggle", _toggle_selection,
                  invalidates=("plugin.my_addon.objects",))
```

Add the following fragment to the existing page shell, preserving its current drag and close wiring. The actual UI can use controls from the component library the user specifies.

```html
<ul id="scene-objects"></ul>
<p id="selection-result" role="status"></p>
<script type="module" src="./selection.js"></script>
```

External `selection.js`:

```js
const webui = window.acquireNexusWebUI();
const list = document.getElementById("scene-objects");
const output = document.getElementById("selection-result");
try {
  await webui.state.subscribe("plugin.my_addon.objects", null, (snapshot) => {
    if (!snapshot) return;
    const rows = snapshot.items.map((obj) => {
      const row = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = `${obj.id}: ${obj.selected ? "Selected" : "Not selected"} (toggle)`;
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const result = await webui.action.call("plugin.my_addon.selection.toggle", {name: obj.id});
          output.textContent = result.ok
            ? `${result.name}: ${result.selected ? "Selected" : "Deselected"}`
            : result.message;
        } catch (error) {
          output.textContent = `Operation failed: ${error.message || String(error)}`;
        } finally {
          button.disabled = false;
        }
      });
      row.append(button);
      return row;
    });
    list.replaceChildren(...rows);
    if (!rows.length) list.textContent = "The current view layer has no objects. Add a visible object, then reopen the window.";
  });
} catch (error) {
  output.textContent = `Read failed: ${error.message || String(error)}`;
}
```

In this example, `invalidates` refreshes the list after a page operation. Changes made through other Blender entry points are not pushed automatically; reuse the project's existing change notifications to call `invalidate`, or reopen the page to read again. The selection API operates per view layer; see [Blender Object API](https://docs.blender.org/api/current/bpy.types.Object.html#bpy.types.Object.select_set).

Minimum acceptance: click a visible object and confirm that Blender's selection state matches the value returned to the page; click again and confirm it toggles back. When the object is missing, hidden, or the mode is unsuitable, the page must show the reason instead of reporting success. Actually clicking through the example requires authorization to run the operation and reliable interaction capability; otherwise leave these steps for the user, and do not describe a source check as real operation validation.

When using `webui.state.store`, equivalent content keeps the same snapshot reference and does not cause a content notification, but `snapshotRevision` still updates in place. Read the revision from `store.getSnapshot()` when issuing a guarded action instead of caching the numeric revision. A reconnect may bind a new subscription with a lower revision; refresh the subscription identity from the callback metadata.

## Common mistakes

1. **Registering state without declaring `fields`** — `fields` is required, and omitting it fails immediately (the default shown in the signature is misleading); declare a `type` for every returned field.
2. **Forgetting `invalidate`** — the page data does not update; use linked `invalidates` or call it manually.
3. **Using different action names on the page and in Python** — the call fails immediately; compare both sides as `plugin.<id>.<action>`.
4. **Returning a value from the handler that cannot be serialized as JSON** (Blender objects, vectors, and so on) — return only `str`/`int`/`float`/`bool`/`list`/`dict`/`None`.
5. **Running a time-consuming loop in the handler** — it blocks all of Blender; split up heavy work.
6. **Calling an action from `dev_server`/a remote page** — only a trusted local page can call it; a local page that has navigated to an external URL cannot call it either.
