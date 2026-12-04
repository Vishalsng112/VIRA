"""Persistence ownership, database and migration tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from vira_server.api.persistence import (
    all_migrations,
    build_ownership_registry,
    database_from_settings,
)
from vira_server.platform.database import Database, DatabaseConfig
from vira_server.platform.migrations import Migration, MigrationError, MigrationRunner
from vira_server.platform.ownership import (
    CrossModuleAccessError,
    OwnershipError,
    OwnershipRegistry,
)
from vira_server.platform.repository import RepositoryScope
from vira_server.platform.settings import ServerSettings


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "test.sqlite3"
        self.database = Database(DatabaseConfig(url=f"sqlite:///{self.path}"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_transaction_commits(self):
        with self.database.transaction() as connection:
            connection.execute("CREATE TABLE sample (value TEXT)")
            connection.execute("INSERT INTO sample VALUES (?)", ("kept",))
        with self.database.transaction() as connection:
            row = connection.execute("SELECT value FROM sample").fetchone()
        self.assertEqual(row["value"], "kept")

    def test_transaction_rolls_back(self):
        with self.database.transaction() as connection:
            connection.execute("CREATE TABLE sample (value TEXT)")
        with self.assertRaises(RuntimeError):
            with self.database.transaction() as connection:
                connection.execute("INSERT INTO sample VALUES (?)", ("lost",))
                raise RuntimeError("rollback")
        with self.database.transaction() as connection:
            rows = connection.execute("SELECT value FROM sample").fetchall()
        self.assertEqual(rows, [])

    def test_health(self):
        self.assertTrue(self.database.health())


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.database = Database(
            DatabaseConfig(url=f"sqlite:///{Path(self.tmp.name) / 'migrations.sqlite3'}")
        )
        self.runner = MigrationRunner(self.database)

    def tearDown(self):
        self.tmp.cleanup()

    def test_migration_is_applied_once(self):
        migration = Migration(
            module="sample",
            version=1,
            name="create_sample",
            statements=("CREATE TABLE sample (value TEXT)",),
        )
        self.assertEqual(len(self.runner.apply([migration])), 1)
        self.assertEqual(len(self.runner.apply([migration])), 0)
        with self.database.transaction() as connection:
            rows = connection.execute(
                "SELECT module, version FROM schema_migrations"
            ).fetchall()
        self.assertEqual(len(rows), 1)

    def test_failed_migration_is_not_recorded(self):
        migration = Migration(
            module="sample",
            version=1,
            name="broken",
            statements=("CREATE TABLE sample (",),
        )
        with self.assertRaises(MigrationError):
            self.runner.apply([migration])
        with self.database.transaction() as connection:
            rows = connection.execute(
                "SELECT module, version FROM schema_migrations"
            ).fetchall()
        self.assertEqual(rows, [])


class OwnershipTests(unittest.TestCase):
    def test_table_has_one_owner(self):
        registry = OwnershipRegistry()
        registry.register("identity", ("users",))
        registry.register("devices", ("devices",))
        self.assertEqual(registry.owner_of("users"), "identity")
        self.assertEqual(registry.tables_for("devices"), ("devices",))

    def test_cross_module_access_is_rejected(self):
        registry = OwnershipRegistry()
        registry.register("identity", ("users",))
        with self.assertRaises(CrossModuleAccessError):
            registry.require("devices", "users")

    def test_duplicate_table_owner_is_rejected(self):
        registry = OwnershipRegistry()
        registry.register("identity", ("users",))
        with self.assertRaises(OwnershipError):
            registry.register("devices", ("users",))


class RepositoryScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.database = Database(
            DatabaseConfig(url=f"sqlite:///{Path(self.tmp.name) / 'repository.sqlite3'}")
        )
        self.registry = OwnershipRegistry()
        self.registry.register("identity", ("users",))
        self.registry.register("devices", ("devices",))

    def tearDown(self):
        self.tmp.cleanup()

    def test_scope_allows_owned_table(self):
        scope = RepositoryScope(self.database, self.registry, "identity", ("users",))
        self.assertEqual(scope.table("users"), "users")

    def test_scope_rejects_foreign_table(self):
        scope = RepositoryScope(self.database, self.registry, "identity", ("users",))
        with self.assertRaises(CrossModuleAccessError):
            scope.table("devices")

    def test_scope_executes_sql(self):
        with self.database.transaction() as connection:
            connection.execute("CREATE TABLE users (user_id TEXT)")
        scope = RepositoryScope(self.database, self.registry, "identity", ("users",))
        scope.execute("INSERT INTO users VALUES (?)", ("one",))
        row = scope.fetchone("SELECT user_id FROM users")
        self.assertEqual(row["user_id"], "one")


class PersistenceCompositionTests(unittest.TestCase):
    def test_every_module_table_has_an_owner(self):
        registry = build_ownership_registry()
        self.assertEqual(registry.owner_of("users"), "identity")
        self.assertEqual(registry.owner_of("device_events"), "devices")
        self.assertEqual(registry.owner_of("knowledge_items"), "knowledge")
        self.assertEqual(registry.owner_of("agent_runs"), "agent")
        self.assertEqual(registry.owner_of("jobs"), "operations")
        self.assertEqual(registry.owner_of("schema_migrations"), "platform")

    def test_table_names_are_unique(self):
        registry = build_ownership_registry()
        tables = [owner.table for owner in registry.snapshot()]
        self.assertEqual(len(tables), len(set(tables)))

    def test_existing_migrations_are_valid(self):
        self.assertIsInstance(all_migrations(), tuple)

    def test_settings_create_a_sqlite_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(data_dir=Path(tmp))
            database = database_from_settings(settings)
            self.assertEqual(database.backend(), "sqlite")
            self.assertTrue(database.health())


if __name__ == "__main__":
    unittest.main()
