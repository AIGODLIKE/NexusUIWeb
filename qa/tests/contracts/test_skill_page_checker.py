from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import TypedDict, cast

import pytest

from qa.tests._paths import REPO_ROOT

CHECK_PAGE = REPO_ROOT / "skill" / "nexus-ui-web" / "scripts" / "check_page.py"


class _DragSafetyReport(TypedDict):
    unprotected_custom_controls: list[str]
    unprotected_custom_close_controls: list[str]


class _PageReport(TypedDict):
    ok: bool
    coverage_complete: bool
    drag_safety: _DragSafetyReport
    template_residue: list[str]
    problems: list[str]
    warnings: list[str]
    entry_pages: list[str]
    nonlocal_windows: list[object]
    loopback_resources: list[str]
    remote_resources: list[str]


def _write_plugin(
    root: Path,
    close_markup: str,
    *,
    app_js: str = "window.acquireNexusWebUI().window.close();\n",
    head_markup: str = "",
) -> None:
    (root / "web").mkdir(parents=True)
    (root / "__init__.py").write_text(
        "from nexus_web import web\n"
        "spec = web.window(web.local_app('web/index.html'), "
        "size=web.window_size((400, 300)), transparent=True)\n",
        encoding="utf-8",
    )
    (root / "web" / "index.html").write_text(
        f"{head_markup}<main data-nexus-window>"
        "<header data-nexus-drag>Title"
        f"{close_markup}"
        "</header></main><script src='app.js'></script>",
        encoding="utf-8",
    )
    (root / "web" / "app.js").write_text(app_js, encoding="utf-8")


def _check(root: Path, *, allow: tuple[str, ...] = (), offline: bool = False) -> _PageReport:
    command = [sys.executable, str(CHECK_PAGE), str(root)]
    if offline:
        command.append("--offline")
    if allow:
        command.extend(("--allow", ",".join(allow)))
    result = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
    )
    payload: object = json.loads(result.stdout)
    assert isinstance(payload, dict)
    return cast(_PageReport, payload)


def test_page_checker_rejects_unknown_arguments(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(CHECK_PAGE), str(tmp_path), "--typo"],
        capture_output=True,
        text=True,
    )
    payload: object = json.loads(result.stdout)

    assert result.returncode == 2
    assert isinstance(payload, dict)
    report = cast(dict[str, object], payload)
    assert "Unknown or extra argument" in str(report.get("error"))


def test_page_checker_rejects_starter_residue_after_manifest_id_changes(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    (tmp_path / "blender_manifest.toml").write_text(
        'schema_version = "1.0.0"\nid = "finished_demo"\nname = "Finished Demo"\nmaintainer = "Your Name"\n',
        encoding="utf-8",
    )
    with (tmp_path / "__init__.py").open("a", encoding="utf-8") as handle:
        handle.write("# TEMPLATE: copied from nexus_starter / Nexus Starter\n")

    report = _check(tmp_path)

    assert report["ok"] is False
    assert report["template_residue"] == [
        "__init__.py:3 (nexus_starter, Nexus Starter, TEMPLATE:)",
        "blender_manifest.toml:4 (Your Name)",
    ]
    assert any("Uncleaned template placeholders" in problem for problem in report["problems"])


def test_page_checker_allows_placeholders_in_the_uninstantiated_starter(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    (tmp_path / "blender_manifest.toml").write_text(
        'schema_version = "1.0.0"\nid = "nexus_starter"\nname = "Nexus Starter"\n',
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert report["ok"] is True
    assert report["template_residue"] == []


def test_page_checker_preserves_starter_copyright_without_ignoring_code(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    (tmp_path / "blender_manifest.toml").write_text('id = "finished_demo"\n', encoding="utf-8")
    entry = tmp_path / "__init__.py"
    with entry.open("a", encoding="utf-8") as handle:
        handle.write("# SPDX-FileCopyrightText: 2026 Nexus Starter contributors\n")
    report = _check(tmp_path)
    assert report["ok"] is True
    assert report["template_residue"] == []

    with entry.open("a", encoding="utf-8") as handle:
        handle.write('name = "# SPDX-FileCopyrightText: Nexus Starter"\n')
    report = _check(tmp_path)
    assert report["ok"] is False
    assert report["template_residue"] == ["__init__.py:4 (Nexus Starter)"]


def test_page_checker_allows_your_name_as_normal_page_content(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button><label>Your Name<input></label>',
    )
    (tmp_path / "blender_manifest.toml").write_text(
        'schema_version = "1.0.0"\nid = "finished_demo"\nname = "Finished Demo"\nmaintainer = "Demo Team"\n',
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert report["ok"] is True
    assert report["template_residue"] == []


def test_page_checker_rejects_custom_close_control_inside_drag_region(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<wired-icon-button id="close">x</wired-icon-button>')

    report = _check(tmp_path)

    assert report["ok"] is False
    assert report["drag_safety"]["unprotected_custom_close_controls"] == ["web/index.html: <wired-icon-button#close>"]
    assert any("data-nexus-no-drag" in problem for problem in report["problems"])


def test_page_checker_accepts_explicit_or_native_drag_exclusions(tmp_path: Path) -> None:
    explicit = tmp_path / "explicit"
    wrapped = tmp_path / "wrapped"
    native = tmp_path / "native"
    _write_plugin(
        explicit,
        '<wired-icon-button id="close" data-nexus-no-drag>x</wired-icon-button>',
    )
    _write_plugin(
        wrapped,
        '<div data-nexus-no-drag><wired-icon-button id="close">x</wired-icon-button></div>',
    )
    _write_plugin(native, '<button id="close" type="button">x</button>')

    assert _check(explicit)["ok"] is True
    assert _check(wrapped)["ok"] is True
    assert _check(native)["ok"] is True


def test_page_checker_rejects_other_custom_interactive_controls_in_drag_region(tmp_path: Path) -> None:
    _write_plugin(tmp_path, "<wired-combo></wired-combo>")

    report = _check(tmp_path)

    assert report["ok"] is False
    assert report["drag_safety"]["unprotected_custom_controls"] == ["web/index.html: <wired-combo>"]


def test_page_checker_does_not_let_void_inputs_hide_later_drag_controls(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<input type="text"><wired-combo></wired-combo><button id="close" type="button">x</button>',
    )

    report = _check(tmp_path)

    assert report["ok"] is False
    assert report["drag_safety"]["unprotected_custom_controls"] == ["web/index.html: <wired-combo>"]


def test_page_checker_does_not_treat_close_substrings_as_close_controls(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<my-enclosed-panel></my-enclosed-panel><button id="close" type="button">x</button>',
    )

    report = _check(tmp_path)

    assert report["ok"] is True
    assert report["drag_safety"]["unprotected_custom_close_controls"] == []


def test_page_checker_does_not_treat_noninteractive_custom_close_elements_as_controls(tmp_path: Path) -> None:
    _write_plugin(tmp_path, "<my-close-panel></my-close-panel>")

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("close control" in problem for problem in report["problems"])


def test_page_checker_rejects_missing_close_call(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>', app_js="")

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("close call" in problem for problem in report["problems"])


def test_page_checker_rejects_unrelated_window_close_calls(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button>',
        app_js="other.window.close();\n",
    )

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("close call" in problem for problem in report["problems"])


def test_page_checker_requires_a_visible_close_control(tmp_path: Path) -> None:
    _write_plugin(tmp_path, "<span>no controls</span>")

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("close control" in problem for problem in report["problems"])


def test_page_checker_accepts_the_explicit_no_close_exception(tmp_path: Path) -> None:
    _write_plugin(tmp_path, "<span>page close intentionally omitted</span>", app_js="")

    report = _check(tmp_path, allow=("no-close",))

    assert report["ok"] is True
    assert report["coverage_complete"] is True


def test_page_checker_requires_close_wiring_outside_business_modules(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button>',
        app_js="window.acquireNexusWebUI().window.close();\n",
    )
    index = tmp_path / "web" / "index.html"
    index.write_text(
        index.read_text(encoding="utf-8").replace("<script src='app.js'>", "<script type='module' src='app.js'>"),
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("classic host script" in problem for problem in report["problems"])


def test_page_checker_rejects_inline_script_and_event_handlers(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button" onclick="closeWindow()">x</button><script>closeWindow()</script>',
    )

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("inline executable scripts" in problem for problem in report["problems"])
    assert any("inline event handlers" in problem for problem in report["problems"])


@pytest.mark.parametrize("mime", ["text/plain", "application/json", "application/ld+json", "text/x-template"])
def test_page_checker_accepts_inline_data_blocks(tmp_path: Path, mime: str) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button>',
        head_markup=f'<script type="{mime}">{{"example": "saved text"}}</script>',
    )

    report = _check(tmp_path)

    assert report["ok"] and report["coverage_complete"]


@pytest.mark.parametrize("script_type", ["module", "text/javascript", "importmap", "speculationrules"])
def test_page_checker_detects_csp_relevant_inline_scripts(tmp_path: Path, script_type: str) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button>',
        head_markup=f'<script type="{script_type}">{{}}</script>',
    )
    assert any("inline" in problem for problem in _check(tmp_path)["problems"])


def test_page_checker_distinguishes_loopback_assets_from_internet_dependencies(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close">x</button>', head_markup='<img src="http://127.0.0.1:8000/card.png">')
    report = _check(tmp_path, offline=True)

    assert report["ok"] and report["coverage_complete"]
    assert report["remote_resources"] == []
    assert any("card.png" in item for item in report["loopback_resources"])


def test_page_checker_reports_network_assets_and_blocks_them_for_offline_delivery(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button>',
        head_markup='<link rel="stylesheet" href="https://cdn.example.test/library.css">',
    )

    online = _check(tmp_path)
    offline = _check(tmp_path, offline=True)

    assert online["ok"] and online["coverage_complete"]
    assert any("https://cdn.example.test/library.css" in item for item in online["remote_resources"])
    assert not offline["ok"]
    assert offline["remote_resources"] == online["remote_resources"]
    assert any("library.css" in problem for problem in offline["problems"])


@pytest.mark.parametrize(
    ("markup", "remote_asset"),
    [
        ("<style>@import 'https://example.test/palette.css';</style>", "palette.css"),
        ('<img srcset="data:image/png;base64,YQ== 1x, https://example.test/card.png 2x">', "card.png"),
    ],
)
def test_page_checker_detects_embedded_network_dependencies(tmp_path: Path, markup: str, remote_asset: str) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>', head_markup=markup)

    online = _check(tmp_path)
    offline = _check(tmp_path, offline=True)

    assert online["ok"] and online["coverage_complete"]
    assert any(remote_asset in item for item in online["remote_resources"])
    assert not offline["ok"] and any(remote_asset in problem for problem in offline["problems"])


def test_page_checker_scans_extensionless_local_entry_as_html(tmp_path: Path) -> None:
    (tmp_path / "__init__.py").write_text(
        "from nexus_web import web\nspec = web.window(web.local_app('index'), size=web.window_size((400, 300)))\n",
        encoding="utf-8",
    )
    (tmp_path / "index").write_text('<img src="https://example.test/card.png">', encoding="utf-8")

    report = _check(tmp_path, offline=True)

    assert report["entry_pages"] == ["index"]
    assert not report["ok"] and any("card.png" in item for item in report["remote_resources"])


def test_page_checker_ignores_close_examples_in_strings_comments_and_stale_pages(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button>',
        app_js='const example = "webui.window.close()"; // webui.window.close()\n',
    )
    (tmp_path / "web" / "stale.html").write_text(
        "<script src='stale.js'></script>",
        encoding="utf-8",
    )
    (tmp_path / "web" / "stale.js").write_text("webui.window.close();\n", encoding="utf-8")

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("close call" in problem for problem in report["problems"])


def test_page_checker_follows_reachable_css_assets(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button>',
        head_markup='<link rel="stylesheet" href="style.css">',
    )
    (tmp_path / "web" / "style.css").write_text(
        ".icon { background-image: url('files/missing.png'); }\n",
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("files/missing.png" in problem for problem in report["problems"])


def test_page_checker_marks_uncertain_bundled_asset_references_as_incomplete(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button>',
        app_js=('window.acquireNexusWebUI().window.close();\nconst preview = "assets/generated-preview.png";\n'),
    )

    report = _check(tmp_path)

    assert report["ok"] is True
    assert report["coverage_complete"] is False
    assert any("generated-preview.png" in warning for warning in report["warnings"])


def test_page_checker_follows_reachable_javascript_modules(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button>',
        app_js='import "./feature.js";\n',
    )
    index = tmp_path / "web" / "index.html"
    index.write_text(
        index.read_text(encoding="utf-8").replace(
            "<script src='app.js'>",
            "<script src='host.js'></script><script type='module' src='app.js'>",
        ),
        encoding="utf-8",
    )
    (tmp_path / "web" / "host.js").write_text(
        "window.acquireNexusWebUI().window.close();\n",
        encoding="utf-8",
    )
    (tmp_path / "web" / "feature.js").write_text('import "./missing.js";\n', encoding="utf-8")

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("missing.js" in problem for problem in report["problems"])


def test_page_checker_requires_close_for_each_transparent_entry(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    with (tmp_path / "__init__.py").open("a", encoding="utf-8") as handle:
        handle.write(
            "other = web.window(web.local_app('web/other.html'), size=web.window_size((400, 300)), transparent=True)\n"
        )
    (tmp_path / "web" / "other.html").write_text(
        "<main data-nexus-window><header data-nexus-drag>Other</header></main>",
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("close call" in problem for problem in report["problems"])


def test_page_checker_does_not_apply_transparent_markers_to_opaque_entry(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    with (tmp_path / "__init__.py").open("a", encoding="utf-8") as handle:
        handle.write(
            "other = web.window(web.local_app('web/other.html'), size=web.window_size((400, 300)), transparent=False)\n"
        )
    (tmp_path / "web" / "other.html").write_text("<main>Opaque</main>", encoding="utf-8")

    report = _check(tmp_path)

    assert report["ok"] is True


def test_page_checker_resolves_function_local_entry_bindings(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    (tmp_path / "__init__.py").write_text(
        "from nexus_web import web\n"
        "def make_window():\n"
        "    entry = 'web/index.html'\n"
        "    app = web.local_app(entry)\n"
        "    return web.window(app, size=web.window_size((400, 300)), transparent=True)\n"
        "spec = make_window()\n",
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert report["ok"] is True
    assert report["coverage_complete"] is True


def test_page_checker_ignores_unused_unresolvable_local_app(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    with (tmp_path / "__init__.py").open("a", encoding="utf-8") as handle:
        handle.write("unused = web.local_app(dynamic_path, root=dynamic_root)\n")

    report = _check(tmp_path)

    assert report["ok"] is True
    assert report["coverage_complete"] is True


def test_page_checker_resolves_explicit_local_root_before_bind_root(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    (tmp_path / "__init__.py").write_text(
        "from pathlib import Path\n"
        "from nexus_web import bind, web\n"
        "plugin = bind('demo', root=Path(__file__).parent)\n"
        "spec = web.window(web.local_app('index.html', root=Path(__file__).parent / 'web'), "
        "size=web.window_size((400, 300)), transparent=True)\n",
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert report["ok"] is True
    assert report["coverage_complete"] is True
    assert report["entry_pages"] == ["web/index.html"]


def test_page_checker_uses_bound_root_for_entry_and_root_relative_assets(tmp_path: Path) -> None:
    (tmp_path / "__init__.py").write_text(
        "from pathlib import Path\n"
        "from nexus_web import bind, web\n"
        "plugin = bind('demo', root=Path(__file__).resolve().parent / 'web')\n"
        "spec = web.window(web.local_app('views/index.html'), size=web.window_size((400, 300)))\n"
        "plugin.open_window('demo', spec)\n",
        encoding="utf-8",
    )
    web = tmp_path / "web"
    (web / "views").mkdir(parents=True)
    (web / "views" / "index.html").write_text('<script src="/app.js"></script>', encoding="utf-8")
    (web / "app.js").write_text("document.title = 'Local';", encoding="utf-8")

    report = _check(tmp_path, offline=True)

    assert report["ok"] and report["coverage_complete"]
    assert report["entry_pages"] == ["web/views/index.html"]
    (web / "app.js").unlink()
    assert any("app.js" in problem for problem in _check(tmp_path)["problems"])


def test_page_checker_ignores_unrelated_bind_methods(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    (tmp_path / "__init__.py").write_text(
        "from pathlib import Path\n"
        "from nexus_web import bind as bind_plugin, web\n"
        "import socket\n"
        "server = socket.socket()\n"
        "server.bind(('127.0.0.1', 0))\n"
        "plugin = bind_plugin('demo', root=Path(__file__).parent / 'web')\n"
        "spec = web.window(web.local_app('index.html'), size=web.window_size((400, 300)))\n"
        "plugin.open_window('demo', spec)\n",
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert report["ok"] and report["coverage_complete"]
    assert report["entry_pages"] == ["web/index.html"]


def test_page_checker_treats_dynamically_reassigned_entry_as_unknown(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    (tmp_path / "__init__.py").write_text(
        "from nexus_web import web\n"
        "entry = 'web/index.html'\n"
        "if use_custom_page():\n"
        "    entry = get_custom_page()\n"
        "spec = web.window(web.local_app(entry), size=web.window_size((400, 300)))\n",
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert not report["coverage_complete"]
    assert not report["nonlocal_windows"]


@pytest.mark.parametrize(
    "bindings",
    [
        "plugin = bind('demo', root=get_resource_root())",
        "first = bind('first', root=Path(__file__).parent / 'first')\n"
        "second = bind('second', root=Path(__file__).parent / 'second')\n"
        "plugin = select_plugin(first, second)",
    ],
)
def test_page_checker_reports_manual_coverage_for_unresolved_bind_roots(tmp_path: Path, bindings: str) -> None:
    (tmp_path / "__init__.py").write_text(
        "from pathlib import Path\n"
        "from nexus_web import bind, web\n"
        f"{bindings}\n"
        "spec = web.window(web.local_app('index.html'), size=web.window_size((400, 300)))\n"
        "plugin.open_window('demo', spec)\n",
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert report["ok"] and not report["coverage_complete"]
    assert not report["entry_pages"] and not report["nonlocal_windows"]


def test_page_checker_resolves_root_absolute_page_references(tmp_path: Path) -> None:
    _write_plugin(
        tmp_path,
        '<button id="close" type="button">x</button>',
        head_markup='<link rel="stylesheet" href="/web/style.css">',
    )
    (tmp_path / "web" / "style.css").write_text(
        ".icon { background: url('/web/files/missing.png'); }\n",
        encoding="utf-8",
    )

    report = _check(tmp_path)

    assert report["ok"] is False
    assert any("/web/files/missing.png" in problem for problem in report["problems"])


def test_page_checker_marks_any_dynamic_transparency_as_manual_coverage(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    with (tmp_path / "__init__.py").open("a", encoding="utf-8") as handle:
        handle.write(
            "dynamic = True\n"
            "other = web.window(web.local_app('web/index.html'), "
            "size=web.window_size((400, 300)), transparent=dynamic)\n"
        )

    report = _check(tmp_path)

    assert report["ok"] is True
    assert report["coverage_complete"] is False
    assert any("variable/expression" in warning for warning in report["warnings"])


@pytest.mark.parametrize(
    ("declaration", "meta", "requires_markers"),
    [
        ("", '<meta name="nexus-web-window-transparent" content="yes">', True),
        (", transparent=None", '<meta name="nexus-web-window-transparent" content="1">', True),
        (", transparent=False", '<meta name="nexus-web-window-transparent" content="true">', False),
        (", transparent=True", '<meta name="nexus-web-window-transparent" content="false">', True),
        ("", "", False),
    ],
)
def test_page_checker_applies_effective_window_transparency(
    tmp_path: Path, declaration: str, meta: str, requires_markers: bool
) -> None:
    (tmp_path / "__init__.py").write_text(
        "from nexus_web import web\n"
        f"spec = web.window(web.local_app('index.html'), size=web.window_size((400, 300)){declaration})\n",
        encoding="utf-8",
    )
    (tmp_path / "index.html").write_text(f"<head>{meta}</head><body>Page</body>", encoding="utf-8")

    report = _check(tmp_path)

    assert report["ok"] == (not requires_markers)
    if requires_markers:
        assert any("data-nexus-window" in problem for problem in report["problems"])


def test_page_checker_reports_remote_windows_without_requiring_a_local_page(tmp_path: Path) -> None:
    (tmp_path / "__init__.py").write_text(
        "from nexus_web import web\n"
        "site = web.remote_page('https://example.test/')\n"
        "spec = web.window(site, size=web.window_size((400, 300)))\n",
        encoding="utf-8",
    )
    online = _check(tmp_path)
    offline = _check(tmp_path, offline=True)

    assert online["ok"] and online["coverage_complete"]
    assert not online["entry_pages"] and len(online["nonlocal_windows"]) == 1
    assert not offline["ok"]
    assert offline["nonlocal_windows"] == online["nonlocal_windows"]


def test_page_checker_keeps_unknown_windows_separate_from_known_sources(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    with (tmp_path / "__init__.py").open("a", encoding="utf-8") as handle:
        handle.write(
            "remote = web.window(web.remote_page('https://example.test/'), size=web.window_size((400, 300)))\n"
            "unknown = web.window(resolve_page(), size=web.window_size((400, 300)))\n"
        )

    report = _check(tmp_path)

    assert report["ok"] and not report["coverage_complete"]
    assert len(report["nonlocal_windows"]) == 1
    assert report["entry_pages"] == ["web/index.html"]


def test_page_checker_keeps_local_coverage_when_development_window_is_also_declared(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    with (tmp_path / "__init__.py").open("a", encoding="utf-8") as handle:
        handle.write(
            "dev = web.window(web.dev_server('http://localhost:5173'), "
            "size=web.window_size((400, 300)), transparent=False)\n"
        )

    report = _check(tmp_path, offline=True)

    assert report["ok"] is True
    assert report["coverage_complete"] is True
    assert report["entry_pages"] == ["web/index.html"]
    assert len(report["nonlocal_windows"]) == 1


def test_page_checker_does_not_count_unrelated_window_methods(tmp_path: Path) -> None:
    _write_plugin(tmp_path, '<button id="close" type="button">x</button>')
    with (tmp_path / "__init__.py").open("a", encoding="utf-8") as handle:
        handle.write("other.window(other.local_app(dynamic_path), transparent=dynamic_value)\n")

    report = _check(tmp_path)

    assert report["ok"] is True
    assert report["coverage_complete"] is True
