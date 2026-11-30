#!/usr/bin/env python3
"""Validate a destination for a brand-new Nexus UI Web add-on.

The checker is intentionally read-only.  It prevents a quick demo or new
add-on from being created inside the Nexus UI Web framework repository and
refuses to reuse an existing directory without an explicit update workflow.

Usage:
  python3 check_target.py /absolute/path/to/new_plugin

Exit code 0 means a report was produced; inspect its ``ok`` field.  Exit code
2 means the checker itself could not run.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

_PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def _json_out(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _is_framework_repo(path: Path) -> bool:
    return (
        (path / "nexus_web").is_dir()
        and (path / "docs").is_dir()
        and (path / "qa").is_dir()
        and (path / "blender_manifest.toml").is_file()
    )


def _protected_ancestor(target: Path) -> Path | None:
    start = target if target.is_dir() else target.parent
    for candidate in (start, *start.parents):
        if _is_framework_repo(candidate):
            return candidate
    return None


def _check_target(raw: str) -> dict:
    expanded = Path(raw).expanduser()
    target = expanded.resolve(strict=False)
    protected_root = _protected_ancestor(target)
    problems: list[str] = []
    hints: list[str] = []

    if not expanded.is_absolute():
        problems.append(
            "The target for a new add-on must use an absolute path to avoid writing to the wrong location relative to the "
            "current directory."
        )

    if protected_root is not None:
        problems.append(
            "The target is inside the Nexus UI Web framework repository and cannot be used as the location for a new "
            "add-on."
        )
        hints.append(
            "The framework repository can only supply nexus_web/ as the framework copy source; create a standalone "
            "add-on directory outside the repository."
        )

    if target.exists():
        problems.append("The target already exists and cannot be overwritten through the new add-on workflow.")
        hints.append(
            "If the user explicitly wants to modify an existing add-on, use the existing add-on workflow; otherwise "
            "choose a new add-on ID."
        )

    if not _PLUGIN_ID_RE.fullmatch(target.name):
        problems.append(
            "The target directory name is not a valid add-on ID (lowercase letters, digits, and underscores only, "
            "starting with a letter)."
        )

    parent = target.parent
    if not parent.is_dir():
        problems.append("The target's parent directory does not exist.")
    elif not os.access(parent, os.W_OK):
        problems.append("The target's parent directory is not writable.")

    return {
        "schema": 1,
        "tool": "nexus-web-check-target",
        "target": str(target),
        "ok": not problems,
        "purpose": "new_plugin_target",
        "protected_framework_root": str(protected_root) if protected_root else None,
        "problems": problems,
        "hints": hints,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        _json_out(
            {
                "schema": 1,
                "tool": "nexus-web-check-target",
                "ok": False,
                "error": "Usage: python3 check_target.py /absolute/path/new_plugin_id",
            }
        )
        return 2
    _json_out(_check_target(argv[1]))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:
        _json_out(
            {
                "schema": 1,
                "tool": "nexus-web-check-target",
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
        )
        sys.exit(2)
