from __future__ import annotations

from qa.tests.contracts.skill_freshness import (
    _TARGETS,
    SKILL_REFERENCES,
    _source_hash,
    generated_block,
    generated_block_from_reference,
    stamped_hash,
)


def test_skill_quick_references_match_generated_sources() -> None:
    for filename, kind in _TARGETS.items():
        path = SKILL_REFERENCES / filename
        assert path.is_file(), f"missing skill reference: {filename}"
        stamped = stamped_hash(path)
        assert stamped is not None, (
            f"{filename} 缺少来源哈希戳；运行 .venv/bin/python3 qa/tests/contracts/skill_freshness.py 刷新"
        )
        expected = _source_hash(kind)
        assert stamped == expected, (
            f"{filename} 的来源（{kind}）已变化但速查未重生成；"
            "先按 AGENTS.md「Skill 同步」运行 qa/tests/contracts/skill_freshness.py 重生成"
        )
        actual_block = generated_block_from_reference(path)
        assert actual_block is not None, (
            f"{filename} 缺少自动生成区；运行 .venv/bin/python3 qa/tests/contracts/skill_freshness.py 重生成"
        )
        assert actual_block == generated_block(kind), (
            f"{filename} 的自动生成区与 {kind} 不一致；"
            "运行 .venv/bin/python3 qa/tests/contracts/skill_freshness.py 重生成"
        )
