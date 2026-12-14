<h1 align="center">
  <img src="assets/brand/nexus-web-logo.svg" width="40" height="40" align="top" alt="">
  Nexus UI Web
</h1>

<p align="center">Modern web interfaces for Blender add-ons.</p>

<p align="center">
  <a href="#requirements"><img src="assets/readme/badges/blender.svg" alt="Blender 5.0.0 minimum on macOS and Windows" height="26"></a>
  <a href="#requirements"><img src="assets/readme/badges/macos.svg" alt="macOS on Apple silicon, arm64" height="26"></a>
  <a href="#requirements"><img src="assets/readme/badges/windows.svg" alt="Windows x64" height="26"></a>
  <a href="LICENSE"><img src="assets/readme/badges/license.svg" alt="Apache-2.0" height="26"></a>
</p>

<p align="center">
  <a href="#get-started"><strong>Get started →</strong></a> &nbsp; · &nbsp;
  <a href="#showcase">Examples</a> &nbsp; · &nbsp;
  <a href="#requirements">Requirements</a> &nbsp; · &nbsp;
  <a href="#documentation">Docs</a>
</p>

<p align="center"><sub><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> &nbsp; · &nbsp; <a href="https://nexusui.studio/">Website</a> &nbsp; · &nbsp; <a href="skill/nexus-ui-web/">AI authoring Skill</a> &nbsp; · &nbsp; <a href="https://github.com/AIGODLIKE/NexusUIWeb/issues">Issues</a></sub></p>

**Nexus UI Web is a web UI framework for Blender add-ons.** Design interfaces with **HTML, CSS and JavaScript**, write add-on logic in **Python**, and connect the two through actions and state updates.

Your interface runs in floating windows inside Blender editors. The framework handles window management, input and two-way communication. Explore the official examples, build from a template, or use the companion Skill to develop an add-on with AI assistance.

<a href="assets/readme/overview-en.svg">
  <img src="assets/readme/overview-en.svg" width="1920" alt="How Nexus UI Web works: web pages render inside Blender, with two-way communication between interface actions and Python logic.">
</a>

<p align="center"><a href="assets/readme/overview-en.svg">View the full diagram ↗</a> &nbsp; · &nbsp; <a href="assets/readme/overview-static.svg">Static diagram</a><br><sub>The animation illustrates data flow, not measured speed.</sub></p>

## Web design, connected to Blender

<table>
<tr>
<td width="50%" valign="top">
<h3>Your frontend</h3>
<p>Design tools with familiar web technologies. Ship the built pages and assets with your add-on.</p>
<a href="docs/en/entry.md">Local web apps&nbsp;→</a>
</td>
<td width="50%" valign="top">
<h3>Actions &amp; state</h3>
<p>Trigger Python actions from the page and send your add-on's data and state back to the interface.</p>
<a href="skill/nexus-ui-web/references/20-actions-and-state.md">Connect your logic&nbsp;→</a>
</td>
</tr>
<tr>
<td valign="top">
<h3>Floating tools</h3>
<p>Set window size, placement and transparency. Define draggable regions and opt into edge resizing; the page controls its responsive layout.</p>
<a href="skill/nexus-ui-web/references/30-windows-and-layout.md">Window design&nbsp;→</a>
</td>
<td valign="top">
<h3>File workflows</h3>
<p>Connect file drops, paste, import and export to your interface and build tools around your workflow.</p>
<a href="skill/nexus-ui-web/references/22-file-interaction.md">File interaction&nbsp;→</a>
</td>
</tr>
<tr>
<td valign="top">
<h3>Local iteration</h3>
<p>Enable page reloads when local files change and view the results inside Blender as you develop.</p>
<a href="docs/en/resource.md">Resource loading&nbsp;→</a>
</td>
<td valign="top">
<h3>Multiple add-ons</h3>
<p>Each add-on embeds its own framework copy. Copies share runtime services while keeping communication and resources isolated.</p>
<a href="docs/en/runtime.md">Runtime architecture&nbsp;→</a>
</td>
</tr>
</table>

## Showcase

The official examples ship with the complete source and demonstrate different Blender tools built with the same framework:

| Example source | Explore | Open in Blender |
| --- | --- | --- |
| [Floating UI](examples/demos/floating_ui/) | Minimal interface and window setup | 3D Viewport sidebar → Web → Example Windows |
| [Scene Sync](examples/demos/scene_sync/) | Scene data connected to a web interface | 3D Viewport sidebar → Web → Example Windows |
| [Texture Studio](examples/demos/texture_studio/) | Texture resources and file interaction | Shader Editor → right-click → Open Texture Studio |

[Explore all examples →](skill/nexus-ui-web/references/97-example-guide.md) Discover canvas, node and other interaction examples.

### Try the examples directly from source

Download the source, templates, official examples, and manuals from the project’s GitHub repository. The runtime includes its required third-party source materials. The website offers bilingual documentation, search and three interactive browser demos. The company download service supplies only runtime components and their shared installer manifest.

1. Open the [GitHub repository](https://github.com/AIGODLIKE/NexusUIWeb), choose **Code → Download ZIP**, and extract the archive. Follow the [installation guide](https://nexusui.studio/articles/guide-obtain.html?lang=en#examples) to name the source directory `nexus_web_ui`, place it in the current Blender installation's local extension repository, then refresh and enable **Nexus UI Web** in Preferences.
2. Go to **3D Viewport sidebar → Web**. If a matching runtime component is missing, install it from the download card. An existing compatible installation is reused.
3. Once the runtime is ready, select **Example Windows → Floating UI**, or try another example from the table above.

The current Mac runtime uses user approval and is not notarized by Apple. If macOS blocks the first downloaded installation, follow the [three approval steps](https://nexusui.studio/articles/guide-runtime.html?lang=en#online), then return to the open Blender download card, click Retry, and open an example after installation succeeds.

> For the offline installation guide, open `examples/panel/help-en.html` from the extracted source in your browser. **A source archive cannot be installed through Blender's Install from Disk.** The official examples run directly from source, with no need to build an installation package. There is no separate example installer.

The optional **AI assistant example** requires [separate setup](https://nexusui.studio/ai.html?lang=en#ai-assistant). Choose your own AI service, supply your own credentials and pay any usage charges directly to that provider. The basic examples need no AI service.

## Get started

### Build with AI assistance

The companion [Nexus UI Web Skill](skill/nexus-ui-web/) gives your AI tool an authoring workflow, templates and API references.

1. Use an AI tool that supports Skills and can read and edit local files. Install the **complete Skill directory** using that tool's supported method, keeping its guides, scripts, templates and license files together.
2. Ask the AI to confirm that it recognizes the Skill and give it the location of the complete framework source.
3. To bring an existing site into Blender, give the AI its URL or web project. Prefer the original frontend locally when a project is available. If you give a URL without choosing a mode, the AI should ask whether to keep the files locally or open the live site inside Blender. Name an interaction to try in Blender. For an offline version, check that interaction from the first launch without internet access. See the [web migration guide](skill/nexus-ui-web/references/14-web-migration.md).

You can also describe a new interface, share a design reference, or ask the AI to extend an existing add-on.

See the [AI authoring guide](https://nexusui.studio/articles/guide-ai-start.html?lang=en#skill) for details. This workflow uses your own AI development tool; it does not require enabling the AI assistant example inside Blender.

### Develop an add-on yourself

1. Copy the [starter template](skill/nexus-ui-web/assets/plugin-template/) into a new add-on directory. Follow the [creation guide](skill/nexus-ui-web/references/10-create-addon.md) to set its name and identifiers.
2. Use the [framework-copy tool](skill/nexus-ui-web/scripts/copy_framework.py) to copy the framework files allowed by the template manifest from this repository, then write your page and Python logic.
3. Enable and check your add-on in Blender. Follow the [delivery guide](skill/nexus-ui-web/references/40-packaging-and-delivery.md) to prepare its file list and installation package.

For example, declare a centered, transparent window in the template:

```python
from .nexus_web import web

spec = web.window(
    web.local_app("web/index.html"),
    title="My Blender Tool",
    size=web.window_size((640, 420)),
    placement=web.window_placement("center"),
    transparent=True,
)
```

This declares a window; it does not open one by itself. Start from the [complete template](skill/nexus-ui-web/assets/plugin-template/__init__.py) and keep its registration, binding, window toggling and cleanup logic. The page path is relative to the resource root supplied when binding the add-on.

For an existing add-on, follow the [integration guide](skill/nexus-ui-web/references/31-integrate-existing-addon.md). See [resource loading](docs/en/resource.md) for frontend build and page resource requirements.

**Embed the framework in your own add-on** and use the public interfaces in `nexus_web` and `nexus_web.web`. The official examples are for exploration and learning; you do not need to copy them into your add-on.

## Requirements

| Component | Requirement |
| --- | --- |
| Blender | Minimum **5.0.0 on macOS and Windows** |
| Platform | **macOS on Apple silicon (arm64)** or **Windows x64**; no Intel Mac or Linux runtime |
| Your add-on | Embedded framework + local page assets |
| Runtime component | A matching component, installed separately and shared by the user's add-ons |

If the runtime is missing or incompatible, install it from the built-in download card or use a matching local runtime ZIP offline. Displaying the missing-runtime card does not access the network; online download and installation start only after your confirmation. An existing compatible installation is reused.

When a usable runtime is installed, an add-on is bound to the framework and Blender allows network access, the framework may check ACGGIT's download service for compatible updates in the background. This applies to all installation sources, including online downloads, local ZIPs, source-development installs and installations with incomplete origin records. Checking only retrieves download information; it does not automatically download or install anything. Installation or updates still require your confirmation. Local ZIP installation itself remains offline; being offline or disabling Blender's network access does not prevent continued use of an existing usable runtime. See [runtime architecture](docs/en/runtime.md) for installation details.

Local interfaces need no running development server. Online services used by a page still need a network connection. **The Blender bridge is available to trusted local pages; development-server and remote pages do not receive it.**

The framework version in this source tree is defined by the `version` field in [`blender_manifest.toml`](blender_manifest.toml); runtime components are versioned independently per platform rather than sharing the framework version. During 0.x, only the latest formal release is maintained, with no compatibility guarantee between versions or from 0.x to 1.0. Read the [version and compatibility policy](docs/en/runtime.md#extension-registration) before upgrading.

## Documentation

| Build an add-on | Understand the framework |
| --- | --- |
| [Create a new add-on](skill/nexus-ui-web/references/10-create-addon.md) | [Public entry points and lifecycle](docs/en/entry.md) |
| [Actions and state](skill/nexus-ui-web/references/20-actions-and-state.md) | [Communication protocol](docs/en/protocol.md) |
| [Windows](skill/nexus-ui-web/references/30-windows-and-layout.md) · [Files](skill/nexus-ui-web/references/22-file-interaction.md) | [Input handling](docs/en/input.md) · [Resource boundaries](docs/en/resource.md) |
| [Python API](skill/nexus-ui-web/references/95-python-api-reference.md) · [Page SDK](skill/nexus-ui-web/references/96-page-sdk-reference.md) | [Architecture map](docs/en/map.md) · [All documentation](docs/en/README.md) |

Use [GitHub Issues](https://github.com/AIGODLIKE/NexusUIWeb/issues) for bug reports and questions. The project does not provide dedicated support or response-time commitments.

## Repository at a glance

<details>
<summary><strong>Source, examples and development tools</strong></summary>

| Location | Purpose |
| --- | --- |
| [nexus_web/](nexus_web/) | Framework source to embed in your add-on through the copy tool |
| [examples/](examples/) | The official example add-on, together with the root extension |
| [skill/nexus-ui-web/](skill/nexus-ui-web/) | AI authoring workflow, templates, scripts and API references |
| [docs/](docs/en/README.md) | Development and architecture documentation in English and Chinese |
| [qa/](qa/) | Framework maintenance checks; see [GATE.md](GATE.md) |

Example internals and maintainer tools are not public interfaces or framework dependencies to copy into an add-on.

First-time framework maintainers should start with [development setup](docs/en/gate.md#first-time-development-setup), then add platform compile tools only when needed. Add-on authors and ordinary users follow the workflows above.

</details>

## Relationship to NexusUI

Nexus UI Web grew out of NexusUI's Web work and can be used independently. An add-on may use both frameworks in separate windows. See the [entry documentation](docs/en/entry.md) for integration and coexistence details.

## License and acknowledgments

The framework, official examples and runtime components are free. Project-owned source is available under [Apache-2.0](LICENSE). ACGGIT licenses its code in new standalone runtimes solely under Apache-2.0. Previously distributed versions retain their original notices. The complete Blender extension and official examples distributed as part of it are provided under [GPL-3.0-or-later](COPYING), including when enabled directly from the source repository. See [NOTICE](NOTICE.md) for the scope of each grant. Third-party software and assets retain their own licenses and copyright notices. NOTICE also defines the scope for artwork and branding; the code license does not grant trademark rights or official endorsement.

When distributing an add-on embedding the framework, preserve license and third-party notices and provide corresponding editable source and necessary build materials. See the [delivery guide](skill/nexus-ui-web/references/40-packaging-and-delivery.md) for the requirements.

Thanks to **Blender, CEF, Chromium** and the open-source projects behind these tools. The official examples also use Excalidraw, React Flow, Three.js and other projects. See the [third-party license index](THIRD_PARTY_LICENSES.md) for attribution.

---

<p align="center"><a href="#get-started">Build your add-on</a> &nbsp; · &nbsp; <a href="#documentation">Read the docs</a> &nbsp; · &nbsp; <a href="README.zh-CN.md">简体中文</a></p>
