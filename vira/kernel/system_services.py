"""Kernel-owned health and event logging services."""
from __future__ import annotations

import asyncio

from loguru import logger

from vira.kernel.component import ComponentContext
from vira.sdk import Capability, Manifest, ServiceComponent


class HealthService(ServiceComponent):
    manifest = Manifest(
        id="service.health",
        kind="service",
        version="1.0.0",
        provides=(Capability("health", version=1, kind="port"),),
    )

    def __init__(self, event_bus=None, interval: float = 10.0) -> None:
        self.event_bus = event_bus
        self.interval = max(1.0, float(interval))

    async def start(self, ctx: ComponentContext) -> None:
        await super().start(ctx)
        ctx.services.provide("health", self, owner=ctx.component_id)
        ctx.scope.spawn(self._loop(), name="health.heartbeat")

    async def _loop(self) -> None:
        while self._running:
            await asyncio.sleep(self.interval)
            if self.event_bus is None or not self._running:
                return
            try:
                from vira.kernel.events import Event
                await self.event_bus.publish(Event(
                    "kernel.heartbeat", {"running": True}, source="health"))
            except Exception as exc:
                logger.debug("health heartbeat failed: {}", exc)


class LoggerService(ServiceComponent):
    manifest = Manifest(
        id="service.logger",
        kind="service",
        version="1.0.0",
        provides=(Capability("event.logger", version=1, kind="port"),),
    )

    def __init__(self, event_bus=None) -> None:
        self.event_bus = event_bus
        self._subscription_id = None

    async def start(self, ctx: ComponentContext) -> None:
        await super().start(ctx)
        ctx.services.provide("event.logger", self, owner=ctx.component_id)
        if self.event_bus is not None:
            self._subscription_id = self.event_bus.subscribe_all(
                self._on_event, component_id=ctx.component_id)

    async def stop(self) -> None:
        if self.event_bus is not None and self._subscription_id is not None:
            await self.event_bus.unsubscribe(self._subscription_id)
            self._subscription_id = None
        await super().stop()

    async def _on_event(self, event) -> None:
        logger.trace("Event received: {} from {}", event.type, event.source)
