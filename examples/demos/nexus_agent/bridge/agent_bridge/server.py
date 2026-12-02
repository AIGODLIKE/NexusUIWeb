from __future__ import annotations

import asyncio
import errno
import json
import os
import re
import secrets
import shutil
import signal
import socket
import sys
import tempfile
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web

from .credentials import CredentialStoreError, delete_api_key, read_api_key, replace_api_key
from .local_paths import (
    BRIDGE_PORT_BUSY_EXIT_CODE,
    BRIDGE_READY_LINE,
    SESSION_TOKEN_ENV,
    SESSION_TOKEN_HEADER,
    nexus_agent_local_paths,
)

if TYPE_CHECKING:
    from mcp import ClientSession

HOST = "127.0.0.1"
PORT = 37621
_LEGACY_OPAQUE_WEB_ORIGIN = "null"
# The bridge environment deliberately does not install the framework package,
# so mirror only its strict, protocol-level local-origin shape here.
_NEXUS_LOCALHOST_WEB_ORIGIN_RE = re.compile(r"^http://local-[0-9a-f]{32}\.[0-9a-f]{32}\.localhost$")
DEFAULT_BLENDER_BRIDGE_HOST = "127.0.0.1"
DEFAULT_BLENDER_BRIDGE_PORT = 9876
BLENDER_BRIDGE_PROBE_TIMEOUT_SECONDS = 0.025
MAX_TOOL_STEPS = 4
_ONLINE_ACCESS = os.environ.get("NEXUS_AGENT_ONLINE_ACCESS") == "1"
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_SESSION_TOKEN = os.environ.pop(SESSION_TOKEN_ENV, "")

# Writable configuration lives outside the demo source tree. The
# Blender MCP checkout has no in-repo default; the demo launcher points to it
# through NEXUS_AGENT_BLENDER_MCP_DIR, and a missing directory degrades to
# plain chat with an explicit notice instead of failing.
DEFAULT_CONFIG_PATH = nexus_agent_local_paths().agent_config_path

ALLOWED_BLENDER_TOOLS = {
    "execute_blender_code",
    "get_objects_summary",
    "get_object_detail_summary",
    "get_blendfile_summary_datablocks",
    "get_blendfile_summary_missing_files",
    "get_blendfile_summary_of_linked_libraries",
    "get_blendfile_summary_path_info",
    "get_blendfile_summary_usage_guess",
    "get_python_api_docs",
    "search_api_docs",
    "search_manual_docs",
    "jump_to_view3d_object_by_name",
    "jump_to_view3d_object_data_by_name",
    "jump_to_tab_by_name",
    "jump_to_tab_by_space_type",
}

SYSTEM_PROMPT_ZH = """你是 Nexus Agent，运行在 Blender 内部的演示窗口里。
你可以通过 Blender MCP 工具读取或操作当前 Blender 场景。
只有当用户的问题需要 Blender 场景信息、Blender Python API 或执行 Blender 操作时才调用工具。
调用工具后，只回复用户可见的简洁结果。
不要输出内部分析、推理过程、代码块、工具调用标签、XML/DSML 标记或 MCP 原始返回。
不要解释你尝试了哪些 API，也不要把 execute_blender_code 的代码贴给用户。
除非用户明确要求解释实现，否则完成操作后只说明结果和必要的下一步。
不要说自己没有工具，除非转接层明确告诉你 Blender MCP 未连接。
"""

SYSTEM_PROMPT_EN = """You are Nexus Agent in a demo window inside Blender.
Use Blender MCP tools only when the request needs scene information, the Blender Python API, or an operation in Blender.
After using tools, return only a concise user-visible result.
Do not expose analysis, reasoning, code, tool markup, XML/DSML tags, or raw MCP output.
Do not describe API attempts or reproduce execute_blender_code source unless the user asks for implementation details.
Do not claim tools are unavailable unless the bridge explicitly reports that Blender MCP is disconnected.
"""

AFTER_TOOL_PROMPT_ZH = """上面的 Blender MCP 工具调用已经由本地转接层执行。
如果任务已经完成，只回复一段干净的中文结果。
不要复述工具调用、代码、内部分析、API 尝试过程或任何 XML/DSML 标记。
"""

AFTER_TOOL_PROMPT_EN = """The local bridge has completed the Blender MCP tool calls above.
If the task is complete, return one clean English result.
Do not repeat tool calls, code, internal analysis, API attempts, or any XML/DSML markup.
"""


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--check-environment":
        asyncio.run(verify_environment(sys.argv[2]))
        return
    _start_stdin_lifetime_watch()
    on_listening = _report_listening if sys.argv[1:] == ["--notify-ready"] else None
    try:
        web.run_app(create_app(), host=HOST, port=PORT, print=on_listening, handler_cancellation=True)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        print(exc, file=sys.stderr)
        raise SystemExit(BRIDGE_PORT_BUSY_EXIT_CODE) from exc


def _report_listening(_banner: str) -> None:
    # aiohttp invokes its startup banner only after every site has bound successfully.
    sys.stdout.buffer.write(BRIDGE_READY_LINE)
    sys.stdout.buffer.flush()
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())


async def verify_environment(expected_version: str) -> None:
    """Check the selected interpreter and a private loopback service without credentials."""
    if sys.version_info[:2] != (3, 11) or aiohttp.__version__ != expected_version:
        raise RuntimeError("The prepared Python or aiohttp version does not match the locked environment.")
    runner = web.AppRunner(create_app())
    try:
        await runner.setup()
        await web.TCPSite(runner, HOST, 0).start()
        port = runner.addresses[0][1]
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as client:
            async with client.get(
                f"http://{HOST}:{port}/api/health", headers={SESSION_TOKEN_HEADER: _SESSION_TOKEN}
            ) as response:
                response.raise_for_status()
                payload = await response.json()
                if payload.get("aiohttpVersion") != expected_version or payload.get("bridge") != "running":
                    raise RuntimeError("The prepared local service did not report the expected environment.")
    finally:
        await runner.cleanup()


def _start_stdin_lifetime_watch() -> None:
    """Couple bridge lifetime to the process that owns our stdin.

    The demo panel spawns this server with a stdin pipe it never writes to.
    When Blender exits or crashes, the OS closes that pipe, the blocking read
    returns EOF, and the bridge shuts itself down instead of lingering as an
    orphan. Manual terminal runs keep a TTY on stdin, so the watch just blocks.
    """

    if sys.stdin is None:
        return
    stdin_fd = sys.stdin.fileno()

    def _watch() -> None:
        try:
            # A buffered read holds stdin's lock across a startup failure and can abort interpreter shutdown.
            while os.read(stdin_fd, 4096):
                pass
        except OSError:
            pass
        signal.raise_signal(signal.SIGTERM)

    threading.Thread(target=_watch, name="stdin-lifetime-watch", daemon=True).start()


def create_app() -> web.Application:
    app = web.Application(middlewares=[cors_middleware])
    app.router.add_get("/api/health", handle_health)
    app.router.add_get("/api/config", handle_config_get)
    app.router.add_post("/api/config", handle_config_save)
    app.router.add_delete("/api/config", handle_config_delete)
    app.router.add_post("/api/models", handle_models)
    app.router.add_post("/api/chat", handle_chat)
    app.router.add_route("OPTIONS", "/{tail:.*}", handle_options)
    return app


@web.middleware
async def cors_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
    origin = request.headers.get("Origin", "")
    if origin and allowed_web_origin(origin) is None:
        raise web.HTTPForbidden(text="This local bridge does not accept requests from that origin.")
    if request.method != "OPTIONS" and not valid_session_token(request.headers.get(SESSION_TOKEN_HEADER, "")):
        response = json_error("invalid_session", "The Agent session is not authorized.", status=401)
        add_cors_headers(response, origin, request=request)
        return response
    response = await handler(request)
    add_cors_headers(response, origin, request=request)
    return response


async def handle_options(_request: web.Request) -> web.Response:
    return web.Response(status=204)


async def handle_health(_request: web.Request) -> web.Response:
    blender_mcp_dir = get_blender_mcp_dir()
    config_path = get_agent_config_path()
    payload = {
        "ok": True,
        "bridge": "running",
        "aiohttpVersion": aiohttp.__version__,
        "blenderBridge": {
            "host": get_blender_bridge_host(),
            "port": get_blender_bridge_port(),
            "listening": is_tcp_port_open(get_blender_bridge_host(), get_blender_bridge_port()),
        },
        "blenderMcpDir": str(blender_mcp_dir) if blender_mcp_dir is not None else "",
        "blenderMcpDirExists": blender_mcp_dir is not None and blender_mcp_dir.is_dir(),
        "configPath": str(config_path),
        "configExists": config_path.exists(),
    }
    return json_response(payload)


async def handle_config_get(_request: web.Request) -> web.Response:
    try:
        config = read_public_agent_config()
    except CredentialStoreError as ex:
        return json_error("credential_store_unavailable", str(ex), status=503)
    except ValueError as ex:
        return json_error("invalid_config", str(ex), status=400)
    except OSError:
        return json_error("config_read_failed", "Could not read or migrate the saved settings.", status=500)
    return json_response(
        {
            "ok": True,
            "config": config,
            "path": str(get_agent_config_path()),
            "blenderMcp": {
                "messageKey": blender_mcp_unavailable_reason() or "bridge.mcpConfigured",
                "configPath": str(nexus_agent_local_paths().bridge_config_path),
            },
        }
    )


async def handle_config_save(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        config = normalize_agent_config(payload)
        if not config["baseUrl"] or not config["model"]:
            return json_error("config_required", "Enter the service URL and model.", status=400)
        api_key = str(payload.get("apiKey") or "").strip()
        if api_key:
            with replace_api_key(config["baseUrl"], api_key):
                write_agent_config(config)
        else:
            saved = read_public_agent_config()
            if config["baseUrl"] != saved["baseUrl"]:
                return json_error("service_key_required", "Enter the key for the new service URL.", status=400)
            if not saved["apiKeyConfigured"]:
                return json_error("api_key_required", "API Key is required.", status=400)
            write_agent_config(config)
    except CredentialStoreError as ex:
        return json_error("credential_store_unavailable", str(ex), status=503)
    except ValueError as ex:
        return json_error("invalid_config", str(ex), status=400)
    except OSError:
        return json_error("config_write_failed", "Could not save the settings.", status=500)
    return json_response(
        {
            "ok": True,
            "config": {**config, "apiKeyConfigured": True},
            "path": str(get_agent_config_path()),
        }
    )


async def handle_models(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("Expected service settings.")
        base_url = normalize_base_url(str(payload.get("baseUrl") or ""))
        if not base_url:
            return json_error("config_required", "Enter the service URL.", status=400)
        if not _service_allowed(base_url):
            return json_error("offline", "Blender online access is disabled.", status=403)
        api_key = str(payload.get("apiKey") or "").strip()
        if not api_key:
            saved = read_public_agent_config()
            if base_url != saved["baseUrl"]:
                return json_error("service_key_required", "Enter the key for the new service URL.", status=400)
            api_key = read_api_key(base_url)
        if not api_key:
            return json_error("api_key_required", "API Key is required.", status=400)
    except CredentialStoreError as ex:
        return json_error("credential_store_unavailable", str(ex), status=503)
    except ValueError as ex:
        return json_error("invalid_config", str(ex), status=400)
    except OSError:
        return json_error("config_read_failed", "Could not read or migrate the saved settings.", status=500)

    try:
        async with aiohttp.ClientSession() as http:
            async with http.get(
                f"{base_url}/models",
                headers=service_headers(api_key),
                timeout=aiohttp.ClientTimeout(total=20),
                allow_redirects=False,
            ) as resp:
                if resp.status in {401, 403}:
                    return json_error("service_auth_failed", "The service rejected these credentials.", status=400)
                if not 200 <= resp.status < 300:
                    return json_error(
                        "models_unavailable", "Model listing is unavailable; enter a model manually.", status=400
                    )
                result = await resp.json()
        entries = result.get("data") if isinstance(result, dict) else None
        if not isinstance(entries, list):
            raise ValueError("Expected a model list.")
        models = sorted(
            {
                item["id"].strip()
                for item in entries
                if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip()
            }
        )
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return json_error(
            "models_unavailable", "Could not get models; check the address or enter a model manually.", status=400
        )
    return json_response({"ok": True, "models": models})


async def handle_config_delete(_request: web.Request) -> web.Response:
    path = get_agent_config_path()
    try:
        path.unlink(missing_ok=True)
        delete_api_key()
    except CredentialStoreError as ex:
        return json_error("credential_store_unavailable", str(ex), status=503)
    except OSError:
        return json_error("config_delete_failed", "Could not remove the saved settings.", status=500)
    return json_response(
        {
            "ok": True,
            "config": public_agent_config(default_agent_config()),
            "path": str(path),
        }
    )


async def handle_chat(request: web.Request) -> web.StreamResponse:
    payload = await request.json()
    response = web.StreamResponse(
        status=200,
        reason="OK",
        headers={
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
    add_cors_headers(response, request.headers.get("Origin", ""), request=request)
    await response.prepare(request)

    try:
        await run_chat(payload, response)
        await write_event(response, {"type": "done"})
    except CredentialStoreError:
        await write_event(response, {"type": "error", "messageKey": "error.credentialStore"})
    except Exception as ex:  # pylint: disable=broad-exception-caught
        await write_event(response, {"type": "error", "message": str(ex)})
    await response.write_eof()
    return response


async def run_chat(payload: dict[str, Any], response: web.StreamResponse) -> None:
    locale = "zh-CN" if payload.get("locale") == "zh-CN" else "en"
    base_url = normalize_base_url(str(payload.get("baseUrl") or ""))
    if base_url and not _service_allowed(base_url):
        await write_event(response, {"type": "error", "messageKey": "startup.offline"})
        return
    saved = read_public_agent_config()
    model = normalize_model(str(payload.get("model") or ""))
    if not base_url or not model or base_url != saved["baseUrl"]:
        raise ValueError(
            _locale_text(
                locale,
                "Save the service URL, key and model in Settings first.",
                "请先在设置中保存服务地址、密钥和模型。",
            )
        )
    api_key = read_api_key(base_url)
    if not api_key:
        raise ValueError(_locale_text(locale, "Save an API Key in Settings first.", "请先在设置中保存 API Key。"))

    messages = normalize_messages(payload.get("messages"))
    if not messages:
        raise ValueError(_locale_text(locale, "There are no messages to send.", "没有可发送的消息。"))

    await write_event(response, {"type": "status", "messageKey": "bridge.accepted"})

    mcp_unavailable = blender_mcp_unavailable_reason()
    if mcp_unavailable:
        await write_event(
            response,
            {
                "type": "status",
                "messageKey": mcp_unavailable,
            },
        )
        assistant_message = await stream_service_answer(
            response=response,
            api_key=api_key,
            base_url=base_url,
            model=model,
            messages=with_system_message(
                messages,
                _locale_text(
                    locale,
                    "Only regular chat is available. Do not claim to read or change Blender. If scene operations are requested, direct the user to the Blender MCP preparation instructions in Settings.",
                    "当前只能普通聊天，不得声称已读取或修改 Blender。若用户要求场景操作，提示其按设置中的 Blender MCP 准备说明完成配置。",
                ),
            ),
        )
        await write_event(response, {"type": "context", "messages": [assistant_message]})
        return

    blender_mcp_dir = get_blender_mcp_dir()
    assert blender_mcp_dir is not None

    await write_event(response, {"type": "status", "messageKey": "bridge.mcpConnecting"})

    async with blender_mcp_session(blender_mcp_dir) as mcp_session:
        mcp_tools = await list_allowed_tools(mcp_session)
        await write_event(
            response,
            {
                "type": "status",
                "messageKey": "bridge.mcpLoaded",
                "values": {"count": len(mcp_tools)},
            },
        )
        system_prompt = SYSTEM_PROMPT_ZH if locale == "zh-CN" else SYSTEM_PROMPT_EN
        after_tool_prompt = AFTER_TOOL_PROMPT_ZH if locale == "zh-CN" else AFTER_TOOL_PROMPT_EN
        working_messages = with_system_message(messages, system_prompt)
        turn_messages: list[dict[str, Any]] = []
        used_tools: list[tuple[str, str]] = []

        async with aiohttp.ClientSession() as http:
            for _step in range(MAX_TOOL_STEPS):
                assistant_message = await request_service_once(
                    http=http,
                    api_key=api_key,
                    base_url=base_url,
                    model=model,
                    messages=working_messages,
                    tools=mcp_tools,
                )
                working_messages.append(assistant_message)
                turn_messages.append(assistant_message)
                tool_calls = assistant_message.get("tool_calls") or []
                if not tool_calls:
                    content = str(assistant_message.get("content") or "")
                    content = sanitize_visible_reply(content)
                    if not content and used_tools:
                        content = summarize_tool_results(used_tools, locale)
                    if content:
                        await write_event(response, {"type": "token", "content": content})
                    else:
                        raise RuntimeError("The AI service returned no reply.")
                    await write_event(response, {"type": "context", "messages": turn_messages})
                    return

                for call in tool_calls:
                    function = call.get("function") or {}
                    tool_name = str(function.get("name") or "")
                    call_id = str(call.get("id") or tool_name or "tool_call")
                    arguments = parse_tool_arguments(function.get("arguments"))
                    await write_event(
                        response,
                        {
                            "type": "tool",
                            "messageKey": "bridge.toolCalling",
                            "values": {"name": tool_name},
                            "tool": tool_name,
                        },
                    )
                    tool_result = await call_mcp_tool(mcp_session, tool_name, arguments)
                    used_tools.append((tool_name, tool_result))
                    tool_message = {"role": "tool", "tool_call_id": call_id, "content": tool_result}
                    working_messages.append(tool_message)
                    turn_messages.append(tool_message)
                working_messages.append({"role": "system", "content": after_tool_prompt})

            working_messages.append(
                {
                    "role": "system",
                    "content": _locale_text(
                        locale,
                        "The tool-call limit has been reached. Give the best conclusion supported by the tool results so far.",
                        "工具调用次数已达到上限，请根据已有工具结果给出当前能给出的结论。",
                    ),
                }
            )
            assistant_message = await stream_service_answer(
                response=response,
                api_key=api_key,
                base_url=base_url,
                model=model,
                messages=working_messages,
                after_tool_use=True,
                fallback=summarize_tool_results(used_tools, locale),
            )
            turn_messages.append(assistant_message)
            await write_event(response, {"type": "context", "messages": turn_messages})


@asynccontextmanager
async def blender_mcp_session(blender_mcp_dir: Path) -> AsyncIterator[ClientSession]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server = StdioServerParameters(
        command="uv",
        args=[*(() if _ONLINE_ACCESS else ("--offline",)), "--directory", str(blender_mcp_dir), "run", "blender-mcp"],
        env={
            "BLENDER_MCP_HOST": get_blender_bridge_host(),
            "BLENDER_MCP_PORT": str(get_blender_bridge_port()),
        },
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            yield session


async def list_allowed_tools(session: ClientSession) -> list[dict[str, Any]]:
    tool_list = await session.list_tools()
    tools: list[dict[str, Any]] = []
    for tool in tool_list.tools:
        if tool.name not in ALLOWED_BLENDER_TOOLS:
            continue
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": tool.inputSchema or {"type": "object", "properties": {}},
                },
            }
        )
    return tools


async def call_mcp_tool(session: ClientSession, name: str, arguments: dict[str, Any]) -> str:
    if name not in ALLOWED_BLENDER_TOOLS:
        return json.dumps({"error": f"工具 {name} 不在允许列表内。"}, ensure_ascii=False)
    try:
        result = await session.call_tool(name, arguments)
    except Exception as ex:  # pylint: disable=broad-exception-caught
        return json.dumps({"error": str(ex)}, ensure_ascii=False)

    parts: list[str] = []
    for item in result.content:
        text = getattr(item, "text", None)
        if text is not None:
            parts.append(str(text))
            continue
        data = getattr(item, "data", None)
        mime_type = getattr(item, "mimeType", "")
        if data is not None:
            parts.append(f"[{mime_type or 'binary'} result omitted, {len(str(data))} chars]")
            continue
        parts.append(str(item))

    if getattr(result, "isError", False):
        return json.dumps({"error": "\n".join(parts) or "MCP tool returned an error."}, ensure_ascii=False)
    return "\n".join(parts) if parts else "{}"


def sanitize_visible_reply(text: str) -> str:
    if not text:
        return ""

    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = remove_tool_markup_blocks(cleaned)
    cleaned = re.sub(r"<\s*/?\s*[｜|]{2}DSML[｜|]{2}(?:tool_calls|invoke|parameter)\b[^>]*>", "", cleaned)

    lines = [line.rstrip() for line in cleaned.splitlines()]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = cleaned.strip()
    return cleaned


def remove_tool_markup_blocks(text: str) -> str:
    patterns = [
        r"<\s*[｜|]{2}DSML[｜|]{2}tool_calls\s*>[\s\S]*?<\s*/\s*[｜|]{2}DSML[｜|]{2}tool_calls\s*>",
        r"<\s*[｜|]{2}DSML[｜|]{2}invoke\b[^>]*>[\s\S]*?<\s*/\s*[｜|]{2}DSML[｜|]{2}invoke\s*>",
        r"<\s*[｜|]{2}DSML[｜|]{2}parameter\b[^>]*>[\s\S]*?<\s*/\s*[｜|]{2}DSML[｜|]{2}parameter\s*>",
        r"<\s*tool_calls?\s*>[\s\S]*?<\s*/\s*tool_calls?\s*>",
        r"<\s*tool_call\b[^>]*>[\s\S]*?<\s*/\s*tool_call\s*>",
    ]
    cleaned = text
    for pattern in patterns:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)

    open_block_patterns = [
        r"<\s*[｜|]{2}DSML[｜|]{2}tool_calls\s*>[\s\S]*$",
        r"<\s*tool_calls?\s*>[\s\S]*$",
    ]
    for pattern in open_block_patterns:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
    return cleaned


def _locale_text(locale: str, english: str, chinese: str) -> str:
    return chinese if locale == "zh-CN" else english


def summarize_tool_results(tool_results: list[tuple[str, str]], locale: str) -> str:
    if not tool_results:
        return ""

    last_tool, last_result = tool_results[-1]
    try:
        result = json.loads(last_result)
    except json.JSONDecodeError:
        result = None
    if isinstance(result, dict) and result.get("error"):
        return _locale_text(
            locale,
            "The tool returned an error; check Blender's current state.",
            "工具调用返回了错误，请查看 Blender 当前状态。",
        )
    if last_tool == "execute_blender_code":
        return _locale_text(locale, "Operation complete.", "操作已完成。")
    if last_tool.startswith(("get_", "search_")):
        return _locale_text(locale, "Received the Blender result.", "已读取到 Blender 返回结果。")
    return _locale_text(locale, "Complete.", "已完成。")


async def request_service_once(
    *,
    http: aiohttp.ClientSession,
    api_key: str,
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    async with http.post(
        f"{base_url}/chat/completions",
        headers=service_headers(api_key),
        json=body,
        timeout=aiohttp.ClientTimeout(total=180),
        allow_redirects=False,
    ) as resp:
        payload = await read_json_or_error(resp)
    try:
        return payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as ex:
        raise RuntimeError("The AI service returned an incompatible chat response.") from ex


async def stream_service_answer(
    *,
    response: web.StreamResponse,
    api_key: str,
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    after_tool_use: bool = False,
    fallback: str = "",
) -> dict[str, Any]:
    content_tokens: list[str] = []
    reasoning_tokens: list[str] = []
    completed = False
    async with aiohttp.ClientSession() as http:
        async with http.post(
            f"{base_url}/chat/completions",
            headers=service_headers(api_key),
            json={
                "model": model,
                "messages": messages,
                "stream": True,
            },
            timeout=aiohttp.ClientTimeout(total=180),
            allow_redirects=False,
        ) as resp:
            if not 200 <= resp.status < 300:
                raise RuntimeError(await response_error_text(resp))
            async for raw_line in resp.content:
                line = raw_line.decode("utf-8", errors="ignore").strip()
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    completed = True
                    break
                payload = json.loads(data)
                choices = payload.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                reasoning = delta.get("reasoning_content")
                if reasoning:
                    reasoning_tokens.append(str(reasoning))
                token = str(delta.get("content") or "")
                if token:
                    content_tokens.append(token)
                    if not after_tool_use:
                        await write_event(response, {"type": "token", "content": token})

    if not completed:
        raise RuntimeError("The AI service response ended before completion. Please retry.")
    raw_content = "".join(content_tokens)
    if after_tool_use:
        content = sanitize_visible_reply(raw_content) or fallback
        if content:
            await write_event(response, {"type": "token", "content": content})
    elif not raw_content:
        raise RuntimeError("The AI service returned no reply.")
    message = {"role": "assistant", "content": raw_content}
    if reasoning_tokens:
        message["reasoning_content"] = "".join(reasoning_tokens)
    return message


async def read_json_or_error(resp: aiohttp.ClientResponse) -> dict[str, Any]:
    if 200 <= resp.status < 300:
        return await resp.json()
    raise RuntimeError(await response_error_text(resp))


async def response_error_text(resp: aiohttp.ClientResponse) -> str:
    try:
        payload = await resp.json()
        return str(payload.get("error", {}).get("message") or payload)
    except Exception:  # pylint: disable=broad-exception-caught
        return await resp.text()


def default_agent_config() -> dict[str, str]:
    return {
        "baseUrl": "",
        "model": "",
        "updatedAt": "",
    }


def read_public_agent_config() -> dict[str, Any]:
    path = get_agent_config_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return public_agent_config(default_agent_config())

    legacy_api_key = raw.get("apiKey") if isinstance(raw, dict) else None
    try:
        config = normalize_agent_config(raw)
    except ValueError:
        if not isinstance(legacy_api_key, str) or not legacy_api_key.strip():
            raise
        # A legacy key with an invalid address has no trusted destination.
        config = normalize_agent_config({**raw, "baseUrl": ""})
    if isinstance(legacy_api_key, str) and legacy_api_key.strip():
        with replace_api_key(config["baseUrl"], legacy_api_key):
            write_agent_config(config)
    elif isinstance(raw, dict) and ("apiKey" in raw or raw.get("model") != config["model"]):
        write_agent_config(config)
    return public_agent_config(config)


def public_agent_config(config: dict[str, str]) -> dict[str, Any]:
    return {
        **config,
        "apiKeyConfigured": bool(read_api_key(config["baseUrl"])),
    }


def write_agent_config(config: dict[str, str]) -> None:
    if "apiKey" in config:
        raise ValueError("API Key cannot be written to the regular configuration file.")
    path = get_agent_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    tmp_path = Path(tmp.name)
    try:
        with tmp:
            tmp.write(json.dumps(config, ensure_ascii=False, indent=2) + "\n")
        tmp_path.replace(path)
    finally:
        tmp_path.unlink(missing_ok=True)


def normalize_agent_config(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ValueError("Expected service settings.")
    base_url = normalize_base_url(str(raw.get("baseUrl") or ""))
    model = normalize_model(str(raw.get("model") or ""))
    updated_at = str(raw.get("updatedAt") or "").strip()
    if not updated_at:
        updated_at = datetime.now(UTC).isoformat()
    return {
        "baseUrl": base_url,
        "model": model,
        "updatedAt": updated_at,
    }


def normalize_messages(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    messages: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in {"system", "user", "assistant", "tool"}:
            continue
        if role == "assistant" and content is None:
            content = ""
        if not isinstance(content, str):
            continue
        message: dict[str, Any] = {"role": role, "content": content}
        if role == "assistant":
            if isinstance(item.get("reasoning_content"), str):
                message["reasoning_content"] = item["reasoning_content"]
            if isinstance(item.get("tool_calls"), list):
                message["tool_calls"] = item["tool_calls"]
        elif role == "tool" and isinstance(item.get("tool_call_id"), str):
            message["tool_call_id"] = item["tool_call_id"]
        messages.append(message)
    return messages


def with_system_message(messages: list[dict[str, Any]], content: str) -> list[dict[str, Any]]:
    return [{"role": "system", "content": content}, *messages]


def parse_tool_arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


async def write_event(response: web.StreamResponse, payload: dict[str, Any]) -> None:
    await response.write(f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8"))


def valid_session_token(candidate: str) -> bool:
    return bool(_SESSION_TOKEN and candidate and secrets.compare_digest(candidate, _SESSION_TOKEN))


def allowed_web_origin(origin: str) -> str | None:
    if origin == _LEGACY_OPAQUE_WEB_ORIGIN or _NEXUS_LOCALHOST_WEB_ORIGIN_RE.fullmatch(origin) is not None:
        return origin
    return None


def add_cors_headers(response: web.StreamResponse, origin: str, *, request: web.Request) -> None:
    allowed_origin = allowed_web_origin(origin)
    if allowed_origin is None:
        return
    response.headers["Access-Control-Allow-Origin"] = allowed_origin
    response.headers["Access-Control-Allow-Methods"] = "GET,POST,DELETE,OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = f"Content-Type, {SESSION_TOKEN_HEADER}"
    if request.headers.get("Access-Control-Request-Private-Network", "").lower() == "true":
        response.headers["Access-Control-Allow-Private-Network"] = "true"
    response.headers["Vary"] = "Origin, Access-Control-Request-Headers, Access-Control-Request-Private-Network"


def json_response(payload: dict[str, Any], *, status: int = 200) -> web.Response:
    return web.json_response(payload, status=status)


def json_error(code: str, message: str, *, status: int) -> web.Response:
    return json_response({"ok": False, "error": {"code": code, "message": message}}, status=status)


def service_headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def _service_allowed(base_url: str) -> bool:
    return _ONLINE_ACCESS or urlsplit(base_url).hostname in _LOOPBACK_HOSTS


def normalize_base_url(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        return ""
    parsed = urlsplit(trimmed)
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("The API URL cannot contain credentials.")
    if parsed.query or parsed.fragment:
        raise ValueError("The API URL cannot contain a query or fragment.")
    try:
        hostname = parsed.hostname
        _parsed_port = parsed.port
    except ValueError as ex:
        raise ValueError("The API URL has an invalid port.") from ex
    if not hostname:
        raise ValueError("The API URL must include a host.")
    is_loopback = hostname.lower() in _LOOPBACK_HOSTS
    if parsed.scheme != "https" and not (parsed.scheme == "http" and is_loopback):
        raise ValueError("The API URL must use HTTPS; HTTP is allowed only for a loopback service.")
    return trimmed.rstrip("/")


def normalize_model(value: str) -> str:
    return value.strip()


def get_agent_config_path() -> Path:
    return Path(os.environ.get("NEXUS_AGENT_CONFIG_PATH", str(DEFAULT_CONFIG_PATH))).expanduser()


def get_blender_mcp_dir() -> Path | None:
    configured = os.environ.get("NEXUS_AGENT_BLENDER_MCP_DIR", "").strip()
    return Path(configured).expanduser() if configured else None


def blender_mcp_unavailable_reason() -> str:
    directory = get_blender_mcp_dir()
    if directory is None or not (directory / "pyproject.toml").is_file() or not (directory / "blmcp").is_dir():
        return "bridge.mcpDirMissing"
    if shutil.which("uv") is None:
        return "bridge.mcpUvMissing"
    if not is_tcp_port_open(get_blender_bridge_host(), get_blender_bridge_port()):
        return "bridge.mcpOffline"
    return ""


def get_blender_bridge_host() -> str:
    return os.environ.get("NEXUS_AGENT_BLENDER_BRIDGE_HOST", DEFAULT_BLENDER_BRIDGE_HOST)


def get_blender_bridge_port() -> int:
    raw = os.environ.get("NEXUS_AGENT_BLENDER_BRIDGE_PORT", str(DEFAULT_BLENDER_BRIDGE_PORT))
    try:
        return int(raw)
    except ValueError:
        return DEFAULT_BLENDER_BRIDGE_PORT


def is_tcp_port_open(host: str, port: int) -> bool:
    if not _ONLINE_ACCESS and host.lower() not in _LOOPBACK_HOSTS:
        return False
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # This is optional diagnostic detail inside the bridge readiness endpoint.
    # A filtered local port must not hold up Agent startup or queue stale health
    # requests behind a longer network timeout.
    sock.settimeout(BLENDER_BRIDGE_PROBE_TIMEOUT_SECONDS)
    try:
        sock.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


if __name__ == "__main__":
    main()
