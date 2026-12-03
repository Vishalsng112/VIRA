"""State and storage maturity: one schema path and SQLite/PostgreSQL parity."""
from __future__ import annotations

import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from vira.identity.auth import database, migrations
from vira.identity.auth.schema import BASELINE_SCHEMA

ROOT = Path(__file__).resolve().parents[3]
POSTGRES_SCHEMA = ROOT / "vira" / "identity" / "auth" / "postgres_schema.sql"
CONSTRAINT = re.compile(
    r"^(PRIMARY|UNIQUE|FOREIGN|CHECK|CONSTRAINT)\b", re.IGNORECASE)


def schema_signature(conn: sqlite3.Connection):
    tables = [
        row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%'")
    ]
    result = {}
    for table in tables:
        columns = {
            row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')
        }
        indexes = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' "
                "AND tbl_name = ? AND name NOT LIKE 'sqlite_%'", (table,))
        }
        result[table] = {"columns": columns, "indexes": indexes}
    return result


def _split_columns(body: str):
    parts, depth, current, quote = [], 0, [], None
    for char in body:
        if quote:
            current.append(char)
            if char == quote:
                quote = None
            continue
        if char in {"'", '"'}:
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    if current:
        parts.append("".join(current))
    for part in parts:
        line = part.strip()
        if line and not CONSTRAINT.match(line):
            yield line.split()[0].strip('"')


def postgres_schema():
    sql = POSTGRES_SCHEMA.read_text(encoding="utf-8")
    tables = {}
    for match in re.finditer(
            r"CREATE TABLE IF NOT EXISTS\s+([A-Za-z0-9_]+)\s*\((.*?)\n\);",
            sql, re.DOTALL):
        tables[match.group(1)] = set(_split_columns(match.group(2)))
    for match in re.finditer(
            r"ALTER TABLE\s+([A-Za-z0-9_]+)\s+ADD COLUMN IF NOT EXISTS\s+"
            r"([A-Za-z0-9_]+)", sql, re.IGNORECASE):
        tables.setdefault(match.group(1), set()).add(match.group(2))
    # PostgreSQL uses an explicit rowid sequence where SQLite has an implicit one.
    for columns in tables.values():
        columns.discard("rowid")
    return tables


class StorageMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_db_path = database.DB_PATH
        database.DB_PATH = self.root / "fresh.sqlite3"
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self.old_db_path
        self.tmp.cleanup()

    def test_migrations_record_every_version(self):
        with database.get_connection() as conn:
            applied = {
                row["version"] for row in conn.execute(
                    "SELECT version FROM schema_migrations")
            }
        self.assertEqual(applied, {version for version, _, _ in migrations.MIGRATIONS})
        self.assertEqual(database.schema_version(),
                         migrations.MIGRATIONS[-1][0])

    def test_migrations_are_idempotent(self):
        with database.get_connection() as conn:
            self.assertEqual(migrations.apply_migrations(conn), [])

    def test_baseline_has_no_versioned_tables(self):
        for table in ("prompt_versions", "agent_schedules", "knowledge_items",
                      "agent_run_todos", "agent_questions"):
            self.assertNotIn(f"TABLE IF NOT EXISTS {table}", BASELINE_SCHEMA)

    def test_upgraded_schema_matches_fresh_install(self):
        upgraded_path = self.root / "upgraded.sqlite3"
        conn = sqlite3.connect(str(upgraded_path))
        try:
            migrations.apply_migrations(conn, through=23)
            migrations.apply_migrations(conn)
            upgraded = schema_signature(conn)
        finally:
            conn.close()

        with database.get_connection() as fresh_conn:
            fresh = schema_signature(fresh_conn)
        # Family/notebook tables are created by their domain store on first use.
        for table in set(upgraded) - set(fresh):
            self.fail(f"upgrade created unexpected table {table}")
        for table, expected in upgraded.items():
            self.assertIn(table, fresh)
            self.assertEqual(expected["columns"], fresh[table]["columns"], table)
            self.assertEqual(expected["indexes"], fresh[table]["indexes"], table)

    def test_postgres_schema_matches_sqlite_columns(self):
        with database.get_connection() as conn:
            sqlite_schema = schema_signature(conn)
        postgres = postgres_schema()
        self.assertEqual(set(sqlite_schema), set(postgres))
        for table, expected in sqlite_schema.items():
            self.assertEqual(expected["columns"], postgres[table], table)

    def test_agent_modules_are_rewritten_by_migration(self):
        conn = sqlite3.connect(":memory:")
        try:
            migrations.apply_migrations(conn, through=35)
            conn.execute(
                "INSERT INTO agent_definitions "
                "(agent_id, name, version, module, class_name, capabilities, "
                "subscribed_events, config, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("chatbot", "Chatbot", "1.0.0",
                 "vira.agent.Agents.chat_agent", "ChatAgent",
                 "[]", "[]", "{}", 1, "2026-12-04", "2026-12-04"),
            )
            conn.commit()
            migrations.apply_migrations(conn)
            module = conn.execute(
                "SELECT module FROM agent_definitions WHERE agent_id = 'chatbot'"
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(module, "vira.agent.builtin.chat_agent")


if __name__ == "__main__":
    unittest.main()
