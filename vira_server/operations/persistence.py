"""Persistence composition shared by the API, worker and CLI."""

from __future__ import annotations

from vira_server.agent import migrations as agent_migrations
from vira_server.devices import migrations as device_migrations
from vira_server.execution import migrations as execution_migrations
from vira_server.identity import migrations as identity_migrations
from vira_server.integrations import migrations as integration_migrations
from vira_server.knowledge import migrations as knowledge_migrations
from vira_server.operations import migrations as operation_migrations
from vira_server.platform import migrations as platform_migrations
from vira_server.platform.database import Database
from vira_server.platform.migrations import Migration, MigrationRunner
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.settings import ServerSettings
from vira_server.security import migrations as security_migrations
from vira_server.tools import migrations as tool_migrations

MODULE_SCHEMAS = (
    platform_migrations,
    identity_migrations,
    security_migrations,
    knowledge_migrations,
    execution_migrations,
    device_migrations,
    tool_migrations,
    integration_migrations,
    agent_migrations,
    operation_migrations,
)


def build_ownership_registry() -> OwnershipRegistry:
    registry = OwnershipRegistry()
    for schema in MODULE_SCHEMAS:
        schema.register_ownership(registry)
    return registry


def all_migrations() -> tuple[Migration, ...]:
    migrations: list[Migration] = []
    for schema in MODULE_SCHEMAS:
        migrations.extend(schema.MIGRATIONS)
    return tuple(migrations)


def database_from_settings(settings: ServerSettings) -> Database:
    return Database.from_settings(settings)


def apply_migrations(settings: ServerSettings) -> list[Migration]:
    return MigrationRunner(database_from_settings(settings)).apply(all_migrations())
