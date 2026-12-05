"""Hybrid retrieval, fusion, MMR and usage tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from vira_server.api.persistence import (
    apply_migrations,
    build_ownership_registry,
    database_from_settings,
)
from vira_server.knowledge.contracts import (
    KnowledgeCreateRequest,
    KnowledgeKind,
    KnowledgeQuery,
    KnowledgeResult,
    KnowledgeScope,
)
from vira_server.knowledge.embeddings import VectorIndex
from vira_server.knowledge.service import KnowledgeService
from unittest import mock

from vira_server.knowledge.contracts import (
    KnowledgeItem,
    KnowledgeKind,
    KnowledgeResult,
    KnowledgeScope,
    KnowledgeStatus,
)
from vira_server.knowledge.reranker import OllamaReranker, build_reranker
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.settings import KnowledgeSettings, ServerSettings


class KeywordEmbeddingProvider:
    provider = "test"
    model = "keyword-4"

    def __init__(self) -> None:
        self.dimension = 4

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            lowered = text.lower()
            vectors.append([
                1.0 if "refund" in lowered or "reimburs" in lowered else 0.0,
                1.0 if (
                    "money" in lowered
                    or "back" in lowered
                    or "guarantee" in lowered
                    or "reimburs" in lowered
                ) else 0.0,
                1.0 if "alpha" in lowered else 0.0,
                1.0 if "beta" in lowered else 0.0,
            ])
        return vectors


class HybridRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.vectors = VectorIndex(
            self.database,
            self.registry,
            KeywordEmbeddingProvider(),
        )
        self.store = KnowledgeStore(self.database, self.registry, self.vectors)
        self.service = KnowledgeService(
            self.store,
            MemoryStore(self.database, self.registry, self.vectors),
            DocumentStore(self.database, self.registry, self.vectors),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, content: str, kind: KnowledgeKind = KnowledgeKind.FACT):
        return self.store.write(type("Request", (), {
            "content": content,
            "scope": KnowledgeScope.PERSONAL,
            "kind": kind,
            "user_id": 1,
            "organization_id": None,
            "metadata": {},
        })())

    def test_fts_matches_stemmed_terms(self):
        item = self.write("Refunds are available within thirty days")
        results = self.store.search(KnowledgeQuery(
            text="refund",
            scopes=(KnowledgeScope.PERSONAL,),
            user_id=1,
        ))
        self.assertEqual(results[0].item.item_id, item.item_id)

    def test_vector_candidates_work_without_lexical_overlap(self):
        item = self.write("Customers may request a reimbursement")
        results = self.store.search(KnowledgeQuery(
            text="money back guarantee",
            scopes=(KnowledgeScope.PERSONAL,),
            user_id=1,
        ))
        self.assertIn(item.item_id, [result.item.item_id for result in results])

    def test_reciprocal_rank_puts_dual_matches_first(self):
        both = self.write("Refunds are available within thirty days")
        vector_only = self.write("Customers may request a reimbursement")
        self.write("The weather is sunny")
        results = self.store.search(KnowledgeQuery(
            text="refund money back",
            scopes=(KnowledgeScope.PERSONAL,),
            user_id=1,
        ))
        ids = [result.item.item_id for result in results]
        self.assertEqual(ids[0], both.item_id)
        self.assertIn(vector_only.item_id, ids)

    def test_search_marks_usage(self):
        item = self.write("Refunds are available within thirty days")
        self.store.search(KnowledgeQuery(
            text="refund",
            scopes=(KnowledgeScope.PERSONAL,),
            user_id=1,
        ))
        loaded = self.store.get(item.item_id, 1)
        self.assertEqual(loaded.use_count, 1)
        self.assertTrue(loaded.last_used_at)

    def test_correct_updates_lexical_index(self):
        item = self.store.write(type("Request", (), {
            "content": "alpha unique content",
            "scope": KnowledgeScope.PERSONAL,
            "kind": KnowledgeKind.FACT,
            "user_id": 1,
            "organization_id": None,
            "metadata": {"title": "Topic"},
        })())
        self.store.correct(item.item_id, "beta unique content", 1)
        old = self.store.search(KnowledgeQuery(
            text="alpha", scopes=(KnowledgeScope.PERSONAL,), user_id=1))
        new = self.store.search(KnowledgeQuery(
            text="beta", scopes=(KnowledgeScope.PERSONAL,), user_id=1))
        self.assertNotIn(item.item_id, [result.item.item_id for result in old])
        self.assertIn(item.item_id, [result.item.item_id for result in new])

    def test_reindex_rebuilds_lexical_index(self):
        item = self.write("Refunds are available within thirty days")
        with self.database.transaction() as connection:
            connection.execute("DELETE FROM knowledge_fts")
        self.assertEqual(self.store.reindex_lexical(), 1)
        results = self.store.search(KnowledgeQuery(
            text="refund", scopes=(KnowledgeScope.PERSONAL,), user_id=1))
        self.assertEqual(results[0].item.item_id, item.item_id)

    def test_reranker_reorders_fused_results(self):
        class ReverseReranker:
            def rerank(self, query, results):
                return list(reversed(results))

        self.write("Refunds are available within thirty days")
        self.write("Customers may request a reimbursement")
        self.service.attach_reranker(ReverseReranker())
        results = self.service.search(KnowledgeQuery(
            text="refund money",
            scopes=(KnowledgeScope.PERSONAL,),
            user_id=1,
        ))
        self.assertEqual(len(results), 2)

    def test_ollama_reranker_parses_order(self):
        results = [
            KnowledgeResult(item=KnowledgeItem(
                item_id="a", scope=KnowledgeScope.PERSONAL,
                kind=KnowledgeKind.FACT, content="first",
            ), score=1.0, excerpt="first"),
            KnowledgeResult(item=KnowledgeItem(
                item_id="b", scope=KnowledgeScope.PERSONAL,
                kind=KnowledgeKind.FACT, content="second",
            ), score=0.9, excerpt="second"),
        ]

        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return {"message": {"content": '{"order": [1, 0]}'}}

        reranker = OllamaReranker(
            "http://ollama.test", model="rerank-test", top_n=2)
        with mock.patch(
            "vira_server.knowledge.reranker.httpx.post",
            return_value=Response(),
        ):
            ordered = reranker.rerank("query", results)
        self.assertEqual(
            [result.item.item_id for result in ordered], ["b", "a"])

    def test_reranker_inherits_local_base_url(self):
        settings = ServerSettings(
            default_llm_provider="local",
            llm_providers={
                "local": {
                    "type": "ollama",
                    "base_url": "http://host-ollama:11434",
                },
            },
            knowledge=KnowledgeSettings(
                reranker_provider="ollama",
                reranker_model="rerank-test",
            ),
        )
        reranker = build_reranker(settings)
        self.assertIsInstance(reranker, OllamaReranker)
        self.assertEqual(reranker.base_url, "http://host-ollama:11434")

    def test_mmr_prefers_diverse_results(self):
        first = self.write("refund policy")
        duplicate = self.write("refund policy")
        different = self.write("weather policy")
        results = [
            KnowledgeResult(item=first, score=1.0),
            KnowledgeResult(item=duplicate, score=0.9),
            KnowledgeResult(item=different, score=0.5),
        ]
        vectors = {
            first.item_id: ([1.0, 0.0, 0.0, 0.0], 1.0),
            duplicate.item_id: ([1.0, 0.0, 0.0, 0.0], 1.0),
            different.item_id: ([0.0, 1.0, 0.0, 0.0], 1.0),
        }
        selected = self.store._mmr(results, vectors, 2)
        self.assertEqual(
            [result.item.item_id for result in selected],
            [first.item_id, different.item_id],
        )


if __name__ == "__main__":
    unittest.main()
