from __future__ import annotations

from nexus_web.host.window.layer_coordination import (
    CORE_LAYER,
    CORE_REASSERT_KEY,
    VIEWPORT_LAYER_TOP_KEY,
    WEB_LAYER,
    WEB_REASSERT_KEY,
    ensure_web_layer_on_top,
    publish_web_layer_capability,
    restore_declared_layer_after_web_registration,
    unpublish_web_layer_capability,
    web_layer_ordering_dirty,
)
from nexus_web.sharing.cross_host import get_cross_host_value, set_cross_host_value


class _FakeLayerCoordination:
    def __init__(self, *, previous: str | None) -> None:
        self.top = previous
        self.writes: list[str] = []
        self.raised = 0
        self.fronted = 0

    def read_top(self) -> str | None:
        return self.top

    def write_top(self, value: str) -> None:
        self.writes.append(value)
        self.top = value

    def raise_draw(self) -> bool:
        self.raised += 1
        return True

    def bring_operator_to_front(self) -> bool:
        self.fronted += 1
        return True


def test_ensure_web_layer_on_top_is_noop_when_web_already_on_top() -> None:
    fake = _FakeLayerCoordination(previous=WEB_LAYER)

    result = ensure_web_layer_on_top(
        read_top=fake.read_top,
        write_top=fake.write_top,
        reassert=lambda: fake.raise_draw() and fake.bring_operator_to_front(),
        publish=lambda: None,
    )

    assert result.already_on_top is True
    assert fake.writes == []
    assert fake.raised == 0
    assert fake.fronted == 0


def test_ensure_web_layer_on_top_claims_marker_without_raising_when_absent() -> None:
    fake = _FakeLayerCoordination(previous=None)

    result = ensure_web_layer_on_top(
        read_top=fake.read_top,
        write_top=fake.write_top,
        reassert=lambda: fake.raise_draw() and fake.bring_operator_to_front(),
        publish=lambda: None,
    )

    assert result.previous is None
    assert result.raised_draw is False
    assert result.fronted_operators is False
    assert fake.writes == [WEB_LAYER]
    assert fake.raised == 0
    assert fake.fronted == 0


def test_ensure_web_layer_on_top_raises_when_taking_over_from_core() -> None:
    fake = _FakeLayerCoordination(previous=CORE_LAYER)

    result = ensure_web_layer_on_top(
        read_top=fake.read_top,
        write_top=fake.write_top,
        reassert=lambda: fake.raise_draw() and fake.bring_operator_to_front(),
        publish=lambda: None,
    )

    assert result.previous == CORE_LAYER
    assert result.raised_draw is True
    assert result.fronted_operators is True
    assert fake.writes == [WEB_LAYER]
    assert fake.raised == 1
    assert fake.fronted == 1


def test_ensure_web_layer_on_top_does_not_commit_failed_takeover_and_rolls_back_peer() -> None:
    fake = _FakeLayerCoordination(previous=CORE_LAYER)
    rolled_back: list[bool] = []

    def reassert_peer() -> bool:
        rolled_back.append(True)
        return True

    result = ensure_web_layer_on_top(
        read_top=fake.read_top,
        write_top=fake.write_top,
        reassert=lambda: False,
        read_peer=lambda: reassert_peer,
        publish=lambda: None,
    )

    assert result.success is False
    assert result.rolled_back_peer is True
    assert fake.top == CORE_LAYER
    assert fake.writes == []
    assert rolled_back == [True]


def test_failed_web_activation_does_not_promote_undeclared_peer() -> None:
    fake = _FakeLayerCoordination(previous=None)
    peer_calls: list[bool] = []

    def reassert_peer() -> bool:
        peer_calls.append(True)
        return True

    result = ensure_web_layer_on_top(
        read_top=fake.read_top,
        write_top=fake.write_top,
        reassert=lambda: False,
        read_peer=lambda: reassert_peer,
        publish=lambda: None,
    )

    assert result.success is False
    assert result.rolled_back_peer is False
    assert fake.top is None
    assert fake.writes == []
    assert peer_calls == []


def test_failed_dirty_web_reassert_does_not_promote_core() -> None:
    assert (
        restore_declared_layer_after_web_registration(
            read_top=lambda: CORE_LAYER,
            read_peer=lambda: None,
            publish=lambda: None,
        )
        is False
    )
    fake = _FakeLayerCoordination(previous=WEB_LAYER)
    peer_calls: list[bool] = []

    def reassert_peer() -> bool:
        peer_calls.append(True)
        return True

    result = ensure_web_layer_on_top(
        read_top=fake.read_top,
        write_top=fake.write_top,
        reassert=lambda: False,
        read_peer=lambda: reassert_peer,
        publish=lambda: None,
    )

    assert result.success is False
    assert result.rolled_back_peer is False
    assert fake.top == WEB_LAYER
    assert peer_calls == []


def test_ensure_web_layer_on_top_reasserts_when_marker_missing_but_peer_exists() -> None:
    fake = _FakeLayerCoordination(previous=None)

    result = ensure_web_layer_on_top(
        read_top=fake.read_top,
        write_top=fake.write_top,
        reassert=lambda: fake.raise_draw() and fake.bring_operator_to_front(),
        read_peer=lambda: lambda: True,
        publish=lambda: None,
    )

    assert result.success is True
    assert fake.writes == [WEB_LAYER]
    assert fake.raised == 1
    assert fake.fronted == 1


def test_web_capability_unpublish_is_owner_safe() -> None:
    replacement = {"owner_token": object(), "callback": lambda: True}
    publish_web_layer_capability()
    set_cross_host_value(WEB_REASSERT_KEY, replacement)

    unpublish_web_layer_capability()

    assert get_cross_host_value(WEB_REASSERT_KEY) is replacement
    set_cross_host_value(WEB_REASSERT_KEY, None)


def test_web_registration_restores_declared_core_without_changing_marker() -> None:
    restored: list[bool] = []

    def reassert_core() -> bool:
        restored.append(True)
        return True

    set_cross_host_value(VIEWPORT_LAYER_TOP_KEY, CORE_LAYER)
    set_cross_host_value(
        CORE_REASSERT_KEY,
        {"owner_token": object(), "callback": reassert_core},
    )
    try:
        assert restore_declared_layer_after_web_registration() is True
        assert restored == [True]
        assert get_cross_host_value(VIEWPORT_LAYER_TOP_KEY) == CORE_LAYER
    finally:
        set_cross_host_value(VIEWPORT_LAYER_TOP_KEY, None)
        set_cross_host_value(CORE_REASSERT_KEY, None)


def test_failed_web_registration_restore_keeps_marker_and_dirty_state() -> None:
    set_cross_host_value(VIEWPORT_LAYER_TOP_KEY, CORE_LAYER)
    set_cross_host_value(CORE_REASSERT_KEY, None)
    try:
        assert restore_declared_layer_after_web_registration() is False
        assert get_cross_host_value(VIEWPORT_LAYER_TOP_KEY) == CORE_LAYER
        assert web_layer_ordering_dirty() is True
    finally:
        set_cross_host_value(VIEWPORT_LAYER_TOP_KEY, None)


def test_cross_host_value_round_trips_through_shared_store() -> None:
    key = "nexus_viewport_cohost.test_round_trip"

    try:
        set_cross_host_value(key, WEB_LAYER)
        assert get_cross_host_value(key) == WEB_LAYER

        set_cross_host_value(key, CORE_LAYER)
        assert get_cross_host_value(key) == CORE_LAYER
    finally:
        # The slot is process-global; clear residue (None reads back as absent).
        set_cross_host_value(key, None)


def test_ensure_web_layer_on_top_default_wiring_writes_marker() -> None:
    # Exercise the real default read/write/raise/front wiring (no injected
    # fakes). Without a Blender backend the raise/front steps no-op safely;
    # this pins the default accessors end-to-end through the shared store.
    set_cross_host_value(VIEWPORT_LAYER_TOP_KEY, CORE_LAYER)

    try:
        result = ensure_web_layer_on_top()

        assert result.previous == CORE_LAYER
        assert get_cross_host_value(VIEWPORT_LAYER_TOP_KEY) == WEB_LAYER
        # Without a Blender backend the raise/front steps no-op safely; pin that
        # the docstring's "no-op safely" claim is actually true rather than only
        # asserted by the fake-injected handover test above.
        assert result.success is True
        assert result.raised_draw is True
        assert result.fronted_operators is True
    finally:
        # Reset the shared neutral marker so test order can never leak "web" into
        # a later test that relies on the absent/alone default.
        set_cross_host_value(VIEWPORT_LAYER_TOP_KEY, None)
