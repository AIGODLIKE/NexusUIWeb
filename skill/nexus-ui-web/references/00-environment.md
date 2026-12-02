# 00 Environment Setup

## When to use

- The current environment, Blender version, framework source, or runtime component status is unclear or may have changed;
- The probe script reports missing components (framework / runtime component / Blender); follow this reference;
- The user wants to upgrade the framework copy inside an add-on.

## Steps

### 1. Run the probe script when needed

```bash
python3 <skill-directory>/scripts/check_env.py            # normal
python3 <skill-directory>/scripts/check_env.py --extra-path /path/provided/by/user   # when the user provided an additional location
python3 <skill-directory>/scripts/check_env.py --blender /path/to/blender   # portable or nonstandard installation
```

Read-only and offline. The output is JSON. Key fields:

The automatic application search covers standard installation locations. For a known portable or nonstandard Blender installation, pass its executable with `--blender` (repeat for multiple known installations). The checker runs `--version`; on Windows, an existing `portable/` directory selects that installation's `portable/extensions/` location. It scans the discovered extension directories for framework copies and recommends the selected executable's actual directory, even when a separate configuration directory exists for the same Blender version. A configuration directory without a launchable executable is not evidence that Blender can run.

| Field | Meaning |
|---|---|
| summary | Overall status: ready / missing_framework / runtime_missing / runtime_broken / runtime_unsupported_platform / missing_blender (may be combined) |
| blender.installs | Blender configuration and executable-specific extension directories, deduplicated by location; supported indicates whether each meets the current platform's minimum (macOS 5.0, Windows 5.0) |
| blender.recommended | Default target for a new add-on: the highest launchable version meeting the current platform's minimum, with its executable path and extension directory; falls back to the highest supported configured version only when no supported executable is available |
| framework_copies | Framework copy list: path, version, kind, is_repo_checkout, recommended (true only for a reliable candidate selected by release version and compatibility generation; source contents are not verified), role (always framework_copy_source), aliases (other paths to the same copy) |
| recommended_framework_source | Preferred source for copying `nexus_web/` into a new add-on; identifies only the copy source, not the add-on write location |
| python_interpreters | Python 3.11+ interpreters available on this machine; the interpreter running the checker comes first when it meets the minimum version |
| runtime.status | ready / missing / broken / unsupported_platform |
| runtime_installer | Working directory and argument arrays for the official installer entry point; AI may use it only when `available=true` |
| hints | Suggestions that can be relayed to the user |

The precise meaning of `runtime.status=ready`: **the installation structure is complete** (the pointer, sentinel, and executable are all present). It does not mean that the runtime component is compatible with the current framework or actually runnable (`verified=false`). Real runtime verification is based on the window as it appears inside Blender.

### 2. Route by `summary`

- **ready** → Tell the user “the static environment is complete; this task’s real window-opening verification has not been done yet,” then start.
- **missing_framework** → No framework was found, or none of the existing copies has a confirmed version or can serve as a reliable copy source; guide the user to obtain the framework (see “Obtaining the framework” below).
- **runtime_missing / runtime_broken** → Guide the user to install the runtime component (see “Runtime component installation” below).
- **missing_blender** → Tell the user that Blender 5.0 or later is required on Apple silicon macOS and Windows x64, and ask them to install it; do not install it for them.
- **runtime_unsupported_platform** → State plainly that no runtime component is available for the current platform (only macOS on Apple silicon and Windows x64 are supported; Intel Mac and Linux are unsupported), then stop window-related work.

### 3. How to report to the user

Use one or two plain-language sentences (for example, “The static environment is complete; next we’ll do the real preview” / “One runtime component is still missing; I can help you install it”). Do not dump paths or JSON; provide details only if the user asks.

Environment checks read the framework’s own version and build identity statically. They do not import the framework or calculate a content fingerprint. `build_identity` reports the declaration status, compatibility generation, full fingerprint, and `content_verified=false`; historical copies are marked `legacy_unproven`. For identity-less copies with a release version no higher than `0.1.1`, only a unique, fixed compatibility-generation declaration from the old registration module is used to identify generations `0–2`; confirmed older historical copies do not block a newer recommendation, but they are not reliable copy sources. If the highest version group still contains copies with an undetermined compatibility generation, unknown format, or abnormal declaration, or if the highest-generation group conflicts or contains only historical copies, no reliable recommendation is provided. Recommendations compare release version, then compatibility generation; repository or path preference is used only for copies with the same confirmed declaration. A “newer declaration” does not mean “content verified,” and a source declaration is not the current runtime status.

The copy script first validates the source contents and accompanying identity, freezes the identity and manifest, copies into a temporary directory, then verifies against the original identity before placing the copy into a target that does not yet exist. The validator reads source files directly and neither uses nor writes bytecode caches in the source directory; when it finishes, it restores the previous module registration state. Manifest paths must be canonical; the framework file set must match the template, although ordering may differ. An expired identity, missing files, mixed copies, or a version change during copying causes the operation to fail and the temporary directory to be cleaned up; it does not overwrite an existing add-on or assign a new identity automatically. Maintainers must complete generation and checking before providing a framework source.

## Obtaining the framework

Obtain the framework, starter template, manuals and build instructions from the official GitHub repository. The company download service supplies runtime packages and their shared installer manifest. Each current runtime package includes the matching third-party source materials and notices. The official website offers bilingual documentation, search and three interactive browser demos at [https://nexusui.studio/](https://nexusui.studio/). Website availability does not establish whether a local runtime is installed correctly. The confirmed official source is [https://github.com/AIGODLIKE/NexusUIWeb](https://github.com/AIGODLIKE/NexusUIWeb); the complete Skill lives in [skill/nexus-ui-web](https://github.com/AIGODLIKE/NexusUIWeb/tree/main/skill/nexus-ui-web), and framework feedback goes to [Issues](https://github.com/AIGODLIKE/NexusUIWeb/issues). Use an existing suitable framework copy first. If none is available, obtain the source from that repository within the user’s authorization. For a new add-on, use the starter template and framework from the same revision. Report missing files before copying. For an existing add-on, keep its embedded framework unless the user explicitly requests an upgrade.

- Determine the download and extraction location uniformly according to [SKILL.md “Managing Downloads and Build Artifacts”](../SKILL.md#4-manage-downloads-and-build-artifacts), keep it in the same artifact directory, and do not put it inside the add-on;
- If the source is a repository archive or clone, the framework source is its `nexus_web/`; new add-ons and first-time limited integrations in reference 31 must first prepare an accurate framework manifest section, then use `scripts/copy_framework.py` to copy files one by one. Never copy caches, the repository root, `CEF/`, `docs/`, `qa/`, or anything else;
- Multiple copies are expected: each add-on carries its own copy, and copies are neither merged nor cleaned up. A new add-on copies from the source recommended by the script; an existing add-on uses the copy it already carries, and replacement happens only when the user explicitly requests an upgrade. When multiple copies are detected, the script adds an election warning (an expected reminder, not an error).

The page protocol belongs to the copied framework: its Python source and generated bridge/interaction resources must stay paired. Native runtime discovery checks the platform's pinned CEF/Chromium versions, protocol and ABI. After an engine upgrade, an older embedded framework running alone may no longer match the installed component; update that copy only with user authorization. Changes confined to page protocol or message bodies can reuse an unchanged compatible runtime; native transport changes still require a matching component. Regenerate framework resources and identity through the repository tools before delivery; never edit an old component identity or build proof to make it compatible.

## Framework sources and add-on targets

Every item listed in the environment report is a **framework copy source**. Even if the recommended item happens to be in a Blender extension directory, the current working directory, or the Nexus UI Web repository, its parent directory must never be used directly as the target for a new add-on.

When creating a new add-on or a quick demo, if the user has not specified a version, choose `blender.recommended.extensions_dir/user_default/<add-on-id>/`, the highest launchable version meeting the current platform's minimum (macOS 5.0, Windows 5.0). The Blender instance currently running does not change this choice. If the highest version is unavailable, state that clearly before falling back. Then run:

```bash
python3 <skill-directory>/scripts/check_target.py /absolute/path/to/new-add-on-id
```

Write only when `ok=true`. This check prevents writing into the Nexus UI Web framework itself, prevents overwriting an existing directory, and verifies the add-on ID and writability of its parent directory. Modifying an existing add-on explicitly identified by the user does not use this “new target” check: projects already using Nexus UI Web follow reference 32 for continued development; projects not yet integrated use reference 31 only for limited modifications.

## Supported framework versions

During 0.x, only the latest **formally released** framework version is maintained. A successful new formal release ends support for older 0.x versions; formal 1.0 ends support for every 0.x version. Unneeded old runtime downloads can then be removed. Later 1.x retains the public-API upgrade and coexistence commitments. The local probe's highest detected version is not a public-release registry, and a missing compatible package is not proof of retirement.

For new add-ons, use the latest supported formal source when available. Check confirmed official release information or the maintainer's stated release status; do not assume that a development checkout, uploaded candidate or GitHub commit is a formal release. If this cannot be verified, state that support status is unknown. For an existing add-on, identify its embedded framework first. When an old 0.x release is confirmed retired, proactively explain that its runtime download is no longer maintained and propose upgrading the framework and any affected add-on code. Perform that upgrade only within the user's authorization; otherwise retain the existing project and report the limitation. Do not repeatedly retry retired download locations, replace another add-on, bypass compatibility checks, or label every network error as retirement.

Runtime installation still uses the framework's fixed manifest endpoint and platform selection. Ordinary releases do not require editing this Skill or copying a new ZIP URL into an add-on. Installing a runtime or this Skill does not upgrade an embedded framework.

## Runtime component installation

Windows CEF 150 runtime packages use the official Chromium sandbox. Install through the existing installer so the component payload receives its required read/execute permissions; do not disable the sandbox or grant access to user configuration, scenes or credentials. This does not sandbox plugin Python code.

On Windows, long ZIP inputs and package-data paths are supported without changing system policy. The current component still needs a sufficiently short executable location. If installation explicitly reports that its destination is too long, first check for an unnecessarily deep `NEXUS_WEB_UI_HOME` override. Use a shorter user-owned runtime home consistently for Blender and the installer, with all runtime users stopped, and install through an existing entry below. New installation and recovery of older tasks both reject unlaunchable locations while preserving the installed components and recovery records. Do not manually move live versions, rewrite `current.json`, change package identities, or weaken validation.

**Path 1: Online installation (default when a matching component is missing).** After an add-on successfully binds, a missing or incompatible runtime component can trigger the download card in the 3D Viewport; choose **Download & Install** to start the online installation. The card avoids visible toolbars and sidebars at the current UI scale; enlarge the editor if no area has enough space. Showing the card does not access the network. An existing compatible component is used directly, so the first window does not necessarily show a card. Closing the card is not installation; follow reference 50 if the next window request still fails.

**Path 2: Manual offline installation (no network / intranet).** Ask the user to provide a runtime component ZIP from an official release channel → click **Local Package…** on the card → select the ZIP. Installation is offline and uses the same validation and transaction as online installation.

If you have the complete official offline delivery directory, follow its included instructions and keep the supplied files together. Run `安装运行包.command` on macOS or `安装运行包.bat` on Windows. These scripts install the shared runtime for the current user. Install the Blender add-on separately, restart Blender fully, then open its Web window to verify the installation.

**Path 3: AI-assisted installation.** Run the environment check first, and continue only when `runtime_installer.available=true`. After obtaining the user’s explicit consent, execute `online_command` with `runtime_installer.cwd` as the working directory; for offline installation, replace the placeholder in `local_zip_command` with the absolute ZIP path supplied by the user, then execute it. This calls the framework’s official public entry point; do not maintain a second installation wrapper.

The reported commands use `runtime_installer.framework_source`, which is the recommended framework source, not necessarily the copy embedded in an existing add-on. Before using those commands for an existing add-on, confirm that their runtime compatibility requirements match. If that cannot be established, use the target add-on's download card or explain why an authorized framework update is needed; do not assume that the newest detected copy can install a runtime for every older add-on.

The installer selects a compatible package from the framework's configured download manifest. Use its installation command without selecting a release-specific ZIP or overriding the source. Installing this Skill does not update a framework copy embedded in an add-on. If that copy uses an unavailable source, explain the need for a separately authorized framework update.

The command-line entry installs or repairs a missing or unusable runtime; it may keep an already usable installed package. A successful command does not prove that the latest published revision was installed. Every usable installation can check the configured server for compatible runtime packages when Blender allows networking, including local ZIP and source-development installs or missing provenance. A matching local ZIP is not installed again. Component releases use independent X.Y.Z versions. Known versions only offer a newer compatible release, and online provenance also requires an increasing revision. The card shows installed and available component versions, download size, Later, and Download & Update. Historical missing versions display Not recorded and offer Download & Install without claiming a newer release. Checking does not download or install: the user must confirm on the card. Local ZIP installation itself remains offline, and provenance must not be rewritten to pretend it was an online installation. If the manifest has no compatible package, report that limitation without substituting another platform's package or forcing a framework upgrade.

- `requires_user_confirmation=true` is a hard boundary: without the user’s explicit consent in this task, do not execute a command containing `--yes`;
- `available=false` means the platform is unsupported, the framework copy lacks an installer entry point, or Python 3.11+ is missing. Stop window-related work on unsupported platforms; in other cases use the download card or complete the missing environment first;
- Common results: network=retry after resolving the network issue; in_use=close every Blender instance currently using the runtime component, then retry; busy=an installation task is already running; if an old framework has no entry point, update the copy or use the card.

## Upgrading a framework copy

Upgrading the framework in an existing add-on is a separate task and may be done only when the user explicitly requests it. First read the target project rules, its current manifest, and its current framework source; prepare and verify the complete new file set in the artifact directory above. After confirming that the add-on manifest matches the new framework paths, replace only the target add-on’s `nexus_web/`. Do not use the “create a new add-on” copy command to overwrite an existing copy, and do not modify the add-on’s own code as part of the upgrade. Do not keep the old copy after verification succeeds. Whether the runtime component needs an update depends on the new framework’s actual compatibility result; it cannot be assumed.

Before replacing a 0.x copy, check the target release's migration instructions and supported coexistence with other installed plugins. If the upgrade requires plugin-code changes or an incompatible shared runtime, explain that concrete scope before continuing. Do not treat a higher version or the absence of a 0.x guarantee as permission to force a takeover. From the formal public release of 1.0, later 1.x must preserve existing public-API plugin code on replacement and when older embedded 1.x copies coexist with newer ones; this promise does not extend automatically to 2.0 or to old 0.x copies.

The Skill guides the authoring AI; the framework runtime runs the web window. Optional examples such as the intelligent assistant have their own service credentials and additional environment requirements. Installing the framework runtime does not install those optional environments, and ordinary plugin recipients do not need the authoring Skill.

## If the script does not run

The scripts only “make checking faster.” If they cannot check, use general capabilities to follow these fixed paths yourself (this table is for the AI, not the user):

| What to check | macOS | Windows |
|---|---|---|
| Blender extension directory | ~/Library/Application Support/Blender/<version>/extensions/ | %APPDATA%\Blender Foundation\Blender\<version>\extensions\ |
| Framework copy markers | <add-on>/nexus_web/__init__.py and py.typed exist | same |
| Runtime component pointer | ~/Library/Application Support/Nexus UI Web/runtime/packages/macos-arm64/v1/current.json | %LOCALAPPDATA%\Nexus UI Web\runtime\packages\windows-x64\v1\current.json |
| Valid pointer | `versions/<package_id>/` contains `ready.json` and the program directory | same |

## Reporting example

```bash
$ python3 <skill-directory>/scripts/check_env.py
{
  "summary": "runtime_missing",
  "hints": ["Runtime component is not installed: opening any Nexus add-on window will show the download card, or install a local package offline."],
  ...
}
```

Tell the user: “The add-on framework and Blender are fine; one runtime component is still missing. There are two ways to install it: click **Download & Install** on the card when we open the window, or I can install it online now. Should I install it?”

Both macOS and Windows use the download card or official command-line installer. The default download source requires no custom manifest URL or management credentials. On failure, report the cause without substituting another platform's package or another server.

On macOS, in-Blender installation and updates confirm the running program against the selected public runtime before removing the previous version. Command-line offline installation does not open a window or require a first frame; its completion does not prove real Blender acceptance. Local ZIP installation preserves system download markers and never replaces the add-on's bridge. If cleanup fails after confirmation, keep the new runtime and retry the retained recovery operation; do not delete it or manually restore a partly removed old version.

The current Mac runtime uses local signing and user approval, not Apple notarization. If macOS blocks `NexusWebUIRuntime`, have the user click **Done**, then personally approve that component under **System Settings → Privacy & Security → Open Anyway**, authenticate if requested and confirm **Open**. Keep Blender open and click **Retry** on the original download card after approval. The card retains the same installed copy while waiting; closing it or quitting Blender attempts to cancel installation and restore the previous state, as does a failed startup retry. Blocked recovery retains its information and reports an error. Approval may be required again after updates, and managed devices may prohibit it. Keep quarantine attributes and system protection intact. Do not require purchasing a developer certificate or report successful window acceptance until the approved downloaded component actually runs. Include these brief steps in the add-on's user help when relevant.


## Common mistakes

1. **Treating runtime ready as “actually runnable”** — it only means the structure is complete; acceptance still depends on the real window opening in Blender.
2. **Cleaning up “extra” copies for the user** — multiple copies are intentional; cleaning them up can break installed add-ons.
3. **Copying the entire `nexus_web/` or repository unchanged** — new add-ons and first-time limited integrations must use `copy_framework.py`; upgrades of existing framework copies follow the separate transaction above.
4. **Executing an installation command as soon as you see it** — `--yes` only means that the command needs no further interaction; it does not mean that the user has authorized it. Ask first, then install.
5. **Dumping JSON to the user** — report in one or two plain-language sentences.
6. **Confusing the two `recommended` fields** — `recommended_framework_source` recommends only the framework copy source; `blender.recommended` is the default version and extension directory for a new add-on, and the target still requires its own check.

## Interrupted installation and shared components

The CLI reports inaccessible or invalid job-storage paths as `install_failed` with exit code 13; `--json --yes` retains one final JSON result with redacted details. Resolve the reported storage problem without deleting existing files or recovery records.

Use the original card or CLI request to resume an interrupted installation; available local preparation or publication can finish offline without the original ZIP. A conflicting target, missing material, or pending real startup confirmation must be resolved through that original operation. Before unconfirmed recovery, the framework stops its own idle warmup component; active windows or other users keep recovery waiting. CLI success only verifies files. Preserve recovery records and temporary cleanup evidence; do not force a new install by deleting them. See [Interrupted installation and shared components](50-troubleshooting.md#interrupted-installation-and-shared-components) for cache, startup, rollback, and mixed-framework maintenance guidance.
