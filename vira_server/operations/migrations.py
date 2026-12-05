"""Owned tables and migrations for the operations module."""

from __future__ import annotations

from vira_server.platform.migrations import Migration
from vira_server.platform.ownership import OwnershipRegistry

MODULE = "operations"
TABLES = (
    "jobs",
    "job_leases",
    "worker_heartbeats",
    "outbox_events",
    "alerts",
    "backup_records",
)
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        module=MODULE,
        version=1,
        name="operations_core",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                type TEXT NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 5,
                available_at TEXT NOT NULL,
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS job_leases (
                job_id TEXT PRIMARY KEY,
                worker_id TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS outbox_events (
                event_id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                available_at TEXT NOT NULL,
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS alerts (
                alert_id TEXT PRIMARY KEY,
                severity TEXT NOT NULL,
                component TEXT NOT NULL,
                message TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS backup_records (
                backup_id TEXT PRIMARY KEY,
                path TEXT NOT NULL,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=2,
        name="operations_parity",
        statements=(
            "ALTER TABLE backup_records ADD COLUMN encrypted INTEGER NOT NULL DEFAULT 0",
        ),
    ),
    Migration(
        module=MODULE,
        version=3,
        name="worker_heartbeats",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS worker_heartbeats (
                worker_id TEXT PRIMARY KEY,
                started_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            )
            """,
        ),
    ),
)


def register_ownership(registry: OwnershipRegistry) -> None:
    registry.register(MODULE, TABLES)
