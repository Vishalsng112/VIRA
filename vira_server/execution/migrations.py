"""Owned tables and migrations for the execution module."""

from __future__ import annotations

from vira_server.platform.migrations import Migration
from vira_server.platform.ownership import OwnershipRegistry

MODULE = "execution"
TABLES = (
    "workspaces",
    "sandboxes",
    "sandbox_jobs",
    "storage_objects",
    "workspace_grants",
)
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        module=MODULE,
        version=1,
        name="execution_core",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS workspaces (
                workspace_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                organization_id TEXT,
                name TEXT NOT NULL,
                root TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS sandboxes (
                sandbox_id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'created',
                root TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS sandbox_jobs (
                job_id TEXT PRIMARY KEY,
                sandbox_id TEXT NOT NULL,
                command TEXT NOT NULL,
                status TEXT NOT NULL,
                output TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS storage_objects (
                object_id TEXT PRIMARY KEY,
                user_id INTEGER,
                key TEXT NOT NULL,
                path TEXT NOT NULL,
                size INTEGER NOT NULL DEFAULT 0,
                content_type TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=2,
        name="workspace_grants",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS workspace_grants (
                grant_id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                role TEXT NOT NULL DEFAULT 'read',
                created_at TEXT NOT NULL
            )
            """,
            "ALTER TABLE sandbox_jobs ADD COLUMN exit_code INTEGER",
            "ALTER TABLE sandbox_jobs ADD COLUMN truncated INTEGER NOT NULL DEFAULT 0",
        ),
    ),
)


def register_ownership(registry: OwnershipRegistry) -> None:
    registry.register(MODULE, TABLES)
