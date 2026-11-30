# GATE

`NexusUIweb` provides two source-check modes: `precise` and `full`.
The executable source of truth is `qa/gate/verify.py`; gate-mode behavior is covered by packaging tests, and QA contracts live under `qa/tests/`.

## Commands

For a new checkout, first follow [development setup](docs/en/gate.md#first-time-development-setup)
([中文](docs/zh/质量门禁.md#首次准备开发环境)). It covers Python dependencies, the lockfile,
Node.js, and task-specific platform compile tools. Run these commands from the repository root.

macOS:

```bash
.venv/bin/python3 qa/gate/verify.py precise --changed-path <path>
.venv/bin/python3 qa/gate/verify.py full
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe qa/gate/verify.py precise --changed-path <path>
.\.venv\Scripts\python.exe qa/gate/verify.py full
```

Replace `<path>` with the changed path and quote it when it contains spaces.
For the other Python commands below, use `.\.venv\Scripts\python.exe` on Windows.

Build identity checks run for every formal framework input, including non-Python files.
They report content verification separately from the Git baselines compared. Pass repeatable
`--baseline <accepted-commit>` to either gate mode for committed-change acceptance or branch reconciliation.
HEAD and (when it already contains identity) all its parents are checked; an in-progress merge includes MERGE_HEAD.
The full gate requires a Git clone to check tracked files and commit history. A downloaded
source ZIP can run examples. To verify its framework files after preparing Python, run
`.venv/bin/python3 nexus_web/build_scripts/generators/provider_build.py --check`.
This reports content-only verification and cannot issue numbers.
Broken or unreadable existing Git metadata is an error, not a content-only fallback.

Before copying or packaging changed framework inputs, synchronize generated artifacts and manifests,
then run `.venv/bin/python3 nexus_web/build_scripts/generators/provider_build.py`, followed by the same
command with `--check`. Neither gates, copying nor packaging automatically repair identities.

## precise

Use `precise` for normal local changes. It classifies each changed path:

- `examples/`, non-contract `docs/`, and `assets/`: no formal QA.
- `qa/tests/`: Python checks, the `examples` test firewall, and relevant pytest targets.
- Formal docs listed by `docs/README.md`: escalate to `full`.
- `nexus_web/`: related Python checks, import contracts, Web red lines, and relevant pytest targets.
- Gate/config/public API/package/runtime metadata changes: escalate to `full`.
- Unknown paths: escalate to `full`.

## full

Use `full` for complete source-level Web validation. It covers:

- `nexus_web/`
- `qa/gate/`
- `qa/tests/`
- stable gate documentation
- public API, import boundaries, runtime boundaries, packaging, and release boundaries
- current-host native compile viability when native compile inputs changed: macOS bridge/helper on macOS hosts, Windows helper/bridge/PDB resolver on Windows hosts

`full` always runs Ruff lint and format checks, pyright, mypy, import-linter, Web red-line scanning, the `examples` test firewall, and pytest.
It detects staged, unstaged, and untracked git changes and runs current-host native compile verification only when those changes touch native compile inputs.
If changed paths cannot be determined inside a Git checkout, `full` includes the current-host native compile step.
Set `GATE_FORCE_NATIVE=1` to force current-host native compile verification during `full`.
These steps run in parallel by default (output is buffered per step and printed in a fixed order); set `GATE_SEQUENTIAL=1` to run them one at a time.
Pytest is limited to the formal test directories: contracts, runtime, and packaging.

## Out Of Scope

These are not part of `precise` or `full`:

- long-term QA for `examples/`; `qa/tests/examples/` must not exist
- tests for `examples` panel, demo, asset, bundle, resource, or interaction behavior
- general Web red-line scanning of `qa/` beyond the `examples` test firewall
- real Blender, helper, native bridge, or GPU runtime validation
- helper/native installation, artifact repair, release package generation, or CEF full-package hashing

The native compile steps are first-stage compile checks only. They write temporary outputs under
`.cache/native_compile/<platform>/`, do not install helpers, do not replace bundled bridges or resolver tools, and do not start Blender or helpers.

Helper or native input changes require rebuilt artifacts for runtime validation. The source gate only creates temporary compile outputs. Platform build, installation, and real Blender checks are separate procedures described in [runtime architecture](docs/en/runtime.md#packaging-boundary).

## Coexistence Boundary

A single Blender add-on may use both Core and Web, but Nexus UI Web
does not support mixing Core widgets, Core layout trees, Core popups,
legacy Core Web content, or Nexus UI Web content inside one window. Open separate Core and Web windows.

## Packaging Boundary

The extension package is defined by the file-level allowlist in `blender_manifest.toml`.
`CEF/`, helper apps, runtime ZIPs, build outputs, downloads, caches, logs, and debug artifacts must not enter the main extension package by directory-level inclusion.

Verification packages and unsigned runtime distribution packages are separate
build outputs. Runtime payloads are not included in the verification extension
ZIP. Their shared generator defaults delivery to the Desktop and may use ignored cache paths for
verification, but those outputs must stay outside `blender_manifest.toml` and
outside Git. Distribution mode omits the verification extension and
preserves operating-system download markers.
