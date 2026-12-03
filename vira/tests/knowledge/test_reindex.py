"""Embedding inventory and reindex tooling."""
import tempfile
import unittest
from pathlib import Path

from vira.identity.auth import auth, database
from vira.knowledge import service
from vira.knowledge.memory import reindex
from vira.knowledge.memory.manager import MemoryManager


class EmbeddingReindexTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "reindex.sqlite3"
        database.init_db()
        auth.create_admin("root", "rootpass1")
        self.user_id = database.get_user_by_username("root")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    async def test_inventory_detects_and_reindex_repairs_models(self):
        memory_id = await MemoryManager().store(
            "A durable memory", user_id=self.user_id, memory_type="fact")
        await service.write(
            "A durable knowledge item.", user_id=self.user_id,
            requested_by_user=True)
        with database.transaction() as conn:
            conn.execute(
                "UPDATE memory_embeddings SET model = 'old-model', dims = 3 "
                "WHERE memory_id = ?", (memory_id,))
            conn.execute(
                "UPDATE knowledge_chunks SET model = 'old-model', dims = 3")

        before = reindex.inventory()
        self.assertTrue(any(row["model"] == "old-model"
                            for row in before["memory_embeddings"]))
        report = await reindex.reindex_all(scope="all", batch_size=10)
        self.assertGreaterEqual(report["memory"]["processed"], 1)
        self.assertGreaterEqual(report["knowledge"]["processed"], 1)
        after = reindex.inventory()
        self.assertFalse(any(row["model"] == "old-model"
                             for row in after["memory_embeddings"]))
        self.assertFalse(any(row["model"] == "old-model"
                             for row in after["knowledge_chunks"]))


if __name__ == "__main__":
    unittest.main()
