"""Durable embedding queue tests for service writes."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from vira_server.api.persistence import (
    apply_migrations,
    build_ownership_registry,
    database_from_settings,
)
from vira_server.knowledge.contracts import KnowledgeCreateRequest, MemoryCreateRequest
from vira_server.knowledge.embeddings import EmbeddingError, VectorIndex
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.settings import ServerSettings


class FailingProvider:
    provider = "failing"
    model = "failing-4"
    dimension = 4

    def embed_batch(self, texts):
        raise EmbeddingError("embedding endpoint unavailable")


class Jobs:
    def __init__(self):
        self.handlers = {}
        self.enqueued = []

    def register(self, name, handler):
        self.handlers[name] = handler

    def enqueue(self, name, payload):
        self.enqueued.append((name, payload))


class DurableEmbeddingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.vectors = VectorIndex(
            self.database, self.registry, FailingProvider())
        self.store = KnowledgeStore(self.database, self.registry, self.vectors)
        self.memory = MemoryStore(self.database, self.registry, self.vectors)
        self.service = KnowledgeService(
            self.store,
            self.memory,
            DocumentStore(self.database, self.registry, self.vectors),
            self.settings,
        )
        self.jobs = Jobs()
        self.service.attach_jobs(self.jobs)

    def tearDown(self):
        self.tmp.cleanup()

    def test_knowledge_write_queues_retry_on_embedding_failure(self):
        item = self.service.write(
            KnowledgeCreateRequest(content="durable knowledge"),
            user_id=1,
        )
        self.assertTrue(item.item_id)
        self.assertEqual(self.jobs.enqueued[0][0], "knowledge.embed_object")
        self.assertEqual(self.jobs.enqueued[0][1]["object_type"], "knowledge")
        self.assertIn("knowledge.embed_object", self.jobs.handlers)

    def test_memory_write_queues_retry_on_embedding_failure(self):
        memory_id = self.service.store_memory(
            MemoryCreateRequest(content="durable memory"),
            user_id=1,
        )
        self.assertTrue(memory_id)
        self.assertEqual(self.jobs.enqueued[0][0], "knowledge.embed_object")
        self.assertEqual(self.jobs.enqueued[0][1]["object_type"], "memory")


if __name__ == "__main__":
    unittest.main()
