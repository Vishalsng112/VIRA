"""Event ports that connect components to the Phase 2 event plane."""
from __future__ import annotations

from typing import Any

from vira.platform.events import Event


class EventBusPort:
    """Adapt the new ``EventBus`` to the narrow ``EventPort`` protocol."""

    def __init__(self, bus: Any, source: str = "component") -> None:
        self.bus = bus
        self.source = source

    async def publish(self, event_type: str, data: Any = None) -> int:
        return await self.bus.publish(Event(
            type=event_type,
            data=data,
            source=self.source,
        ))
