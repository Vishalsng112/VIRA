"""Knowledge, memory and document HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vira_server.api.dependencies import current_user_dependency
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.knowledge.contracts import (
    DocumentCreateRequest,
    DocumentFileRequest,
    DocumentRef,
    EmbeddingImportRequest,
    KnowledgeCorrectRequest,
    KnowledgeCreateRequest,
    KnowledgeFeedbackRequest,
    KnowledgeItem,
    KnowledgePromoteRequest,
    KnowledgeQuery,
    KnowledgeResult,
    KnowledgeRevision,
    KnowledgeSearchRequest,
    MemoryCreateRequest,
    MemoryItem,
)
from vira_server.knowledge.service import KnowledgeService


def build_knowledge_router(
    identity: IdentityService,
    knowledge: KnowledgeService,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    @router.post("/knowledge/search", response_model=list[KnowledgeResult])
    def search(
        body: KnowledgeSearchRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> list[KnowledgeResult]:
        return knowledge.search(KnowledgeQuery(
            text=body.text,
            scopes=body.scopes,
            user_id=user.user_id,
            organization_id=body.organization_id,
            limit=body.limit,
            kinds=body.kinds,
        ))

    @router.post("/knowledge/write", response_model=KnowledgeItem)
    def write(
        body: KnowledgeCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> KnowledgeItem:
        return knowledge.write(body, user.user_id)

    @router.get("/knowledge/items", response_model=list[KnowledgeItem])
    def list_items(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[KnowledgeItem]:
        return knowledge.list_items(user.user_id, limit)

    @router.delete("/knowledge/items/{item_id}")
    def deprecate(
        item_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deprecated": knowledge.deprecate(item_id, user.user_id)}

    @router.get("/knowledge/items/{item_id}/revisions", response_model=list[KnowledgeRevision])
    def revisions(
        item_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[KnowledgeRevision]:
        return knowledge.revisions(item_id, user.user_id)

    @router.post("/knowledge/items/{item_id}/correct", response_model=KnowledgeItem | None)
    def correct(
        item_id: str,
        body: KnowledgeCorrectRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> KnowledgeItem | None:
        return knowledge.correct(item_id, body, user.user_id)

    @router.post("/knowledge/items/{item_id}/rollback/{version}", response_model=KnowledgeItem | None)
    def rollback(
        item_id: str,
        version: int,
        user: UserPrincipal = Depends(current_user),
    ) -> KnowledgeItem | None:
        return knowledge.rollback(item_id, version, user.user_id)

    @router.post("/knowledge/items/{item_id}/feedback")
    def feedback(
        item_id: str,
        body: KnowledgeFeedbackRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"recorded": knowledge.record_feedback(item_id, body, user.user_id)}

    @router.post("/knowledge/items/{item_id}/promote")
    def promote(
        item_id: str,
        body: KnowledgePromoteRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"promoted": knowledge.promote(item_id, body, user.user_id)}

    @router.post("/knowledge/items/{item_id}/supersede")
    def supersede(
        item_id: str,
        replacement_id: str = Query(...),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"superseded": knowledge.supersede(item_id, replacement_id, user.user_id)}

    @router.get("/knowledge/health")
    def health(user: UserPrincipal = Depends(current_user)) -> dict:
        return knowledge.health()

    @router.get("/knowledge/embeddings/export")
    def export_embeddings(user: UserPrincipal = Depends(current_user)) -> dict:
        return knowledge.export_embeddings()

    @router.post("/knowledge/embeddings/import")
    def import_embeddings(
        body: EmbeddingImportRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, int]:
        return knowledge.import_embeddings(body.vectors, replace=body.replace)

    @router.post("/memories/compact")
    def compact_memory(
        keep: int = Query(default=50, ge=1, le=10000),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, int]:
        return knowledge.consolidate_memory(user.user_id, keep)

    @router.get("/memories/summary")
    def summarize_memory(
        conversation_id: str = Query(default=""),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, str]:
        return {
            "summary": knowledge.summarize_memory(user.user_id, conversation_id)
        }

    @router.post("/rag/reindex")
    def reindex(user: UserPrincipal = Depends(current_user)) -> dict[str, int]:
        return knowledge.reindex_documents()

    @router.post("/memories")
    def store_memory(
        body: MemoryCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, str]:
        return {"memory_id": knowledge.store_memory(body, user.user_id)}

    @router.get("/memories", response_model=list[MemoryItem])
    def list_memory(
        query: str = Query(default=""),
        limit: int = Query(default=50, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[MemoryItem]:
        if query:
            return knowledge.retrieve_memory(query, user.user_id, limit)
        return knowledge.list_memory(user.user_id, limit)

    @router.post("/rag/documents", response_model=DocumentRef)
    def ingest_document(
        body: DocumentCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> DocumentRef:
        return knowledge.ingest_document(body, user.user_id)

    @router.post("/rag/documents/file", response_model=DocumentRef)
    def ingest_document_file(
        body: DocumentFileRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> DocumentRef:
        return knowledge.ingest_document_file(body, user.user_id)

    @router.get("/rag/documents", response_model=list[DocumentRef])
    def list_documents(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[DocumentRef]:
        return knowledge.list_documents(user.user_id, limit)

    @router.delete("/rag/documents/{document_id}")
    def delete_document(
        document_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": knowledge.delete_document(document_id, user.user_id)}

    return router
