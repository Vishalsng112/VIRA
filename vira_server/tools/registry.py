"""Tool registry and agent-scoped catalog."""

from __future__ import annotations

import re

from vira_server.tools.contracts import Tool, ToolMetadata

_NAME = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
_TOKEN = re.compile(r"[a-z0-9]+")


class ToolRegistryError(ValueError):
    """Tool registration is invalid."""


class ToolRegistryImpl:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        name = tool.metadata.name
        if not _NAME.match(name):
            raise ToolRegistryError(f"tool name must be namespace.verb: {name}")
        if name in self._tools:
            raise ToolRegistryError(f"tool already registered: {name}")
        self._tools[name] = tool

    def unregister(self, name: str) -> bool:
        return self._tools.pop(name, None) is not None

    def register_or_replace(self, tool: Tool) -> None:
        name = tool.metadata.name
        if not _NAME.match(name):
            raise ToolRegistryError(f"tool name must be namespace.verb: {name}")
        self._tools[name] = tool

    def resolve(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def require(self, name: str) -> Tool:
        tool = self.resolve(name)
        if tool is None:
            raise ToolRegistryError(f"unknown tool: {name}")
        return tool

    def list_tools(self) -> list[ToolMetadata]:
        return [tool.metadata for tool in self._tools.values()]

    def names(self) -> tuple[str, ...]:
        return tuple(self._tools)


class ToolCatalog:
    def __init__(self, registry: ToolRegistryImpl) -> None:
        self.registry = registry

    def list(self, allowed: tuple[str, ...] | None = None) -> list[ToolMetadata]:
        items = self.registry.list_tools()
        if allowed is None:
            return items
        names = set(allowed)
        return [item for item in items if item.name in names]

    def search(self, query: str, limit: int = 8, allowed: tuple[str, ...] | None = None) -> list[ToolMetadata]:
        items = self.list(allowed)
        terms = {token for token in _TOKEN.findall((query or "").lower()) if len(token) > 1}
        if not terms:
            return items[:limit]
        scored = []
        for item in items:
            text = f"{item.name} {item.title} {item.description} {item.when_to_use}".lower()
            overlap = len(terms & set(_TOKEN.findall(text)))
            if overlap:
                scored.append((overlap, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in scored[:limit]]
