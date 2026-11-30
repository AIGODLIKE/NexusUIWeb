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

1. **Script 404**: JavaScript and CSS paths referenced by the page are relative to the page file; verify that the SDK scripts have been copied from `websdk/` into the page directory;
2. **Inline script blocked**: local-page CSP forbids inline scripts (`script-src` has no `unsafe-inline`)—a `<script>` without `src` and `onclick="..."` attributes silently do nothing; move everything into an external `.js` file and include it with `<script src>`;
3. **Bridge unavailable**: `acquireNexusWebUI` is injected only into trusted local pages; `dev_server`, remote pages, and external pages after navigation do not have it;
4. **Declaration path is wrong**: the path passed to `local_app` is relative to the `root` bound by `bind`;
5. **JavaScript syntax error**: open the page in an ordinary browser first (framework features will not work, but syntax errors will surface).

### 2.5 Window completely invisible (not even a frame)

Empty content in a transparent window means the whole window is invisible. First check whether the declaration sets `transparent=True`, whether the page opens in an ordinary browser (to determine whether the page itself is broken), and whether transparency is actually needed; turn it off when it is not.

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

- `web.dev_server("http://localhost:5173")`: connect a local frontend development server for page debugging (**loopback address only**); this page does not receive the bridge, so actions and state are unavailable—use it only to debug the interface, not functionality;
- `web.window(..., debug_label="xx")`: add a debug label to a window so different windows are easy to distinguish while troubleshooting.

### 5. State does not refresh

Data changed but the page did not → the usual cause is a missing `invalidate` call; use the `invalidates` linkage (reference 20) or invalidate manually.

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
2. **Using `dev_server` to test actions** —it does not inject the bridge; use `local_app` for functionality debugging.
3. **Guessing without obtaining the original error** —read the project's existing error channel first; add the smallest temporary diagnostic only when none exists.
4. **Passing a non-loopback address to `dev_server`** —use `localhost`, an IPv4 address in `127.0.0.0/8`, or the IPv6 loopback address `::1` (written `[::1]` in a URL).
