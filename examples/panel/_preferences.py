"""Offline introduction for the official example extension."""

from __future__ import annotations

import textwrap
from pathlib import Path

from ..i18n import effective_locale, iface
from ..shared._blender_protocols import PanelInstanceLike, UILayoutLike


def _paragraph(layout: UILayoutLike, message: str, width: int) -> None:
    text = iface(message)
    # Chinese glyphs occupy approximately two Latin character cells.
    if effective_locale() == "zh-CN":
        width //= 2
    for line in textwrap.wrap(text, width=max(12, width)):
        layout.label(text=line)


def draw_preferences(self: PanelInstanceLike, context: object) -> None:
    region = getattr(context, "region", None)
    preferences = getattr(context, "preferences", None)
    system = getattr(preferences, "system", None)
    width = max(160.0, getattr(region, "width", 320) / getattr(system, "ui_scale", 1.0) - 80.0)
    text_width = max(24, int(width / 7.5))
    layout = self.layout

    about = layout.box().column(align=True)
    about.label(text=iface("About Nexus UI Web"))
    _paragraph(about, "Build Blender add-on interfaces with web technology.", text_width)
    _paragraph(about, "This extension contains the official examples for exploring and learning.", text_width)
    _paragraph(about, "Your own add-on embeds the framework; it does not require these examples.", text_width)
    _paragraph(about, "Apple silicon Mac and Windows x64; Blender 5.0 or later.", text_width)

    start = layout.box().column(align=True)
    start.label(text=iface("Start Exploring"))
    _paragraph(
        start,
        "If the runtime is missing or incompatible, install it from the download card or a local ZIP before opening an example.",
        text_width,
    )
    _paragraph(start, "3D Viewport sidebar > Web > Example Windows > Floating UI", text_width)
    _paragraph(start, "Texture Studio: Shader Editor > right-click > Open Texture Studio", text_width)
    _paragraph(start, "Click Floating UI again in the sidebar to close it.", text_width)
    _paragraph(start, "An already compatible runtime is reused. AI features need separate setup.", text_width)

    help_box = layout.box().column(align=True)
    help_box.label(text=iface("Learn and Get Help"))
    language = "zh" if effective_locale() == "zh-CN" else "en"
    guide = Path(__file__).with_name(f"help-{language}.html").as_uri()
    links = (
        ("Guide and AI Skill", guide),
        ("Official Website", "https://nexusui.studio/"),
        ("Project on GitHub", "https://github.com/AIGODLIKE/NexusUIWeb"),
        ("Report an Issue", "https://github.com/AIGODLIKE/NexusUIWeb/issues"),
        ("License and Credits", Path(__file__).with_name(f"license-{language}.html").as_uri()),
    )
    for label, url in links:
        button = help_box.operator("wm.url_open", text=iface(label), icon="HELP")
        button.url = url
    source = help_box.operator("wm.path_open", text=iface("Browse Source"), icon="FILE_FOLDER")
    source.filepath = str(Path(__file__).resolve().parents[2])
    _paragraph(
        help_box,
        "Report framework issues on GitHub. For help with a third-party add-on, contact its author.",
        text_width,
    )


def make_preferences_class(preferences_base: type[object]) -> type[object]:
    return type(
        "NEXUS_WEB_UI_AP_preferences",
        (preferences_base,),
        {
            "__doc__": "Introduction and local help for the official examples.",
            "bl_idname": __package__.rsplit(".", 2)[0],
            "draw": draw_preferences,
        },
    )
