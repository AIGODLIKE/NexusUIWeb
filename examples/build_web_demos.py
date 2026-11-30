# SPDX-FileCopyrightText: 2026 ACGGIT
# SPDX-License-Identifier: Apache-2.0

"""Build Web demos without installing dependencies inside ``examples``."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import cast

_EXAMPLES_ROOT = Path(__file__).resolve().parent
_REPO_ROOT = _EXAMPLES_ROOT.parent
_DEMOS_ROOT = _EXAMPLES_ROOT / "demos"
_MAX_CLEAN_SIZE_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class _BuildSpec:
    name: str
    npm_script: str
    sdk_outputs: tuple[str, ...]
    selected_outputs: tuple[str, ...] = ()

    @property
    def replaces_web_tree(self) -> bool:
        return not self.selected_outputs


@dataclass(frozen=True, slots=True)
class _OutputDiff:
    added: tuple[Path, ...] = ()
    missing: tuple[Path, ...] = ()
    changed: tuple[Path, ...] = ()

    @property
    def is_clean(self) -> bool:
        return not (self.added or self.missing or self.changed)


_BUILD_SPECS = {
    "infinite_canvas": _BuildSpec(
        name="infinite_canvas",
        npm_script="build",
        sdk_outputs=(
            "vendor/nexus-file-input-takeover.js",
            "vendor/nexus-download-takeover.js",
        ),
    ),
    "nexus_agent": _BuildSpec(
        name="nexus_agent",
        npm_script="build",
        sdk_outputs=(),
        selected_outputs=("assets/app.js", "assets/app.css"),
    ),
    "node_studio": _BuildSpec(
        name="node_studio",
        npm_script="build",
        sdk_outputs=(),
        selected_outputs=("assets/node-studio.js", "assets/node-studio.css"),
    ),
    "texture_studio": _BuildSpec(
        name="texture_studio",
        npm_script="build:texture-studio",
        sdk_outputs=("vendor/nexus-resource-kit.js",),
        selected_outputs=("js/renderer3d.bundle.js",),
    ),
}


def _stage_demo(stage_repo: Path, spec: _BuildSpec) -> tuple[Path, Path]:
    source_demo = _DEMOS_ROOT / spec.name
    staged_demo = stage_repo / "examples" / "demos" / spec.name
    staged_tools = staged_demo / "tools"
    shutil.copytree(
        source_demo / "tools",
        staged_tools,
        ignore=shutil.ignore_patterns(
            "node_modules",
            ".venv",
            ".cache",
            "__pycache__",
            "*.egg-info",
            "*.pyc",
            "*.log",
            ".DS_Store",
        ),
    )
    shutil.copytree(source_demo / "web", staged_demo / "web")

    staged_sdk = stage_repo / "nexus_web" / "websdk"
    staged_sdk.mkdir(parents=True, exist_ok=True)
    for relative_text in spec.sdk_outputs:
        filename = Path(relative_text).name
        shutil.copy2(_REPO_ROOT / "nexus_web" / "websdk" / filename, staged_sdk / filename)
    return staged_tools, staged_demo / "web"


def _build_staged_demo(npm: str, staged_tools: Path, spec: _BuildSpec) -> None:
    subprocess.run(
        [npm, "ci", "--no-audit", "--no-fund"],
        cwd=staged_tools,
        check=True,
    )
    subprocess.run(
        [npm, "run", spec.npm_script],
        cwd=staged_tools,
        check=True,
    )


def _sync_whole_web_tree(staged_web: Path, target_web: Path) -> None:
    staged_files = {path.relative_to(staged_web) for path in staged_web.rglob("*") if path.is_file()}
    target_files = {path.relative_to(target_web) for path in target_web.rglob("*") if path.is_file()}

    for relative in sorted(staged_files):
        destination = target_web / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(staged_web / relative, destination)

    for relative in sorted(target_files - staged_files, reverse=True):
        (target_web / relative).unlink()

    directories = sorted(
        (path for path in target_web.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    )
    for directory in directories:
        if not any(directory.iterdir()):
            directory.rmdir()


def _sync_selected_outputs(staged_web: Path, target_web: Path, outputs: tuple[str, ...]) -> None:
    for relative_text in outputs:
        relative = Path(relative_text)
        source = staged_web / relative
        if not source.is_file():
            raise RuntimeError(f"构建结果缺失：{source}")
        destination = target_web / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def _sync_outputs(staged_web: Path, spec: _BuildSpec) -> None:
    target_web = _DEMOS_ROOT / spec.name / "web"
    if spec.replaces_web_tree:
        _sync_whole_web_tree(staged_web, target_web)
        return
    _sync_selected_outputs(staged_web, target_web, (*spec.selected_outputs, *spec.sdk_outputs))


def _compare_whole_web_tree(staged_web: Path, target_web: Path) -> _OutputDiff:
    staged_files = {path.relative_to(staged_web) for path in staged_web.rglob("*") if path.is_file()}
    target_files = {path.relative_to(target_web) for path in target_web.rglob("*") if path.is_file()}
    shared_files = staged_files & target_files
    return _OutputDiff(
        added=tuple(sorted(staged_files - target_files)),
        missing=tuple(sorted(target_files - staged_files)),
        changed=tuple(
            relative
            for relative in sorted(shared_files)
            if (staged_web / relative).read_bytes() != (target_web / relative).read_bytes()
        ),
    )


def _compare_selected_outputs(
    staged_web: Path,
    target_web: Path,
    outputs: tuple[str, ...],
) -> _OutputDiff:
    added: list[Path] = []
    changed: list[Path] = []
    for relative_text in outputs:
        relative = Path(relative_text)
        source = staged_web / relative
        if not source.is_file():
            raise RuntimeError(f"构建结果缺失：{source}")
        destination = target_web / relative
        if not destination.is_file():
            added.append(relative)
        elif source.read_bytes() != destination.read_bytes():
            changed.append(relative)
    return _OutputDiff(added=tuple(added), changed=tuple(changed))


def _compare_outputs(staged_web: Path, spec: _BuildSpec) -> _OutputDiff:
    target_web = _DEMOS_ROOT / spec.name / "web"
    if spec.replaces_web_tree:
        return _compare_whole_web_tree(staged_web, target_web)
    return _compare_selected_outputs(
        staged_web,
        target_web,
        (*spec.selected_outputs, *spec.sdk_outputs),
    )


def _report_output_diffs(staged_outputs: list[tuple[Path, _BuildSpec]]) -> int:
    differences = [
        (spec, diff) for staged_web, spec in staged_outputs if not (diff := _compare_outputs(staged_web, spec)).is_clean
    ]
    if not differences:
        return 0

    print("Demo 生成物与当前构建结果不一致：", file=sys.stderr)
    labels = (
        ("仓库缺少", "added"),
        ("仓库多余", "missing"),
        ("内容变化", "changed"),
    )
    for spec, diff in differences:
        print(f"- {spec.name}", file=sys.stderr)
        for label, field_name in labels:
            for relative in getattr(diff, field_name):
                target = Path("examples") / "demos" / spec.name / "web" / relative
                print(f"  - {label}：{target}", file=sys.stderr)
    return 1


def _check_sdk_copies() -> int:
    stale_by_demo: dict[str, list[Path]] = {}
    for spec in _BUILD_SPECS.values():
        for relative_text in spec.sdk_outputs:
            relative = Path(relative_text)
            filename = relative.name
            source = _REPO_ROOT / "nexus_web" / "websdk" / filename
            destination = _DEMOS_ROOT / spec.name / "web" / relative
            if not destination.is_file() or destination.read_text(encoding="utf-8") != source.read_text(
                encoding="utf-8"
            ):
                stale_by_demo.setdefault(spec.name, []).append(destination)

    if not stale_by_demo:
        print("官方示例的页面工具副本已与正式工具同步。")
        return 0

    print("官方示例的页面工具副本已过期：", file=sys.stderr)
    for demo_name, paths in stale_by_demo.items():
        for path in paths:
            print(f"- {path.relative_to(_REPO_ROOT)}", file=sys.stderr)
        print(
            f"  请运行：python examples/build_web_demos.py {demo_name}",
            file=sys.stderr,
        )
    return 1


def _blocking_examples_artifacts() -> tuple[Path, ...]:
    forbidden_directory_names = {"node_modules", ".venv", ".cache"}
    forbidden_file_names = {"agent.local.json", "bridge.local.json"}
    matches: list[Path] = []
    for path in _EXAMPLES_ROOT.rglob("*"):
        if path.is_dir() and (path.name in forbidden_directory_names or path.name.endswith(".egg-info")):
            matches.append(path)
        elif path.is_file() and (path.name in forbidden_file_names or path.suffix == ".log"):
            matches.append(path)
    return tuple(sorted(matches))


def _runtime_cache_artifacts() -> tuple[Path, ...]:
    return tuple(
        sorted(
            path
            for path in _EXAMPLES_ROOT.rglob("*")
            if (path.is_dir() and path.name == "__pycache__") or (path.is_file() and path.name == ".DS_Store")
        )
    )


def _examples_size_bytes() -> int:
    return sum(path.stat().st_size for path in _EXAMPLES_ROOT.rglob("*") if path.is_file())


def _audit_clean_examples() -> None:
    forbidden = _blocking_examples_artifacts()
    if forbidden:
        rendered = "\n".join(f"- {path.relative_to(_REPO_ROOT)}" for path in forbidden)
        raise RuntimeError(f"examples 中仍有本地生成物：\n{rendered}")
    runtime_caches = _runtime_cache_artifacts()
    if runtime_caches:
        print(f"提示：发现 {len(runtime_caches)} 个 Blender/Python 运行缓存；它们不属于源码，但不影响构建。")
    size_bytes = _examples_size_bytes()
    size_mib = size_bytes / (1024 * 1024)
    print(f"examples 当前大小：{size_mib:.1f} MiB")
    if size_bytes > _MAX_CLEAN_SIZE_BYTES:
        print("警告：examples 已超过约 10 MiB 的干净目录目标。")


def _selected_specs(names: list[str]) -> tuple[_BuildSpec, ...]:
    selected_names = tuple(_BUILD_SPECS) if not names or names == ["all"] else tuple(names)
    return tuple(_BUILD_SPECS[name] for name in dict.fromkeys(selected_names))


def main() -> int:
    parser = argparse.ArgumentParser(description="在系统临时目录构建 examples Web Demo。")
    demo_choices = ("all", *_BUILD_SPECS)
    parser.add_argument(
        "demos",
        nargs="*",
        metavar="{" + ",".join(demo_choices) + "}",
        help="不填写或填写 all 时构建全部 Demo。",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="在系统临时目录重新构建并只读核对生成物，不写回 examples。",
    )
    mode.add_argument(
        "--check-sdk-copies",
        action="store_true",
        help="只检查官方示例中的页面工具副本是否与正式工具同步。",
    )
    args = parser.parse_args()
    demos = cast(list[str], args.demos)
    invalid_demo = next((demo for demo in demos if demo not in demo_choices), None)
    if invalid_demo is not None:
        parser.error(f"未知 Demo：{invalid_demo}")
    if "all" in demos and len(demos) > 1:
        parser.error("all 不能和单个 Demo 名称同时使用。")
    if args.check_sdk_copies:
        if demos:
            parser.error("--check-sdk-copies 不能和 Demo 名称同时使用。")
        return _check_sdk_copies()
    npm = shutil.which("npm")
    if npm is None:
        parser.error("找不到 npm，无法构建 Web Demo。")

    specs = _selected_specs(demos)
    staged_outputs: list[tuple[Path, _BuildSpec]] = []
    check_result: int | None = None
    with tempfile.TemporaryDirectory(prefix="nexus_examples_web_build_") as temp_dir:
        stage_repo = Path(temp_dir) / "repo"
        for spec in specs:
            print(f"开始构建：{spec.name}")
            staged_tools, staged_web = _stage_demo(stage_repo, spec)
            _build_staged_demo(npm, staged_tools, spec)
            staged_outputs.append((staged_web, spec))
        if args.check:
            check_result = _report_output_diffs(staged_outputs)
        else:
            for staged_web, spec in staged_outputs:
                _sync_outputs(staged_web, spec)

    if check_result is not None:
        if check_result == 0:
            print("Demo 生成物核对通过；仓库文件未修改，临时依赖已清理。")
        return check_result

    _audit_clean_examples()
    if _check_sdk_copies() != 0:
        return 1
    print("Demo 构建完成；临时依赖已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
