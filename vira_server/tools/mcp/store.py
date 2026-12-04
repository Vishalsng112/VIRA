"""Persistence for MCP servers and tool policies."""

from __future__ import annotations

import json
import uuid

from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope
from vira_server.tools.mcp.contracts import (
    MCPPolicy,
    MCPPolicyRequest,
    MCPServerConfig,
    MCPServerCreateRequest,
)
from vira_server.tools.store import MODULE, TABLES


def _json(value) -> str:
    return json.dumps(value, default=str)


def _load_list(value: str) -> list:
    try:
        loaded = json.loads(value or "[]")
    except json.JSONDecodeError:
        return []
    return loaded if isinstance(loaded, list) else []


def _load_dict(value: str) -> dict:
    try:
        loaded = json.loads(value or "{}")
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


class MCPServerStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def create(self, request: MCPServerCreateRequest) -> MCPServerConfig:
        config = MCPServerConfig(
            server_id=str(uuid.uuid4()),
            name=request.name,
            transport=request.transport,
            command=request.command,
            args=request.args,
            env=request.env,
            url=request.url,
            allowed_tools=request.allowed_tools,
            denied_tools=request.denied_tools,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO mcp_servers
                    (server_id, name, endpoint, status, created_at, transport,
                     command, args, env, url, allowed_tools, denied_tools,
                     last_error, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?)
                """,
                (
                    config.server_id,
                    config.name,
                    config.url,
                    config.status,
                    iso_now(),
                    config.transport,
                    config.command,
                    _json(list(config.args)),
                    _json(config.env),
                    config.url,
                    _json(list(config.allowed_tools)),
                    _json(list(config.denied_tools)),
                    iso_now(),
                ),
            )
        return config

    def list(self) -> list[MCPServerConfig]:
        rows = self.scope.fetchall(
            "SELECT * FROM mcp_servers ORDER BY created_at"
        )
        return [self._server(row) for row in rows]

    def get(self, server_id: str) -> MCPServerConfig | None:
        row = self.scope.fetchone(
            "SELECT * FROM mcp_servers WHERE server_id = ?",
            (server_id,),
        )
        return self._server(row) if row else None

    def update_status(self, server_id: str, status: str, error: str = "") -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                "UPDATE mcp_servers SET status = ?, last_error = ?, updated_at = ? "
                "WHERE server_id = ?",
                (status, error, iso_now(), server_id),
            )

    def delete(self, server_id: str) -> bool:
        with self.scope.transaction() as connection:
            connection.execute(
                "DELETE FROM mcp_policies WHERE server_id = ?",
                (server_id,),
            )
            cursor = connection.execute(
                "DELETE FROM mcp_servers WHERE server_id = ?",
                (server_id,),
            )
            return cursor.rowcount == 1

    def add_policy(self, server_id: str, request: MCPPolicyRequest) -> MCPPolicy:
        policy = MCPPolicy(
            policy_id=str(uuid.uuid4()),
            server_id=server_id,
            subject_type=request.subject_type,
            subject_id=request.subject_id,
            allowed=request.allowed,
            allowed_tools=request.allowed_tools,
            denied_tools=request.denied_tools,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO mcp_policies
                    (policy_id, server_id, subject_type, subject_id, allowed,
                     allowed_tools, denied_tools, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    policy.policy_id,
                    server_id,
                    policy.subject_type,
                    policy.subject_id,
                    int(policy.allowed),
                    _json(list(policy.allowed_tools)),
                    _json(list(policy.denied_tools)),
                    iso_now(),
                ),
            )
        return policy

    def list_policies(self, server_id: str) -> list[MCPPolicy]:
        rows = self.scope.fetchall(
            "SELECT * FROM mcp_policies WHERE server_id = ? ORDER BY created_at",
            (server_id,),
        )
        return [
            MCPPolicy(
                policy_id=row["policy_id"],
                server_id=row["server_id"],
                subject_type=row["subject_type"],
                subject_id=row["subject_id"],
                allowed=bool(row["allowed"]),
                allowed_tools=tuple(_load_list(row["allowed_tools"])),
                denied_tools=tuple(_load_list(row["denied_tools"])),
            )
            for row in rows
        ]

    def delete_policy(self, server_id: str, policy_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM mcp_policies WHERE server_id = ? AND policy_id = ?",
                (server_id, policy_id),
            )
            return cursor.rowcount == 1

    @staticmethod
    def _server(row) -> MCPServerConfig:
        return MCPServerConfig(
            server_id=row["server_id"],
            name=row["name"],
            transport=row["transport"] if "transport" in row.keys() else "stdio",
            command=row["command"] if "command" in row.keys() else "",
            args=tuple(_load_list(row["args"])) if "args" in row.keys() else (),
            env=_load_dict(row["env"]) if "env" in row.keys() else {},
            url=row["url"] if "url" in row.keys() else row["endpoint"],
            status=row["status"],
            allowed_tools=tuple(_load_list(row["allowed_tools"]))
            if "allowed_tools" in row.keys() else (),
            denied_tools=tuple(_load_list(row["denied_tools"]))
            if "denied_tools" in row.keys() else (),
            last_error=row["last_error"] if "last_error" in row.keys() else "",
        )
