"""Forward-only module migrations and migration history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry

HISTORY_TABLE = "schema_migrations"
PLATFORM_MODULE = "platform"
TABLES = (
    HISTORY_TABLE,
    "platform_state",
    "platform_checkpoints",
    "scheduler_jobs",
    "lifecycle_journal",
)


class MigrationError(RuntimeError):
    """A migration failed or is invalid."""


def register_ownership(registry: OwnershipRegistry) -> None:
    registry.register(PLATFORM_MODULE, TABLES)


@dataclass(frozen=True)
class Migration:
    module: str
    version: int
    name: str
    statements: tuple[str, ...]


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        module=PLATFORM_MODULE,
        version=1,
        name="platform_runtime",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS platform_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS platform_checkpoints (
                checkpoint_id TEXT PRIMARY KEY,
                state TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS scheduler_jobs (
                job_id TEXT PRIMARY KEY,
                run_at TEXT NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS lifecycle_journal (
                entry_id TEXT PRIMARY KEY,
                component_id TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
)


class MigrationRunner:
    def __init__(self, database: Database) -> None:
        self.database = database

    def _ensure_history(self, connection) -> None:
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {HISTORY_TABLE} (
                module TEXT NOT NULL,
                version INTEGER NOT NULL,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL,
                PRIMARY KEY (module, version)
            )
            """
        )

    def _applied(self, connection) -> set[tuple[str, int]]:
        rows = connection.execute(
            f"SELECT module, version FROM {HISTORY_TABLE}"
        ).fetchall()
        return {(row["module"], int(row["version"])) for row in rows}

    def apply(self, migrations: Iterable[Migration]) -> list[Migration]:
        ordered = sorted(migrations, key=lambda item: (item.module, item.version))
        seen: set[tuple[str, int]] = set()
        for migration in ordered:
            key = (migration.module, migration.version)
            if key in seen:
                raise MigrationError(f"duplicate migration {migration.module}@{migration.version}")
            seen.add(key)
            if migration.version < 1:
                raise MigrationError(f"invalid migration version {migration.version}")

        applied: list[Migration] = []
        with self.database.transaction() as connection:
            self._ensure_history(connection)
            done = self._applied(connection)
            for migration in ordered:
                key = (migration.module, migration.version)
                if key in done:
                    continue
                try:
                    for statement in migration.statements:
                        connection.execute(statement)
                    connection.execute(
                        f"INSERT INTO {HISTORY_TABLE} "
                        "(module, version, name, applied_at) VALUES (?, ?, ?, ?)",
                        (
                            migration.module,
                            migration.version,
                            migration.name,
                            datetime.now(timezone.utc).isoformat(),
                        ),
                    )
                except Exception as exc:
                    raise MigrationError(
                        f"migration {migration.module}@{migration.version} failed"
                    ) from exc
                applied.append(migration)
        return applied
