"""Retrieval evaluation, metrics and embedding inventory tests."""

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
    KnowledgeEvaluationCase,
    KnowledgeEvaluationRequest,
    KnowledgeQuery,
)
from vira_server.knowledge.embeddings import HashingEmbeddingProvider, VectorIndex
from vira_server.knowledge.evaluation import (
    false_positive_rate,
    percentile,
    recall_at_k,
    reciprocal_rank,
)
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.metrics import MetricsService
from vira_server.platform.settings import ServerSettings


class EvaluationMetricTests(unittest.TestCase):
    def test_recall_reciprocal_rank_and_false_positive_rate(self):
        expected = {"a", "b"}
        retrieved = ["x", "a", "b"]
        self.assertEqual(recall_at_k(expected, retrieved, 3), 1.0)
        self.assertEqual(reciprocal_rank(expected, retrieved), 0.5)
        self.assertAlmostEqual(false_positive_rate(expected, retrieved), 1 / 3)

    def test_percentile(self):
        self.assertEqual(percentile([1, 2, 3, 4], 0.5), 2)
        self.assertEqual(percentile([1, 2, 3, 4], 0.95), 4)


class EvaluationServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.vectors = VectorIndex(
            self.database, self.registry, HashingEmbeddingProvider(32))
        self.store = KnowledgeStore(self.database, self.registry, self.vectors)
        self.service = KnowledgeService(
            self.store,
            MemoryStore(self.database, self.registry, self.vectors),
            DocumentStore(self.database, self.registry, self.vectors),
            self.settings,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_evaluate_and_persist_run(self):
        item = self.service.write(
            KnowledgeCreateRequest(content="Refunds are available within thirty days"),
            user_id=1,
        )
        metrics = self.service.evaluate(
            KnowledgeEvaluationRequest(
                cases=[KnowledgeEvaluationCase(
                    query_id="refund",
                    text="refund policy",
                    expected_item_ids=[item.item_id],
                )],
                k=5,
            ),
            user_id=1,
            is_admin=True,
        )
        self.assertEqual(metrics["recall_at_k"], 1.0)
        self.assertEqual(metrics["mrr"], 1.0)
        self.assertEqual(metrics["false_positive_rate"], 0.0)
        self.assertTrue(metrics["evaluation_id"])
        self.assertIn("latency_p95_ms", metrics)
        saved = self.service.list_evaluations(is_admin=True)
        self.assertEqual(saved[0]["evaluation_id"], metrics["evaluation_id"])
        self.assertEqual(saved[0]["model"], self.vectors.provider.model)

    def test_search_and_evaluation_emit_metrics(self):
        metrics = MetricsService()
        self.service.attach_metrics(metrics)
        item = self.service.write(
            KnowledgeCreateRequest(content="Metrics refund policy"),
            user_id=1,
        )
        self.service.search(KnowledgeQuery(
            text="refund",
            scopes=(),
            user_id=1,
            limit=5,
        ))
        snapshot = metrics.snapshot()
        self.assertEqual(snapshot["counters"]["knowledge.search"], 1)
        self.assertIn("knowledge.search.last_latency_ms", snapshot["gauges"])
        self.service.evaluate(
            KnowledgeEvaluationRequest(cases=[KnowledgeEvaluationCase(
                query_id="refund",
                text="refund",
                expected_item_ids=[item.item_id],
            )]),
            user_id=1,
            is_admin=True,
        )
        self.assertIn("knowledge.eval.recall_at_k", metrics.snapshot()["gauges"])

    def test_embedding_inventory_reports_groups_and_orphans(self):
        self.service.write(
            KnowledgeCreateRequest(content="Inventory item"),
            user_id=1,
        )
        self.vectors.upsert("orphan-item", "knowledge", "orphan")
        inventory = self.service.embedding_inventory(is_admin=True)
        self.assertEqual(inventory["source_counts"]["knowledge"], 1)
        self.assertEqual(inventory["orphans"]["knowledge"], 1)
        self.assertEqual(inventory["groups"][0]["provider"], "hash")
        self.assertEqual(inventory["total"], 2)

    def test_evaluation_requires_admin(self):
        from vira_server.core.contracts import ForbiddenError
        with self.assertRaises(ForbiddenError):
            self.service.evaluate(
                KnowledgeEvaluationRequest(cases=[]),
                user_id=1,
            )
        with self.assertRaises(ForbiddenError):
            self.service.embedding_inventory(is_admin=False)


if __name__ == "__main__":
    unittest.main()
