"""Scoped knowledge base API.

This is the human-facing counterpart of the ``knowledge.search`` /
``knowledge.write`` agent tools.  Both go through ``vira.knowledge.service`` so
scoping and promotion policy stay in one place.
"""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel

from vira.core import errors
from vira.identity.ports import UserPrincipal
from vira.operations.jobs import queue as jobs
from vira.knowledge import consolidation, events, policy, service
from vira.operations import observability
from vira.knowledge.memory.reindex import inventory as embedding_inventory
from vira.operations.maintenance.embedding_backup import audit_live as embedding_audit
from vira.identity.organizations import service as org_service


class KnowledgeWriteRequest(BaseModel):
    content: str
    kind: str = "fact"
    scope: Optional[str] = None
    system_id: Optional[str] = None
    requested_by_user: bool = True
    agent_role: Optional[str] = None
    summary: Optional[str] = None
    confidence: float = 0.5
    importance: float = 0.0
    tags: List[str] = []


class KnowledgePromoteRequest(BaseModel):
    target_scope: str = "global"
    system_id: Optional[str] = None
    force: bool = False


class KnowledgeFeedbackRequest(BaseModel):
    useful: bool = True
    muted: bool = False
    note: Optional[str] = None


class ReindexRequest(BaseModel):
    scope: str = "all"
    batch_size: int = 100
    limit: Optional[int] = None


class ConsolidationRequest(BaseModel):
    target_scope: str = "global"
    system_id: Optional[str] = None
    min_confidence: float = 0.7
    min_confirmations: int = 2
    scan_limit: int = 500
    promote: bool = True


class KnowledgeCorrectRequest(BaseModel):
    content: str
    summary: Optional[str] = None
    tags: Optional[List[str]] = None
    kind: Optional[str] = None


def build_knowledge_router(user_dep) -> APIRouter:
    router = APIRouter(prefix="/api/v1/knowledge")

    @router.post("/items", status_code=201)
    async def write_item(
        body: KnowledgeWriteRequest,
        organization_id: Optional[str] = Header(None, alias="X-Organization-ID"),
        user: UserPrincipal = Depends(user_dep),
    ):
        if not body.content.strip():
            raise errors.ValidationFailed("content is required")
        org_service.require_member(organization_id, user.user_id)
        try:
            return await service.write(
                body.content,
                user_id=user.user_id,
                kind=body.kind,
                scope=body.scope,
                requested_by_user=body.requested_by_user,
                agent_role=body.agent_role,
                organization_id=organization_id,
                summary=body.summary,
                confidence=body.confidence,
                importance=body.importance,
                tags=body.tags,
            )
        except (ValueError, PermissionError) as exc:
            raise errors.ValidationFailed(str(exc))

    @router.get("/items")
    async def list_items(
        scope: Optional[str] = None,
        limit: int = 100,
        organization_id: Optional[str] = Header(None, alias="X-Organization-ID"),
        user: UserPrincipal = Depends(user_dep),
    ):
        org_service.require_member(organization_id, user.user_id)
        if scope and scope not in policy.ALL_SCOPES:
            raise errors.ValidationFailed("unknown scope")
        return {"items": await service.list_items(
            user_id=user.user_id, organization_id=organization_id,
            scopes=list(policy.ALL_SCOPES), scope=scope, limit=limit)}

    @router.get("/search")
    async def search(
        q: str,
        limit: int = 8,
        agent_role: Optional[str] = None,
        conversation_id: Optional[str] = None,
        include_documents: bool = True,
        include_memories: bool = True,
        organization_id: Optional[str] = Header(None, alias="X-Organization-ID"),
        user: UserPrincipal = Depends(user_dep),
    ):
        if not q.strip():
            raise errors.ValidationFailed("q is required")
        org_service.require_member(organization_id, user.user_id)
        return {"results": await service.search(
            q, user_id=user.user_id, agent_role=agent_role,
            conversation_id=conversation_id, organization_id=organization_id,
            limit=limit, include_documents=include_documents,
            include_memories=include_memories)}

    @router.get("/stats")
    async def stats(
        organization_id: Optional[str] = Header(None, alias="X-Organization-ID"),
        user: UserPrincipal = Depends(user_dep),
    ):
        org_service.require_member(organization_id, user.user_id)
        return consolidation.inspect()

    @router.get("/items/{item_id}")
    async def get_item(
        item_id: str,
        organization_id: Optional[str] = Header(None, alias="X-Organization-ID"),
        user: UserPrincipal = Depends(user_dep),
    ):
        org_service.require_member(organization_id, user.user_id)
        item = await service.get_item(
            item_id, user_id=user.user_id,
            organization_id=organization_id)
        if item is None:
            raise errors.NotFound("Knowledge item not found")
        return item

    @router.get("/items/{item_id}/revisions")
    async def revisions(
        item_id: str,
        user: UserPrincipal = Depends(user_dep),
    ):
        chain = service.revisions(item_id, user_id=user.user_id)
        if not chain:
            raise errors.NotFound("Knowledge item not found")
        return {"revisions": chain}

    @router.patch("/items/{item_id}")
    async def correct_item(
        item_id: str,
        body: KnowledgeCorrectRequest,
        organization_id: Optional[str] = Header(None, alias="X-Organization-ID"),
        user: UserPrincipal = Depends(user_dep),
    ):
        if not body.content.strip():
            raise errors.ValidationFailed("content is required")
        org_service.require_member(organization_id, user.user_id)
        try:
            return await service.correct(
                item_id,
                body.content,
                user_id=user.user_id,
                summary=body.summary,
                tags=body.tags,
                kind=body.kind,
                organization_id=organization_id,
            )
        except (ValueError, PermissionError) as exc:
            raise errors.ValidationFailed(str(exc))

    @router.post("/items/{item_id}/promote", status_code=201)
    async def promote(
        item_id: str,
        body: KnowledgePromoteRequest,
        organization_id: Optional[str] = Header(None, alias="X-Organization-ID"),
        user: UserPrincipal = Depends(user_dep),
    ):
        org_service.require_member(organization_id, user.user_id)
        if body.target_scope in ("global", "system") and not user.is_admin:
            raise errors.Forbidden(
                "only admins may promote to global or system knowledge")
        if body.target_scope == "system" and not body.system_id:
            raise errors.ValidationFailed("system_id is required for system scope")
        try:
            return await service.promote(
                item_id, target_scope=body.target_scope,
                actor=user.username, organization_id=organization_id,
                system_id=body.system_id,
                force=bool(body.force and user.is_admin))
        except (ValueError, PermissionError) as exc:
            raise errors.ValidationFailed(str(exc))

    @router.post("/items/{item_id}/feedback")
    async def item_feedback(
        item_id: str,
        body: KnowledgeFeedbackRequest,
        user: UserPrincipal = Depends(user_dep),
    ):
        changed = service.record_feedback(
            item_id, user.user_id, useful=body.useful, muted=body.muted,
            note=body.note)
        if not changed:
            raise errors.NotFound("Knowledge item not found")
        return {"ok": True}

    @router.get("/admin/system")
    async def admin_system_items(
        system_id: str,
        limit: int = 100,
        user: UserPrincipal = Depends(user_dep),
    ):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required",
                                   code="admin_required")
        return {"items": await service.list_items(
            user_id=None, scopes=["system"], system_id=system_id,
            limit=limit)}

    @router.post("/admin/system", status_code=201)
    async def admin_write_system(
        body: KnowledgeWriteRequest,
        user: UserPrincipal = Depends(user_dep),
    ):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required",
                                   code="admin_required")
        if not body.system_id:
            raise errors.ValidationFailed("system_id is required")
        if not body.content.strip():
            raise errors.ValidationFailed("content is required")
        try:
            return await service.write(
                body.content, user_id=None, kind=body.kind, scope="system",
                system_id=body.system_id, requested_by_user=False,
                agent_role=body.agent_role, summary=body.summary,
                confidence=body.confidence, importance=body.importance,
                tags=body.tags)
        except (ValueError, PermissionError) as exc:
            raise errors.ValidationFailed(str(exc))

    @router.post("/admin/consolidate")
    async def admin_consolidate(
        body: ConsolidationRequest,
        user: UserPrincipal = Depends(user_dep),
    ):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required",
                                   code="admin_required")
        return await consolidation.consolidate(body.model_dump(exclude_none=True))

    @router.get("/admin/embedding-audit")
    async def admin_embedding_audit(
        user: UserPrincipal = Depends(user_dep),
    ):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required",
                                   code="admin_required")
        return embedding_audit()

    @router.get("/admin/embedding-inventory")
    async def admin_embedding_inventory(
        user: UserPrincipal = Depends(user_dep),
    ):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required",
                                   code="admin_required")
        return embedding_inventory()

    @router.post("/admin/reindex-embeddings", status_code=202)
    async def admin_reindex_embeddings(
        body: ReindexRequest,
        user: UserPrincipal = Depends(user_dep),
    ):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required",
                                   code="admin_required")
        if body.scope not in ("all", "memory", "knowledge"):
            raise errors.ValidationFailed("scope must be all, memory or knowledge")
        job_id = jobs.enqueue(
            "embeddings.reindex",
            body.model_dump(exclude_none=True),
            dedupe_key="embeddings:reindex",
            max_attempts=3,
        )
        return {"job_id": job_id, "queued": bool(job_id),
                "inventory": embedding_inventory()}

    @router.get("/admin/retrieval-health")
    async def admin_retrieval_health(
        user: UserPrincipal = Depends(user_dep),
    ):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required",
                                   code="admin_required")
        return await observability.retrieval_health()

    @router.get("/admin/overview")
    async def admin_overview(
        limit: int = 500,
        user: UserPrincipal = Depends(user_dep),
    ):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required",
                                   code="admin_required")
        return observability.overview(limit=limit)

    @router.get("/admin/audit")
    async def admin_audit(
        item_id: Optional[str] = None,
        limit: int = 100,
        user: UserPrincipal = Depends(user_dep),
    ):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required",
                                   code="admin_required")
        return {"events": events.list_events(item_id=item_id, limit=limit)}

    @router.delete("/items/{item_id}", status_code=204)
    async def delete_item(
        item_id: str,
        user: UserPrincipal = Depends(user_dep),
    ):
        deleted = await service.delete_item(
            item_id, user_id=user.user_id, admin=user.is_admin)
        if not deleted:
            raise errors.NotFound("Knowledge item not found")
        return Response(status_code=204)

    return router
