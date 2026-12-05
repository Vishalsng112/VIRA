"""Golden-query retrieval evaluation and metrics."""

from __future__ import annotations

import math
import time
from typing import Any

from vira_server.knowledge.contracts import (
    KnowledgeEvaluationCase,
    KnowledgeQuery,
)
from vira_server.platform.clock import iso_now


def recall_at_k(expected: set[str], retrieved: list[str], k: int) -> float:
    if not expected:
        return 0.0
    return len(expected.intersection(retrieved[:k])) / len(expected)


def reciprocal_rank(expected: set[str], retrieved: list[str]) -> float:
    for rank, item_id in enumerate(retrieved, 1):
        if item_id in expected:
            return 1.0 / rank
    return 0.0


def false_positive_rate(expected: set[str], retrieved: list[str]) -> float:
    if not retrieved:
        return 0.0
    false_positives = sum(1 for item_id in retrieved if item_id not in expected)
    return false_positives / len(retrieved)


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * fraction) - 1))
    return round(ordered[index], 3)


def run_cases(
    service,
    cases: list[KnowledgeEvaluationCase],
    user_id: int,
    organization_id: str | None = None,
    k: int = 8,
) -> dict[str, Any]:
    k = max(1, int(k))
    details = []
    recalls = []
    reciprocal_ranks = []
    false_positive_rates = []
    latencies = []
    for case in cases:
        started = time.perf_counter()
        results = service.search(KnowledgeQuery(
            text=case.text,
            scopes=case.scopes,
            user_id=user_id,
            organization_id=organization_id,
            limit=k,
            kinds=case.kinds,
        ))
        latencies.append((time.perf_counter() - started) * 1000)
        retrieved = [result.item.item_id for result in results]
        expected = set(case.expected_item_ids)
        recall = recall_at_k(expected, retrieved, k)
        reciprocal = reciprocal_rank(expected, retrieved)
        false_positive = false_positive_rate(expected, retrieved)
        recalls.append(recall)
        reciprocal_ranks.append(reciprocal)
        false_positive_rates.append(false_positive)
        details.append({
            "query_id": case.query_id,
            "text": case.text,
            "expected": sorted(expected),
            "retrieved": retrieved,
            "recall_at_k": round(recall, 4),
            "reciprocal_rank": round(reciprocal, 4),
            "false_positive_rate": round(false_positive, 4),
            "latency_ms": round(latencies[-1], 3),
        })
    spec = service.knowledge.vectors.spec()
    return {
        "provider": spec["provider"],
        "model": spec["model"],
        "dimensions": spec["dimensions"],
        "k": k,
        "cases": len(cases),
        "recall_at_k": round(sum(recalls) / len(recalls), 4) if recalls else 0.0,
        "mrr": round(
            sum(reciprocal_ranks) / len(reciprocal_ranks), 4
        ) if reciprocal_ranks else 0.0,
        "false_positive_rate": round(
            sum(false_positive_rates) / len(false_positive_rates), 4
        ) if false_positive_rates else 0.0,
        "latency_p50_ms": percentile(latencies, 0.5),
        "latency_p95_ms": percentile(latencies, 0.95),
        "evaluated_at": iso_now(),
        "details": details,
    }
