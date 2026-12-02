"""Reusable tool policy and discovery for agents.

Every agent gets the same behaviour: discover registered local and MCP tools,
apply an allow/deny/pinned policy, build one catalog, select a small relevant
set, and execute with the right permission action.  Before this module each
agent reimplemented that logic, which is how read-only tools ended up being
called with the wrong action and MCP tools were only half connected.
"""
from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatch
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from vira.tooling.catalog import ToolCatalog
from vira.tooling.policy import ToolPolicy


class Toolbox:
    """Live view of the tools an agent may use."""

    def __init__(self, runtime, policy: Optional[ToolPolicy] = None):
        self.runtime = runtime
        self.policy = policy or ToolPolicy()
        self._specs: List[Dict[str, Any]] = []
        self._catalog = ToolCatalog([])
        self._version = -1
        self._names: List[str] = []
        self.refresh(force=True)

    # ------------------------------------------------------------------ state
    def _executor(self):
        return getattr(self.runtime, "tool_executor", None)

    def _legacy_registry(self):
        """Fallback for old test doubles; the live path uses the catalog port."""
        return getattr(self._executor(), "_registry", None)

    def registry_version(self) -> int:
        executor = self._executor()
        version = getattr(executor, "version", None)
        if isinstance(version, int):
            return version
        try:
            return int(getattr(self._legacy_registry(), "version", 0))
        except Exception:
            return 0

    def _spec_for(self, name: str) -> Optional[Dict[str, Any]]:
        executor = self._executor()
        resolver = getattr(executor, "tool_spec", None)
        if callable(resolver):
            spec = resolver(name)
            if spec is not None:
                return spec
        registry = self._legacy_registry()
        tool = registry.get(name) if registry is not None else None
        if tool is None:
            return {"name": name, "title": name,
                    "description": "No description",
                    "parameters": {}, "provider": "local",
                    "category": _category(name, tool), "tags": [],
                    "aliases": [], "side_effects": "write",
                    "capabilities": [], "environment": "host",
                    "resource_kind": "none", "risk": "low",
                    "actions": [], "idempotent": True}
        return {
            "name": name,
            "title": getattr(tool, "title", name),
            "description": getattr(tool, "description", "No description"),
            "when_to_use": getattr(tool, "when_to_use", ""),
            "when_not_to_use": getattr(tool, "when_not_to_use", ""),
            "parameters": (tool.get_schema()
                           if hasattr(tool, "get_schema") else {}),
            "provider": getattr(tool, "server_name", None) or "local",
            "category": _category(name, tool),
            "tags": [str(item) for item in (getattr(tool, "tags", ()) or ())],
            "aliases": [str(item) for item in (getattr(tool, "aliases", ()) or ())],
            "side_effects": str(getattr(
                getattr(tool, "side_effects", None), "value",
                getattr(tool, "side_effects", None) or "write")),
            "capabilities": [str(item) for item in
                             (getattr(tool, "capabilities", ()) or ())],
            "environment": str(getattr(tool, "environment", "host") or "host"),
            "resource_kind": str(getattr(tool, "resource_kind", "none") or "none"),
            "risk": str(getattr(tool, "risk", "low") or "low"),
            "actions": list(getattr(
                getattr(tool, "permissions", None), "actions", []) or []),
            "idempotent": bool(getattr(tool, "idempotent", True)),
        }

    def refresh(self, force: bool = False) -> bool:
        """Reload tool specs when the catalog changed. Returns True if reloaded."""
        version = self.registry_version()
        if not force and version == self._version and self._specs:
            return False
        executor = self._executor()
        names: List[str] = []
        if executor is not None:
            try:
                names = list(executor.list_tools())
            except Exception:
                names = []
        specs: List[Dict[str, Any]] = []
        for name in names:
            if not self.policy.exposes(name):
                continue
            spec = self._spec_for(name)
            if spec is not None:
                specs.append(spec)
        self._names = [spec["name"] for spec in specs]
        self._specs = specs
        self._catalog = ToolCatalog(specs)
        self._version = version
        return True

    # --------------------------------------------------------------- accessors
    @property
    def specs(self) -> List[Dict[str, Any]]:
        self.refresh()
        return list(self._specs)

    @property
    def names(self) -> List[str]:
        self.refresh()
        return list(self._names)

    @property
    def catalog(self) -> ToolCatalog:
        self.refresh()
        return self._catalog

    @property
    def pinned(self) -> List[str]:
        return [name for name in self.names if self.policy.is_pinned(name)]

    def get(self, name: str) -> Optional[Dict[str, Any]]:
        self.refresh()
        return next((spec for spec in self._specs if spec["name"] == name), None)

    def select(self, query: str, limit: int = 8,
               required: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
        available = set(self.names)
        needed = [name for name in (required or []) if name in available]
        needed += [name for name in self.pinned if name not in needed]
        return self.catalog.select(
            query, limit=limit, required=needed, allowed=self.names
        )

    def search(self, query: str, limit: int = 8):
        return self.catalog.search(query, limit=limit)

    def describe(self) -> Dict[str, Any]:
        return {
            "names": self.names,
            "pinned": self.pinned,
            "expose": list(self.policy.expose) if self.policy.expose else None,
            "count": len(self._specs),
        }

    # -------------------------------------------------------------- execution
    async def call(self, agent_id: str, name: str, **params) -> Any:
        """Execute a tool through the runtime with the correct action."""
        if not self.policy.exposes(name):
            raise PermissionError(f"tool '{name}' is not allowed for this agent")
        params.pop("tool_name", None)
        params.pop("required_action", None)
        return await self.runtime.use_tool(
            agent_id, name, required_action=self._preferred_action(name), **params)

    def _preferred_action(self, name: str) -> Optional[str]:
        resolver = getattr(self.runtime, "tool_actions", None)
        actions = resolver(name) if callable(resolver) else None
        if actions is None:
            executor = self._executor()
            resolver = getattr(executor, "tool_actions", None)
            actions = resolver(name) if callable(resolver) else None
        if actions is None:
            registry = self._legacy_registry()
            tool = registry.get(name) if registry is not None else None
            actions = getattr(getattr(tool, "permissions", None), "actions", []) or []
        return _preferred_action(actions)


def _preferred_action(actions: Any) -> Optional[str]:
    actions = list(actions or [])
    for candidate in ("execute", "write", "read"):
        if candidate in actions:
            return candidate
    return actions[0] if actions else None


def _category(name: str, tool) -> str:
    if "." in name:
        return "mcp"
    return "local"
