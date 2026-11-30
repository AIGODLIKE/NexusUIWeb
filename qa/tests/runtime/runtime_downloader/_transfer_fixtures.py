from __future__ import annotations

__all__ = [
    "_artifact",
    "_hooks",
    "_identity",
    "_manifest_text",
    "_script",
    "_ScriptedHTTPServer",
    "_server_url",
    "_write_breakpoint_metadata",
    "http_server",
]

import hashlib
import http.server
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from typing_extensions import override

from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime_downloader import model
from nexus_web.runtime_downloader.transfer import (
    RemoteArtifact,
    TransferHooks,
)


def _identity() -> model.RuntimeCompatibilityIdentity:
    return model.RuntimeCompatibilityIdentity(
        platform="macos",
        arch="arm64",
        cef_version="cef-1",
        chromium_version="chr-1",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=1,
    )


def _artifact(
    *,
    artifact_id: str = "nexus-runtime-macos-arm64-0.1.0",
    url: str = "https://packages.test/runtime.zip",
    size: int = 64,
    sha256: str | None = None,
    nexus_web_ui_version: str = "0.1.0",
    runtime_revision: int = 1,
    platform: str = "macos",
    arch: str = "arm64",
) -> RemoteArtifact:
    return RemoteArtifact(
        artifact_id=artifact_id,
        platform=platform,
        arch=arch,
        cef_version="cef-1",
        chromium_version="chr-1",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=1,
        runtime_revision=runtime_revision,
        nexus_web_ui_version=nexus_web_ui_version,
        url=url,
        size_bytes=size,
        unpacked_size_bytes=size * 2,
        sha256=sha256 or hashlib.sha256(b"x" * size).hexdigest(),
    )


def _manifest_text(*packages: RemoteArtifact, schema_version: int = 2) -> str:
    return json.dumps(
        {
            "schema_version": schema_version,
            "packages": [
                {
                    "artifact_id": package.artifact_id,
                    "platform": package.platform,
                    "arch": package.arch,
                    "cef_version": package.cef_version,
                    "chromium_version": package.chromium_version,
                    "web_protocol": package.web_protocol,
                    "bridge_abi": package.bridge_abi,
                    **({} if schema_version == 1 else {"runtime_revision": package.runtime_revision}),
                    "nexus_web_ui_version": package.nexus_web_ui_version,
                    "url": package.url,
                    "size_bytes": package.size_bytes,
                    "unpacked_size_bytes": package.unpacked_size_bytes,
                    "sha256": package.sha256,
                }
                for package in packages
            ],
        }
    )


def _hooks() -> TransferHooks:
    return TransferHooks(
        check_control=lambda stage: None,
        report_stage=lambda stage: None,
        report_progress=lambda downloaded, total, speed: None,
        report_lock_wait=lambda: None,
        sleep=lambda seconds: None,
        monotonic=time.monotonic,
    )


def _write_breakpoint_metadata(
    path: Path,
    *,
    artifact: RemoteArtifact,
    source_key: str,
    downloaded_bytes: int,
    etag: str | None = None,
    last_modified: str | None = None,
    sha256: str | None = None,
) -> None:
    path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "artifact_id": artifact.artifact_id,
                "url": artifact.url,
                "sha256": artifact.sha256 if sha256 is None else sha256,
                "size_bytes": artifact.size_bytes,
                "downloaded_bytes": downloaded_bytes,
                "etag": etag,
                "last_modified": last_modified,
                "source_key": source_key,
                "platform": artifact.platform,
                "arch": artifact.arch,
                "cef_version": artifact.cef_version,
                "chromium_version": artifact.chromium_version,
                "web_protocol": artifact.web_protocol,
                "bridge_abi": artifact.bridge_abi,
                "runtime_revision": artifact.runtime_revision,
                "nexus_web_ui_version": artifact.nexus_web_ui_version,
            }
        ),
        encoding="utf-8",
    )


class _Script:
    def __init__(self) -> None:
        self.body = b""
        self.etag: str | None = None
        self.last_modified: str | None = None
        self.honor_range = True
        self.statuses: list[int] = []
        self.close_after: int | None = None
        self.content_length_override: int | None = None
        self.content_range_override: str | None = None
        self.omit_content_length = False
        self.content_encoding: str | None = None
        self.extra_bytes = 0
        self.redirect_to: str | None = None
        self.manifest_text: str | None = None
        self.throttle_seconds = 0.0
        self.requests: list[dict[str, str]] = []


class _ScriptedHTTPServer(http.server.ThreadingHTTPServer):
    script: _Script


class _Handler(http.server.BaseHTTPRequestHandler):
    @property
    def _script(self) -> _Script:
        server = self.server
        assert isinstance(server, _ScriptedHTTPServer)
        return server.script

    @override
    def log_message(self, format: str, *args: object) -> None:
        pass

    def _write(self, payload: bytes) -> bool:
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            self.close_connection = True
            return False
        return True

    def do_GET(self) -> None:
        script = self._script
        script.requests.append(dict(self.headers.items()))
        if script.redirect_to is not None:
            self.send_response(302)
            self.send_header("Location", script.redirect_to)
            self.end_headers()
            return
        if script.statuses:
            status = script.statuses.pop(0)
            if status != 200:
                self.send_response(status)
                self.end_headers()
                return
        if script.manifest_text is not None and self.path.startswith("/manifest"):
            body = script.manifest_text.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self._write(body)
            return
        body = script.body
        range_header = self.headers.get("Range")
        start = 0
        status = 200
        content_range: str | None = None
        if range_header and script.honor_range and range_header.startswith("bytes="):
            start = int(range_header.removeprefix("bytes=").removesuffix("-"))
            if start >= len(body):
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{len(body)}")
                self.end_headers()
                return
            status = 206
            content_range = f"bytes {start}-{len(body) - 1}/{len(body)}"
        elif range_header and not script.honor_range:
            start = 0
        payload = body[start:]
        self.send_response(status)
        if content_range is not None:
            self.send_header("Content-Range", script.content_range_override or content_range)
        declared = script.content_length_override if script.content_length_override is not None else len(payload)
        if not script.omit_content_length:
            self.send_header("Content-Length", str(declared + script.extra_bytes))
        if script.etag is not None:
            self.send_header("ETag", script.etag)
        if script.last_modified is not None:
            self.send_header("Last-Modified", script.last_modified)
        if script.content_encoding is not None:
            self.send_header("Content-Encoding", script.content_encoding)
        self.end_headers()
        remaining = payload
        if script.close_after is not None:
            self._write(remaining[: script.close_after])
            self.close_connection = True
            return
        for index in range(0, len(remaining), 4096):
            if script.throttle_seconds:
                time.sleep(script.throttle_seconds)
            if not self._write(remaining[index : index + 4096]):
                return
        if script.extra_bytes:
            self._write(b"y" * script.extra_bytes)


@pytest.fixture
def http_server() -> Iterator[_ScriptedHTTPServer]:
    server = _ScriptedHTTPServer(("127.0.0.1", 0), _Handler)
    server.script = _Script()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _server_url(server: http.server.HTTPServer, path: str) -> str:
    port = server.server_address[1]
    return f"http://127.0.0.1:{port}{path}"


def _script(server: _ScriptedHTTPServer) -> _Script:
    return server.script
