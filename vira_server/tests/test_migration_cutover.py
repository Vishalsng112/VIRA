"""Legacy import, dry-run, rollback and cutover documentation tests."""

from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from vira_server.__main__ import main as cli_main
from vira_server.api.app import create_app
from vira_server.api.kernel_host import KernelHost
from vira_server.cli.migration import LegacyImporter
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.operations.service import BackupService
from vira_server.operations.store import BackupStore
from vira_server.platform.settings import ServerSettings

LEGACY_SCHEMA = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY, username TEXT, password_hash TEXT,
    recovery_code_hash TEXT, role TEXT, created_at TEXT
);
CREATE TABLE organizations (
    id TEXT PRIMARY KEY, name TEXT, slug TEXT, owner_user_id INTEGER, created_at TEXT
);
CREATE TABLE organization_members (
    organization_id TEXT, user_id INTEGER, role TEXT, created_at TEXT
);
CREATE TABLE households (id TEXT PRIMARY KEY, name TEXT, created_at TEXT);
CREATE TABLE household_members (
    household_id TEXT, user_id INTEGER, role TEXT, created_at TEXT
);
CREATE TABLE notebooks (
    id TEXT PRIMARY KEY, household_id TEXT, owner_user_id INTEGER,
    title TEXT, visibility TEXT, version INTEGER, created_at TEXT, updated_at TEXT
);
CREATE TABLE devices (
    id TEXT PRIMARY KEY, display_name TEXT, platform TEXT, client_version TEXT,
    capabilities TEXT, status TEXT, created_by_user_id INTEGER, created_at TEXT,
    last_seen_at TEXT
);
CREATE TABLE device_events (
    event_id TEXT PRIMARY KEY, device_id TEXT, event_type TEXT,
    schema_version INTEGER, occurred_at TEXT, payload TEXT
);
CREATE TABLE device_consents (
    device_id TEXT, collector TEXT, enabled INTEGER, updated_at TEXT
);
CREATE TABLE knowledge_items (
    id TEXT PRIMARY KEY, user_id INTEGER, organization_id TEXT, scope TEXT,
    kind TEXT, content TEXT, summary TEXT, metadata TEXT, source TEXT,
    confidence REAL, importance REAL, status TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE rag_documents (
    id TEXT PRIMARY KEY, user_id INTEGER, title TEXT, source TEXT, created_at TEXT
);
CREATE TABLE rag_chunks (
    id TEXT PRIMARY KEY, document_id TEXT, chunk_index INTEGER, content TEXT
);
CREATE TABLE conversations (
    id TEXT PRIMARY KEY, user_id INTEGER, title TEXT, archived INTEGER,
    created_at TEXT, updated_at TEXT
);
CREATE TABLE messages (
    id TEXT PRIMARY KEY, conversation_id TEXT, user_id INTEGER, role TEXT,
    content TEXT, created_at TEXT
);
CREATE TABLE agent_runs (
    id TEXT PRIMARY KEY, conversation_id TEXT, user_id INTEGER, agent_id TEXT,
    status TEXT, error TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE agent_run_events (
    id TEXT PRIMARY KEY, run_id TEXT, seq INTEGER, event_type TEXT,
    data TEXT, created_at TEXT
);
CREATE TABLE workspaces (
    id TEXT PRIMARY KEY, name TEXT, path TEXT, owner_user_id INTEGER,
    organization_id TEXT, created_at TEXT
);
CREATE TABLE objects (
    id TEXT PRIMARY KEY, user_id INTEGER, object_key TEXT, content_type TEXT,
    size_bytes INTEGER, storage_key TEXT, created_at TEXT
);
CREATE TABLE llm_usage (
    id TEXT PRIMARY KEY, provider TEXT, model TEXT, prompt_tokens INTEGER,
    completion_tokens INTEGER, created_at TEXT
);
CREATE TABLE user_notifications (
    id TEXT PRIMARY KEY, user_id INTEGER, kind TEXT, title TEXT, body TEXT,
    status TEXT, read_at TEXT, created_at TEXT
);
"""

LEGACY_ROWS = (
    "INSERT INTO users VALUES (1, 'admin', 'hash', 'recovery', 'admin', '2026-01-01')",
    "INSERT INTO organizations VALUES ('org-1', 'Team', 'team', 1, '2026-01-01')",
    "INSERT INTO organization_members VALUES ('org-1', 1, 'owner', '2026-01-01')",
    "INSERT INTO households VALUES ('house-1', 'Family', '2026-01-01')",
    "INSERT INTO household_members VALUES ('house-1', 1, 'admin', '2026-01-01')",
    "INSERT INTO notebooks VALUES ('book-1', 'house-1', 1, 'Notes', 'household', 1, '2026-01-01', '2026-01-01')",
    "INSERT INTO devices VALUES ('device-1', 'Phone', 'android', '1.0', '[\"screen_time\"]', 'active', 1, '2026-01-01', '2026-01-02')",
    "INSERT INTO device_events VALUES ('event-1', 'device-1', 'screen_time', 1, '2026-01-02T10:00:00+00:00', '{\"focus_minutes\": 5}')",
    "INSERT INTO device_consents VALUES ('device-1', 'screen_time', 1, '2026-01-01')",
    "INSERT INTO knowledge_items VALUES ('item-1', 1, NULL, 'personal', 'fact', 'Legacy fact', 'Legacy fact', '{}', '{}', 0.8, 0.5, 'verified', '2026-01-01', '2026-01-01')",
    "INSERT INTO rag_documents VALUES ('doc-1', 1, 'Policy', 'manual', '2026-01-01')",
    "INSERT INTO rag_chunks VALUES ('chunk-1', 'doc-1', 0, 'Refunds within thirty days')",
    "INSERT INTO conversations VALUES ('conv-1', 1, 'Old chat', 0, '2026-01-01', '2026-01-01')",
    "INSERT INTO messages VALUES ('msg-1', 'conv-1', 1, 'user', 'hello', '2026-01-01')",
    "INSERT INTO agent_runs VALUES ('run-1', 'conv-1', 1, 'assistant', 'succeeded', '', '2026-01-01', '2026-01-01')",
    "INSERT INTO agent_run_events VALUES ('evt-1', 'run-1', 1, 'run.started', '{}', '2026-01-01')",
    "INSERT INTO workspaces VALUES ('ws-1', 'Old Workspace', '/tmp/old', 1, NULL, '2026-01-01')",
    "INSERT INTO objects VALUES ('obj-1', 1, 'note.txt', 'text/plain', 4, '/tmp/object', '2026-01-01')",
    "INSERT INTO llm_usage VALUES ('usage-1', 'echo', 'echo', 3, 4, '2026-01-01')",
    "INSERT INTO user_notifications VALUES ('notif-1', 1, 'info', 'Hello', 'Body', 'delivered', NULL, '2026-01-01')",
)


def _legacy_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.executescript(LEGACY_SCHEMA)
        for statement in LEGACY_ROWS:
            connection.execute(statement)
        connection.commit()
    finally:
        connection.close()


class MigrationCutoverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "legacy.sqlite3"
        _legacy_database(self.source)
        self.settings = ServerSettings(data_dir=self.root / "new")
        apply_migrations(self.settings)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dry_run_does_not_write(self):
        report = LegacyImporter(str(self.source), self.settings).dry_run()
        self.assertTrue(report.dry_run)
        self.assertGreater(report.total_rows, 0)
        self.assertEqual(report.imported_rows, 0)
        database = database_from_settings(self.settings)
        with database.transaction() as connection:
            count = connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()
        self.assertEqual(int(count["count"]), 0)

    def test_import_and_idempotent_rerun(self):
        importer = LegacyImporter(str(self.source), self.settings)
        report = importer.run()
        self.assertFalse(report.dry_run)
        self.assertEqual(report.imported_rows, report.total_rows)
        statuses = {item.status for item in report.tables}
        self.assertNotIn("failed", statuses)
        second = importer.run()
        self.assertEqual(second.imported_rows, second.total_rows)
        database = database_from_settings(self.settings)
        with database.transaction() as connection:
            users = connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()
            devices = connection.execute("SELECT COUNT(*) AS count FROM devices").fetchone()
            knowledge = connection.execute(
                "SELECT COUNT(*) AS count FROM knowledge_items"
            ).fetchone()
            conversations = connection.execute(
                "SELECT COUNT(*) AS count FROM conversations"
            ).fetchone()
        self.assertEqual(int(users["count"]), 1)
        self.assertEqual(int(devices["count"]), 1)
        self.assertEqual(int(knowledge["count"]), 1)
        self.assertEqual(int(conversations["count"]), 1)
        self.assertTrue(any("re-pair" in warning for warning in report.warnings))

    def test_backup_rollback_restores_pre_import_state(self):
        database = database_from_settings(self.settings)
        backups = BackupService(
            BackupStore(database, build_ownership_registry()),
            self.settings,
        )
        snapshot = backups.create()
        LegacyImporter(str(self.source), self.settings).run()
        with database.transaction() as connection:
            self.assertEqual(
                int(connection.execute(
                    "SELECT COUNT(*) AS count FROM users"
                ).fetchone()["count"]),
                1,
            )
        self.assertTrue(backups.restore(snapshot.backup_id))
        with database.transaction() as connection:
            self.assertEqual(
                int(connection.execute(
                    "SELECT COUNT(*) AS count FROM users"
                ).fetchone()["count"]),
                0,
            )

    def test_imported_database_boots_new_server(self):
        LegacyImporter(str(self.source), self.settings).run()
        host = KernelHost(self.settings)
        __import__("asyncio").run(host.boot())
        try:
            self.assertTrue(host.is_started())
        finally:
            __import__("asyncio").run(host.shutdown())
        from fastapi.testclient import TestClient

        with TestClient(create_app(self.settings)) as client:
            self.assertEqual(client.get("/livez").status_code, 200)
            self.assertEqual(client.get("/api/v1/auth/me").status_code, 401)

    def test_cli_migrate_dry_run_writes_report(self):
        config = {
            "server": {
                "data_dir": str(self.settings.data_dir),
                "workspace_root": str(self.root / "workspaces"),
                "storage_root": str(self.root / "storage"),
            }
        }
        config_path = self.root / "config.yaml"
        config_path.write_text(
            "server:\n"
            f"  data_dir: {self.settings.data_dir}\n"
            f"  workspace_root: {self.root / 'workspaces'}\n"
            f"  storage_root: {self.root / 'storage'}\n"
        )
        report_path = self.root / "report.json"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cli_main([
                "migrate",
                "--source", str(self.source),
                "--config", str(config_path),
                "--dry-run",
                "--report", str(report_path),
            ])
        self.assertEqual(code, 0)
        payload = json.loads(report_path.read_text())
        self.assertTrue(payload["dry_run"])
        self.assertGreater(payload["total_rows"], 0)


if __name__ == "__main__":
    unittest.main()
