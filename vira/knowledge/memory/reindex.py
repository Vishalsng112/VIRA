"""Embedding inventory and safe reindexing for memories and knowledge."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Optional

from loguru import logger

from vira.identity.auth import database
from vira.knowledge.store import get_store
from vira.knowledge.memory import vector_store
from vira.knowledge.memory.embeddings import get_embedding_provider


def inventory() -> Dict[str, Any]:
    provider = get_embedding_provider()
    with database.get_connection() as conn:
        memory_rows = conn.execute(
            "SELECT model, dims, COUNT(*) AS c FROM memory_embeddings "
            "GROUP BY model, dims").fetchall()
        knowledge_rows = conn.execute(
            "SELECT model, dims, COUNT(*) AS c FROM knowledge_chunks "
            "GROUP BY model, dims").fetchall()
    return {
        "provider": provider.name,
        "model": provider.model,
        "memory_embeddings": [dict(row) for row in memory_rows],
        "knowledge_chunks": [dict(row) for row in knowledge_rows],
    }


def _batches(table: str, columns: str, batch_size: int):
    cursor = ""
    while True:
        with database.get_connection() as conn:
            rows = conn.execute(
                f"SELECT {columns} FROM {table} WHERE id > ? "
                "ORDER BY id LIMIT ?", (cursor, batch_size)).fetchall()
        if not rows:
            return
        for row in rows:
            yield row
        cursor = str(rows[-1]["id"])


async def reindex_memories(*, batch_size: int = 100,
                           limit: Optional[int] = None) -> Dict[str, Any]:
    provider = get_embedding_provider()
    processed = failed = 0
    for row in _batches("memories", "id, user_id, content", max(1, batch_size)):
        if limit is not None and processed >= int(limit):
            break
        try:
            await vector_store.index_memory(
                row["id"], row["user_id"], row["content"])
            processed += 1
        except Exception as exc:
            failed += 1
            logger.warning("memory reindex failed for {}: {}", row["id"], exc)
    return {"processed": processed, "failed": failed,
            "model": provider.model}


async def reindex_knowledge(*, batch_size: int = 50,
                            limit: Optional[int] = None) -> Dict[str, Any]:
    provider = get_embedding_provider()
    store = get_store()
    processed = failed = skipped = 0
    if not hasattr(store, "reindex_item"):
        return {"processed": 0, "failed": 0, "skipped": 0,
                "model": provider.model,
                "reason": "backend has no rebuildable vector index"}
    for row in _batches("knowledge_items", "id, content", max(1, batch_size)):
        if limit is not None and processed >= int(limit):
            break
        try:
            await store.reindex_item(row["id"], row["content"] or "")
            processed += 1
        except Exception as exc:
            failed += 1
            logger.warning("knowledge reindex failed for {}: {}", row["id"], exc)
    return {"processed": processed, "failed": failed, "skipped": skipped,
            "model": provider.model}


async def reindex_all(*, scope: str = "all", batch_size: int = 100,
                      limit: Optional[int] = None) -> Dict[str, Any]:
    result: Dict[str, Any] = {"scope": scope, "before": inventory()}
    if scope in ("all", "memory"):
        result["memory"] = await reindex_memories(
            batch_size=batch_size, limit=limit)
    if scope in ("all", "knowledge"):
        result["knowledge"] = await reindex_knowledge(
            batch_size=max(1, batch_size // 2), limit=limit)
    result["after"] = inventory()
    return result


def _run_sync(coro) -> Any:
    try:
        return asyncio.run(coro)
    except RuntimeError as exc:
        if "asyncio.run() cannot be called from a running event loop" not in str(exc):
            raise
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()


def run_reindex(payload: Optional[Dict[str, Any]] = None) -> str:
    payload = payload or {}
    result = _run_sync(reindex_all(
        scope=str(payload.get("scope") or "all"),
        batch_size=int(payload.get("batch_size", 100)),
        limit=payload.get("limit"),
    ))
    return (f"scope={result['scope']} "
            f"memory={result.get('memory', {}).get('processed', 0)} "
            f"knowledge={result.get('knowledge', {}).get('processed', 0)} "
            f"failed={result.get('memory', {}).get('failed', 0) + result.get('knowledge', {}).get('failed', 0)}")
