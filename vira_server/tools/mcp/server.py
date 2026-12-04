"""MCP stdio server adapter for VIRA tool registries."""

from __future__ import annotations

import asyncio

from vira_server.tools.contracts import ToolContext, ToolEnvelope
from vira_server.tools.registry import ToolRegistryImpl


def build_server(name: str, registry: ToolRegistryImpl, version: str = "1.0.0"):
    from mcp.server import Server
    from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

    async def on_list_tools(_context, _params):
        return ListToolsResult(tools=[
            Tool(
                name=tool.metadata.name,
                title=tool.metadata.title,
                description=tool.metadata.description,
                input_schema=tool.input_schema() if callable(tool.input_schema) else tool.input_schema,
                output_schema=ToolEnvelope.model_json_schema(),
            )
            for tool in (registry.resolve(item.name) for item in registry.list_tools())
        ])

    async def on_call_tool(_context, params):
        tool = registry.require(params.name)
        envelope = await tool.invoke(params.arguments or {}, ToolContext())
        return CallToolResult(
            content=[TextContent(type="text", text=envelope.model_dump_json())],
            structured_content=envelope.model_dump(mode="json"),
            is_error=not envelope.ok,
        )

    return Server(
        name,
        version=version,
        instructions=f"MCP server exposing the {name} tool namespace.",
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


async def serve_stdio(name: str, registry: ToolRegistryImpl) -> None:
    from mcp.server.stdio import stdio_server

    server = build_server(name, registry)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def run_stdio(name: str, registry: ToolRegistryImpl) -> None:
    asyncio.run(serve_stdio(name, registry))
