"""Chunking, document versions, deduplication and ingestion safety tests."""

from __future__ import annotations

import base64
import tempfile
import unittest
from pathlib import Path

from vira_server.api.persistence import (
    apply_migrations,
    build_ownership_registry,
    database_from_settings,
)
from vira_server.knowledge.chunking import chunk_text
from vira_server.knowledge.contracts import DocumentCreateRequest, KnowledgeQuery
from vira_server.knowledge.embeddings import HashingEmbeddingProvider, VectorIndex
from vira_server.knowledge.ingest import IngestionError, extract_document
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.settings import KnowledgeSettings, ServerSettings


class ChunkingTests(unittest.TestCase):
    def test_chunks_respect_headings_pages_and_token_budget(self):
        text = (
            "# Refunds\n\n"
            + "Refunds are available within thirty days. " * 30
            + "\n# Shipping\n\n"
            + "Shipping takes five business days. " * 20
        )
        chunks = chunk_text(text, pages=[text], max_tokens=32, overlap_tokens=4)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(chunk.token_count <= 32 for chunk in chunks))
        self.assertIn("Refunds", {chunk.heading for chunk in chunks})
        self.assertTrue(all(chunk.page == 1 for chunk in chunks))


class IngestionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(
            data_dir=Path(self.tmp.name),
            knowledge=KnowledgeSettings(
                chunk_tokens=64,
                chunk_overlap_tokens=8,
                max_upload_bytes=4096,
            ),
        )
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.vectors = VectorIndex(
            self.database, self.registry, HashingEmbeddingProvider(16))
        self.store = KnowledgeStore(self.database, self.registry, self.vectors)
        self.documents = DocumentStore(
            self.database,
            self.registry,
            self.vectors,
            chunk_tokens=64,
            chunk_overlap_tokens=8,
        )
        self.service = KnowledgeService(
            self.store,
            MemoryStore(self.database, self.registry, self.vectors),
            self.documents,
            self.settings,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_duplicate_document_is_idempotent(self):
        request = DocumentCreateRequest(
            title="Policy",
            source="policy.md",
            content="Refunds are available within thirty days.",
        )
        first = self.service.ingest_document(request, user_id=1)
        second = self.service.ingest_document(request, user_id=1)
        self.assertEqual(first.document_id, second.document_id)
        self.assertEqual(first.version, 1)
        self.assertEqual(second.version, 1)
        with self.database.transaction() as connection:
            chunks = connection.execute(
                "SELECT COUNT(*) AS count FROM rag_chunks WHERE document_id = ?",
                (first.document_id,),
            ).fetchone()["count"]
        self.assertEqual(chunks, first.chunk_count)

    def test_document_content_change_creates_new_version(self):
        first = self.service.ingest_document(DocumentCreateRequest(
            title="Policy",
            source="policy.md",
            content="Refunds are available within thirty days.",
        ), user_id=1)
        second = self.service.ingest_document(DocumentCreateRequest(
            title="Policy",
            source="policy.md",
            content="Refunds are available within fourteen days.",
        ), user_id=1)
        self.assertEqual(first.document_id, second.document_id)
        self.assertEqual(second.version, 2)
        self.assertNotEqual(first.content_hash, second.content_hash)
        results = self.documents.search("fourteen", user_id=1)
        self.assertTrue(results)

    def test_chunk_metadata_reaches_search_results(self):
        self.service.ingest_document(DocumentCreateRequest(
            title="Policy",
            source="policy.md",
            content="# Refunds\n\nRefunds are available within thirty days.",
        ), user_id=1)
        results = self.service.documents.search("refunds", user_id=1)
        self.assertEqual(results[0].item.metadata["heading"], "Refunds")
        self.assertEqual(results[0].item.metadata["page"], 1)

    def test_binary_text_is_rejected(self):
        with self.assertRaises(IngestionError):
            extract_document("notes.txt", b"\x00\x01\x02\x03binary")

    def test_upload_size_limit_is_enforced(self):
        payload = base64.b64encode(b"x" * 5000).decode()
        request = type("Upload", (), {
            "filename": "large.txt",
            "content_base64": payload,
            "title": "",
            "source": "",
            "organization_id": None,
        })()
        with self.assertRaises(IngestionError):
            self.service.ingest_document_file(request, user_id=1)

    def test_ingest_enqueues_embedding_job_when_attached(self):
        class Jobs:
            def __init__(self):
                self.handlers = {}
                self.enqueued = []

            def register(self, name, handler):
                self.handlers[name] = handler

            def enqueue(self, name, payload):
                self.enqueued.append((name, payload))

        jobs = Jobs()
        self.service.attach_jobs(jobs)
        ref = self.service.ingest_document(DocumentCreateRequest(
            title="Policy",
            source="policy.md",
            content="Refunds are available within thirty days.",
        ), user_id=1)
        self.assertEqual(jobs.enqueued[0][0], "knowledge.embed_document")
        self.assertEqual(jobs.enqueued[0][1]["document_id"], ref.document_id)
        self.assertIn("knowledge.embed_document", jobs.handlers)
        self.assertEqual(self.vectors.count(), 0)

    def test_chunk_count_matches_stored_chunks(self):
        content = "Refund policy applies within thirty days. " * 100
        ref = self.service.ingest_document(DocumentCreateRequest(
            title="Long policy",
            source="long.md",
            content=content,
        ), user_id=1)
        with self.database.transaction() as connection:
            count = connection.execute(
                "SELECT COUNT(*) AS count FROM rag_chunks WHERE document_id = ?",
                (ref.document_id,),
            ).fetchone()["count"]
        self.assertEqual(count, ref.chunk_count)
        self.assertGreater(count, 1)


if __name__ == "__main__":
    unittest.main()
