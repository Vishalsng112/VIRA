"""Approval-gated insight actions.

The first request creates a single-use approval. Once the user approves it, the
same request queues a device command and records an audited action row.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from vira.identity.auth import database
from vira.devices.core import commands
from vira.devices.insights import store
from vira.security import approvals

FOCUS_TOOL = "insight.focus_session"


def request_focus_session(user_id: int, device_id: str, *, minutes: int = 25,
                          label: str = "Focus",
                          goal_id: Optional[str] = None,
                          approval_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    minutes = min(max(int(minutes), 1), 480)
    label = " ".join(str(label or "Focus").split())[:120] or "Focus"
    if goal_id and store.get_goal(user_id, goal_id) is None:
        raise ValueError("goal not found")

    payload = {
        "device_id": device_id,
        "minutes": minutes,
        "label": label,
    }
    if goal_id:
        payload["goal_id"] = goal_id

    approved = approvals.find_approved(user_id, FOCUS_TOOL, "execute", payload)
    if approved:
        command = commands.create(device_id, "focus.start", payload, user_id=user_id)
        action = store.create_action(
            user_id, device_id, "focus.start", payload,
            status="queued", approval_id=approved.get("id"),
            command_id=command.get("id"),
        )
        database.record_auth_audit(
            "insight", "insight.action.queued", True, user_id=user_id,
            device_id=device_id, resource="focus.start",
            details=f"action={action['id']} approval={approved.get('id')} "
                    f"command={command.get('id')}",
        )
        return {"status": "queued", "action": action, "command": command}

    reason = (
        f"Starting a {minutes}-minute focus session on your device needs "
        "explicit approval."
    )
    request = approvals.request_approval(
        FOCUS_TOOL, "execute", payload, user_id=user_id, reason=reason,
        ttl_minutes=(approval_config or {}).get("ttl_minutes"),
    )
    existing = next(
        (item for item in store.list_actions(user_id, device_id)
         if item.get("approval_id") == request.get("id")
         and item.get("status") == "approval_required"),
        None,
    )
    action = existing or store.create_action(
        user_id, device_id, "focus.start", payload,
        status="approval_required", approval_id=request.get("id"),
    )
    database.record_auth_audit(
        "insight", "insight.action.requested", True, user_id=user_id,
        device_id=device_id, resource="focus.start",
        details=f"action={action['id']} approval={request.get('id')}",
    )
    return {"status": "approval_required", "action": action, "approval": request}
