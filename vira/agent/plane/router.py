"""Event router backed by the O(1) agent directory."""
from __future__ import annotations

from typing import Any, Optional

from loguru import logger

from vira.core.component import ComponentContext, Health
from vira.platform.events import Event
from vira.core.component_manifest import Manifest

from vira.agent.plane.directory import AgentDirectory
from vira.agent.plane.scheduler import AgentScheduler


class AgentRouter:
    def __init__(self, bus: Any, directory: AgentDirectory,
                 scheduler: AgentScheduler,
                 component_id: str = "core.agent_router",
                 agent_message_bus: Any = None) -> None:
        self._bus = bus
        self._directory = directory
        self._scheduler = scheduler
        self._component_id = component_id
        self._agent_message_bus = agent_message_bus
        self._subscription_id: Optional[str] = None
        self._message_subscribed = False
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    async def start(self) -> None:
        if self._running:
            return
        self._subscription_id = self._bus.subscribe_all(
            self._on_event, component_id=self._component_id)
        if self._agent_message_bus is not None:
            await self._agent_message_bus.subscribe(
                "*", self._on_agent_message)
            self._message_subscribed = True
        self._running = True

    async def stop(self, timeout: float = 5.0) -> None:
        self._running = False
        if self._subscription_id is not None:
            await self._bus.unsubscribe(
                self._subscription_id, drain=True, timeout=timeout)
            self._subscription_id = None
        if self._message_subscribed and self._agent_message_bus is not None:
            await self._agent_message_bus.unsubscribe(
                "*", self._on_agent_message)
            self._message_subscribed = False

    async def _on_event(self, event: Any) -> None:
        if not self._running:
            return
        snapshot = self._directory.snapshot
        candidates = snapshot.for_event(str(getattr(event, "type", "")))
        if not candidates:
            return
        for record in candidates:
            if not record.enabled:
                continue
            try:
                allowed = await record.agent.can_handle(event)
            except Exception as exc:
                logger.error("agent {} can_handle failed: {}",
                             record.agent_id, exc)
                continue
            if not allowed:
                continue
            self._scheduler.submit(record, event)

    async def _on_agent_message(self, message: Any) -> None:
        if not self._running:
            return
        if getattr(message, "type", "") == "agent.response":
            data = getattr(message, "data", None)
            owner = data.get("user_id") if isinstance(data, dict) else None
            await self._bus.publish(Event(
                type=message.type,
                data=data,
                source=getattr(message, "sender_agent_id", None) or "agent",
                actor_user_id=(owner if isinstance(owner, int)
                               else getattr(message, "actor_user_id", None)),
                correlation_id=getattr(message, "correlation_id", None),
                device_id=getattr(message, "device_id", None),
            ))
        await self._route_message(message)

    async def _route_message(self, message: Any) -> None:
        snapshot = self._directory.snapshot
        candidates = snapshot.for_event(str(getattr(message, "type", "")))
        if candidates and getattr(message, "target_agent_ids", None) is not None:
            targets = set(message.target_agent_ids)
            candidates = tuple(
                record for record in candidates
                if record.agent_id in targets)
        if candidates and getattr(message, "exclude_sender", False):
            sender = getattr(message, "sender_agent_id", None)
            if sender:
                candidates = tuple(
                    record for record in candidates
                    if record.agent_id != sender)
        for record in candidates:
            if not record.enabled:
                continue
            try:
                allowed = await record.agent.can_handle(message)
            except Exception as exc:
                logger.error("agent {} can_handle failed: {}",
                             record.agent_id, exc)
                continue
            if allowed:
                self._scheduler.submit(record, message)


class AgentRouterComponent:
    def __init__(self, router: AgentRouter,
                 component_id: str = "core.agent_router") -> None:
        self.router = router
        self.manifest = Manifest(
            id=component_id,
            kind="module",
            version="1.0.0",
            provides=("agent.router",),
            consumes_events=("*",),
        )
        self._health = Health.unknown

    async def validate(self) -> None:
        self.manifest.validate()

    async def start(self, ctx: ComponentContext) -> None:
        await self.router.start()
        self._health = Health.healthy()

    async def drain(self, deadline_seconds: float) -> None:
        return None

    async def stop(self) -> None:
        await self.router.stop()
        self._health = Health.unknown

    def health(self) -> Health:
        if not self.router.running:
            return Health.degraded("router not running")
        return self._health
