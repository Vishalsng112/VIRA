"""Tool call audit persistence."""

from __future__ import annotations

import json

from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope
from vira_server.tools.contracts import ToolCallRecord, ToolUsage

MODULE = "tools"
TABLES = ("tool_calls", "mcp_servers")


def _json(value) -> str:
    return json.dumps(value, default=str)


def _load(value: str) -> dict:
    try:
        loaded = json.loads(value or "{}")
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


class ToolCallStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def record(
        self,
        call_id: str,
        tool_name: str,
        user_id: int | None,
        status: str,
        arguments: dict,
        result: dict | None = None,
        error: str = "",
        duration_ms: float = 0.0,
    ) -> ToolCallRecord:
        created_at = iso_now()
        success = 1 if status == "ok" else 0
        failure = 0 if success else 1
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO tool_calls
                    (call_id, tool_name, user_id, status, arguments,
                     result, error, duration_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    call_id,
                    tool_name,
                    user_id,
                    status,
                    _json(arguments),
                    _json(result or {}),
                    error,
                    duration_ms,
                    created_at,
                ),
            )
            connection.execute(
                """
                INSERT INTO tool_usage
                    (tool_name, calls, successes, failures, total_ms, last_called_at)
                VALUES (?, 1, ?, ?, ?, ?)
                ON CONFLICT (tool_name) DO UPDATE SET
                    calls = tool_usage.calls + 1,
                    successes = tool_usage.successes + excluded.successes,
                    failures = tool_usage.failures + excluded.failures,
                    total_ms = tool_usage.total_ms + excluded.total_ms,
                    last_called_at = excluded.last_called_at
                """,
                (tool_name, success, failure, duration_ms, created_at),
            )
        return ToolCallRecord(
            call_id=call_id,
            tool_name=tool_name,
            user_id=user_id,
            status=status,
            arguments=arguments,
            result=result or {},
            error=error,
            duration_ms=duration_ms,
            created_at=created_at,
        )

    def list_calls(self, user_id: int | None = None, limit: int = 100) -> list[ToolCallRecord]:
        if user_id is None:
            rows = self.scope.fetchall(
                "SELECT * FROM tool_calls ORDER BY created_at DESC LIMIT ?",
                (max(1, min(int(limit), 200)),),
            )
        else:
            rows = self.scope.fetchall(
                "SELECT * FROM tool_calls WHERE user_id = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (user_id, max(1, min(int(limit), 200))),
            )
        return [
            ToolCallRecord(
                call_id=row["call_id"],
                tool_name=row["tool_name"],
                user_id=row["user_id"],
                status=row["status"],
                arguments=_load(row["arguments"]),
                result=_load(row["result"]),
                error=row["error"],
                duration_ms=float(row["duration_ms"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def usage(self, limit: int = 100) -> list[ToolUsage]:
        rows = self.scope.fetchall(
            "SELECT * FROM tool_usage ORDER BY calls DESC, tool_name LIMIT ?",
            (max(1, min(int(limit), 200)),),
        )
        return [
            ToolUsage(
                tool_name=row["tool_name"],
                calls=int(row["calls"]),
                successes=int(row["successes"]),
                failures=int(row["failures"]),
                total_ms=float(row["total_ms"]),
                last_called_at=row["last_called_at"],
            )
            for row in rows
        ]
