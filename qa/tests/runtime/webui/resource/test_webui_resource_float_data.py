from __future__ import annotations

import struct
from pathlib import Path
from typing import cast

import pytest

from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.runtime.webui.resource import (
    float32,
)
from nexus_web.runtime.webui.resource.ledger import (
    binding_from_session,
)
from qa.tests.runtime.webui.resource._webui_resource_fixtures import (
    _FailingForeachSource,
    _FakeDType,
    _FakeForeachSource,
    _FakeMemmap,
    _FlushFailingMemmap,
    _ledger,
    _session,
)


def test_float32_foreach_resource_writes_memmap_target_directly(tmp_path: Path) -> None:
    session = _session(plugin_id="plugin.resource_float32", client_key="client.resource_float32")
    binding = binding_from_session(session)
    ledger = _ledger(tmp_path)
    source = _FakeForeachSource((0.25, 0.5, 0.75, 1.0))
    targets: list[_FakeMemmap] = []

    def fake_memmap(path: Path, dtype: str, mode: str, shape: tuple[int, ...]) -> _FakeMemmap:
        assert dtype == "<f4"
        assert mode == "w+"
        target = _FakeMemmap(path, shape)
        targets.append(target)
        return target

    issue = float32.register_float32_foreach_resource(
        float32.Float32ResourceTarget(ledger=ledger, binding=binding, resource_id="image.float32"),
        float32.Float32ForeachPlan(source=source, attribute="pixels", value_count=4),
        memmap_factory=fake_memmap,
    )

    assert source.attributes == ["pixels"]
    assert targets[0]._mmap.closed
    assert issue.ref.kind == "float32"
    assert issue.ref.mime == "application/octet-stream"
    assert issue.ref.byte_length == 16
    assert issue.ref.extra["encoding"] == "float32"
    assert issue.ref.extra["byteOrder"] == "little"
    assert issue.ref.extra["valueCount"] == 4
    assert issue.data_path.read_bytes() == struct.pack("<4f", 0.25, 0.5, 0.75, 1.0)


def test_float32_foreach_resource_rejects_metadata_override_and_bad_memmap(tmp_path: Path) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_float32_invalid"))
    ledger = _ledger(tmp_path)
    source = _FakeForeachSource((1.0,))

    with pytest.raises(WebSessionError) as metadata:
        float32.register_float32_foreach_resource(
            float32.Float32ResourceTarget(
                ledger=ledger,
                binding=binding,
                resource_id="image.float32",
            ),
            float32.Float32ForeachPlan(source=source, attribute="pixels", value_count=1),
            policy=float32.Float32ResourcePolicy(
                kind="float32",
                mime="application/octet-stream",
                extra={"byteOrder": "big"},
            ),
        )

    assert metadata.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST

    def bad_memmap(path: Path, _dtype: str, _mode: str, shape: tuple[int, ...]) -> _FakeMemmap:
        return _FakeMemmap(path, shape, dtype=_FakeDType(byteorder=">"))

    with pytest.raises(WebSessionError) as byte_order:
        float32.register_float32_foreach_resource(
            float32.Float32ResourceTarget(ledger=ledger, binding=binding, resource_id="image.float32"),
            float32.Float32ForeachPlan(source=source, attribute="pixels", value_count=1),
            memmap_factory=bad_memmap,
        )

    assert byte_order.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST


def test_float32_foreach_resource_rejects_invalid_shape_inputs(tmp_path: Path) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_float32_invalid_shape"))
    ledger = _ledger(tmp_path)
    source = _FakeForeachSource((1.0,))

    with pytest.raises(WebSessionError) as attribute:
        float32.register_float32_foreach_resource(
            float32.Float32ResourceTarget(ledger=ledger, binding=binding, resource_id="image.float32"),
            float32.Float32ForeachPlan(source=source, attribute=cast(str, 123), value_count=1),
        )

    with pytest.raises(WebSessionError) as count:
        float32.register_float32_foreach_resource(
            float32.Float32ResourceTarget(ledger=ledger, binding=binding, resource_id="image.float32"),
            float32.Float32ForeachPlan(source=source, attribute="pixels", value_count=cast(int, 1.5)),
        )

    assert attribute.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST
    assert count.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST
    assert tuple(ledger.tmp_dir.glob("*")) == ()


def test_float32_foreach_resource_cleans_temp_file_when_writer_fails(tmp_path: Path) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_float32_cleanup"))
    ledger = _ledger(tmp_path)

    def fake_memmap(path: Path, _dtype: str, _mode: str, shape: tuple[int, ...]) -> _FakeMemmap:
        return _FakeMemmap(path, shape)

    with pytest.raises(RuntimeError, match="foreach_get failed"):
        float32.register_float32_foreach_resource(
            float32.Float32ResourceTarget(ledger=ledger, binding=binding, resource_id="image.float32"),
            float32.Float32ForeachPlan(
                source=_FailingForeachSource(),
                attribute="pixels",
                value_count=1,
            ),
            memmap_factory=fake_memmap,
        )

    assert tuple(ledger.tmp_dir.glob("*")) == ()
    assert tuple(ledger.data_dir.glob("*")) == ()


def test_float32_foreach_resource_closes_memmap_when_flush_fails(tmp_path: Path) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_float32_flush"))
    ledger = _ledger(tmp_path)
    targets: list[_FlushFailingMemmap] = []

    def failing_memmap(path: Path, _dtype: str, _mode: str, shape: tuple[int, ...]) -> _FlushFailingMemmap:
        target = _FlushFailingMemmap(path, shape)
        targets.append(target)
        return target

    with pytest.raises(OSError, match="flush failed"):
        float32.register_float32_foreach_resource(
            float32.Float32ResourceTarget(ledger=ledger, binding=binding, resource_id="image.float32"),
            float32.Float32ForeachPlan(
                source=_FakeForeachSource((1.0,)),
                attribute="pixels",
                value_count=1,
            ),
            memmap_factory=failing_memmap,
        )

    assert targets[0]._mmap.closed
    assert tuple(ledger.tmp_dir.glob("*")) == ()
    assert tuple(ledger.data_dir.glob("*")) == ()


def test_float32_foreach_resource_reports_missing_numpy(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    binding = binding_from_session(_session(plugin_id="plugin.resource_float32_no_numpy"))
    ledger = _ledger(tmp_path)

    def missing_numpy(_name: str) -> object:
        raise ModuleNotFoundError("No module named 'numpy'")

    monkeypatch.setattr(float32, "import_module", missing_numpy)

    with pytest.raises(WebSessionError) as exc:
        float32.register_float32_foreach_resource(
            float32.Float32ResourceTarget(ledger=ledger, binding=binding, resource_id="image.float32"),
            float32.Float32ForeachPlan(
                source=_FakeForeachSource((1.0,)),
                attribute="pixels",
                value_count=1,
            ),
        )

    assert exc.value.code is WebSessionErrorCode.INVALID_SESSION_REQUEST
    assert tuple(ledger.tmp_dir.glob("*")) == ()
