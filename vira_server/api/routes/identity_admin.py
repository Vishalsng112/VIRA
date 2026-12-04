"""Identity administration, organization, family and account routes."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends

from vira_server.api.account import AccountService
from vira_server.api.dependencies import current_user_dependency
from vira_server.identity.contracts import (
    AuditEntry,
    Household,
    HouseholdCreateRequest,
    HouseholdMember,
    HouseholdMemberRequest,
    Notebook,
    NotebookCreateRequest,
    Organization,
    OrganizationCreateRequest,
    OrganizationMember,
    OrganizationMemberRequest,
    PasswordResetRequest,
    RecoveryCodeResponse,
    User,
    UserCreateRequest,
    UserPrincipal,
    UserUpdateRequest,
)
from vira_server.identity.service import IdentityService


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return slug or "team"


def build_identity_admin_router(
    identity: IdentityService,
    account: AccountService,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    @router.get("/admin/users", response_model=list[User])
    def list_users(user: UserPrincipal = Depends(current_user)) -> list[User]:
        return identity.list_users(user)

    @router.post("/admin/users", response_model=User)
    def create_user(
        body: UserCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> User:
        return identity.admin_create_user(user, body.username, body.password, body.role)

    @router.get("/admin/users/{public_id}", response_model=User)
    def get_user(
        public_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> User:
        return identity.get_user(user, public_id)

    @router.patch("/admin/users/{public_id}", response_model=User)
    def update_user(
        public_id: str,
        body: UserUpdateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> User:
        return identity.update_user(user, public_id, body.role, body.status)

    @router.delete("/admin/users/{public_id}")
    def delete_user(
        public_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": identity.delete_user(user, public_id)}

    @router.post("/admin/users/{public_id}/recovery-code", response_model=RecoveryCodeResponse)
    def issue_recovery_code(
        public_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> RecoveryCodeResponse:
        return RecoveryCodeResponse(
            recovery_code=identity.issue_recovery_code(user, public_id)
        )

    @router.get("/admin/audit", response_model=list[AuditEntry])
    def list_audit(
        limit: int = 100,
        user: UserPrincipal = Depends(current_user),
    ) -> list[AuditEntry]:
        return identity.list_audit(user, limit)

    @router.get("/admin/audit/export", response_model=list[AuditEntry])
    def export_audit(
        user: UserPrincipal = Depends(current_user),
    ) -> list[AuditEntry]:
        return identity.list_audit(user, 10000)

    @router.post("/organizations", response_model=Organization)
    def create_organization(
        body: OrganizationCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Organization:
        return identity.create_organization(
            user,
            body.name,
            body.slug or _slug(body.name),
        )

    @router.get("/organizations", response_model=list[Organization])
    def list_organizations(
        user: UserPrincipal = Depends(current_user),
    ) -> list[Organization]:
        return identity.list_organizations(user)

    @router.post("/organizations/{organization_id}/members", response_model=OrganizationMember)
    def add_organization_member(
        organization_id: str,
        body: OrganizationMemberRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> OrganizationMember:
        return identity.add_organization_member(
            user, organization_id, body.user_id, body.role
        )

    @router.get("/organizations/{organization_id}/members", response_model=list[OrganizationMember])
    def list_organization_members(
        organization_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[OrganizationMember]:
        return identity.list_organization_members(user, organization_id)

    @router.delete("/organizations/{organization_id}/members/{user_id}")
    def remove_organization_member(
        organization_id: str,
        user_id: int,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"removed": identity.remove_organization_member(
            user, organization_id, user_id
        )}

    @router.post("/family/households", response_model=Household)
    def create_household(
        body: HouseholdCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Household:
        return identity.create_household(user, body.name)

    @router.get("/family/households", response_model=list[Household])
    def list_households(
        user: UserPrincipal = Depends(current_user),
    ) -> list[Household]:
        return identity.list_households(user)

    @router.post("/family/households/{household_id}/members", response_model=HouseholdMember)
    def add_household_member(
        household_id: str,
        body: HouseholdMemberRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> HouseholdMember:
        return identity.add_household_member(
            user, household_id, body.user_id, body.role
        )

    @router.get("/family/households/{household_id}/members", response_model=list[HouseholdMember])
    def list_household_members(
        household_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[HouseholdMember]:
        return identity.list_household_members(user, household_id)

    @router.post("/family/households/{household_id}/notebooks", response_model=Notebook)
    def create_notebook(
        household_id: str,
        body: NotebookCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Notebook:
        return identity.create_notebook(user, household_id, body.title)

    @router.get("/family/households/{household_id}/notebooks", response_model=list[Notebook])
    def list_notebooks(
        household_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[Notebook]:
        return identity.list_notebooks(user, household_id)

    @router.get("/account/export")
    def export_account(user: UserPrincipal = Depends(current_user)) -> dict:
        return account.export(user)

    @router.delete("/account")
    def delete_account(user: UserPrincipal = Depends(current_user)) -> dict[str, int]:
        return account.delete(user)

    return router
