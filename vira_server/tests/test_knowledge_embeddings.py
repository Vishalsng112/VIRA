"""Embedding provider, metadata and reindex tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vira_server.api.persistence import (
    apply_migrations,
    build_ownership_registry,
    database_from_settings,
)
from vira_server.knowledge.contracts import (
    DocumentCreateRequest,
    KnowledgeCreateRequest,
    MemoryCreateRequest,
)
from vira_server.knowledge.embeddings import (
    HashingEmbeddingProvider,
    OllamaEmbeddingProvider,
    VectorIndex,
    build_embedding_provider,
    cosine,
)
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.settings import KnowledgeSettings, ServerSettings


class EmbeddingProviderTests(unittest.TestCase):
    def test_ollama_embedding_batch_and_dimensions(self):
        calls = []

        class Response:
            def __init__(self, count):
                self.count = count

            def raise_for_status(self):
                return None

            def json(self):
                return {"embeddings": [[0.1, 0.2, 0.3, 0.4] for _ in range(self.count)]}

        def fake_post(url, json, timeout):
            calls.append((url, json, timeout))
            return Response(len(json["input"]))

        provider = OllamaEmbeddingProvider(
            "http://ollama.test",
            model="qwen3-embedding:0.6b",
            batch_size=2,
        )
        with mock.patch(
            "vira_server.knowledge.embeddings.httpx.post",
            side_effect=fake_post,
        ):
            vectors = provider.embed_batch(["one", "two", "three"])
        self.assertEqual(len(vectors), 3)
        self.assertEqual(provider.dimension, 4)
        self.assertEqual(provider.model, "qwen3-embedding:0.6b")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1]["input"], ["one", "two"])
        self.assertEqual(calls[1][1]["input"], ["three"])

    def test_build_ollama_provider_from_settings(self):
        settings = ServerSettings(
            knowledge=KnowledgeSettings(
                embedding_provider="ollama",
                embedding_model="embed-test:latest",
                embedding_base_url="http://embed.test",
                embedding_batch_size=8,
            )
        )
        provider = build_embedding_provider(settings)
        self.assertIsInstance(provider, OllamaEmbeddingProvider)
        self.assertEqual(provider.base_url, "http://embed.test")
        self.assertEqual(provider.model, "embed-test:latest")
        self.assertEqual(provider.batch_size, 8)

    def test_build_ollama_provider_inherits_local_base_url(self):
        settings = ServerSettings(
            default_llm_provider="local",
            llm_providers={
                "local": {
                    "type": "ollama",
                    "base_url": "http://host-ollama:11434",
                },
            },
            knowledge=KnowledgeSettings(
                embedding_provider="ollama",
                embedding_model="embed-test",
            ),
        )
        provider = build_embedding_provider(settings)
        self.assertIsInstance(provider, OllamaEmbeddingProvider)
        self.assertEqual(provider.base_url, "http://host-ollama:11434")


class VectorIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.vectors = VectorIndex(
            self.database,
            self.registry,
            HashingEmbeddingProvider(8),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_vectors_store_provider_model_and_dimensions(self):
        self.vectors.upsert("item-1", "knowledge", "semantic embedding")
        exported = self.vectors.export()
        self.assertEqual(exported[0]["provider"], "hash")
        self.assertEqual(exported[0]["model"], "hash-8")
        self.assertEqual(exported[0]["dimensions"], 8)
        self.assertIsNotNone(self.vectors.vector("item-1"))

    def test_vectors_are_stored_as_float32_blobs(self):
        self.vectors.upsert("item-1", "knowledge", "blob storage")
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT vector, vector_blob, norm, dimensions "
                "FROM embedding_index WHERE item_id = ?",
                ("item-1",),
            ).fetchone()
        self.assertEqual(row["vector"], "")
        self.assertIsNotNone(row["vector_blob"])
        self.assertGreater(row["norm"], 0)
        self.assertEqual(row["dimensions"], 8)
        self.assertAlmostEqual(len(self.vectors.vector("item-1")), 8)

    def test_vectors_for_batches_large_candidate_sets(self):
        entries = [
            (f"item-{index}", "knowledge", f"document {index}")
            for index in range(1200)
        ]
        self.assertEqual(self.vectors.upsert_many(entries), 1200)
        found = self.vectors.vectors_for(item[0] for item in entries)
        self.assertEqual(len(found), 1200)

    def test_prune_and_delete_many_remove_orphans(self):
        for index in range(3):
            self.vectors.upsert(f"item-{index}", "chunk", f"chunk {index}")
        self.assertEqual(self.vectors.prune("chunk", ["item-0"]), 2)
        self.assertEqual(self.vectors.count(), 1)
        self.assertEqual(self.vectors.delete_many(["item-0"]), 1)
        self.assertEqual(self.vectors.count(), 0)

    def test_memory_compaction_removes_vectors(self):
        knowledge = KnowledgeStore(self.database, self.registry, self.vectors)
        memory = MemoryStore(self.database, self.registry, self.vectors)
        service = KnowledgeService(
            knowledge, memory,
            DocumentStore(self.database, self.registry, self.vectors),
        )
        for index in range(4):
            service.store_memory(
                MemoryCreateRequest(content=f"memory {index}"),
                user_id=1,
            )
        self.assertEqual(self.vectors.count(), 4)
        service.consolidate_memory(1, keep=1)
        self.assertEqual(self.vectors.count(), 1)

    def test_document_reindex_prunes_orphan_chunks(self):
        documents = DocumentStore(self.database, self.registry, self.vectors)
        documents.ingest(
            type("Document", (), {
                "document_id": "",
                "title": "Policy",
                "source": "test",
                "user_id": 1,
                "organization_id": None,
            })(),
            "Refund policy. " * 200,
        )
        with self.database.transaction() as connection:
            rows = connection.execute(
                "SELECT chunk_id FROM rag_chunks ORDER BY chunk_index"
            ).fetchall()
        self.assertGreater(len(rows), 1)
        with self.database.transaction() as connection:
            connection.execute("DELETE FROM rag_chunks WHERE chunk_id = ?", (rows[0]["chunk_id"],))
        documents.reindex()
        with self.database.transaction() as connection:
            count = connection.execute(
                "SELECT COUNT(*) AS count FROM embedding_index WHERE object_type = 'chunk'"
            ).fetchone()["count"]
        self.assertEqual(count, len(rows) - 1)

    def test_cosine_is_normalized(self):
        self.assertAlmostEqual(cosine([1.0, 0.0], [1.0, 1.0]), 0.70710678, places=6)

    def test_secondary_indexes_exist(self):
        with self.database.transaction() as connection:
            names = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                ).fetchall()
            }
        for name in (
            "knowledge_items_owner",
            "knowledge_items_org",
            "knowledge_items_kind",
            "memories_user_created",
            "rag_documents_user_created",
            "rag_chunks_document",
            "embedding_index_object",
        ):
            self.assertIn(name, names)

    def test_ann_index_tracks_upserts_and_deletes(self):
        if not self.vectors.ann.enabled:
            self.skipTest("sqlite-vec is not installed")
        self.vectors.upsert("item-1", "knowledge", "first vector")
        self.vectors.upsert("item-2", "knowledge", "second vector")
        self.assertEqual(self.vectors.ann.count(), 2)
        query = self.vectors.provider.embed_batch(["first vector"])[0]
        found = self.vectors.ann.search(query, k=10)
        self.assertIn("item-1", [item_id for item_id, _ in found])
        self.vectors.delete_many(["item-1"])
        self.assertEqual(self.vectors.ann.count(), 1)

    def test_reindex_all_rebuilds_knowledge_memory_and_chunks(self):
        knowledge = KnowledgeStore(self.database, self.registry, self.vectors)
        memory = MemoryStore(self.database, self.registry, self.vectors)
        documents = DocumentStore(self.database, self.registry, self.vectors)
        service = KnowledgeService(knowledge, memory, documents)
        item = service.write(
            KnowledgeCreateRequest(content="Refunds are available for thirty days"),
            user_id=1,
        )
        memory_id = service.store_memory(
            MemoryCreateRequest(content="The user prefers refunds by card"),
            user_id=1,
        )
        document = service.ingest_document(
            DocumentCreateRequest(
                title="Policy",
                content="Refund policy applies within thirty days. " * 20,
            ),
            user_id=1,
        )
        with self.database.transaction() as connection:
            connection.execute("DELETE FROM embedding_index")
        self.assertEqual(self.vectors.count(), 0)
        result = service.reindex_all(is_admin=True)
        self.assertGreaterEqual(result["knowledge"], 1)
        self.assertGreaterEqual(result["memories"], 1)
        self.assertGreaterEqual(result["chunks"], 1)
        self.assertIsNotNone(self.vectors.vector(item.item_id))
        self.assertIsNotNone(self.vectors.vector(memory_id))
        self.assertTrue(documents.search("refund", user_id=1))
        self.assertEqual(document.user_id, 1)

    def test_retrieval_health_reports_active_provider(self):
        knowledge = KnowledgeStore(self.database, self.registry, self.vectors)
        service = KnowledgeService(
            knowledge,
            MemoryStore(self.database, self.registry, self.vectors),
            DocumentStore(self.database, self.registry, self.vectors),
        )
        health = service.retrieval_health(is_admin=True)
        self.assertTrue(health["healthy"])
        self.assertEqual(health["provider"], "hash")
        self.assertEqual(health["model"], "hash-8")
        self.assertEqual(health["dimensions"], 8)
        self.assertIn("latency_ms", health)


if __name__ == "__main__":
    unittest.main()
