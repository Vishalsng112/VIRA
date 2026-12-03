"""Durable cancellation is visible to workers that missed the HTTP request."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from vira.agent import subagents
from vira.agent.runtime import cancellation
from vira.identity.auth import database


class DurableCancellationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "cancel.sqlite3"
        database.init_db()
        database.create_user("root", "hash", "recovery", role="admin")
        self.conversation = database.create_conversation(1)
        self.run_id = database.create_run(
            self.conversation, 1, "", "chatbot", "corr-1")

    def tearDown(self):
        cancellation.clear(self.run_id)
        self.tmp.cleanup()

    def test_migration_adds_cancel_column(self):
        with database.get_connection() as conn:
            columns = {row["name"] for row in conn.execute(
                "PRAGMA table_info(agent_runs)")}
            migration = conn.execute(
                "SELECT name FROM schema_migrations WHERE version = 25"
            ).fetchone()
        self.assertIn("cancel_requested_at", columns)
        self.assertIsNotNone(migration)

    def test_request_survives_local_cache_clear(self):
        cancellation.request(self.run_id)
        self.assertTrue(cancellation.is_cancelled(self.run_id))

        # Simulate another worker without the in-process cache.
        cancellation.clear(self.run_id)
        self.assertTrue(cancellation.is_cancelled(self.run_id))
        run = database.get_run(self.run_id, 1)
        self.assertTrue(run["cancel_requested_at"])

    def test_terminal_run_is_not_cancelled(self):
        database.update_run(self.run_id, "succeeded")
        self.assertFalse(database.request_run_cancel(self.run_id))
        self.assertFalse(database.is_run_cancel_requested(self.run_id))

    def test_incognito_run_is_covered(self):
        conversation = database.create_conversation(1, incognito=True)
        run_id = database.create_run(conversation, 1, "", "chatbot", "corr-2")
        cancellation.request(run_id)
        cancellation.clear(run_id)
        self.assertTrue(cancellation.is_cancelled(run_id))
        self.assertTrue(database.get_run(run_id, 1)["cancel_requested_at"])

    def test_subagent_cancel_is_durable(self):
        child = database.create_subagent_run(
            self.run_id, self.conversation, 1, "researcher", "corr-3",
            "researcher", 1)
        self.assertTrue(subagents.manager.cancel(child, 1))
        cancellation.clear(child)
        self.assertTrue(cancellation.is_cancelled(child))

    def test_unknown_run_is_not_cancelled(self):
        self.assertFalse(database.request_run_cancel("missing-run"))
        self.assertFalse(cancellation.is_cancelled("missing-run"))


if __name__ == "__main__":
    unittest.main()
