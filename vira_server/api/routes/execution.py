"""Workspace, sandbox and storage HTTP routes."""

from __future__ import annotations

import base64
import binascii
import json
from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import ValidationError
from vira_server.execution.contracts import (
    SandboxFileRequest,
    SandboxJob,
    SandboxRef,
    StorageObject,
    StoragePutRequest,
    StorageService,
    StorageUploadRequest,
    StorageUsage,
    WorkspaceCreateApiRequest,
    WorkspaceCreateRequest,
    WorkspaceFileContent,
    WorkspaceFileEntry,
    WorkspaceGrant,
    WorkspaceGrantRequest,
    WorkspaceRef,
    WorkspaceSearchResult,
    WorkspaceUsage,
)
from vira_server.execution.service import SandboxService, WorkspaceService
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService


class SandboxRunRequest(BaseModel):
    command: str


def build_execution_router(
    identity: IdentityService,
    workspaces: WorkspaceService,
    sandboxes: SandboxService,
    storage: StorageService,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    @router.post("/workspaces", response_model=WorkspaceRef)
    def create_workspace(
        body: WorkspaceCreateApiRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceRef:
        return workspaces.create(WorkspaceCreateRequest(
            user_id=user.user_id,
            name=body.name,
            organization_id=body.organization_id,
        ))

    @router.get("/workspaces", response_model=list[WorkspaceRef])
    def list_workspaces(user: UserPrincipal = Depends(current_user)) -> list[WorkspaceRef]:
        return workspaces.list_for_user(user.user_id)

    @router.get("/workspaces/{workspace_id}", response_model=WorkspaceRef)
    def get_workspace(
        workspace_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceRef:
        return workspaces.get(workspace_id, user.user_id)

    @router.post("/workspaces/{workspace_id}/grants", response_model=WorkspaceGrant)
    def create_grant(
        workspace_id: str,
        body: WorkspaceGrantRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceGrant:
        return workspaces.grant(
            workspace_id, user.user_id, body.user_id, body.role
        )

    @router.get("/workspaces/{workspace_id}/grants", response_model=list[WorkspaceGrant])
    def list_grants(
        workspace_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[WorkspaceGrant]:
        return workspaces.list_grants(workspace_id, user.user_id)

    @router.delete("/workspaces/{workspace_id}/grants/{grant_id}")
    def revoke_grant(
        workspace_id: str,
        grant_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"revoked": workspaces.revoke_grant(
            workspace_id, user.user_id, grant_id
        )}

    @router.get("/workspaces/{workspace_id}/usage", response_model=WorkspaceUsage)
    def workspace_usage(
        workspace_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceUsage:
        return workspaces.usage(workspace_id, user.user_id)

    @router.get("/workspaces/{workspace_id}/files", response_model=list[WorkspaceFileEntry])
    def list_files(
        workspace_id: str,
        path: str = Query(default=""),
        limit: int = Query(default=500, ge=1, le=2000),
        user: UserPrincipal = Depends(current_user),
    ) -> list[WorkspaceFileEntry]:
        return workspaces.list_files(workspace_id, user.user_id, path, limit)

    @router.get("/workspaces/{workspace_id}/file", response_model=WorkspaceFileContent)
    def read_file(
        workspace_id: str,
        path: str = Query(...),
        max_bytes: int = Query(default=0, ge=0),
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceFileContent:
        return workspaces.read_file(
            workspace_id, user.user_id, path, max_bytes or None
        )

    @router.put("/workspaces/{workspace_id}/file", response_model=WorkspaceFileContent)
    def write_file(
        workspace_id: str,
        body: SandboxFileRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceFileContent:
        return workspaces.write_file(
            workspace_id, user.user_id, body.path, body.content
        )

    @router.delete("/workspaces/{workspace_id}/file")
    def delete_file(
        workspace_id: str,
        path: str = Query(...),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": workspaces.delete_file(
            workspace_id, user.user_id, path
        )}

    @router.get("/workspaces/{workspace_id}/search", response_model=list[WorkspaceSearchResult])
    def search_workspace(
        workspace_id: str,
        query: str = Query(...),
        limit: int = Query(default=50, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[WorkspaceSearchResult]:
        return workspaces.search(workspace_id, user.user_id, query, limit)

    @router.post("/workspaces/{workspace_id}/sandboxes", response_model=SandboxRef)
    def create_sandbox(
        workspace_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> SandboxRef:
        return sandboxes.create(workspace_id, user.user_id)

    @router.post("/sandboxes/{sandbox_id}/run", response_model=SandboxJob)
    async def run_sandbox(
        sandbox_id: str,
        body: SandboxRunRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> SandboxJob:
        return await sandboxes.run(sandbox_id, body.command, user.user_id)

    @router.post("/sandboxes/{sandbox_id}/jobs", response_model=SandboxJob)
    async def start_job(
        sandbox_id: str,
        body: SandboxRunRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> SandboxJob:
        return await sandboxes.start(sandbox_id, body.command, user.user_id)

    @router.get("/sandboxes/jobs/{job_id}", response_model=SandboxJob)
    def get_job(
        job_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> SandboxJob:
        return sandboxes.job(job_id, user.user_id)

    @router.get("/sandboxes/jobs/{job_id}/stream")
    async def stream_job(
        job_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> StreamingResponse:
        sandboxes.job(job_id, user.user_id)

        async def events():
            async for chunk in sandboxes.stream(job_id, user.user_id):
                yield f"data: {json.dumps({'output': chunk})}\n\n"
            final = sandboxes.job(job_id, user.user_id)
            yield f"event: done\ndata: {final.model_dump_json()}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    @router.post("/sandboxes/jobs/{job_id}/cancel")
    async def cancel_job(
        job_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"cancelled": await sandboxes.cancel(job_id, user.user_id)}

    @router.post("/sandboxes/{sandbox_id}/stop")
    def stop_sandbox(
        sandbox_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"stopped": sandboxes.stop(sandbox_id, user.user_id)}

    @router.get("/sandboxes/{sandbox_id}/files", response_model=list[WorkspaceFileEntry])
    def list_sandbox_files(
        sandbox_id: str,
        path: str = Query(default=""),
        limit: int = Query(default=500, ge=1, le=2000),
        user: UserPrincipal = Depends(current_user),
    ) -> list[WorkspaceFileEntry]:
        return sandboxes.list_files(sandbox_id, user.user_id, path, limit)

    @router.get("/sandboxes/{sandbox_id}/file", response_model=WorkspaceFileContent)
    def read_sandbox_file(
        sandbox_id: str,
        path: str = Query(...),
        max_bytes: int = Query(default=0, ge=0),
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceFileContent:
        return sandboxes.read_file(
            sandbox_id, user.user_id, path, max_bytes or None
        )

    @router.put("/sandboxes/{sandbox_id}/file", response_model=WorkspaceFileContent)
    def write_sandbox_file(
        sandbox_id: str,
        body: SandboxFileRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceFileContent:
        return sandboxes.write_file(
            sandbox_id, user.user_id, body.path, body.content
        )

    @router.delete("/sandboxes/{sandbox_id}/file")
    def delete_sandbox_file(
        sandbox_id: str,
        path: str = Query(...),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": sandboxes.delete_file(
            sandbox_id, user.user_id, path
        )}

    @router.post("/storage/objects", response_model=StorageObject)
    def put_object(
        body: StoragePutRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> StorageObject:
        return storage.put(
            body.key,
            body.content.encode("utf-8"),
            body.content_type,
            user.user_id,
        )

    @router.post("/storage/objects/upload", response_model=StorageObject)
    def upload_object(
        body: StorageUploadRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> StorageObject:
        try:
            data = base64.b64decode(body.content_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValidationError("content is not valid base64") from exc
        return storage.put(
            body.key,
            data,
            body.content_type,
            user.user_id,
        )

    @router.get("/storage/usage", response_model=StorageUsage)
    def storage_usage(
        user: UserPrincipal = Depends(current_user),
    ) -> StorageUsage:
        return storage.usage(user.user_id)

    @router.get("/storage/health")
    def storage_health(user: UserPrincipal = Depends(current_user)) -> dict:
        return storage.health()

    @router.get("/storage/objects", response_model=list[StorageObject])
    def list_objects(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[StorageObject]:
        return storage.list_objects(user.user_id, limit)

    @router.get("/storage/objects/{object_id}/metadata", response_model=StorageObject)
    def object_metadata(
        object_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> StorageObject:
        return storage.metadata(object_id, user.user_id)

    @router.get("/storage/objects/{object_id}/download")
    def download_object(
        object_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Response:
        metadata = storage.metadata(object_id, user.user_id)
        data = storage.read(object_id, user.user_id)
        return Response(
            content=data,
            media_type=metadata.content_type or "application/octet-stream",
            headers={
                "content-disposition": f'attachment; filename="{metadata.key}"',
            },
        )

    @router.get("/storage/objects/{object_id}")
    def read_object(
        object_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Response:
        metadata = storage.metadata(object_id, user.user_id)
        data = storage.read(object_id, user.user_id)
        return Response(
            content=data,
            media_type=metadata.content_type or "application/octet-stream",
        )

    @router.delete("/storage/objects/{object_id}")
    def delete_object(
        object_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": storage.delete(object_id, user.user_id)}

    return router
