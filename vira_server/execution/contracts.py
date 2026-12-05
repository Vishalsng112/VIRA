"""Workspace, sandbox and object storage contracts."""

from __future__ import annotations

from enum import Enum
from typing import Protocol, runtime_checkable

from vira_server.core.contracts import StrictModel


class WorkspaceRef(StrictModel):
    workspace_id: str
    user_id: int
    name: str
    root: str


class WorkspaceCreateRequest(StrictModel):
    user_id: int
    name: str
    organization_id: str | None = None


class WorkspaceCreateApiRequest(StrictModel):
    name: str
    organization_id: str | None = None


class SandboxRef(StrictModel):
    sandbox_id: str
    workspace_id: str
    status: str = "created"
    image: str = ""
    network_policy: str = "off"


class SandboxJobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SandboxJob(StrictModel):
    job_id: str
    sandbox_id: str
    status: SandboxJobStatus
    command: str = ""
    output: str = ""
    exit_code: int | None = None
    truncated: bool = False


class WorkspaceSnapshot(StrictModel):
    snapshot_id: str
    workspace_id: str
    user_id: int
    label: str = ""
    path: str = ""
    created_at: str = ""


class StorageObject(StrictModel):
    object_id: str
    key: str
    size: int = 0
    content_type: str = ""
    user_id: int | None = None


class StoragePutRequest(StrictModel):
    key: str
    content: str
    content_type: str = "text/plain"


class StorageUsage(StrictModel):
    objects: int = 0
    bytes: int = 0
    quota: int = 0
    percent: float = 0.0


class WorkspaceUsage(StrictModel):
    files: int = 0
    bytes: int = 0
    quota: int = 0
    percent: float = 0.0


class StorageUploadRequest(StrictModel):
    key: str
    content_base64: str
    content_type: str = "application/octet-stream"


class WorkspaceGrant(StrictModel):
    grant_id: str
    workspace_id: str
    user_id: int
    role: str = "read"


class WorkspaceGrantRequest(StrictModel):
    user_id: int
    role: str = "read"


class WorkspaceFileEntry(StrictModel):
    path: str
    name: str
    kind: str
    size: int = 0


class WorkspaceFileContent(StrictModel):
    path: str
    content: str
    size: int = 0
    truncated: bool = False


class WorkspaceSearchResult(StrictModel):
    path: str
    line: int = 0
    text: str = ""
    kind: str = "content"


class SandboxFileRequest(StrictModel):
    path: str
    content: str = ""


class SandboxCancelRequest(StrictModel):
    job_id: str


@runtime_checkable
class WorkspaceService(Protocol):
    def create(self, request: WorkspaceCreateRequest) -> WorkspaceRef: ...

    def get(self, workspace_id: str, user_id: int) -> WorkspaceRef: ...

    def list_for_user(self, user_id: int) -> list[WorkspaceRef]: ...


@runtime_checkable
class SandboxService(Protocol):
    def create(self, workspace_id: str, user_id: int) -> SandboxRef: ...

    async def run(self, sandbox_id: str, command: str, user_id: int | None = None) -> SandboxJob: ...

    def stop(self, sandbox_id: str, user_id: int | None = None) -> bool: ...


@runtime_checkable
class StorageService(Protocol):
    def put(self, key: str, data: bytes, content_type: str, user_id: int | None = None) -> StorageObject: ...

    def read(self, object_id: str, user_id: int | None = None) -> bytes: ...

    def delete(self, object_id: str, user_id: int | None = None) -> bool: ...

    def list_objects(self, user_id: int | None = None, limit: int = 100) -> list[StorageObject]: ...

    def metadata(self, object_id: str, user_id: int | None = None) -> StorageObject: ...

    def health(self) -> dict: ...
