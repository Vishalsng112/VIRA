"""Owned tables and migrations for the security module."""

from __future__ import annotations

from vira_server.platform.migrations import Migration
from vira_server.platform.ownership import OwnershipRegistry

MODULE = "security"
TABLES = (
    "approvals",
    "grants",
    "policy_rules",
)
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        module=MODULE,
        version=1,
        name="security_core",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS approvals (
                approval_id TEXT PRIMARY KEY,
                principal_id TEXT NOT NULL,
                action TEXT NOT NULL,
                resource TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL DEFAULT ''
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS grants (
                grant_id TEXT PRIMARY KEY,
                principal_id TEXT NOT NULL,
                capability TEXT NOT NULL,
                resource_pattern TEXT NOT NULL,
                expires_at TEXT NOT NULL DEFAULT '',
                delegate INTEGER NOT NULL DEFAULT 0
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS policy_rules (
                rule_id TEXT PRIMARY KEY,
                effect TEXT NOT NULL,
                capability TEXT NOT NULL,
                resource_pattern TEXT NOT NULL DEFAULT '*'
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=2,
        name="approval_capability",
        statements=(
            "ALTER TABLE approvals ADD COLUMN capability TEXT NOT NULL DEFAULT ''",
        ),
    ),
)


def register_ownership(registry: OwnershipRegistry) -> None:
    registry.register(MODULE, TABLES)
