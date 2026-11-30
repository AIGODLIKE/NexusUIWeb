from __future__ import annotations

from qa.tests.contracts.skill_template_manifest import expected_build_section, template_build_section


def test_skill_template_manifest_framework_paths_in_sync() -> None:
    assert template_build_section() == expected_build_section(), (
        "模板清单的框架路径段与框架 manifest 漂移；"
        "运行 .venv/bin/python3 qa/tests/contracts/skill_template_manifest.py 重新生成"
    )
