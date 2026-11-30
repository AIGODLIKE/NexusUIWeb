from __future__ import annotations

from nexus_web.native.render_policy import (
    _render_policy_snapshot_is_cacheable,
    resolve_render_policy_snapshot,
)


def test_pre_blender5_macos_metal_uses_straight_alpha_mask_clip() -> None:
    policy = resolve_render_policy_snapshot(
        platform="Darwin",
        backend_type="metal",
        blender_version=(4, 5, 0),
    )

    assert policy.pre_blender5_metal_backend is True
    assert policy.alpha_mode == "straight"
    assert policy.blend_mode == "ALPHA"
    assert policy.sdf_fragment_variant == "mask_clip"
    assert policy.avoid_fragment_discard is True
    # platform/backend are normalized regardless of the branch taken.
    assert policy.platform == "darwin"
    assert policy.backend_type == "METAL"


def test_blender5_metal_and_non_metal_backends_use_premultiplied() -> None:
    blender5_metal = resolve_render_policy_snapshot(platform="darwin", backend_type="metal", blender_version=(5, 1, 0))
    linux_opengl = resolve_render_policy_snapshot(platform="linux", backend_type="opengl", blender_version=(4, 5, 0))

    for policy in (blender5_metal, linux_opengl):
        assert policy.pre_blender5_metal_backend is False
        assert policy.alpha_mode == "premultiplied"
        assert policy.blend_mode == "ALPHA_PREMULT"
        assert policy.sdf_fragment_variant == "default"
        assert policy.avoid_fragment_discard is False


def test_snapshot_cacheability_requires_a_known_backend_and_metal_version() -> None:
    no_backend = resolve_render_policy_snapshot(platform="darwin", backend_type=None, blender_version=(5, 1, 0))
    metal_without_version = resolve_render_policy_snapshot(
        platform="darwin", backend_type="metal", blender_version=None
    )
    stable_backend = resolve_render_policy_snapshot(platform="linux", backend_type="opengl", blender_version=None)

    assert _render_policy_snapshot_is_cacheable(no_backend) is False
    assert _render_policy_snapshot_is_cacheable(metal_without_version) is False
    assert _render_policy_snapshot_is_cacheable(stable_backend) is True
