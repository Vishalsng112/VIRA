"""Knowledge search and write tools."""

from __future__ import annotations

from vira_server.knowledge.contracts import (
    KnowledgeCreateRequest,
    KnowledgeItem,
    KnowledgeKind,
    KnowledgeQuery,
    KnowledgeResult,
    KnowledgeScope,
)
from vira_server.core.contracts import StrictModel
from vira_server.tools.contracts import ToolContext, ToolMetadata, ToolPackManifest
from vira_server.tools.packs.context import PackServices, require_user
from vira_server.tools.tool import BaseTool


class SearchInput(StrictModel):
    text: str
    limit: int = 8
    scopes: tuple[KnowledgeScope, ...] = (KnowledgeScope.PERSONAL, KnowledgeScope.ORGANIZATION)
    kinds: tuple[KnowledgeKind, ...] = ()


class SearchOutput(StrictModel):
    results: list[KnowledgeResult]


class SearchTool(BaseTool[SearchInput, SearchOutput]):
    metadata = ToolMetadata(
        name="knowledge.search",
        title="Search knowledge",
        description="Search stored knowledge, memories and documents.",
        when_to_use="Use when prior facts or user preferences are relevant.",
        capabilities=("knowledge.read",),
    )
    input_model = SearchInput
    output_model = SearchOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: SearchInput, context: ToolContext) -> SearchOutput:
        results = self.services.knowledge.search(KnowledgeQuery(
            text=value.text,
            scopes=value.scopes,
            user_id=require_user(context),
            organization_id=context.organization_id,
            is_admin=bool(getattr(context.principal, "is_admin", False)),
            limit=value.limit,
            kinds=value.kinds,
        ))
        return SearchOutput(results=results)


class WriteInput(StrictModel):
    content: str
    scope: KnowledgeScope = KnowledgeScope.PERSONAL
    kind: KnowledgeKind = KnowledgeKind.NOTE


class WriteOutput(StrictModel):
    item: KnowledgeItem


class WriteTool(BaseTool[WriteInput, WriteOutput]):
    metadata = ToolMetadata(
        name="knowledge.write",
        title="Write knowledge",
        description="Store a fact, preference, decision or lesson.",
        when_to_use="Use when durable information should be remembered.",
        capabilities=("knowledge.write",),
        actions=("write",),
    )
    input_model = WriteInput
    output_model = WriteOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: WriteInput, context: ToolContext) -> WriteOutput:
        item = self.services.knowledge.write(
            KnowledgeCreateRequest(
                content=value.content,
                scope=value.scope,
                kind=value.kind,
            ),
            require_user(context),
            context.organization_id,
            is_admin=bool(getattr(context.principal, "is_admin", False)),
        )
        return WriteOutput(item=item)


def tools(services: PackServices):
    return (SearchTool(services), WriteTool(services))


MANIFEST = ToolPackManifest(
    pack_id="knowledge",
    title="Knowledge",
    description="Search and store scoped knowledge.",
    tools=("knowledge.search", "knowledge.write"),
    read_only_tools=("knowledge.search",),
)
