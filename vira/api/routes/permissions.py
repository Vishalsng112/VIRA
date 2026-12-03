"""Scoped permission grant listing and revocation."""
from fastapi import APIRouter, Depends, HTTPException

from vira.identity.auth import database
from vira.identity.ports import UserPrincipal
from vira.security import grants


def build_permission_router(user_dep) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/permissions")
    async def list_permissions(all: bool = False,
                               include_revoked: bool = False,
                               limit: int = 200,
                               user: UserPrincipal = Depends(user_dep)):
        grants.expire_grants()
        show_all = bool(all and user.is_admin)
        rows = grants.list_grants(
            principal_id=None if show_all else user.user_id,
            include_revoked=include_revoked,
            limit=limit,
        )
        return {"grants": rows}

    @router.delete("/permissions/{grant_id}")
    async def revoke_permission(grant_id: str,
                                user: UserPrincipal = Depends(user_dep)):
        grant = grants.get_grant(grant_id)
        if grant is None:
            raise HTTPException(status_code=404, detail="Grant not found")
        if not user.is_admin and int(grant["principal_id"]) != user.user_id:
            raise HTTPException(status_code=404, detail="Grant not found")
        if not grants.revoke_grant(grant_id):
            raise HTTPException(status_code=409, detail="Grant is already revoked")
        database.record_auth_audit(
            "permission", "grant.revoke", True, user_id=user.user_id,
            resource=grant.get("resource_pattern"),
            details=(f"grant={grant_id} capability={grant.get('capability')} "
                     f"action={grant.get('action')} "
                     f"scope={grant.get('temporal_scope')}"),
            target=grant.get("scope_id"),
        )
        return {"revoked": True, "grant_id": grant_id}

    return router
