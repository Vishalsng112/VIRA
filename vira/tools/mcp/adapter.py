"""Adapter for a tool exposed by an external MCP server."""
from __future__ import annotations

from typing import Any, Optional

from mcp import ClientSession
from mcp.types import CallToolResult, TextContent, Tool

from vira.tools.core.contract import ToolPermission


class MCPToolAdapter:
    """Duck-typed tool backed by a remote MCP server.

    Dynamic MCP schemas cannot be represented as static Pydantic models, so this
    adapter intentionally implements the registry/executor protocol directly.
    When given a :class:`MCPServerConnection`, a crashed server is retried once
    on a fresh connection before the call is reported as unavailable.
    """

    capabilities = ("external.tool",)
    environment = "mcp"
    resource_kind = "mcp"
    risk = "medium"

    def __init__(
        self,
        tool: Tool,
        session: Optional[ClientSession],
        permissions: ToolPermission,
        server_name: str,
        connection: Any = None,
    ) -> None:
        self.name = tool.name
        self.description = tool.description or ""
        self.permissions = permissions
        self.server_name = server_name
        self.input_schema = tool.input_schema
        self.output_schema = tool.output_schema
        self.session = session
        self.connection = connection

    def get_schema(self) -> dict[str, Any]:
        return self.input_schema

    def _unavailable(self, exc: Exception) -> CallToolResult:
        message = (
            f"MCP server '{self.server_name}' is unavailable for tool "
            f"'{self.name}': {exc}. Retry the call; if it keeps failing, check "
            "the server command, environment and credentials."
        )
        return CallToolResult(
            content=[TextContent(type="text", text=message)],
            structured_content={
                "ok": False,
                "data": None,
                "error": {
                    "code": "mcp_unavailable",
                    "message": message,
                    "retryable": True,
                    "next_steps": [
                        "Retry the tool call.",
                        "Check that the MCP server process starts and stays running.",
                    ],
                },
                "truncated": False,
                "next_cursor": None,
            },
            is_error=True,
        )

    async def execute(self, **kwargs: Any) -> CallToolResult:
        try:
            if self.connection is not None:
                return await self.connection.call_tool(self.name, arguments=kwargs)
            return await self.session.call_tool(self.name, arguments=kwargs)
        except Exception as exc:  # noqa: BLE001 - MCP boundary
            return self._unavailable(exc)
