"""Adapter that exposes an MCP server tool through the VIRA tool protocol."""

from __future__ import annotations

from typing import Any, Callable

from vira_server.tools.contracts import (
    ToolContext,
    ToolEnvelope,
    ToolError,
    ToolMetadata,
)
from vira_server.tools.mcp.connection import MCPConnectionError, MCPServerConnection


class MCPToolAdapter:
    def __init__(
        self,
        server_id: str,
        server_name: str,
        name: str,
        qualified_name: str,
        description: str,
        input_schema: dict[str, Any] | None,
        output_schema: dict[str, Any] | None,
        connection: MCPServerConnection,
        policy_check: Callable[[str, ToolContext], bool],
    ) -> None:
        self.server_id = server_id
        self.server_name = server_name
        self.remote_name = name
        self.input_schema = input_schema or {"type": "object", "properties": {}}
        self.output_schema = output_schema or {}
        self.connection = connection
        self.policy_check = policy_check
        self.metadata = ToolMetadata(
            name=qualified_name,
            title=name,
            description=description or f"MCP tool {name} from {server_name}.",
            when_to_use=f"Use when the {server_name} MCP server provides this capability.",
            actions=("read",),
            capabilities=("external.tool",),
            permissions={"server": server_name},
            parallel_safe=False,
        )

    def describe(self):
        from vira_server.tools.contracts import ToolDescriptor

        return ToolDescriptor(
            metadata=self.metadata,
            input_schema=self.input_schema,
            output_schema=self.output_schema,
        )

    async def invoke(self, arguments: dict, context: ToolContext) -> ToolEnvelope:
        if not self.policy_check(self.remote_name, context):
            return ToolEnvelope(
                ok=False,
                error=ToolError(
                    code="mcp.denied",
                    message=f"access to MCP tool {self.remote_name} is denied",
                ),
            )
        try:
            result = await self.connection.call_tool(
                self.remote_name,
                arguments=arguments,
            )
        except MCPConnectionError as exc:
            return ToolEnvelope(
                ok=False,
                error=ToolError(
                    code="mcp.unavailable",
                    message=str(exc),
                    details={
                        "retryable": True,
                        "server": self.server_name,
                    },
                ),
            )
        except Exception as exc:
            return ToolEnvelope(
                ok=False,
                error=ToolError(
                    code="mcp.failed",
                    message=str(exc) or type(exc).__name__,
                    details={"server": self.server_name},
                ),
            )
        structured = getattr(result, "structured_content", None)
        if isinstance(structured, dict):
            if "ok" in structured:
                return ToolEnvelope.model_validate(structured)
            return ToolEnvelope(ok=True, data=structured)
        content = []
        for item in getattr(result, "content", []) or []:
            text = getattr(item, "text", None)
            if text is not None:
                content.append(text)
        is_error = bool(getattr(result, "is_error", False))
        if is_error:
            return ToolEnvelope(
                ok=False,
                error=ToolError(
                    code="mcp.tool_error",
                    message="\n".join(content) or "MCP tool reported an error",
                    details={"server": self.server_name},
                ),
            )
        return ToolEnvelope(ok=True, data={"content": content})
