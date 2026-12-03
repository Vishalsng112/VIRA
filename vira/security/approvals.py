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

from vira.identity.auth import database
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
    try:
        item["proposal"] = json.loads(item.get("proposal") or "{}")
    except (TypeError, ValueError):
        item["proposal"] = {}
    try:
        item["context"] = json.loads(item.get("context") or "{}")
    except (TypeError, ValueError):
        item["context"] = {}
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
    proposal: Optional[Dict[str, Any]] = None,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    expire_stale()
    approval_id = str(uuid.uuid4())
    created = _now()
    expires = created + timedelta(minutes=max(1, int(ttl_minutes or DEFAULT_TTL_MINUTES)))
    safe_arguments = redact(arguments or {})
    digest = fingerprint(tool_name, action, arguments or {})
    with database.transaction() as conn:
        # Repeated identical calls within the same run reuse the pending
        # request instead of creating an approval-queue spam loop. Identical
        # calls from a later run get a new request: an approval is bound to one
        # run and must not authorize two runs.
        existing = conn.execute(
            "SELECT * FROM agent_approvals WHERE "
            "(user_id = ? OR (user_id IS NULL AND ? IS NULL)) "
            "AND tool_name = ? AND fingerprint = ? AND status = 'pending' "
            "AND expires_at >= ? "
            "AND ((run_id IS NULL AND ? IS NULL) OR run_id = ?) "
            "ORDER BY created_at DESC LIMIT 1",
            (user_id, user_id, tool_name, digest, _iso(created),
             run_id, run_id),
        ).fetchone()
        if existing is not None:
            updates = []
            values = []
            if proposal and not existing["proposal"]:
                updates.append("proposal = ?")
                values.append(json.dumps(proposal, default=str, ensure_ascii=False))
            if context and not existing["context"]:
                updates.append("context = ?")
                values.append(json.dumps(context, default=str, ensure_ascii=False))
            if updates:
                values.append(existing["id"])
                conn.execute(
                    "UPDATE agent_approvals SET " + ", ".join(updates) +
                    " WHERE id = ?", values)
                existing = conn.execute(
                    "SELECT * FROM agent_approvals WHERE id = ?",
                    (existing["id"],)).fetchone()
            return _row(existing)
        conn.execute(
            "INSERT INTO agent_approvals "
            "(id, run_id, user_id, agent_id, tool_name, action, fingerprint, arguments, "
            " reason, proposal, context, status, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
            (approval_id, run_id, user_id, agent_id, tool_name, action, digest,
             json.dumps(safe_arguments, default=str, ensure_ascii=False),
             str(reason or "")[:500],
             json.dumps(proposal or {}, default=str, ensure_ascii=False),
             json.dumps(context or {}, default=str, ensure_ascii=False),
             _iso(created), _iso(expires)),
        )
    return get_request(approval_id) or {}


def set_grant_id(approval_id: str, grant_id: str) -> bool:
    with database.transaction() as conn:
        cursor = conn.execute(
            "UPDATE agent_approvals SET grant_id = ? WHERE id = ?",
            (grant_id, approval_id),
        )
        changed = cursor.rowcount == 1
    return changed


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


def find_run_approved(user_id: Optional[int], run_id: Optional[str],
                      tool_name: str, action: str,
                      arguments: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return an approved request reusable by identical calls in this run.

    Reuse is deliberately limited to the same run, tool, action and exact
    argument fingerprint. It never crosses runs and never authorizes a
    different call.
    """
    if user_id is None or run_id is None:
        return None
    now = _iso(_now())
    digest = fingerprint(tool_name, action, arguments or {})
    with database.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM agent_approvals WHERE user_id = ? AND run_id = ? "
            "AND tool_name = ? AND action = ? AND fingerprint = ? "
            "AND status = 'approved' AND expires_at >= ? "
            "ORDER BY decided_at DESC LIMIT 1",
            (user_id, run_id, tool_name, action, digest, now),
        ).fetchone()
    return _row(row)


def find_approved(user_id: Optional[int], tool_name: str, action: str,
                  arguments: Dict[str, Any],
                  run_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Consume one matching approved request, if it exists and is unexpired."""
    if user_id is None:
        return None
    now = _iso(_now())
    digest = fingerprint(tool_name, action, arguments or {})
    query = (
        "SELECT * FROM agent_approvals WHERE user_id = ? AND tool_name = ? "
        "AND fingerprint = ? AND status = 'approved' AND consumed_at IS NULL "
        "AND expires_at >= ?"
    )
    values: List[Any] = [user_id, tool_name, digest, now]
    if run_id is not None:
        query += " AND run_id = ?"
        values.append(run_id)
    query += " ORDER BY decided_at LIMIT 1"
    with database.transaction() as conn:
        row = conn.execute(query, values).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE agent_approvals SET consumed_at = ? WHERE id = ?",
            (now, row["id"]),
        )
    return _row(row)


def consume(approval_id: str, user_id: Optional[int], tool_name: str,
            action: str, arguments: Dict[str, Any], *,
            run_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Validate and consume an approved request.

    An approval is single-use across runs, but identical calls in the same run
    may reuse it until it expires. The run id is part of the security boundary:
    a missing or different run id falls back to strict single-use behaviour.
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
        if (row["status"] != "approved"
                or int(row["user_id"] or 0) != int(user_id)
                or row["tool_name"] != tool_name or row["action"] != action
                or row["fingerprint"] != digest or row["expires_at"] < now):
            return None
        reuse = bool(run_id is not None and row["run_id"] == run_id)
        if row["consumed_at"] and not reuse:
            return None
        cursor = conn.execute(
            "UPDATE agent_approvals SET consumed_at = ? WHERE id = ? "
            "AND status = 'approved' AND (consumed_at IS NULL OR ?)",
            (now, approval_id, 1 if reuse else 0),
        )
        if cursor.rowcount != 1:
            return None
    return _row(row)
