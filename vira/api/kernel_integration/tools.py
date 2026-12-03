"""Expose domain tool packs as versioned tool-provider components."""
from __future__ import annotations

from typing import Any, Iterable, List, Optional, Sequence, Tuple

from vira.core.component import ComponentContext, Health
from vira.core.component_manifest import Manifest, Requirement
from vira.tools.core.contract import BaseTool
from vira.tools.core.manifest import ServerManifest
from vira.tools.core.registry import ToolRegistry


def _tool_name(tool: Any) -> str:
    if isinstance(tool, type) and issubclass(tool, BaseTool):
        return tool.qualified_name()
    if isinstance(tool, BaseTool):
        return type(tool).qualified_name()
    name = str(getattr(tool, "qualified_name", "") or getattr(tool, "name", ""))
    if not name:
        raise ValueError(f"tool has no qualified name: {tool!r}")
    return name


def _tool_metadata(tool: Any):
    metadata = getattr(tool, "metadata", None)
    if callable(metadata):
        return metadata()
    return None


def tool_provider_manifest(server: ServerManifest,
                           tools: Sequence[Any],
                           *,
                           component_id: Optional[str] = None,
                           version: Optional[str] = None) -> Manifest:
    names: List[str] = []
    permissions = set()
    for tool in tools:
        name = _tool_name(tool)
        if "." not in name:
            raise ValueError(f"tool name must be qualified: {name!r}")
        names.append(name)
        metadata = _tool_metadata(tool)
        if metadata is not None:
            permissions.update(str(item) for item in metadata.capabilities)
            actions = getattr(metadata.permissions, "actions", ()) or ()
            permissions.update(str(item) for item in actions)
    return Manifest(
        id=component_id or f"toolprovider.{server.id}",
        kind="tool_provider",
        version=version or server.version,
        provides=tuple(sorted(dict.fromkeys(names))),
        requires=(Requirement("tool.catalog", ">=1"),),
        permissions=tuple(sorted(permissions)),
    )


class ToolProviderComponent:
    """Register a domain tool pack while running; remove it when stopped."""

    def __init__(self, manifest: Manifest, server: ServerManifest,
                 tools: Sequence[Any], registry: ToolRegistry) -> None:
        self.manifest = manifest
        self.server = server
        self._tools = list(tools)
        self._registry = registry
        self._registered: List[str] = []
        self._health = Health.unknown

    @property
    def registered(self) -> Tuple[str, ...]:
        return tuple(self._registered)

    async def validate(self) -> None:
        self.manifest.validate()
        if not self._tools:
            raise ValueError(f"{self.manifest.id}: no tools declared")
        for tool in self._tools:
            name = _tool_name(tool)
            if name not in self.manifest.provides:
                raise ValueError(
                    f"{self.manifest.id}: tool {name!r} is not in provides")

    async def start(self, ctx: ComponentContext) -> None:
        added: List[str] = []
        try:
            for tool in self._tools:
                name = _tool_name(tool)
                if self._registry.get(name) is not None:
                    raise RuntimeError(
                        f"{self.manifest.id}: tool {name!r} is already registered")
                self._registry.register(tool, owner=self.manifest.id)
                added.append(name)
        except Exception:
            for name in reversed(added):
                self._registry.unregister(name, owner=self.manifest.id)
            raise
        self._registered = added
        self._health = Health.healthy()

    async def drain(self, deadline_seconds: float) -> None:
        return None

    async def stop(self) -> None:
        for name in reversed(self._registered):
            self._registry.unregister(name, owner=self.manifest.id)
        self._registered = []
        self._health = Health.unknown

    def health(self) -> Health:
        if not self._registered:
            return Health.degraded("provider not running")
        missing = [name for name in self._registered
                   if self._registry.get(name) is None]
        if missing:
            return Health.degraded("missing tools: " + ", ".join(sorted(missing)))
        return self._health


def tool_providers(registry: ToolRegistry,
                   domains: Optional[Iterable[Any]] = None
                   ) -> List[ToolProviderComponent]:
    """Build one provider component per domain tool pack."""
    if domains is None:
        from vira.tools.packs import DOMAINS
        domains = DOMAINS.values()
    result = []
    for domain in domains:
        server = domain.MANIFEST
        tools = list(domain.TOOLS)
        result.append(ToolProviderComponent(
            tool_provider_manifest(server, tools), server, tools, registry))
    return result
