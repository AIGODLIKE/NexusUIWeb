"""Nexus UI Web demo catalog: ordered registry of showcase windows.

The catalog is the single source of truth for the entries the N panel
exposes as buttons. Humans edit the small declaration table; the module
then derives the runtime catalog entries used by the formal
``nexus_web.windowing.open_window(...)`` path.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypeAlias

from ..shared import _surface_adapter
from ..shared._web_protocols import WebPackageLike, WebWindowSpecLike
from . import _user_pages

DemoPlacementDeclaration: TypeAlias = tuple[str, int | float, int | float]

_WebModules: TypeAlias = tuple[
    WebPackageLike,
    Callable[..., object],
    Callable[..., WebWindowSpecLike],
]


def _web_modules() -> _WebModules | None:
    """Lazy-load the optional ``web`` package symbols used by the catalog."""

    web_module = _surface_adapter.import_web_package()
    contracts = _surface_adapter.import_web_contracts_module()
    if web_module is None or contracts is None:
        return None
    return (
        web_module,
        contracts.WebLocalApp,
        contracts.WebWindowSpec,
    )


_PANEL_PLUGIN_ID = "nexus_web.examples.demo"

_DEMO_MAX_WIDTH = 4096
_DEMO_MAX_HEIGHT = 4096
_DEMO_MIN_WIDTH = 64
_DEMO_MIN_HEIGHT = 64
_DEFAULT_DEMO_PLACEMENT: DemoPlacementDeclaration = ("center", 0, 0)


def _webui_root() -> Path:
    return Path(__file__).resolve().parents[1]


@dataclass(frozen=True, slots=True)
class DemoPageDeclaration:
    key: str
    label: str
    icon: str
    path: str
    window_size: tuple[int, int]
    title: str | None = None
    debug_label: str | None = None
    transparent: bool | None = None
    placement: DemoPlacementDeclaration | None = None
    user_page: bool = True
    action_bridge: bool = False
    i18n_domain: str | None = None
    show_in_panel: bool = True
    external_files: bool = False
    external_file_accept: tuple[str, ...] = ()
    resource_io_import_sources: tuple[str, ...] = ()
    export_accept: tuple[str, ...] = ()
    auto_fit: bool = False
    resizable: bool = False
    minimum_size: tuple[int, int] | None = None


_DEMO_DECLARATIONS: tuple[DemoPageDeclaration, ...] = (
    DemoPageDeclaration(
        key="interaction_lab",
        label="Interaction Lab",
        icon="URL",
        path="demos/interaction_lab/web/index.html",
        window_size=(720, 468),
        title="Nexus UI Web · Interaction Lab",
        debug_label="Nexus UI Web interaction lab demo",
        action_bridge=True,
        i18n_domain="interaction_lab",
    ),
    DemoPageDeclaration(
        key="floating_ui",
        label="Floating UI",
        icon="SHADING_RENDERED",
        path="demos/floating_ui/web/index.html",
        window_size=(980, 620),
        title="Nexus UI Web · Floating UI",
        debug_label="Nexus UI Web floating interface demo",
        i18n_domain="floating_ui",
    ),
    DemoPageDeclaration(
        key="scene_sync",
        auto_fit=True,
        minimum_size=(340, 360),
        label="Scene Sync",
        icon="OUTLINER_OB_MESH",
        path="demos/scene_sync/web/index.html",
        window_size=(460, 760),
        title="Nexus UI Web · Scene Sync",
        debug_label="Nexus UI Web scene synchronization demo",
        placement=("position", 284, 236),
        user_page=False,
        i18n_domain="scene_sync",
    ),
    DemoPageDeclaration(
        key="framework_tour",
        label="Framework Tour",
        icon="HELP",
        path="demos/framework_tour/web/index.html",
        window_size=(420, 680),
        title="Nexus UI Web · Framework Tour",
        debug_label="Nexus UI Web framework tour demo",
        user_page=False,
        action_bridge=True,
        i18n_domain="framework_tour",
    ),
    DemoPageDeclaration(
        key="texture_studio",
        label="Texture Studio",
        icon="IMAGE_DATA",
        path="demos/texture_studio/web/index.html",
        window_size=(1170, 720),
        title="Nexus UI Web · Texture Studio",
        debug_label="Nexus UI Web texture studio demo",
        transparent=True,
        user_page=False,
        action_bridge=True,
        i18n_domain="texture_studio",
        show_in_panel=False,
    ),
    DemoPageDeclaration(
        key="infinite_canvas",
        auto_fit=True,
        resizable=True,
        minimum_size=(640, 360),
        label="Infinite Canvas",
        icon="NODETREE",
        path="demos/infinite_canvas/web/index-external-files-ready-v3.html",
        window_size=(1180, 760),
        title="Nexus UI Web · Infinite Canvas",
        debug_label="Nexus UI Web infinite canvas Excalidraw demo",
        user_page=False,
        i18n_domain="infinite_canvas",
        resource_io_import_sources=("drop", "paste_files", "pick_files"),
        export_accept=("application/vnd.excalidraw+json", "image/png", "image/svg+xml"),
        external_file_accept=(
            "application/vnd.excalidraw+json",
            "application/json",
            "image/png",
            "image/jpeg",
            "image/webp",
            "image/gif",
            "image/svg+xml",
        ),
    ),
    DemoPageDeclaration(
        key="node_studio",
        auto_fit=True,
        resizable=True,
        minimum_size=(640, 400),
        label="Node Studio",
        icon="NODETREE",
        path="demos/node_studio/web/index.html",
        window_size=(1180, 760),
        title="Nexus UI Web · Node Studio",
        debug_label="Nexus UI Web node studio demo",
        transparent=True,
        user_page=False,
        i18n_domain="node_studio",
    ),
    DemoPageDeclaration(
        key="nexus_agent",
        auto_fit=True,
        minimum_size=(400, 440),
        label="Nexus Agent",
        icon="SOLO_ON",
        path="demos/nexus_agent/web/index.html",
        # 508x788 = the page's 480x760 content card plus the 14px transparent
        # breathing gutter on each side (see #root padding in the page CSS).
        window_size=(508, 788),
        title="Nexus Agent",
        debug_label="Nexus UI Web agent chat demo",
        # The page ships data-nexus-window/drag/no-drag declarations (left
        # rail and header are host drag handles); CSS drag regions only join
        # hit adjudication in an effective-transparent window. The page paints
        # an opaque floating card and leaves the 14px gutter transparent, so
        # the viewport shows through around the card and gutter clicks fall
        # through to Blender.
        transparent=True,
        user_page=False,
        i18n_domain="nexus_agent",
    ),
    DemoPageDeclaration(
        key="holographic_card",
        label="Holographic Card",
        icon="FILE_IMAGE",
        path="demos/holographic_card/web/index.html",
        window_size=(640, 760),
        title="Nexus UI Web · Holographic Card",
        debug_label="Nexus UI Web holographic card demo",
        transparent=True,
        user_page=False,
        i18n_domain="holographic_card",
    ),
    DemoPageDeclaration(
        key="voxel_world",
        auto_fit=True,
        minimum_size=(300, 420),
        label="Voxel World",
        icon="MESH_GRID",
        path="demos/voxel_world/web/index.html",
        # 321 ≈ 428 * 3/4 (user-requested width reduction); the card CSS
        # clamps itself to the viewport, so the 14px transparent gutter is
        # preserved on each side. 720px height fits the whole control set.
        window_size=(321, 720),
        title="Nexus UI Web · Voxel World",
        debug_label="Nexus UI Web voxel world demo",
        # The page declares data-nexus-window/drag (rounded card + header
        # drag handle); CSS drag regions only join hit adjudication in an
        # effective-transparent window, so this demo must stay transparent.
        transparent=True,
        action_bridge=True,
        i18n_domain="voxel_world",
        user_page=False,
    ),
)


def _declaration_by_key(key: str) -> DemoPageDeclaration | None:
    for declaration in _DEMO_DECLARATIONS:
        if declaration.key == key:
            return declaration
    return None


def _builtin_demo_page_path(relative_path: str) -> Path | None:
    path = _webui_root() / relative_path
    if not path.is_file():
        return None
    return path


def _demo_page_config(declaration: DemoPageDeclaration) -> tuple[Path, str] | None:
    if declaration.user_page:
        user_config = _user_pages.get_user_page_config(declaration.key)
        user_page = _user_pages.get_user_page_full_path(declaration.key)
        if user_config is not None and user_page is not None and user_page.is_file():
            return user_config
    builtin_page = _builtin_demo_page_path(declaration.path)
    if builtin_page is None:
        return None
    return (builtin_page.parent, builtin_page.name)


def _root_id_for_key(key: str) -> str:
    return f"webui-{key}"


def _debug_label_for_key(key: str) -> str:
    declaration = _declaration_by_key(key)
    if declaration is not None and declaration.debug_label is not None:
        return declaration.debug_label
    return f"Nexus UI Web {key} Web window demo"


def _bounded(width: int, height: int) -> tuple[int, int]:
    return (
        max(_DEMO_MIN_WIDTH, min(_DEMO_MAX_WIDTH, width)),
        max(_DEMO_MIN_HEIGHT, min(_DEMO_MAX_HEIGHT, height)),
    )


@dataclass(frozen=True, slots=True)
class DemoWindowSizePlan:
    width: int
    height: int


def demo_size_plan(
    *,
    target: str,
    width: int | None = None,
    height: int | None = None,
) -> DemoWindowSizePlan:
    """Resolve the CSS viewport size used for a demo Web window."""

    if width is not None and height is not None:
        bounded_width, bounded_height = _bounded(width, height)
        return DemoWindowSizePlan(
            width=bounded_width,
            height=bounded_height,
        )
    entry = get_entry(target)
    default_width, default_height = entry.window_size
    return DemoWindowSizePlan(
        width=default_width,
        height=default_height,
    )


@dataclass(frozen=True, slots=True)
class WebUIDemoCatalogEntry:
    """One N-panel showcase window declaration."""

    key: str
    label: str
    icon: str
    debug_label: str
    spec: WebWindowSpecLike | None
    placement: object | None = None
    root_id: str = ""
    window_size: tuple[int, int] = (1200, 675)
    action_bridge: bool = False
    i18n_domain: str | None = None
    show_in_panel: bool = True

    @property
    def bridge_required(self) -> bool:
        return self.action_bridge or self.i18n_domain is not None


def _demo_window_placement(web: WebPackageLike, declaration: DemoPageDeclaration) -> object | None:
    name, arg_x, arg_y = _DEFAULT_DEMO_PLACEMENT if declaration.placement is None else declaration.placement
    # "position" declarations pin the window to exact area coordinates (the
    # values shown by the panel's position-calibration readout); every other
    # name is an anchor placement with (x, y) margins.
    if name == "position":
        return web.window_position(arg_x, arg_y)
    return web.window_placement(name, margin=(arg_x, arg_y))


def _build_entry(declaration: DemoPageDeclaration) -> WebUIDemoCatalogEntry | None:
    modules = _web_modules()
    if modules is None:
        return None
    web, WebLocalApp, WebWindowSpec = modules
    page_config = _demo_page_config(declaration)
    if page_config is None:
        return None
    root, relative_path = page_config
    app = WebLocalApp(path=relative_path, root=root, auto_reload=True)
    debug_label = _debug_label_for_key(declaration.key)
    placement = _demo_window_placement(web, declaration)
    external_files = _external_files_policy(web, declaration)
    resource_io = _resource_io_policy(web, declaration)
    return WebUIDemoCatalogEntry(
        key=declaration.key,
        label=declaration.label,
        icon=declaration.icon,
        debug_label=debug_label,
        placement=placement,
        spec=WebWindowSpec(
            app=app,
            size=web.window_size(
                declaration.window_size,
                minimum=declaration.minimum_size,
                resizable=declaration.resizable,
                auto_fit=declaration.auto_fit,
            ),
            title=declaration.title,
            placement=placement,
            transparent=declaration.transparent,
            external_files=external_files,
            resource_io=resource_io,
            debug_label=debug_label,
        ),
        root_id=_root_id_for_key(declaration.key),
        window_size=declaration.window_size,
        action_bridge=declaration.action_bridge,
        i18n_domain=declaration.i18n_domain,
        show_in_panel=declaration.show_in_panel,
    )


def _external_files_policy(web: WebPackageLike, declaration: DemoPageDeclaration) -> object | None:
    if declaration.resource_io_import_sources or not declaration.external_files:
        return None
    if declaration.external_file_accept:
        return web.external_files(accept=declaration.external_file_accept)
    return web.external_files()


def _resource_io_policy(web: WebPackageLike, declaration: DemoPageDeclaration) -> object | None:
    if not declaration.resource_io_import_sources and not declaration.export_accept:
        return None
    parts: dict[str, object] = {}
    if declaration.resource_io_import_sources:
        if declaration.external_file_accept:
            parts["imports"] = web.resource_imports(
                accept=declaration.external_file_accept,
                sources=declaration.resource_io_import_sources,
            )
        else:
            parts["imports"] = web.resource_imports(sources=declaration.resource_io_import_sources)
    if declaration.export_accept:
        parts["exports"] = web.resource_exports(accept=declaration.export_accept)
    return web.resource_io(**parts)


def _build_default_catalog() -> tuple[WebUIDemoCatalogEntry, ...]:
    entries: list[WebUIDemoCatalogEntry] = []
    for declaration in _DEMO_DECLARATIONS:
        entry = _build_entry(declaration)
        if entry is not None:
            entries.append(entry)
    return tuple(entries)


def _resolve_catalog() -> tuple[WebUIDemoCatalogEntry, ...]:
    """Build the catalog on first access, fail closed if web is unavailable."""

    try:
        return _build_default_catalog()
    except ModuleNotFoundError:
        return ()


WEBUI_DEMO_CATALOG: tuple[WebUIDemoCatalogEntry, ...] = ()
WEBUI_DEMO_CATALOG_BY_KEY: dict[str, WebUIDemoCatalogEntry] = {}


def _ensure_catalog_loaded() -> None:
    """Lazily populate ``WEBUI_DEMO_CATALOG`` on first access."""

    if WEBUI_DEMO_CATALOG:
        return
    globals()["WEBUI_DEMO_CATALOG"] = _resolve_catalog()


def iter_entries() -> tuple[WebUIDemoCatalogEntry, ...]:
    """Return the loaded demo catalog entries."""

    _ensure_catalog_loaded()
    return WEBUI_DEMO_CATALOG


def has_entry(window_key: str) -> bool:
    """Return whether ``window_key`` is present in the demo catalog."""

    return any(entry.key == window_key for entry in iter_entries())


def get_entry(window_key: str) -> WebUIDemoCatalogEntry:
    """Return the catalog entry for ``window_key``."""

    if not WEBUI_DEMO_CATALOG_BY_KEY:
        WEBUI_DEMO_CATALOG_BY_KEY.update({entry.key: entry for entry in iter_entries()})
    entry = WEBUI_DEMO_CATALOG_BY_KEY.get(window_key)
    if entry is None:
        raise KeyError(f"Unknown Nexus UI Web demo window_key: {window_key!r}.")
    return entry


def root_path_for_entry(entry: WebUIDemoCatalogEntry) -> Path | None:
    """Return the resource root used by a local demo entry."""

    if entry.spec is None:
        return None
    app_root = getattr(entry.spec.app, "root", None)
    if app_root is not None:
        return Path(app_root).expanduser()
    declaration = _declaration_by_key(entry.key)
    if declaration is None:
        return None
    page_config = _demo_page_config(declaration)
    return None if page_config is None else page_config[0]


__all__ = [
    "DemoPageDeclaration",
    "DemoPlacementDeclaration",
    "DemoWindowSizePlan",
    "WEBUI_DEMO_CATALOG",
    "WEBUI_DEMO_CATALOG_BY_KEY",
    "WebUIDemoCatalogEntry",
    "demo_size_plan",
    "get_entry",
    "has_entry",
    "iter_entries",
    "root_path_for_entry",
]
