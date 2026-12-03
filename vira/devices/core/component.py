"""Device and ingestion service components."""
from __future__ import annotations

from typing import Any, Dict, Optional

from vira.core.component import ComponentContext
from vira.sdk import Capability, Manifest, ServiceComponent

from vira.devices.core.ingestion import EventIngestionService
from vira.devices.core.policy import EventPolicy
from vira.devices.core.service import DeviceService


class DeviceServiceComponent(ServiceComponent):
    manifest = Manifest(
        id="service.device",
        kind="device",
        version="1.0.0",
        provides=(Capability("device", version=1, kind="port"),),
        permissions=("device.read", "device.write", "device.manage"),
    )

    def __init__(self, policy: Optional[EventPolicy] = None,
                 credential_ttl_days: Optional[int] = 365) -> None:
        self.service = DeviceService(policy, credential_ttl_days)

    async def start(self, ctx: ComponentContext) -> None:
        await super().start(ctx)
        ctx.services.provide("device", self, owner=ctx.component_id)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.service, name)


class IngestionServiceComponent(ServiceComponent):
    manifest = Manifest(
        id="service.ingestion",
        kind="service",
        version="1.0.0",
        provides=(Capability("ingestion", version=1, kind="port"),),
        permissions=("device.events.write",),
    )

    def __init__(self, policy: Optional[EventPolicy] = None,
                 dispatch=None, kick_outbox=None) -> None:
        self.service = EventIngestionService(
            policy, dispatch=dispatch, kick_outbox=kick_outbox)

    async def start(self, ctx: ComponentContext) -> None:
        await super().start(ctx)
        ctx.services.provide("ingestion", self, owner=ctx.component_id)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.service, name)


def device_component(policy: Optional[EventPolicy] = None,
                     credential_ttl_days: Optional[int] = 365
                     ) -> DeviceServiceComponent:
    return DeviceServiceComponent(policy, credential_ttl_days)


def ingestion_component(policy: Optional[EventPolicy] = None,
                        dispatch=None, kick_outbox=None
                        ) -> IngestionServiceComponent:
    return IngestionServiceComponent(policy, dispatch, kick_outbox)
