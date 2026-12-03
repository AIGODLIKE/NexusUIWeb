from __future__ import annotations

import json
import posixpath
import re
import runpy
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Callable, cast
from urllib.parse import unquote

import pytest

from qa.tests._paths import REPO_ROOT

CHECK_TARGET = REPO_ROOT / "skill" / "nexus-ui-web" / "scripts" / "check_target.py"
CHECK_ENV = REPO_ROOT / "skill" / "nexus-ui-web" / "scripts" / "check_env.py"
SKILL_ROOT = REPO_ROOT / "skill" / "nexus-ui-web"
_MARKDOWN_LINK = re.compile(r"!?\[[^]\n]*]\(([^)\n]+)\)")
_INLINE_CODE = re.compile(r"`+[^`\n]*`+")
_MARKDOWN_HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)


def _markdown_without_code_examples(source: str) -> str:
    prose_lines: list[str] = []
    active_fence: str | None = None
    for line in source.splitlines():
        stripped = line.lstrip()
        fence = next((marker for marker in ("```", "~~~") if stripped.startswith(marker)), None)
        if active_fence is not None:
            if fence == active_fence:
                active_fence = None
            continue
        if fence is not None:
            active_fence = fence
            continue
        prose_lines.append(_INLINE_CODE.sub("", line))
    return "\n".join(prose_lines)


def _local_markdown_target(raw_target: str) -> tuple[str, str] | None:
    target = raw_target.strip()
    if target.startswith("<") and ">" in target:
        target = target[1 : target.index(">")]
    else:
        target = target.split(maxsplit=1)[0]
    if target.startswith("//") or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target):
        return None
    path_text, _, fragment = target.partition("#")
    path_text = unquote(path_text.split("?", 1)[0])
    return path_text, unquote(fragment)


def _relative_skill_path(source_path: str, target_path: str) -> str:
    return posixpath.normpath(posixpath.join(Path(source_path).parent.as_posix(), target_path))


def _skill_reference_paths(skill_root: Path) -> frozenset[str]:
    return frozenset(path.relative_to(skill_root).as_posix() for path in (skill_root / "references").glob("*.md"))


def _task_route_reference_paths(skill_source: str) -> frozenset[str]:
    routed_paths: set[str] = set()
    for line in _markdown_without_code_examples(skill_source).splitlines():
        if not line.strip().startswith("|"):
            continue
        for raw_target in _MARKDOWN_LINK.findall(line):
            target = _local_markdown_target(raw_target)
            if target is None:
                continue
            path_text, _fragment = target
            if path_text.endswith(".md"):
                routed_paths.add(_relative_skill_path("SKILL.md", path_text))
    return frozenset(routed_paths)


def _skill_route_errors(skill_root: Path, skill_source: str) -> tuple[str, ...]:
    actual = _skill_reference_paths(skill_root)
    routed = _task_route_reference_paths(skill_source)
    orphaned = sorted(actual - routed)
    missing = sorted(routed - actual)
    errors: list[str] = []
    if orphaned:
        errors.append(f"orphan references: {', '.join(orphaned)}")
    if missing:
        errors.append(f"missing routed references: {', '.join(missing)}")
    return tuple(errors)


def _heading_anchors(source: str) -> frozenset[str]:
    anchors: set[str] = set()
    occurrences: dict[str, int] = {}
    for heading in _MARKDOWN_HEADING.findall(_markdown_without_code_examples(source)):
        plain_heading = re.sub(r"\[([^]]+)]\([^)]+\)", r"\1", _INLINE_CODE.sub("", heading))
        base = "".join(character.lower() for character in plain_heading if character.isalnum() or character in " _-")
        base = re.sub(r"\s+", "-", base.strip())
        if not base:
            continue
        occurrence = occurrences.get(base, 0)
        occurrences[base] = occurrence + 1
        anchors.add(base if occurrence == 0 else f"{base}-{occurrence}")
    return frozenset(anchors)


def _skill_doc_link_errors(skill_root: Path, source_path: str, source: str) -> tuple[str, ...]:
    errors: list[str] = []
    resolved_root = skill_root.resolve()
    for raw_target in _MARKDOWN_LINK.findall(_markdown_without_code_examples(source)):
        target = _local_markdown_target(raw_target)
        if target is None:
            continue
        path_text, fragment = target
        relative_target = _relative_skill_path(source_path, path_text or Path(source_path).name)
        resolved_target = (resolved_root / relative_target).resolve()
        try:
            rendered_target = resolved_target.relative_to(resolved_root).as_posix()
        except ValueError:
            errors.append(f"{source_path}: link {raw_target!r} points outside the Skill")
            continue
        if not resolved_target.is_file():
            errors.append(f"{source_path}: link {raw_target!r} target does not exist: {rendered_target}")
            continue
        if fragment:
            target_source = source if rendered_target == source_path else resolved_target.read_text(encoding="utf-8")
            if fragment not in _heading_anchors(target_source):
                errors.append(
                    f"{source_path}: link {raw_target!r} heading does not exist: {rendered_target}#{fragment}"
                )
    return tuple(errors)


def test_skill_task_routes_cover_exact_reference_set() -> None:
    skill_source = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert len(_skill_reference_paths(SKILL_ROOT)) == 20
    assert _skill_route_errors(SKILL_ROOT, skill_source) == ()


def test_skill_route_errors_report_orphan_and_missing_references(tmp_path: Path) -> None:
    skill_root = tmp_path / "skill"
    references = skill_root / "references"
    references.mkdir(parents=True)
    (references / "kept.md").touch()
    (references / "orphan.md").touch()
    skill_source = """
| Task | Read |
|---|---|
| Kept | [kept](references/kept.md) |
| Missing | [missing](references/missing.md) |
"""

    assert _skill_route_errors(skill_root, skill_source) == (
        "orphan references: references/orphan.md",
        "missing routed references: references/missing.md",
    )


def test_skill_markdown_local_links_and_headings_exist() -> None:
    markdown_paths = (SKILL_ROOT / "SKILL.md", *sorted((SKILL_ROOT / "references").glob("*.md")))
    errors = tuple(
        error
        for path in markdown_paths
        for error in _skill_doc_link_errors(
            SKILL_ROOT,
            path.relative_to(SKILL_ROOT).as_posix(),
            path.read_text(encoding="utf-8"),
        )
    )
    assert not errors, "Broken local Skill Markdown links:\n" + "\n".join(errors)


def test_skill_link_errors_report_missing_target_and_heading(tmp_path: Path) -> None:
    skill_root = tmp_path / "skill"
    references = skill_root / "references"
    references.mkdir(parents=True)
    (references / "target.md").write_text("# Existing Heading\n", encoding="utf-8")
    skill_source = """
[missing](references/missing.md)
[bad heading](references/target.md#missing-heading)
"""

    assert _skill_doc_link_errors(skill_root, "SKILL.md", skill_source) == (
        "SKILL.md: link 'references/missing.md' target does not exist: references/missing.md",
        "SKILL.md: link 'references/target.md#missing-heading' heading does not exist: "
        "references/target.md#missing-heading",
    )


def test_skill_link_check_ignores_external_and_example_text(tmp_path: Path) -> None:
    source = """
[external](https://example.com/missing.md#missing)
[email](mailto:docs@example.com)
`[inline example](missing-inline.md)`
```markdown
[fenced example](missing-fenced.md)
```
"""

    assert _skill_doc_link_errors(tmp_path, "SKILL.md", source) == ()


def _run_json(command: list[str], *, cwd: Path | None = None) -> tuple[int, dict[str, object]]:
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    payload = json.loads(result.stdout)
    assert isinstance(payload, dict)
    return result.returncode, cast(dict[str, object], payload)


def test_new_plugin_target_requires_an_absolute_path(tmp_path: Path) -> None:
    returncode, report = _run_json(
        [sys.executable, str(CHECK_TARGET), "relative_plugin"],
        cwd=tmp_path,
    )

    assert returncode == 0
    assert report["ok"] is False
    assert any("absolute path" in str(problem) for problem in cast(list[object], report["problems"]))


def test_environment_report_uses_an_executable_path_in_install_commands() -> None:
    returncode, report = _run_json([sys.executable, str(CHECK_ENV)])

    assert returncode == 0
    installer = cast(dict[str, object], report["runtime_installer"])
    interpreters = cast(list[dict[str, object]], report["python_interpreters"])
    assert any(Path(str(entry["path"])).resolve() == Path(sys.executable).resolve() for entry in interpreters)
    if installer["available"]:
        python = installer["python"]
        online_command = cast(list[object], installer["online_command"])
        assert isinstance(python, str)
        assert online_command[0] == python


def test_skill_copyable_commands_use_the_skill_directory_and_reported_source_field() -> None:
    returncode, report = _run_json([sys.executable, str(CHECK_ENV)])
    assert returncode == 0
    source_field = "recommended_framework_source"
    assert source_field in report

    markdown_paths = (SKILL_ROOT / "SKILL.md", *(SKILL_ROOT / "references").glob("*.md"))
    relative_command_patterns = (
        re.compile(r"(?:^|\s)(?:\$\s*)?python3\s+(?:\./)?scripts/"),
        re.compile(r"\b[Rr]un `scripts/[^`]+\.py`"),
        re.compile(r"`scripts/[^`]+\.py\s+(?:--|<)"),
    )
    violations: list[str] = []
    for path in markdown_paths:
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if any(pattern.search(line) for pattern in relative_command_patterns):
                violations.append(f"{path.relative_to(SKILL_ROOT)}:{line_number}")
    assert not violations, f"copyable commands use relative Skill script paths: {violations}"

    integration = (SKILL_ROOT / "references" / "31-integrate-existing-addon.md").read_text(encoding="utf-8")
    assert "<recommended-framework-directory>" not in integration
    assert f"--source <{source_field}>" in integration


def test_environment_platform_slug_rejects_windows_arm64(monkeypatch: pytest.MonkeyPatch) -> None:
    module = runpy.run_path(str(CHECK_ENV))
    platform_module = cast(ModuleType, module["platform"])
    platform_slug = cast(Callable[[], str | None], module["_platform_slug"])
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(platform_module, "machine", lambda: "ARM64")

    assert platform_slug() is None


def test_environment_platform_slug_accepts_windows_x64(monkeypatch: pytest.MonkeyPatch) -> None:
    module = runpy.run_path(str(CHECK_ENV))
    platform_module = cast(ModuleType, module["platform"])
    platform_slug = cast(Callable[[], str | None], module["_platform_slug"])
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(platform_module, "machine", lambda: "AMD64")

    assert platform_slug() == "windows-x64"


@pytest.mark.parametrize(
    ("system", "version", "supported"),
    (
        ("darwin", "4.5", False),
        ("darwin", "5.0", True),
        ("darwin", "5.1", True),
        ("win32", "4.5", False),
        ("win32", "5.0", True),
        ("win32", "5.1", True),
    ),
)
def test_environment_recommends_only_versions_supported_on_the_current_platform(
    system: str,
    version: str,
    supported: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = runpy.run_path(str(CHECK_ENV))
    scan = cast(Callable[[list[dict[str, object]], list[dict[str, object]]], None], module["_scan_blender"])
    find_apps = cast(Callable[[list[str]], list[dict[str, object]]], module["_find_blender_apps"])
    select = cast(
        Callable[[list[dict[str, object]], list[dict[str, object]]], dict[str, object] | None],
        module["_select_recommended_blender"],
    )
    config_root = tmp_path / "config"
    extensions = config_root / version / "extensions"
    extensions.mkdir(parents=True)
    executable = tmp_path / "blender"
    executable.touch()

    def iterdir(path: Path) -> list[Path]:
        return sorted(config_root.iterdir()) if path == config_root else []

    def probe(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 0, stdout=f"Blender {version}.1\n")

    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setitem(find_apps.__globals__, "_blender_config_root", lambda: config_root)
    monkeypatch.setitem(find_apps.__globals__, "_safe_iterdir", iterdir)
    monkeypatch.setattr(subprocess, "run", probe)

    apps = find_apps([str(executable)])
    installs: list[dict[str, object]] = []
    scan(installs, apps)

    assert len(apps) == len(installs) == 1
    assert apps[0]["supported"] is supported
    assert installs[0]["supported"] is supported
    recommended = select(installs, apps)
    configured = select(installs, [])
    if supported:
        assert recommended is not None and configured is not None
        assert recommended["app_path"] == str(executable)
        assert configured["extensions_dir"] == str(extensions)
        minimum = "5_0"
        assert recommended["selection_reason"] == f"highest_launchable_version_at_or_above_{minimum}"
        assert configured["selection_reason"] == f"highest_configured_version_at_or_above_{minimum}"
    else:
        assert recommended is None and configured is None


def test_environment_scans_portable_extensions_and_recommends_the_actual_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = runpy.run_path(str(CHECK_ENV))
    main = cast(Callable[[list[str]], None], module["main"])
    config_root = tmp_path / "config"
    program_files = tmp_path / "program-files"
    standard = program_files / "Blender Foundation" / "Blender 5.1" / "blender.exe"
    portable = tmp_path / "便携 Blender" / "blender.exe"
    for executable in (standard, portable):
        executable.parent.mkdir(parents=True)
        executable.touch()
    for version in ("5.1", "5.2"):
        (config_root / version / "extensions").mkdir(parents=True)
    extensions = portable.parent / "portable" / "extensions"
    framework = extensions / "user_default" / "sample" / "nexus_web"
    identity = framework / "identity"
    identity.mkdir(parents=True)
    (framework / "__init__.py").touch()
    (framework / "py.typed").touch()
    (identity / "_release_version.py").write_text('WEB_VERSION_TEXT = "0.2.0"\n', encoding="utf-8")
    (identity / "_provider_build.py").write_text(
        'FORMAT_VERSION = 1\nRELEASE_VERSION = "0.2.0"\n'
        'COMPATIBILITY_GENERATION = 15\nCONTENT_SHA256 = "' + "a" * 64 + '"\n',
        encoding="utf-8",
    )

    def probe(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        assert command[1:] == ["--version"]
        version = "5.2.0" if Path(command[0]) == portable else "5.1.2"
        return subprocess.CompletedProcess(command, 0, stdout=f"Blender {version}\n", stderr="")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(cast(ModuleType, module["platform"]), "machine", lambda: "AMD64")
    monkeypatch.setenv("ProgramFiles", str(program_files))
    monkeypatch.delenv("OneDrive", raising=False)
    monkeypatch.setitem(main.__globals__, "_blender_config_root", lambda: config_root)
    monkeypatch.setitem(main.__globals__, "_find_capable_interpreters", list)
    monkeypatch.setitem(main.__globals__, "_check_runtime", lambda: {"status": "ready", "ready": True})
    monkeypatch.setattr(subprocess, "run", probe)

    main([str(CHECK_ENV), "--blender", str(standard), "--blender", str(portable), "--blender", str(portable)])

    report = json.loads(capsys.readouterr().out)
    assert report["summary"] == "ready"
    assert report["recommended_framework_source"] == str(framework)
    assert report["framework_copies"][0]["kind"] == "extension"
    assert len(report["blender_apps"]) == 2
    installs = report["blender"]["installs"]
    assert len(installs) == 3
    assert len({entry["extensions_dir"] for entry in installs}) == 3
    assert [entry["extensions_dir"] for entry in installs if entry["recommended"]] == [str(extensions)]
    assert report["blender"]["recommended"]["extensions_dir"] == str(extensions)
    assert report["blender"]["recommended"]["app_path"] == str(portable)


def test_environment_report_disables_runtime_install_on_windows_arm64(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = runpy.run_path(str(CHECK_ENV))
    platform_module = cast(ModuleType, module["platform"])
    main = cast(Callable[[list[str]], None], module["main"])
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(platform_module, "machine", lambda: "ARM64")

    main([str(CHECK_ENV)])

    report = json.loads(capsys.readouterr().out)
    installer = cast(dict[str, object], report["runtime_installer"])
    assert installer["available"] is False
    assert installer["unavailable_reason"] == "unsupported_platform"


def test_environment_does_not_recommend_an_unversioned_framework() -> None:
    module = runpy.run_path(str(CHECK_ENV))
    select = cast(Callable[[list[dict[str, object]]], int | None], module["_select_recommended_framework_index"])
    copies: list[dict[str, object]] = [
        {
            "version": None,
            "is_repo_checkout": False,
            "via_symlink": False,
        }
    ]

    assert select(copies) is None


def test_environment_ranks_declared_generation_and_never_recommends_a_conflict() -> None:
    module = runpy.run_path(str(CHECK_ENV))
    select = cast(Callable[[list[dict[str, object]]], int | None], module["_select_recommended_framework_index"])

    def entry(generation: int, fingerprint: str) -> dict[str, object]:
        return {
            "version": (0, 1, 1),
            "is_repo_checkout": generation == 3,
            "via_symlink": False,
            "build_identity": {
                "status": "declared",
                "generation": generation,
                "format": 1,
                "content_sha256": fingerprint,
            },
        }

    copies = [entry(3, "a" * 64), entry(4, "b" * 64)]
    assert select(copies) == 1
    copies.append(entry(4, "c" * 64))
    assert select(copies) is None
    copies[-1]["build_identity"] = {"status": "invalid", "generation": None}
    assert select(copies) is None


def test_environment_reads_identity_without_executing_it(tmp_path: Path) -> None:
    module = runpy.run_path(str(CHECK_ENV))
    read = cast(Callable[[Path, tuple[int, int, int]], dict[str, object]], module["_read_build_declaration"])
    directory = tmp_path / "identity"
    directory.mkdir()
    (directory / "_provider_build.py").write_text("raise AssertionError('must not execute')\n")
    assert read(tmp_path, (0, 1, 1))["status"] == "invalid"


@pytest.mark.parametrize(
    "declaration", ["_PROVIDER_PRIORITY = 0", "_COMPATIBILITY_GENERATION = 1", "_COMPATIBILITY_GENERATION: int = 2"]
)
def test_confirmed_legacy_copy_does_not_block_new_source_recommendation(tmp_path: Path, declaration: str) -> None:
    module = runpy.run_path(str(CHECK_ENV))
    read = cast(Callable[[Path, tuple[int, int, int]], dict[str, object]], module["_read_build_declaration"])
    select = cast(Callable[[list[dict[str, object]]], int | None], module["_select_recommended_framework_index"])
    directory = tmp_path / "provider"
    directory.mkdir()
    (directory / "registry.py").write_text(declaration + "\nraise AssertionError('must not execute')\n")
    legacy = read(tmp_path, (0, 1, 1))
    assert legacy["status"] == "legacy_unproven"
    assert legacy["generation"] in {0, 1, 2}
    assert legacy["content_verified"] is False
    copies: list[dict[str, object]] = [
        {"version": (0, 1, 1), "is_repo_checkout": True, "via_symlink": False, "build_identity": legacy},
        {
            "version": (0, 1, 1),
            "is_repo_checkout": False,
            "via_symlink": False,
            "build_identity": {
                "status": "declared",
                "generation": 3,
                "format": 1,
                "content_sha256": "a" * 64,
            },
        },
    ]
    assert select(copies) == 1
    assert select(list(reversed(copies))) == 0
    assert select(copies[:1]) is None


@pytest.mark.parametrize(
    "declaration",
    [
        "",
        "_COMPATIBILITY_GENERATION = True",
        "_COMPATIBILITY_GENERATION = 3",
        "_COMPATIBILITY_GENERATION = 1\n_COMPATIBILITY_GENERATION = 2",
        "_COMPATIBILITY_GENERATION = unknown",
        "_PROVIDER_PRIORITY = 0\n_COMPATIBILITY_GENERATION = 2",
    ],
)
def test_unknown_legacy_number_still_blocks_recommendation(tmp_path: Path, declaration: str) -> None:
    module = runpy.run_path(str(CHECK_ENV))
    read = cast(Callable[[Path, tuple[int, int, int]], dict[str, object]], module["_read_build_declaration"])
    select = cast(Callable[[list[dict[str, object]]], int | None], module["_select_recommended_framework_index"])
    directory = tmp_path / "provider"
    directory.mkdir()
    (directory / "registry.py").write_text(declaration + "\n")
    legacy = read(tmp_path, (0, 1, 1))
    assert legacy["generation"] is None
    assert (
        select(
            [
                {"version": (0, 1, 1), "build_identity": legacy},
                {
                    "version": (0, 1, 1),
                    "build_identity": {
                        "status": "declared",
                        "generation": 3,
                        "format": 1,
                        "content_sha256": "a" * 64,
                    },
                },
            ]
        )
        is None
    )


def test_future_release_cannot_claim_legacy_number(tmp_path: Path) -> None:
    module = runpy.run_path(str(CHECK_ENV))
    read = cast(Callable[[Path, tuple[int, int, int]], dict[str, object]], module["_read_build_declaration"])
    directory = tmp_path / "provider"
    directory.mkdir()
    (directory / "registry.py").write_text("_COMPATIBILITY_GENERATION = 2\n")
    assert read(tmp_path, (9, 0, 0))["generation"] is None
