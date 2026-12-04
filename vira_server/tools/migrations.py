"""Owned tables and migrations for the tools module."""

from __future__ import annotations

from vira_server.platform.migrations import Migration
from vira_server.platform.ownership import OwnershipRegistry

MODULE = "tools"
TABLES = (
    "tool_calls",
    "mcp_servers",
    "tool_usage",
    "mcp_policies",
)
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        module=MODULE,
        version=1,
        name="tools_core",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS tool_calls (
                call_id TEXT PRIMARY KEY,
                tool_name TEXT NOT NULL,
                user_id INTEGER,
                status TEXT NOT NULL,
                arguments TEXT NOT NULL DEFAULT '{}',
                result TEXT NOT NULL DEFAULT '{}',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS mcp_servers (
                server_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                endpoint TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'configured',
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=2,
        name="tool_usage",
        statements=(
            "ALTER TABLE tool_calls ADD COLUMN duration_ms REAL NOT NULL DEFAULT 0",
            """
            CREATE TABLE IF NOT EXISTS tool_usage (
                tool_name TEXT PRIMARY KEY,
                calls INTEGER NOT NULL DEFAULT 0,
                successes INTEGER NOT NULL DEFAULT 0,
                failures INTEGER NOT NULL DEFAULT 0,
                total_ms REAL NOT NULL DEFAULT 0,
                last_called_at TEXT NOT NULL DEFAULT ''
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=3,
        name="mcp_registry",
        statements=(
            "ALTER TABLE mcp_servers ADD COLUMN transport TEXT NOT NULL DEFAULT 'stdio'",
            "ALTER TABLE mcp_servers ADD COLUMN command TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE mcp_servers ADD COLUMN args TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE mcp_servers ADD COLUMN env TEXT NOT NULL DEFAULT '{}'",
            "ALTER TABLE mcp_servers ADD COLUMN url TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE mcp_servers ADD COLUMN allowed_tools TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE mcp_servers ADD COLUMN denied_tools TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE mcp_servers ADD COLUMN last_error TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE mcp_servers ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE IF NOT EXISTS mcp_policies (
                policy_id TEXT PRIMARY KEY,
                server_id TEXT NOT NULL,
                subject_type TEXT NOT NULL DEFAULT 'default',
                subject_id TEXT NOT NULL DEFAULT '',
                allowed INTEGER NOT NULL DEFAULT 1,
                allowed_tools TEXT NOT NULL DEFAULT '[]',
                denied_tools TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
)


def register_ownership(registry: OwnershipRegistry) -> None:
    registry.register(MODULE, TABLES)
