# pyright: reportUnusedFunction=false
from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

import pytest

import nexus_web.app as app_module
from nexus_web import WebErrorKind, WebOperationError, WebResourceRef, bind
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.provider import PROVIDER_CAPABILITY_ABI
from nexus_web.contracts.session import WebSessionInfo, WebSessionRequest, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.host import (
    WebHostLifecycleResult,
    clear_web_window_records,
    get_web_window_registry,
    plan_web_window_session,
)
from nexus_web.provider import host_lifecycle as provider_host_lifecycle
from nexus_web.provider import local_clients, local_endpoint
from nexus_web.provider import registry as provider_registry
from nexus_web.provider.hooks import WebProviderHook
from nexus_web.runtime.webui.resource.float32 import (
    Float32PlanarPlan,
    Float32PlanarSegment,
    Float32ResourcePolicy,
    Float32ResourceTarget,
    register_float32_planar_resource,
)
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger, binding_from_session
from nexus_web.runtime.webui.resource.types import WebResourceBinding
from nexus_web.sharing import process_control_table, process_execution_table
from qa.tests.contracts._contract_fixtures import _window_spec, _write_page


@pytest.fixture(autouse=True)
def _clean_web_app_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    control = process_control_table()
    execution = process_execution_table()
    saved_control = dict(control)
    saved_execution = dict(execution)
    control.clear()
    execution.clear()
    registry = provider_registry._new_registry()
    registry["candidates"] = {
        "nexus_web": provider_registry._build_candidate(
            owner_id="nexus_web",
            runtime_root="nexus_web",
            priority=provider_registry.frozen_identity().generation,
        )
    }
    registry["active_owner_id"] = "nexus_web"
    registry["service_epoch"] = 1
    registry["tentative_service_epoch"] = 1
    registry["registry_revision"] = 1
    registry["convergence_state"] = "converged"
    control["provider_registry_v2"] = registry
    provider = WebProviderHook(
        owner_id="nexus_web",
        publisher_id="nexus_web.provider",
        runtime_root="nexus_web",
        priority=0,
        service_epoch=1,
        release_version="1.0.0",
        web_api_version="web-api/v1",
        web_protocol_version=1,
        capability_abi=PROVIDER_CAPABILITY_ABI,
        capability_set=("window_host", "webui_bridge"),
        endpoint=local_endpoint.build_local_endpoint(),
    )
    monkeypatch.setattr("nexus_web.provider.require_current_provider", lambda: provider)
    monkeypatch.setattr("nexus_web.provider.registry.require_current_provider", lambda: provider)

    def ignore_transition(**_kwargs: object) -> object:
        return object()

    monkeypatch.setattr("nexus_web.provider.maybe_transition", ignore_transition)
    monkeypatch.setattr(provider_host_lifecycle, "_local_host_epoch", 1)
    local_clients._provider_client_contexts.clear()
    clear_web_window_records()
    app_module._ACTIVE_APPS.clear()
    yield
    app_module._ACTIVE_APPS.clear()
    app_module._FAILED_BIND_CLEANUPS.clear()
    local_clients._provider_client_contexts.clear()
    clear_web_window_records()
    control.clear()
    control.update(saved_control)
    execution.clear()
    execution.update(saved_execution)


class _WriteTarget(Protocol):
    def __len__(self) -> int: ...
    def __setitem__(self, index: int, value: float | int) -> None: ...


@dataclass(frozen=True, slots=True)
class _FakeForeachCollection:
    length: int
    values: dict[str, tuple[float | int, ...]]

    def __len__(self) -> int:
        return self.length

    def foreach_get(self, attribute: str, target: object) -> None:
        payload = self.values[attribute]
        writable = cast(_WriteTarget, target)
        if len(writable) != len(payload):
            raise ValueError("target length mismatch")
        for index, value in enumerate(payload):
            writable[index] = value


@dataclass(frozen=True, slots=True)
class _FakeUvLayer:
    name: str
    data: _FakeForeachCollection


@dataclass(frozen=True, slots=True)
class _FakeUvLayers:
    active: _FakeUvLayer | None


@dataclass(slots=True)
class _FakeMesh:
    vertices: _FakeForeachCollection
    loops: _FakeForeachCollection
    loop_triangles: _FakeForeachCollection
    corner_normals: _FakeForeachCollection
    uv_layers: _FakeUvLayers
    calc_calls: int = 0

    def calc_loop_triangles(self) -> None:
        self.calc_calls += 1


@dataclass(slots=True)
class _FakeObject:
    mesh: _FakeMesh
    matrix_world: tuple[tuple[float, float, float, float], ...]
    clear_count: int = 0
    to_mesh_count: int = 0
    depsgraph_seen: object | None = None
    clear_error: bool = False

    def evaluated_get(self, depsgraph: object) -> object:
        self.depsgraph_seen = depsgraph
        return self

    def to_mesh(self) -> object:
        self.to_mesh_count += 1
        return self.mesh

    def to_mesh_clear(self) -> None:
        self.clear_count += 1
        if self.clear_error:
            raise RuntimeError("clear failed")


def _session_from_request(
    request: WebSessionRequest,
    *,
    session_id: str = "session-mesh",
    document_id: str = "document-mesh",
) -> WebSessionInfo:
    return WebSessionInfo(
        session_id=session_id,
        plugin_id=request.plugin_id,
        client_key=request.client_key,
        helper_key="shared-helper",
        browser_state_key=request.browser_state_key or "plugin/test",
        surface_id="surface-main",
        source=request.source,
        status=WebSessionStatus.RUNNING,
        slot=WebSlotInfo(slot_id=1, status=WebSlotStatus.RUNNING, message="slot running"),
        rect=request.rect,
        css_viewport_size=request.css_viewport_size,
        pixel_size=request.pixel_size,
        scale_factor=request.scale_factor,
        browser_id=1,
        document_id=document_id,
        current_url=request.source.value,
        title="Main",
        can_go_back=False,
        can_go_forward=True,
        loading=False,
        hidden=False,
        debug_name=request.debug_name,
        created_at_monotonic=1.0,
        updated_at_monotonic=2.0,
        error_code=None,
        message="running",
        window_key=request.window_key,
        interaction=request.interaction,
    )


def _install_resource_session(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    plugin_id: str = "plugin.mesh",
    client_key: str = "client.mesh",
    window_key: str = "main",
) -> tuple[WebSessionInfo, WebResourceLedger]:
    clear_web_window_records()
    _write_page(tmp_path, f"{window_key}.html")
    plan = plan_web_window_session(
        plugin_id=plugin_id,
        client_key=client_key,
        window_key=window_key,
        spec=_window_spec(f"{window_key}.html"),
        default_root=tmp_path,
    )
    registry = get_web_window_registry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id=plugin_id,
        window_key=window_key,
        session_id="session-mesh",
        surface_id=f"surface-{window_key}",
    )
    session = _session_from_request(plan.session_request)
    ledger = WebResourceLedger(cache_root=tmp_path / "resources", store={})

    def get_session(candidate: str) -> WebSessionInfo | None:
        return session if candidate == session.session_id else None

    def list_active_sessions() -> tuple[WebSessionInfo, ...]:
        return (session,)

    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session", get_session)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.list_active_sessions", list_active_sessions)
    monkeypatch.setattr("nexus_web.runtime.webui.resource.public.get_web_resource_ledger", lambda: ledger)

    def close_window(*, plugin_id: str, window_key: str, reason: str) -> WebHostLifecycleResult:
        closed = get_web_window_registry().close(plugin_id=plugin_id, window_key=window_key)
        return WebHostLifecycleResult(
            reason=reason,
            closed_records=() if closed is None else (closed,),
        )

    monkeypatch.setattr("nexus_web.windowing.close_window", close_window)
    monkeypatch.setattr("nexus_web.windowing._close_window_local", close_window)
    return session, ledger


def _mesh_fixture(
    *,
    uv: bool = True,
    loop_vertices: tuple[int, ...] = (0, 1, 2, 0, 2, 3),
    triangle_loops: tuple[int, ...] = (0, 1, 2, 3, 4, 5),
) -> _FakeMesh:
    vertices = _FakeForeachCollection(
        4,
        {
            "co": (
                0.0,
                0.0,
                0.0,
                1.0,
                0.0,
                0.0,
                1.0,
                1.0,
                0.0,
                0.0,
                1.0,
                0.0,
            )
        },
    )
    loops = _FakeForeachCollection(len(loop_vertices), {"vertex_index": loop_vertices})
    loop_triangles = _FakeForeachCollection(len(triangle_loops) // 3, {"loops": triangle_loops})
    corner_normals = _FakeForeachCollection(
        6,
        {
            "vector": (
                0.0,
                0.0,
                1.0,
                0.0,
                0.0,
                1.0,
                0.0,
                0.0,
                1.0,
                0.0,
                1.0,
                0.0,
                0.0,
                1.0,
                0.0,
                0.0,
                1.0,
                0.0,
            )
        },
    )
    uv_layer = _FakeUvLayer(
        "UVMap",
        _FakeForeachCollection(
            6,
            {
                "uv": (
                    0.0,
                    0.0,
                    1.0,
                    0.0,
                    1.0,
                    1.0,
                    0.0,
                    0.0,
                    0.25,
                    1.0,
                    0.0,
                    1.0,
                )
            },
        ),
    )
    return _FakeMesh(
        vertices=vertices,
        loops=loops,
        loop_triangles=loop_triangles,
        corner_normals=corner_normals,
        uv_layers=_FakeUvLayers(active=uv_layer if uv else None),
    )


def _matrix() -> tuple[tuple[float, float, float, float], ...]:
    return (
        (1.0, 0.0, 0.0, 2.0),
        (0.0, 1.0, 0.0, 3.0),
        (0.0, 0.0, 1.0, 4.0),
        (0.0, 0.0, 0.0, 1.0),
    )


def _mesh_meta(ref: WebResourceRef) -> dict[str, object]:
    return cast(dict[str, object], ref["meshMeta"])


def _arrays(ref: WebResourceRef) -> list[dict[str, object]]:
    return cast(list[dict[str, object]], _mesh_meta(ref)["arrays"])


def _floats(payload: bytes, array_meta: dict[str, object]) -> tuple[float, ...]:
    offset = cast(int, array_meta["byteOffset"])
    byte_length = cast(int, array_meta["byteLength"])
    return struct.unpack(f"<{byte_length // 4}f", payload[offset : offset + byte_length])


def test_bridge_resource_mesh_registers_planar_float32_ref(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    session, ledger = _install_resource_session(monkeypatch, tmp_path)
    plugin = bind("plugin.mesh", root=tmp_path, client_key="client.mesh")
    mesh = _mesh_fixture()

    ref = plugin.bridge().resource.mesh("preview.mesh", mesh=mesh, object_matrix=_matrix(), window_key="main")
    second = plugin.bridge().resource.mesh("preview.mesh", mesh=mesh, object_matrix=_matrix(), window_key="main")

    assert ref["revision"] == 1
    assert second["revision"] == 2
    assert second["kind"] == "mesh"
    assert second["mime"] == "application/octet-stream"
    assert mesh.calc_calls == 2
    meta = _mesh_meta(second)
    assert meta["encoding"] == "float32-planar"
    assert meta["byteOrder"] == "little"
    assert meta["triangleCount"] == 2
    assert meta["loopCount"] == 6
    assert meta["vertexCount"] == 6
    assert meta["coordinateSystem"] == "blender-z-up"
    assert meta["uvLayerName"] == "UVMap"
    assert meta["objectMatrix"] == [1.0, 0.0, 0.0, 2.0, 0.0, 1.0, 0.0, 3.0, 0.0, 0.0, 1.0, 4.0, 0.0, 0.0, 0.0, 1.0]

    arrays = _arrays(second)
    assert [item["name"] for item in arrays] == ["position", "normal", "uv"]
    assert [item["components"] for item in arrays] == [3, 3, 2]
    assert [item["count"] for item in arrays] == [6, 6, 6]
    assert all(cast(int, item["byteOffset"]) % 4 == 0 for item in arrays)
    assert all(cast(int, item["byteLength"]) % 4 == 0 for item in arrays)
    assert sum(cast(int, item["byteLength"]) for item in arrays) == second["byteLength"]

    record_ref = ledger.current_ref(binding=binding_from_session(session), resource_id="preview.mesh")
    assert record_ref is not None
    assert record_ref.revision == 2
    data_files = tuple(ledger.data_dir.glob("*"))
    assert len(data_files) == 1
    payload = data_files[0].read_bytes()
    assert len(payload) == second["byteLength"]
    position_meta, normal_meta, uv_meta = arrays
    assert _floats(payload, position_meta) == pytest.approx(
        (
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
            0.0,
            1.0,
            1.0,
            0.0,
            0.0,
            0.0,
            0.0,
            1.0,
            1.0,
            0.0,
            0.0,
            1.0,
            0.0,
        )
    )
    assert _floats(payload, normal_meta) == pytest.approx(
        (
            0.0,
            0.0,
            1.0,
            0.0,
            0.0,
            1.0,
            0.0,
            0.0,
            1.0,
            0.0,
            1.0,
            0.0,
            0.0,
            1.0,
            0.0,
            0.0,
            1.0,
            0.0,
        )
    )
    assert _floats(payload, uv_meta) == pytest.approx((0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 0.0, 0.25, 1.0, 0.0, 1.0))
    assert plugin.bridge().resource.ref("preview.mesh", window_key="main") == second
    plugin.dispose()


def test_bridge_resource_mesh_object_entry_clears_to_mesh(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _session, _ledger = _install_resource_session(monkeypatch, tmp_path)
    plugin = bind("plugin.mesh", root=tmp_path, client_key="client.mesh")
    mesh_object = _FakeObject(mesh=_mesh_fixture(), matrix_world=_matrix())
    depsgraph = object()

    ref = plugin.bridge().resource.mesh("preview.object", object=mesh_object, depsgraph=depsgraph, window_key="main")

    assert ref["kind"] == "mesh"
    assert mesh_object.depsgraph_seen is depsgraph
    assert mesh_object.to_mesh_count == 1
    assert mesh_object.clear_count == 1
    assert _mesh_meta(ref)["objectMatrix"] == [
        1.0,
        0.0,
        0.0,
        2.0,
        0.0,
        1.0,
        0.0,
        3.0,
        0.0,
        0.0,
        1.0,
        4.0,
        0.0,
        0.0,
        0.0,
        1.0,
    ]
    plugin.dispose()


def test_bridge_resource_mesh_rejects_invalid_sources(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _session, _ledger = _install_resource_session(monkeypatch, tmp_path)
    plugin = bind("plugin.mesh", root=tmp_path, client_key="client.mesh")

    with pytest.raises(WebOperationError) as missing_uv:
        plugin.bridge().resource.mesh("preview.no_uv", mesh=_mesh_fixture(uv=False), window_key="main")
    with pytest.raises(WebOperationError) as too_many_triangles:
        plugin.bridge().resource.mesh("preview.too_many", mesh=_mesh_fixture(), max_triangles=1, window_key="main")
    with pytest.raises(WebOperationError) as ambiguous:
        plugin.bridge().resource.mesh(
            "preview.ambiguous",
            object=_FakeObject(mesh=_mesh_fixture(), matrix_world=_matrix()),
            mesh=_mesh_fixture(),
            depsgraph=object(),
            window_key="main",
        )
    missing_uv_layers = _mesh_fixture()
    missing_uv_layers.uv_layers = cast(_FakeUvLayers, object())
    with pytest.raises(WebOperationError) as invalid_uv_layers:
        plugin.bridge().resource.mesh("preview.invalid_uv_layers", mesh=missing_uv_layers, window_key="main")
    with pytest.raises(WebOperationError) as invalid_triangle_indices:
        plugin.bridge().resource.mesh(
            "preview.invalid_triangle_indices",
            mesh=_mesh_fixture(triangle_loops=(0, 1, -1, 3, 4, 5)),
            window_key="main",
        )
    with pytest.raises(WebOperationError) as invalid_vertex_indices:
        plugin.bridge().resource.mesh(
            "preview.invalid_vertex_indices",
            mesh=_mesh_fixture(loop_vertices=(0, 1, -1, 0, 2, 3)),
            window_key="main",
        )

    assert missing_uv.value.kind is WebErrorKind.INVALID_INPUT
    assert too_many_triangles.value.kind is WebErrorKind.RESOURCE_EXHAUSTED
    assert ambiguous.value.kind is WebErrorKind.INVALID_INPUT
    assert invalid_uv_layers.value.kind is WebErrorKind.INVALID_INPUT
    assert invalid_triangle_indices.value.kind is WebErrorKind.INVALID_INPUT
    assert invalid_vertex_indices.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()


def test_bridge_resource_mesh_object_entry_clears_after_export_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _session, _ledger = _install_resource_session(monkeypatch, tmp_path)
    plugin = bind("plugin.mesh", root=tmp_path, client_key="client.mesh")
    mesh_object = _FakeObject(mesh=_mesh_fixture(uv=False), matrix_world=_matrix())

    with pytest.raises(WebOperationError) as exc:
        plugin.bridge().resource.mesh("preview.object_error", object=mesh_object, depsgraph=object(), window_key="main")

    assert exc.value.kind is WebErrorKind.INVALID_INPUT
    assert mesh_object.to_mesh_count == 1
    assert mesh_object.clear_count == 1
    plugin.dispose()


def test_bridge_resource_mesh_object_clear_failure_revokes_registered_resource(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    session, ledger = _install_resource_session(monkeypatch, tmp_path)
    plugin = bind("plugin.mesh", root=tmp_path, client_key="client.mesh")
    mesh_object = _FakeObject(mesh=_mesh_fixture(), matrix_world=_matrix(), clear_error=True)

    with pytest.raises(WebOperationError) as exc:
        plugin.bridge().resource.mesh("preview.clear_error", object=mesh_object, depsgraph=object(), window_key="main")

    assert exc.value.kind is WebErrorKind.INVALID_INPUT
    assert mesh_object.to_mesh_count == 1
    assert mesh_object.clear_count == 1
    assert ledger.current_ref(binding=binding_from_session(session), resource_id="preview.clear_error") is None
    assert tuple(ledger.data_dir.glob("*")) == ()
    plugin.dispose()


def test_float32_planar_writer_owns_mesh_metadata(tmp_path: Path) -> None:
    ledger = WebResourceLedger(cache_root=tmp_path / "resources", store={})
    binding = WebResourceBinding(
        plugin_id="plugin.mesh",
        client_key="client.mesh",
        window_key="main",
        session_id="session-mesh",
        document_id="document-mesh",
        surface_id="surface-main",
        browser_state_key="plugin/test",
    )

    def fill(target: object) -> None:
        writable = cast(_WriteTarget, target)
        writable[0] = 1.0

    with pytest.raises(WebSessionError) as exc:
        register_float32_planar_resource(
            Float32ResourceTarget(
                ledger=ledger,
                binding=binding,
                resource_id="preview.mesh",
            ),
            Float32PlanarPlan(
                metadata_key="meshMeta",
                metadata={"arrays": []},
                segments=(Float32PlanarSegment("position", 1, 1, fill),),
            ),
            policy=Float32ResourcePolicy(kind="mesh", mime="application/octet-stream"),
        )

    assert exc.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST

    with pytest.raises(WebSessionError) as top_level_exc:
        register_float32_planar_resource(
            Float32ResourceTarget(
                ledger=ledger,
                binding=binding,
                resource_id="preview.mesh",
            ),
            Float32PlanarPlan(
                metadata_key="meshMeta",
                metadata={},
                segments=(Float32PlanarSegment("position", 1, 1, fill),),
            ),
            policy=Float32ResourcePolicy(
                kind="mesh",
                mime="application/octet-stream",
                extra={"encoding": "float32-planar"},
            ),
        )

    assert top_level_exc.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST


def test_bridge_resource_mesh_rejects_removed_object_and_non_finite_matrix(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _session, _ledger = _install_resource_session(monkeypatch, tmp_path)
    plugin = bind("plugin.mesh", root=tmp_path, client_key="client.mesh")

    class RemovedObject:
        matrix_world = _matrix()

        def evaluated_get(self, depsgraph: object) -> object:
            del depsgraph
            raise ReferenceError("Object has been removed")

        def to_mesh(self) -> object:
            raise AssertionError("unreachable")

        def to_mesh_clear(self) -> None:
            raise AssertionError("unreachable")

    bad_matrix = (
        (1.0, 0.0, 0.0, float("nan")),
        (0.0, 1.0, 0.0, 3.0),
        (0.0, 0.0, 1.0, 4.0),
        (0.0, 0.0, 0.0, 1.0),
    )

    with pytest.raises(WebOperationError) as removed:
        plugin.bridge().resource.mesh("preview.removed", object=RemovedObject(), depsgraph=object(), window_key="main")
    with pytest.raises(WebOperationError) as invalid_matrix:
        plugin.bridge().resource.mesh(
            "preview.bad_matrix", mesh=_mesh_fixture(), object_matrix=bad_matrix, window_key="main"
        )

    assert removed.value.kind is WebErrorKind.INVALID_INPUT
    assert invalid_matrix.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()
