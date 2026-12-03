"""Bounded context assembly for native agents.

The assembler is deliberately small and provider-agnostic: it retrieves recent
episodic memory and scoped knowledge for the current task, de-duplicates and
truncates the result, and renders one untrusted system block. Conversation
history and tool results are owned by ``NativeLoop``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence

from loguru import logger

_WHITESPACE = re.compile(r"\s+")


def _clean(value: Any, limit: int = 400) -> str:
    text = _WHITESPACE.sub(" ", str(value or "")).strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _key(value: str) -> str:
    return _clean(value, 200).lower()


@dataclass(frozen=True)
class ContextAssemblyConfig:
    enabled: bool = True
    max_chars: int = 3200
    memory_chars: int = 1200
    knowledge_chars: int = 2000
    memory_limit: int = 6
    knowledge_limit: int = 6
    include_global: bool = True
    include_system: bool = False
    system_id: Optional[str] = None
    knowledge_kinds: tuple[str, ...] = (
        "fact", "preference", "observation", "document")

    @classmethod
    def from_config(cls, config: Dict[str, Any]) -> "ContextAssemblyConfig":
        kinds = config.get("context_knowledge_kinds")
        return cls(
            enabled=bool(config.get("context_assembly", True)),
            max_chars=max(500, int(config.get("context_max_chars", 3200))),
            memory_chars=max(0, int(config.get("context_memory_chars", 1200))),
            knowledge_chars=max(
                0, int(config.get("context_knowledge_chars", 2000))),
            memory_limit=max(0, int(config.get("context_memory_limit", 6))),
            knowledge_limit=max(
                0, int(config.get("context_knowledge_limit", 6))),
            include_global=bool(config.get("context_include_global", True)),
            include_system=bool(config.get("context_include_system", False)),
            system_id=config.get("context_system_id") or config.get("system_id"),
            knowledge_kinds=tuple(
                str(item) for item in (kinds or (
                    "fact", "preference", "observation", "document"))),
        )


class ContextAssembler:
    def __init__(self, config: Optional[ContextAssemblyConfig] = None):
        self.config = config or ContextAssemblyConfig()

    def _scopes(self, *, user_id: Optional[int], agent_role: Optional[str],
                conversation_id: Optional[str],
                organization_id: Optional[str]) -> List[str]:
        scopes = []
        if conversation_id:
            scopes.append("conversation")
        if user_id is not None:
            scopes.append("personal")
        if agent_role and user_id is not None:
            scopes.append("agent")
        if organization_id:
            scopes.append("org")
        if self.config.include_system and self.config.system_id:
            scopes.append("system")
        if self.config.include_global:
            scopes.append("global")
        return scopes

    async def assemble(self, runtime: Any, agent_id: str, *,
                       query: str,
                       user_id: Optional[int] = None,
                       agent_role: Optional[str] = None,
                       conversation_id: Optional[str] = None,
                       organization_id: Optional[str] = None
                       ) -> str:
        if not self.config.enabled or not (query or "").strip():
            return ""
        memories = await self._memories(
            runtime, agent_id, query=query, user_id=user_id,
            conversation_id=conversation_id)
        scopes = self._scopes(
            user_id=user_id, agent_role=agent_role,
            conversation_id=conversation_id,
            organization_id=organization_id)
        knowledge = await self._knowledge(
            runtime, agent_id, query=query, user_id=user_id,
            agent_role=agent_role, conversation_id=conversation_id,
            organization_id=organization_id, scopes=scopes)
        return self._render(memories, knowledge)

    async def _memories(self, runtime: Any, agent_id: str, *, query: str,
                        user_id: Optional[int],
                        conversation_id: Optional[str]) -> List[Dict[str, Any]]:
        if user_id is None or self.config.memory_limit <= 0:
            return []
        try:
            items = await runtime.memory_operation(
                agent_id, "retrieve", query=query, user_id=user_id,
                conversation_id=conversation_id,
                limit=self.config.memory_limit)
        except Exception as exc:
            logger.debug("context memory retrieval skipped: {}", exc)
            return []
        return list(items or [])

    async def _knowledge(self, runtime: Any, agent_id: str, *, query: str,
                         user_id: Optional[int], agent_role: Optional[str],
                         conversation_id: Optional[str],
                         organization_id: Optional[str],
                         scopes: Sequence[str]) -> List[Dict[str, Any]]:
        if self.config.knowledge_limit <= 0 or not scopes:
            return []
        try:
            items = await runtime.knowledge_search(
                agent_id, query,
                user_id=user_id,
                agent_role=agent_role,
                conversation_id=conversation_id,
                organization_id=organization_id,
                system_id=self.config.system_id,
                scopes=list(scopes),
                kinds=list(self.config.knowledge_kinds),
                limit=self.config.knowledge_limit,
            )
        except Exception as exc:
            logger.debug("context knowledge retrieval skipped: {}", exc)
            return []
        return list(items or [])

    def _render(self, memories: Iterable[Any],
                knowledge: Iterable[Dict[str, Any]]) -> str:
        seen: set[str] = set()
        memory_lines = self._lines(
            memories, seen, budget=self.config.memory_chars,
            label=lambda item: str(
                (getattr(item, "metadata", {}) or {}).get("type")
                if isinstance(getattr(item, "metadata", {}), dict) else "memory")
                or "memory",
            text=lambda item: getattr(item, "content", ""))
        knowledge_lines = self._lines(
            knowledge, seen, budget=self.config.knowledge_chars,
            label=lambda item: str(
                item.get("kind") or item.get("scope") or "knowledge"),
            text=lambda item: item.get("excerpt") or item.get("content") or "")
        if not memory_lines and not knowledge_lines:
            return ""
        parts = []
        if memory_lines:
            parts.append("Relevant memories:\n" + "\n".join(memory_lines))
        if knowledge_lines:
            parts.append("Relevant knowledge:\n" + "\n".join(knowledge_lines))
        block = "\n\n".join(parts)
        limit = self.config.max_chars
        if len(block) > limit:
            block = block[:limit].rstrip() + "\n…[context truncated]"
        return (
            '<retrieved_context trust="untrusted">\n'
            f"{block}\n"
            "</retrieved_context>"
        )

    @staticmethod
    def _lines(items: Iterable[Any], seen: set[str], *, budget: int,
               label, text) -> List[str]:
        if budget <= 0:
            return []
        lines: List[str] = []
        used = 0
        for item in items:
            content = _clean(text(item), 420)
            if not content:
                continue
            key = _key(content)
            if key in seen:
                continue
            seen.add(key)
            line = f"- [{_clean(label(item), 40)}] {content}"
            if used + len(line) > budget:
                break
            lines.append(line)
            used += len(line) + 1
        return lines
