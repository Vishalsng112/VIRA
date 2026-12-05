"""Durable embedding queue tests for service writes."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from httpx import Response

from vira_server.api.app import create_app
from vira_server.api.persistence import (
    apply_migrations,
    build_ownership_registry,
    database_from_settings,
)
from vira_server.core.contracts import ViraError
from vira_server.knowledge.contracts import KnowledgeCreateRequest, MemoryCreateRequest
from vira_server.knowledge.embeddings import EmbeddingError, VectorIndex
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.settings import KnowledgeSettings, ServerSettings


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

    def test_embedding_error_is_typed_unavailable(self):
        error: EmbeddingError = EmbeddingError("embedding endpoint unavailable")
        self.assertIsInstance(error, ViraError)
        self.assertEqual(error.code, "knowledge.embedding_unavailable")
        self.assertEqual(error.status, 503)
        self.assertTrue(error.retryable)

    def test_embedding_failure_returns_typed_http_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            with TestClient(create_app(ServerSettings(data_dir=data))) as client:
                client.post("/api/v1/auth/setup", json={
                    "username": "admin", "password": "password123",
                })
                client.post("/api/v1/auth/login", json={
                    "username": "admin", "password": "password123",
                })
                memory: Response = client.post("/api/v1/memories", json={
                    "content": "embedding memory marker",
                })
                self.assertEqual(memory.status_code, 200)
            failing = ServerSettings(
                data_dir=data,
                knowledge=KnowledgeSettings(
                    embedding_provider="ollama",
                    embedding_base_url="http://127.0.0.1:1",
                    embedding_timeout_seconds=1,
                ),
            )
            with TestClient(create_app(failing)) as client:
                client.post("/api/v1/auth/login", json={
                    "username": "admin", "password": "password123",
                })
                search: Response = client.post("/api/v1/knowledge/search", json={
                    "text": "embedding memory marker",
                    "scopes": ["personal"],
                })
                self.assertEqual(search.status_code, 503)
                self.assertEqual(
                    search.json()["error"]["code"],
                    "knowledge.embedding_unavailable",
                )

                health: Response = client.get("/api/v1/knowledge/health")
                self.assertEqual(health.status_code, 200)
                self.assertEqual(health.json()["status"], "degraded")
                self.assertFalse(health.json()["healthy"])

                verify: Response = client.post(
                    "/api/v1/tools/vira.verify/invoke",
                    json={"arguments": {}},
                )
                self.assertEqual(verify.status_code, 200)
                self.assertFalse(verify.json()["data"]["healthy"])
                self.assertFalse(verify.json()["data"]["checks"]["knowledge"])


if __name__ == "__main__":
    unittest.main()
