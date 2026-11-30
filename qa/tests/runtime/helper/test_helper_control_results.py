from __future__ import annotations

from nexus_web.cef.commands import HelperCommandWriteResult
from nexus_web.cef.protocol import HelperControlCommandKind
from nexus_web.runtime.helper.control_results import helper_control_write_failed_result


def test_helper_control_write_failed_result_preserves_command_context() -> None:
    write = HelperCommandWriteResult(ok=False, message="write exploded", failure_code="format_failed")

    result = helper_control_write_failed_result(
        write,
        sequence=42,
        kind=HelperControlCommandKind.SURFACE_GEOMETRY,
        target="surface.main",
    )

    assert not result.ok
    assert result.message == "write exploded"
    assert result.sequence == 42
    assert result.kind == HelperControlCommandKind.SURFACE_GEOMETRY
    assert result.target == "surface.main"
    assert result.failure_code == "format_failed"


def test_helper_control_write_failed_result_defaults_write_failed_code() -> None:
    write = HelperCommandWriteResult(ok=False, message="write exploded")

    result = helper_control_write_failed_result(
        write,
        sequence=7,
        kind=HelperControlCommandKind.POINTER_MOVE,
        target="surface.input",
    )

    assert result.failure_code == "write_failed"
