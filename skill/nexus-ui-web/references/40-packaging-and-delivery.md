# 40 Packaging and Delivery

A framework upgrade does not by itself require a new runtime component. Use the existing installer to check platform, CEF/Chromium, protocol and bridge ABI compatibility; retain a compatible installed component or original official ZIP. Its recorded framework version describes the original build, so do not relabel it or edit its proof. Framework preload resources travel with `nexus_web/` and are installed automatically before trusted page scripts; authors must not load them from HTML.

## When to use

Use this when a finished add-on needs to be packaged as a ZIP for a colleague or user, or prepared for release. **Packaging is not simply compressing a directory** —it must use Blender's official extension build entry point.

## Steps

### 1. Pre-delivery checks (complete every item)

| # | Check | Requirement |
|---|---|---|
| 1 | auto_reload | Confirm it is disabled (omit it from the template's local_app or set auto_reload=False; remember to turn it off if it was enabled during development) |
| 2 | Page obligations | Run `python3 <skill-directory>/scripts/check_page.py <add-on-directory>` and resolve errors. `coverage_complete` applies to local static checks. Manually verify unresolved local entries. Open and operate each declared remote or development-server page (`nonlocal_windows`) in Blender. Transparent local windows need hit, drag and close checks. Use `--allow` only for an explicit user exception or the verified external toggle in reference 13 |
| 3 | Dependencies | Review `remote_resources` and verify any network access the plugin requires. Disclose that requirement. For an offline deliverable, add `--offline` to flag declared remote websites and recognized online assets, then exercise the promised features offline. For a loopback page or assets listed under `loopback_resources`, verify the required service is running on the recipient’s computer. Prefer local, versioned offline dependencies and preserve the licenses of bundled files; **an incompatible license means stop and tell the user** |
| 4 | Version | Use the add-on's three-segment release version; use a new version for changed content already distributed under an earlier one, and do not alter the embedded framework's version or generated identity |
| 5 | Manifest | `[build] paths` match the actual runtime files; list every new Python file; include only production static output from the frontend build, not the source project, dependency directories, or build caches |
| 6 | Syntax | Run `python3 -m py_compile` on every `.py` file in the add-on—a single typo can break the entire add-on, and this check is inexpensive |
| 7 | Local generated files | After the syntax check, delete the `__pycache__` directories it generated; `.DS_Store`, `node_modules`, and frontend caches must also stay out of the package (do not rely only on the tool's default exclusions) |
| 8 | Size | Check the size of `web/`—if `vendor` is unusually large (for example, more than 20 MB, often caused by full font or texture sets), tell the user |

### 2. Official build and validation

Use Blender's built-in extension commands (run them in a terminal; `blender` is the path to the Blender executable):

```bash
blender --factory-startup --offline-mode --command extension build --source-dir /path/my_addon --output-dir /output-directory
blender --factory-startup --offline-mode --command extension validate /output-directory/my_addon-0.1.0.zip
```

Keep `--factory-startup --offline-mode` before `--command`: building and validating do not need the user's scene, preferences, enabled add-ons, or network access. Without factory startup, unrelated enabled add-ons can run during a command, contact their services, and write preferences. For explicitly isolated acceptance, also point `BLENDER_USER_CONFIG`, `BLENDER_USER_SCRIPTS`, `BLENDER_USER_DATAFILES`, and `BLENDER_USER_EXTENSIONS` at task-owned directories for each Blender command. Never save factory preferences over the user's normal configuration.

- `build` produces a ZIP strictly from the `[build] paths` allowlist (**files not listed in the manifest do not enter the package**) and validates the manifest during the build; `validate` checks the built artifact again; use `blender --help` for parameter details;
- List each production file under `web/` individually, as with framework files. A `web/` directory entry alone does not recursively include its contents; add new HTML, CSS, JavaScript and other assets to `[build] paths`. After a framework upgrade, update the manifest section from the new framework copy (do not maintain it by hand; generate it from the current framework manifest's path set);
- Preserve the framework's `runtime/preload_resources/` files and generated `identity/preload_resources.json` together with its build identity. This includes the local-page MIME data; keep it with the scripts and do not edit it independently. They are included by the official copy workflow and template manifest; do not edit or omit them, or ask the add-on to load them manually. Quit Blender before replacing the embedded framework;
- Keep frontend source projects and dependency directories outside the per-file production allowlist; only list the built assets used by the page;
- After `build`, list the actual ZIP contents. Confirm that all production page resources are present, and that frontend source, package-manager files, `node_modules`, source maps, and build caches are absent. The manifest text alone cannot prove that the package boundary is correct.

### 3. Installation acceptance

Install the ZIP on a clean machine or in an explicitly isolated test configuration and test it: Preferences → Extensions → Install from Disk → Enable → Open the window → exercise the core functions once. Without the user's explicit consent, do not uninstall or overwrite an older add-on in a normal user environment. Treat the package as delivered only after this isolated installation check passes.

### 4. Licenses and corresponding source

Keep the template's root GPL `LICENSE` and `NOTICE.md`, the embedded framework's Apache 2.0 `LICENSE`, `NOTICE.md` and applicable third-party records, and any notices added for the plugin's own dependencies. Use the actual add-on maintainer and feedback destination, while preserving upstream ACGGIT attribution. Describe actual file, network and clipboard uses in the manifest, and keep the supported platform list accurate (reference 10).

For distribution under the project's GPL-compatible embedding route, also provide the corresponding preferred editable source and material needed to rebuild the distributed GPL-covered work: Python and page source, frontend source projects, dependency manifests and lockfiles, necessary build scripts/configuration, and the exact framework source. Excluding the frontend project from the installation ZIP does not remove this source-delivery requirement. Provide it separately with the delivery or through an accessible, version-specific source location. A minified bundle alone, a changing main branch, or a private repository inaccessible to recipients is insufficient. Do not include credentials, personal settings, caches or `node_modules` in the source delivery.

The copied `nexus_web/` is an installation subset, not the complete framework source delivery: it includes compiled native bridges and the Windows symbol resolver, while `copy_framework.py` omits their development sources and build tools. Obtain the matching repository source snapshot, including the relevant `nexus_web/native/` sources, `nexus_web/build_scripts/`, build configuration and pinned third-party inputs. Match its release version, generated framework identity, and compiled-file hashes to the embedded copy. Keep these rebuild materials in the separate source delivery, not in the plugin installation ZIP.

Apache-licensed framework code may be reused under Apache 2.0. When distributing it as part of a Blender add-on under this project's embedding route, provide the combined add-on under the GPL while retaining its Apache notices. Record modifications and their dates as applicable. Both licenses allow paid distribution, and private use without distribution does not require publishing the source to everyone. Third-party works retain their own licenses, and names or logos do not imply endorsement or a trademark grant. Read the accompanying GPL text and [GNU's plugin guidance](https://www.gnu.org/licenses/gpl-faq.en.html#GPLPlugins) for the actual combination; do not infer licensing solely from directory or process separation.

ACGGIT licenses its code in new standalone runtimes solely under Apache-2.0; third-party components retain their own licenses. Previously distributed packages retain their own notices. When redistributing a runtime component separately, preserve its legal files and supply the exact corresponding source/build information for its GPL-covered portions. Verify the license and source location against that exact package. For a public download, make the matching source available next to the binary download without an additional charge. Missing source material is a concrete delivery gap to resolve before public distribution.

### 5. Explain first use

Before delivery, verify the embedded framework's support status against confirmed official release information (reference 00). During 0.x only the latest formal version is maintained, and formal 1.0 retires all 0.x. An old package that works on the author's machine does not guarantee that recipients can still download its runtime. If the target is confirmed retired, explain the need for an authorized framework upgrade before promising a working download; if release status is unknown, report that gap. Do not remove corresponding source or license materials as part of runtime retirement.

The recipient needs a supported Blender, the add-on and a matching runtime component. A missing or incompatible component can show the download card after binding; choose **Download & Install**, or **Local Package…** for an official local ZIP. An already compatible installation is reused without requiring a first-use card. The card itself does not access the network, and local ZIP installation is offline. The authoring Skill and optional intelligent-assistant environment are separate and are not prerequisites for ordinary window use.

## Build command example

```bash
# macOS example (Blender is under /Applications)
/Applications/Blender.app/Contents/MacOS/Blender --factory-startup --offline-mode --command extension build --source-dir ~/projects/my_addon --output-dir ~/Desktop
/Applications/Blender.app/Contents/MacOS/Blender --factory-startup --offline-mode --command extension validate ~/Desktop/my_addon-0.1.0.zip
# Then test it on the target machine once
```

## Common mistakes

1. **Manually compressing a directory as the delivery package** —this bypasses the manifest allowlist and validation; always use the official build command.
2. **Leaving files out of the manifest** —the page returns 404 or functionality is missing; compare against the package contents after the build.
3. **Delivering with auto_reload enabled** —the user's machine will scan and refresh the page unnecessarily.
4. **Promising offline use while relying on online resources** —bundle the required resources locally or accurately state and verify the online requirement.
5. **Skipping license review** —stop and tell the user if a license is incompatible; do not ship after adding only a brief warning.
6. **Checking only the manifest instead of the actual ZIP** —missing file entries can omit required assets, while unwanted entries can include development files; inspect the package contents after the build.
