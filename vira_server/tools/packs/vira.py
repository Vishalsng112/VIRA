"""VIRA context, insight, statistics and verification tools."""

from __future__ import annotations

from typing import Any

from vira_server.core.contracts import StrictModel
from vira_server.tools.contracts import ToolContext, ToolMetadata, ToolPackManifest
from vira_server.tools.packs.context import PackServices, require_user
from vira_server.tools.tool import BaseTool


class ContextInput(StrictModel):
    pass


class ContextOutput(StrictModel):
    user_id: int
    devices: int = 0
    workspaces: int = 0
    knowledge_items: int = 0
    fleet: dict[str, Any] = {}


class ContextTool(BaseTool[ContextInput, ContextOutput]):
    metadata = ToolMetadata(
        name="vira.context",
        title="VIRA context",
        description="Return a concise summary of the user's VIRA data.",
        when_to_use="Use when the agent needs an overview before acting.",
        capabilities=("vira.read",),
    )
    input_model = ContextInput
    output_model = ContextOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: ContextInput, context: ToolContext) -> ContextOutput:
        user_id = require_user(context)
        devices = self.services.devices.list_devices(user_id)
        workspaces = self.services.workspaces.list_for_user(user_id)
        fleet = self.services.devices.fleet(user_id)
        return ContextOutput(
            user_id=user_id,
            devices=len(devices),
            workspaces=len(workspaces),
            knowledge_items=self.services.knowledge.count_items(user_id),
            fleet=fleet.model_dump(),
        )


class InsightsInput(StrictModel):
    device_id: str = ""
    days: int = 30


class InsightsOutput(StrictModel):
    fleet: dict[str, Any] = {}
    insights: list[dict[str, Any]] = []
    trend: list[dict[str, Any]] = []


class InsightsTool(BaseTool[InsightsInput, InsightsOutput]):
    metadata = ToolMetadata(
        name="vira.insights",
        title="VIRA insights",
        description="Return fleet, device and trend insights.",
        when_to_use="Use for questions about activity or device trends.",
        capabilities=("vira.read",),
    )
    input_model = InsightsInput
    output_model = InsightsOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: InsightsInput, context: ToolContext) -> InsightsOutput:
        user_id = require_user(context)
        fleet = self.services.devices.fleet(user_id).model_dump()
        if not value.device_id:
            return InsightsOutput(fleet=fleet)
        insights = [
            item.model_dump()
            for item in self.services.devices.list_insights(
                user_id, value.device_id, value.days
            )
        ]
        trend = [
            item.model_dump()
            for item in self.services.devices.trend(
                user_id, value.device_id, value.days
            )
        ]
        return InsightsOutput(fleet=fleet, insights=insights, trend=trend)


class StatsInput(StrictModel):
    pass


class StatsOutput(StrictModel):
    tool_calls: int = 0
    tool_failures: int = 0
    agent_runs: int = 0
    knowledge_items: int = 0


class StatsTool(BaseTool[StatsInput, StatsOutput]):
    metadata = ToolMetadata(
        name="vira.chat_stats",
        title="VIRA statistics",
        description="Return counts of tool calls, agent runs and knowledge.",
        when_to_use="Use for usage and activity questions.",
        capabilities=("vira.read",),
    )
    input_model = StatsInput
    output_model = StatsOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: StatsInput, context: ToolContext) -> StatsOutput:
        user_id = require_user(context)
        tool_calls = _count(
            self.services.database,
            "SELECT COUNT(*) AS count FROM tool_calls WHERE user_id = ?",
            (user_id,),
        )
        failures = _count(
            self.services.database,
            "SELECT COUNT(*) AS count FROM tool_calls "
            "WHERE user_id = ? AND status != 'ok'",
            (user_id,),
        )
        runs = _count(
            self.services.database,
            "SELECT COUNT(*) AS count FROM agent_runs WHERE user_id = ?",
            (user_id,),
        )
        knowledge = _count(
            self.services.database,
            "SELECT COUNT(*) AS count FROM knowledge_items WHERE user_id = ?",
            (user_id,),
        )
        return StatsOutput(
            tool_calls=tool_calls,
            tool_failures=failures,
            agent_runs=runs,
            knowledge_items=knowledge,
        )


class VerifyInput(StrictModel):
    pass


class VerifyOutput(StrictModel):
    healthy: bool
    checks: dict[str, bool] = {}


class VerifyTool(BaseTool[VerifyInput, VerifyOutput]):
    metadata = ToolMetadata(
        name="vira.verify",
        title="Verify VIRA",
        description="Run lightweight readiness checks for VIRA services.",
        when_to_use="Use after configuration changes or when something fails.",
        capabilities=("vira.read",),
    )
    input_model = VerifyInput
    output_model = VerifyOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: VerifyInput, context: ToolContext) -> VerifyOutput:
        knowledge_health: dict[str, object] = self.services.knowledge.health()
        checks = {
            "database": self.services.database.health(),
            "workspaces": _available(self.services.workspaces.list_for_user, 1),
            "devices": _available(self.services.devices.list_devices, 1),
            "knowledge": bool(knowledge_health.get("healthy")),
        }
        return VerifyOutput(
            healthy=all(checks.values()),
            checks=checks,
        )


def _count(database, sql: str, params) -> int:
    try:
        with database.transaction() as connection:
            row = connection.execute(sql, params).fetchone()
            return int(row["count"]) if row else 0
    except Exception:
        return 0


def _available(function, *args, **kwargs) -> bool:
    try:
        function(*args, **kwargs)
        return True
    except Exception:
        return False


def tools(services: PackServices):
    return (
        ContextTool(services),
        InsightsTool(services),
        StatsTool(services),
        VerifyTool(services),
    )


MANIFEST = ToolPackManifest(
    pack_id="vira",
    title="VIRA",
    description="Context, insights, statistics and verification tools.",
    tools=(
        "vira.context",
        "vira.insights",
        "vira.chat_stats",
        "vira.verify",
    ),
    read_only_tools=(
        "vira.context",
        "vira.insights",
        "vira.chat_stats",
        "vira.verify",
    ),
)
