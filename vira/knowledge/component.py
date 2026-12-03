"""Knowledge service component."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from vira.kernel.component import ComponentContext
from vira.sdk import Capability, Manifest, ServiceComponent

from . import factory, service
from .store import set_store


class KnowledgeService(ServiceComponent):
    manifest = Manifest(
        id="service.knowledge",
        kind="knowledge",
        version="1.0.0",
        provides=(
            Capability("knowledge.read", version=1, kind="port"),
            Capability("knowledge.persist", version=1, kind="port"),
            Capability("knowledge.admin", version=1, kind="port"),
        ),
        permissions=("knowledge.read", "knowledge.write", "knowledge.promote"),
    )

    def __init__(self, settings: Optional[Dict[str, Any]] = None) -> None:
        self.settings = settings
        self.store = None

    async def start(self, ctx: ComponentContext) -> None:
        if self.settings is not None:
            self.store = factory.create_store(self.settings)
            set_store(self.store)
        await super().start(ctx)
        for capability in ("knowledge.read", "knowledge.persist",
                           "knowledge.admin"):
            ctx.services.provide(capability, self, owner=ctx.component_id)

    async def search(self, query: str, **kwargs) -> List[Dict[str, Any]]:
        return await service.search(query, **kwargs)

    async def list_items(self, **kwargs) -> List[Dict[str, Any]]:
        return await service.list_items(**kwargs)

    async def write(self, content: str, **kwargs) -> Dict[str, Any]:
        return await service.write(content, **kwargs)

    async def correct(self, item_id: str, content: str,
                      **kwargs) -> Dict[str, Any]:
        return await service.correct(item_id, content, **kwargs)

    async def promote(self, item_id: str, **kwargs) -> Dict[str, Any]:
        return await service.promote(item_id, **kwargs)

    def revisions(self, item_id: str) -> List[Dict[str, Any]]:
        return service.revisions(item_id)

    def deprecate(self, item_id: str, **kwargs) -> bool:
        return service.deprecate(item_id, **kwargs)


def knowledge_component(settings: Optional[Dict[str, Any]] = None) -> KnowledgeService:
    return KnowledgeService(settings)
