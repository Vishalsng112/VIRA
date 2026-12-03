"""VIRA-owned context, insight, chat and knowledge tools."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import Field

from vira.tools.core.contract import BaseTool, StrictModel, ToolContext, ToolError, ToolPermission
from vira.tools.packs.outputs import JsonOutput, TextOutput


class ContextInput(StrictModel):
    device_id: Optional[str] = None


class InsightsInput(StrictModel):
    device_id: Optional[str] = None
    days: int = Field(default=7, ge=1, le=90)
    include_apps: bool = True


class ChatStatisticsInput(StrictModel):
    pass


class ViraContextTool(BaseTool):
    namespace = "vira"
    name = "context"
    title = "Get user and device context"
    description = "Return linked devices, consent, battery, health and a short usage summary."
    when_to_use = (
        "Use before personalised recommendations when identity or device context matters."
    )
    when_not_to_use = "Do not use for raw event history or another user's data."
    category = "vira"
    tags = ("vira", "context", "devices", "battery", "health", "consent")
    aliases = ("linked", "account", "fleet")
    capabilities = ("personal.read",)
    permissions = ToolPermission(actions=["read"])
    environment = "personal"
    resource_kind = "personal"
    risk = "low"
    input_model = ContextInput
    output_model = TextOutput

    async def run(self, params: ContextInput, context: ToolContext) -> TextOutput:
        if not context.user_id:
            raise ToolError("auth_required", "An authenticated VIRA user is required.")
        from vira.devices.core import consent, store as device_store
        from vira.devices.insights.service import summarize_device

        devices = device_store.list_devices_for_user(context.user_id, limit=50)
        if not devices:
            return TextOutput(text="No linked devices.")
        selected = next(
            (d for d in devices if d["id"] == params.device_id), None
        ) if params.device_id else devices[0]
        if selected is None:
            raise ToolError("not_found", "That device is not linked to this user.")
        consent_rows = consent.list_for_device(selected["id"])
        latest = {
            row["event_type"]: row["payload"]
            for row in device_store.get_latest_state(selected["id"])
        }
        summary = summarize_device(selected["id"], 7)
        enabled = [row["collector"] for row in consent_rows if row["enabled"]]
        battery = latest.get("device.battery.state") or summary.get("battery") or {}
        health = latest.get("device.health.state") or summary.get("health") or {}
        text = "\n".join([
            f"User id: {context.user_id}",
            "Devices: " + ", ".join(
                f"{d['display_name']} ({d['platform']})" for d in devices[:5]
            ),
            f"Selected device: {selected['display_name']} ({selected['platform']})",
            f"Enabled collectors: {', '.join(enabled) or 'none'}",
            f"Battery: {battery}",
            f"Health: {health}",
            summary["summary"],
        ])
        return TextOutput(text=text)


class ViraInsightsTool(BaseTool):
    namespace = "vira"
    name = "insights"
    title = "Summarise device activity"
    description = "Return screen time, top apps, categories, focus, battery and health warnings."
    when_to_use = (
        "Use for questions about the user's usage, focus, productivity or wellbeing."
    )
    when_not_to_use = "Do not use for live web facts or other users' devices."
    category = "vira"
    tags = ("vira", "insights", "usage", "focus", "wellbeing", "screen-time")
    aliases = ("social", "apps", "screen", "time", "activity", "device", "usage")
    capabilities = ("personal.read",)
    permissions = ToolPermission(actions=["read"])
    environment = "device"
    resource_kind = "device"
    risk = "low"
    input_model = InsightsInput
    output_model = TextOutput

    async def run(self, params: InsightsInput, context: ToolContext) -> TextOutput:
        if not context.user_id:
            raise ToolError("auth_required", "An authenticated VIRA user is required.")
        from vira.devices.core import store as device_store
        from vira.devices.insights.service import summarize_device

        devices = device_store.list_devices_for_user(context.user_id, limit=200)
        if not devices:
            raise ToolError(
                "no_devices",
                "No enrolled devices have sent data for this user yet.",
                next_steps=["Open VIRA Link and let it sync first."],
            )
        selected = None
        if params.device_id:
            selected = next((d for d in devices if d["id"] == params.device_id), None)
            if selected is None:
                raise ToolError("not_found", "That device is not linked to this user.")
        else:
            selected = devices[0]
        data = summarize_device(selected["id"], params.days, include_apps=params.include_apps)
        top = ", ".join(
            f"{app['label']} ({app['foreground_ms'] // 60000}m)"
            for app in data["top_apps"][:5]
        ) or "no app data"
        categories = ", ".join(
            f"{item['category']} ({item['foreground_ms'] // 60000}m)"
            for item in data.get("categories", [])[:5]
        ) or "no category data"
        warnings = data["health"].get("warnings", [])
        battery = data.get("battery") or {}
        lines = [
            f"Device: {selected['display_name']} ({selected.get('platform', 'unknown')})",
            data["summary"],
            f"Top apps: {top}." if params.include_apps else "Top apps: hidden for privacy.",
            f"Categories: {categories}.",
            f"Focus score: {data['focus'].get('score', 0)}/100. "
            f"Focus sessions: {data['totals'].get('focus_sessions', 0)}.",
        ]
        if battery:
            lines.append(
                f"Battery: {battery.get('level_percent', '?')}% "
                f"({'charging' if battery.get('charging') else 'on battery'})."
            )
        if warnings:
            lines.append("Health warnings: " + "; ".join(warnings))
        return TextOutput(text="\n".join(lines))


class ViraChatStatisticsTool(BaseTool):
    namespace = "vira"
    name = "chat_statistics"
    title = "Chat statistics"
    description = "Return the caller's total chat and message counts."
    when_to_use = "Use when the user asks how many chats or messages they have."
    when_not_to_use = "Do not use for message content."
    category = "vira"
    tags = ("vira", "chat", "statistics", "messages", "count")
    capabilities = ("personal.read",)
    permissions = ToolPermission(actions=["read"])
    environment = "personal"
    resource_kind = "personal"
    risk = "low"
    input_model = ChatStatisticsInput
    output_model = JsonOutput

    async def run(self, params: ChatStatisticsInput, context: ToolContext) -> JsonOutput:
        if not context.user_id:
            raise ToolError("auth_required", "An authenticated VIRA user is required.")
        from vira.identity.auth import database
        return JsonOutput(payload=database.get_chat_statistics(context.user_id))


TOOLS = [
    ViraContextTool,
    ViraInsightsTool,
    ViraChatStatisticsTool,
]


class VerifyInput(StrictModel):
    summary: str = Field(min_length=1, max_length=8000)
    checks: list[str] = Field(default_factory=list)
    passed: bool = True


class ViraVerifyTool(BaseTool):
    namespace = "vira"
    name = "verify"
    title = "Record verification evidence"
    description = (
        "Record the checks performed for work that is not fully covered by "
        "a build/test command, such as source review, media inspection or "
        "document comparison."
    )
    when_to_use = (
        "Use after changes when a command-based verification is unavailable or "
        "insufficient, and state what was checked and whether it passed."
    )
    when_not_to_use = (
        "Do not use instead of an available build/test/analyze command, and do "
        "not claim a check you did not perform."
    )
    category = "vira"
    tags = ("vira", "verify", "verification", "review", "checks")
    side_effects = "none"
    capabilities = ("verification.write",)
    permissions = ToolPermission(actions=["write"])
    environment = "vira"
    resource_kind = "none"
    risk = "low"
    idempotent = True
    input_model = VerifyInput
    output_model = JsonOutput

    async def run(self, params: VerifyInput, context: ToolContext) -> JsonOutput:
        return JsonOutput(payload={
            "passed": bool(params.passed),
            "summary": params.summary,
            "checks": list(params.checks),
            "verified_at": datetime.now(timezone.utc).isoformat(),
        })


TOOLS = [*TOOLS, ViraVerifyTool]
