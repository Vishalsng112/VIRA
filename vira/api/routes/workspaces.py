"""Shared workspace API.

Workspaces are directories users can open on the host.  Agents attach their
sandboxes to them, so several agents can work on the same project.
"""
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from vira.core import errors
from vira.identity.ports import UserPrincipal
from vira.execution.workspace import get_service


class WorkspaceCreateRequest(BaseModel):
    name: str
    path: Optional[str] = None
    execution_mode: Optional[str] = None


class WorkspaceUpdateRequest(BaseModel):
    name: Optional[str] = None
    execution_mode: Optional[str] = None
    metadata: Optional[dict] = None


def build_workspace_router(user_dep) -> APIRouter:
    router = APIRouter(prefix="/api/v1/workspaces")

    @router.get("")
    async def list_workspaces(user: UserPrincipal = Depends(user_dep)):
        return {"workspaces": get_service().list(user.user_id)}

    @router.post("", status_code=201)
    async def create_workspace(body: WorkspaceCreateRequest,
                               user: UserPrincipal = Depends(user_dep)):
        if body.execution_mode and body.execution_mode not in ("bubblewrap", "host"):
            raise errors.ValidationFailed("execution_mode must be bubblewrap or host")
        try:
            return get_service().resolve(
                body.path or body.name, user.user_id,
                execution_mode=body.execution_mode)
        except (ValueError, PermissionError) as exc:
            raise errors.ValidationFailed(str(exc))

    @router.get("/{workspace_id}")
    async def get_workspace(workspace_id: str,
                            user: UserPrincipal = Depends(user_dep)):
        try:
            return get_service().get(workspace_id, user.user_id)
        except (ValueError, PermissionError) as exc:
            raise errors.ValidationFailed(str(exc))

    @router.patch("/{workspace_id}")
    async def update_workspace(workspace_id: str, body: WorkspaceUpdateRequest,
                               user: UserPrincipal = Depends(user_dep)):
        if not body.model_fields_set:
            raise errors.ValidationFailed("PATCH body must contain a field")
        if ("execution_mode" in body.model_fields_set
                and body.execution_mode not in ("bubblewrap", "host")):
            raise errors.ValidationFailed("execution_mode must be bubblewrap or host")
        try:
            return get_service().update(
                workspace_id, user.user_id,
                **body.model_dump(exclude_unset=True))
        except (ValueError, PermissionError) as exc:
            raise errors.ValidationFailed(str(exc))

    return router
