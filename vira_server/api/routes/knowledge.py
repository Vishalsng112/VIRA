"""Knowledge, memory and document HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, UploadFile
from starlette.concurrency import run_in_threadpool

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
    KnowledgeEvaluationRequest,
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
from vira_server.knowledge.ingest import IngestionError
from vira_server.knowledge.service import KnowledgeService


def build_knowledge_router(
    identity: IdentityService,
    knowledge: KnowledgeService,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    def require_organization(user: UserPrincipal, organization_id: str | None) -> None:
        identity.require_organization_membership(user, organization_id)

    @router.post("/knowledge/search", response_model=list[KnowledgeResult])
    def search(
        body: KnowledgeSearchRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> list[KnowledgeResult]:
        require_organization(user, body.organization_id)
        return knowledge.search(KnowledgeQuery(
            text=body.text,
            scopes=body.scopes,
            user_id=user.user_id,
            organization_id=body.organization_id,
            is_admin=user.is_admin,
            limit=body.limit,
            kinds=body.kinds,
        ))

    @router.post("/knowledge/write", response_model=KnowledgeItem)
    def write(
        body: KnowledgeCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> KnowledgeItem:
        require_organization(user, body.organization_id)
        return knowledge.write(
            body,
            user.user_id,
            organization_id=body.organization_id,
            is_admin=user.is_admin,
        )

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
        return {"deprecated": knowledge.deprecate(
            item_id, user.user_id, is_admin=user.is_admin)}

    @router.get("/knowledge/items/{item_id}/revisions", response_model=list[KnowledgeRevision])
    def revisions(
        item_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[KnowledgeRevision]:
        return knowledge.revisions(
            item_id, user.user_id, is_admin=user.is_admin)

    @router.get("/knowledge/items/{item_id}/events")
    def events(
        item_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        user: UserPrincipal = Depends(current_user),
    ) -> list[dict]:
        return knowledge.events(
            item_id, user.user_id, is_admin=user.is_admin, limit=limit)

    @router.post("/knowledge/items/{item_id}/correct", response_model=KnowledgeItem | None)
    def correct(
        item_id: str,
        body: KnowledgeCorrectRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> KnowledgeItem | None:
        return knowledge.correct(
            item_id, body, user.user_id, is_admin=user.is_admin)

    @router.post("/knowledge/items/{item_id}/rollback/{version}", response_model=KnowledgeItem | None)
    def rollback(
        item_id: str,
        version: int,
        user: UserPrincipal = Depends(current_user),
    ) -> KnowledgeItem | None:
        return knowledge.rollback(
            item_id, version, user.user_id, is_admin=user.is_admin)

    @router.post("/knowledge/items/{item_id}/feedback")
    def feedback(
        item_id: str,
        body: KnowledgeFeedbackRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"recorded": knowledge.record_feedback(
            item_id, body, user.user_id, is_admin=user.is_admin)}

    @router.post("/knowledge/items/{item_id}/promote")
    def promote(
        item_id: str,
        body: KnowledgePromoteRequest,
        organization_id: str = Query(default=""),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        selected = organization_id or None
        require_organization(user, selected)
        return {"promoted": knowledge.promote(
            item_id,
            body,
            user.user_id,
            organization_id=selected,
            is_admin=user.is_admin,
        )}

    @router.post("/knowledge/items/{item_id}/supersede")
    def supersede(
        item_id: str,
        replacement_id: str = Query(...),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"superseded": knowledge.supersede(
            item_id, replacement_id, user.user_id, is_admin=user.is_admin)}

    @router.get("/knowledge/admin/embedding-inventory")
    def embedding_inventory(user: UserPrincipal = Depends(current_user)) -> dict:
        return knowledge.embedding_inventory(is_admin=user.is_admin)

    @router.post("/knowledge/admin/evaluate")
    def evaluate(
        body: KnowledgeEvaluationRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        return knowledge.evaluate(body, user.user_id, is_admin=user.is_admin)

    @router.get("/knowledge/admin/evaluations")
    def evaluations(
        limit: int = Query(default=20, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> list[dict]:
        return knowledge.list_evaluations(is_admin=user.is_admin, limit=limit)

    @router.get("/knowledge/health")
    def health(user: UserPrincipal = Depends(current_user)) -> dict:
        return knowledge.health()

    @router.get("/knowledge/embeddings/export")
    def export_embeddings(user: UserPrincipal = Depends(current_user)) -> dict:
        return knowledge.export_embeddings(is_admin=user.is_admin)

    @router.post("/knowledge/embeddings/import")
    def import_embeddings(
        body: EmbeddingImportRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, int]:
        return knowledge.import_embeddings(
            body.vectors,
            replace=body.replace,
            is_admin=user.is_admin,
        )

    @router.post("/memories/compact")
    def compact_memory(
        keep: int = Query(default=50, ge=1, le=10000),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, int]:
        return knowledge.consolidate_memory(user.user_id, keep)

    @router.get("/memories/summary")
    async def summarize_memory(
        conversation_id: str = Query(default=""),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, str]:
        return {
            "summary": await knowledge.summarize_memory_async(
                user.user_id, conversation_id)
        }

    @router.post("/rag/reindex")
    def reindex(user: UserPrincipal = Depends(current_user)) -> dict[str, int]:
        return knowledge.reindex_documents(is_admin=user.is_admin)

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
        require_organization(user, body.organization_id)
        return knowledge.ingest_document(body, user.user_id)

    @router.post("/rag/documents/file", response_model=DocumentRef)
    def ingest_document_file(
        body: DocumentFileRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> DocumentRef:
        require_organization(user, body.organization_id)
        return knowledge.ingest_document_file(body, user.user_id)

    @router.post("/rag/documents/upload", response_model=DocumentRef)
    async def ingest_document_upload(
        file: UploadFile = File(...),
        title: str = Query(default=""),
        source: str = Query(default=""),
        organization_id: str = Query(default=""),
        user: UserPrincipal = Depends(current_user),
    ) -> DocumentRef:
        require_organization(user, organization_id or None)
        limit = knowledge.max_upload_bytes()
        data = bytearray()
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > limit:
                raise IngestionError(f"file exceeds the {limit} byte upload limit")
        return await run_in_threadpool(
            knowledge.ingest_document_bytes,
            file.filename or "upload",
            bytes(data),
            user.user_id,
            title,
            source,
            organization_id or None,
        )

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
