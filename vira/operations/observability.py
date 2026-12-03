"""Read-only observability for knowledge, memory and agent messaging."""
from __future__ import annotations

from typing import Any, Dict, List

from vira.agent.orchestration import mailbox_store
from vira.identity.auth import database
from vira.knowledge.memory.embeddings import embedding_health, embedding_status

from vira.knowledge import events
from vira.knowledge.store import get_store


def overview(limit: int = 500) -> Dict[str, Any]:
    items = get_store().list_items(limit=max(1, min(int(limit), 2000)))
    by_scope: Dict[str, int] = {}
    by_status: Dict[str, int] = {}
    by_kind: Dict[str, int] = {}
    top_used: List[Dict[str, Any]] = []
    contradictions: List[Dict[str, Any]] = []
    for item in items:
        by_scope[item["scope"]] = by_scope.get(item["scope"], 0) + 1
        by_status[item["status"]] = by_status.get(item["status"], 0) + 1
        by_kind[item.get("kind") or "unknown"] = (
            by_kind.get(item.get("kind") or "unknown", 0) + 1)
        if int(item.get("use_count") or 0) > 0:
            top_used.append(item)
        metadata = item.get("metadata") or {}
        if (item.get("status") == "deprecated"
                and (metadata.get("contradicted_by")
                     or metadata.get("contradiction_reason"))):
            contradictions.append(item)
    top_used.sort(key=lambda item: (int(item.get("use_count") or 0),
                                    item.get("last_used_at") or ""),
                  reverse=True)
    return {
        "knowledge": {
            "total": len(items),
            "by_scope": by_scope,
            "by_status": by_status,
            "by_kind": by_kind,
            "top_used": [{
                "id": item["id"],
                "scope": item["scope"],
                "kind": item.get("kind"),
                "content": item.get("content", "")[:240],
                "use_count": int(item.get("use_count") or 0),
                "last_used_at": item.get("last_used_at"),
            } for item in top_used[:10]],
            "contradictions": [{
                "id": item["id"],
                "scope": item["scope"],
                "content": item.get("content", "")[:240],
                "contradicted_by": (item.get("metadata") or {}).get(
                    "contradicted_by"),
                "reason": (item.get("metadata") or {}).get(
                    "contradiction_reason"),
            } for item in contradictions[:10]],
        },
        "memory": database.memory_stats(),
        "mailbox": mailbox_store.stats(),
        "retrieval": embedding_status(),
        "recent_knowledge_events": events.list_events(limit=20),
    }


async def retrieval_health() -> Dict[str, Any]:
    return await embedding_health()
