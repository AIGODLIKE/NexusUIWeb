"""Regenerate the skill plugin-template manifest's framework path section.

The template manifest (skill/nexus-ui-web/assets/plugin-template/blender_manifest.toml)
keeps an explicit per-file allowlist for the embedded framework copy. Hand-maintaining
hundreds of paths rots quickly, so this module regenerates the [build] section from the
framework's own blender_manifest.toml:

    .venv/bin/python3 qa/tests/contracts/skill_template_manifest.py

The contract test fails when the template's framework paths drift from the framework
manifest; run this module to bring them back in sync after intentional changes.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
FRAMEWORK_MANIFEST = REPO_ROOT / "blender_manifest.toml"
TEMPLATE_MANIFEST = REPO_ROOT / "skill" / "nexus-ui-web" / "assets" / "plugin-template" / "blender_manifest.toml"

_FRAMEWORK_PATH_RE = re.compile(r'^\s*"(nexus_web/[^"]+)",?$')
_FIXED_HEAD_ENTRIES = (
    '"__init__.py"',
    '"_opening.py"',
    '"LICENSE"',
    '"NOTICE.md"',
    '"web/index.html"',
    '"web/style.css"',
    '"web/host.js"',
    '"web/app.js"',
)


def framework_paths() -> list[str]:
    """Return the framework's packaged nexus_web/ path list in manifest order."""
    paths: list[str] = []
    for line in FRAMEWORK_MANIFEST.read_text(encoding="utf-8").splitlines():
        match = _FRAMEWORK_PATH_RE.match(line)
        if match:
            paths.append(match.group(1))
    if not paths:
        raise RuntimeError("framework manifest exposes no nexus_web/ paths")
    return paths


def expected_build_section() -> str:
    """Return the complete [build] section the template manifest must carry."""
    entries = [f"  {entry}," for entry in _FIXED_HEAD_ENTRIES]
    entries += [f'  "{path}",' for path in framework_paths()]
    return "[build]\npaths = [\n" + "\n".join(entries) + "\n]\n"


def template_build_section() -> str:
    text = TEMPLATE_MANIFEST.read_text(encoding="utf-8")
    marker = text.index("[build]")
    return text[marker:]


def refresh_template_manifest() -> str:
    text = TEMPLATE_MANIFEST.read_text(encoding="utf-8")
    marker = text.index("[build]")
    head = text[:marker]
    TEMPLATE_MANIFEST.write_text(head + expected_build_section(), encoding="utf-8")
    return f"template manifest regenerated: {len(framework_paths())} framework paths"


if __name__ == "__main__":
    sys.stdout.write(refresh_template_manifest() + "\n")
