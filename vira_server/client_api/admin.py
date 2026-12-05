"""Administrator-only routes for the client application."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import ForbiddenError
from vira_server.client_api.contracts import Page
from vira_server.client_api.pagination import paginate
from vira_server.identity.contracts import (
    AuditEntry,
    Organization,
    User,
    UserCreateRequest,
    UserPrincipal,
    UserUpdateRequest,
)
from vira_server.identity.service import IdentityService
from vira_server.knowledge.service import KnowledgeService
from vira_server.operations.contracts import Job
from vira_server.operations.service import JobService


def build_admin_router(
    identity: IdentityService,
    knowledge: KnowledgeService,
    jobs: JobService,
    health_report,
) -> APIRouter:
    router = APIRouter(prefix="/admin/v1")
    current_user = current_user_dependency(identity)

    def admin(user: UserPrincipal) -> None:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")

    @router.get("/users", response_model=Page[User])
    def list_users(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[User]:
        admin(user)
        window, next_cursor = paginate(identity.list_users(user), cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post("/users", response_model=User)
    def create_user(
        body: UserCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> User:
        return identity.admin_create_user(
            user, body.username, body.password, body.role)

    @router.patch("/users/{public_id}", response_model=User)
    def update_user(
        public_id: str,
        body: UserUpdateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> User:
        return identity.update_user(user, public_id, body.role, body.status)

    @router.delete("/users/{public_id}")
    def delete_user(
        public_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": identity.delete_user(user, public_id)}

    @router.get("/organizations", response_model=Page[Organization])
    def list_organizations(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[Organization]:
        window, next_cursor = paginate(
            identity.list_organizations(user), cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.get("/audit", response_model=Page[AuditEntry])
    def list_audit(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[AuditEntry]:
        window, next_cursor = paginate(
            identity.list_audit(user, limit=1000), cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.get("/operations/health")
    def operations_health(
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        admin(user)
        return health_report().model_dump(mode="json")

    @router.get("/operations/jobs", response_model=Page[Job])
    def list_jobs(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[Job]:
        admin(user)
        window, next_cursor = paginate(jobs.list(limit=1000), cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.get("/knowledge/health")
    def knowledge_health(
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        admin(user)
        return knowledge.health()

    @router.get("/knowledge/evaluations")
    def knowledge_evaluations(
        limit: int = Query(default=20, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> list[dict]:
        admin(user)
        return knowledge.list_evaluations(is_admin=user.is_admin, limit=limit)

    @router.post("/knowledge/reindex")
    def knowledge_reindex(
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, int]:
        admin(user)
        return knowledge.reindex_documents(is_admin=user.is_admin)

    return router
