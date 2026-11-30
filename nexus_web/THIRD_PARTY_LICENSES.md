# Nexus Web Third-Party Boundaries

The ACGGIT-owned framework code is covered by the adjacent `LICENSE` and
`NOTICE.md`. The following third-party boundaries retain their own terms.

## CEF and Chromium runtime

Nexus Web pins CEF and Chromium separately for each runtime platform:

- macOS arm64: CEF `150.0.21+ga61e9a5+chromium-150.0.7871.255` and Chromium `150.0.7871.255`;
- Windows x64: CEF `150.0.22+gc1a097e+chromium-150.0.7871.256` and Chromium `150.0.7871.256`.

The large local CEF SDK, downloads, caches, and build outputs are not repository source.

Every separately distributed runtime package must include:

- the Nexus UI Web licenses applicable to that release, as identified in its runtime notice;
- the Nexus UI Web runtime copyright and license notice;
- the CEF license copied from the exact CEF binary distribution; and
- Chromium third-party credits copied from the exact CEF binary distribution.

Starting with macOS 0.2.17 and Windows 0.2.15, the licenses directory also
contains the matching Chromium FFmpeg sources and the CEF build driver and
patches. The platform notice identifies the upstream revisions.

Windows x64 runtime packages additionally include the audited component
manifest, Windows-specific third-party notice, and DirectX Shader Compiler
license records. Package creation verifies the pinned size and SHA-256 of every
top-level CEF/Chromium runtime binary and resource listed in that manifest.
Those files are maintained under `cef/packaging/` and are copied into the
runtime package; they do not make the large local CEF SDK repository source.

The pinned download URLs and SHA-256 values are recorded in
`cef/cef_version.toml`.

## Windows symbol resolver

The Windows resolver includes the vendored Zydis/Zycore decoder-only
amalgamation, Zig standard and compiler runtime code, selected MinGW-w64
startup and C compatibility code, and attributed musl/FreeBSD/Sun and LLVM
mathematical code. Compiler-header notices and their individual exceptions
are retained with those runtime notices. The complete copyright, license
texts, source versions and applicable boundaries are in:

[Windows resolver notices](native/symbols/blender_pdb_resolver/THIRD_PARTY_LICENSES.md)
