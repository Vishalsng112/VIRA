"""RAG service component (first SDK service slice)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from vira.core.component import ComponentContext
from vira.sdk import Capability, Manifest, ServiceComponent
from vira.knowledge.rag import service


class RagService(ServiceComponent):
    manifest = Manifest(
        id="service.rag",
        kind="service",
        version="1.0.0",
        provides=(Capability("rag", version=1, kind="port"),),
        permissions=("rag.read", "rag.write"),
    )

    async def start(self, ctx: ComponentContext) -> None:
        await super().start(ctx)
        ctx.services.provide("rag", self, version=1,
                             owner=ctx.component_id)

    async def ingest(self, user_id: int, title: str, content: str,
                     source: str = "manual",
                     metadata: Optional[Dict[str, Any]] = None,
                     organization_id: Optional[str] = None) -> Dict[str, Any]:
        return await service.ingest(
            user_id, title, content, source, metadata, organization_id)

    def list_documents(self, user_id: int, limit: int = 100,
                       organization_id: Optional[str] = None
                       ) -> List[Dict[str, Any]]:
        return service.list_documents(user_id, limit, organization_id)

    def delete_document(self, user_id: int, document_id: str,
                        organization_id: Optional[str] = None) -> bool:
        return service.delete_document(
            user_id, document_id, organization_id)

    async def search(self, user_id: int, query: str, limit: int = 8,
                     document_id: Optional[str] = None,
                     organization_id: Optional[str] = None
                     ) -> List[Dict[str, Any]]:
        return await service.search(
            user_id, query, limit, document_id, organization_id)


def rag_component() -> RagService:
    return RagService()
