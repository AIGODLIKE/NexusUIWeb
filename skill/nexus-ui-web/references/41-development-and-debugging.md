# 41 Development and Debugging

## When to use

For day-to-day development: see a page change immediately, locate a page error, or self-check when an action does not respond.

## Steps

### 1. Follow the project's development loop

First confirm the page source of truth, the actual output directory, and the add-on copy currently loaded by Blender; handle ongoing development according to the source-of-truth boundary in reference 32. When the source repository and installed copy are separate, use the project's existing build, sync, or installation process to update the loaded copy; do not edit both sides by hand. For a purely static project, edit the source-of-truth page directly; for a project with a frontend build using React, Vue, Svelte, Vite, or similar, edit the existing source and run the project's existing build/watch command to update the page artifact. Keep the existing package manager, lockfile, and configuration; do not create another project for a small change or overwrite the Skill template into it.

Once the page artifact is updating reliably, you can enable:

```python
web.local_app("web/index.html", auto_reload=True)   # Enable during development: refresh the whole page after page files settle
```

It watches the actual page files in Blender's loaded add-on copy: a purely static page refreshes after it is synced there, while a built frontend refreshes after its built artifact is updated there. When the loaded copy is the source of truth or the existing sync process can update it, changing only the page does not require reinstalling the add-on. After changing Python, reload as needed by normally restarting the existing Blender; do not repeatedly enable and disable the add-on in one session, and do not start a second normal user instance. **Turn off auto_reload before delivery** (see the check in reference 40).

### 2. Page error diagnosis order

First use the project's existing error messages, status area, and diagnostic logs to obtain the original error. A quick demo can reuse the `output` area in the template's `app.js`; ongoing development must not create a permanent debug UI just for troubleshooting. Add the smallest temporary diagnostic only when there is no visible error channel, and remove it after locating the problem. Then check in this order:

1. **Script 404**: resolve relative JavaScript and CSS URLs from the page file. Verify that each optional SDK script referenced by the page exists at that path;
2. **Inline script blocked**: local-page CSP blocks executable inline JavaScript and HTML event handlers such as `onclick`. Put executable code in an external script. Inert script data blocks can stay in the HTML;
3. **Bridge unavailable**: `acquireNexusWebUI` is injected only into trusted local pages; `dev_server`, remote pages, and external pages after navigation do not have it;
4. **Declaration path is wrong**: resolve the entry path against `local_app(root=...)` when supplied, otherwise against `bind(root=...)`;
5. **JavaScript syntax error**: open the page in an ordinary browser first (framework features will not work, but syntax errors will surface).

### 2.5 Window completely invisible (not even a frame)

Empty content in a transparent window means the whole window is invisible. Check the Python transparency setting, or the local HTML hint if no explicit setting was supplied. Open the page in an ordinary browser to check whether it renders. Turn transparency off if the design does not need it.

If clicks fail while the entire window repeatedly changes size, follow the scaling symptom in reference 50 before diagnosing actions. A resize can temporarily wait for a new frame; repeated resizing can therefore look like an input failure.

### 3. Checklist for an unresponsive action

Check these in order of likelihood:

| # | Check | Fix |
|---|---|---|
| 1 | Names differ on the two sides | Compare `plugin.<id>.<action>` character by character in the page and Python code |
| 2 | Not registered | Register the action after `bind`; confirm that the registration code actually runs |
| 3 | Page is not a trusted local page | `dev_server` and remote pages cannot call actions |
| 4 | Insufficient permission | If using `take`, declare `nexus_web.resource.write` |
| 5 | Handler raised an exception | Read preview diagnostics and the Blender log to locate the original stack; handle only exceptions that are explicitly expected by the add-on logic, and do not use a broad `try/except` to disguise a failure as a successful result |
| 6 | Treating the fulfilled value of `whenNexusWebUIReady()` as the SDK (errors such as `.action`/`.state` undefined or reading `'call'`) | It fulfills with readiness information, not the SDK; always obtain the SDK with `acquireNexusWebUI()` (see reference 96) |

### 4. Two helper declarations

- `web.dev_server("http://localhost:5173")`: connect a loopback HTTP(S) server to test the page, its interactions and the application's own server requests. To test features that call the Blender bridge, load the built page with `web.local_app(...)`;
- `web.window(..., debug_label="xx")`: add a debug label to a window so different windows are easy to distinguish while troubleshooting.

### 5. State does not refresh

If a subscription still shows old data, check whether the successful action lists that state key in `invalidates`. For changes from other entry points, verify that their change notification calls `bridge.state.invalidate(key)` (reference 20).

## Debugging snippets

Development setup:

```python
spec = web.window(
    web.local_app("web/index.html", auto_reload=True),   # Refresh automatically when the page changes
    title="My Window",
    size=web.window_size((640, 420)),
    debug_label="main-dev",                               # Debug label
)
```

A quick demo or temporary diagnostic can show errors in the page's existing output area:

```js
window.addEventListener("error", (e) => {
  document.getElementById("output").textContent = "Page error: " + e.message;
});
```

## Common mistakes

1. **Forgetting to turn off auto_reload before delivery** —the user's machine will scan and refresh the page.
2. **Using `dev_server` to test a Blender action** — switch to a trusted `local_app` page for the part of the test that needs the framework bridge.
3. **Guessing without obtaining the original error** —read the project's existing error channel first; add the smallest temporary diagnostic only when none exists.
4. **Passing a non-loopback address to `dev_server`** —use `localhost`, an IPv4 address in `127.0.0.0/8`, or the IPv6 loopback address `::1` (written `[::1]` in a URL).
