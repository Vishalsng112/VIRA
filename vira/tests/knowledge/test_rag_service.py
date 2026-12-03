"""RAG ingestion atomicity, lifecycle and vector scoring."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vira.identity.auth import database
from vira.knowledge.memory.embeddings import cosine_any
from vira.knowledge.rag import service as rag


class _FailingEmbedding:
    model = "failing"

    async def embed(self, text: str):
        raise RuntimeError("embedding backend unavailable")


class CosineTests(unittest.TestCase):
    def test_true_cosine_and_dimension_guard(self):
        self.assertAlmostEqual(cosine_any([1.0, 0.0], [1.0, 0.0]), 1.0)
        self.assertAlmostEqual(cosine_any([1.0, 0.0], [0.0, 1.0]), 0.0)
        self.assertAlmostEqual(cosine_any([2.0, 0.0], [3.0, 0.0]), 1.0)
        self.assertEqual(cosine_any([1.0, 0.0], [1.0, 0.0, 0.0]), 0.0)
        self.assertEqual(cosine_any([0.0, 0.0], [0.0, 0.0]), 0.0)


class RagServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db_path = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "rag.sqlite3"
        database.init_db()
        database.create_user("one", "hash", "recovery")

    async def asyncTearDown(self):
        database.DB_PATH = self.old_db_path
        self.tmp.cleanup()

    async def test_ingest_is_atomic_when_embedding_fails(self):
        with mock.patch("vira.knowledge.rag.service.get_embedding_provider",
                        return_value=_FailingEmbedding()):
            with self.assertRaises(RuntimeError):
                await rag.ingest(1, "Broken", "This must not be stored.")
        self.assertEqual(rag.list_documents(1), [])
        with database.get_connection() as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM rag_documents").fetchone()[0], 0)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM rag_chunks").fetchone()[0], 0)

    async def test_ingest_search_and_cascade_delete(self):
        document = await rag.ingest(
            1, "Photoshop", "Layers and masks are used for image editing.",
            source="notes")
        self.assertEqual(document["chunks"], 1)
        results = await rag.search(1, "layers masks image editing", limit=1)
        self.assertEqual(results[0]["document_id"], document["id"])
        with database.get_connection() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM rag_chunks WHERE document_id = ?",
                (document["id"],)).fetchone()[0]
        self.assertGreater(count, 0)
        self.assertTrue(rag.delete_document(1, document["id"]))
        with database.get_connection() as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM rag_chunks WHERE document_id = ?",
                             (document["id"],)).fetchone()[0], 0)

    async def test_organization_scope(self):
        await rag.ingest(1, "Runbook", "Rotate keys quarterly.",
                         organization_id="org-1")
        self.assertEqual(rag.list_documents(1), [])
        self.assertEqual(len(rag.list_documents(1, organization_id="org-1")), 1)
        self.assertFalse(rag.delete_document(1, "missing", organization_id="org-1"))


if __name__ == "__main__":
    unittest.main()
