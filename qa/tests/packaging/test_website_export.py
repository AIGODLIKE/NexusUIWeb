from __future__ import annotations

import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from qa.tests._paths import REPO_ROOT

_EXPORTER = "website/tools/export_site.py"
_PRIVATE_MARKER = "NEVER_PUBLISH_THIS_PROJECT_PAYLOAD"


@pytest.fixture
def website_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    shutil.copytree(
        REPO_ROOT / "website",
        root / "website",
        ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".DS_Store"),
    )
    for name in ("website/.env", "website/website-source.tar.gz", "skill/plugin-template.py", "private/credentials"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_PRIVATE_MARKER, encoding="utf-8")
    return root


def _export(root: Path, output: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(root / _EXPORTER), "--output-dir", str(output)],
        cwd=output.parent,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _symlink(path: Path, target: Path, *, directory: bool = False) -> None:
    try:
        path.symlink_to(target, target_is_directory=directory)
    except OSError as error:
        pytest.skip(f"Symlink creation is unavailable: {error}")


def test_export_contains_all_public_pages_and_only_their_presentation(website_repo: Path, tmp_path: Path) -> None:
    site = website_repo / "website"
    expected = {path.relative_to(site).as_posix() for path in (site / "articles").glob("*.html")}
    assert len(expected) == 55
    expected.update(
        {
            "index.html",
            "index.en.html",
            "ai.html",
            "presentation/site.js",
            "presentation/site.css",
            "presentation/reading.js",
            "presentation/share.jpg",
            "presentation/share-en.jpg",
        }
    )
    # These files are used to prepare the offline manual. Its implementation text must
    # stay out of the public reading copy even when it has been inserted inline.
    for filename, field in (
        ("starter-sources.js", 'SITE_STARTER_SOURCES.files["__init__.py"]'),
        ("api-sources.js", "SITE_API_SOURCES.definitions.WebBridge"),
    ):
        with (site / "content/generated" / filename).open("a", encoding="utf-8") as stream:
            stream.write(f'\n{field} += "\\n# {_PRIVATE_MARKER}";\n')
    output = tmp_path / "export"
    result = _export(website_repo, output)
    assert result.returncode == 0, result.stderr
    with tarfile.open(output / "site.tar") as archive:
        names = archive.getnames()
        assert set(names) == expected
        assert len(names) == 63
        for member in archive:
            assert member.isfile() and member.mode == 0o644
            extracted = archive.extractfile(member)
            assert extracted is not None
            payload = extracted.read()
            assert payload and _PRIVATE_MARKER.encode() not in payload, member.name
            if member.name in {"presentation/share.jpg", "presentation/share-en.jpg"}:
                assert payload == (site / "assets" / Path(member.name).name).read_bytes()
            elif member.name.endswith(".html"):
                assert b"presentation/site.js" in payload, member.name
            else:
                assert b"sourceMappingURL=" not in payload, member.name
    assert list(output.iterdir()) == [output / "site.tar"]
    second = tmp_path / "second"
    assert _export(website_repo, second).returncode == 0
    assert (output / "site.tar").read_bytes() == (second / "site.tar").read_bytes()


@pytest.mark.parametrize("name", ("website-source.tar.gz", "plugin-template.py"))
def test_export_refuses_extra_introduction_files(website_repo: Path, tmp_path: Path, name: str) -> None:
    (website_repo / "website/intro" / name).write_text(_PRIVATE_MARKER, encoding="utf-8")
    result = _export(website_repo, tmp_path / "export")
    assert result.returncode != 0 and "introduction" in result.stderr
    assert not (tmp_path / "export/site.tar").exists()


def test_export_requires_introduction(website_repo: Path, tmp_path: Path) -> None:
    (website_repo / "website/intro/index.html").unlink()
    result = _export(website_repo, tmp_path / "export")
    assert result.returncode != 0 and "introduction" in result.stderr


@pytest.mark.parametrize("name", ("site.tar", "website-source.tar.gz"))
def test_export_never_follows_dangling_output_links(website_repo: Path, tmp_path: Path, name: str) -> None:
    output = tmp_path / "export"
    output.mkdir()
    target = tmp_path / "do-not-create"
    link = output / name
    _symlink(link, target)
    result = _export(website_repo, output)
    assert result.returncode != 0
    assert not target.exists()
    assert link.is_symlink()
    assert list(output.iterdir()) == [link]


def test_export_refuses_symlinked_source_directories(website_repo: Path, tmp_path: Path) -> None:
    intro = website_repo / "website/intro"
    private = website_repo / "private/intro"
    intro.rename(private)
    _symlink(intro, private, directory=True)
    result = _export(website_repo, tmp_path / "export")
    assert result.returncode != 0
    assert "introduction" in result.stderr


def test_export_refuses_symlinked_introduction_page(website_repo: Path, tmp_path: Path) -> None:
    page = website_repo / "website/intro/index.html"
    page.unlink()
    _symlink(page, website_repo / "private/credentials")
    result = _export(website_repo, tmp_path / "export")
    assert result.returncode != 0
    assert "introduction" in result.stderr
    assert not (tmp_path / "export/site.tar").exists()


def test_export_refuses_linked_reading_input(website_repo: Path, tmp_path: Path) -> None:
    script = website_repo / "website/content/generated/api-sources.js"
    script.unlink()
    _symlink(script, website_repo / "private/credentials")
    result = _export(website_repo, tmp_path / "export")
    assert result.returncode != 0 and "symlink" in result.stderr.lower()
    assert not (tmp_path / "export/site.tar").exists()


def test_export_refuses_hidden_environment_files(website_repo: Path, tmp_path: Path) -> None:
    path = website_repo / "website/intro/.env.production"
    path.write_text("private", encoding="utf-8")
    result = _export(website_repo, tmp_path / "export")
    assert result.returncode != 0
    assert "introduction" in result.stderr


def test_export_preserves_existing_archives(website_repo: Path, tmp_path: Path) -> None:
    output = tmp_path / "export"
    output.mkdir()
    existing = output / "site.tar"
    existing.write_bytes(b"keep")
    result = _export(website_repo, output)
    assert result.returncode != 0
    assert existing.read_bytes() == b"keep"
    assert list(output.iterdir()) == [existing]


def test_export_refuses_output_inside_website(website_repo: Path) -> None:
    output = website_repo / "website/export"
    result = _export(website_repo, output)
    assert result.returncode != 0
    assert not output.exists()
