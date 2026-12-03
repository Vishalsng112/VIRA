"""HTTP route-provider components."""
from __future__ import annotations

from typing import Any, Callable

from vira.core.component import ComponentContext
from vira.core.component_manifest import Capability, Manifest, RouteContract
from vira.sdk import ServiceComponent


class RouteProvider(ServiceComponent):
    def __init__(self, component_id: str, factory: Callable[[], Any], *,
                 prefix: str = "", auth: str = "user",
                 version: int = 1, description: str = "") -> None:
        self.manifest = Manifest(
            id=component_id,
            kind="route_provider",
            version="1.0.0",
            provides=(Capability(component_id, version=1, kind="route"),),
            routes=(RouteContract(
                prefix or "/", version=version, auth=auth,
                description=description),),
        )
        self._factory = factory
        self._router = None

    async def start(self, ctx: ComponentContext) -> None:
        self._router = self._factory()
        await super().start(ctx)
        ctx.services.provide(
            self.manifest.id, self, owner=ctx.component_id)

    def router(self, services: Any = None):
        if self._router is None:
            self._router = self._factory()
        return self._router


def route_provider(component_id: str, factory: Callable[[], Any], *,
                   prefix: str = "", auth: str = "user",
                   description: str = "") -> RouteProvider:
    return RouteProvider(component_id, factory, prefix=prefix, auth=auth,
                         description=description)
