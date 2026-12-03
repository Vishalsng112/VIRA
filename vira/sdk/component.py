"""Public component base classes and provider protocols."""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from vira.core.component import Component, ComponentContext, Health
from vira.core.component_manifest import Manifest


class ServiceComponent:
    """Base for a service that exposes one or more ports."""

    manifest: Manifest
    _ctx: Any = None
    _running: bool = False

    async def validate(self) -> None:
        self.manifest.validate()

    async def start(self, ctx: ComponentContext) -> None:
        self._ctx = ctx
        self._running = True

    async def drain(self, deadline_seconds: float) -> None:
        return None

    async def stop(self) -> None:
        self._running = False
        self._ctx = None

    def health(self) -> Health:
        return Health.healthy() if self._running else Health.degraded(
            "service not started")

    def port(self) -> Any:
        return self


@runtime_checkable
class ToolProvider(Protocol):
    manifest: Manifest

    async def tools(self) -> list[Any]: ...

    async def invoke(self, name: str, arguments: dict,
                     context: Any = None) -> Any: ...


@runtime_checkable
class RouteProvider(Protocol):
    manifest: Manifest

    def router(self, services: Any = None) -> Any: ...


class BaseToolProvider(ServiceComponent):
    """Convenience base for in-process SDK tool providers."""

    async def tools(self) -> list[Any]:
        return []

    async def invoke(self, name: str, arguments: dict,
                     context: Any = None) -> Any:
        raise KeyError(name)


class BaseRouteProvider(ServiceComponent):
    """Convenience base for SDK route providers."""

    def router(self, services: Any = None) -> Any:
        raise NotImplementedError


__all__ = [
    "BaseRouteProvider",
    "BaseToolProvider",
    "Component",
    "ComponentContext",
    "Health",
    "RouteProvider",
    "ServiceComponent",
    "ToolProvider",
]
