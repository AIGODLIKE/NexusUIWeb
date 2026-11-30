"""Refresh content-based cache versions for the website's entry resources."""

import re
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "tools" / "shell.html"
RESOURCE = re.compile(r'((?:src|href)=")([^"?#]+\.(?:js|css))(?:\?v=[0-9a-f]+)?(")')


def refresh() -> None:
    def version(match: re.Match[str]) -> str:
        source = ROOT / match[2]
        digest = sha256(source.read_bytes()).hexdigest()[:16]
        return f"{match[1]}{match[2]}?v={digest}{match[3]}"

    original = ENTRY.read_text(encoding="utf-8")
    updated = RESOURCE.sub(version, original)
    if updated != original:
        ENTRY.write_text(updated, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    refresh()
