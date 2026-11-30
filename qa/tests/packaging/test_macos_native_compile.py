from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from nexus_web.build_scripts.macos import build_frame_broker, build_native, verify_native_compile


def test_macos_native_compile_steps_write_to_cache_and_do_not_install(tmp_path: Path) -> None:
    cache_root = tmp_path / "native_compile" / "macos"
    cef_root = tmp_path / "cef"

    bridge_step, broker_step, helper_step = verify_native_compile._compile_steps(
        selected_bridge=True,
        selected_helper=True,
        cache_root=cache_root,
        cef_root=cef_root,
        config="Debug",
    )

    assert bridge_step.name == "macos-native-bridge"
    assert bridge_step.expected_outputs == (cache_root / "bridge" / "libnexus_web_bridge_macos_arm64.dylib",)
    assert "--output" in bridge_step.command
    assert str(bridge_step.expected_outputs[0]) in bridge_step.command
    assert "--run" in bridge_step.command

    assert broker_step.name == "macos-frame-broker"
    assert broker_step.expected_outputs == (cache_root / "broker" / "NexusWebUIFrameBroker",)
    assert "--output" in broker_step.command
    assert str(broker_step.expected_outputs[0]) in broker_step.command
    assert "--run" in broker_step.command

    assert helper_step.name == "macos-cef-helper"
    assert helper_step.expected_outputs == (cache_root / "helper" / "build" / "Debug" / "NexusWebUIRuntime.app",)
    assert "--build-dir" in helper_step.command
    assert str(cache_root / "helper" / "build") in helper_step.command
    assert "--compile-only" in helper_step.command
    assert "--no-install" not in helper_step.command


def test_macos_frame_broker_builder_default_output_stays_in_compile_cache() -> None:
    assert build_frame_broker._default_output() == (
        verify_native_compile._DEFAULT_CACHE_ROOT / "broker" / "NexusWebUIFrameBroker"
    )


def test_macos_frame_broker_builder_compiles_authorization_source() -> None:
    command = build_frame_broker._build_command(Path("/tmp/NexusWebUIFrameBroker"))

    assert str(build_frame_broker._SOURCE) in command
    assert str(build_frame_broker._AUTHORIZATION_SOURCE) in command
    assert "nexus_web_frame_broker_authorization.mm" in str(build_frame_broker._AUTHORIZATION_SOURCE)


@pytest.mark.parametrize("build_command", (build_native._build_command, build_frame_broker._build_command))
def test_macos_direct_native_builders_remap_local_source_paths(
    build_command: Callable[[Path], tuple[str, ...]],
) -> None:
    command = build_command(Path("/tmp/nexus-output"))

    for flag in ("ffile-prefix-map", "fdebug-prefix-map", "fmacro-prefix-map"):
        assert f"-{flag}={build_frame_broker._WEB_ROOT.parent}=nexus-ui-web" in command


def test_macos_native_compile_cache_root_must_stay_under_default_cache(tmp_path: Path) -> None:
    assert verify_native_compile._validate_cache_root(verify_native_compile._DEFAULT_CACHE_ROOT) == 0
    assert verify_native_compile._validate_cache_root(verify_native_compile._DEFAULT_CACHE_ROOT / "nested") == 0

    assert verify_native_compile._validate_cache_root(tmp_path / "outside-cache") == 2


def test_macos_native_compile_clean_rejects_outside_default_cache(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Cache root must stay under"):
        verify_native_compile._clean_cache_root(tmp_path / "outside-cache")


@pytest.mark.parametrize(
    "bridge, expected", [(True, ["macos-native-bridge"]), (False, ["macos-frame-broker", "macos-cef-helper"])]
)
def test_target_selection_keeps_broker_with_runtime(tmp_path: Path, bridge: bool, expected: list[str]) -> None:
    steps = verify_native_compile._compile_steps(
        selected_bridge=bridge, selected_helper=not bridge, cache_root=tmp_path, cef_root=tmp_path, config="Release"
    )
    assert [step.name for step in steps] == expected
