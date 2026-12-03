"""Knowledge search and write tools.

Search merges durable knowledge, uploaded documents and episodic memory in one
ranked result list. The former `vira.knowledge_search` and `vira.rag_search`
tools are replaced by `knowledge.search`.
"""
from __future__ import annotations

from typing import Optional

from pydantic import Field

from vira.tools.packs.outputs import JsonOutput
from vira.tools.core.contract import (
    BaseTool,
    StrictModel,
    ToolContext,
    ToolError,
    ToolPermission,
    ToolSideEffects,
)


class KnowledgeSearchInput(StrictModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=8, ge=1, le=30)
    scopes: Optional[list[str]] = None
    kinds: Optional[list[str]] = None
    agent_role: Optional[str] = None
    include_documents: bool = True
    include_memories: bool = True


class KnowledgeWriteInput(StrictModel):
    content: str = Field(min_length=1, max_length=20000)
    kind: str = "fact"
    scope: Optional[str] = None
    requested_by_user: bool = False
    agent_role: Optional[str] = None
    summary: Optional[str] = None
    confidence: float = 0.5
    importance: float = 0.0
    tags: Optional[list[str]] = None


class KnowledgeSearchTool(BaseTool):
    namespace = "knowledge"
    name = "search"
    title = "Search knowledge and documents"
    description = (
        "Search saved knowledge, uploaded documents and episodic memory in one "
        "ranked result list."
    )
    when_to_use = (
        "Use for saved notes, prior decisions, documents, PDFs or remembered "
        "facts."
    )
    when_not_to_use = "Do not use for live web facts; use web.research."
    category = "knowledge"
    tags = (
        "knowledge", "rag", "documents", "notes", "memory", "search",
        "pdf", "files",
    )
    aliases = (
        "knowledge_search", "rag_search", "search_knowledge",
        "search_documents", "decision", "decide", "prior", "remember",
        "saved",
    )
    side_effects = ToolSideEffects.read
    permissions = ToolPermission(actions=["read"])
    capabilities = ("knowledge.read",)
    environment = "knowledge"
    resource_kind = "knowledge"
    risk = "low"
    idempotent = True
    input_model = KnowledgeSearchInput
    output_model = JsonOutput

    async def run(self, params: KnowledgeSearchInput,
                  context: ToolContext) -> JsonOutput:
        if not context.user_id:
            raise ToolError(
                "auth_required", "An authenticated VIRA user is required.")
        try:
            from vira.knowledge import service as knowledge_service

            results = await knowledge_service.search(
                params.query,
                user_id=context.user_id,
                agent_role=params.agent_role,
                agent_id=context.agent_id,
                conversation_id=context.conversation_id,
                organization_id=context.organization_id,
                scopes=params.scopes,
                limit=params.limit,
                kinds=params.kinds,
                include_documents=params.include_documents,
                include_memories=params.include_memories,
            )
        except Exception as exc:  # noqa: BLE001 - tool boundary
            raise ToolError("knowledge_search_failed", str(exc)) from exc
        items = [{
            "id": item.get("id"),
            "origin": item.get("_origin"),
            "scope": item.get("scope"),
            "status": item.get("status"),
            "kind": item.get("kind"),
            "title": item.get("title"),
            "content": item.get("excerpt") or item.get("content"),
            "score": item.get("score"),
            "confidence": item.get("confidence"),
            "source": item.get("source"),
        } for item in results]
        return JsonOutput(payload={"results": items})


class KnowledgeWriteTool(BaseTool):
    namespace = "knowledge"
    name = "write"
    title = "Remember knowledge"
    description = "Persist a fact, decision or note in VIRA's scoped knowledge base."
    when_to_use = (
        "Use when the user explicitly asks you to remember something, or when a "
        "durable decision should be available later."
    )
    when_not_to_use = "Do not use for transient conversation details or guesses."
    category = "knowledge"
    tags = ("knowledge", "memory", "remember", "notes", "write")
    aliases = ("knowledge_write", "remember", "save")
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("knowledge.write",)
    environment = "knowledge"
    resource_kind = "knowledge"
    risk = "medium"
    idempotent = False
    input_model = KnowledgeWriteInput
    output_model = JsonOutput

    async def run(self, params: KnowledgeWriteInput,
                  context: ToolContext) -> JsonOutput:
        if not context.user_id:
            raise ToolError(
                "auth_required", "An authenticated VIRA user is required.")
        try:
            from vira.knowledge import service as knowledge_service

            item = await knowledge_service.write(
                params.content,
                user_id=context.user_id,
                kind=params.kind,
                scope=params.scope,
                requested_by_user=params.requested_by_user,
                agent_role=params.agent_role,
                agent_id=context.agent_id,
                conversation_id=context.conversation_id,
                summary=params.summary,
                confidence=params.confidence,
                importance=params.importance,
                tags=params.tags or [],
                organization_id=context.organization_id,
            )
        except Exception as exc:  # noqa: BLE001 - tool boundary
            raise ToolError("knowledge_write_failed", str(exc)) from exc
        payload = item if isinstance(item, dict) else {"result": item}
        return JsonOutput(payload=payload)


TOOLS = [KnowledgeSearchTool, KnowledgeWriteTool]
