"""Versioned agent definitions and prompt rollback.

This is an optional, self-contained feature.  It keeps an immutable history of
every agent definition (including its system prompt and model configuration) so
an administrator can inspect an earlier revision and restore it.

Design notes
------------
* ``agent_definitions`` stays the single live row per agent.  This module only
  appends snapshots to ``prompt_versions`` and can copy a snapshot back into
  ``agent_definitions`` on activation.
* Records are content-addressed: saving an unchanged definition does not create
  a duplicate revision.
* Feature removal: delete this module and the ``route.agent_versions`` entry in
  ``vira/api/route_plane.py``.  The history table can then be dropped without
  affecting agent execution.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from vira.identity.auth import database

#: Fields persisted for one definition revision.  Keep this small and stable:
#: it is both the snapshot payload and the checksum input.
_FIELDS = (
    "agent_id",
    "name",
    "version",
    "module",
    "class_name",
    "description",
    "capabilities",
    "subscribed_events",
    "config",
    "enabled",
)
_REQUIRED = ("agent_id", "name", "module", "class_name")


class DefinitionNotFound(LookupError):
    """The agent or one of its revisions does not exist."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalise(definition: Dict[str, Any]) -> Dict[str, Any]:
    """Return the canonical, JSON-safe definition payload."""
    missing = [key for key in _REQUIRED if not definition.get(key)]
    if missing:
        raise ValueError("missing required field(s): " + ", ".join(missing))
    payload = {key: definition.get(key) for key in _FIELDS}
    payload["agent_id"] = str(payload["agent_id"])
    payload["version"] = str(payload.get("version") or "1.0.0")
    payload["description"] = str(payload.get("description") or "")
    payload["capabilities"] = list(payload.get("capabilities") or [])
    payload["subscribed_events"] = list(payload.get("subscribed_events") or [])
    payload["config"] = dict(payload.get("config") or {})
    payload["enabled"] = bool(payload.get("enabled", True))
    return payload


def _encode(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      default=str)


def checksum(payload: Dict[str, Any]) -> str:
    return hashlib.sha256(_encode(payload).encode("utf-8")).hexdigest()


def _row(row: Any) -> Dict[str, Any]:
    item = dict(row)
    item["payload"] = json.loads(item["payload"])
    item["checksum"] = str(item["checksum"])
    return item


def get_version(agent_id: str, revision: int) -> Dict[str, Any]:
    with database.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM prompt_versions "
            "WHERE agent_id = ? AND revision = ?",
            (agent_id, int(revision)),
        ).fetchone()
    if row is None:
        raise DefinitionNotFound(
            f"agent {agent_id!r} revision {revision} not found")
    return _row(row)


def list_versions(agent_id: str, limit: int = 50,
                  include_payload: bool = False) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit), 200))
    with database.get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM prompt_versions WHERE agent_id = ? "
            "ORDER BY revision DESC LIMIT ?",
            (agent_id, limit),
        ).fetchall()
    items = []
    for row in rows:
        item = _row(row)
        if not include_payload:
            item.pop("payload", None)
        items.append(item)
    return items


def latest_version(agent_id: str) -> Optional[Dict[str, Any]]:
    versions = list_versions(agent_id, limit=1)
    return versions[0] if versions else None


def record_definition(definition: Dict[str, Any], *,
                      source: str = "save",
                      user_id: Optional[int] = None) -> Dict[str, Any]:
    """Append a snapshot when the definition content changed.

    Returns the current (or newly created) revision.  Safe to call on every
    startup reconciliation.
    """
    payload = normalise(definition)
    body = _encode(payload)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()

    with database.transaction() as conn:
        latest = conn.execute(
            "SELECT revision, checksum FROM prompt_versions "
            "WHERE agent_id = ? ORDER BY revision DESC LIMIT 1",
            (payload["agent_id"],),
        ).fetchone()
        if latest is not None and str(latest["checksum"]) == digest:
            revision = int(latest["revision"])
        else:
            revision = int(latest["revision"]) + 1 if latest else 1
            conn.execute(
                """
                INSERT INTO prompt_versions
                    (agent_id, revision, version, checksum, payload, source,
                     created_by_user_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (payload["agent_id"], revision, payload["version"], digest,
                 body, str(source or "save"), user_id, _now()),
            )
    return get_version(payload["agent_id"], revision)


def save_definition(definition: Dict[str, Any], *,
                    source: str = "api",
                    user_id: Optional[int] = None) -> Dict[str, Any]:
    """Persist the live definition and append a revision."""
    payload = normalise(definition)
    database.upsert_agent_definition(payload)
    return record_definition(payload, source=source, user_id=user_id)


def activate_version(agent_id: str, revision: int, *,
                     source: str = "rollback",
                     user_id: Optional[int] = None) -> Dict[str, Any]:
    """Restore a historical snapshot as the live definition.

    The live agent is not restarted here; callers may reload the runtime after
    this returns.  Activation does not create a new revision because the content
    already exists in the history.
    """
    version = get_version(agent_id, revision)
    payload = normalise(version["payload"])
    database.upsert_agent_definition(payload)
    return {**version, "payload": payload, "source": str(source or "rollback"),
            "created_by_user_id": user_id}


def delete_versions(agent_id: str) -> int:
    """Remove all history for one agent (used by explicit purge/tests)."""
    with database.transaction() as conn:
        cursor = conn.execute(
            "DELETE FROM prompt_versions WHERE agent_id = ?", (agent_id,))
    return int(cursor.rowcount or 0)
