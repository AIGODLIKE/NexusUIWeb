# Quality Gates

Nexus UI Web provides two source-check modes: `precise` and `full`. See [GATE.md](../../GATE.md) for quick usage. `qa/gate/verify.py` handles mode parsing, path classification, and command orchestration; `qa/gate/web_static_rules.py` implements static rules. This document explains check scope, build identity, public API baselines, and validation boundaries.

Runtime reuse follows actual build dependencies rather than conservative gate path classification. Windows native inputs, package materials and verifiers are checked separately. Framework upgrades and external script changes do not automatically require rebuilding; material changes require repackaging as applicable, and verifier changes require corresponding checks. Preserve original provenance and proofs. A passing gate does not replace same-package reuse, installation or real-runtime acceptance.

`full` automatically attaches first-stage native compile verification on the current host based on current git changes: on macOS hosts it compiles the Mac native bridge, frame broker, and Mac CEF helper into `.cache/native_compile/macos/`; on Windows hosts it compiles the Windows CEF helper, Windows native bridge, and Windows PDB resolver / `blender_symbol_extractor` into `.cache/native_compile/windows/`. These steps only prove that the current platform's native source code can produce temporary artifacts. Real Blender, running helpers, a running native bridge, GPU, test/distribution package rebuilds, full CEF package verification, and artifact repair are covered by separate build, installation, and runtime validation procedures.

Import contract 14 forbids `runtime.session` from depending on `host/backend` directly or indirectly; contract 15 forbids `runtime.webui` from depending on either directly; contract 16 forbids `runtime_downloader` from depending on `host/backend/provider` or Blender APIs; contract 20 forbids `backend` from depending on `host` directly or indirectly. The release-version contract is enforced by existing packaging tests: reconcile the on-disk manifest against the generated file, confirm the generated projection is in the extension allowlist while the generator script is not packaged, and cover early-failure behavior of build/release entry points plus runtime package identity consistency.

Stable gate documentation paths are themselves part of the code contracts; synchronization requirements are in the "Documentation Paths" section.

## First-Time Development Setup

This section is for maintainers modifying the framework and running source checks. Ordinary users can try the examples through the [homepage installation instructions](../../README.md#get-started); add-on authors use the Skill to embed the framework without first installing these check or compile tools. The development environment belongs to the source directory, not Blender's bundled Python or the optional AI assistant's separate environment.

1. Obtain the complete source from the [project repository](https://github.com/AIGODLIKE/NexusUIWeb) and enter the repository root containing `pyproject.toml`, `uv.lock`, and `qa/`. Run the following commands there. Prefer installing Git through its [official instructions](https://git-scm.com/downloads) and cloning the repository to retain check baselines. A source archive permits content checks but cannot verify Git numbering history. Because the full gate cannot determine its changed paths, it conservatively runs all current-platform native compile checks, requiring the platform tools and SDKs linked below.
2. Install the dependency manager following the [official uv instructions](https://docs.astral.sh/uv/getting-started/installation/). In a Mac terminal, use `curl -LsSf https://astral.sh/uv/install.sh | sh`; in Windows PowerShell, use `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`. Reopen the terminal, return to the repository root, and run `uv --version` to confirm availability.
3. From the [official Node.js download page](https://nodejs.org/en/download), select the latest patch release of the Node.js 22 LTS line, using the arm64 installer on Mac or the x64 installer on Windows, with the included npm. Reopen the terminal and run `node --version` and `npm --version`; both must print versions. Page behavior tests require Node.js. Before running the website export tests or the full gate for the first time, cache the pinned build tool with npm as described in the [website build instructions](../../website/README.md#官网交付). Subsequent website exports run offline. Rebuilding example pages also uses npm.
4. Prepare Python 3.11 and the repository `.venv/` with the two commands below. `--locked` requires matching dependency metadata and lockfile, while `--dev` installs existing development dependencies without upgrading or rewriting the lockfile during initial setup:

```sh
uv python install 3.11
uv sync --locked --python 3.11 --dev
```

These commands are the same on both platforms and require no virtual-environment activation. Installing Python, dependencies, and tools requires network access; source checks with tools already available do not require runtime component downloads. Syncing removes dependencies not recorded in the lockfile; an existing `.venv/` using another Python version may also be recreated. Record project dependencies that need to be retained in the formal manifest before setup; see the [uv syncing rules](https://docs.astral.sh/uv/concepts/projects/sync/).

**Confirm the base environment.** On Mac, run:

```sh
.venv/bin/python3 --version
.venv/bin/python3 -m pytest --version
.venv/bin/python3 -m pytest qa/tests/runtime/websdk/test_bridge_lifecycle.py -q
```

In Windows PowerShell, run:

```powershell
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m pytest --version
.\.venv\Scripts\python.exe -m pytest qa/tests/runtime/websdk/test_bridge_lifecycle.py -q
```

Python must report `3.11.x`, pytest must print a version, and the existing page behavior test must pass with exit code `0`. It actually calls Node.js from `PATH`; Python dependencies or pyright's private Node environment do not establish availability there. This step checks that the base tools work together. Use the unified entry point below for complete checks.

Handle setup errors at their source: for a missing command, reopen the terminal and check that its install location is on `PATH`; for a stale lockfile, confirm that the source and lockfile belong together rather than upgrading or re-locking to conceal a missing file; for download failures, check connectivity and retry the same command. If the gate reports missing native compile tools or SDKs, follow [Maintainer Compile Setup](runtime.md#maintainer-compile-setup) for the current platform. Do not skip valid tests or disable compile checks to obtain a pass.

**Add tools for the task.** Start ordinary source checks with the base environment; the gate adds the corresponding compile checks when current-platform native inputs change, Git changed paths cannot be read, or native compilation is explicitly requested. There is no need to download the other platform's SDK in advance. Runtime component and bridge compilation use the platform setup above; installation, signing, and delivery follow the existing runtime architecture procedures. When changing an official example page that requires a build, run `uv run --locked --no-sync python examples/build_web_demos.py <demo>`, replacing `<demo>` with a name listed by its `--help`; append `--check` to compare generated output without writing it back. This entry installs npm dependencies from each example's lockfile and builds in a system temporary directory. Do not manually install dependencies in the repository root or example directories.

## Unified Entry

Mac:

```bash
.venv/bin/python3 qa/gate/verify.py precise --changed-path <path>
.venv/bin/python3 qa/gate/verify.py full
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe qa/gate/verify.py precise --changed-path <path>
.\.venv\Scripts\python.exe qa/gate/verify.py full
```

Replace `<path>` with an actual changed path, quoting paths containing spaces. For other commands in this document, replace `.venv/bin/python3` with `.\.venv\Scripts\python.exe` on Windows.

`precise` accepts repeated `--changed-path` arguments covering all changes. Paths may be repository-relative or absolute within the repository; external paths, the repository root, and unrecognized new paths escalate to `full`. Use `precise` for known changes and `full` for complete source checks or an unknown change set.

If the repo `.venv/` does not exist, the gate reports this and falls back to tools on `PATH`; `python` subcommands use the interpreter currently running `verify.py`.

Framework delivery checks verify both actual content and Git numbering history. Inputs derive from manifest `nexus_web/` file paths and include all shipped source, scripts, configuration, resources, both platforms' bridge binaries and the symbol extractor, excluding only the generated build record and explicitly non-executable legal/notice files. Large public runtime components are excluded. Canonically sorted relative paths are combined as a format marker, path byte length, UTF-8 path bytes and each file's raw SHA-256, then hashed again. Text must actually use LF; binary bytes are unchanged. Directory/plugin names, timestamps, permissions and archive order are not inputs.

The delivery order is: finish source and generated artifacts → synchronize manifest and release projection → generate build identity → read-only checks → copy/package. Examples, docs and tests alone need no new number. Run these commands from the repository root; checks, copying and packaging never repair identity implicitly:

```bash
.venv/bin/python3 nexus_web/build_scripts/generators/release_version.py
.venv/bin/python3 nexus_web/build_scripts/generators/provider_build.py
.venv/bin/python3 nexus_web/build_scripts/generators/provider_build.py --check
.venv/bin/python3 qa/gate/verify.py full --baseline <accepted-pre-change-commit>
```

`--baseline` is repeatable on the generator and gate. Uncommitted work is compared with HEAD; when HEAD contains an identity, each parent is also checked, together with MERGE_HEAD during merges. Committed-change acceptance additionally supplies the accepted pre-change commit; merges supply all relevant target/parent branches. Comparing a new HEAD only with itself is not historical verification. Unchanged content/release with valid history leaves the record untouched. Changed content or branch collisions use one more than the maximum local/baseline generation and atomically replace the unique record. Rewritten same-number digests, decreasing numbers/releases, malformed or missing records, shallow history and unresolved baselines are rejected; repository migrations preserve accepted numbers. Only one generator may run per worktree. Offline branches cannot guarantee globally unique numbers and must reconcile before delivery.

Source archives without Git metadata only report content verification and cannot issue numbers or claim historical validation. Broken or unreadable existing Git metadata fails explicitly instead of being treated as an archive. The gate reports content identity and actual comparison commits separately, including changes to non-Python framework inputs; identity validation changes also run the associated delivery regressions and packaged import-closure check. ZIP and Skill copying freeze source identity/path sets, then verify final bytes against that original identity; switching to another self-consistent build during delivery also fails. Failed candidates are cleaned up without overwriting existing destinations. Copy validation loads the standalone validator source directly: it neither uses source-tree bytecode caches nor writes into the source tree, leaves no temporary module registration, and does not import the framework or start applications. Published content cannot be rewritten under the same release; internal numbers do not replace release versions. Narrowing inputs, choosing an incorrect baseline or weakening tests to bypass failures is forbidden.

Bounded regression samples preserve historical selector, timer and transaction functions from a fixed commit, covering conflicts, old entry points, bindings, rollback and delivery freezing without archiving an entire old framework. Source-level cross-platform checks are not native Windows/macOS acceptance. Real Blender acceptance requires a complete restart, checking the actual owner, using both old/new plugin windows and repeating with reversed enable order.

## Precise Mode

`precise` normalizes all changed paths first, then decides whether to escalate based on the strictest path: if any single path meets a full-gate condition, the entire run becomes `full`.

- `assets/`, `examples/`, non-contract `docs/`: no formal QA, except the official documents listed by `docs/README.md`.
- `qa/tests/`: run `ruff`, `ruff format --check`, `pyright`, `mypy`, and the Web static red lines on surviving formal Python test files or directories, and run the corresponding pytest; when a test file was deleted, fall back to the formal test directory. `qa/tests/examples/` is a forbidden path and escalates to `full`.
- Ordinary product paths under `nexus_web/`: run `ruff`, `ruff format --check`, `pyright`, `mypy` on the related Python paths, then `lint-imports`, the Web static red lines, and related pytest.
- `__init__.py`, public API files, gate/config/release-policy files, runtime package metadata, CEF / native bridge / Windows runtime critical paths: escalate to `full`.
- Any new path that cannot be classified: escalate to `full`.

The explicit paths that currently escalate directly to `full` include:

- `.importlinter`, `GATE.md`, `blender_manifest.toml`, `pyproject.toml`
- `docs/README.md` and all official documents under `docs/zh/` and `docs/en/` (the exact per-file paths are governed by `qa/gate/verify.py`)
- root `__init__.py`
- `qa/tests/contracts/public_api_baseline.txt`, `qa/tests/contracts/test_public_api_surface.py`
- `nexus_web/__init__.py`, `nexus_web/_public_conversion.py`, `nexus_web/_public_messages.py`, `nexus_web/api.py`, `nexus_web/app.py`, `nexus_web/availability.py`, `nexus_web/client_context.py`, `nexus_web/identity/paths.py`, `nexus_web/identity/runtime.py`, `nexus_web/provider/__init__.py`, `nexus_web/public.py`, `nexus_web/py.typed`, `nexus_web/ui.py`, `nexus_web/web.py`, `nexus_web/windowing.py`
- `nexus_web/contracts/__init__.py`, `nexus_web/contracts/availability.py`, `nexus_web/contracts/client_context.py`, `nexus_web/contracts/dynlib.py`, `nexus_web/contracts/errors.py`, `nexus_web/contracts/interaction.py`, `nexus_web/contracts/json.py`, `nexus_web/contracts/session.py`, `nexus_web/contracts/source.py`, `nexus_web/contracts/types.py`, `nexus_web/contracts/ui.py`, `nexus_web/contracts/window.py`
- `nexus_web/host/lifecycle/actions.py`, `nexus_web/runtime/__init__.py`, `nexus_web/runtime/gateway/__init__.py`, `nexus_web/runtime/gateway/helper.py`, `nexus_web/runtime/gateway/manager_access.py`, `nexus_web/runtime/gateway/sessions.py`, `nexus_web/runtime/gateway/source.py`, `nexus_web/runtime/helper/host_policy.py`, `nexus_web/runtime/source/resource_resolver.py`, `nexus_web/runtime/source/value_validation.py`, `nexus_web/runtime/source/window_source.py`, `nexus_web/runtime/availability/package/windows.py`
- `nexus_web/cef/cef_version.toml`, `nexus_web/cef/version_config.py`
- `nexus_web/native/abi.py`, `nexus_web/native/bridge_contract.py`, `nexus_web/native/include/nexus_web_bridge.h`, `nexus_web/native/include/nexus_web_bridge_contract.h`, `nexus_web/native/symbols/contract.py`
- `qa/gate/`
- `nexus_web/build_scripts/`, `nexus_web/bundles/`, `nexus_web/cef/packaging/`, `nexus_web/native/symbols/blender_pdb_resolver/`

pytest routing for ordinary `nexus_web/` paths:

- whole `nexus_web`: `contracts`, `runtime`, `packaging`
- `host/`, `backend/`: runtime tests
- `runtime/`: runtime and contracts
- `native/symbols/`: windows_symbols suite, packaging and contracts
- `native/`, `cef/`: runtime, packaging and contracts
- `provider/registry.py`: narrow route to `contracts/test_provider.py`
- other product paths: contracts and runtime

Any product path change additionally runs the packaging import-closure check from `packaging/test_gate.py` (not duplicated when the route already includes all of `packaging`), so that a module newly referenced by packaged modules but missing from `blender_manifest.toml` cannot pass under precise mode.

## Full Mode

`full` is the complete source-level Web verification, covering the root entry, `nexus_web/`, `qa/gate/`, `qa/tests/`, the public API, import boundaries, runtime boundaries, packaging boundaries, release boundaries, and first-stage native compile inputs changed on the current host. It is still not equivalent to a real Blender process, a real running helper, a running native bridge, GPU drawing, CEF runtime package acceptance, public manifest and ZIP availability, or dual-platform release acceptance.

`full` runs the following steps in parallel (output is summarized in this order; set `GATE_SEQUENTIAL=1` to run serially on low-core hosts or when debugging a single step):

- `ruff check __init__.py nexus_web qa/gate qa/tests/contracts qa/tests/runtime qa/tests/packaging`
- `ruff format --check __init__.py nexus_web qa/gate qa/tests/contracts qa/tests/runtime qa/tests/packaging`
- `pyright __init__.py nexus_web qa/gate qa/tests/contracts qa/tests/runtime qa/tests/packaging`
- `mypy __init__.py nexus_web qa/gate qa/tests/contracts qa/tests/runtime qa/tests/packaging`
- `lint-imports --config .importlinter`
- Web static red lines
- when staged, unstaged, or untracked git changes touch current-platform native compile inputs, run the corresponding native compile step; when git changes cannot be read, conservatively run the full current-platform native compile; set `GATE_FORCE_NATIVE=1` to force it
- the macOS native compile temporarily builds the Mac native bridge, frame broker, and Mac CEF helper into `.cache/native_compile/macos/`
- the Windows native compile temporarily builds the Windows CEF helper, Windows native bridge, and Windows PDB resolver into `.cache/native_compile/windows/`
- `pytest qa/tests/contracts qa/tests/runtime qa/tests/packaging -q -m "not release_gate and not web_runtime"`

`full` excludes `assets/` and ordinary `docs/` from Python checks, does not scan `qa/` with the Web red lines, and performs no real Blender, helper, native bridge, or GPU runtime validation. Native compile verification only builds temporary artifacts: it does not install helpers, replace bundled bridges or Windows resolver tools, start helpers, start Blender, or verify real GPU / Vulkan drawing; non-current-platform compile steps do not run. When macOS lacks CEF, CMake, Ninja, Clang, or a non-macOS-arm64 environment is present — or when Windows lacks MSVC, Windows SDK, CMake, Ninja, Vulkan SDK, the CEF Windows package, or the pinned Zig toolchain — the corresponding step fails and reports the unverified reason.

## Public API Surface

The pytest step of `full` includes a plugin-author-facing public API surface snapshot at `qa/tests/contracts/test_public_api_surface.py`. It scans the `__all__` of the formal public modules `nexus_web`, `nexus_web.web`, and `nexus_web.ui`, and additionally locks declaration-type fields that still appear in public signatures, such as local app, dev server, remote page, window size, window placement, browser state, area target, window spec, `WebBridgeState`, `WebStateQuery`, `WebStateFieldSchema`, and the state handler/context types. `WebWindowSpec`, `WebAreaTarget.scope/existing/filter`, `WebWindowOpenResult.instances`, `WebWindowInstance`, `WebPlugin.close_windows(...)`, `WebWindowCloseResult.instances`, and `WebWindowCloseInstance` fields are likewise part of the public declaration/result surface; any signature or field change must go through a baseline diff.

The `nexus_web.contracts` package root may only re-export these declaration types, pinned by a self-test; `client_context`, `contracts.*` submodules, host result, host area, host placement, session, helper, runtime package, interaction snapshot, native, and symbol details are not part of the ordinary plugin-author snapshot.

The locked scope covers:

- additions/removals in `__all__` and the existence of submodule re-exports.
- function signatures and `__init__` signatures (including `InitVar`).
- all non-default dataclass parameters and behavior-changing flags (`frozen` / `slots` / `eq` / `order` / `match_args` / `weakref_slot` / `kw_only`; some parameters are not exposed via `__dataclass_params__` on Python 3.11 and are recovered from observable traits such as `__match_args__` / `__slots__` / field `kw_only`; user-defined `__match_args__` tuple contents are also locked).
- non-default dataclass field flags (`init` / `repr` / `compare` / `hash` / `kw_only`).
- class-level public annotations (including exception classes).
- `Protocol` structural fields, methods, and `__call__` signatures (collected along the MRO, covering elements inherited from parent protocols).
- type alias targets, `NewType` underlying types, enum values and aliases (iterated via `__members__`).
- `__init__` signatures and inheritance chains of exception and ordinary classes.

Any breakage is presented as a diff when the test fails.

Ordinary public `message` / `reason` strings are also guarded by contract tests: window state, open/close results, runtime status, and public exceptions must not pass sessions, surfaces, documents, slots, helper/native internal phase details, paths, tracebacks, or internal fine-grained error codes through to ordinary plugin authors; full details belong only to internal diagnostics entry points.

If a public exception or other outward-facing class exposes instance state via `self.xxx = ...` in `__init__`, the corresponding attribute must also be declared as a class-level annotation (`xxx: type`). A self-test enforces this automatically: it scans registered public exception instances and fails immediately when an instance attribute lacks a class-level annotation, ensuring the baseline can fully lock public attributes.

When intentionally changing the public API, regenerate the baseline with the environment variable `UPDATE_PUBLIC_API_BASELINE=1` and commit it together with the code change so the baseline diff enters review. The variable must be strictly equal to `1` and is rejected under `CI`, preventing CI from silently swallowing drift. Internal modules such as `runtime/`, `host/`, `cef/`, `native/`, `backend/`, `sharing/`, and `provider/` are not in the ordinary public lock scope; refactoring them does not trigger a baseline update as long as the public modules and extra locked declaration types above are untouched. Full diagnostic entry points may read internal objects but are not promised as long-term stable plugin-author APIs.

## Static Red Lines

The Web static red lines are executed by `qa/gate/web_static_rules.py`. The Python AST scan covers root `__init__.py` and `nexus_web/**/*.py`; the maintainability ratchet additionally covers Python, C/C++/H/Objective-C++, JS/TS, CMake, and PowerShell sources under `nexus_web/`, with cross-language function metrics collected by `lizard`; C-family files over 700 lines that cannot produce function metrics report a coverage gap. The text scan list contains root `__init__.py`, `blender_manifest.toml`, `GATE.md`, `docs/README.md`, and all official documents under `docs/zh/` and `docs/en/`, plus text, script, manifest, CMake, C/C++/Objective-C and other common source files under `nexus_web/`; listed files are scanned only when they exist.

The static red lines explicitly ignore `.git`, `.venv`, `.cache`, `__pycache__`, root `CEF/`, `assets/`, `examples/`, and `qa/`. They still use `git ls-files` to check tracked `CEF/`, forbidden paths, and runtime artifacts.

Core red lines include:

- production Web code must not depend on `nexus` Core modules, Core bridges, Core runtime ports, Core provider hooks, old Core Web paths, or legacy `widget_host`.
- Blender runtime imports may only live in `nexus_web/backend/`; the Blender shared namespace may only live in the `backend` or `sharing` boundary.
- Resource schemes, shared keys, runtime identities, and drawing entries must follow Web-owned names and contracts.
- Missing-package recovery uses the built-in downloader independently of Core panels or installation facilities.
- production Web code (including root `__init__.py`) must not use `print` / `logging` / `warnings.warn` / `traceback` or broad `except` to bypass the unified error channel; only `contracts/errors.py` may use `logging`, and `print` has no exceptions.
- session error entry points such as `WebSessionError`, `create_error_session()`, and `mark_session_error()` must not hand-write string literals and must use `WebSessionErrorCode` members; protocol codes, native loader codes, runtime blocker codes, and diagnostic categories are not forcibly merged, but entering the session error surface requires explicit mapping or classification tests against drift.
- ABI constants across the Python mirror, C headers, Windows bridge build scripts, and the Windows symbol contract are reconciled by source-level contract tests; those tests only prevent drift and do not prove native artifacts have been rebuilt.
- file, function length, and complexity budgets use a centralized ratchet. Ordinary Python, JS/TS, PowerShell, and CMake source files should stay within 600 lines, with a hard stop at 650; ordinary C/C++/H/Objective-C++ files have a hard stop at 700. Ordinary Python functions are checked at 75 lines, complexity 12, branches 12, nesting 4, statements 50, parameters 8; orchestration, protocol, and platform glue may relax to 90 lines, complexity 15, branches 15, statements 60, parameters 10. C/C++/Objective-C++ platform/helper functions may relax to 180 lines, complexity 25, nesting 5, parameters 15; SDK JS/TS functions may relax to 140 lines, complexity 18, parameters 12.
- historical debt and structural exceptions are centrally registered in `qa/gate/maintainability_policy.py`. `debt_budget` may only stay flat or decrease, and must be lowered in sync when current values drop; a `structural_exception` only freezes the registered metric and does not exempt other function complexity, parameter, or nesting checks. Adding or widening a structural exception requires maintainer review of its necessity and maintenance cost.
- root `CEF/`, `samples/`, `nexus_web/panel/`, and unapproved `nexus_web/bundles/` content must not enter Git.
- runtime materials, archives, build outputs, debug symbols, caches, logs, and download directories must not enter Git, except the small number of approved native bridge libraries, manifests, and Windows resolver tools.

The rule that hot paths must not hash large payloads is additionally guarded by contract tests: runtime package checks, the native bridge loader, and the Windows symbol cache must not read large file contents at runtime to compute fingerprints.

## QA Layout

- `qa/gate/`: the only gate entry point, path classification, command execution, and Web static red lines.
- `qa/tests/contracts/`: public API, root entry, import boundary, runtime identity, static red line, windowing, and provider/client context contracts.
- `qa/tests/runtime/`: pure-Python runtime behavior without real Blender or real CEF, including host, backend, warmup, lifecycle, input, message, resource permission, shared store, and helper protocol, plus the windows_symbols symbol cache and PDB parsing.
- `qa/tests/packaging/`: the gate itself, manifest allowlist, native bridge manifest, test/distribution package generators, Windows runtime package, and asset check-in boundaries.
- `qa/fixtures/`: native test fixtures (currently Windows C++ cases).

## Packaging Boundary

The main extension package is defined by the file-level allowlist in `blender_manifest.toml`; what is allowed or forbidden in the package and the behavior of the release-version generator and the test/distribution package generator are in the "Packaging Boundary" section of `runtime.md`. Generated files must be listed in the extension allowlist; generator scripts are maintainer tools and are not packaged; all generated directories are outside Git and outside `blender_manifest.toml`. The `packaging/` contract tests verify the internal extension allowlist, the runtime package identity card, and the installer script public-directory model.

## Documentation Paths

Gate documentation paths are themselves contract items: `verify.py`, `web_static_rules.py`, and `qa/tests/packaging/test_gate.py` must use the same stable paths. When a document is renamed, the precise-mode upgrade list, the static red-line text scan list, and the contract tests must be updated in sync; official documents never enter the extension package, and the packaging allowlist contains no docs paths. Otherwise the gate, packaging, and documentation routing drift apart.

## Coexistence Boundary

A single plugin may use both Core and Web, but Nexus UI Web does not support mixing Core widgets, Core layout trees, Core popups, legacy Core Web content, or Nexus UI Web content inside one window. Open separate Core and Web windows instead.
