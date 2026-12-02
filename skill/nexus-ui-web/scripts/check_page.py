"""Nexus UI Web page static checker — verify transparent-window page obligations.

Usage:
  python3 check_page.py <add-on-directory> [--offline] [--allow no-hit,no-drag,no-close]

--offline reports detected online dependencies as errors. Always verify offline operation in Blender.
--allow silences individual checks only for an intentional design exception:
the user explicitly opted out (for example, a fixed HUD that must not drag),
or a strict reference image intentionally has no page close control and a
real external toggle owns closing and will be verified in Blender. Anything
else stays checked — markers lost in a whole-page replacement are an accident,
not a design choice.

Transparent web windows (web.window(..., transparent=True)) have no native
frame: the page itself must provide the hit shape (data-nexus-window), a drag
handle (data-nexus-drag) and a close entry (webui.window.close(...)) loaded by
a classic host script outside the application-module graph. The checker also
rejects inline executable JavaScript, inline event handlers, and missing reachable resources.
Network references are reported separately. Whole-page replacement
— third-party UI builds or hand rewrites — silently drops these, and a screenshot
cannot tell a draggable window from a stuck one. Read-only, no network, stdlib only.

Exit codes: 0 = report produced (see the `ok` field); 2 = script failure.
"""

from __future__ import annotations

import ast
import ipaddress
import json
import re
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

_HTML_SUFFIXES = {".html", ".htm", ".xhtml"}
_PAGE_SUFFIXES = {*_HTML_SUFFIXES, ".cjs", ".css", ".js", ".mjs", ".jsx", ".ts", ".tsx", ".vue", ".svelte"}
_SKIP_DIRS = {"nexus_web", "node_modules", "__pycache__"}

_HIT_MARK = "data-nexus-window"
_DRAG_MARK = "data-nexus-drag"
_DIRECT_CLOSE_RE = re.compile(r"(?:\bwindow\s*\.\s*)?\bacquireNexusWebUI\s*\(\s*\)\s*\.\s*window\s*\.\s*close\s*\(")
_WEBUI_BINDING_RE = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:window\s*\.\s*)?acquireNexusWebUI\s*\(\s*\)"
)

_REF_RE_CSS = re.compile(r"""url\(\s*["']?([^"')]+)["']?\s*\)""")
_IMPORT_RE_CSS = re.compile(r"""@import\s+(?:url\(\s*)?["']([^"']+)["']\s*\)?""")
_IMPORT_RE_JS = re.compile(r"""(?:\b(?:import|export)\s+(?:[^"'`]*?\s+from\s+)?|\bimport\s*\()\s*["']([^"']+)["']""")
_ASSET_RE_JS = re.compile(r"""["'`]([\w.-]+(?:/[\w.,-]+)+\.(?:png|svg|jpe?g|webp|gif|woff2?|ttf|otf|css|js))["'`]""")
_NON_LOCAL = ("http://", "https://", "data:", "//", "#", "mailto:", "about:", "blob:", "nexus-web:")
_REMOTE_RESOURCE = ("http://", "https://", "//")
_URL_WHITESPACE = "\t\n\f\r "
_JS_MIME_TYPES = {
    "application/ecmascript",
    "application/javascript",
    "application/x-ecmascript",
    "application/x-javascript",
    "text/ecmascript",
    "text/javascript",
    "text/javascript1.0",
    "text/javascript1.1",
    "text/javascript1.2",
    "text/javascript1.3",
    "text/javascript1.4",
    "text/javascript1.5",
    "text/jscript",
    "text/livescript",
    "text/x-ecmascript",
    "text/x-javascript",
}
_RESOURCE_LINK_RELATIONS = {"apple-touch-icon", "icon", "manifest", "modulepreload", "preload", "stylesheet"}
_INLINE_EVENT_ATTRIBUTES = {
    "onanimationend",
    "onanimationiteration",
    "onanimationstart",
    "onbeforeinput",
    "onblur",
    "onchange",
    "onclick",
    "oncontextmenu",
    "oncopy",
    "oncut",
    "ondblclick",
    "ondrag",
    "ondragend",
    "ondragenter",
    "ondragleave",
    "ondragover",
    "ondragstart",
    "ondrop",
    "onerror",
    "onfocus",
    "oninput",
    "onkeydown",
    "onkeypress",
    "onkeyup",
    "onload",
    "onmousedown",
    "onmouseenter",
    "onmouseleave",
    "onmousemove",
    "onmouseout",
    "onmouseover",
    "onmouseup",
    "onpaste",
    "onpointercancel",
    "onpointerdown",
    "onpointerenter",
    "onpointerleave",
    "onpointermove",
    "onpointerout",
    "onpointerover",
    "onpointerup",
    "onreset",
    "onsubmit",
    "ontouchcancel",
    "ontouchend",
    "ontouchmove",
    "ontouchstart",
    "ontransitionend",
    "onwheel",
}

_NATIVE_NO_DRAG_TAGS = {"button", "input", "textarea", "select"}
_HTML_VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_INTERACTIVE_CUSTOM_TOKENS = {
    "button",
    "checkbox",
    "combo",
    "dropdown",
    "input",
    "link",
    "menu",
    "radio",
    "select",
    "slider",
    "switch",
    "textarea",
    "toggle",
}
_INTERACTIVE_ROLES = {
    "button",
    "checkbox",
    "combobox",
    "link",
    "menuitem",
    "option",
    "radio",
    "slider",
    "switch",
    "tab",
    "textbox",
}
_CLOSE_WORDS = {"close", "dismiss"}
_CLOSE_CJK_TOKENS = {"关闭", "关窗"}
_TEMPLATE_ID = "nexus_starter"
_TEMPLATE_NAME_TOKENS = ("nexus_starter", "NEXUS_STARTER", "Nexus Starter")
_TEMPLATE_PATH_TOKENS = {"blender_manifest.toml": ("Your Name",)}
_TEMPLATE_INSTRUCTION_FILES = {
    "blender_manifest.toml",
    "__init__.py",
    "web/index.html",
    "web/app.js",
    "web/host.js",
    "web/style.css",
}
_TEMPLATE_SCAN_SUFFIXES = _PAGE_SUFFIXES | {".py", ".toml"}
_MANIFEST_ID_RE = re.compile(r'^\s*id\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)


def _is_loopback_resource(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").rstrip(".").lower()
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _is_local_ref(ref: str) -> bool:
    return not ref.lower().startswith(_NON_LOCAL)


def _strip_query(ref: str) -> str:
    return ref.split("?")[0].split("#")[0]


def _srcset_refs(value: str) -> list[str]:
    refs = []
    # URL tokens may contain commas, especially in data: images. Descriptors
    # end at the comma that introduces the next candidate.
    remaining = value.lstrip(_URL_WHITESPACE + ",")
    while remaining:
        tokens = remaining.split(None, 1)
        url = tokens[0]
        refs.append(url.rstrip(","))
        remaining = tokens[1] if len(tokens) > 1 else ""
        if not url.endswith(","):
            remaining = remaining.partition(",")[2]
        remaining = remaining.lstrip(_URL_WHITESPACE + ",")
    return refs


def _css_refs(css: str) -> list[str]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    return [ref.strip(_URL_WHITESPACE) for ref in (*_REF_RE_CSS.findall(css), *_IMPORT_RE_CSS.findall(css))]


def _looks_like_close_control(tag: str, attrs: dict[str, str]) -> bool:
    attribute_text = " ".join(
        attrs.get(name, "") for name in ("id", "class", "name", "title", "aria-label", "data-testid")
    ).lower()
    tag_words = set(re.findall(r"[a-z0-9]+", tag.lower()))
    haystack = f"{tag.lower()} {attribute_text}"
    ascii_words = set(re.findall(r"[a-z0-9]+", haystack))
    has_close_name = bool(
        ascii_words.intersection(_CLOSE_WORDS)
        or any(token in haystack for token in _CLOSE_CJK_TOKENS)
        or (attrs.get("id", "").strip().lower() == "x" and "button" in tag)
    )
    custom_interactive = bool(
        "-" in tag
        and (
            tag_words.intersection(_INTERACTIVE_CUSTOM_TOKENS)
            or attrs.get("role", "").lower() == "button"
            or "tabindex" in attrs
        )
    )
    is_interactive = bool(
        tag == "button"
        or (tag == "input" and attrs.get("type", "").lower() in {"button", "image", "reset", "submit"})
        or (tag == "a" and "href" in attrs)
        or custom_interactive
        or attrs.get("role", "").lower() == "button"
        or "tabindex" in attrs
    )
    return has_close_name and is_interactive


def _has_nexus_close_call(text: str) -> bool:
    source = _javascript_without_comments(text, blank_strings=True)
    if _DIRECT_CLOSE_RE.search(source):
        return True
    for match in _WEBUI_BINDING_RE.finditer(source):
        name = re.escape(match.group(1))
        if re.search(rf"\b{name}\s*\.\s*window\s*\.\s*close\s*\(", source):
            return True
    return False


def _json_out(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _scan_template_residue(root: Path) -> list[str]:
    """Report starter placeholders after the manifest id has been customized."""
    manifest = root / "blender_manifest.toml"
    try:
        manifest_text = manifest.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    match = _MANIFEST_ID_RE.search(manifest_text)
    if match is None or match.group(1) == _TEMPLATE_ID:
        return []

    residue: list[str] = []
    for path in _iter_files(root, _TEMPLATE_SCAN_SUFFIXES):
        relative = path.relative_to(root).as_posix()
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for line_number, line in enumerate(lines, start=1):
            # Attribution is not an add-on identity and must survive customization.
            is_copyright = line.lstrip().startswith("# SPDX-FileCopyrightText:")
            found = [] if is_copyright else [token for token in _TEMPLATE_NAME_TOKENS if token in line]
            found.extend(token for token in _TEMPLATE_PATH_TOKENS.get(relative, ()) if token in line)
            if relative in _TEMPLATE_INSTRUCTION_FILES and "TEMPLATE:" in line:
                found.append("TEMPLATE:")
            if found:
                residue.append(f"{relative}:{line_number} ({', '.join(found)})")
    return residue


def _iter_files(root: Path, suffixes: set[str]):
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        parts = path.relative_to(root).parts[:-1]
        if any(part.startswith(".") or part in _SKIP_DIRS for part in parts):
            continue
        if path.suffix.lower() in suffixes:
            yield path


def _literal_strings(tree: ast.AST) -> dict[str, str]:
    candidates: dict[str, str | None] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        else:
            continue
        value = node.value
        literal = _literal_string(value, {}) if not isinstance(node, ast.AugAssign) else None
        for target in targets:
            if isinstance(target, ast.Name):
                previous = candidates.get(target.id, literal)
                candidates[target.id] = literal if previous == literal else None
    return {name: value for name, value in candidates.items() if value is not None}


def _literal_string(node: ast.AST | None, values: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return values.get(node.id)
    return None


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((kw.value for kw in call.keywords if kw.arg == name), None)


def _is_web_call(node: ast.AST | None, name: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == name
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "web"
    )


def _root_path(node: ast.expr | None, file: Path, literals: dict[str, str]) -> Path | None:
    """Resolve plain Path(__file__) expressions without evaluating add-on code."""
    if isinstance(node, ast.Name) and node.id == "__file__":
        return file
    literal = _literal_string(node, literals)
    if literal is not None:
        path = Path(literal)
        return path if path.is_absolute() else None
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        base = _root_path(node.value, file, literals)
        return base.parent if base is not None else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        base = _root_path(node.left, file, literals)
        child = _literal_string(node.right, literals)
        return base / child if base is not None and child is not None else None
    if isinstance(node, ast.Call) and not node.keywords:
        if isinstance(node.func, ast.Name) and node.func.id == "Path" and len(node.args) == 1:
            return _root_path(node.args[0], file, literals)
        if isinstance(node.func, ast.Attribute) and node.func.attr == "resolve" and not node.args:
            base = _root_path(node.func.value, file, literals)
            return base.resolve() if base is not None else None
    return None


@dataclass(frozen=True)
class _PageSource:
    kind: str
    root: Path | None = None
    entry: str | None = None


def _page_source(
    node: ast.AST | None, file: Path, literals: dict[str, str], default_root: Path | None, plugin_root: Path
) -> _PageSource | None:
    if _is_web_call(node, "remote_page"):
        return _PageSource("remote_page")
    if _is_web_call(node, "dev_server"):
        return _PageSource("dev_server")
    if not isinstance(node, ast.Call) or not _is_web_call(node, "local_app"):
        return None
    entry = _literal_string(node.args[0] if node.args else _keyword(node, "path"), literals)
    if entry is not None:
        entry = entry.strip()
    root_arg = _keyword(node, "root")
    page_root = default_root
    if root_arg is not None and not (isinstance(root_arg, ast.Constant) and root_arg.value is None):
        page_root = _root_path(root_arg, file, literals)
    if any(kw.arg is None for kw in node.keywords):
        page_root = None
    if page_root is not None:
        page_root = page_root.resolve()
        if not page_root.is_relative_to(plugin_root):
            page_root = None
    return _PageSource("local_app", page_root, entry)


class _WindowHints(HTMLParser):
    """Match the runtime's head-only, first-16,384-character HTML hint scan."""

    def __init__(self) -> None:
        super().__init__()
        self.in_head = True
        self.transparent: bool | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "head":
            self.in_head = True
        elif tag == "body":
            self.in_head = False
        if tag != "meta" or not self.in_head:
            return
        attrs = dict(attrs)
        if attrs.get("content") is None:
            return
        name = (attrs.get("name") or "").strip().lower()
        if name == "nexus-web-window-size":
            raise ValueError("retired HTML size hint")
        if name != "nexus-web-window-transparent":
            return
        value = attrs["content"].strip().lower()
        if self.transparent is not None or value not in {"true", "yes", "1", "false", "no", "0"}:
            raise ValueError("duplicate or invalid HTML transparency hint")
        self.transparent = value in {"true", "yes", "1"}

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False


def _transparent_hint(entry: Path) -> bool | None:
    parser = _WindowHints()
    with entry.open(encoding="utf-8") as stream:
        parser.feed(stream.read(16 * 1024))
    return parser.transparent


def _imported_bind_calls(tree: ast.AST):
    names, modules = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "bind" and (node.module or "").split(".")[-1] == "nexus_web":
                    names.add(alias.asname or alias.name)
                if alias.name == "nexus_web":
                    modules.add(alias.asname or alias.name)
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[-1] == "nexus_web":
                    modules.add(alias.asname or alias.name)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id in names:
            yield node
        elif (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "bind"
            and ast.unparse(node.func.value) in modules
        ):
            yield node


def _scan_window_decls(root: Path) -> dict:
    """Resolve page declarations using only statically known paths and bindings."""
    result = {
        "window_calls": 0,
        "transparent_true": 0,
        "transparent_dynamic": 0,
        "local_entries": set(),
        "transparent_entries": set(),
        "nonlocal_windows": [],
        "unresolved_transparent_windows": [],
        "unresolved_local_apps": [],
        "unresolved_page_windows": [],
        "unparsed": [],
        "invalid_pages": [],
    }
    modules = []
    bind_roots = set()
    for file in _iter_files(root, {".py"}):
        try:
            tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
        except (SyntaxError, OSError, UnicodeError):
            result["unparsed"].append(file.relative_to(root).as_posix())
            continue
        literals = _literal_strings(tree)
        modules.append((file, tree, literals))
        for call in _imported_bind_calls(tree):
            bind_roots.add(_root_path(_keyword(call, "root"), file, literals))
    # Several possible clients require manual review unless local_app supplies a root.
    default_root = next(iter(bind_roots)) if len(bind_roots) == 1 else None
    if not bind_roots:
        default_root = root  # Standalone page declarations checked in the supplied directory.

    for file, tree, literals in modules:
        bindings = {}
        for stmt in ast.walk(tree):
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                source = _page_source(stmt.value, file, literals, default_root, root)
                for target in targets:
                    if isinstance(target, ast.Name):
                        bindings.setdefault(target.id, set()).add(source)
        for node in ast.walk(tree):
            if not _is_web_call(node, "window"):
                continue
            result["window_calls"] += 1
            location = f"{file.relative_to(root).as_posix()}:{node.lineno}"
            app = node.args[0] if node.args else _keyword(node, "app")
            source = _page_source(app, file, literals, default_root, root)
            if isinstance(app, ast.Name):
                candidates = bindings.get(app.id, set())
                source = next(iter(candidates)) if len(candidates) == 1 else None
            if source is None:
                result["unresolved_page_windows"].append(location)
                continue
            if source.kind != "local_app":
                result["nonlocal_windows"].append({"location": location, "kind": source.kind})
                continue
            entry = None
            html_transparent = False
            if source.root is None or source.entry is None:
                result["unresolved_local_apps"].append(location)
            else:
                entry = (source.root, source.entry)
                result["local_entries"].add(entry)
                try:
                    path = _resolve_entry_path(source.root, source.entry)
                    if path.is_file():
                        html_transparent = _transparent_hint(path)
                except (ValueError, OSError) as exc:
                    result["invalid_pages"].append(f"{location}: {exc}")
            arg = _keyword(node, "transparent")
            if any(kw.arg is None for kw in node.keywords) or arg is not None and not isinstance(arg, ast.Constant):
                result["transparent_dynamic"] += 1
                continue
            transparent = html_transparent if arg is None or arg.value is None else arg.value
            if transparent is True:
                result["transparent_true"] += 1
                if entry is None:
                    result["unresolved_transparent_windows"].append(location)
                else:
                    result["transparent_entries"].add(entry)
    return result


class _HtmlScanner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_style = False
        self.hit_shape = False
        self.drag_handle = False
        self.close_control = False
        self.refs: list[str] = []
        self.classic_scripts: list[str] = []
        self.inline_scripts = 0
        self.inline_handlers: list[str] = []
        self.remote_resources: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {name.lower(): value or "" for name, value in attrs}
        self.in_style = tag == "style"
        self.hit_shape = self.hit_shape or _HIT_MARK in attr_map
        self.drag_handle = self.drag_handle or _DRAG_MARK in attr_map
        self.close_control = self.close_control or _looks_like_close_control(tag, attr_map)
        self.refs.extend(
            value.strip(_URL_WHITESPACE) for name, value in attrs if name.lower() in {"src", "href", "poster"} and value
        )
        style_refs = _css_refs(attr_map.get("style", ""))
        self.refs.extend(style_refs)
        srcset = attr_map.get("srcset", "")
        srcset_refs = _srcset_refs(srcset)
        self.refs.extend(srcset_refs)

        for name in attr_map:
            if name in _INLINE_EVENT_ATTRIBUTES:
                self.inline_handlers.append(f"<{tag} {name}>")

        if tag == "script":
            src = attr_map.get("src", "").strip(_URL_WHITESPACE)
            script_type = attr_map.get("type", "").strip().lower()
            classic = not script_type or script_type in _JS_MIME_TYPES
            if not src and (classic or script_type in {"module", "importmap", "speculationrules"}):
                self.inline_scripts += 1
            elif src and classic:
                self.classic_scripts.append(src)

        resource_refs = [attr_map[name].strip(_URL_WHITESPACE) for name in ("src", "poster") if attr_map.get(name)]
        link_relations = set(attr_map.get("rel", "").lower().split())
        if tag == "link" and attr_map.get("href") and link_relations.intersection(_RESOURCE_LINK_RELATIONS):
            resource_refs.append(attr_map["href"].strip(_URL_WHITESPACE))
        resource_refs.extend(style_refs)
        resource_refs.extend(srcset_refs)
        self.remote_resources.extend(ref for ref in resource_refs if ref.lower().startswith(_REMOTE_RESOURCE))

    def handle_data(self, data: str) -> None:
        if self.in_style:
            refs = _css_refs(data)
            self.refs.extend(refs)
            self.remote_resources.extend(ref for ref in refs if ref.lower().startswith(_REMOTE_RESOURCE))

    def handle_endtag(self, tag: str) -> None:
        if tag == "style":
            self.in_style = False

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)


def _javascript_without_comments(text: str, *, blank_strings: bool) -> str:
    """Blank JS comments and optionally strings without changing line layout."""
    result = list(text)
    index = 0
    state = "code"
    quote = ""
    while index < len(text):
        char = text[index]
        following = text[index + 1] if index + 1 < len(text) else ""
        if state == "code":
            if char in {"'", '"', "`"}:
                state = "string"
                quote = char
                if blank_strings:
                    result[index] = " "
            elif char == "/" and following == "/":
                state = "line_comment"
                result[index] = result[index + 1] = " "
                index += 1
            elif char == "/" and following == "*":
                state = "block_comment"
                result[index] = result[index + 1] = " "
                index += 1
        elif state == "string":
            if char == "\\":
                if blank_strings:
                    result[index] = " "
                if index + 1 < len(text):
                    if blank_strings:
                        result[index + 1] = " "
                    index += 1
            else:
                if blank_strings:
                    result[index] = " "
                if char == quote:
                    state = "code"
        elif state == "line_comment":
            result[index] = " "
            if char in {"\n", "\r"}:
                state = "code"
        else:
            result[index] = " "
            if char == "*" and following == "/":
                result[index + 1] = " "
                index += 1
                state = "code"
        index += 1
    return "".join(result)


def _resolve_local_path(root: Path, base: Path, path: str) -> Path:
    candidate = root / path.lstrip("/") if path.startswith("/") else base / path
    try:
        candidate = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError("unresolvable local path") from exc
    candidate.relative_to(root)
    return candidate


def _resolve_entry_path(root: Path, entry: str) -> Path:
    if any(part in {"", ".", ".."} for part in entry.split("/")) or any(c in entry for c in ("?", "#", "\\", "\0")):
        raise ValueError(f"Invalid local page path: {entry!r}")
    return _resolve_local_path(root, root, entry)


def _resolve_local_reference(root: Path, base: Path, ref: str) -> Path:
    path = _strip_query(ref)
    # The runtime rejects malformed escapes and encoded path separators.
    if re.search(r"%(?:2f|5c|(?![0-9a-f]{2}))", path, re.IGNORECASE):
        raise ValueError("invalid URL path escape")
    return _resolve_local_path(root, base, unquote(path, errors="strict"))


def _scan_page_group(plugin_root: Path, root: Path, entries: list[str]) -> dict:
    entry_paths: list[Path] = []
    missing: list[str] = []
    for entry in entries:
        try:
            path = _resolve_entry_path(root, entry)
        except ValueError:
            path = None
        if path is None or not path.is_file():
            missing.append(f"Trusted local page entry references {entry}")
        elif path not in entry_paths:
            entry_paths.append(path)

    queue = [(path, path) for path in entry_paths]
    seen_graph: set[tuple[Path, Path]] = set()
    files: set[Path] = set()
    html_marks: dict[Path, dict[str, bool]] = {}
    close_entries = dict.fromkeys(entry_paths, False)
    independent_close_entries = dict.fromkeys(entry_paths, False)
    classic_scripts: dict[Path, set[Path]] = {entry: set() for entry in entry_paths}
    js_candidates: list[tuple[Path, Path, str]] = []
    unparsed_html: list[str] = []
    inline_scripts: list[str] = []
    inline_handlers: list[str] = []
    network_refs: list[tuple[str, str]] = []

    while queue:
        path, origin = queue.pop(0)
        if (path, origin) in seen_graph:
            continue
        seen_graph.add((path, origin))
        files.add(path)
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError as exc:
            unparsed_html.append(f"{path.relative_to(plugin_root)}: {exc}")
            continue
        suffix = path.suffix.lower()
        refs: list[str] = []
        if suffix in _HTML_SUFFIXES or (path == origin and not suffix):
            scanner = _HtmlScanner()
            try:
                scanner.feed(text)
                scanner.close()
            except ValueError as exc:
                unparsed_html.append(f"{path.relative_to(plugin_root).as_posix()}: {type(exc).__name__}")
            html_marks[path] = {
                "hit_shape": scanner.hit_shape,
                "drag_handle": scanner.drag_handle,
                "close_control": scanner.close_control,
            }
            refs = scanner.refs
            rel = path.relative_to(plugin_root).as_posix()
            if scanner.inline_scripts:
                inline_scripts.append(f"{rel} ({scanner.inline_scripts} occurrence(s))")
            inline_handlers.extend(f"{rel}: {item}" for item in scanner.inline_handlers)
            network_refs.extend((rel, ref) for ref in scanner.remote_resources)
            if path == origin:
                for ref in scanner.classic_scripts:
                    if not _is_local_ref(ref):
                        continue
                    try:
                        classic_path = _resolve_local_reference(root, path.parent, ref)
                    except ValueError:
                        continue
                    classic_scripts[origin].add(classic_path)
        elif suffix == ".css":
            refs = _css_refs(text)
            rel = path.relative_to(plugin_root).as_posix()
            network_refs.extend((rel, ref) for ref in refs if ref.lower().startswith(_REMOTE_RESOURCE))
        else:
            contains_close = _has_nexus_close_call(text)
            close_entries[origin] = close_entries[origin] or contains_close
            independent_close_entries[origin] = independent_close_entries[origin] or (
                contains_close and path in classic_scripts[origin]
            )
            module_source = _javascript_without_comments(text, blank_strings=False)
            for ref in _IMPORT_RE_JS.findall(module_source):
                if ref.lower().startswith(_REMOTE_RESOURCE):
                    network_refs.append((path.relative_to(plugin_root).as_posix(), ref))
                if not _is_local_ref(ref):
                    continue
                try:
                    module_path = _resolve_local_reference(root, path.parent, ref)
                except ValueError:
                    missing.append(f"{path.relative_to(plugin_root).as_posix()} references {ref}")
                    continue
                if not module_path.is_file():
                    missing.append(f"{path.relative_to(plugin_root).as_posix()} references {ref}")
                elif module_path.suffix.lower() in _PAGE_SUFFIXES and (module_path, origin) not in seen_graph:
                    queue.append((module_path, origin))
            js_candidates.extend((origin, path, ref) for ref in _ASSET_RE_JS.findall(text))

        rel = path.relative_to(plugin_root).as_posix()
        for ref in refs:
            clean = _strip_query(ref)
            if not clean or not _is_local_ref(clean):
                continue
            try:
                candidate = _resolve_local_reference(root, path.parent, ref)
            except ValueError:
                missing.append(f"{rel} references {ref}")
                continue
            if not candidate.is_file():
                missing.append(f"{rel} references {ref}")
                continue
            if (
                candidate.is_file()
                and candidate.suffix.lower() in _PAGE_SUFFIXES
                and (candidate, origin) not in seen_graph
            ):
                queue.append((candidate, origin))

    js_missing: list[str] = []
    seen_candidates: set[tuple[Path, str]] = set()
    for origin, source, ref in js_candidates:
        item = (source, ref)
        if item in seen_candidates:
            continue
        seen_candidates.add(item)
        try:
            candidate = _resolve_local_reference(root, source.parent, ref)
        except ValueError:
            candidate = None
        if candidate is None or not candidate.is_file():
            js_missing.append(f"{source.relative_to(plugin_root).as_posix()} contains {ref}")

    remote_resources = []
    loopback_resources = []
    for rel, url in dict.fromkeys(network_refs):
        dependencies = loopback_resources if _is_loopback_resource(url) else remote_resources
        dependencies.append(f"{rel} references {url}")

    entry_marks = []
    for entry in entry_paths:
        flags = html_marks.get(entry, {"hit_shape": False, "drag_handle": False, "close_control": False})
        entry_marks.append(
            {
                "path": entry.relative_to(plugin_root).as_posix(),
                "resource_root": root.relative_to(plugin_root).as_posix(),
                **flags,
                "close_entry": close_entries[entry],
                "independent_close_entry": independent_close_entries[entry],
            }
        )
    return {
        "entry_paths": entry_paths,
        "entry_marks": entry_marks,
        "files": files,
        "html_files": set(html_marks),
        "missing": list(dict.fromkeys(missing))[:50],
        "js_missing": js_missing[:50],
        "unparsed_html": unparsed_html,
        "inline_scripts": inline_scripts,
        "inline_handlers": inline_handlers,
        "remote_resources": remote_resources[:50],
        "loopback_resources": loopback_resources[:50],
    }


def _scan_reachable_pages(root: Path, entries: set[tuple[Path, str]]) -> dict:
    groups = {}
    for page_root, entry in sorted(entries):
        groups.setdefault(page_root, []).append(entry)
    merged = _scan_page_group(root, root, [])
    for page_root, paths in groups.items():
        for key, values in _scan_page_group(root, page_root, paths).items():
            if isinstance(values, set):
                merged[key].update(values)
            else:
                merged[key].extend(values)
    return merged


class _DragSafetyScanner(HTMLParser):
    """Find custom interactive controls swallowed by a parent drag region."""

    def __init__(self, *, label: str) -> None:
        super().__init__(convert_charrefs=True)
        self._label = label
        self._stack: list[tuple[str, bool, bool]] = []
        self.unprotected_controls: list[str] = []
        self.unprotected_close_controls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {name.lower(): value or "" for name, value in attrs}
        parent_drag = self._stack[-1][1] if self._stack else False
        parent_no_drag = self._stack[-1][2] if self._stack else False
        in_drag = parent_drag or "data-nexus-drag" in attr_map
        in_no_drag = parent_no_drag or self._is_no_drag(tag, attr_map)

        if in_drag and not in_no_drag and "-" in tag:
            description = self._describe(tag, attr_map)
            if _looks_like_close_control(tag, attr_map):
                self.unprotected_close_controls.append(description)
            elif self._looks_interactive(tag, attr_map):
                self.unprotected_controls.append(description)

        if tag not in _HTML_VOID_TAGS:
            self._stack.append((tag, in_drag, in_no_drag))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                del self._stack[index:]
                return

    @staticmethod
    def _is_no_drag(tag: str, attrs: dict[str, str]) -> bool:
        if "data-nexus-no-drag" in attrs or tag in _NATIVE_NO_DRAG_TAGS:
            return True
        if tag == "a" and "href" in attrs:
            return True
        return "contenteditable" in attrs

    @staticmethod
    def _looks_interactive(tag: str, attrs: dict[str, str]) -> bool:
        name_tokens = set(re.split(r"[-_]", tag))
        role = attrs.get("role", "").strip().lower()
        return bool(
            name_tokens.intersection(_INTERACTIVE_CUSTOM_TOKENS) or role in _INTERACTIVE_ROLES or "tabindex" in attrs
        )

    def _describe(self, tag: str, attrs: dict[str, str]) -> str:
        suffix = f"#{attrs['id']}" if attrs.get("id") else ""
        return f"{self._label}: <{tag}{suffix}>"


def _scan_drag_safety(root: Path, html_paths: list[Path]) -> dict:
    controls: list[str] = []
    close_controls: list[str] = []
    unparsed: list[str] = []
    for path in sorted(html_paths):
        rel = path.relative_to(root).as_posix()
        scanner = _DragSafetyScanner(label=str(rel))
        try:
            scanner.feed(path.read_text(encoding="utf-8", errors="ignore"))
            scanner.close()
        except (OSError, ValueError) as exc:
            unparsed.append(f"{rel}: {type(exc).__name__}")
            continue
        controls.extend(scanner.unprotected_controls)
        close_controls.extend(scanner.unprotected_close_controls)
    return {
        "unprotected_custom_controls": controls,
        "unprotected_custom_close_controls": close_controls,
        "unparsed": unparsed,
    }


_ALLOW_TOKENS = ("no-hit", "no-drag", "no-close")


def _parse_args(argv: list[str]):
    """Return (plugin_dir, allow_set, offline, error)."""
    plugin_dir = None
    offline = False
    allow: set[str] = set()
    args = argv[1:]
    index = 0
    while index < len(args):
        key = args[index]
        if key == "--offline":
            offline = True
            index += 1
        elif key == "--allow":
            if index + 1 >= len(args):
                return None, allow, offline, "--allow requires an exemption (optional: no-hit,no-drag,no-close)."
            for token in args[index + 1].split(","):
                token = token.strip()
                if token:
                    allow.add(token)
            index += 2
        elif not key.startswith("-") and plugin_dir is None:
            plugin_dir = key
            index += 1
        else:
            return None, allow, offline, f"Unknown or extra argument: {key}"
    unknown = sorted(allow.difference(_ALLOW_TOKENS))
    if unknown:
        return (
            None,
            allow,
            offline,
            ("Unknown --allow item(s): " + ",".join(unknown) + " (optional: no-hit,no-drag,no-close)"),
        )
    return plugin_dir, allow, offline, None


def main(argv: list[str]) -> int:
    plugin_dir, allow, offline, error = _parse_args(argv)
    if error is not None:
        _json_out({"schema": 1, "tool": "nexus-web-check-page", "ok": False, "error": error})
        return 2
    if plugin_dir is None:
        _json_out(
            {
                "schema": 1,
                "tool": "nexus-web-check-page",
                "ok": False,
                "error": "Usage: python3 check_page.py <add-on-directory> [--offline] [--allow no-hit,no-drag,no-close]",
            }
        )
        return 2
    root = Path(plugin_dir).expanduser().resolve(strict=False)
    if not root.is_dir():
        _json_out(
            {"schema": 1, "tool": "nexus-web-check-page", "ok": False, "error": f"Directory does not exist: {root}"}
        )
        return 2

    decls = _scan_window_decls(root)
    pages = _scan_reachable_pages(root, decls["local_entries"])
    transparent_pages = _scan_reachable_pages(root, decls["transparent_entries"])
    entry_paths = pages["entry_paths"]
    html_paths = sorted(transparent_pages["html_files"])
    drag_safety = _scan_drag_safety(root, html_paths)
    entry_marks = pages["entry_marks"]
    required_marks = transparent_pages["entry_marks"]
    transparent_entries = {item["path"] for item in required_marks}
    hit_shape = bool(required_marks) and all(item["hit_shape"] for item in required_marks)
    drag_handle = bool(required_marks) and all(item["drag_handle"] for item in required_marks)
    close_control = bool(required_marks) and all(item["close_control"] for item in required_marks)
    close_entry = bool(required_marks) and all(item["close_entry"] for item in required_marks)
    independent_close_entry = bool(required_marks) and all(item["independent_close_entry"] for item in required_marks)
    problems: list[str] = list(decls["invalid_pages"])
    warnings: list[str] = []
    hints: list[str] = []
    template_residue = _scan_template_residue(root)

    if decls["window_calls"] == 0:
        warnings.append("No web.window(...) declaration found—make sure the scanner is pointed at the add-on root.")
    if decls["transparent_dynamic"]:
        warnings.append(
            "`transparent` uses a variable/expression and cannot be determined statically—manually verify the page "
            "obligations for the corresponding window."
        )
    if decls["unparsed"]:
        warnings.append("Some Python files failed to parse (skipped): " + ", ".join(decls["unparsed"]))
    if decls["unresolved_local_apps"]:
        warnings.append(
            "Some windows use web.local_app(...) entrypoints that cannot be resolved statically "
            "(dynamic path or custom root): " + ", ".join(decls["unresolved_local_apps"])
        )
    if decls["unresolved_page_windows"]:
        warnings.append(
            "Some windows do not have statically traceable trusted local page entrypoints: "
            + ", ".join(decls["unresolved_page_windows"])
        )
    if decls["unresolved_transparent_windows"]:
        warnings.append(
            "Some transparent windows cannot be mapped to trusted local page entrypoints by static analysis: "
            + ", ".join(decls["unresolved_transparent_windows"])
        )
    if pages["unparsed_html"]:
        warnings.append(
            "Some HTML reachable from an entrypoint could not be parsed completely: "
            + ", ".join(pages["unparsed_html"])
        )
    if drag_safety["unparsed"]:
        warnings.append(
            "Drag-safety checks could not be completed for some HTML files: " + ", ".join(drag_safety["unparsed"])
        )

    if decls["transparent_true"]:
        if "no-close" in allow:
            hints.append(
                "The page close-control check was exempted: use this only when a strict reference image intentionally "
                "omits a close control and an external add-on entry point implements a real toggle; opening, closing, "
                "and reopening must still be verified in normal Blender."
            )
        if decls["unresolved_transparent_windows"]:
            hints.append(
                "Transparent windows that cannot be resolved statically require manual review; the checker will not "
                "misreport an unknown state as passed or failed."
            )
        if required_marks and not hit_shape and "no-hit" not in allow:
            problems.append("Transparent window is missing the data-nexus-window hit-shape marker.")
            hints.append(
                "The transparent window has no native frame: the outermost trusted local page container must be marked "
                "data-nexus-window (configure its shape with data-nexus-hit); otherwise transparent areas use "
                "rectangular hit testing and rounded corners can swallow clicks outside the shape (preventing clicks "
                "from reaching Blender). See references/30-windows-and-layout.md."
            )
        if required_marks and not drag_handle and "no-drag" not in allow:
            problems.append(
                "Transparent window is missing the data-nexus-drag drag-handle marker—the window cannot be dragged."
            )
            hints.append(
                "Mark the title bar (or the drag region in the design) with data-nexus-drag; shallow native controls "
                "on the page are excluded automatically. Third-party Web Components must be explicitly marked "
                "data-nexus-no-drag. Whole-page replacements and build output are most likely to lose this marker; a "
                "screenshot cannot reveal the problem."
            )
        if required_marks and not close_control and "no-close" not in allow:
            problems.append("Transparent window is missing an identifiable close control.")
            hints.append(
                "Give the close button an explicit id/class, title, or aria-label (for example, close), and wire it to "
                "the host close script."
            )
        if required_marks and not close_entry and "no-close" not in allow:
            problems.append(
                "No reachable dependency of the trusted local page contains a close call (webui.window.close)."
            )
            hints.append(
                "Keep a close entry in the design (a button calling webui.window.close()), or confirm another "
                "window-closing path; wire it in the static layer of an external script—the button is dead when the "
                "frontend framework runtime has not started."
            )
        elif required_marks and not independent_close_entry and "no-close" not in allow:
            problems.append(
                "The close call exists only in the application-module dependency graph; a directly loaded classic host "
                "script is missing."
            )
            hints.append(
                "Put the close-button wiring in a classic external script loaded directly by the entry HTML (for "
                "example, host.js), and keep it independent of React, Vue, Svelte, and other application modules."
            )
        unsafe_controls = [
            *drag_safety["unprotected_custom_close_controls"],
            *drag_safety["unprotected_custom_controls"],
        ]
        if unsafe_controls and "no-drag" not in allow:
            problems.append(
                "Third-party interactive controls in the drag region are missing data-nexus-no-drag: "
                + ", ".join(unsafe_controls)
            )
            hints.append(
                "Automatic no-drag handling covers only shallow native button/input/textarea/select, a[href], and "
                "[contenteditable]. Buttons inside Web Components live in Shadow DOM, so the host cannot identify "
                "them automatically. Mark the component host with data-nexus-no-drag or move it outside the drag "
                "region."
            )
        if problems or warnings:
            hints.append(
                "After a whole-page replacement (third-party library build output or a hand-written page), rebuild all "
                "three markers and rerun this script before every delivery. Use --allow only when the user explicitly "
                "omits that item, or a strict reference image has no page close control and a real external toggle "
                "already exists; do not use it to hide an accidentally lost marker."
            )
    elif entry_paths and not decls["transparent_dynamic"]:
        hints.append(
            "No statically identified transparent local page—page marker checks skipped (opaque windows use rectangular "
            "hit testing)."
        )

    problems.extend("Trusted local page references a missing resource: " + item for item in pages["missing"])
    problems.extend(
        "Trusted local pages may not contain inline executable scripts: " + item for item in pages["inline_scripts"]
    )
    problems.extend(
        "Trusted local pages may not contain inline event handlers: " + item for item in pages["inline_handlers"]
    )
    if pages["remote_resources"]:
        hints.append("Verify listed network dependencies at runtime and disclose connectivity requirements.")
        if offline:
            problems.extend(
                "Offline delivery references a network resource: " + item for item in pages["remote_resources"]
            )
    if pages["loopback_resources"]:
        hints.append("Verify loopback resources with the required service running on the delivery machine.")
    for window in decls["nonlocal_windows"]:
        kind, location = window["kind"], window["location"]
        hints.append(f"{location}: {kind} has no packaged local document to scan; verify the running page.")
        if kind == "dev_server":
            hints.append(f"{location}: start the loopback service and verify offline operation if required.")
        if offline and kind == "remote_page":
            problems.append(f"{location}: a remote website requires a connection for offline delivery.")
    if template_residue:
        problems.append("Uncleaned template placeholders: " + ", ".join(template_residue))
        hints.append(
            "After instantiating the template, replace the add-on ID, class-name prefix, display name, and maintainer "
            "consistently, and remove TEMPLATE instructional comments."
        )
    warnings.extend(
        "Resource references in build output require review (the runtime resolves them relative to the page directory "
        "and may return 404): " + item
        for item in pages["js_missing"]
    )
    if pages["missing"] or pages["js_missing"]:
        hints.append(
            "Resource 404s are silent (a screenshot may not reveal them): build-output resource paths resolve relative "
            "to the page document base, and scripts under vendor/ can end up at the wrong depth. Inline images and "
            "fonts as data URLs or add the files at the referenced location."
        )

    coverage_complete = (
        bool(decls["local_entries"] or decls["nonlocal_windows"])
        and not warnings
        and not any(
            (
                decls["transparent_dynamic"],
                decls["unparsed"],
                decls["unresolved_local_apps"],
                decls["unresolved_page_windows"],
                decls["unresolved_transparent_windows"],
                pages["unparsed_html"],
                drag_safety["unparsed"],
            )
        )
    )

    _json_out(
        {
            "schema": 1,
            "tool": "nexus-web-check-page",
            "plugin_dir": str(root),
            "ok": not problems,
            "coverage_complete": coverage_complete,
            "window_calls": decls["window_calls"],
            "transparent_windows": decls["transparent_true"],
            "transparent_entry_pages": sorted(transparent_entries),
            "entry_pages": [path.relative_to(root).as_posix() for path in entry_paths],
            "nonlocal_windows": decls["nonlocal_windows"],
            "remote_resources": pages["remote_resources"],
            "loopback_resources": pages["loopback_resources"],
            "unresolved_local_apps": decls["unresolved_local_apps"],
            "unresolved_page_windows": decls["unresolved_page_windows"],
            "unresolved_transparent_windows": decls["unresolved_transparent_windows"],
            "page_files_scanned": len(pages["files"]),
            "markers": {
                "hit_shape": hit_shape,
                "drag_handle": drag_handle,
                "close_control": close_control,
                "close_entry": close_entry,
                "independent_close_entry": independent_close_entry,
            },
            "entry_markers": entry_marks,
            "drag_safety": drag_safety,
            "template_residue": template_residue,
            "problems": problems,
            "warnings": warnings,
            "hints": hints,
            "allowed": sorted(allow),
            "missing_resources": pages["missing"],
        }
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:  # the checker must never crash without a report
        _json_out({"schema": 1, "tool": "nexus-web-check-page", "ok": False, "error": f"{type(exc).__name__}: {exc}"})
        sys.exit(2)
