"""Single-use approval storage and consumption.

Policy decides whether a call needs approval. This module only stores the
request, records the decision, and consumes an approved request exactly once.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from vira.auth import database
from vira.security.redaction import redact

APPROVAL_REQUIRED_PREFIX = "APPROVAL_REQUIRED"
DEFAULT_TTL_MINUTES = 30

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def fingerprint(tool_name: str, action: str, arguments: Dict[str, Any]) -> str:
    payload = json.dumps(
        {"tool": tool_name, "action": action, "arguments": arguments or {}},
        sort_keys=True, default=str, ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _row(row) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    item = dict(row)
    try:
        item["arguments"] = json.loads(item.get("arguments") or "{}")
    except (TypeError, ValueError):
        item["arguments"] = {}
    return item


def expire_stale() -> int:
    with database.transaction() as conn:
        cursor = conn.execute(
            "UPDATE agent_approvals SET status = 'expired', decided_at = ? "
            "WHERE status = 'pending' AND expires_at < ?",
            (_iso(_now()), _iso(_now())),
        )
        return int(cursor.rowcount or 0)


def expire(approval_id: str) -> bool:
    """Expire one pending request (used when a tool call times out)."""
    with database.transaction() as conn:
        cursor = conn.execute(
            "UPDATE agent_approvals SET status = 'expired', decided_at = ? "
            "WHERE id = ? AND status = 'pending'",
            (_iso(_now()), approval_id),
        )
        return cursor.rowcount == 1


def request_approval(
    tool_name: str,
    action: str,
    arguments: Dict[str, Any],
    *,
    user_id: Optional[int],
    agent_id: Optional[str] = None,
    run_id: Optional[str] = None,
    reason: str = "",
    ttl_minutes: Optional[int] = None,
) -> Dict[str, Any]:
    expire_stale()
    approval_id = str(uuid.uuid4())
    created = _now()
    expires = created + timedelta(minutes=max(1, int(ttl_minutes or DEFAULT_TTL_MINUTES)))
    safe_arguments = redact(arguments or {})
    digest = fingerprint(tool_name, action, arguments or {})
    with database.transaction() as conn:
        # Repeated identical calls reuse the pending request instead of creating
        # an approval-queue spam loop.
        existing = conn.execute(
            "SELECT * FROM agent_approvals WHERE "
            "(user_id = ? OR (user_id IS NULL AND ? IS NULL)) "
            "AND tool_name = ? AND fingerprint = ? AND status = 'pending' "
            "AND expires_at >= ? ORDER BY created_at DESC LIMIT 1",
            (user_id, user_id, tool_name, digest, _iso(created)),
        ).fetchone()
        if existing is not None:
            return _row(existing)
        conn.execute(
            "INSERT INTO agent_approvals "
            "(id, run_id, user_id, agent_id, tool_name, action, fingerprint, arguments, "
            " reason, status, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
            (approval_id, run_id, user_id, agent_id, tool_name, action, digest,
             json.dumps(safe_arguments, default=str, ensure_ascii=False),
             str(reason or "")[:500], _iso(created), _iso(expires)),
        )
    return get_request(approval_id) or {}


def get_request(approval_id: str) -> Optional[Dict[str, Any]]:
    with database.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM agent_approvals WHERE id = ?", (approval_id,)
        ).fetchone()
    return _row(row)


def list_requests(user_id: Optional[int] = None, status: Optional[str] = None,
                  limit: int = 100, run_id: Optional[str] = None) -> List[Dict[str, Any]]:
    clauses, values = [], []
    if user_id is not None:
        clauses.append("user_id = ?")
        values.append(user_id)
    if status:
        clauses.append("status = ?")
        values.append(status)
    if run_id:
        clauses.append("run_id = ?")
        values.append(run_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(min(max(int(limit), 1), 500))
    with database.get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM agent_approvals {where} ORDER BY created_at DESC LIMIT ?",
            values,
        ).fetchall()
    return [_row(row) for row in rows]


def decide(approval_id: str, approved: bool, decided_by: Optional[int],
           note: Optional[str] = None) -> Optional[Dict[str, Any]]:
    now = _iso(_now())
    with database.transaction() as conn:
        cursor = conn.execute(
            "UPDATE agent_approvals SET status = ?, decided_at = ?, "
            "decided_by_user_id = ?, decision_note = ? "
            "WHERE id = ? AND status = 'pending' AND expires_at >= ?",
            ("approved" if approved else "denied", now, decided_by,
             (note or "")[:500], approval_id, now),
        )
        if cursor.rowcount != 1:
            return None
    return get_request(approval_id)


def find_approved(user_id: Optional[int], tool_name: str, action: str,
                  arguments: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Consume one matching approved request, if it exists and is unexpired."""
    if user_id is None:
        return None
    now = _iso(_now())
    digest = fingerprint(tool_name, action, arguments or {})
    with database.transaction() as conn:
        row = conn.execute(
            "SELECT * FROM agent_approvals WHERE user_id = ? AND tool_name = ? "
            "AND fingerprint = ? AND status = 'approved' AND consumed_at IS NULL "
            "AND expires_at >= ? ORDER BY decided_at LIMIT 1",
            (user_id, tool_name, digest, now),
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE agent_approvals SET consumed_at = ? WHERE id = ?",
            (now, row["id"]),
        )
    return _row(row)


def consume(approval_id: str, user_id: Optional[int], tool_name: str,
            action: str, arguments: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Consume one specific approved request, validating ownership and args.

    The update is conditional, so two concurrent executions cannot both win.
    """
    if user_id is None or not approval_id:
        return None
    now = _iso(_now())
    digest = fingerprint(tool_name, action, arguments or {})
    with database.transaction() as conn:
        row = conn.execute(
            "SELECT * FROM agent_approvals WHERE id = ?", (approval_id,)
        ).fetchone()
        if row is None:
            return None
        if (row["status"] != "approved" or row["consumed_at"]
                or int(row["user_id"] or 0) != int(user_id)
                or row["tool_name"] != tool_name or row["action"] != action
                or row["fingerprint"] != digest or row["expires_at"] < now):
            return None
        cursor = conn.execute(
            "UPDATE agent_approvals SET consumed_at = ? WHERE id = ? "
            "AND status = 'approved' AND consumed_at IS NULL",
            (now, approval_id),
        )
        if cursor.rowcount != 1:
            return None
    return _row(row)
