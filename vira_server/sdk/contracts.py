"""Stable component and plugin SDK contracts."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from vira_server.core.contracts import (
    Capability,
    Component,
    ComponentContext,
    Health,
    Manifest,
    StrictModel,
)
from vira_server.tools.contracts import ToolContext, ToolMetadata
from vira_server.tools.tool import BaseTool


class PluginManifest(StrictModel):
    id: str
    name: str
    version: str
    entrypoint: str
    permissions: list[str] = []

    @property
    def capability(self) -> Capability:
        return Capability(name=f"plugin.{self.id}", kind="plugin")


@runtime_checkable
class PluginContext(Protocol):
    plugin_id: str

    def register_tool(self, tool: Any) -> None: ...

    def register_router(self, router: Any) -> None: ...

    def register_route(self, router: Any) -> None: ...

    def register_sensor(self, name: str, factory: Any) -> None: ...

    def register_agent(self, name: str, agent: Any) -> None: ...

    def register_agent_definition(self, definition: Any) -> None: ...


@runtime_checkable
class Plugin(Protocol):
    manifest: PluginManifest

    async def setup(self, context: PluginContext) -> None: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...


__all__ = [
    "BaseTool",
    "Capability",
    "Component",
    "ComponentContext",
    "Health",
    "Manifest",
    "Plugin",
    "PluginContext",
    "PluginManifest",
    "StrictModel",
    "ToolContext",
    "ToolMetadata",
]
