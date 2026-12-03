"""Durable persistence for agent-to-agent messages and delivery state."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

from vira.identity.auth import database

VALID_STATUSES = {"pending", "delivered", "acked", "failed", "expired"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _decode(row: Any) -> Dict[str, Any]:
    data = dict(row)
    try:
        data["data"] = json.loads(data.get("data") or "null")
    except (TypeError, ValueError):
        data["data"] = None
    try:
        data["target_agent_ids"] = json.loads(
            data.get("target_agent_ids") or "[]")
    except (TypeError, ValueError):
        data["target_agent_ids"] = []
    data["broadcast"] = bool(data.get("broadcast"))
    return data


def export_user(user_id: int, limit: int = 10000) -> List[Dict[str, Any]]:
    with database.get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM agent_messages WHERE actor_user_id = ? "
            "ORDER BY created_at LIMIT ?",
            (user_id, max(1, min(int(limit), 50000))),
        ).fetchall()
    return [_decode(row) for row in rows]


def delete_for_user(user_id: int) -> int:
    with database.transaction() as conn:
        cursor = conn.execute(
            "DELETE FROM agent_messages WHERE actor_user_id = ?", (user_id,))
        return cursor.rowcount


def purge_older_than(days: int) -> int:
    cutoff = (datetime.now(timezone.utc)
              - timedelta(days=max(0, int(days)))).isoformat()
    return purge_before(cutoff)


def create_message(*, event_type: str, data: Any, sender_agent_id: Optional[str],
                   recipients: Sequence[str], correlation_id: Optional[str] = None,
                   reply_to: Optional[str] = None,
                   broadcast: bool = False,
                   actor_user_id: Optional[int] = None,
                   device_id: Optional[str] = None,
                   expires_in_seconds: Optional[float] = None
                   ) -> Dict[str, Any]:
    """Persist one message plus one delivery row per recipient."""
    message_id = str(uuid.uuid4())
    now = _now()
    expires_at = None
    if expires_in_seconds is not None:
        expires_at = (datetime.now(timezone.utc)
                      + timedelta(seconds=max(0.0, float(expires_in_seconds)))
                      ).isoformat()
    targets = list(dict.fromkeys(str(item) for item in recipients if item))
    with database.get_connection() as conn:
        conn.execute(
            "INSERT INTO agent_messages "
            "(message_id, type, data, sender_agent_id, correlation_id, reply_to, "
            " target_agent_ids, broadcast, actor_user_id, device_id, created_at, "
            " expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (message_id, event_type,
             json.dumps(data, default=str, ensure_ascii=False),
             sender_agent_id, correlation_id, reply_to,
             json.dumps(targets), 1 if broadcast else 0,
             actor_user_id, device_id, now, expires_at),
        )
        for recipient in targets:
            conn.execute(
                "INSERT INTO agent_message_deliveries "
                "(delivery_id, message_id, recipient_agent_id, status, attempts, "
                " created_at) VALUES (?, ?, ?, 'pending', 0, ?)",
                (str(uuid.uuid4()), message_id, recipient, now),
            )
        conn.commit()
    return get_message(message_id) or {}


def get_message(message_id: str) -> Optional[Dict[str, Any]]:
    with database.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM agent_messages WHERE message_id = ?", (message_id,)
        ).fetchone()
    return _decode(row) if row is not None else None


def list_inbox(agent_id: str, *, status: Optional[str] = None,
               limit: int = 100) -> List[Dict[str, Any]]:
    clauses = ["d.recipient_agent_id = ?"]
    params: List[Any] = [agent_id]
    if status:
        if status not in VALID_STATUSES:
            raise ValueError(f"invalid delivery status: {status!r}")
        clauses.append("d.status = ?")
        params.append(status)
    params.append(max(1, min(int(limit), 500)))
    with database.get_connection() as conn:
        rows = conn.execute(
            "SELECT m.*, d.delivery_id, d.recipient_agent_id, d.status, "
            "d.attempts, d.last_error, d.delivered_at, d.acked_at "
            "FROM agent_message_deliveries d "
            "JOIN agent_messages m ON m.message_id = d.message_id "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY m.created_at ASC LIMIT ?",
            params,
        ).fetchall()
    return [_decode(row) for row in rows]


def pending_deliveries(agent_ids: Sequence[str], *, limit: int = 100
                       ) -> List[Dict[str, Any]]:
    ids = [str(item) for item in agent_ids if item]
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    with database.get_connection() as conn:
        rows = conn.execute(
            "SELECT m.*, d.delivery_id, d.recipient_agent_id, d.status, "
            "d.attempts, d.last_error, d.delivered_at, d.acked_at "
            "FROM agent_message_deliveries d "
            "JOIN agent_messages m ON m.message_id = d.message_id "
            f"WHERE d.status = 'pending' AND d.recipient_agent_id IN ({placeholders}) "
            "AND (m.expires_at IS NULL OR m.expires_at > ?) "
            "ORDER BY m.created_at ASC LIMIT ?",
            [*ids, _now(), max(1, min(int(limit), 500))],
        ).fetchall()
    return [_decode(row) for row in rows]


def mark_delivered(message_id: str, agent_id: str) -> bool:
    now = _now()
    with database.get_connection() as conn:
        cursor = conn.execute(
            "UPDATE agent_message_deliveries SET status = 'delivered', "
            "attempts = attempts + 1, delivered_at = ?, last_error = NULL "
            "WHERE message_id = ? AND recipient_agent_id = ? AND status = 'pending'",
            (now, message_id, agent_id),
        )
        conn.commit()
        return cursor.rowcount > 0


def mark_acked(message_id: str, agent_id: str) -> bool:
    now = _now()
    with database.get_connection() as conn:
        cursor = conn.execute(
            "UPDATE agent_message_deliveries SET status = 'acked', "
            "acked_at = ?, last_error = NULL "
            "WHERE message_id = ? AND recipient_agent_id = ? "
            "AND status IN ('pending', 'delivered')",
            (now, message_id, agent_id),
        )
        conn.commit()
        return cursor.rowcount > 0


def mark_failed(message_id: str, agent_id: str, error: str,
                *, retry: bool = False) -> bool:
    now = _now()
    status = "pending" if retry else "failed"
    with database.get_connection() as conn:
        cursor = conn.execute(
            "UPDATE agent_message_deliveries SET status = ?, "
            "attempts = attempts + 1, last_error = ?, "
            "delivered_at = CASE WHEN ? = 'pending' THEN NULL ELSE delivered_at END "
            "WHERE message_id = ? AND recipient_agent_id = ?",
            (status, str(error)[:2000], status, message_id, agent_id),
        )
        conn.commit()
        return cursor.rowcount > 0


def find_reply(message_id: str) -> Optional[Dict[str, Any]]:
    with database.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM agent_messages WHERE reply_to = ? "
            "ORDER BY created_at ASC LIMIT 1",
            (message_id,),
        ).fetchone()
    return _decode(row) if row is not None else None


def expire_old() -> int:
    now = _now()
    with database.get_connection() as conn:
        cursor = conn.execute(
            "UPDATE agent_message_deliveries SET status = 'expired' "
            "WHERE status = 'pending' AND message_id IN ("
            "  SELECT message_id FROM agent_messages "
            "  WHERE expires_at IS NOT NULL AND expires_at <= ?)",
            (now,),
        )
        conn.commit()
        return cursor.rowcount


def purge_before(before_iso: str) -> int:
    with database.get_connection() as conn:
        cursor = conn.execute(
            "DELETE FROM agent_messages WHERE created_at < ?", (before_iso,)
        )
        conn.commit()
        return cursor.rowcount


def stats() -> Dict[str, Any]:
    with database.get_connection() as conn:
        messages = conn.execute(
            "SELECT COUNT(*) AS c FROM agent_messages").fetchone()["c"]
        by_status = {
            row["status"]: row["c"] for row in conn.execute(
                "SELECT status, COUNT(*) AS c FROM agent_message_deliveries "
                "GROUP BY status").fetchall()
        }
        oldest = conn.execute(
            "SELECT MIN(created_at) AS value FROM agent_messages").fetchone()["value"]
        newest = conn.execute(
            "SELECT MAX(created_at) AS value FROM agent_messages").fetchone()["value"]
    return {"messages": int(messages or 0), "by_status": by_status,
            "oldest": oldest, "newest": newest}
