"""Policy, grant and approval HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import Authorization, ForbiddenError, NotFoundError
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.security.contracts import (
    Approval,
    ApprovalCreateRequest,
    Grant,
    GrantCreateRequest,
    PolicyCheckRequest,
    PolicyRequest,
    PolicyRule,
)
from vira_server.security.service import SecurityService
from vira_server.security.store import principal_id


def build_security_router(
    identity: IdentityService,
    security: SecurityService,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    @router.post("/policy/check", response_model=Authorization)
    def check_policy(
        body: PolicyCheckRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Authorization:
        request = PolicyRequest(
            principal=user,
            action=body.action,
            capability=body.capability,
            resource=body.resource,
            context=body.context,
        )
        return security.authorize(request)

    @router.get("/grants", response_model=list[Grant])
    def list_grants(user: UserPrincipal = Depends(current_user)) -> list[Grant]:
        return security.list_grants(principal_id(user))

    @router.post("/approvals", response_model=Approval)
    def request_approval(
        body: ApprovalCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Approval:
        request = PolicyRequest(
            principal=user,
            action=body.action,
            capability=body.capability,
            resource=body.resource,
        )
        return security.request_approval(request)

    @router.post("/grants", response_model=Grant)
    def create_grant(
        body: GrantCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Grant:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        return security.add_grant(
            principal_id(user),
            body.capability,
            body.resource_pattern,
            ttl_seconds=body.ttl_seconds,
            delegate=body.delegate,
        )

    @router.delete("/grants/{grant_id}")
    def revoke_grant(
        grant_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"revoked": security.revoke_grant(grant_id, principal_id(user))}

    @router.get("/approvals", response_model=list[Approval])
    def list_approvals(
        status: str | None = Query(default=None),
        run_id: str | None = Query(default=None),
        user: UserPrincipal = Depends(current_user),
    ) -> list[Approval]:
        items = security.list_approvals(principal_id(user))
        if status:
            items = [item for item in items if item.status == status]
        return items

    @router.post("/approvals/{approval_id}")
    def decide_approval(
        approval_id: str,
        body: dict,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        approved = bool(body.get("approved"))
        changed = (
            security.approve(approval_id)
            if approved else security.deny(approval_id)
        )
        return {
            "approval_id": approval_id,
            "approved": approved,
            "updated": changed,
        }

    @router.get("/approvals/{approval_id}", response_model=Approval)
    def get_approval(
        approval_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Approval:
        approval = security.get_approval(approval_id)
        if approval is None:
            raise NotFoundError("approval not found")
        if approval.principal_id != principal_id(user) and not user.is_admin:
            raise ForbiddenError("approval belongs to another principal")
        return approval

    @router.post("/approvals/{approval_id}/deny")
    def deny(
        approval_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        return {"denied": security.deny(approval_id)}

    @router.get("/policy/rules", response_model=list[PolicyRule])
    def list_rules(user: UserPrincipal = Depends(current_user)) -> list[PolicyRule]:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        return security.list_rules()

    @router.post("/policy/rules", response_model=PolicyRule)
    def add_rule(
        body: PolicyRule,
        user: UserPrincipal = Depends(current_user),
    ) -> PolicyRule:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        security.add_rule(body)
        return body

    @router.delete("/policy/rules/{rule_id}")
    def delete_rule(
        rule_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        return {"deleted": security.delete_rule(rule_id)}

    @router.post("/approvals/{approval_id}/approve")
    def approve(
        approval_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        return {"approved": security.approve(approval_id)}

    return router
