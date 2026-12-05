"""Memory lifecycle, deduplication, expiry and episode capture tests."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from vira_server.api.persistence import (
    apply_migrations,
    build_ownership_registry,
    database_from_settings,
)
from vira_server.knowledge.contracts import MemoryCreateRequest, MemoryType
from vira_server.knowledge.embeddings import HashingEmbeddingProvider, VectorIndex
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.clock import iso_after, iso_now
from vira_server.platform.settings import KnowledgeSettings, ServerSettings


class MemoryLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(
            data_dir=Path(self.tmp.name),
            knowledge=KnowledgeSettings(episode_ttl_days=30),
        )
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.vectors = VectorIndex(
            self.database, self.registry, HashingEmbeddingProvider(16))
        self.memory = MemoryStore(self.database, self.registry, self.vectors)
        self.service = KnowledgeService(
            KnowledgeStore(self.database, self.registry, self.vectors),
            self.memory,
            DocumentStore(self.database, self.registry, self.vectors),
            self.settings,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_duplicate_content_is_deduplicated(self):
        first = self.service.store_memory(
            MemoryCreateRequest(content="I prefer dark mode"), user_id=1)
        second = self.service.store_memory(
            MemoryCreateRequest(content="I prefer dark mode"), user_id=1)
        self.assertEqual(first, second)
        item = self.memory.list_for_user(1)[0]
        self.assertEqual(item.use_count, 1)
        self.assertEqual(self.vectors.count(), 1)

    def test_canonical_conflict_supersedes_previous(self):
        first = self.service.store_memory(MemoryCreateRequest(
            content="Production database is in Europe",
            metadata={"claim_key": "prod-db-region"},
        ), user_id=1)
        second = self.service.store_memory(MemoryCreateRequest(
            content="Production database is in Asia",
            metadata={"claim_key": "prod-db-region"},
        ), user_id=1)
        self.assertNotEqual(first, second)
        results = self.memory.retrieve("production database", 1)
        self.assertEqual(results[0].memory_id, second)
        old = next(
            item for item in self.memory.list_all() if item.memory_id == first
        )
        self.assertTrue(old.expires_at)
        self.assertEqual(old.metadata["superseded_by"], second)

    def test_expired_memory_is_hidden_and_compacted(self):
        expired = self.service.store_memory(MemoryCreateRequest(
            content="Temporary episode",
            memory_type=MemoryType.EPISODE,
            expires_at=iso_after(-60),
        ), user_id=1)
        self.assertEqual(self.memory.list_for_user(1), [])
        self.assertEqual(self.memory.retrieve("temporary", 1), [])
        self.assertEqual(self.memory.compact(1, keep=10), 1)
        self.assertEqual(self.memory.list_all(), [])

    def test_compaction_keeps_deduplicated_memory_and_vectors_consistent(self):
        ids = [
            self.service.store_memory(
                MemoryCreateRequest(content="Duplicate memory"), user_id=1)
            for _ in range(3)
        ]
        self.assertEqual(len(set(ids)), 1)
        self.service.store_memory(
            MemoryCreateRequest(content="Unique memory", importance=1.0), user_id=1)
        removed = self.memory.compact(1, keep=10)
        self.assertEqual(removed, 0)
        self.assertEqual(self.memory.count(), 2)
        self.assertEqual(self.vectors.count(), 2)

    def test_compact_all_cleans_expired_memories_for_every_user(self):
        for user_id in (1, 2):
            self.service.store_memory(MemoryCreateRequest(
                content=f"expired {user_id}",
                memory_type=MemoryType.EPISODE,
                expires_at=iso_after(-60),
            ), user_id=user_id)
        self.assertEqual(self.service.compact_all(), 2)
        self.assertEqual(self.memory.count(), 0)

    def test_summary_includes_type_and_content(self):
        self.service.store_memory(MemoryCreateRequest(
            content="I prefer dark mode",
            memory_type=MemoryType.PREFERENCE,
        ), user_id=1)
        summary = self.service.summarize_memory(1)
        self.assertIn("preference:", summary)
        self.assertIn("dark mode", summary)

    def test_llm_summary_uses_attached_provider(self):
        async def fake_summary(system, content):
            return "LLM summary"

        self.service.store_memory(MemoryCreateRequest(
            content="I prefer dark mode",
            memory_type=MemoryType.PREFERENCE,
        ), user_id=1)
        self.service.attach_summarizer(fake_summary)
        summary = asyncio.run(self.service.summarize_memory_async(1))
        self.assertEqual(summary, "LLM summary")

    def test_llm_summary_falls_back_when_provider_fails(self):
        async def broken_summary(system, content):
            raise RuntimeError("down")

        self.service.store_memory(MemoryCreateRequest(
            content="I prefer dark mode",
            memory_type=MemoryType.PREFERENCE,
        ), user_id=1)
        self.service.attach_summarizer(broken_summary)
        summary = asyncio.run(self.service.summarize_memory_async(1))
        self.assertIn("preference:", summary)

    def test_capture_run_creates_episode(self):
        run = type("Run", (), {
            "run_id": "run-1",
            "user_id": 1,
            "agent_id": "chat",
            "conversation_id": "conv-1",
            "parent_run_id": "",
            "result": "The refund policy is thirty days.",
        })()
        memory_id = self.service.capture_run(run, "What is the refund policy?")
        self.assertTrue(memory_id)
        item = self.memory.list_for_user(1)[0]
        self.assertEqual(item.memory_type, MemoryType.EPISODE)
        self.assertEqual(item.run_id, "run-1")
        self.assertEqual(item.conversation_id, "conv-1")
        self.assertTrue(item.expires_at)

    def test_capture_run_skips_subagents_and_empty_results(self):
        subagent = type("Run", (), {
            "run_id": "run-2",
            "user_id": 1,
            "agent_id": "researcher",
            "conversation_id": "conv-1",
            "parent_run_id": "parent",
            "result": "done",
        })()
        empty = type("Run", (), {
            "run_id": "run-3",
            "user_id": 1,
            "agent_id": "chat",
            "conversation_id": "conv-1",
            "parent_run_id": "",
            "result": "",
        })()
        self.assertIsNone(self.service.capture_run(subagent, "message"))
        self.assertIsNone(self.service.capture_run(empty, "message"))
        self.assertEqual(self.memory.count(), 0)


if __name__ == "__main__":
    unittest.main()
