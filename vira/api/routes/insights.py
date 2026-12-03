"""Device insight summaries for the dashboard, clients and future agents."""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from vira.core import errors
from vira.identity.ports import UserPrincipal
from vira.devices.core import store as device_store
from vira.devices.insights import actions as insight_actions
from vira.devices.insights import store as insight_store
from vira.devices.insights.rollup import list_daily
from vira.devices.insights.service import summarize_device
from vira.devices.insights.v2 import build_fleet, build_summary, build_trends


class FeedbackRequest(BaseModel):
    recommendation_id: str = Field(min_length=1, max_length=120)
    useful: bool
    device_id: Optional[str] = None
    muted: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=500)


class GoalRequest(BaseModel):
    device_id: str
    id: Optional[str] = None
    kind: str = Field(default="focus", max_length=40)
    target_minutes: Optional[int] = Field(default=None, ge=1, le=10080)
    daily_limit_minutes: Optional[int] = Field(default=None, ge=1, le=10080)
    focus_windows: Optional[List[Dict[str, Any]]] = None
    quiet_hours: Optional[Dict[str, Any]] = None


class FocusActionRequest(BaseModel):
    device_id: str
    minutes: int = Field(default=25, ge=1, le=480)
    label: str = Field(default="Focus", max_length=120)
    goal_id: Optional[str] = None


def build_insights_router(kernel, user_dep) -> APIRouter:
    router = APIRouter(prefix="/api/v1/insights")

    def _authorize(user: UserPrincipal, device_id: str):
        return kernel.device_service.authorize(user, device_id, allow_admin=True)

    def _summary(user: UserPrincipal, device_id: str, days: int):
        device, role = _authorize(user, device_id)
        result = summarize_device(device_id, days)
        result["device"] = {
            "device_id": device["id"],
            "display_name": device["display_name"],
            "platform": device.get("platform"),
            "device_type": device.get("device_type"),
            "status": device.get("status"),
            "access_role": role,
        }
        return result

    @router.get("/summary")
    async def summary(device_id: str, days: int = 7,
                      user: UserPrincipal = Depends(user_dep)):
        return _summary(user, device_id, days)

    @router.get("/daily")
    async def daily(device_id: str, days: int = 7,
                    user: UserPrincipal = Depends(user_dep)):
        kernel.device_service.authorize(user, device_id, allow_admin=True)
        return {"device_id": device_id, "days": days, "daily": list_daily(device_id, days)}

    @router.get("/context")
    async def context(device_id: str, days: int = 7,
                      user: UserPrincipal = Depends(user_dep)):
        data = _summary(user, device_id, days)
        return {
            "device_id": device_id,
            "days": data["days"],
            "summary": data["summary"],
            "focus": data["focus"],
            "top_apps": data["top_apps"][:5],
            "warnings": data["health"].get("warnings", []),
            "generated_at": data["generated_at"],
        }

    @router.post("/v2/feedback")
    async def record_feedback(body: FeedbackRequest,
                              user: UserPrincipal = Depends(user_dep)):
        if body.device_id:
            _authorize(user, body.device_id)
        feedback = insight_store.record_feedback(
            user.user_id, body.recommendation_id, body.useful,
            device_id=body.device_id, note=body.note, muted=body.muted,
        )
        return {"feedback": feedback, "muted": feedback["muted"]}

    @router.get("/v2/feedback")
    async def list_feedback(device_id: Optional[str] = None, limit: int = 100,
                            user: UserPrincipal = Depends(user_dep)):
        if device_id:
            _authorize(user, device_id)
        return {"feedback": insight_store.list_feedback(
            user.user_id, device_id, limit=limit)}

    @router.get("/v2/goals")
    async def list_goals(device_id: Optional[str] = None,
                         user: UserPrincipal = Depends(user_dep)):
        if device_id:
            _authorize(user, device_id)
        return {"goals": insight_store.list_goals(user.user_id, device_id)}

    @router.put("/v2/goals")
    async def upsert_goal(body: GoalRequest,
                          user: UserPrincipal = Depends(user_dep)):
        _authorize(user, body.device_id)
        goal = insight_store.upsert_goal(
            user.user_id, device_id=body.device_id, kind=body.kind,
            target_minutes=body.target_minutes,
            daily_limit_minutes=body.daily_limit_minutes,
            focus_windows=body.focus_windows, quiet_hours=body.quiet_hours,
            goal_id=body.id,
        )
        return {"goal": goal}

    @router.delete("/v2/goals/{goal_id}", status_code=204)
    async def delete_goal(goal_id: str, user: UserPrincipal = Depends(user_dep)):
        goal = insight_store.get_goal(user.user_id, goal_id)
        if goal is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        _authorize(user, goal["device_id"])
        insight_store.delete_goal(user.user_id, goal_id)

    @router.post("/v2/actions/focus-session")
    async def request_focus_session(body: FocusActionRequest,
                                    user: UserPrincipal = Depends(user_dep)):
        _authorize(user, body.device_id)
        try:
            result = insight_actions.request_focus_session(
                user.user_id, body.device_id, minutes=body.minutes,
                label=body.label, goal_id=body.goal_id,
                approval_config=kernel.config_manager.get(
                    "security.approvals", {}) or {},
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return result

    @router.get("/v2/actions")
    async def list_actions(device_id: Optional[str] = None, limit: int = 100,
                           user: UserPrincipal = Depends(user_dep)):
        if device_id:
            _authorize(user, device_id)
        return {"actions": insight_store.list_actions(
            user.user_id, device_id, limit=limit)}

    @router.get("/v2/summary")
    async def summary_v2(device_id: str, days: int = 7, include_apps: bool = True,
                         user: UserPrincipal = Depends(user_dep)):
        device, role = _authorize(user, device_id)
        report = build_summary(
            device_id, days, include_apps=include_apps, user_id=user.user_id)
        report["device"] = {
            "device_id": device["id"],
            "display_name": device["display_name"],
            "platform": device.get("platform"),
            "device_type": device.get("device_type"),
            "status": device.get("status"),
            "access_role": role,
        }
        return report

    @router.get("/v2/trends")
    async def trends_v2(device_id: str, days: int = 14,
                        user: UserPrincipal = Depends(user_dep)):
        kernel.device_service.authorize(user, device_id, allow_admin=True)
        return build_trends(device_id, days)

    @router.get("/v2/fleet")
    async def fleet_v2(days: int = 7, include_apps: bool = False,
                       user: UserPrincipal = Depends(user_dep)):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required", code="admin_required")
        return build_fleet(days, include_apps=include_apps)

    @router.get("/fleet")
    async def fleet(user: UserPrincipal = Depends(user_dep)):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required", code="admin_required")
        health = device_store.health_summary()
        devices = []
        for item in health["devices"]:
            latest = {row["event_type"]: row["payload"]
                      for row in device_store.get_latest_state(item["id"])}
            battery = latest.get("device.battery.state") or {}
            devices.append({
                **item,
                "battery_level": battery.get("level_percent"),
                "charging": battery.get("charging"),
            })
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "by_status": health["by_status"],
            "devices": devices,
        }

    return router
