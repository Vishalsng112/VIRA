"""Memory service: scoped storage, retrieval and deterministic summary."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from vira.auth import database
from vira.kernel.supervisor import ComponentSupervisor
from vira.memory.component import MemoryService


class MemoryServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db_path = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "memory.sqlite3"
        database.init_db()
        database.create_user("one", "hash", "recovery")
        database.create_user("two", "hash", "recovery")
        self.supervisor = ComponentSupervisor()
        self.memory = MemoryService()
        self.supervisor.register(self.memory)
        await self.supervisor.start_all()

    async def asyncTearDown(self):
        await self.supervisor.stop_all()
        database.DB_PATH = self.old_db_path
        self.tmp.cleanup()

    async def test_store_retrieve_and_scope(self):
        memory_id = await self.memory.store(
            "I prefer dark mode", user_id=1, memory_type="preference",
            importance=0.9)
        self.assertTrue(memory_id)
        items = await self.memory.retrieve(
            "dark mode", user_id=1, memory_type="preference")
        self.assertEqual([item.content for item in items],
                         ["I prefer dark mode"])
        self.assertEqual(await self.memory.retrieve("dark mode", user_id=2), [])

    async def test_summary_is_scoped_and_deterministic(self):
        await self.memory.store("first decision", user_id=1,
                                memory_type="fact", importance=0.2)
        await self.memory.store("important preference", user_id=1,
                                memory_type="preference", importance=0.9)
        summary = await self.memory.summarize(user_id=1, max_items=1)
        self.assertIn("important preference", summary)
        self.assertNotIn("first decision", summary)
        self.assertTrue(summary.startswith("- [preference"))
        self.assertEqual(await self.memory.summarize(user_id=2), "")

    async def test_summary_requires_user_scope(self):
        with self.assertRaises(ValueError):
            await self.memory.summarize()

    async def test_delete_and_compact(self):
        memory_id = await self.memory.store("temporary", user_id=1)
        self.assertTrue(await self.memory.delete(memory_id, user_id=1))
        self.assertFalse(await self.memory.delete(memory_id, user_id=1))

        expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        await self.memory.store("expired", user_id=1, expires_at=expired)
        self.assertEqual(await self.memory.compact(user_id=1), 1)


if __name__ == "__main__":
    unittest.main()
