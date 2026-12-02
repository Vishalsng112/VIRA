"""Event ports that connect components to the Phase 2 event plane."""
from __future__ import annotations

from typing import Any, Optional

from vira.kernel.events import Event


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


class LegacyEventPublisher:
    """Give legacy sensors and modules a ``publish(Event)`` surface.

    Sensors built before the rewrite publish the legacy kernel ``Event`` shape.
    This adapter translates those objects onto the new event plane without
    importing the legacy bus into the component.
    """

    def __init__(self, port: Any, source: Optional[str] = None) -> None:
        self.port = port
        self.source = source

    async def publish(self, event: Any) -> int:
        return await self.port.publish(
            getattr(event, "type", "component.event"),
            getattr(event, "data", None),
        )

    async def publish_event(self, event_type: str, data: Any = None) -> int:
        return await self.port.publish(event_type, data)
