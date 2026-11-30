# Third-Party License Index

This file is an index. The complete component-level notice files remain the
authoritative records for the corresponding distributed files. Third-party works retain their own terms under every project distribution.

## Included Components

| Component | Location | License Record |
| --- | --- | --- |
| Nexus Web framework and runtime boundary | `nexus_web/` | `nexus_web/THIRD_PARTY_LICENSES.md` |
| Windows symbol resolver, Zydis/Zycore, Zig and attributed runtime code | `nexus_web/native/symbols/blender_pdb_resolver/` | [Complete resolver notices](nexus_web/native/symbols/blender_pdb_resolver/THIRD_PARTY_LICENSES.md) |
| Infinite Canvas, Excalidraw, React family, fonts | `examples/demos/infinite_canvas/web/` | `THIRD_PARTY_LICENSES.txt` |
| Node Studio, React Flow, React family, D3 family | `examples/demos/node_studio/web/` | `THIRD_PARTY_LICENSES.txt` |
| Nexus Agent, React family, Lucide, Feather | `examples/demos/nexus_agent/web/` | `THIRD_PARTY_LICENSES.txt` |
| Texture Studio, Three.js r182 (includes Mapbox Earcut 3.0.2), Poly Haven Studio Small 09 HDRI | `examples/demos/texture_studio/web/` | `THIRD_PARTY_LICENSES.txt` |
| Blender Community Badge | Holographic Card and Interaction Lab examples | Official Blender Foundation community badge; see the notice below |
| Website Blender icons | `website/assets/blender-icons/` | `来源.md`, `COPYING`, and `GPL-license.txt` in that directory; also see `website/THIRD_PARTY_LICENSES.md` |
| macOS and Windows CEF/Chromium runtime | separately distributed runtime package | The project licenses applicable to the release and its runtime notice, CEF license, and Chromium credits must be carried inside each distributed package; Windows also carries its audited component manifest, Windows notice, and DirectX Shader Compiler license records |

The Nexus Agent setup script downloads its locked Python bridge dependencies,
including the MIT-licensed `keyring` connector used for the macOS Keychain and
Windows Credential Locker. Those installed packages are not copied into this
repository or the Blender extension package and retain their own upstream
license metadata. A separately distributed bridge environment or offline
dependency bundle needs its own component-level license records.

The optional scene integration targets the Blender lab's Blender MCP project:
https://projects.blender.org/lab/blender_mcp. Its source, Blender add-on and
dependencies are obtained separately by the user, not bundled by Nexus Agent.
The source must expose the `mcp/` Python project and matching Blender tools;
other projects with the same name are not interchangeable. Preserve upstream
licenses when distributing those components separately.

The AI API is a separately configured service; no API key or usage
credit is included. See the bundled `examples/panel/help-en.html#agent` and
the assistant's Settings for preparation, data flow, local storage and costs.
Model selection follows the current service API names, not a permanently pinned
underlying model. Service terms and brand permissions remain separate from the
software licenses in this index.

Project-owned visual materials and their reuse terms are listed in `NOTICE.md`.
The independently extracted Skill carries its own `LICENSE` and `NOTICE.md`;
the independently deployed website carries `LICENSE`, `NOTICE.md` and
`THIRD_PARTY_LICENSES.md`. Preserve these files with their respective deliveries.

## Blender Community Badge

The Holographic Card and Interaction Lab examples use the unmodified official
orange Blender Community Badge published by the Blender Foundation. Interaction
Lab embeds the same PNG bytes in its JavaScript; it is not a separate
asset.

- Official source: https://download.blender.org/branding/community/blender_community_badge_orange.png
- SHA-256: `0fd623185c2e636d3b1edcd6b711c4e1e909246720dcc3850943482a7c2b45f0`
- Blender logo and trademark guidelines: https://www.blender.org/about/logo/

Blender and the Blender logo are trademarks of the Blender Foundation. The
badge is used only to identify Blender community content. Nexus UI Web and
ACGGIT are independent from the Blender Foundation and are not affiliated
with, sponsored by, endorsed by, or officially approved by the Blender
Foundation. The project's software licenses do not grant rights in the Blender name,
logo, badge, or other Blender Foundation trademarks.

## Distribution Scope

This index describes the components in the source repository. Each runtime
artifact carries its required legal files. New standalone releases include
the matching FFmpeg source, CEF build driver and patches alongside their notices.

Nexus Agent does not preconfigure an AI provider or model. Users review their
chosen provider's terms, privacy policy and pricing before connecting; those
service terms are separate from the software licenses listed here.

Runtime package verification uses the pinned CEF input and its recorded file
identities. A Windows sidecar obtained separately from that distribution needs
its own source record and applicable notice.
