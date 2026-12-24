"""The public stdio MCP server for a local Enfusion MCP checkout."""

import json
import os
import shutil
import sys
from functools import partial
from typing import Awaitable, Callable

import anyio
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import McpError

from src.tools.python import wb_assets, wb_editor, wb_entities, wb_world
from src.tools.python.api_search import PRIVATE_SEARCH_TOOL, api_search
from src.tools.python.asset_search import AssetSearch
from src.tools.python.component_search import component_search
from src.tools.python.game_files import (
    PRIVATE_PAK_TOOL,
    game_browse,
    game_read,
)
from src.tools.python.kb_loader import KnowledgeBase
from src.tools.python.mod_build import mod_build
from src.tools.python.mod_validate import PRIVATE_MOD_CHECKS, mod_validate
from src.tools.python.prefab import PRIVATE_PREFAB_TOOL, prefab
from src.tools.python.project import project_write
from src.tools.python.results import text_result
from src.tools.python.wb_knowledge import wb_knowledge
from src.tools.python.vision.image_big_change import image_big_change
from src.tools.python.vision.video_frames import video_frames
from src.tools.python.vision.wb_vision import wb_vision_screenshot
from src.tools.python.workbench import PRIVATE_TOOL

from .config import ROOT, load_tool_paths


WORKER_ENTRY = ROOT / "dist" / "index.js"
PYTHON_CATALOG = ROOT / "src" / "tools" / "python" / "catalog.json"
PRIVATE_TOOLS = {
    PRIVATE_TOOL, PRIVATE_PAK_TOOL, PRIVATE_SEARCH_TOOL, PRIVATE_PREFAB_TOOL,
    PRIVATE_MOD_CHECKS,
}


def worker_parameters() -> StdioServerParameters:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node.js 20+ is required for the Enfusion tools.")
    if not WORKER_ENTRY.is_file():
        raise RuntimeError(
            f"Tool build missing at {WORKER_ENTRY}. Run `npm ci` in {ROOT}."
        )
    return StdioServerParameters(
        command=node,
        args=[str(WORKER_ENTRY), "--python-worker"],
        env=dict(os.environ),
    )


def forward_request(
    worker: ClientSession,
    result_type: type[types.Result],
) -> Callable[[types.ClientRequestType], Awaitable[types.ServerResult]]:
    async def dispatch(request: types.ClientRequestType) -> types.ServerResult:
        # The SDK retains the incoming envelope as model extras.
        # The worker session supplies its own envelope and request ID.
        payload = request.model_dump(
            by_alias=True, exclude={"jsonrpc", "id"}
        )
        worker_request = types.ClientRequest(
            type(request).model_validate(payload)
        )
        try:
            result = await worker.send_request(worker_request, result_type)
        except (anyio.BrokenResourceError, anyio.ClosedResourceError,
                anyio.EndOfStream) as exc:
            raise McpError(types.ErrorData(
                code=types.CONNECTION_CLOSED,
                message="The Enfusion tool process has stopped. "
                "Restart the MCP server.",
            )) from exc
        return types.ServerResult(result)

    return dispatch


def native_tool_dispatch(
    worker: ClientSession,
    tools: list[types.Tool],
) -> Callable[[types.CallToolRequest], Awaitable[types.ServerResult]]:
    paths = load_tool_paths()
    knowledge = KnowledgeBase(ROOT / "data" / "kb")
    handlers = {
        "project": partial(project_write, paths.project_path),
        "wb_knowledge": partial(wb_knowledge, knowledge),
        "video_frames": video_frames,
        "image_big_change": image_big_change,
    }
    workbench_handlers = {
        handler.__name__: partial(handler, worker)
        for handler in (
            wb_editor.wb_launch,
            wb_editor.wb_connect,
            wb_editor.wb_state,
            wb_editor.wb_play,
            wb_editor.wb_stop,
            wb_editor.wb_save,
            wb_editor.wb_open_resource,
            wb_editor.wb_reload,
            wb_entities.wb_entity_create,
            wb_entities.wb_entity_delete,
            wb_entities.wb_entity_list,
            wb_entities.wb_entities_in_bounds,
            wb_entities.wb_entity_inspect,
            wb_entities.wb_entity_modify,
            wb_world.wb_component,
            wb_world.wb_terrain,
            wb_world.wb_layers,
            wb_assets.wb_resources,
            wb_assets.wb_prefabs,
            wb_assets.wb_validate,
        )
    }
    async_handlers = {
        **workbench_handlers,
        "wb_vision": partial(wb_vision_screenshot, worker),
        "mod": {
            "build": partial(mod_build, paths.workbench_path),
            "validate": partial(mod_validate, worker, paths.project_path),
        },
        "prefab": partial(prefab, worker, paths.project_path),
        "game_browse": partial(game_browse, worker),
        "game_read": partial(game_read, worker),
        "asset_search": AssetSearch(worker).search,
        "api_search": partial(api_search, worker),
        "component_search": partial(component_search, worker),
    }
    validators = {
        tool.name: Draft202012Validator(tool.inputSchema)
        for tool in tools
        if tool.name in handlers or tool.name in async_handlers
    }
    call_worker = forward_request(worker, types.CallToolResult)

    async def call_tool(request: types.CallToolRequest) -> types.ServerResult:
        name = request.params.name
        if name in PRIVATE_TOOLS:
            return types.ServerResult(text_result(
                f"Tool {name} not found", error=True
            ))
        action = (request.params.arguments or {}).get("action")
        if (name == "project" and action != "write"
                or name == "mod" and action not in ("build", "validate")):
            return await call_worker(request)
        if name not in validators:
            return await call_worker(request)

        # Zod drops unknown object keys before calling a tool.
        validator = validators[name]
        properties = validator.schema.get("properties", {})
        arguments = request.params.arguments or {}
        arguments = {
            key: value for key, value in arguments.items() if key in properties
        }
        try:
            validator.validate(arguments)
        except ValidationError as exc:
            result = text_result(
                f"Invalid arguments for {name}: {exc.message}", error=True
            )
            return types.ServerResult(result)
        if name == "mod":
            result = await async_handlers[name][action](arguments)
        elif name in async_handlers:
            result = await async_handlers[name](arguments)
        else:
            result = await anyio.to_thread.run_sync(handlers[name], arguments)
        return types.ServerResult(result)

    return call_tool


def create_server(
    worker: ClientSession,
    info: types.InitializeResult,
    worker_tools: list[types.Tool],
) -> Server:
    server = Server(name="enfusion-mcp", version=info.serverInfo.version)
    python_tools = [
        types.Tool.model_validate(tool)
        for tool in json.loads(PYTHON_CATALOG.read_text(encoding="utf-8"))
    ]
    catalog = {
        tool.name: tool for tool in worker_tools
        if tool.name not in PRIVATE_TOOLS
    }
    # The Python schemas include every action on shared public tools.
    catalog.update({tool.name: tool for tool in python_tools})

    # Relay other requests and results with their metadata and cursors.
    routes = {
        types.ListPromptsRequest: types.ListPromptsResult,
        types.GetPromptRequest: types.GetPromptResult,
        types.ListResourcesRequest: types.ListResourcesResult,
        types.ListResourceTemplatesRequest: types.ListResourceTemplatesResult,
        types.ReadResourceRequest: types.ReadResourceResult,
    }
    if info.capabilities.completions is not None:
        routes[types.CompleteRequest] = types.CompleteResult
    for request_type, result_type in routes.items():
        server.request_handlers[request_type] = forward_request(
            worker, result_type
        )

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return list(catalog.values())

    server.request_handlers[types.CallToolRequest] = native_tool_dispatch(
        worker, python_tools
    )
    return server


async def serve(parameters: StdioServerParameters) -> None:
    # Reuse the worker's Workbench connection and cache for the session.
    async with stdio_client(parameters) as (worker_read, worker_write):
        async with ClientSession(worker_read, worker_write) as worker:
            try:
                with anyio.fail_after(15):
                    info = await worker.initialize()
                    catalog = await worker.list_tools()
            except (McpError, TimeoutError) as exc:
                raise RuntimeError(
                    "Could not initialize the Enfusion tool process."
                ) from exc

            server = create_server(worker, info, catalog.tools)
            async with stdio_server() as (read_stream, write_stream):
                await server.run(
                    read_stream,
                    write_stream,
                    server.create_initialization_options(),
                )


def main() -> None:
    try:
        parameters = worker_parameters()
    except RuntimeError as exc:
        print(f"enfusion-mcp: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    anyio.run(serve, parameters)
