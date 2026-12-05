"""Knowledge and document routes for the client application."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, UploadFile
from starlette.concurrency import run_in_threadpool

from vira_server.api.dependencies import current_user_dependency
from vira_server.client_api.contracts import (
    DocumentSummary,
    KnowledgeCreate,
    KnowledgeFeedbackBody,
    KnowledgeItemDto,
    KnowledgePromote,
    KnowledgeUpdate,
    Page,
)
from vira_server.client_api.mapping import (
    document_summary,
    knowledge_item_dto,
    knowledge_result_dto,
)
from vira_server.client_api.pagination import paginate
from vira_server.core.contracts import ValidationError
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.knowledge.contracts import (
    DocumentFileRequest,
    KnowledgeCorrectRequest,
    KnowledgeCreateRequest,
    KnowledgeFeedbackRequest,
    KnowledgeKind,
    KnowledgePromoteRequest,
    KnowledgeQuery,
    KnowledgeRevision,
    KnowledgeScope,
)
from vira_server.knowledge.ingest import IngestionError
from vira_server.knowledge.service import KnowledgeService


def _scope(value: str, default: KnowledgeScope) -> KnowledgeScope:
    if not value:
        return default
    try:
        return KnowledgeScope(value)
    except ValueError as exc:
        raise ValidationError(f"unknown knowledge scope: {value}") from exc


def _kind(value: str, default: KnowledgeKind) -> KnowledgeKind:
    if not value:
        return default
    try:
        return KnowledgeKind(value)
    except ValueError as exc:
        raise ValidationError(f"unknown knowledge kind: {value}") from exc


def _scopes(value: str) -> tuple[KnowledgeScope, ...]:
    if not value:
        return (KnowledgeScope.PERSONAL,)
    return tuple(_scope(part.strip(), KnowledgeScope.PERSONAL) for part in value.split(","))


def _kinds(value: str) -> tuple[KnowledgeKind, ...]:
    if not value:
        return ()
    return tuple(_kind(part.strip(), KnowledgeKind.NOTE) for part in value.split(","))


def build_knowledge_router(
    identity: IdentityService,
    knowledge: KnowledgeService,
) -> APIRouter:
    router = APIRouter(prefix="/app/v1/knowledge")
    current_user = current_user_dependency(identity)

    @router.get("/search", response_model=Page[KnowledgeItemDto])
    def search(
        q: str = Query(...),
        scopes: str = Query(default=""),
        kinds: str = Query(default=""),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=20, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[KnowledgeItemDto]:
        results = knowledge.search(KnowledgeQuery(
            text=q,
            scopes=_scopes(scopes),
            user_id=user.user_id,
            is_admin=user.is_admin,
            limit=200,
            kinds=_kinds(kinds),
        ))
        items = [knowledge_result_dto(item) for item in results]
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.get("/items", response_model=Page[KnowledgeItemDto])
    def list_items(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[KnowledgeItemDto]:
        items = [
            knowledge_item_dto(item)
            for item in knowledge.list_items(user.user_id, limit=1000)
        ]
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post("/items", response_model=KnowledgeItemDto)
    def create_item(
        body: KnowledgeCreate,
        user: UserPrincipal = Depends(current_user),
    ) -> KnowledgeItemDto:
        identity.require_organization_membership(user, body.organization_id)
        item = knowledge.write(
            KnowledgeCreateRequest(
                content=body.content,
                scope=_scope(body.scope, KnowledgeScope.PERSONAL),
                kind=_kind(body.kind, KnowledgeKind.NOTE),
                organization_id=body.organization_id,
            ),
            user.user_id,
            organization_id=body.organization_id,
            is_admin=user.is_admin,
        )
        return knowledge_item_dto(item)

    @router.patch("/items/{item_id}", response_model=KnowledgeItemDto)
    def update_item(
        item_id: str,
        body: KnowledgeUpdate,
        user: UserPrincipal = Depends(current_user),
    ) -> KnowledgeItemDto:
        item = knowledge.correct(
            item_id,
            KnowledgeCorrectRequest(content=body.content, note=body.note),
            user.user_id,
            is_admin=user.is_admin,
        )
        if item is None:
            raise ValidationError("knowledge item cannot be changed")
        return knowledge_item_dto(item)

    @router.delete("/items/{item_id}")
    def deprecate_item(
        item_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deprecated": knowledge.deprecate(
            item_id, user.user_id, is_admin=user.is_admin)}

    @router.get("/items/{item_id}/revisions", response_model=Page[KnowledgeRevision])
    def list_revisions(
        item_id: str,
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[KnowledgeRevision]:
        items = knowledge.revisions(item_id, user.user_id, is_admin=user.is_admin)
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post("/items/{item_id}/rollback/{version}", response_model=KnowledgeItemDto)
    def rollback(
        item_id: str,
        version: int,
        user: UserPrincipal = Depends(current_user),
    ) -> KnowledgeItemDto:
        item = knowledge.rollback(
            item_id, version, user.user_id, is_admin=user.is_admin)
        if item is None:
            raise ValidationError("knowledge item cannot be rolled back")
        return knowledge_item_dto(item)

    @router.post("/items/{item_id}/feedback")
    def feedback(
        item_id: str,
        body: KnowledgeFeedbackBody,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"recorded": knowledge.record_feedback(
            item_id,
            KnowledgeFeedbackRequest(
                useful=body.useful, muted=body.muted, note=body.note),
            user.user_id,
            is_admin=user.is_admin,
        )}

    @router.post("/items/{item_id}/promote")
    def promote(
        item_id: str,
        body: KnowledgePromote,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        identity.require_organization_membership(user, body.organization_id)
        return {"promoted": knowledge.promote(
            item_id,
            KnowledgePromoteRequest(
                target_scope=_scope(body.target_scope, KnowledgeScope.ORGANIZATION)),
            user.user_id,
            organization_id=body.organization_id,
            is_admin=user.is_admin,
        )}

    @router.get("/documents", response_model=Page[DocumentSummary])
    def list_documents(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[DocumentSummary]:
        items = [
            document_summary(item)
            for item in knowledge.list_documents(user.user_id, limit=1000)
        ]
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post("/documents/upload", response_model=DocumentSummary)
    async def upload_document(
        file: UploadFile = File(...),
        title: str = Query(default=""),
        source: str = Query(default=""),
        organization_id: str = Query(default=""),
        user: UserPrincipal = Depends(current_user),
    ) -> DocumentSummary:
        identity.require_organization_membership(user, organization_id or None)
        limit = knowledge.max_upload_bytes()
        data = bytearray()
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > limit:
                raise IngestionError(
                    f"file exceeds the {limit} byte upload limit")
        document = await run_in_threadpool(
            knowledge.ingest_document_bytes,
            file.filename or "upload",
            bytes(data),
            user.user_id,
            title,
            source,
            organization_id or None,
        )
        return document_summary(document)

    @router.post("/documents", response_model=DocumentSummary)
    def create_document(
        body: DocumentFileRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> DocumentSummary:
        identity.require_organization_membership(user, body.organization_id)
        return document_summary(
            knowledge.ingest_document_file(body, user.user_id))

    @router.delete("/documents/{document_id}")
    def delete_document(
        document_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": knowledge.delete_document(
            document_id, user.user_id)}

    return router
