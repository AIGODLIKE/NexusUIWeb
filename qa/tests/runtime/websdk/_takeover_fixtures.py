"""Shared Node-script assembly for page takeover behavior tests."""

from __future__ import annotations

import json
import textwrap

__all__ = ["_node_takeover_script"]


def _node_takeover_script(*, takeover_source: str, behavior_tests: str) -> str:
    header = textwrap.dedent(
        f"""
        const assert = require('assert');
        const takeoverSource = {json.dumps(takeover_source)};
        """
    )
    return header + behavior_tests
