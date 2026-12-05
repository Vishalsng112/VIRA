"""CLI for golden-query retrieval evaluation."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from vira_server.api.persistence import (
    apply_migrations,
    build_ownership_registry,
)
from vira_server.knowledge.contracts import (
    KnowledgeCreateRequest,
    KnowledgeEvaluationCase,
    KnowledgeEvaluationRequest,
    KnowledgeScope,
)
from vira_server.knowledge.embeddings import VectorIndex, build_embedding_provider
from vira_server.knowledge.golden import GoldenDataset, load_dataset
from vira_server.knowledge.reranker import build_reranker
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.database import Database
from vira_server.platform.settings import ServerSettings, load_settings


def run_dataset(
    settings: ServerSettings,
    dataset: GoldenDataset,
    k: int = 8,
) -> dict:
    with tempfile.TemporaryDirectory(prefix="vira-golden-") as tmp:
        resolved = settings.model_copy(update={
            "data_dir": Path(tmp),
            "database_url": "",
        })
        apply_migrations(resolved)
        database = Database.from_settings(resolved)
        registry = build_ownership_registry()
        vectors = VectorIndex(
            database, registry,
            build_embedding_provider(resolved),
        )
        service = KnowledgeService(
            KnowledgeStore(database, registry, vectors),
            MemoryStore(database, registry, vectors),
            DocumentStore(
                database, registry, vectors,
                chunk_tokens=resolved.knowledge.chunk_tokens,
                chunk_overlap_tokens=resolved.knowledge.chunk_overlap_tokens,
            ),
            resolved,
            build_reranker(resolved),
        )
        item_ids = {}
        for item in dataset.items:
            written = service.write(
                KnowledgeCreateRequest(
                    content=item.content,
                    scope=KnowledgeScope.PERSONAL,
                    kind=item.kind,
                    metadata={"title": item.title},
                ),
                user_id=1,
            )
            item_ids[item.key] = written.item_id
        cases = [
            KnowledgeEvaluationCase(
                query_id=query.id,
                text=query.text,
                expected_item_ids=[
                    item_ids[key] for key in query.expected
                ],
            )
            for query in dataset.queries
        ]
        metrics = service.evaluate(
            KnowledgeEvaluationRequest(cases=cases, k=k),
            user_id=1,
            is_admin=True,
        )
        metrics["dataset"] = dataset.name
        metrics["dataset_version"] = dataset.version
        metrics["items"] = len(dataset.items)
        metrics["queries"] = len(dataset.queries)
        metrics["reranker"] = (
            getattr(service.reranker, "model", "")
            if service.reranker is not None else ""
        )
        return metrics


def _passes(metrics: dict, args) -> bool:
    if args.min_recall is not None and metrics["recall_at_k"] < args.min_recall:
        return False
    if args.max_fpr is not None and metrics["false_positive_rate"] > args.max_fpr:
        return False
    if args.max_p95_ms is not None and metrics["latency_p95_ms"] > args.max_p95_ms:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vira-server knowledge-eval")
    parser.add_argument("--config", default=None)
    parser.add_argument(
        "--dataset",
        default=str(
            Path(__file__).parent.parent / "knowledge" / "data" / "golden_queries.json"
        ),
    )
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument("--min-recall", type=float, default=None)
    parser.add_argument("--max-fpr", type=float, default=None)
    parser.add_argument("--max-p95-ms", type=float, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    dataset = load_dataset(args.dataset)
    metrics = run_dataset(load_settings(args.config), dataset, k=args.k)
    if args.json:
        print(json.dumps(metrics, indent=2, sort_keys=True))
    else:
        print(
            f"{metrics['dataset']} v{metrics['dataset_version']} "
            f"({metrics['items']} items, {metrics['queries']} queries)"
        )
        print(
            f"recall@{metrics['k']}={metrics['recall_at_k']} "
            f"mrr={metrics['mrr']} fpr={metrics['false_positive_rate']} "
            f"p50={metrics['latency_p50_ms']}ms p95={metrics['latency_p95_ms']}ms"
        )
    return 0 if _passes(metrics, args) else 1
