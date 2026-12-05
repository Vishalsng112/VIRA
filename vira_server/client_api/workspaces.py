"""Workspace, file, environment and snapshot routes for the client application."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from vira_server.api.dependencies import current_user_dependency
from vira_server.client_api.contracts import (
    EnvironmentStatus,
    ExecRequest,
    FileWrite,
    JobHandle,
    Page,
    SnapshotCreate,
    WorkspaceCreate,
    WorkspaceFileContent,
    WorkspaceFileEntry,
    WorkspaceSnapshot,
    WorkspaceSummary,
    WorkspaceUpdate,
)
from vira_server.client_api.mapping import environment_status, workspace_summary
from vira_server.client_api.pagination import paginate
from vira_server.execution.contracts import WorkspaceCreateRequest
from vira_server.execution.service import SandboxService, WorkspaceService
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.platform.settings import ServerSettings


def build_workspace_router(
    identity: IdentityService,
    workspaces: WorkspaceService,
    sandboxes: SandboxService,
    settings: ServerSettings,
) -> APIRouter:
    router = APIRouter(prefix="/app/v1/workspaces")
    current_user = current_user_dependency(identity)

    @router.get("", response_model=Page[WorkspaceSummary])
    def list_workspaces(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[WorkspaceSummary]:
        items = [
            workspace_summary(item, workspaces, sandboxes, settings)
            for item in workspaces.list_for_user(user.user_id)
        ]
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post("", response_model=WorkspaceSummary)
    def create_workspace(
        body: WorkspaceCreate,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceSummary:
        workspace = workspaces.create(WorkspaceCreateRequest(
            user_id=user.user_id,
            name=body.name,
            organization_id=body.organization_id,
        ))
        return workspace_summary(workspace, workspaces, sandboxes, settings)

    @router.get("/{workspace_id}", response_model=WorkspaceSummary)
    def get_workspace(
        workspace_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceSummary:
        workspace = workspaces.get(workspace_id, user.user_id)
        return workspace_summary(workspace, workspaces, sandboxes, settings)

    @router.patch("/{workspace_id}", response_model=WorkspaceSummary)
    def rename_workspace(
        workspace_id: str,
        body: WorkspaceUpdate,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceSummary:
        workspace = workspaces.rename(workspace_id, user.user_id, body.name)
        return workspace_summary(workspace, workspaces, sandboxes, settings)

    @router.delete("/{workspace_id}")
    def delete_workspace(
        workspace_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        sandbox = sandboxes.store.get_active_sandbox(workspace_id, user.user_id)
        if sandbox is not None:
            sandboxes.stop(sandbox["sandbox_id"], user.user_id)
        return {"deleted": workspaces.delete(workspace_id, user.user_id)}

    @router.get("/{workspace_id}/files", response_model=Page[WorkspaceFileEntry])
    def list_files(
        workspace_id: str,
        path: str = Query(default=""),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=500, ge=1, le=2000),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[WorkspaceFileEntry]:
        entries = workspaces.list_files(
            workspace_id, user.user_id, path, limit=2000)
        window, next_cursor = paginate(entries, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.get("/{workspace_id}/file", response_model=WorkspaceFileContent)
    def read_file(
        workspace_id: str,
        path: str = Query(...),
        max_bytes: int = Query(default=0, ge=0),
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceFileContent:
        return workspaces.read_file(
            workspace_id, user.user_id, path, max_bytes or None)

    @router.put("/{workspace_id}/file", response_model=WorkspaceFileContent)
    def write_file(
        workspace_id: str,
        body: FileWrite,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceFileContent:
        return workspaces.write_file(
            workspace_id, user.user_id, body.path, body.content)

    @router.delete("/{workspace_id}/file")
    def delete_file(
        workspace_id: str,
        path: str = Query(...),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": workspaces.delete_file(
            workspace_id, user.user_id, path)}

    @router.get("/{workspace_id}/environment", response_model=EnvironmentStatus)
    def get_environment(
        workspace_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> EnvironmentStatus:
        workspaces.get(workspace_id, user.user_id)
        return environment_status(
            workspace_id, user.user_id, sandboxes, settings)

    @router.post("/{workspace_id}/environment/start", response_model=EnvironmentStatus)
    def start_environment(
        workspace_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> EnvironmentStatus:
        sandboxes.create(workspace_id, user.user_id)
        return environment_status(
            workspace_id, user.user_id, sandboxes, settings)

    @router.post("/{workspace_id}/environment/stop", response_model=EnvironmentStatus)
    def stop_environment(
        workspace_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> EnvironmentStatus:
        sandbox = sandboxes.store.get_active_sandbox(workspace_id, user.user_id)
        if sandbox is not None:
            sandboxes.stop(sandbox["sandbox_id"], user.user_id)
        return environment_status(
            workspace_id, user.user_id, sandboxes, settings)

    @router.post("/{workspace_id}/environment/reset", response_model=EnvironmentStatus)
    def reset_environment(
        workspace_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> EnvironmentStatus:
        sandbox = sandboxes.store.get_active_sandbox(workspace_id, user.user_id)
        if sandbox is None:
            sandboxes.create(workspace_id, user.user_id)
        else:
            sandboxes.reset(sandbox["sandbox_id"], user.user_id)
        return environment_status(
            workspace_id, user.user_id, sandboxes, settings)

    @router.post("/{workspace_id}/environment/exec", response_model=JobHandle)
    async def exec_command(
        workspace_id: str,
        body: ExecRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> JobHandle:
        sandbox = sandboxes.create(workspace_id, user.user_id)
        job = await sandboxes.start(sandbox.sandbox_id, body.command, user.user_id)
        return JobHandle(job_id=job.job_id, status=job.status.value)

    @router.get("/{workspace_id}/environment/jobs/{job_id}/stream")
    async def stream_job(
        workspace_id: str,
        job_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> StreamingResponse:
        workspaces.get(workspace_id, user.user_id)
        sandboxes.job(job_id, user.user_id)

        async def events():
            async for chunk in sandboxes.stream(job_id, user.user_id):
                payload = json.dumps({"text": chunk})
                yield f"event: stdout\ndata: {payload}\n\n"
            final = sandboxes.job(job_id, user.user_id)
            done = {
                "job_id": final.job_id,
                "status": final.status.value,
                "exit_code": final.exit_code,
                "truncated": final.truncated,
            }
            yield f"event: done\ndata: {json.dumps(done)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    @router.post("/{workspace_id}/environment/jobs/{job_id}/cancel")
    async def cancel_job(
        workspace_id: str,
        job_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        workspaces.get(workspace_id, user.user_id)
        return {"cancelled": await sandboxes.cancel(job_id, user.user_id)}

    @router.get(
        "/{workspace_id}/environment/snapshots",
        response_model=Page[WorkspaceSnapshot],
    )
    def list_snapshots(
        workspace_id: str,
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[WorkspaceSnapshot]:
        items = workspaces.list_snapshots(workspace_id, user.user_id)
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post(
        "/{workspace_id}/environment/snapshots",
        response_model=WorkspaceSnapshot,
    )
    def create_snapshot(
        workspace_id: str,
        body: SnapshotCreate,
        user: UserPrincipal = Depends(current_user),
    ) -> WorkspaceSnapshot:
        return workspaces.snapshot(workspace_id, user.user_id, body.label)

    @router.post(
        "/{workspace_id}/environment/snapshots/{snapshot_id}/restore",
    )
    def restore_snapshot(
        workspace_id: str,
        snapshot_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        workspaces.get(workspace_id, user.user_id)
        return {"restored": workspaces.restore_snapshot(snapshot_id, user.user_id)}

    @router.delete(
        "/{workspace_id}/environment/snapshots/{snapshot_id}",
    )
    def delete_snapshot(
        workspace_id: str,
        snapshot_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        workspaces.get(workspace_id, user.user_id)
        return {"deleted": workspaces.delete_snapshot(snapshot_id, user.user_id)}

    return router
