# vira/knowledge/memory/manager.py
from typing import List, Dict, Any, Optional
from vira.knowledge.memory.models import MemoryItem
from vira.identity.auth import database
from vira.knowledge.memory.ranking import rank_memories
from vira.knowledge.memory import vector_store
from vira.core.memory_types import normalize_memory_type


class MemoryManager:
    async def store(self, content: str, store_name: Optional[str] = None, **kwargs) -> str:
        user_id = kwargs.pop("user_id", None)
        memory_id = database.store_memory(user_id=user_id, content=content, **kwargs)
        try:
            await vector_store.index_memory(memory_id, user_id, content)
        except Exception:
            pass
        return memory_id

    async def retrieve(
        self,
        query: str,
        store_name: Optional[str] = None,
        limit: int = 10,
        user_id: Optional[int] = None,
        agent_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        memory_type: Optional[str] = None,
    ) -> List[MemoryItem]:
        if user_id is None:
            raise ValueError("user_id is required for scoped memory")
        if memory_type is not None:
            memory_type = normalize_memory_type(memory_type)
        vector_scores = {}
        try:
            vector_items = await vector_store.search(
                user_id, query, limit=max(limit * 4, 40), agent_id=agent_id,
                conversation_id=conversation_id, memory_type=memory_type,
            )
            vector_scores = {
                item["id"]: float(item.get("_score") or 0.0) for item in vector_items
            }
        except Exception:
            vector_scores = {}
        candidates = database.search_memories(
            user_id=user_id,
            query=None,
            limit=max(limit * 20, 100),
            agent_id=agent_id,
            conversation_id=conversation_id,
            memory_type=memory_type,
        )
        for item in candidates:
            if item["id"] in vector_scores:
                item["_score"] = vector_scores[item["id"]]
        if query:
            candidates = rank_memories(query, candidates, limit=limit)
        else:
            candidates = candidates[:limit]
        database.mark_memories_used([item["id"] for item in candidates])
        return [
            MemoryItem(
                id=item["id"],
                content=item["content"],
                metadata={
                    **item["metadata"],
                    "user_id": item["user_id"],
                    "agent_id": item["agent_id"],
                    "conversation_id": item["conversation_id"],
                    "type": item["memory_type"],
                },
            )
            for item in candidates
        ]

    async def summarize(
        self,
        store_name: Optional[str] = None,
        max_items: int = 20,
        *,
        user_id: Optional[int] = None,
        agent_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        memory_type: Optional[str] = None,
        max_chars: int = 240,
    ) -> str:
        """Return a deterministic, scoped memory digest for prompt injection."""
        if user_id is None:
            raise ValueError("user_id is required for scoped memory")
        if memory_type is not None:
            memory_type = normalize_memory_type(memory_type)
        items = database.search_memories(
            user_id=user_id,
            query=None,
            limit=max(1, min(int(max_items or 20), 100)),
            agent_id=agent_id,
            conversation_id=conversation_id,
            memory_type=memory_type,
        )
        lines: List[str] = []
        for item in items:
            content = " ".join(str(item.get("content") or "").split())
            if not content:
                continue
            if len(content) > max_chars:
                content = content[:max_chars].rstrip() + "…"
            kind = str(item.get("memory_type") or "memory")
            created = str(item.get("created_at") or "")[:10]
            lines.append(f"- [{kind}{' ' + created if created else ''}] {content}")
        return "\n".join(lines)

    async def delete(self, memory_id: str, user_id: Optional[int] = None) -> bool:
        return database.delete_memory(memory_id, user_id)

    async def export(self, user_id: int, limit: int = 10000) -> List[Dict[str, Any]]:
        return database.export_memories(user_id, limit)

    async def delete_all(self, user_id: int) -> int:
        return database.delete_memories_for_user(user_id)

    async def compact(self, user_id: Optional[int] = None) -> int:
        return database.compact_memories(user_id)

    def _get_store(self, name: Optional[str]) -> MemoryStore:
        # Return a dummy store that satisfies the interface
        class DummyStore(MemoryStore):
            async def store(self, item): return "id"
            async def retrieve(self, query, limit=10): return []
            async def retrieve_by_id(self, item_id): return None
            async def retrieve_by_metadata(self, filters, limit=10): return []
            async def delete(self, item_id): return True
            async def clear(self): pass
            async def compact(self): return 0
        return DummyStore()