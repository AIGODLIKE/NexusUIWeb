"""Generated source blocks for the Skill API reference files.

The skill quick-reference files (95/96) are maintained from locked sources:
- 95 follows qa/tests/contracts/public_api_baseline.txt
- 96 follows the public TypeScript declarations in nexus_web/websdk/

Each file keeps a concise hand-written guide followed by an exact generated
source block and a matching source hash. Run this module after intentionally
updating either public source:

    .venv/bin/python3 qa/tests/contracts/skill_freshness.py

The contract test fails when the source hash or generated block is stale.
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILL_REFERENCES = REPO_ROOT / "skill" / "nexus-ui-web" / "references"

_STAMP_RE = re.compile(r"<!--\s*source-sha256:\s*([0-9a-f]{64})\s*-->")
_GENERATED_START = "<!-- BEGIN GENERATED API -->"
_GENERATED_END = "<!-- END GENERATED API -->"
_WEBSDK_DECLARATIONS = (
    "nexus-webui.d.ts",
    "nexus-resource-io.d.ts",
)

_TARGETS = {
    "95-python-api-reference.md": "public_api_baseline",
    "96-page-sdk-reference.md": "websdk",
}


def _normalized_text_bytes(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _hash_public_api_baseline() -> str:
    source = _normalized_text_bytes(REPO_ROOT / "qa/tests/contracts/public_api_baseline.txt")
    return hashlib.sha256(source).hexdigest()


def _hash_websdk() -> str:
    websdk = REPO_ROOT / "nexus_web" / "websdk"
    digest = hashlib.sha256()
    for path in sorted(websdk.iterdir()):
        if path.is_file() and path.suffix in {".js", ".ts"}:
            digest.update(path.name.encode("utf-8"))
            digest.update(hashlib.sha256(_normalized_text_bytes(path)).hexdigest().encode("ascii"))
    return digest.hexdigest()


def _source_hash(kind: str) -> str:
    if kind == "public_api_baseline":
        return _hash_public_api_baseline()
    if kind == "websdk":
        return _hash_websdk()
    raise ValueError(f"unknown freshness source: {kind}")


def stamped_hash(path: Path) -> str | None:
    match = _STAMP_RE.search(path.read_text(encoding="utf-8"))
    return match.group(1) if match else None


def _python_generated_body() -> str:
    baseline = (REPO_ROOT / "qa/tests/contracts/public_api_baseline.txt").read_text(encoding="utf-8")
    module_index = baseline.find("## module ")
    if module_index < 0:
        raise ValueError("public API baseline has no module sections")
    public_surface = baseline[module_index:].rstrip()
    return (
        "## Complete Python public surface (auto-generated)\n\n"
        "These definitions come directly from the project's public API baseline and include public names, parameters, "
        "return values, type fields, and enums. This is the exact inventory for the framework version used by this "
        "Skill; do not edit it manually.\n\n"
        "```text\n"
        f"{public_surface}\n"
        "```"
    )


def _websdk_generated_body() -> str:
    websdk = REPO_ROOT / "nexus_web" / "websdk"
    sections = [
        "## Complete page SDK definitions (auto-generated)",
        "",
        "This content comes directly from the project's public TypeScript type files and preserves the complete "
        "interface definitions and semantic comments. It includes the main SDK, Resource IO, resource kit, "
        "transform interaction, and frontend adapters. This is the exact inventory for the framework version used "
        "by this Skill; do not edit it manually.",
    ]
    for filename in _WEBSDK_DECLARATIONS:
        path = websdk / filename
        if not path.is_file():
            raise FileNotFoundError(path)
        declarations = _normalized_text_bytes(path).decode("utf-8").rstrip()
        sections.extend(("", f"### `{filename}`", "", "```ts", declarations, "```"))
    return "\n".join(sections)


def generated_block(kind: str) -> str:
    if kind == "public_api_baseline":
        body = _python_generated_body()
    elif kind == "websdk":
        body = _websdk_generated_body()
    else:
        raise ValueError(f"unknown freshness source: {kind}")
    return f"{_GENERATED_START}\n{body}\n{_GENERATED_END}"


def generated_block_from_reference(path: Path) -> str | None:
    text = path.read_text(encoding="utf-8")
    start = text.find(_GENERATED_START)
    end = text.find(_GENERATED_END)
    if start < 0 or end < start:
        return None
    return text[start : end + len(_GENERATED_END)]


def _replace_generated_block(text: str, block: str) -> str:
    start = text.find(_GENERATED_START)
    end = text.find(_GENERATED_END)
    if start < 0 or end < start:
        raise ValueError("reference is missing generated API markers")
    suffix_start = end + len(_GENERATED_END)
    return f"{text[:start].rstrip()}\n\n{block}{text[suffix_start:]}"


def refresh_references() -> list[str]:
    rendered: list[tuple[Path, str, str]] = []
    for filename, kind in _TARGETS.items():
        path = SKILL_REFERENCES / filename
        if not path.is_file():
            raise FileNotFoundError(path)
        text = path.read_text(encoding="utf-8")
        text = _replace_generated_block(text, generated_block(kind))
        expected = _source_hash(kind)
        new_stamp = f"<!-- source-sha256: {expected} -->"
        if _STAMP_RE.search(text):
            text = _STAMP_RE.sub(new_stamp, text, count=1)
        else:
            lines = text.split("\n")
            lines.insert(1, new_stamp)
            text = "\n".join(lines)
        rendered.append((path, text, f"generated {filename}: {expected[:12]}…"))

    messages: list[str] = []
    for path, text, message in rendered:
        path.write_text(text, encoding="utf-8")
        messages.append(message)
    return messages


if __name__ == "__main__":
    for message in refresh_references():
        sys.stdout.write(message + "\n")
