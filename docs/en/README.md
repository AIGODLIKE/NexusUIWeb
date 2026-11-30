# Nexus UI Web Documentation

These documents introduce public entry points, resource permissions, window input, the communication protocol, runtime architecture, and quality checks for add-on authors and framework contributors. For practical add-on workflows and templates, see the [Skill reference material](../../skill/nexus-ui-web/SKILL.md).

The Chinese maintenance documents under `../zh/` are the source of truth. Update the corresponding English translation in the same change and check both languages before release; they are not maintained independently.

Interfaces and runtime behavior correspond to the framework version in this repository. Architecture documents explain the implementation and its boundaries; the quality-check entry point is [GATE.md](../../GATE.md).

## Repository Boundary

The repository's root extension and [`examples/`](../../examples/) together form the complete official example add-on for learning and maintenance. They are not part of the formal `nexus_web/` framework and are not public API. Add-on authors should copy the formal `nexus_web/` framework directory, not copy or depend on the example and maintenance implementations under `examples/`.

## Reading Order

1. [entry.md](entry.md): product positioning and a minimal working example, public entry points, plugin binding, window and browser control, the WebUI bridge, Resource IO usage, and the Core / Web coexistence boundary.
2. [map.md](map.md): how the repository is layered, what each directory owns, the dependency direction of `runtime/` subdomains, and placement decisions for new code.
3. [resource.md](resource.md): local pages, dev servers, remote HTTPS pages, resource-root isolation, navigation validation, the WebUI trust boundary, and Resource IO permissions and lifecycle.
4. [input.md](input.md): size, viewport, placement, host position, transparent hit-testing, page dragging, pointer, keyboard, IME, and resize / DPI boundaries.
5. [protocol.md](protocol.md): the trusted local WebUI bridge, request / response, host messages, helper control, the upstream event channel, browser state, and error sanitization.
6. [runtime.md](runtime.md): Web's own provider, host, runtime, helper, native bridge, runtime packages, test/distribution packages, missing-package boundaries, platform identity, and acceptance criteria.
7. [gate.md](gate.md): first-time maintainer development setup, the two source-level gates `precise` / `full`, path escalation rules, static red lines, the QA layout, and test/distribution package boundaries.

## Maintenance File Set

The formal `docs/` maintenance set contains the Chinese main index, this English index, seven Chinese source-of-truth documents, and their seven English translations:

- [../README.md](../README.md)
- [../zh/入口边界.md](../zh/入口边界.md)
- [../zh/架构地图.md](../zh/架构地图.md)
- [../zh/资源权限.md](../zh/资源权限.md)
- [../zh/窗口输入.md](../zh/窗口输入.md)
- [../zh/通信协议.md](../zh/通信协议.md)
- [../zh/运行架构.md](../zh/运行架构.md)
- [../zh/质量门禁.md](../zh/质量门禁.md)
- [README.md](README.md)
- [entry.md](entry.md)
- [map.md](map.md)
- [resource.md](resource.md)
- [input.md](input.md)
- [protocol.md](protocol.md)
- [runtime.md](runtime.md)
- [gate.md](gate.md)

The Chinese documents remain the maintenance source of truth. The English documents are corresponding translations and do not form a second source of truth.

## Documentation Boundaries

Architecture and protocol documents describe current interfaces, mechanisms, and limitations, with source locations for contributors. Base environment preparation and quality-check procedures are covered in [gate.md](gate.md#first-time-development-setup); platform compile tools and SDK preparation are covered in [runtime.md](runtime.md#maintainer-compile-setup). Practical usage workflows are covered by the Skill references.

Source checks, platform builds, and real Blender validation cover different behavior; see [full mode](gate.md#full-mode). Keep translations, indexes, and local links synchronized. Existing contract tests check the formal document set and paired section structure.
