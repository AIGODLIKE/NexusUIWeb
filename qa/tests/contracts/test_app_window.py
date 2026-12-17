from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

import nexus_web.windowing as windowing_module
from nexus_web import (
    WebAreaSummary,
    WebErrorKind,
    WebOperationError,
    bind,
    web,
)
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.window import (
    WebAreaTarget,
    WebBrowserStateSpec,
    WebWindowPlacement,
    WebWindowSize,
    WebWindowSpec,
)
from nexus_web.host import (
    WebWindowOpenResult as WebHostWindowOpenResult,
)
from nexus_web.host import (
    plan_web_window_session,
)
from qa.tests.contracts._app_fixtures import (
    _OpenCall,
    _register_window_record,
    _session_from_request,
    _use_web_app_state,
)
from qa.tests.contracts._contract_fixtures import _window_spec, _write_page


@pytest.mark.parametrize(
    "initial",
    (
        cast(tuple[int, int], (100,)),
        cast(tuple[int, int], (100, 80, 60)),
        cast(tuple[int, int], (100.5, 80)),
        cast(tuple[int, int], (True, 80)),
    ),
)
def test_window_size_rejects_invalid_dimension_pairs(initial: tuple[int, int]) -> None:
    with pytest.raises(WebOperationError, match="must be") as exc:
        web.window_size(initial)
    assert exc.value.kind is WebErrorKind.INVALID_INPUT


def test_window_size_rejects_non_boolean_resizable() -> None:
    with pytest.raises(WebOperationError, match="resizable must be a boolean") as exc:
        web.window_size((100, 80), resizable=cast(bool, 1))
    assert exc.value.kind is WebErrorKind.INVALID_INPUT


@pytest.mark.parametrize("value", [10**1000, -(10**1000)], ids=["positive", "negative"])
def test_window_placement_rejects_integer_conversion_overflow(value: int) -> None:
    declarations: tuple[Callable[[int], WebWindowPlacement], ...] = (
        lambda number: web.window_position(number, 0),
        lambda number: web.window_position(0, number),
        lambda number: web.window_placement("top_left", margin=number),
        lambda number: web.window_placement("top_left", margin=(number, 0)),
        lambda number: web.window_placement("top_left", margin=(0, number)),
        lambda number: web.window_placement("top_left", offset=(number, 0)),
        lambda number: web.window_placement("top_left", offset=(0, number)),
        lambda number: web.window_placement("top_left", padding=number),
        lambda number: web.window_position(0, 0, padding=number),
    )
    for declaration in declarations:
        with pytest.raises(WebOperationError, match="must be finite") as exc:
            declaration(value)
        assert exc.value.kind is WebErrorKind.INVALID_INPUT


def test_window_placement_preserves_finite_numeric_values() -> None:
    position = web.window_position(-12, 3.5, padding=0)
    placement = web.window_placement("top_left", margin=(2, 4.5), offset=(-6.5, 8), padding=1.5)

    assert position.position == (-12.0, 3.5)
    assert position.padding == 0.0
    assert placement.margin == (2.0, 4.5)
    assert placement.offset == (-6.5, 8.0)
    assert placement.padding == 1.5


def test_local_app_auto_reload_is_explicit_and_strictly_boolean() -> None:
    assert web.local_app("index.html").auto_reload is False
    assert web.local_app("index.html", auto_reload=True).auto_reload is True

    with pytest.raises(WebOperationError, match="auto_reload must be a boolean") as exc:
        web.local_app("index.html", auto_reload=cast(bool, 1))

    assert exc.value.kind is WebErrorKind.INVALID_INPUT


def test_browser_state_enforces_kind_name_combinations() -> None:
    for name in (None, "", "   "):
        with pytest.raises(WebOperationError, match="requires a non-empty name") as exc:
            web.browser_state("named", name)
        assert exc.value.kind is WebErrorKind.INVALID_INPUT

    for kind in ("plugin", "client", "window", "ephemeral"):
        with pytest.raises(WebOperationError, match="only accepted when kind='named'") as exc:
            web.browser_state(kind, "shared")
        assert exc.value.kind is WebErrorKind.INVALID_INPUT

    assert web.browser_state("named", " shared ") == WebBrowserStateSpec(kind="named", name="shared")


def test_window_and_plan_revalidate_direct_browser_state(tmp_path: Path) -> None:
    _write_page(tmp_path)
    app = web.local_app("index.html")
    size = web.window_size((100, 80))
    for browser_state in (
        WebBrowserStateSpec(kind="named"),
        WebBrowserStateSpec(kind="plugin", name="ignored"),
        cast(WebBrowserStateSpec, "invalid"),
    ):
        with pytest.raises(WebOperationError) as public_exc:
            web.window(app, size=size, browser_state=browser_state)

        assert public_exc.value.kind is WebErrorKind.INVALID_INPUT
        spec = WebWindowSpec(
            app=app,
            size=size,
            browser_state=browser_state,
        )

        with pytest.raises(WebSessionError) as internal_exc:
            plan_web_window_session(
                plugin_id="plugin.browser_state",
                client_key="client.browser_state",
                window_key="main",
                spec=spec,
                default_root=tmp_path,
            )

        assert internal_exc.value.code is WebSessionErrorCode.INVALID_BROWSER_STATE

    spec = WebWindowSpec(
        app=app,
        size=size,
        browser_state=WebBrowserStateSpec(kind="named", name=" shared "),
    )
    plan = plan_web_window_session(
        plugin_id="plugin.browser_state",
        client_key="client.browser_state",
        window_key="main",
        spec=spec,
        default_root=tmp_path,
    )

    assert plan.record.browser_state == WebBrowserStateSpec(kind="named", name="shared")
    assert plan.session_request.browser_state_key == "named/plugin.browser_state/shared"


def test_window_rejects_none_size() -> None:
    with pytest.raises(WebOperationError, match="requires size") as exc:
        web.window(web.local_app("index.html"), size=cast(WebWindowSize, None))
    assert exc.value.kind is WebErrorKind.INVALID_INPUT


def test_window_rejects_malformed_policy_at_declaration() -> None:
    app = web.local_app("index.html")
    size = web.window_size((100, 80))
    invalid_declarations: tuple[tuple[Callable[[], WebWindowSpec], str], ...] = (
        (lambda: web.window(app, size=cast(WebWindowSize, (100, 80))), "created with web.window_size"),
        (
            lambda: web.window(app, size=size, placement=cast(WebWindowPlacement, "top_right")),
            "created with web.window_placement",
        ),
        (lambda: web.window(app, size=size, transparent=cast(bool, "false")), "must be a boolean"),
    )

    for declaration, message in invalid_declarations:
        with pytest.raises(WebOperationError, match=message) as exc:
            declaration()
        assert exc.value.kind is WebErrorKind.INVALID_INPUT


def test_area_target_rejects_non_string_filter() -> None:
    with pytest.raises(WebOperationError, match="area_type must be a string") as exc:
        web.area_target(area_type=cast(str | None, 123))
    assert exc.value.kind is WebErrorKind.INVALID_INPUT


def test_open_window_delegates_identity_and_default_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    calls: list[_OpenCall] = []

    def open_window(
        *,
        plugin_id: str,
        client_key: str,
        window_key: str,
        spec: WebWindowSpec,
        default_root: Path | str | None = None,
        area_key: object | None = None,
        container_rect: object | None = None,
        replace_existing: bool = False,
    ) -> WebHostWindowOpenResult:
        assert area_key is None
        assert container_rect is None
        calls.append(
            _OpenCall(
                plugin_id=plugin_id,
                client_key=client_key,
                window_key=window_key,
                spec=spec,
                default_root=default_root,
                replace_existing=replace_existing,
            )
        )
        plan = plan_web_window_session(
            plugin_id=plugin_id,
            client_key=client_key,
            window_key=window_key,
            spec=spec,
            default_root=default_root,
        )
        return WebHostWindowOpenResult(
            record=plan.record, session=_session_from_request(plan.session_request), placement=None
        )

    monkeypatch.setattr("nexus_web.windowing.open_window", open_window)
    root = tmp_path / "addon"
    root.mkdir()
    _write_page(root, "index.html")
    plugin = bind("plugin.app.open", root=root, client_key="client.open")
    spec = _window_spec("index.html")

    result = plugin.open_window(
        "main",
        spec,
        replace_existing=True,
    )

    assert result.ok is True
    assert result.window_key == "main"
    assert result.state is not None
    assert result.state.status == "running"
    assert not hasattr(result, "record")
    assert not hasattr(result, "session")
    assert calls == [
        _OpenCall(
            plugin_id="plugin.app.open",
            client_key="client.open",
            window_key="main",
            spec=spec,
            default_root=root.resolve(strict=False),
            replace_existing=True,
        )
    ]
    plugin.dispose()


def test_open_window_with_target_delegates_and_returns_instances(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    calls: list[dict[str, object]] = []

    def open_window_targets(**kwargs: object) -> windowing_module.WebWindowTargetOpenResult:
        calls.append(kwargs)
        plan = plan_web_window_session(
            plugin_id=str(kwargs["plugin_id"]),
            client_key=str(kwargs["client_key"]),
            window_key="main#area-test",
            spec=cast(WebWindowSpec, kwargs["spec"]),
            default_root=cast(Path, kwargs["default_root"]),
        )
        return windowing_module.WebWindowTargetOpenResult(
            logical_window_key=str(kwargs["window_key"]),
            instances=(
                windowing_module.WebWindowTargetInstanceResult(
                    ok=True,
                    logical_window_key=str(kwargs["window_key"]),
                    window_key="main#area-test",
                    target_index=0,
                    target=WebAreaSummary(
                        area_type="NODE_EDITOR",
                        space_type="NODE_EDITOR",
                        tree_type="ShaderNodeTree",
                        is_current=True,
                    ),
                    action="opened",
                    session=_session_from_request(plan.session_request),
                ),
            ),
        )

    monkeypatch.setattr("nexus_web.windowing.open_window_targets", open_window_targets)
    root = tmp_path / "addon"
    root.mkdir()
    _write_page(root, "index.html")
    plugin = bind("plugin.app.target", root=root, client_key="client.target")
    spec = _window_spec("index.html")
    target = web.area_target(scope="same_type", tree_type="ShaderNodeTree", existing="reuse")

    result = plugin.open_window("main", spec, target=target)

    assert result.ok is True
    assert result.logical_window_key == "main"
    assert result.window_key == "main#area-test"
    assert len(result.instances) == 1
    assert result.instances[0].ok is True
    assert result.instances[0].action == "opened"
    assert result.instances[0].target is not None
    assert result.instances[0].target.tree_type == "ShaderNodeTree"
    assert calls[0]["plugin_id"] == "plugin.app.target"
    assert calls[0]["client_key"] == "client.target"
    assert calls[0]["window_key"] == "main"
    assert calls[0]["target"] == target
    assert calls[0]["replace_existing"] is False
    plugin.dispose()


def test_open_window_with_target_reports_partial_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)

    def open_window_targets(**kwargs: object) -> windowing_module.WebWindowTargetOpenResult:
        plan = plan_web_window_session(
            plugin_id=str(kwargs["plugin_id"]),
            client_key=str(kwargs["client_key"]),
            window_key="main#area-ok",
            spec=cast(WebWindowSpec, kwargs["spec"]),
            default_root=cast(Path, kwargs["default_root"]),
        )
        ok_target = WebAreaSummary(
            area_type="NODE_EDITOR",
            space_type="NODE_EDITOR",
            tree_type="ShaderNodeTree",
            is_current=True,
        )
        failed_target = WebAreaSummary(
            area_type="NODE_EDITOR",
            space_type="NODE_EDITOR",
            tree_type="ShaderNodeTree",
            is_current=False,
        )
        return windowing_module.WebWindowTargetOpenResult(
            logical_window_key=str(kwargs["window_key"]),
            instances=(
                windowing_module.WebWindowTargetInstanceResult(
                    ok=True,
                    logical_window_key=str(kwargs["window_key"]),
                    window_key="main#area-ok",
                    target_index=0,
                    target=ok_target,
                    action="opened",
                    session=_session_from_request(plan.session_request),
                ),
                windowing_module.WebWindowTargetInstanceResult(
                    ok=False,
                    logical_window_key=str(kwargs["window_key"]),
                    window_key="main#area-failed",
                    target_index=1,
                    target=failed_target,
                    action=None,
                    error=RuntimeError("second target failed"),
                ),
            ),
        )

    monkeypatch.setattr("nexus_web.windowing.open_window_targets", open_window_targets)
    root = tmp_path / "addon"
    root.mkdir()
    _write_page(root, "index.html")
    plugin = bind("plugin.app.target_partial", root=root, client_key="client.target_partial")
    spec = _window_spec("index.html")

    result = plugin.open_window(
        "main",
        spec,
        target=web.area_target(scope="same_type", tree_type="ShaderNodeTree"),
    )

    assert result.ok is False
    assert result.error is WebErrorKind.INTERNAL_ERROR
    assert result.window_key == "main#area-ok"
    assert [item.ok for item in result.instances] == [True, False]
    assert result.instances[0].state is not None
    assert result.instances[1].error is WebErrorKind.INTERNAL_ERROR
    plugin.dispose()


def test_open_window_with_target_uses_first_success_as_primary_when_first_target_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)

    def open_window_targets(**kwargs: object) -> windowing_module.WebWindowTargetOpenResult:
        plan = plan_web_window_session(
            plugin_id=str(kwargs["plugin_id"]),
            client_key=str(kwargs["client_key"]),
            window_key="main#area-ok",
            spec=cast(WebWindowSpec, kwargs["spec"]),
            default_root=cast(Path, kwargs["default_root"]),
        )
        target = WebAreaSummary(
            area_type="NODE_EDITOR",
            space_type="NODE_EDITOR",
            tree_type="ShaderNodeTree",
            is_current=False,
        )
        return windowing_module.WebWindowTargetOpenResult(
            logical_window_key=str(kwargs["window_key"]),
            instances=(
                windowing_module.WebWindowTargetInstanceResult(
                    ok=False,
                    logical_window_key=str(kwargs["window_key"]),
                    window_key="main#area-failed",
                    target_index=0,
                    target=target,
                    action=None,
                    error=RuntimeError("first target failed"),
                ),
                windowing_module.WebWindowTargetInstanceResult(
                    ok=True,
                    logical_window_key=str(kwargs["window_key"]),
                    window_key="main#area-ok",
                    target_index=1,
                    target=target,
                    action="opened",
                    session=_session_from_request(plan.session_request),
                ),
            ),
        )

    monkeypatch.setattr("nexus_web.windowing.open_window_targets", open_window_targets)
    root = tmp_path / "addon"
    root.mkdir()
    _write_page(root, "index.html")
    plugin = bind("plugin.app.target_first_failed", root=root, client_key="client.target_first_failed")
    spec = _window_spec("index.html")

    result = plugin.open_window(
        "main",
        spec,
        target=web.area_target(scope="same_type", tree_type="ShaderNodeTree"),
    )

    assert result.ok is False
    assert result.error is WebErrorKind.INTERNAL_ERROR
    assert result.window_key == "main#area-ok"
    assert result.state is not None
    assert [item.ok for item in result.instances] == [False, True]
    plugin.dispose()


def test_open_window_with_target_rejects_replace_existing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.target_replace", root=tmp_path)
    spec = _window_spec("main.html")

    result = plugin.open_window("main", spec, target=web.area_target(), replace_existing=True)

    assert result.ok is False
    assert result.error is WebErrorKind.INVALID_INPUT
    assert result.logical_window_key == "main"
    plugin.dispose()


def test_open_window_with_malformed_target_returns_public_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bad_target", root=tmp_path)
    spec = _window_spec("main.html")

    result = plugin.open_window("main", spec, target=cast(WebAreaTarget, object()))

    assert result.ok is False
    assert result.error is WebErrorKind.INVALID_INPUT
    assert result.logical_window_key == "main"
    plugin.dispose()


def test_open_window_with_malformed_target_filter_returns_public_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bad_target_filter", root=tmp_path)
    spec = _window_spec("main.html")
    target = WebAreaTarget(area_type=cast(str | None, 123))

    result = plugin.open_window("main", spec, target=target)

    assert result.ok is False
    assert result.error is WebErrorKind.INVALID_INPUT
    assert result.logical_window_key == "main"
    plugin.dispose()


def test_close_windows_delegates_and_returns_instances(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    calls: list[dict[str, object]] = []

    def close_windows(**kwargs: object) -> windowing_module.WebWindowTargetCloseResult:
        calls.append(kwargs)
        return windowing_module.WebWindowTargetCloseResult(
            logical_window_key=str(kwargs["logical_window_key"]),
            instances=(
                windowing_module.WebWindowTargetCloseInstanceResult(
                    ok=True,
                    logical_window_key=str(kwargs["logical_window_key"]),
                    window_key="main#area-a",
                    closed=True,
                ),
                windowing_module.WebWindowTargetCloseInstanceResult(
                    ok=True,
                    logical_window_key=str(kwargs["logical_window_key"]),
                    window_key="main#area-b",
                    closed=True,
                ),
            ),
        )

    monkeypatch.setattr("nexus_web.windowing.close_windows", close_windows)
    plugin = bind("plugin.app.close_group", root=tmp_path, client_key="client.close_group")

    result = plugin.close_windows("main")

    assert result.ok is True
    assert result.closed is True
    assert result.window_key == "main"
    assert result.logical_window_key == "main"
    assert [item.window_key for item in result.instances] == ["main#area-a", "main#area-b"]
    assert [item.closed for item in result.instances] == [True, True]
    assert calls == [
        {
            "plugin_id": "plugin.app.close_group",
            "client_key": "client.close_group",
            "logical_window_key": "main",
            "reason": "window_close",
        }
    ]
    plugin.dispose()


def test_close_windows_reports_empty_group(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)

    def close_windows(**kwargs: object) -> windowing_module.WebWindowTargetCloseResult:
        return windowing_module.WebWindowTargetCloseResult(
            logical_window_key=str(kwargs["logical_window_key"]),
            instances=(),
        )

    monkeypatch.setattr("nexus_web.windowing.close_windows", close_windows)
    plugin = bind("plugin.app.close_empty", root=tmp_path)

    result = plugin.close_windows("main")

    assert result.ok is True
    assert result.closed is False
    assert result.logical_window_key == "main"
    assert result.instances == ()
    assert result.message == "Web window group was not registered."
    plugin.dispose()


def test_close_windows_reports_partial_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)

    def close_windows(**kwargs: object) -> windowing_module.WebWindowTargetCloseResult:
        return windowing_module.WebWindowTargetCloseResult(
            logical_window_key=str(kwargs["logical_window_key"]),
            instances=(
                windowing_module.WebWindowTargetCloseInstanceResult(
                    ok=True,
                    logical_window_key=str(kwargs["logical_window_key"]),
                    window_key="main#area-a",
                    closed=True,
                ),
                windowing_module.WebWindowTargetCloseInstanceResult(
                    ok=False,
                    logical_window_key=str(kwargs["logical_window_key"]),
                    window_key="main#area-b",
                    closed=False,
                    error=RuntimeError("close failed internally"),
                ),
            ),
        )

    monkeypatch.setattr("nexus_web.windowing.close_windows", close_windows)
    plugin = bind("plugin.app.close_partial", root=tmp_path)

    result = plugin.close_windows("main")

    assert result.ok is False
    assert result.closed is True
    assert result.error is WebErrorKind.INTERNAL_ERROR
    assert [item.ok for item in result.instances] == [True, False]
    assert result.instances[1].message == "Nexus Web operation failed."
    plugin.dispose()


def test_window_operations_reject_foreign_client_window(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _register_window_record(
        tmp_path,
        plugin_id="plugin.app.owner",
        client_key="client.foreign",
        window_key="main",
    )
    plugin = bind("plugin.app.owner", client_key="client.owner")
    spec = _window_spec("main.html")

    opened = plugin.open_window("main", spec)
    closed = plugin.close_window("main")

    assert opened.ok is False
    assert opened.error is WebErrorKind.PERMISSION_DENIED
    assert closed.ok is False
    assert closed.error is WebErrorKind.PERMISSION_DENIED
    with pytest.raises(WebOperationError, match="another Nexus Web client"):
        plugin.browser("main").reload()

    plugin.dispose()


def test_window_operations_convert_invalid_window_key_to_public_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.invalid_key", root=tmp_path)
    spec = _window_spec("main.html")

    opened = plugin.open_window("", spec)
    closed = plugin.close_window("")
    closed_many = plugin.close_windows("")

    assert opened.ok is False
    assert opened.error is WebErrorKind.INVALID_INPUT
    assert closed.ok is False
    assert closed.error is WebErrorKind.INVALID_INPUT
    assert closed_many.ok is False
    assert closed_many.error is WebErrorKind.INVALID_INPUT
    with pytest.raises(WebOperationError) as exc:
        plugin.browser("").state()
    assert exc.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()


def test_window_operations_convert_internal_runtime_errors_to_public_results(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)

    def open_window(**_kwargs: object) -> object:
        raise RuntimeError("open failed internally")

    def close_window(**_kwargs: object) -> object:
        raise RuntimeError("close failed internally")

    def close_windows(**_kwargs: object) -> object:
        raise RuntimeError("close many failed internally")

    monkeypatch.setattr("nexus_web.windowing.open_window", open_window)
    monkeypatch.setattr("nexus_web.windowing.close_window", close_window)
    monkeypatch.setattr("nexus_web.windowing.close_windows", close_windows)
    plugin = bind("plugin.app.runtime_errors", root=tmp_path)
    spec = _window_spec("main.html")

    opened = plugin.open_window("main", spec)
    closed = plugin.close_window("main")
    closed_many = plugin.close_windows("main")

    assert opened.ok is False
    assert opened.error is WebErrorKind.INTERNAL_ERROR
    assert opened.message == "Nexus Web operation failed."
    assert closed.ok is False
    assert closed.error is WebErrorKind.INTERNAL_ERROR
    assert closed.message == "Nexus Web operation failed."
    assert closed_many.ok is False
    assert closed_many.error is WebErrorKind.INTERNAL_ERROR
    assert closed_many.logical_window_key == "main"
    plugin.dispose()


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("targeted", [False, True])
@pytest.mark.parametrize("auto_fit", [False, True])
def test_public_plugin_open_sends_explicit_resize_intent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    enabled: bool,
    targeted: bool,
    auto_fit: bool,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _write_page(tmp_path)
    captured: list[bool] = []

    def single(options: windowing_module.WebWindowOpenOptions) -> WebHostWindowOpenResult:
        captured.append(options.edge_resize)
        assert options.spec.size.auto_fit is auto_fit
        assert options.spec.size.avoid_side_panels is enabled
        plan = plan_web_window_session(
            plugin_id=options.plugin_id,
            client_key=options.client_key,
            window_key=options.window_key,
            spec=options.spec,
            default_root=options.default_root,
        )
        return WebHostWindowOpenResult(
            record=plan.record, session=_session_from_request(plan.session_request), placement=None
        )

    def targets(
        options: windowing_module.WebWindowOpenOptions, *, target: WebAreaTarget
    ) -> windowing_module.WebWindowTargetOpenResult:
        opened = single(options)
        return windowing_module.WebWindowTargetOpenResult(
            options.window_key,
            (
                windowing_module.WebWindowTargetInstanceResult(
                    True,
                    options.window_key,
                    options.window_key,
                    0,
                    WebAreaSummary("VIEW_3D", "VIEW_3D", None, True),
                    "opened",
                    opened.session,
                ),
            ),
        )

    monkeypatch.setattr(windowing_module, "_open_window_local", single)
    monkeypatch.setattr(windowing_module, "_open_window_targets_local", targets)
    plugin = bind("plugin.resize.transport", root=tmp_path)
    spec = web.window(
        web.local_app("index.html"),
        size=web.window_size((100, 80), resizable=enabled, auto_fit=auto_fit, avoid_side_panels=enabled),
    )
    result = plugin.open_window("main", spec, target=web.area_target() if targeted else None)
    assert result.ok and captured == [enabled]


def test_auto_fit_is_opt_in_and_rejects_invalid_or_conflicting_intent() -> None:
    assert web.window_size((300, 200)).auto_fit is False
    with pytest.raises(WebOperationError, match="auto_fit must be a boolean"):
        web.window_size((300, 200), auto_fit=cast(bool, 1))
    with pytest.raises(WebOperationError, match="conflicts"):
        web.window(
            web.local_app("index.html"),
            size=web.window_size((300, 200), auto_fit=True),
            placement=web.window_placement("center", overflow="none"),
        )


@pytest.mark.parametrize("value", [1, "false"])
def test_window_size_rejects_non_boolean_side_panel_policy(value: object) -> None:
    with pytest.raises(WebOperationError, match="avoid_side_panels must be a boolean"):
        web.window_size((100, 80), avoid_side_panels=cast(bool, value))


@pytest.mark.parametrize("targeted", [False, True])
def test_plugin_reports_unsupported_side_panel_option_before_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, targeted: bool
) -> None:
    from nexus_web import provider as web_provider

    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.legacy.layout", root=tmp_path)
    provider = web_provider.require_current_provider()
    monkeypatch.setattr(type(provider), "capability_set", ("window_host",))

    def unexpected_call(*_args: object) -> None:
        pytest.fail("unsupported declaration sent")

    monkeypatch.setattr(type(provider), "call", unexpected_call)
    spec = web.window(web.local_app("index.html"), size=web.window_size((100, 80), avoid_side_panels=False))
    result = plugin.open_window("main", spec, target=web.area_target() if targeted else None)
    assert not result.ok and result.error is WebErrorKind.INVALID_INPUT
    assert "avoid_side_panels" in result.message


def test_window_fill_declaration_and_conflict_validation() -> None:
    size = web.window_fill(minimum=(320, 240), maximum=(2048, 1536), avoid_side_panels=True)
    assert size.fill_area is True
    assert size.avoid_side_panels is True
    assert size.resizable is False
    assert size.auto_fit is False
    assert size.minimum == (320, 240)
    assert size.maximum == (2048, 1536)
    default_fill = web.window_fill()
    assert default_fill.fill_area is True
    assert default_fill.avoid_side_panels is False

    with pytest.raises(WebOperationError, match="placement"):
        web.window(
            web.local_app("index.html"),
            size=web.window_fill(),
            placement=web.window_placement("center"),
        )
    with pytest.raises(WebOperationError, match="avoid_side_panels must be a boolean"):
        web.window_fill(avoid_side_panels=cast(bool, "yes"))


def test_plugin_rejects_window_fill_and_set_window_layout_on_legacy_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    from nexus_web import provider as web_provider

    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.legacy.fill", root=tmp_path)
    provider = web_provider.require_current_provider()
    monkeypatch.setattr(type(provider), "capability_set", ("window_host", "window_side_panels"))

    def unexpected_call(*_args: object) -> None:
        pytest.fail("unsupported operation sent")

    monkeypatch.setattr(type(provider), "call", unexpected_call)
    fill_result = plugin.open_window("main", web.window(web.local_app("index.html"), size=web.window_fill()))
    assert not fill_result.ok and fill_result.error is WebErrorKind.INVALID_INPUT
    assert "window_fill" in fill_result.message

    with pytest.raises(WebOperationError) as exc_info:
        plugin.set_window_layout("main", size=(640, 480))
    assert exc_info.value.kind is WebErrorKind.RUNTIME_INCOMPATIBLE


def test_set_window_layout_validates_arguments_before_provider_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.layout.validation", root=tmp_path)

    with pytest.raises(WebOperationError) as empty_exc:
        plugin.set_window_layout("main")
    assert empty_exc.value.kind is WebErrorKind.INVALID_INPUT

    with pytest.raises(WebOperationError) as conflict_exc:
        plugin.set_window_layout("main", size=web.window_fill(), placement=web.window_placement("center"))
    assert conflict_exc.value.kind is WebErrorKind.INVALID_INPUT

    with pytest.raises(WebOperationError) as bad_type_exc:
        plugin.set_window_layout("main", size=cast(tuple[int, int], "640x480"))
    assert bad_type_exc.value.kind is WebErrorKind.INVALID_INPUT
