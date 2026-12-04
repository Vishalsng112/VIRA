"""Owned tables and migrations for the integrations module."""

from __future__ import annotations

from vira_server.platform.migrations import Migration
from vira_server.platform.ownership import OwnershipRegistry

MODULE = "integrations"
TABLES = (
    "plugin_registry",
    "generated_artifacts",
    "llm_usage",
    "notifications",
    "update_metadata",
)
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        module=MODULE,
        version=1,
        name="integrations_core",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS plugin_registry (
                plugin_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                version TEXT NOT NULL,
                entrypoint TEXT NOT NULL,
                permissions TEXT NOT NULL DEFAULT '[]',
                enabled INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'registered',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS generated_artifacts (
                artifact_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'proposed',
                approved_at TEXT NOT NULL DEFAULT '',
                spec TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS llm_usage (
                usage_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                input_tokens INTEGER NOT NULL DEFAULT 0,
                output_tokens INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS notifications (
                notification_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                read INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS update_metadata (
                metadata_id TEXT PRIMARY KEY,
                current_version TEXT NOT NULL,
                latest_version TEXT NOT NULL,
                release_url TEXT NOT NULL DEFAULT '',
                checked_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=2,
        name="integration_delivery_plugin_state",
        statements=(
            "ALTER TABLE notifications ADD COLUMN delivered INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE notifications ADD COLUMN delivery_detail TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plugin_registry ADD COLUMN last_error TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE plugin_registry ADD COLUMN registrations TEXT NOT NULL DEFAULT '{}'",
            "ALTER TABLE plugin_registry ADD COLUMN loaded_at TEXT NOT NULL DEFAULT ''",
        ),
    ),
)


def register_ownership(registry: OwnershipRegistry) -> None:
    registry.register(MODULE, TABLES)
