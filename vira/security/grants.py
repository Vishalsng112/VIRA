"""Scoped permission grants.

Grants are reusable approvals bound to a principal, agent scope, capability,
resource pattern, environment and temporal scope. They never override a policy
`deny`; they only satisfy an `ask` when the resource and context match.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from typing import Any, Dict, Iterable, List, Optional

from vira.identity.auth import database

TEMPORAL_SCOPES = ("call", "run", "conversation", "project", "persistent")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row(row) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    item = dict(row)
    try:
        item["constraints"] = json.loads(item.get("constraints") or "{}")
    except (TypeError, ValueError):
        item["constraints"] = {}
    return item


def normalize_resource(value: str) -> str:
    return str(value or "").replace("\\", "/")


def resource_matches(pattern: str, value: str) -> bool:
    """Match a grant pattern against one concrete resource.

    ``*`` and ``?`` follow shell glob semantics, which is the same shape used
    by policy rules and OpenCode-style resource patterns.
    """
    left = normalize_resource(pattern)
    right = normalize_resource(value)
    if not left or not right:
        return False
    if left == "*":
        return True
    return fnmatchcase(right, left)


def create_grant(
    *,
    principal_id: int,
    capability: str,
    action: str,
    resource_pattern: str,
    agent_scope: str = "*",
    organization_id: Optional[str] = None,
    resource_kind: str = "path",
    environment: str = "host_workspace",
    temporal_scope: str = "run",
    scope_id: Optional[str] = None,
    constraints: Optional[Dict[str, Any]] = None,
    parent_grant_id: Optional[str] = None,
    source_approval_id: Optional[str] = None,
    created_by: Optional[int] = None,
    expires_at: Optional[str] = None,
    max_uses: Optional[int] = None,
    delegate: bool = False,
) -> Dict[str, Any]:
    if temporal_scope not in TEMPORAL_SCOPES:
        raise ValueError(f"unknown temporal scope: {temporal_scope}")
    if not capability or not action or not resource_pattern:
        raise ValueError("capability, action and resource_pattern are required")
    grant_id = str(uuid.uuid4())
    with database.transaction() as conn:
        conn.execute(
            """
            INSERT INTO permission_grants
                (id, principal_id, organization_id, agent_scope, capability,
                 action, resource_kind, resource_pattern, environment,
                 temporal_scope, scope_id, constraints, parent_grant_id,
                 source_approval_id, created_by, created_at, expires_at,
                 max_uses, used_count, delegate)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                grant_id, principal_id, organization_id, agent_scope,
                capability, action, resource_kind, resource_pattern,
                environment, temporal_scope, scope_id,
                json.dumps(constraints or {}, default=str),
                parent_grant_id, source_approval_id, created_by, _now(),
                expires_at, max_uses, 1 if delegate else 0,
            ),
        )
    return get_grant(grant_id) or {}


def get_grant(grant_id: str) -> Optional[Dict[str, Any]]:
    with database.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM permission_grants WHERE id = ?", (grant_id,)
        ).fetchone()
    return _row(row)


def list_grants(
    *,
    principal_id: Optional[int] = None,
    organization_id: Optional[str] = None,
    agent_scope: Optional[str] = None,
    capability: Optional[str] = None,
    action: Optional[str] = None,
    environment: Optional[str] = None,
    temporal_scope: Optional[str] = None,
    scope_id: Optional[str] = None,
    include_revoked: bool = False,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    values: List[Any] = []
    for column, value in (
        ("principal_id", principal_id),
        ("organization_id", organization_id),
        ("agent_scope", agent_scope),
        ("capability", capability),
        ("action", action),
        ("environment", environment),
        ("temporal_scope", temporal_scope),
        ("scope_id", scope_id),
    ):
        if value is not None:
            clauses.append(f"{column} = ?")
            values.append(value)
    if not include_revoked:
        clauses.append("revoked_at IS NULL")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(max(1, min(int(limit), 500)))
    with database.get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM permission_grants {where} "
            "ORDER BY created_at DESC LIMIT ?",
            values,
        ).fetchall()
    return [_row(row) for row in rows]


def matching_grants(
    *,
    principal_id: int,
    capability: str,
    action: str,
    resource: str,
    environment: str,
    organization_id: Optional[str] = None,
    agent_scope: Optional[str] = None,
    temporal_scope: Optional[str] = None,
    scope_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return active grants whose pattern matches the concrete resource."""
    candidates = list_grants(
        principal_id=principal_id,
        capability=capability,
        action=action,
        environment=environment,
        temporal_scope=temporal_scope,
        scope_id=scope_id,
    )
    now = _now()
    result = []
    for grant in candidates:
        if grant.get("revoked_at"):
            continue
        if grant.get("expires_at") and grant["expires_at"] < now:
            continue
        if organization_id is None:
            if grant.get("organization_id"):
                continue
        elif grant.get("organization_id") not in (organization_id, None):
            continue
        if agent_scope is not None and grant.get("agent_scope") not in (
                agent_scope, "*"):
            continue
        if grant.get("max_uses") is not None and int(
                grant.get("used_count") or 0) >= int(grant["max_uses"]):
            continue
        if resource_matches(grant.get("resource_pattern", ""), resource):
            result.append(grant)
    return result


TEMPORAL_RANK = {
    "call": 5,
    "run": 4,
    "conversation": 3,
    "project": 2,
    "persistent": 1,
}


def grant_applies(
    grant: Dict[str, Any],
    *,
    run_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    project_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
    delegated: bool = False,
) -> bool:
    """Return whether a grant's scope contains this request."""
    if delegated and not bool(grant.get("delegate")):
        return False
    scope = grant.get("temporal_scope")
    scope_id = grant.get("scope_id")
    if scope == "run":
        return run_id is not None and scope_id == run_id
    if scope == "conversation":
        return conversation_id is not None and scope_id == conversation_id
    if scope == "project":
        return scope_id is not None and scope_id in {
            value for value in (project_id, workspace_id) if value is not None
        }
    if scope == "persistent":
        return True
    return False


def applicable_grants(
    *,
    principal_id: int,
    capability: str,
    action: str,
    resource: str,
    environment: str,
    organization_id: Optional[str] = None,
    agent_scope: Optional[str] = None,
    run_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    project_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
    delegated: bool = False,
) -> List[Dict[str, Any]]:
    """Return all active grants that cover this request, narrowest first."""
    candidates = matching_grants(
        principal_id=principal_id,
        organization_id=organization_id,
        agent_scope=agent_scope,
        capability=capability,
        action=action,
        resource=resource,
        environment=environment,
    )
    result = [grant for grant in candidates if grant_applies(
        grant, run_id=run_id, conversation_id=conversation_id,
        project_id=project_id, workspace_id=workspace_id,
        delegated=delegated)]
    result.sort(
        key=lambda grant: TEMPORAL_RANK.get(
            str(grant.get("temporal_scope") or ""), 0),
        reverse=True,
    )
    return result


def consume_grant(
    grant_id: str,
    *,
    principal_id: int,
    capability: str,
    action: str,
    resource: str,
    environment: str,
    organization_id: Optional[str] = None,
    agent_scope: Optional[str] = None,
    run_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    project_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
    delegated: bool = False,
) -> Optional[Dict[str, Any]]:
    """Validate and atomically consume one scoped grant."""
    grant = get_grant(grant_id)
    if grant is None or grant.get("revoked_at"):
        return None
    now = _now()
    if grant.get("expires_at") and grant["expires_at"] < now:
        return None
    if int(grant.get("principal_id") or 0) != int(principal_id):
        return None
    if grant.get("capability") != capability:
        return None
    if grant.get("action") != action:
        return None
    if grant.get("environment") != environment:
        return None
    if organization_id is None:
        if grant.get("organization_id"):
            return None
    elif grant.get("organization_id") not in (organization_id, None):
        return None
    if agent_scope is not None and grant.get("agent_scope") not in (
            agent_scope, "*"):
        return None
    if not grant_applies(
            grant, run_id=run_id, conversation_id=conversation_id,
            project_id=project_id, workspace_id=workspace_id,
            delegated=delegated):
        return None
    if not resource_matches(grant.get("resource_pattern", ""), resource):
        return None
    if not mark_used(grant_id):
        return None
    return grant


def revoke_grant(grant_id: str, *, revoked_by: Optional[int] = None) -> bool:
    with database.transaction() as conn:
        cursor = conn.execute(
            "UPDATE permission_grants SET revoked_at = ? "
            "WHERE id = ? AND revoked_at IS NULL",
            (_now(), grant_id),
        )
        changed = cursor.rowcount == 1
    return changed


def expire_grants(now: Optional[str] = None) -> int:
    moment = now or _now()
    with database.transaction() as conn:
        cursor = conn.execute(
            "UPDATE permission_grants SET revoked_at = ? "
            "WHERE revoked_at IS NULL AND expires_at IS NOT NULL "
            "AND expires_at < ?",
            (moment, moment),
        )
        count = int(cursor.rowcount or 0)
    return count


def mark_used(grant_id: str) -> bool:
    with database.transaction() as conn:
        cursor = conn.execute(
            "UPDATE permission_grants SET used_count = used_count + 1 "
            "WHERE id = ? AND revoked_at IS NULL "
            "AND (max_uses IS NULL OR used_count < max_uses)",
            (grant_id,),
        )
        changed = cursor.rowcount == 1
    return changed
