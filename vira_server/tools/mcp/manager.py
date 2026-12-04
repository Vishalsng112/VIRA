"""MCP server registry, catalog and tool registration."""

from __future__ import annotations

import asyncio
import re

from vira_server.core.contracts import NotFoundError, ValidationError
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.settings import ServerSettings
from vira_server.tools.contracts import ToolContext
from vira_server.tools.mcp.adapter import MCPToolAdapter
from vira_server.tools.mcp.connection import MCPConnectionError, MCPServerConnection
from vira_server.tools.mcp.contracts import (
    MCPConnectResult,
    MCPPolicy,
    MCPPolicyRequest,
    MCPServerConfig,
    MCPServerCreateRequest,
    MCPToolInfo,
)
from vira_server.tools.mcp.policy import is_allowed
from vira_server.tools.mcp.store import MCPServerStore
from vira_server.tools.registry import ToolRegistryImpl

_SLUG = re.compile(r"[^a-z0-9_]+")


class MCPManager:
    def __init__(
        self,
        database: Database,
        ownership: OwnershipRegistry,
        registry: ToolRegistryImpl,
        settings: ServerSettings,
    ) -> None:
        self.store = MCPServerStore(database, ownership)
        self.registry = registry
        self.settings = settings
        self.connections: dict[str, MCPServerConnection] = {}
        self.adapters: dict[str, list[MCPToolAdapter]] = {}

    def create_server(self, request: MCPServerCreateRequest) -> MCPServerConfig:
        if not request.name.strip():
            raise ValidationError("MCP server name is required")
        if request.transport not in {"stdio", "http"}:
            raise ValidationError("transport must be stdio or http")
        if request.transport == "stdio" and not request.command.strip():
            raise ValidationError("command is required for stdio transport")
        if request.transport == "http" and not request.url.strip():
            raise ValidationError("url is required for http transport")
        return self.store.create(request)

    def list_servers(self) -> list[MCPServerConfig]:
        return self.store.list()

    def get_server(self, server_id: str) -> MCPServerConfig:
        server = self.store.get(server_id)
        if server is None:
            raise NotFoundError("MCP server not found")
        return server

    async def delete_server(self, server_id: str) -> bool:
        await self._close_server(server_id)
        return self.store.delete(server_id)

    async def connect(self, server_id: str) -> MCPConnectResult:
        server = self.get_server(server_id)
        connection = self._connection(server)
        try:
            await connection.connect()
            listing = await connection.list_tools()
        except MCPConnectionError as exc:
            self.store.update_status(server_id, "error", str(exc))
            return MCPConnectResult(
                server_id=server_id,
                status="error",
                error=str(exc),
            )
        self.store.update_status(server_id, "connected")
        tools = self._register_tools(server, connection, list(listing.tools))
        return MCPConnectResult(
            server_id=server_id,
            status="connected",
            tools=len(tools),
            instructions=connection.instructions,
        )

    async def refresh(self, server_id: str) -> MCPConnectResult:
        await self._close_server(server_id)
        return await self.connect(server_id)

    async def list_tools(self, server_id: str) -> list[MCPToolInfo]:
        server = self.get_server(server_id)
        connection = self._connection(server)
        try:
            listing = await connection.list_tools()
        except MCPConnectionError as exc:
            self.store.update_status(server_id, "error", str(exc))
            raise ValidationError(str(exc)) from exc
        tools = self._register_tools(server, connection, list(listing.tools))
        return [self._info(server, adapter) for adapter in tools]

    def all_tools(self) -> list[MCPToolInfo]:
        servers = {server.server_id: server for server in self.store.list()}
        tools = []
        for server_id, adapters in self.adapters.items():
            server = servers.get(server_id)
            if server is None:
                continue
            tools.extend(self._info(server, adapter) for adapter in adapters)
        return tools

    def add_policy(self, server_id: str, request: MCPPolicyRequest) -> MCPPolicy:
        self.get_server(server_id)
        if request.subject_type not in {"default", "user", "role", "org"}:
            raise ValidationError("subject_type must be default, user, role or org")
        return self.store.add_policy(server_id, request)

    def list_policies(self, server_id: str) -> list[MCPPolicy]:
        self.get_server(server_id)
        return self.store.list_policies(server_id)

    def delete_policy(self, server_id: str, policy_id: str) -> bool:
        self.get_server(server_id)
        return self.store.delete_policy(server_id, policy_id)

    async def activate_all(self) -> None:
        servers = [
            server for server in self.store.list()
            if server.status == "connected"
        ]
        if not servers:
            return
        await asyncio.gather(
            *(self.connect(server.server_id) for server in servers),
            return_exceptions=True,
        )

    async def close_all(self) -> None:
        for server_id in list(self.connections):
            await self._close_server(server_id)

    def _connection(self, server: MCPServerConfig) -> MCPServerConnection:
        existing = self.connections.get(server.server_id)
        if existing is not None:
            return existing
        if server.transport == "http":
            connection = MCPServerConnection.http(
                server.name,
                server.url,
                connect_timeout=self.settings.mcp_connect_timeout,
                operation_timeout=self.settings.mcp_operation_timeout,
            )
        else:
            connection = MCPServerConnection.stdio(
                server.name,
                server.command,
                list(server.args),
                dict(server.env),
                connect_timeout=self.settings.mcp_connect_timeout,
                operation_timeout=self.settings.mcp_operation_timeout,
            )
        self.connections[server.server_id] = connection
        return connection

    def _register_tools(
        self,
        server: MCPServerConfig,
        connection: MCPServerConnection,
        tools: list,
    ) -> list[MCPToolAdapter]:
        for existing in self.adapters.get(server.server_id, []):
            self.registry.unregister(existing.metadata.name)
        adapters = []
        for tool in tools:
            remote_name = str(getattr(tool, "name", ""))
            if not remote_name:
                continue
            input_schema = getattr(tool, "input_schema", None)
            output_schema = getattr(tool, "output_schema", None)
            qualified = self._qualified(server, remote_name)
            adapter = MCPToolAdapter(
                server_id=server.server_id,
                server_name=server.name,
                name=remote_name,
                qualified_name=qualified,
                description=str(getattr(tool, "description", "") or ""),
                input_schema=input_schema,
                output_schema=output_schema,
                connection=connection,
                policy_check=lambda name, context, sid=server.server_id: self._allowed(
                    sid, name, context
                ),
            )
            self.registry.register_or_replace(adapter)
            adapters.append(adapter)
        self.adapters[server.server_id] = adapters
        return adapters

    def _allowed(self, server_id: str, tool_name: str, context: ToolContext) -> bool:
        server = self.store.get(server_id)
        if server is None:
            return False
        return is_allowed(
            server,
            self.store.list_policies(server_id),
            tool_name,
            context,
        )

    async def _close_server(self, server_id: str) -> None:
        connection = self.connections.pop(server_id, None)
        if connection is not None:
            await connection.close()
        for adapter in self.adapters.pop(server_id, []):
            self.registry.unregister(adapter.metadata.name)

    @staticmethod
    def _info(server: MCPServerConfig, adapter: MCPToolAdapter) -> MCPToolInfo:
        return MCPToolInfo(
            server_id=server.server_id,
            server_name=server.name,
            name=adapter.remote_name,
            qualified_name=adapter.metadata.name,
            description=adapter.metadata.description,
            input_schema=adapter.input_schema,
            output_schema=adapter.output_schema,
        )

    @staticmethod
    def _qualified(server: MCPServerConfig, tool_name: str) -> str:
        server_slug = _SLUG.sub("_", server.name.lower()).strip("_") or "server"
        tool_slug = _SLUG.sub("_", tool_name.lower()).strip("_") or "tool"
        if not server_slug[0].isalpha():
            server_slug = f"server_{server_slug}"
        if not tool_slug[0].isalpha():
            tool_slug = f"tool_{tool_slug}"
        return f"mcp_{server_slug}.{tool_slug}"
