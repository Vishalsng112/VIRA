"""Shared, backend-neutral ranking for knowledge retrieval.

Adapters provide candidate item rows plus semantic scores; the blend of semantic
similarity, lexical overlap, confidence and scope weight lives here so every
backend ranks identically.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from vira.knowledge.memory.embeddings import tokens

from .policy import READ_SCOPE_WEIGHT, SCOPE_PRECEDENCE

STATUS_WEIGHT = {
    "verified": 1.00,
    "promoted": 1.00,
    "candidate": 0.95,
    "draft": 0.85,
    "deprecated": 0.0,
}
HALF_LIFE_DAYS = 90.0


def _recency(value: Any, now: Optional[datetime] = None) -> float:
    if not value:
        return 0.5
    try:
        moment = datetime.fromisoformat(str(value))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        now = now or datetime.now(timezone.utc)
        age = max(0.0, (now - moment).total_seconds() / 86400)
        return math.exp(-age / HALF_LIFE_DAYS)
    except (TypeError, ValueError):
        return 0.5


def _usage(value: Any) -> float:
    try:
        count = max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0.0
    return min(1.0, math.log1p(count) / math.log1p(10))


def blend(semantic: float, lexical: float, confidence: float, scope: str, *,
          importance: float = 0.0, recency: float = 1.0,
          usage: float = 0.0, feedback: Optional[str] = None,
          status: str = "verified") -> float:
    if str(feedback or "") == "muted":
        return 0.0
    base = 0.7 * max(0.0, semantic) + 0.3 * max(0.0, lexical)
    if base <= 0:
        return 0.0
    trust = 0.6 + 0.4 * max(0.0, min(1.0, confidence))
    status_weight = STATUS_WEIGHT.get(str(status or "verified"), 0.85)
    score = (base * trust * READ_SCOPE_WEIGHT.get(scope, 0.9)
             * (SCOPE_PRECEDENCE.get(scope, 0.9) ** 0.05)
             * status_weight)
    score += 0.10 * max(0.0, min(1.0, importance))
    score += 0.08 * max(0.0, min(1.0, recency))
    score += 0.05 * max(0.0, min(1.0, usage))
    score += {"useful": 0.05, "not_useful": -0.15}.get(
        str(feedback or ""), 0.0)
    return max(0.0, score)


def lexical_overlap(query: str, text: str) -> float:
    query_tokens = set(tokens(query))
    if not query_tokens:
        return 0.0
    content_tokens = set(tokens(text))
    return len(query_tokens & content_tokens) / len(query_tokens)


def rank(query: str,
         candidates: Iterable[Mapping[str, Any]],
         semantic_hits: Mapping[str, Tuple[float, str]],
         limit: int) -> List[Dict[str, Any]]:
    """Merge candidate rows with semantic hits and sort by blended score."""
    ranked: List[Dict[str, Any]] = []
    for candidate in candidates:
        item = dict(candidate)
        hit = semantic_hits.get(item["id"])
        if not hit:
            continue
        semantic, excerpt = hit
        excerpt = excerpt or item.get("content", "")
        score = blend(
            semantic, lexical_overlap(query, excerpt),
            float(item.get("confidence") or 0.0), item["scope"],
            importance=float(item.get("importance") or 0.0),
            recency=_recency(item.get("last_used_at") or item.get("updated_at")
                             or item.get("created_at")),
            usage=_usage(item.get("use_count")),
            feedback=item.get("feedback"),
            status=str(item.get("status") or "verified"),
        )
        if score <= 0:
            continue
        item["score"] = round(score, 6)
        item["excerpt"] = excerpt
        item["_origin"] = "knowledge"
        ranked.append(item)
    ranked.sort(key=lambda item: item["score"], reverse=True)
    return ranked[: max(1, min(int(limit), 50))]
