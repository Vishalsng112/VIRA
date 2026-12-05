"""Golden retrieval dataset and CLI tests."""

from __future__ import annotations

import unittest
from pathlib import Path

from vira_server.cli.knowledge_eval import main, run_dataset
from vira_server.knowledge.golden import load_dataset, load_tool_dataset
from vira_server.platform.settings import KnowledgeSettings, ServerSettings

DATASET = Path(__file__).parent.parent / "knowledge" / "data" / "golden_queries.json"


class GoldenDatasetTests(unittest.TestCase):
    def test_dataset_is_valid(self):
        dataset = load_dataset(DATASET)
        self.assertGreaterEqual(len(dataset.items), 10)
        self.assertGreaterEqual(len(dataset.queries), 15)
        keys = {item.key for item in dataset.items}
        for query in dataset.queries:
            self.assertTrue(set(query.expected).issubset(keys))

    def test_tool_dataset_is_valid(self):
        dataset = load_tool_dataset(
            Path(__file__).parent.parent / "knowledge" / "data" / "tool_queries.json"
        )
        self.assertGreaterEqual(len(dataset.cases), 8)
        for case in dataset.cases:
            self.assertTrue(all(name.startswith("dev.") for name in case.expected))

    def test_run_dataset_returns_metrics(self):
        metrics = run_dataset(
            ServerSettings(
                knowledge=KnowledgeSettings(embedding_provider="hash")),
            load_dataset(DATASET),
            k=5,
        )
        self.assertEqual(metrics["dataset"], "vira-core-knowledge")
        self.assertEqual(metrics["items"], 15)
        self.assertEqual(metrics["queries"], 21)
        self.assertIn("recall_at_k", metrics)
        self.assertIn("latency_p95_ms", metrics)

    def test_cli_fails_when_threshold_is_not_met(self):
        code = main([
            "--dataset", str(DATASET),
            "--min-recall", "1.1",
        ])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
