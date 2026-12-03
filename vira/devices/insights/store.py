"""Persistence for insight feedback, goals and action requests."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from vira.identity.auth import database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value or {}, default=str, ensure_ascii=False)


def _parse(value: Any) -> Any:
    if value in (None, ""):
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def record_feedback(user_id: int, recommendation_id: str, useful: bool,
                    device_id: Optional[str] = None, note: Optional[str] = None,
                    muted: Optional[bool] = None) -> Dict[str, Any]:
    feedback_id = str(uuid.uuid4())
    now = _now()
    if muted is None:
        muted = not useful
    with database.transaction() as conn:
        conn.execute(
            """INSERT INTO insight_feedback
               (id, user_id, device_id, recommendation_id, useful, muted, note, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (feedback_id, user_id, device_id, recommendation_id,
             int(useful), int(muted), note, now),
        )
    return {
        "id": feedback_id,
        "user_id": user_id,
        "device_id": device_id,
        "recommendation_id": recommendation_id,
        "useful": bool(useful),
        "muted": bool(muted),
        "note": note,
        "created_at": now,
    }


def list_feedback(user_id: int, device_id: Optional[str] = None,
                  limit: int = 100) -> List[Dict[str, Any]]:
    clauses = ["user_id = ?"]
    values: List[Any] = [user_id]
    if device_id:
        clauses.append("device_id = ?")
        values.append(device_id)
    values.append(min(max(int(limit), 1), 500))
    with database.get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM insight_feedback WHERE {' AND '.join(clauses)} "
            "ORDER BY created_at DESC LIMIT ?",
            values,
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["useful"] = bool(item.get("useful"))
        item["muted"] = bool(item.get("muted"))
        result.append(item)
    return result


def muted_recommendations(user_id: int, device_id: Optional[str] = None) -> set[str]:
    clauses = ["user_id = ?", "muted = 1"]
    values: List[Any] = [user_id]
    if device_id:
        clauses.append("(device_id = ? OR device_id IS NULL)")
        values.append(device_id)
    with database.get_connection() as conn:
        rows = conn.execute(
            f"SELECT DISTINCT recommendation_id FROM insight_feedback "
            f"WHERE {' AND '.join(clauses)}",
            values,
        ).fetchall()
    return {row["recommendation_id"] for row in rows}


def upsert_goal(user_id: int, *, device_id: str, kind: str = "focus",
                target_minutes: Optional[int] = None,
                daily_limit_minutes: Optional[int] = None,
                focus_windows: Optional[List[Dict[str, Any]]] = None,
                quiet_hours: Optional[Dict[str, Any]] = None,
                goal_id: Optional[str] = None) -> Dict[str, Any]:
    now = _now()
    goal_id = goal_id or str(uuid.uuid4())
    with database.transaction() as conn:
        existing = conn.execute(
            "SELECT id FROM insight_goals WHERE id = ? AND user_id = ?",
            (goal_id, user_id),
        ).fetchone()
        if existing:
            conn.execute(
                """UPDATE insight_goals SET device_id = ?, kind = ?,
                   target_minutes = ?, daily_limit_minutes = ?, focus_windows = ?,
                   quiet_hours = ?, updated_at = ? WHERE id = ? AND user_id = ?""",
                (device_id, kind, target_minutes, daily_limit_minutes,
                 _json(focus_windows), _json(quiet_hours), now, goal_id, user_id),
            )
        else:
            conn.execute(
                """INSERT INTO insight_goals
                   (id, user_id, device_id, kind, target_minutes, daily_limit_minutes,
                    focus_windows, quiet_hours, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)""",
                (goal_id, user_id, device_id, kind, target_minutes,
                 daily_limit_minutes, _json(focus_windows), _json(quiet_hours),
                 now, now),
            )
    return get_goal(user_id, goal_id) or {}


def _goal(row) -> Dict[str, Any]:
    item = dict(row)
    item["focus_windows"] = _parse(item.get("focus_windows")) or []
    item["quiet_hours"] = _parse(item.get("quiet_hours")) or {}
    return item


def get_goal(user_id: int, goal_id: str) -> Optional[Dict[str, Any]]:
    with database.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM insight_goals WHERE id = ? AND user_id = ?",
            (goal_id, user_id),
        ).fetchone()
    return _goal(row) if row else None


def list_goals(user_id: int, device_id: Optional[str] = None) -> List[Dict[str, Any]]:
    clauses = ["user_id = ?"]
    values: List[Any] = [user_id]
    if device_id:
        clauses.append("device_id = ?")
        values.append(device_id)
    with database.get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM insight_goals WHERE {' AND '.join(clauses)} "
            "ORDER BY updated_at DESC",
            values,
        ).fetchall()
    return [_goal(row) for row in rows]


def delete_goal(user_id: int, goal_id: str) -> bool:
    with database.transaction() as conn:
        changed = conn.execute(
            "DELETE FROM insight_goals WHERE id = ? AND user_id = ?",
            (goal_id, user_id),
        ).rowcount
    return bool(changed)


def create_action(user_id: int, device_id: str, action: str, payload: Dict[str, Any],
                  status: str = "approval_required",
                  approval_id: Optional[str] = None,
                  command_id: Optional[str] = None) -> Dict[str, Any]:
    action_id = str(uuid.uuid4())
    now = _now()
    with database.transaction() as conn:
        conn.execute(
            """INSERT INTO insight_actions
               (id, user_id, device_id, action, payload, status, approval_id,
                command_id, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (action_id, user_id, device_id, action, _json(payload), status,
             approval_id, command_id, now, now),
        )
    return get_action(user_id, action_id) or {}


def update_action(user_id: int, action_id: str, *, status: str,
                  approval_id: Optional[str] = None,
                  command_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with database.transaction() as conn:
        changed = conn.execute(
            """UPDATE insight_actions SET status = ?, approval_id = COALESCE(?, approval_id),
               command_id = COALESCE(?, command_id), updated_at = ?
               WHERE id = ? AND user_id = ?""",
            (status, approval_id, command_id, _now(), action_id, user_id),
        ).rowcount
    return get_action(user_id, action_id) if changed else None


def _action(row) -> Dict[str, Any]:
    item = dict(row)
    item["payload"] = _parse(item.get("payload")) or {}
    return item


def get_action(user_id: int, action_id: str) -> Optional[Dict[str, Any]]:
    with database.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM insight_actions WHERE id = ? AND user_id = ?",
            (action_id, user_id),
        ).fetchone()
    return _action(row) if row else None


def list_actions(user_id: int, device_id: Optional[str] = None,
                 limit: int = 100) -> List[Dict[str, Any]]:
    clauses = ["user_id = ?"]
    values: List[Any] = [user_id]
    if device_id:
        clauses.append("device_id = ?")
        values.append(device_id)
    values.append(min(max(int(limit), 1), 200))
    with database.get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM insight_actions WHERE {' AND '.join(clauses)} "
            "ORDER BY created_at DESC LIMIT ?",
            values,
        ).fetchall()
    return [_action(row) for row in rows]
