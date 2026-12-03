"""Memory service component."""
from __future__ import annotations

from typing import Any, List

from vira.core.component import ComponentContext
from vira.sdk import Capability, Manifest, ServiceComponent

from vira.knowledge.memory.manager import MemoryManager


class MemoryService(ServiceComponent):
    manifest = Manifest(
        id="service.memory",
        kind="memory",
        version="1.0.0",
        provides=(Capability("memory", version=1, kind="port"),),
        permissions=("memory.read", "memory.write"),
    )

    def __init__(self) -> None:
        self.manager = MemoryManager()
        self._events = None

    async def start(self, ctx: ComponentContext) -> None:
        await super().start(ctx)
        self._events = ctx.events
        ctx.services.provide("memory", self, owner=ctx.component_id)

    async def _emit(self, event_type: str, data: dict) -> None:
        if self._events is not None:
            await self._events.publish(event_type, data)

    async def store(self, content: str, **kwargs) -> str:
        memory_id = await self.manager.store(content, **kwargs)
        await self._emit("memory.stored", {
            "memory_id": memory_id,
            "user_id": kwargs.get("user_id"),
            "memory_type": kwargs.get("memory_type"),
        })
        return memory_id

    async def retrieve(self, query: str, **kwargs) -> List[Any]:
        return await self.manager.retrieve(query, **kwargs)

    async def summarize(self, **kwargs) -> str:
        return await self.manager.summarize(**kwargs)

    async def delete(self, memory_id: str, **kwargs) -> bool:
        deleted = await self.manager.delete(memory_id, **kwargs)
        if deleted:
            await self._emit("memory.deleted", {
                "memory_id": memory_id, "user_id": kwargs.get("user_id")})
        return deleted

    async def export(self, user_id: int, limit: int = 10000) -> List[Any]:
        return await self.manager.export(user_id, limit=limit)

    async def delete_all(self, user_id: int) -> int:
        count = await self.manager.delete_all(user_id)
        await self._emit("memory.deleted_all", {
            "user_id": user_id, "count": count})
        return count

    async def compact(self, **kwargs) -> int:
        count = await self.manager.compact(**kwargs)
        await self._emit("memory.compacted", {
            "user_id": kwargs.get("user_id"), "count": count})
        return count


def memory_component() -> MemoryService:
    return MemoryService()
