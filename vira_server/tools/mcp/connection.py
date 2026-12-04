"""MCP client connection lifecycle over stdio and streamable HTTP."""

from __future__ import annotations

import asyncio
import os
from contextlib import AsyncExitStack
from typing import Any


class MCPConnectionError(RuntimeError):
    """An MCP server could not be reached or failed mid-session."""


class MCPServerConnection:
    def __init__(
        self,
        name: str,
        connect_timeout: float = 10.0,
        operation_timeout: float = 60.0,
    ) -> None:
        self.name = name
        self.connect_timeout = max(0.05, float(connect_timeout))
        self.operation_timeout = max(0.05, float(operation_timeout))
        self.session = None
        self.instructions = ""
        self._exit_stack: AsyncExitStack | None = None
        self._connector = None

    @classmethod
    def stdio(
        cls,
        name: str,
        command: str,
        args: list[str] | None = None,
        env: dict[str, str] | None = None,
        connect_timeout: float = 10.0,
        operation_timeout: float = 60.0,
    ) -> "MCPServerConnection":
        connection = cls(name, connect_timeout, operation_timeout)

        async def connect(stack: AsyncExitStack):
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client

            merged_env = {**os.environ, **env} if env else None
            params = StdioServerParameters(
                command=command,
                args=args or [],
                env=merged_env,
            )
            read, write = await stack.enter_async_context(stdio_client(params))
            return await stack.enter_async_context(ClientSession(read, write))

        connection._connector = connect
        return connection

    @classmethod
    def http(
        cls,
        name: str,
        url: str,
        connect_timeout: float = 10.0,
        operation_timeout: float = 60.0,
    ) -> "MCPServerConnection":
        connection = cls(name, connect_timeout, operation_timeout)

        async def connect(stack: AsyncExitStack):
            from mcp import ClientSession
            from mcp.client.streamable_http import streamable_http_client

            read, write = await stack.enter_async_context(streamable_http_client(url))
            return await stack.enter_async_context(ClientSession(read, write))

        connection._connector = connect
        return connection

    async def connect(self):
        if self.session is not None:
            return self.session
        if self._connector is None:
            raise MCPConnectionError(
                f"MCP server {self.name} has no configured transport"
            )
        self._exit_stack = AsyncExitStack()
        try:
            session = await asyncio.wait_for(
                self._connector(self._exit_stack),
                timeout=self.connect_timeout,
            )
            result = await asyncio.wait_for(
                session.initialize(),
                timeout=self.connect_timeout,
            )
            self.instructions = str(getattr(result, "instructions", "") or "")
        except Exception as exc:
            await self._reset()
            raise MCPConnectionError(
                f"MCP server {self.name} failed to initialize: {exc}"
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
        except Exception:
            pass

    async def list_tools(self):
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                session = await self.connect()
                return await asyncio.wait_for(
                    session.list_tools(),
                    timeout=self.operation_timeout,
                )
            except Exception as exc:
                last_error = exc
                await self._reset()
                if attempt == 0:
                    continue
        raise MCPConnectionError(
            f"MCP server {self.name} failed after reconnecting: {last_error}"
        ) from last_error

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        timeout: float | None = None,
    ):
        operation_timeout = self.operation_timeout if timeout is None else timeout
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                session = await self.connect()
                return await asyncio.wait_for(
                    session.call_tool(name, arguments=arguments or {}),
                    timeout=operation_timeout,
                )
            except Exception as exc:
                last_error = exc
                await self._reset()
                if attempt == 0:
                    continue
        raise MCPConnectionError(
            f"MCP server {self.name} failed after reconnecting: {last_error}"
        ) from last_error

    async def close(self) -> None:
        await self._reset()

    async def __aenter__(self) -> "MCPServerConnection":
        await self.connect()
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.close()
