# vira/tools/mcp/connection.py
"""Owns the actual connection lifecycle to an MCP server."""
from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from typing import Any, Dict, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client


class MCPConnectionError(RuntimeError):
    """The MCP server could not be reached or failed mid-session."""


class MCPServerConnection:
    """A live connection to one MCP server, over stdio or streamable HTTP.

    Connections are lazy, bounded and self-healing: initialization is wrapped in
    a timeout, and a failed tool call closes the broken session and retries once
    on a fresh connection.
    """

    def __init__(
        self,
        name: str,
        *,
        connect_timeout: float = 10.0,
        operation_timeout: float = 60.0,
    ):
        self.name = name
        self.connect_timeout = max(0.05, float(connect_timeout))
        self.operation_timeout = max(0.05, float(operation_timeout))
        self.session: Optional[ClientSession] = None
        self.instructions: str = ""
        self._exit_stack: Optional[AsyncExitStack] = None
        self._connector = None  # set by .stdio()/.http(), called in connect()

    @classmethod
    def stdio(
        cls,
        name: str,
        command: str,
        args: Optional[list[str]] = None,
        env: Optional[Dict[str, str]] = None,
        *,
        connect_timeout: float = 10.0,
        operation_timeout: float = 60.0,
    ) -> "MCPServerConnection":
        """Configure a connection to a server launched as a subprocess
        speaking MCP over stdio (the most common case for local tool servers,
        e.g. `npx -y @modelcontextprotocol/server-filesystem /path`)."""
        conn = cls(name, connect_timeout=connect_timeout,
                   operation_timeout=operation_timeout)
        params = StdioServerParameters(command=command, args=args or [], env=env)

        async def _connect(stack: AsyncExitStack) -> ClientSession:
            read, write = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(read, write))
            return session

        conn._connector = _connect
        return conn

    @classmethod
    def http(
        cls,
        name: str,
        url: str,
        *,
        connect_timeout: float = 10.0,
        operation_timeout: float = 60.0,
    ) -> "MCPServerConnection":
        """Configure a connection to a server exposed as Streamable HTTP."""
        conn = cls(name, connect_timeout=connect_timeout,
                   operation_timeout=operation_timeout)

        async def _connect(stack: AsyncExitStack) -> ClientSession:
            read, write = await stack.enter_async_context(
                streamable_http_client(url)
            )
            session = await stack.enter_async_context(ClientSession(read, write))
            return session

        conn._connector = _connect
        return conn

    async def connect(self) -> ClientSession:
        if self.session is not None:
            return self.session
        if self._connector is None:
            raise RuntimeError(
                f"MCPServerConnection '{self.name}' was not configured; "
                "use MCPServerConnection.stdio(...) or .http(...)"
            )
        self._exit_stack = AsyncExitStack()
        try:
            session = await asyncio.wait_for(
                self._connector(self._exit_stack), timeout=self.connect_timeout
            )
            result = await asyncio.wait_for(
                session.initialize(), timeout=self.connect_timeout
            )
            self.instructions = str(
                getattr(result, "instructions", "") or "")
        except Exception as exc:  # noqa: BLE001 - connection boundary
            await self._reset()
            raise MCPConnectionError(
                f"MCP server '{self.name}' failed to initialize within "
                f"{self.connect_timeout:g}s: {exc}"
            ) from exc
        self.session = session
        return session

    async def _reset(self) -> None:
        stack, self._exit_stack = self._exit_stack, None
        self.session = None
        if stack is None:
            return
        try:
            await asyncio.wait_for(stack.aclose(), timeout=5.0)
        except Exception:  # noqa: BLE001 - cleanup must not mask the real error
            pass

    async def call_tool(
        self,
        name: str,
        arguments: Optional[Dict[str, Any]] = None,
        *,
        timeout: Optional[float] = None,
    ):
        """Call a tool, reconnecting once if the server crashed or went away."""
        operation_timeout = self.operation_timeout if timeout is None else timeout
        last_error: Optional[Exception] = None
        for attempt in range(2):
            try:
                session = await self.connect()
                return await asyncio.wait_for(
                    session.call_tool(name, arguments=arguments or {}),
                    timeout=operation_timeout,
                )
            except Exception as exc:  # noqa: BLE001 - MCP boundary
                last_error = exc
                await self._reset()
                if attempt == 0:
                    continue
        raise MCPConnectionError(
            f"MCP server '{self.name}' failed after reconnecting: {last_error}"
        ) from last_error

    async def close(self) -> None:
        await self._reset()

    async def __aenter__(self) -> "MCPServerConnection":
        await self.connect()
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.close()
