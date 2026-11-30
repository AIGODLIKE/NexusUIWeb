"""Export the compiled public website and its reading edition."""

from __future__ import annotations

import argparse
import io
import subprocess
import tarfile
import tempfile
from pathlib import Path

SITE = Path(__file__).resolve().parents[1]
PUBLIC_FILES = {
    "index.html",
    "index.en.html",
    "ai.html",
    "articles/index.html",
    "presentation/site.css",
    "presentation/site.js",
    "presentation/reading.js",
    "presentation/share.jpg",
    "presentation/share-en.jpg",
    *(
        f"articles/api-api-{name}.html"
        for name in """
        actions adapters entry errors events install page-core page-files page-markers
        page-transform page-types resources state types windows
    """.split()
    ),
    *(
        f"articles/faq-faq-{name}.html"
        for name in """
        action blank drag hit install invisible open resource restart state
    """.split()
    ),
    *(
        f"articles/guide-{name}.html"
        for name in """
        action-state actions ai-start architecture compatibility develop entry-points events
        file-export file-import first-addon frontend input integrate license lifecycle obtain
        overview package page-resources preview requirements resources runtime security state
        transform transparent windows
    """.split()
    ),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    output = parser.parse_args().output_dir.resolve()
    if output.is_relative_to(SITE):
        parser.error("The output directory must be outside the website source tree.")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        parser.error("Use an empty export directory.")
    intro = SITE / "intro"
    page = intro / "index.html"
    if intro.is_symlink() or not intro.is_dir() or set(intro.iterdir()) != {page}:
        parser.error("The public introduction directory must contain only index.html.")
    if page.is_symlink() or not page.is_file() or not page.stat().st_size:
        parser.error("Invalid introduction page.")
    # The article templates run only on the maintenance computer. A linked input
    # must never let a file from another checkout enter the public build.
    for name in ("tools", "locales", "content", "pages", "demos", "assets", "shared"):
        folder = SITE / name
        if folder.is_symlink() or any(item.is_symlink() for item in folder.rglob("*")):
            parser.error(f"Symlinked website input in {name}.")
    with tempfile.TemporaryDirectory(prefix="nexus-public-site-") as temporary:
        build = Path(temporary)
        subprocess.run(["node", str(SITE / "tools/build_public_site.mjs"), str(build)], check=True)
        members = {}
        for item in build.rglob("*"):
            if item.is_symlink():
                parser.error("Unexpected link in generated website.")
            if item.is_dir():
                continue
            name = item.relative_to(build).as_posix()
            if not item.is_file() or name not in PUBLIC_FILES:
                parser.error(f"Unexpected generated file: {name}")
            members[name] = item
        if set(members) != PUBLIC_FILES:
            parser.error(
                "The public website must contain the complete pages, localized homepage and five presentation assets."
            )
        output.mkdir(parents=True, exist_ok=True)
        if any(output.iterdir()):
            parser.error("Use an empty export directory.")
        target = output / "site.tar"
        stream = target.open("xb")
        try:
            with stream, tarfile.open(fileobj=stream, mode="w") as archive:
                for name, item in sorted(members.items()):
                    content = item.read_bytes()
                    info = tarfile.TarInfo(name)
                    info.mode = 0o644
                    info.size = len(content)
                    archive.addfile(info, io.BytesIO(content))
        except BaseException:
            target.unlink(missing_ok=True)
            raise


if __name__ == "__main__":
    main()
