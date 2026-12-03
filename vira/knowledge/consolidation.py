"""Consolidation and promotion of scoped knowledge.

The pipeline is intentionally conservative and auditable:

* expire conversation-scoped knowledge whose TTL elapsed;
* find items with enough confidence and independent confirmations;
* promote eligible items into ``global`` or an explicitly requested ``system``
  scope, where deduplication merges repeated evidence;
* record knowledge events for every promotion.

The worker runs this periodically. Tests can call :func:`consolidate` directly
from async code; :func:`run_consolidation` is the synchronous worker adapter.
"""
from __future__ import annotations

import asyncio
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from loguru import logger

from vira.identity.auth import database

from . import events
from .store import get_store




def _claim_key(item: Dict[str, Any]) -> Optional[str]:
    metadata = item.get("metadata") or {}
    if metadata.get("claim_key"):
        return str(metadata["claim_key"]).strip().lower()
    subject = metadata.get("subject")
    predicate = metadata.get("predicate")
    if subject and predicate:
        return f"{subject}:{predicate}".strip().lower()
    return None


def _recency(value: Any) -> float:
    if not value:
        return 0.5
    try:
        moment = datetime.fromisoformat(str(value))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        age = max(0.0, (datetime.now(timezone.utc) - moment).total_seconds() / 86400)
        return math.exp(-age / 90.0)
    except (TypeError, ValueError):
        return 0.5


def _evidence_score(item: Dict[str, Any]) -> Tuple[float, str]:
    metadata = item.get("metadata") or {}
    confirmations = max(1, int(metadata.get("confirmations", 1)))
    score = (
        0.50 * float(item.get("confidence") or 0.0)
        + 0.20 * min(1.0, math.log1p(confirmations) / math.log1p(10))
        + 0.20 * _recency(item.get("updated_at") or item.get("created_at"))
        + 0.10 * float(item.get("importance") or 0.0)
    )
    return score, str(item.get("updated_at") or item.get("created_at") or "")


@dataclass
class Contradiction:
    loser_id: str
    winner_id: str
    reason: str


class EvidenceResolver:
    """Resolve competing claims using explicit keys and evidence scores.

    Claim resolution is intentionally conservative: it only compares items with
    the same ``metadata.claim_key`` (or subject/predicate) within the same
    scope. Explicit ``metadata.conflicts_with`` links are also honored. Global
    and system knowledge are never automatically deprecated.
    """

    def resolve(self, items: Iterable[Dict[str, Any]]) -> List[Contradiction]:
        rows = [dict(item) for item in items]
        by_id = {str(item.get("id")): item for item in rows if item.get("id")}
        resolutions: Dict[str, Contradiction] = {}

        groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        for item in rows:
            if item.get("scope") in ("global", "system"):
                continue
            key = _claim_key(item)
            if key:
                groups.setdefault((str(item.get("scope")), key), []).append(item)

        for group in groups.values():
            if len(group) < 2:
                continue
            ranked = sorted(
                group, key=lambda item: (_evidence_score(item), item.get("id")),
                reverse=True)
            winner = ranked[0]
            winner_score, _ = _evidence_score(winner)
            winner_content = " ".join(str(winner.get("content") or "").split()).lower()
            for loser in ranked[1:]:
                loser_content = " ".join(str(loser.get("content") or "").split()).lower()
                if loser_content == winner_content:
                    continue
                loser_score, _ = _evidence_score(loser)
                if winner_score < loser_score + 0.02:
                    continue  # too close to call; keep both for review
                resolutions[str(loser["id"])] = Contradiction(
                    str(loser["id"]), str(winner["id"]),
                    "lower evidence for the same claim key")

        for item in rows:
            if item.get("scope") in ("global", "system"):
                continue
            conflicts = (item.get("metadata") or {}).get("conflicts_with")
            if isinstance(conflicts, str):
                conflicts = [conflicts]
            if not isinstance(conflicts, list):
                continue
            for other_id in conflicts:
                other = by_id.get(str(other_id))
                if other is None or other.get("scope") in ("global", "system"):
                    continue
                item_score, item_time = _evidence_score(item)
                other_score, other_time = _evidence_score(other)
                if item_score > other_score or (
                        item_score == other_score and item_time > other_time):
                    resolutions.setdefault(str(other["id"]), Contradiction(
                        str(other["id"]), str(item["id"]),
                        "explicit conflicts_with link"))
                else:
                    resolutions.setdefault(str(item["id"]), Contradiction(
                        str(item["id"]), str(other["id"]),
                        "explicit conflicts_with link"))
        return list(resolutions.values())


@dataclass
class PromotionDecision:
    allowed: bool
    reason: str


class PromotionPolicy:
    """Decide whether a scoped item may be promoted into shared knowledge."""

    def evaluate(self, item: Dict[str, Any]) -> PromotionDecision:  # pragma: no cover
        raise NotImplementedError


class ConservativePromotionPolicy(PromotionPolicy):
    """Promote only confident, repeated, non-expired scoped knowledge."""

    def __init__(self, min_confidence: float = 0.7, min_confirmations: int = 2):
        self.min_confidence = min_confidence
        self.min_confirmations = min_confirmations

    def evaluate(self, item: Dict[str, Any]) -> PromotionDecision:
        if item.get("status") in ("deprecated",):
            return PromotionDecision(False, "item is deprecated")
        if item.get("scope") in ("global", "system"):
            return PromotionDecision(False, f"item is already {item.get('scope')}")
        if item.get("scope") == "conversation":
            return PromotionDecision(False, "conversation knowledge is ephemeral")
        if item.get("expires_at"):
            return PromotionDecision(False, "ephemeral items are not promoted")
        if float(item.get("confidence") or 0.0) < self.min_confidence:
            return PromotionDecision(
                False, f"confidence below {self.min_confidence}")
        confirmations = int((item.get("metadata") or {}).get("confirmations", 1))
        if confirmations < self.min_confirmations:
            return PromotionDecision(
                False, f"needs {self.min_confirmations} confirmations")
        return PromotionDecision(True, "eligible")


default_promotion_policy: PromotionPolicy = ConservativePromotionPolicy()


async def consolidate(payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Run one consolidation pass and return structured counts."""
    payload = payload or {}
    store = get_store()
    policy = ConservativePromotionPolicy(
        min_confidence=float(payload.get("min_confidence", 0.7)),
        min_confirmations=int(payload.get("min_confirmations", 2)),
    )
    scan_limit = int(payload.get("scan_limit", 500))
    auto_promote = bool(payload.get("promote", True))
    target_default = str(payload.get("target_scope") or "global")
    system_id = payload.get("system_id")
    decay_days = int(payload.get("decay_days", 30))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=decay_days)).isoformat()
    items = store.list_items(limit=scan_limit)
    contradictions = []
    losers: set[str] = set()
    if bool(payload.get("resolve_contradictions", True)):
        for resolution in EvidenceResolver().resolve(items):
            if store.mark_contradicted(
                    resolution.loser_id, resolution.winner_id,
                    reason=resolution.reason):
                contradictions.append(resolution)
                losers.add(resolution.loser_id)
    candidates = []
    promoted = []
    skipped = []
    for item in items:
        item_id = item.get("id")
        if item_id in losers:
            skipped.append((item_id, "contradicted"))
            continue
        if item.get("scope") in ("global", "system"):
            continue
        if item.get("updated_at") and item["updated_at"] < cutoff:
            continue
        decision = policy.evaluate(item)
        if not decision.allowed:
            continue
        candidates.append(item_id)
        target = str((item.get("metadata") or {}).get("promotion_target")
                     or target_default)
        if target not in ("global", "system"):
            target = "global"
        if target == "system" and not system_id:
            skipped.append((item_id, "system_id required"))
            continue
        if not auto_promote:
            continue
        try:
            from . import service as knowledge_service
            result = await knowledge_service.promote(
                item_id, target_scope=target, actor="consolidation",
                system_id=system_id, force=True)
            promoted.append(result["id"])
        except Exception as exc:
            logger.warning("knowledge promotion failed for {}: {}", item_id, exc)
            skipped.append((item_id, str(exc)))

    # Expire ephemeral conversation knowledge whose TTL elapsed.
    now = datetime.now(timezone.utc).isoformat()
    with database.transaction() as conn:
        expired = conn.execute(
            "UPDATE knowledge_items SET status = 'deprecated', updated_at = ? "
            "WHERE expires_at IS NOT NULL AND expires_at <= ? AND status != 'deprecated'",
            (now, now),
        ).rowcount
    if expired:
        events.record("knowledge.expired", None, actor="consolidation",
                      data={"count": expired})
    summary = {
        "candidates": len(candidates),
        "promoted": len(promoted),
        "skipped": len(skipped),
        "contradictions": len(contradictions),
        "expired": int(expired or 0),
        "candidate_ids": candidates,
        "promoted_ids": promoted,
        "contradiction_ids": [item.loser_id for item in contradictions],
        "skip_reasons": skipped,
    }
    logger.info(
        "knowledge consolidation: candidates={} promoted={} contradictions={} expired={}",
        summary["candidates"], summary["promoted"], summary["contradictions"],
        summary["expired"])
    return summary


def _run_sync(coro) -> Any:
    try:
        return asyncio.run(coro)
    except RuntimeError as exc:
        if "asyncio.run() cannot be called from a running event loop" not in str(exc):
            raise
        # Called from a running event loop (API/tests): run on a private loop in
        # a worker thread so the caller's loop is never re-entered.
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()


def run_consolidation(payload: Optional[Dict[str, Any]] = None) -> str:
    """Synchronous worker adapter; returns a compact status string."""
    result = _run_sync(consolidate(payload or {}))
    return ("candidates={candidates} promoted={promoted} "
            "expired={expired} skipped={skipped}").format(**result)


def inspect() -> Dict[str, Any]:
    """Read-only summary used by the API/health endpoints."""
    items = get_store().list_items(limit=500)
    by_scope: Dict[str, int] = {}
    by_status: Dict[str, int] = {}
    for item in items:
        by_scope[item["scope"]] = by_scope.get(item["scope"], 0) + 1
        by_status[item["status"]] = by_status.get(item["status"], 0) + 1
    return {"total": len(items), "by_scope": by_scope, "by_status": by_status}
