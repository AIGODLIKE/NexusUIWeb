from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from nexus_web import web
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.interaction import (
    WebDragRegionMode,
    WebHitTestMode,
)
from nexus_web.contracts.source import WebLocalApp
from nexus_web.contracts.window import (
    WebViewportSize,
    WebWindowPlacement,
    WebWindowRect,
    WebWindowSize,
    WebWindowSpec,
)
from nexus_web.host import (
    WebHostAreaKey,
    WebHostPlacementRect,
    WebWindowRegistry,
    plan_web_window_session,
    resolve_web_window_placement,
)
from nexus_web.host.window import registry as host_registry
from nexus_web.sharing import shared_slot_key


def test_host_window_registry_uses_owner_tagged_state(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = WebWindowRegistry()
    calls: list[tuple[str, str]] = []

    def owned_state_for_test(*, namespace: str, name: str, factory: object, **_identity: object) -> object:
        del factory
        calls.append((namespace, name))
        return registry

    monkeypatch.setattr(host_registry, "get_or_create_owned_state", owned_state_for_test)

    assert host_registry.get_web_window_registry() is registry
    assert {shared_slot_key(namespace, name) for namespace, name in calls} == {"nexus_web.host.window_registry"}


def test_plan_local_window_session_registers_record_and_request(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    spec = WebWindowSpec(
        app=web.local_app("index.html"),
        size=web.window_size((320, 180)),
        title="Local",
        placement=web.window_position(20, 30),
        browser_state=web.browser_state("window"),
    )

    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="main",
        spec=spec,
        default_root=tmp_path,
        area_key=WebHostAreaKey(window_pointer=1, area_pointer=2),
    )
    registry = WebWindowRegistry()
    record = registry.register(plan.record)

    assert record.window_id == "plugin.host:main"
    assert record.rect == WebWindowRect(x=0, y=0, width=320, height=180)
    assert record.viewport.width == 320
    assert record.source.resource_root_id == "web-window-plugin.host-main"
    assert record.browser_state_key == "window/plugin.host/main"
    assert record.auto_reload is False
    assert record.manual_position == (20.0, 30.0)
    assert record.area_key == WebHostAreaKey(window_pointer=1, area_pointer=2)
    assert plan.session_request.window_key == "main"
    assert plan.session_request.browser_state_key == record.browser_state_key
    assert registry.get(plugin_id="plugin.host", window_key="main") == record
    bound = registry.bind_session(
        plugin_id="plugin.host",
        window_key="main",
        session_id="session-main",
        surface_id="surface-main",
    )
    focused = registry.focus(plugin_id="plugin.host", window_key="main")
    assert bound.session_id == "session-main"
    assert bound.surface_id == "surface-main"
    assert focused.focused is True
    assert focused.z_index > record.z_index
    assert registry.close(plugin_id="plugin.host", window_key="main") == focused
    assert registry.get(plugin_id="plugin.host", window_key="main") is None


def test_plan_local_window_records_auto_reload_source_facts(tmp_path: Path) -> None:
    entry = tmp_path / "index.html"
    entry.write_text("<html><head></head></html>", encoding="utf-8")

    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="reload",
        spec=WebWindowSpec(
            app=web.local_app("index.html", root=tmp_path, auto_reload=True),
            size=web.window_size((320, 180)),
        ),
    )

    assert plan.record.auto_reload is True
    assert plan.record.local_entry == entry.resolve()
    assert plan.record.source_plan.local_root == tmp_path
    assert plan.record.html_transparent_controls_surface is True


def test_plan_rejects_non_boolean_auto_reload_from_direct_contract_construction(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")

    with pytest.raises(WebSessionError, match="auto_reload must be a boolean") as exc:
        plan_web_window_session(
            plugin_id="plugin.host",
            client_key="client.host",
            window_key="invalid-reload",
            spec=WebWindowSpec(
                app=WebLocalApp("index.html", auto_reload=cast(bool, 1)),
                size=web.window_size((320, 180)),
            ),
            default_root=tmp_path,
        )

    assert exc.value.code is WebSessionErrorCode.INVALID_LOCAL_APP


def test_plan_local_window_session_uses_host_size_as_only_size_source(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    spec = WebWindowSpec(
        app=web.local_app("index.html"),
        size=web.window_size((480, 260)),
        browser_state=web.browser_state("client"),
    )

    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="sized",
        spec=spec,
        default_root=tmp_path,
    )

    assert plan.record.viewport == WebViewportSize(width=480, height=260)
    assert plan.session_request.css_viewport_size == WebViewportSize(width=480, height=260)
    assert plan.session_request.browser_state_key == "client/plugin.host/client.host"


def test_plan_rejects_retired_html_size_meta(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text(
        '<html><head><meta name="nexus-web-window-size" content="320x180"></head></html>',
        encoding="utf-8",
    )
    spec = WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((480, 260)))

    with pytest.raises(WebSessionError, match="is retired") as exc:
        plan_web_window_session(
            plugin_id="plugin.host",
            client_key="client.host",
            window_key="retired-size",
            spec=spec,
            default_root=tmp_path,
        )

    assert exc.value.code is WebSessionErrorCode.INVALID_HTML_META


def test_plan_client_browser_state_is_plugin_scoped(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    spec = WebWindowSpec(
        app=web.local_app("index.html"),
        size=web.window_size((320, 180)),
        browser_state=web.browser_state("client"),
    )

    first = plan_web_window_session(
        plugin_id="plugin.host.first",
        client_key="client.shared",
        window_key="main",
        spec=spec,
        default_root=tmp_path,
    )
    second = plan_web_window_session(
        plugin_id="plugin.host.second",
        client_key="client.shared",
        window_key="main",
        spec=spec,
        default_root=tmp_path,
    )

    assert first.session_request.browser_state_key == "client/plugin.host.first/client.shared"
    assert second.session_request.browser_state_key == "client/plugin.host.second/client.shared"


def test_plan_rejects_nul_client_key(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html>", encoding="utf-8")

    with pytest.raises(WebSessionError, match="client_key must not contain NUL"):
        plan_web_window_session(
            plugin_id="plugin.host",
            client_key="client\0host",
            window_key="main",
            spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((320, 180))),
            default_root=tmp_path,
        )


def test_plan_rejects_undeclared_window_size(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html>", encoding="utf-8")

    with pytest.raises(WebSessionError, match="size is undeclared") as exc:
        plan_web_window_session(
            plugin_id="plugin.host",
            client_key="client.host",
            window_key="main",
            spec=WebWindowSpec(app=web.local_app("index.html"), size=cast(WebWindowSize, None)),
            default_root=tmp_path,
        )

    assert exc.value.code is WebSessionErrorCode.INVALID_SIZE


def test_plan_rejects_malformed_window_policy_before_source_planning() -> None:
    spec = WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((320, 180)))
    invalid_specs = (
        (replace(spec, size=cast(WebWindowSize, (320, 180))), WebSessionErrorCode.INVALID_SIZE),
        (replace(spec, placement=cast(WebWindowPlacement, "top_right")), WebSessionErrorCode.INVALID_WINDOW_PLACEMENT),
        (replace(spec, transparent=cast(bool, "false")), WebSessionErrorCode.INVALID_SESSION_REQUEST),
    )

    for invalid_spec, code in invalid_specs:
        with pytest.raises(WebSessionError) as exc:
            plan_web_window_session(
                plugin_id="plugin.host",
                client_key="client.host",
                window_key="main",
                spec=invalid_spec,
            )

        assert exc.value.code is code


def test_host_window_registry_rejects_nul_client_key(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="main",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((320, 180))),
        default_root=tmp_path,
    )

    with pytest.raises(WebSessionError, match="client_key must not contain NUL"):
        WebWindowRegistry().register(replace(plan.record, client_key="client\0host"))


def test_plan_transparent_html_hint_sets_visible_css_interaction(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text(
        '<html><head><meta name="nexus-web-window-transparent" content="true"></head></html>',
        encoding="utf-8",
    )
    spec = WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((240, 160)))

    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="transparent",
        spec=spec,
        default_root=tmp_path,
    )

    assert plan.session_request.interaction.transparent is True
    assert plan.session_request.interaction.hit_test == WebHitTestMode.VISIBLE
    assert plan.session_request.interaction.drag_region == WebDragRegionMode.CSS


def test_registry_validates_updated_rect_and_manual_position(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="rect",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)

    updated = registry.update_rect(
        plugin_id="plugin.host",
        window_key="rect",
        rect=WebWindowRect(x=5, y=6, width=100, height=80),
        manual_position=(5, 6),
    )
    assert updated.manual_position == (5.0, 6.0)

    with pytest.raises(WebSessionError, match="use update_geometry for resizing"):
        registry.update_rect(
            plugin_id="plugin.host",
            window_key="rect",
            rect=WebWindowRect(x=5, y=6, width=120, height=90),
        )

    with pytest.raises(WebSessionError, match="rect must be positive"):
        registry.update_rect(
            plugin_id="plugin.host",
            window_key="rect",
            rect=WebWindowRect(x=0, y=0, width=0, height=90),
        )


def test_resolve_web_window_placement_handles_top_right_margin_and_offset() -> None:
    result = resolve_web_window_placement(
        container_rect=WebHostPlacementRect(0.0, 0.0, 1000.0, 800.0),
        window_size=(100.0, 80.0),
        placement=web.window_placement("top-right", margin=(10, 20), offset=(-5, 7), padding=0),
    )

    assert result.rect == WebWindowRect(x=885, y=707, width=100, height=80)
    assert result.adjusted is False
    assert result.reason == "placement"
