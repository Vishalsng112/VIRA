"""Low-level MCP server adapter for domain tool packs."""
from __future__ import annotations

import asyncio
from typing import Iterable, Optional

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, ListToolsResult, TextContent

from vira.tools.core.contract import BaseTool, ToolContext
from vira.tools.core.contract import ServerManifest
from vira.tools.core.registry import ToolRegistry


def build_server(
    manifest: ServerManifest,
    tools: Iterable[type[BaseTool]],
    context: Optional[ToolContext] = None,
) -> tuple[Server, ToolRegistry]:
    registry = ToolRegistry(tools)
    ctx = context or ToolContext.from_env()

    async def on_list_tools(_context, _params):
        return ListToolsResult(tools=[tool.as_mcp_tool() for tool in registry.tools()])

    async def on_call_tool(_context, params):
        envelope = await registry.invoke(params.name, params.arguments or {}, ctx)
        return CallToolResult(
            content=[TextContent(type="text", text=envelope.model_dump_json())],
            structured_content=envelope.model_dump(mode="json"),
            is_error=not envelope.ok,
        )

    server = Server(
        manifest.id,
        version=manifest.version,
        instructions=manifest.instructions,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )
    return server, registry


async def serve_stdio(
    manifest: ServerManifest,
    tools: Iterable[type[BaseTool]],
    context: Optional[ToolContext] = None,
) -> None:
    server, _ = build_server(manifest, tools, context)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def run_stdio(
    manifest: ServerManifest,
    tools: Iterable[type[BaseTool]],
    context: Optional[ToolContext] = None,
) -> None:
    asyncio.run(serve_stdio(manifest, tools, context))
