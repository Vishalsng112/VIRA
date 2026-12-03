"""Device insights service component."""
from __future__ import annotations

from typing import Any, Dict, List

from vira.core.component import ComponentContext
from vira.sdk import Capability, Manifest, ServiceComponent

from vira.devices.insights.rollup import list_daily, refresh_daily
from vira.devices.insights.service import summarize_device
from vira.devices.insights.v2 import build_fleet, build_summary, build_trends


class InsightsService(ServiceComponent):
    manifest = Manifest(
        id="service.insights",
        kind="service",
        version="1.0.0",
        provides=(Capability("insights", version=1, kind="port"),),
        permissions=("insights.read",),
    )

    async def start(self, ctx: ComponentContext) -> None:
        await super().start(ctx)
        ctx.services.provide("insights", self, owner=ctx.component_id)

    def summarize_device(self, device_id: str, days: int = 7,
                         include_apps: bool = True) -> Dict[str, Any]:
        return summarize_device(device_id, days, include_apps)

    def build_summary(self, device_id: str, days: int = 7,
                      include_apps: bool = True,
                      user_id: int | None = None) -> Dict[str, Any]:
        return build_summary(device_id, days, include_apps=include_apps,
                             user_id=user_id)

    def build_trends(self, device_id: str, days: int = 14) -> Dict[str, Any]:
        return build_trends(device_id, days)

    def build_fleet(self, days: int = 7,
                    include_apps: bool = False) -> Dict[str, Any]:
        return build_fleet(days, include_apps=include_apps)

    def list_daily(self, device_id: str, days: int = 7) -> List[Dict[str, Any]]:
        return list_daily(device_id, days)

    def refresh_daily(self, days: int = 3) -> int:
        return refresh_daily(days)


def insights_component() -> InsightsService:
    return InsightsService()
