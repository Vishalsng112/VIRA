"""Owned tables and migrations for the devices module."""

from __future__ import annotations

from vira_server.platform.migrations import Migration
from vira_server.platform.ownership import OwnershipRegistry

MODULE = "devices"
TABLES = (
    "devices",
    "device_events",
    "device_consents",
    "device_commands",
    "push_tokens",
    "insight_rollups",
    "device_pairings",
    "device_access_grants",
    "push_deliveries",
)
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        module=MODULE,
        version=1,
        name="devices_core",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS devices (
                device_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                platform TEXT NOT NULL,
                app_version TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                capabilities TEXT NOT NULL DEFAULT '[]',
                credential_id TEXT NOT NULL,
                credential_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL DEFAULT ''
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS device_events (
                event_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                schema_version INTEGER NOT NULL DEFAULT 1,
                occurred_at TEXT NOT NULL,
                received_at TEXT NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}'
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS device_consents (
                device_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                granted INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (device_id, event_type)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS device_commands (
                command_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                command_type TEXT NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'queued',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS push_tokens (
                token_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                token TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT 'fcm',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS insight_rollups (
                device_id TEXT NOT NULL,
                day TEXT NOT NULL,
                focus_minutes INTEGER NOT NULL DEFAULT 0,
                screen_minutes INTEGER NOT NULL DEFAULT 0,
                summary TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (device_id, day)
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=2,
        name="device_pairing_access_push",
        statements=(
            "ALTER TABLE devices ADD COLUMN visibility TEXT NOT NULL DEFAULT 'private'",
            "ALTER TABLE device_commands ADD COLUMN result TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE device_commands ADD COLUMN acknowledged_at TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE IF NOT EXISTS device_pairings (
                pairing_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                code TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS device_access_grants (
                grant_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                grantee_user_id INTEGER NOT NULL,
                role TEXT NOT NULL DEFAULT 'view',
                created_at TEXT NOT NULL
            )
            """,
            "CREATE UNIQUE INDEX IF NOT EXISTS device_access_grants_unique "
            "ON device_access_grants(device_id, grantee_user_id)",
            """
            CREATE TABLE IF NOT EXISTS push_deliveries (
                delivery_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'queued',
                detail TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
)


def register_ownership(registry: OwnershipRegistry) -> None:
    registry.register(MODULE, TABLES)
