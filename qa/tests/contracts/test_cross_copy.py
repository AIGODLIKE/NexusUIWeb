from __future__ import annotations

from nexus_web.identity.cross_copy import class_shapes_match, is_cross_copy_instance


def _class_named(name: str, module: str) -> type[object]:
    cls = type(name, (), {})
    cls.__module__ = module
    return cls


def test_same_class_object_matches() -> None:
    cls = _class_named("Widget", "nexus_web.foo")

    assert class_shapes_match(cls, cls) is True


def test_reimported_copy_matches_on_canonical_module_suffix() -> None:
    canonical = _class_named("Widget", "nexus_web.foo.bar")
    reimported = _class_named("Widget", "addons.user.nexus_web.foo.bar")

    assert class_shapes_match(reimported, canonical) is True


def test_name_mismatch_does_not_match() -> None:
    left = _class_named("Widget", "nexus_web.foo")
    right = _class_named("Gadget", "nexus_web.foo")

    assert class_shapes_match(left, right) is False


def test_different_canonical_suffix_does_not_match() -> None:
    left = _class_named("Widget", "nexus_web.foo")
    right = _class_named("Widget", "nexus_web.bar")

    assert class_shapes_match(left, right) is False


def test_is_cross_copy_instance_matches_via_reimported_base_in_mro() -> None:
    canonical = _class_named("Mixin", "nexus_web.foo")
    reimported_base = _class_named("Mixin", "addons.user.nexus_web.foo")
    concrete = type("Concrete", (reimported_base,), {})

    assert is_cross_copy_instance(concrete(), canonical) is True
    assert is_cross_copy_instance(object(), canonical) is False
