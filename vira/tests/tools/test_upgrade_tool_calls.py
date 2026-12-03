"""Upgrade an existing pre-0.7.3 database in place."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from vira.identity.auth import database


class ToolCallUpgradeTests(unittest.TestCase):
    def test_existing_tool_calls_table_gets_attribution_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.sqlite3"
            conn = sqlite3.connect(path)
            conn.executescript(
                """
                CREATE TABLE tool_calls (
                    id TEXT PRIMARY KEY,
                    tool_name TEXT NOT NULL,
                    request TEXT NOT NULL,
                    result TEXT,
                    status TEXT NOT NULL,
                    permission_allowed INTEGER NOT NULL,
                    permission_action TEXT NOT NULL,
                    error TEXT,
                    duration_seconds REAL NOT NULL,
                    correlation_id TEXT,
                    agent_id TEXT,
                    created_at TIMESTAMP NOT NULL
                );
                """
            )
            conn.close()

            old_path = database.DB_PATH
            old_url = database.DATABASE_URL
            database.DB_PATH = path
            database.DATABASE_URL = ""
            self.addCleanup(setattr, database, "DB_PATH", old_path)
            self.addCleanup(setattr, database, "DATABASE_URL", old_url)
            database.init_db()

            with database.get_connection() as upgraded:
                columns = {
                    row["name"] for row in upgraded.execute("PRAGMA table_info(tool_calls)")
                }
                indexes = {
                    row["name"] for row in upgraded.execute("PRAGMA index_list(tool_calls)")
                }
            self.assertIn("user_id", columns)
            self.assertIn("run_id", columns)
            self.assertIn("idx_tool_calls_user_created", indexes)


if __name__ == "__main__":
    unittest.main()
