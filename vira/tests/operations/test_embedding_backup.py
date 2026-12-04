"""Embedding index export/import and integrity audit."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vira.identity.auth import auth, database
from vira.knowledge import service
from vira.knowledge.memory.manager import MemoryManager
from vira.operations.maintenance import embedding_backup
from vira.security import secrets as vira_secrets


class EmbeddingBackupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "embedding-backup.sqlite3"
        database.init_db()
        auth.create_admin("root", "rootpass1")
        self.user_id = database.get_user_by_username("root")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    async def seed(self):
        await MemoryManager().store(
            "A memory with a vector", user_id=self.user_id,
            memory_type="fact")
        await service.write(
            "A knowledge item with chunks.", user_id=self.user_id,
            requested_by_user=True)

    async def test_audit_detects_bad_vectors_and_export_import_roundtrip(self):
        await self.seed()
        audit = embedding_backup.audit_live()
        self.assertTrue(audit["ok"], audit)
        self.assertGreaterEqual(audit["memory_vectors"], 1)
        self.assertGreaterEqual(audit["knowledge_chunks"], 1)

        exported = embedding_backup.export_index(
            str(Path(self.tmp.name) / "index.json"), encrypt=False)
        self.assertGreaterEqual(exported["memory"], 1)
        self.assertGreaterEqual(exported["knowledge"], 1)

        with database.transaction() as conn:
            conn.execute("DELETE FROM memory_embeddings")
            conn.execute("DELETE FROM knowledge_chunks")
        missing = embedding_backup.audit_live()
        self.assertGreaterEqual(missing["memory_missing_vectors"], 1)

        imported = embedding_backup.import_index(
            str(Path(self.tmp.name) / "index.json"), replace=True)
        self.assertGreaterEqual(imported["memory"], 1)
        restored = embedding_backup.audit_live()
        self.assertTrue(restored["ok"], restored)

        with database.transaction() as conn:
            conn.execute("UPDATE memory_embeddings SET dims = 3")
        broken = embedding_backup.audit_live()
        self.assertFalse(broken["ok"])
        self.assertGreaterEqual(broken["memory_bad_vectors"], 1)

    async def test_encrypted_export_import_roundtrip(self):
        await self.seed()
        with mock.patch.dict(os.environ, {"VIRA_MASTER_KEY": "test-master-key"}):
            vira_secrets._box = None
            try:
                path = Path(self.tmp.name) / "index.enc"
                exported = embedding_backup.export_index(str(path))
                self.assertTrue(exported["encrypted"])
                self.assertTrue(path.read_text(encoding="utf-8").startswith("enc:v1:"))
                with database.transaction() as conn:
                    conn.execute("DELETE FROM memory_embeddings")
                embedding_backup.import_index(str(path), replace=True)
                self.assertTrue(embedding_backup.audit_live()["ok"])
            finally:
                vira_secrets._box = None


if __name__ == "__main__":
    unittest.main()
