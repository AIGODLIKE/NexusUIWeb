from __future__ import annotations

import struct
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from nexus_web import (
    WebErrorKind,
    WebJSONValue,
    WebOperationError,
    WebResourceFileKind,
    WebStateContext,
    WebStateQuery,
    bind,
)
from nexus_web.contracts.session import WebSessionInfo
from nexus_web.host import (
    get_web_window_registry,
    plan_web_window_session,
)
from nexus_web.runtime.webui.resource.float32 import Float32ForeachPlan, Float32ResourcePolicy, Float32ResourceTarget
from nexus_web.runtime.webui.resource.ledger import binding_from_session
from nexus_web.runtime.webui.resource.types import WebResourceIssue
from nexus_web.runtime.webui.state.provider_context import StateProviderContext, bind_state_provider_context
from qa.tests._image_fixtures import _png_bytes
from qa.tests.contracts._app_fixtures import (
    _FakeBlenderImage,
    _FakeImage,
    _FakePixels,
    _hdr_bytes,
    _install_resource_session,
    _session_from_request,
    _use_web_app_state,
)
from qa.tests.contracts._contract_fixtures import _window_spec, _write_page


def test_bridge_resource_image_registers_public_bytes_ref(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    session, ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource",
        client_key="client.bridge_resource",
    )
    plugin = bind("plugin.app.bridge_resource", root=tmp_path, client_key="client.bridge_resource")
    bridge = plugin.bridge()
    png = _png_bytes()

    ref = bridge.resource.image(
        "preview",
        mime="image/png",
        data=memoryview(png),
        window_key="main",
    )

    assert ref == {
        "resourceId": "preview",
        "kind": "image",
        "mime": "image/png",
        "byteLength": len(png),
        "revision": 1,
    }
    assert bridge.resource.ref("preview", window_key="main") == ref
    record_ref = ledger.current_ref(binding=binding_from_session(session), resource_id="preview")
    assert record_ref is not None
    assert record_ref.revision == 1
    assert tuple(ledger.data_dir.glob("*"))[0].read_bytes() == png
    plugin.dispose()


def test_bridge_resource_image_path_registers_validated_snapshot_ref(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    session, ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_path",
        client_key="client.bridge_resource_path",
    )
    plugin = bind("plugin.app.bridge_resource_path", root=tmp_path, client_key="client.bridge_resource_path")
    first_png = _png_bytes(width=2, height=1)
    second_png = _png_bytes(width=1, height=1)
    image_path = tmp_path / "preview.png"
    image_path.write_bytes(first_png)

    first = plugin.bridge().resource.image("preview.path", path=image_path, window_key="main")
    image_path.write_bytes(second_png)
    second = plugin.bridge().resource.image("preview.path", path=image_path, window_key="main")

    assert first["kind"] == "image"
    assert first["mime"] == "image/png"
    assert first["byteLength"] == len(first_png)
    assert first["width"] == 2
    assert first["height"] == 1
    assert first["revision"] == 1
    assert second["revision"] == 2
    assert second["byteLength"] == len(second_png)
    assert second["width"] == 1
    assert second["height"] == 1
    record_ref = ledger.current_ref(binding=binding_from_session(session), resource_id="preview.path")
    assert record_ref is not None
    assert record_ref.revision == 2
    assert record_ref.byte_length == len(second_png)
    stored_payloads = sorted(path.read_bytes() for path in ledger.data_dir.glob("*"))
    assert stored_payloads == [second_png]
    plugin.dispose()


def test_bridge_resource_image_rejects_path_change_during_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, _ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_path_race",
        client_key="client.bridge_resource_path_race",
    )
    plugin = bind("plugin.app.bridge_resource_path_race", root=tmp_path, client_key="client.bridge_resource_path_race")
    image_path = tmp_path / "preview.png"
    image_path.write_bytes(_png_bytes(width=2, height=1))

    def copy_changed(_source: str | Path, destination: str | Path) -> None:
        Path(destination).write_bytes(_png_bytes(width=1, height=1))

    monkeypatch.setattr("nexus_web.runtime.webui.resource.image_file.shutil.copyfile", copy_changed)

    with pytest.raises(WebOperationError) as exc:
        plugin.bridge().resource.image("preview.path", path=image_path, window_key="main")

    assert exc.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()


def test_bridge_resource_image_uses_original_file_before_export(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_image_file",
        client_key="client.bridge_resource_image_file",
    )
    plugin = bind(
        "plugin.app.bridge_resource_image_file",
        root=tmp_path,
        client_key="client.bridge_resource_image_file",
    )
    original_png = _png_bytes(width=2, height=1)
    export_png = _png_bytes(width=1, height=1)
    image_path = tmp_path / "original.png"
    image_path.write_bytes(original_png)
    image = _FakeBlenderImage(
        size=(1, 1),
        pixels=_FakePixels((0.0, 0.0, 0.0, 1.0)),
        filepath=str(image_path),
        export_bytes=export_png,
    )

    ref = plugin.bridge().resource.image("preview.image", image=image, window_key="main")

    assert ref["mime"] == "image/png"
    assert ref["byteLength"] == len(original_png)
    assert ref["width"] == 2
    assert ref["height"] == 1
    assert ref["colorSpace"] == "sRGB"
    assert ref["publishSource"] == "original"
    assert tuple(ledger.data_dir.glob("*"))[0].read_bytes() == original_png
    plugin.dispose()


def test_bridge_resource_image_uses_registered_adapter_for_relative_source_path(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    from nexus_web.runtime.webui.resource.image_adapter import (
        WebResourceImageAdapter,
        resource_image_adapter,
        set_resource_image_adapter,
    )

    previous_adapter = resource_image_adapter()
    request.addfinalizer(lambda: set_resource_image_adapter(previous_adapter))
    _use_web_app_state(monkeypatch, request)
    _session, ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_image_adapter",
        client_key="client.bridge_resource_image_adapter",
    )
    plugin = bind(
        "plugin.app.bridge_resource_image_adapter",
        root=tmp_path,
        client_key="client.bridge_resource_image_adapter",
    )
    original_png = _png_bytes(width=2, height=1)
    export_png = _png_bytes(width=1, height=1)
    image_path = tmp_path / "original.png"
    image_path.write_bytes(original_png)
    image = _FakeBlenderImage(
        size=(1, 1),
        pixels=_FakePixels((0.0, 0.0, 0.0, 1.0)),
        filepath="//original.png",
        export_bytes=export_png,
    )

    def resolve_path(candidate: object) -> Path | None:
        return image_path if candidate is image else None

    def export_png_adapter(_candidate: object, _path: Path) -> None:
        raise AssertionError("original file should be used before export")

    set_resource_image_adapter(WebResourceImageAdapter(resolve_path=resolve_path, export_png=export_png_adapter))

    ref = plugin.bridge().resource.image("preview.image", image=image, window_key="main")

    assert ref["byteLength"] == len(original_png)
    assert ref["width"] == 2
    assert ref["height"] == 1
    assert ref["publishSource"] == "original"
    assert tuple(ledger.data_dir.glob("*"))[0].read_bytes() == original_png
    plugin.dispose()


def test_bridge_resource_image_exports_blender_image_when_original_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_image_export",
        client_key="client.bridge_resource_image_export",
    )
    plugin = bind(
        "plugin.app.bridge_resource_image_export",
        root=tmp_path,
        client_key="client.bridge_resource_image_export",
    )
    export_png = _png_bytes(width=3, height=1)
    image = _FakeBlenderImage(
        size=(3, 1),
        pixels=_FakePixels((0.0, 0.0, 0.0, 1.0) * 3),
        export_bytes=export_png,
    )

    ref = plugin.bridge().resource.image("preview.export", image=image, window_key="main")

    assert ref["mime"] == "image/png"
    assert ref["byteLength"] == len(export_png)
    assert ref["width"] == 3
    assert ref["height"] == 1
    assert ref["publishSource"] == "export"
    assert "originalSourceError" not in ref
    assert tuple(ledger.data_dir.glob("*"))[0].read_bytes() == export_png
    plugin.dispose()


def test_bridge_resource_image_records_original_file_fallback_reason(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_image_original_error",
        client_key="client.bridge_resource_image_original_error",
    )
    plugin = bind(
        "plugin.app.bridge_resource_image_original_error",
        root=tmp_path,
        client_key="client.bridge_resource_image_original_error",
    )
    image_path = tmp_path / "broken.png"
    image_path.write_bytes(b"not a png")
    export_png = _png_bytes(width=2, height=1)
    image = _FakeBlenderImage(
        size=(2, 1),
        pixels=_FakePixels((0.0, 0.0, 0.0, 1.0) * 2),
        filepath=str(image_path),
        export_bytes=export_png,
    )

    ref = plugin.bridge().resource.image("preview.fallback_reason", image=image, window_key="main")

    assert ref["publishSource"] == "export"
    assert ref["originalSourceError"] == "invalid_session_request"
    assert tuple(ledger.data_dir.glob("*"))[0].read_bytes() == export_png
    plugin.dispose()


def test_bridge_resource_image_enforces_hdr_contract(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, _ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_hdr",
        client_key="client.bridge_resource_hdr",
    )
    plugin = bind("plugin.app.bridge_resource_hdr", root=tmp_path, client_key="client.bridge_resource_hdr")
    hdr_path = tmp_path / "studio.hdr"
    hdr_path.write_bytes(_hdr_bytes(width=4, height=2))

    ref = plugin.bridge().resource.image(
        "preview.hdr",
        path=hdr_path,
        mime="image/vnd.radiance",
        window_key="main",
    )

    assert ref["kind"] == "image"
    assert ref["mime"] == "image/vnd.radiance"
    assert ref["width"] == 4
    assert ref["height"] == 2
    alias_ref = plugin.bridge().resource.image(
        "preview.hdr_alias",
        mime="image/hdr",
        data=_hdr_bytes(width=1, height=1),
        window_key="main",
    )
    assert alias_ref["mime"] == "image/vnd.radiance"
    with pytest.raises(WebOperationError) as exc:
        plugin.bridge().resource.image("preview.bad_hdr", mime="image/vnd.radiance", data=b"not hdr", window_key="main")
    assert exc.value.kind is WebErrorKind.INVALID_INPUT
    with pytest.raises(WebOperationError) as prefixed_exc:
        plugin.bridge().resource.image(
            "preview.prefixed_hdr",
            mime="image/vnd.radiance",
            data=b"#?RADIANCE_BAD\n",
            window_key="main",
        )
    assert prefixed_exc.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()


def test_bridge_resource_image_data_rejects_mismatched_mime_and_header(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, _ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_image_data_header",
        client_key="client.bridge_resource_image_data_header",
    )
    plugin = bind(
        "plugin.app.bridge_resource_image_data_header",
        root=tmp_path,
        client_key="client.bridge_resource_image_data_header",
    )

    for mime, payload in (("image/png", b"not png"), ("image/jpeg", _png_bytes()), ("image/webp", b"not webp")):
        with pytest.raises(WebOperationError) as exc:
            plugin.bridge().resource.image("preview.bad_data", mime=mime, data=payload, window_key="main")
        assert exc.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()


def test_bridge_resource_image_budget_errors_map_to_public_resource_exhausted(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, _ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_budget",
        client_key="client.bridge_resource_budget",
    )
    plugin = bind("plugin.app.bridge_resource_budget", root=tmp_path, client_key="client.bridge_resource_budget")
    image_path = tmp_path / "too-large.png"
    image_path.write_bytes(_png_bytes())
    monkeypatch.setattr("nexus_web.runtime.webui.resource.ledger.RESOURCE_MAX_BYTES", 1)

    with pytest.raises(WebOperationError) as exc:
        plugin.bridge().resource.image("preview.too_large", path=image_path, window_key="main")

    assert exc.value.kind is WebErrorKind.RESOURCE_EXHAUSTED
    plugin.dispose()


def test_bridge_resource_file_registers_snapshot_and_revision(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_file",
        client_key="client.bridge_resource_file",
    )
    plugin = bind("plugin.app.bridge_resource_file", root=tmp_path, client_key="client.bridge_resource_file")
    source_path = tmp_path / "large.txt"
    source_path.write_bytes(b"alpha")

    first = plugin.bridge().resource.file(
        "asset.large_text",
        path=source_path,
        mime="text/plain",
        kind="text",
        window_key="main",
    )
    data_paths = tuple(ledger.data_dir.glob("*"))
    assert len(data_paths) == 1
    assert data_paths[0].read_bytes() == b"alpha"

    source_path.write_bytes(b"bravo")
    assert data_paths[0].read_bytes() == b"alpha"
    second = plugin.bridge().resource.file(
        "asset.large_text",
        path=source_path,
        mime="text/plain",
        kind="text",
        window_key="main",
    )

    assert first["kind"] == "text"
    assert first["mime"] == "text/plain"
    assert first["byteLength"] == 5
    assert first["revision"] == 1
    assert second["revision"] == 2
    assert tuple(path.read_bytes() for path in ledger.data_dir.glob("*")) == (b"bravo",)
    plugin.dispose()


def test_bridge_resource_bytes_registers_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_bytes",
        client_key="client.bridge_resource_bytes",
    )
    plugin = bind("plugin.app.bridge_resource_bytes", root=tmp_path, client_key="client.bridge_resource_bytes")
    payload = bytearray(b"\x01\x02\x03")

    ref = plugin.bridge().resource.bytes(
        "asset.binary",
        data=payload,
        mime="application/octet-stream",
        window_key="main",
    )
    payload[:] = b"\xff\xff\xff"

    assert ref["resourceId"] == "asset.binary"
    assert ref["kind"] == "binary"
    assert ref["mime"] == "application/octet-stream"
    assert ref["byteLength"] == 3
    assert tuple(path.read_bytes() for path in ledger.data_dir.glob("*")) == (b"\x01\x02\x03",)
    plugin.dispose()


def test_bridge_resource_file_bytes_reject_invalid_public_inputs(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, _ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_file_invalid",
        client_key="client.bridge_resource_file_invalid",
    )
    plugin = bind(
        "plugin.app.bridge_resource_file_invalid",
        root=tmp_path,
        client_key="client.bridge_resource_file_invalid",
    )
    bridge = plugin.bridge()
    text_path = tmp_path / "asset.txt"
    text_path.write_text("hello", encoding="utf-8")
    empty_path = tmp_path / "empty.bin"
    empty_path.write_bytes(b"")
    image_path = tmp_path / "asset.png"
    image_path.write_bytes(_png_bytes())
    svg_path = tmp_path / "asset.svg"
    svg_path.write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
    invalid_calls: tuple[Callable[[], object], ...] = (
        lambda: bridge.resource.file(
            "bad.kind", path=text_path, mime="text/plain", kind=cast(WebResourceFileKind, "json")
        ),
        lambda: bridge.resource.bytes(
            "bad.bytes_kind",
            data=b"hello",
            mime="application/octet-stream",
            kind=cast(WebResourceFileKind, "bytes"),
        ),
        lambda: bridge.resource.file("bad.mime", path=text_path, mime=cast(str, None)),
        lambda: bridge.resource.bytes("bad.bytes_mime", data=b"hello", mime=""),
        lambda: bridge.resource.bytes("bad.image_mime", data=_png_bytes(), mime="image/png"),
        lambda: bridge.resource.bytes("bad.image_payload", data=_png_bytes(), mime="application/octet-stream"),
        lambda: bridge.resource.file("bad.image_path", path=image_path, mime="application/octet-stream"),
        lambda: bridge.resource.file("bad.empty_path", path=empty_path, mime="application/octet-stream"),
        lambda: bridge.resource.bytes(
            "bad.data",
            data=cast(bytes | bytearray | memoryview, "not bytes"),
            mime="application/octet-stream",
        ),
    )

    for call in invalid_calls:
        with pytest.raises(WebOperationError) as exc:
            call()
        assert exc.value.kind is WebErrorKind.INVALID_INPUT
    svg_ref = bridge.resource.file("raw.svg_path", path=svg_path, mime="image/svg+xml", kind="text")
    svg_bytes_ref = bridge.resource.bytes("raw.svg_payload", data=b"<svg></svg>", mime="image/svg+xml", kind="text")
    exr_path = tmp_path / "asset.exr"
    exr_path.write_bytes(b"\x76\x2f\x31\x01raw")
    exr_ref = bridge.resource.file("raw.exr_path", path=exr_path, mime="image/x-exr")
    assert svg_ref["kind"] == "text"
    assert svg_bytes_ref["kind"] == "text"
    assert exr_ref["kind"] == "binary"
    plugin.dispose()


def test_bridge_resource_file_rejects_image_replacement_during_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, _ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_file_race",
        client_key="client.bridge_resource_file_race",
    )
    plugin = bind(
        "plugin.app.bridge_resource_file_race",
        root=tmp_path,
        client_key="client.bridge_resource_file_race",
    )
    image_payload = _png_bytes()
    text_path = tmp_path / "asset.bin"
    text_path.write_bytes(b"x" * len(image_payload))

    def copy_image(source: object, destination: str | Path) -> str | Path:
        del source
        Path(destination).write_bytes(image_payload)
        return destination

    monkeypatch.setattr("nexus_web.runtime.webui.resource.file.shutil.copyfile", copy_image)

    with pytest.raises(WebOperationError) as exc:
        plugin.bridge().resource.file(
            "asset.raced",
            path=text_path,
            mime="application/octet-stream",
            window_key="main",
        )

    assert exc.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()


def test_bridge_resource_file_bytes_budget_errors_map_to_public_resource_exhausted(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, _ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_file_budget",
        client_key="client.bridge_resource_file_budget",
    )
    plugin = bind(
        "plugin.app.bridge_resource_file_budget",
        root=tmp_path,
        client_key="client.bridge_resource_file_budget",
    )
    text_path = tmp_path / "too-large.txt"
    text_path.write_bytes(b"abc")
    monkeypatch.setattr("nexus_web.runtime.webui.resource.ledger.RESOURCE_MAX_BYTES", 1)

    with pytest.raises(WebOperationError) as file_exc:
        plugin.bridge().resource.file("asset.too_large", path=text_path, mime="text/plain", window_key="main")
    with pytest.raises(WebOperationError) as bytes_exc:
        plugin.bridge().resource.bytes(
            "asset.too_large_bytes",
            data=b"abc",
            mime="application/octet-stream",
            window_key="main",
        )

    assert file_exc.value.kind is WebErrorKind.RESOURCE_EXHAUSTED
    assert bytes_exc.value.kind is WebErrorKind.RESOURCE_EXHAUSTED
    plugin.dispose()


def test_bridge_resource_rejects_invalid_public_image_inputs(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, _ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_invalid",
        client_key="client.bridge_resource_invalid",
    )
    plugin = bind("plugin.app.bridge_resource_invalid", root=tmp_path, client_key="client.bridge_resource_invalid")
    bridge = plugin.bridge()
    image = _FakeImage(size=(1, 1), pixels=_FakePixels((0.0, 0.0, 0.0, 1.0)))
    image_path = tmp_path / "preview.png"
    image_path.write_bytes(_png_bytes())
    invalid_calls: tuple[Callable[[], object], ...] = (
        lambda: bridge.resource.image("missing", mime="image/png", window_key="main"),
        lambda: bridge.resource.image("both", mime="image/png", data=b"png", source=image, window_key="main"),
        lambda: bridge.resource.image("path_image", path=image_path, image=image, window_key="main"),
        lambda: bridge.resource.image("path_rgba", path=image_path, format="rgba32f", window_key="main"),
        lambda: bridge.resource.image("image_mime", mime=cast(str, None), image=image, window_key="main"),
        lambda: bridge.resource.image("image_jpeg", mime="image/jpeg", image=image, window_key="main"),
        lambda: bridge.resource.image(
            "ttl", mime="image/png", data=_png_bytes(), window_key="main", ttl_seconds=cast(float, True)
        ),
        lambda: bridge.resource.image("mime", mime=cast(str, None), data=b"png", window_key="main"),
    )

    for call in invalid_calls:
        with pytest.raises(WebOperationError) as exc:
            call()
        assert exc.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()


def test_bridge_resource_uses_state_provider_document_context(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    session, ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_state",
        client_key="client.bridge_resource_state",
    )
    plugin = bind("plugin.app.bridge_resource_state", root=tmp_path, client_key="client.bridge_resource_state")
    bridge = plugin.bridge()

    def provider(query: WebStateQuery, context: WebStateContext) -> WebJSONValue:
        del query, context
        return {
            "item": {
                "resourceRef": bridge.resource.image(
                    "state.preview",
                    mime="image/png",
                    data=_png_bytes(),
                )
            }
        }

    bridge.state(
        "plugin.preview",
        provider,
        fields={"resourceRef": {"type": "object"}},
        default_fields=("resourceRef",),
    )

    from nexus_web.runtime.webui.state.registry import get_state_snapshot

    snapshot = get_state_snapshot(
        "plugin.preview",
        None,
        plugin_id=session.plugin_id,
        client_key=session.client_key,
        origin="local",
        window_key="main",
        provider_context=StateProviderContext(
            plugin_id=session.plugin_id,
            client_key=session.client_key,
            window_key="main",
            session_id=session.session_id,
            surface_id=session.surface_id,
            document_id=session.document_id or "",
            connection_epoch=session.connection_epoch,
        ),
    )

    item = cast(dict[str, WebJSONValue], snapshot.snapshot["item"])
    ref = cast(dict[str, WebJSONValue], item["resourceRef"])
    assert ref["resourceId"] == "state.preview"
    assert ref["revision"] == 1
    assert ledger.current_ref(binding=binding_from_session(session), resource_id="state.preview") is not None
    plugin.dispose()


def test_bridge_resource_rejects_cross_window_key_inside_state_provider(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    session, _ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_state_window",
        client_key="client.bridge_resource_state_window",
    )
    plugin = bind(
        "plugin.app.bridge_resource_state_window",
        root=tmp_path,
        client_key="client.bridge_resource_state_window",
    )
    bridge = plugin.bridge()

    with bind_state_provider_context(
        StateProviderContext(
            plugin_id=session.plugin_id,
            client_key=session.client_key,
            window_key="main",
            session_id=session.session_id,
            surface_id=session.surface_id,
            document_id=session.document_id or "",
            connection_epoch=session.connection_epoch,
        )
    ):
        with pytest.raises(WebOperationError) as exc:
            bridge.resource.image("state.preview", mime="image/png", data=_png_bytes(), window_key="other")

    assert exc.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()


def test_bridge_resource_rgba32f_registers_direct_float_image(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _session, ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_float",
        client_key="client.bridge_resource_float",
    )
    plugin = bind("plugin.app.bridge_resource_float", root=tmp_path, client_key="client.bridge_resource_float")
    image = _FakeImage(size=(1, 2), pixels=_FakePixels((0.0, 0.25, 0.5, 1.0, 1.0, 0.5, 0.25, 0.0)))

    def register_float32(
        target: Float32ResourceTarget,
        plan: Float32ForeachPlan,
        *,
        policy: Float32ResourcePolicy,
    ) -> WebResourceIssue:
        values = [0.0] * plan.value_count

        class _Target:
            def __setitem__(self, index: int, value: float) -> None:
                values[index] = value

        cast(Callable[[str, object], None], plan.source.foreach_get)(plan.attribute, _Target())
        return target.ledger.register_bytes(
            binding=target.binding,
            resource_id=target.resource_id,
            kind=policy.kind,
            mime=policy.mime,
            data=struct.pack("<" + "f" * plan.value_count, *values),
            ttl_seconds=policy.ttl_seconds,
            extra=dict(policy.extra or {}),
        )

    monkeypatch.setattr(
        "nexus_web.runtime.webui.resource.public.register_float32_foreach_resource",
        register_float32,
    )

    bridge = plugin.bridge()
    ref = bridge.resource.image("preview.float.source", source=image, format="rgba32f", window_key="main")
    image_ref = bridge.resource.image("preview.float.image", image=image, format="rgba32f", window_key="main")

    assert ref["kind"] == "image"
    assert ref["mime"] == "application/octet-stream"
    assert ref["byteLength"] == 32
    assert ref["format"] == "rgba32f"
    assert ref["width"] == 1
    assert ref["height"] == 2
    assert ref["channels"] == 4
    assert image_ref["format"] == "rgba32f"
    assert image_ref["width"] == 1
    assert image_ref["height"] == 2
    expected = struct.pack(
        "<8f",
        0.0,
        0.25,
        0.5,
        1.0,
        1.0,
        0.5,
        0.25,
        0.0,
    )
    assert sorted(path.read_bytes() for path in ledger.data_dir.glob("*")) == [expected, expected]
    plugin.dispose()


def test_bridge_resource_requires_window_key_for_multiple_active_windows(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    _use_web_app_state(monkeypatch, request)
    main_session, _ledger = _install_resource_session(
        monkeypatch,
        tmp_path,
        plugin_id="plugin.app.bridge_resource_multi",
        client_key="client.bridge_resource_multi",
        window_key="main",
        session_id="session-resource-main",
    )
    _write_page(tmp_path, "other.html")
    plan = plan_web_window_session(
        plugin_id="plugin.app.bridge_resource_multi",
        client_key="client.bridge_resource_multi",
        window_key="other",
        spec=_window_spec("other.html"),
        default_root=tmp_path,
    )
    get_web_window_registry().register(plan.record)
    get_web_window_registry().bind_session(
        plugin_id="plugin.app.bridge_resource_multi",
        window_key="other",
        session_id="session-resource-other",
        surface_id="surface-other",
    )
    other_session = _session_from_request(
        plan.session_request,
        session_id="session-resource-other",
        document_id="document-resource-other",
    )

    def get_session(candidate: str) -> WebSessionInfo | None:
        sessions = {main_session.session_id: main_session, other_session.session_id: other_session}
        return sessions.get(candidate)

    def list_active_sessions() -> tuple[WebSessionInfo, ...]:
        return (main_session, other_session)

    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.get_session", get_session)
    monkeypatch.setattr("nexus_web.runtime.gateway.sessions.list_active_sessions", list_active_sessions)
    plugin = bind("plugin.app.bridge_resource_multi", root=tmp_path, client_key="client.bridge_resource_multi")

    with pytest.raises(WebOperationError) as exc:
        plugin.bridge().resource.image("preview", mime="image/png", data=_png_bytes())

    assert exc.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()
