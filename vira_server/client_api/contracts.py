"""Public client API contracts for the ``/app/v1`` surface."""

from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from vira_server.agent.contracts import AgentDefinition, Run
from vira_server.core.contracts import StrictModel
from vira_server.devices.contracts import (
    Consent,
    Device,
    DeviceCommand,
    DeviceRegistration,
    InsightSummary,
    PairingSession,
    TrendPoint,
)
from vira_server.execution.contracts import (
    WorkspaceFileContent,
    WorkspaceFileEntry,
    WorkspaceSnapshot,
)
from vira_server.integrations.contracts import ModelInfo, Notification

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None


class AppUser(StrictModel):
    user_id: int
    public_id: str
    username: str
    roles: list[str]
    organization_ids: list[str] = []


class LoginRequest(StrictModel):
    username: str
    password: str
    device_name: str = ""


class LoginResponse(StrictModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: str
    user: AppUser


class RefreshRequest(StrictModel):
    access_token: str = ""


class ServerInfo(StrictModel):
    version: str = "0.1.0"
    protocol: str = "app-v1"
    environment: str = "self-hosted"


class OrganizationSummary(StrictModel):
    organization_id: str
    name: str = ""
    role: str = "member"


class ModelCatalog(StrictModel):
    default_model: str
    models: list[ModelInfo] = []


class Capabilities(StrictModel):
    chat: bool = True
    dev_environment: bool = True
    knowledge: bool = True
    devices: bool = True
    admin: bool = False
    notifications: bool = True
    uploads: bool = True
    approvals: bool = True


class BootstrapResponse(StrictModel):
    server: ServerInfo
    user: AppUser
    organization: OrganizationSummary | None = None
    agents: list[AgentDefinition] = []
    workspaces: list["WorkspaceSummary"] = []
    models: ModelCatalog
    capabilities: Capabilities


class AgentSummary(StrictModel):
    agent_id: str
    name: str
    description: str = ""
    mode: str = "primary"
    strategy: str = "react"
    model: str | None = None
    owned_by_user: bool = False
    built_in: bool = True


class ConversationSummary(StrictModel):
    conversation_id: str
    agent_id: str
    title: str
    updated_at: str = ""
    last_message_preview: str = ""
    archived: bool = False


class ConversationCreate(StrictModel):
    agent_id: str = "chat"
    title: str = ""
    workspace_id: str | None = None


class ConversationUpdate(StrictModel):
    title: str | None = None
    archived: bool | None = None


class MessageDto(StrictModel):
    message_id: str
    role: str
    content: str
    created_at: str = ""
    run_id: str | None = None
    attachments: list[dict[str, Any]] = []


class SendMessageRequest(StrictModel):
    content: str
    attachment_ids: list[str] = []
    workspace_id: str | None = None
    idempotency_key: str = ""


class SendReceipt(StrictModel):
    message_id: str
    run_id: str
    stream_url: str
    status: str = "queued"


class RunEventDto(StrictModel):
    sequence: int
    type: str
    run_id: str
    payload: dict[str, Any] = {}


class RunTimeline(StrictModel):
    run: Run
    events: list[RunEventDto] = []
    messages: list[dict[str, Any]] = []


class ApprovalDto(StrictModel):
    approval_id: str
    run_id: str = ""
    tool: str = ""
    action: str = "execute"
    resource: str = ""
    status: str = "pending"
    expires_at: str = ""


class ApprovalDecision(StrictModel):
    scope: str = ""
    ttl_minutes: int = 0
    reason: str = ""


class WorkspaceUsageDto(StrictModel):
    files: int = 0
    bytes: int = 0
    quota: int = 0
    percent: float = 0.0


class EnvironmentStatus(StrictModel):
    state: str = "stopped"
    image: str = ""
    network_enabled: bool = False
    started_at: str = ""
    last_error: str = ""


class WorkspaceSummary(StrictModel):
    workspace_id: str
    name: str
    owner_user_id: int
    organization_id: str | None = None
    usage: WorkspaceUsageDto
    environment: EnvironmentStatus


class WorkspaceCreate(StrictModel):
    name: str
    organization_id: str | None = None


class WorkspaceUpdate(StrictModel):
    name: str


class FileWrite(StrictModel):
    path: str
    content: str


class ExecRequest(StrictModel):
    command: str
    timeout_seconds: int = 0


class JobHandle(StrictModel):
    job_id: str
    status: str = "running"


class SnapshotCreate(StrictModel):
    label: str = ""


class KnowledgeItemDto(StrictModel):
    item_id: str
    title: str
    excerpt: str
    scope: str
    kind: str
    status: str
    updated_at: str = ""
    score: float | None = None


class KnowledgeCreate(StrictModel):
    content: str
    scope: str = "personal"
    kind: str = "note"
    title: str = ""
    organization_id: str | None = None


class KnowledgeUpdate(StrictModel):
    content: str
    note: str = ""


class KnowledgeFeedbackBody(StrictModel):
    useful: bool = True
    muted: bool = False
    note: str = ""


class KnowledgePromote(StrictModel):
    target_scope: str
    organization_id: str | None = None


class DocumentSummary(StrictModel):
    document_id: str
    title: str
    source: str = ""
    version: int = 1
    chunk_count: int = 0
    organization_id: str | None = None


class DeviceConsentBody(StrictModel):
    event_type: str
    granted: bool


class DeviceCommandBody(StrictModel):
    command_type: str
    payload: dict[str, Any] = {}


class DeviceUpdateBody(StrictModel):
    name: str | None = None
    visibility: str | None = None


class PairingCreate(StrictModel):
    device_name: str = ""
    ttl_seconds: int = 600


class PairingClaim(StrictModel):
    code: str
    name: str
    platform: str
    app_version: str = ""
    capabilities: list[str] = []


class ClientEventBody(StrictModel):
    event_id: str
    device_id: str = ""
    event_type: str
    schema_version: int = 1
    occurred_at: str
    payload: dict[str, Any] = {}


class ClientEventBatch(StrictModel):
    events: list[ClientEventBody] = []


class CommandAck(StrictModel):
    status: str = "succeeded"
    result: str = ""


class AccountSummary(StrictModel):
    user: AppUser
    server_version: str = "0.1.0"


class PasswordChange(StrictModel):
    current_password: str
    new_password: str


class ModelSelect(StrictModel):
    provider: str
    model: str = ""


class InboxMessage(StrictModel):
    message_id: str
    sender_id: str = ""
    recipient_id: str = ""
    content: str
    created_at: str = ""


__all__ = [
    "AccountSummary",
    "AgentSummary",
    "ApprovalDecision",
    "ApprovalDto",
    "AppUser",
    "BootstrapResponse",
    "Capabilities",
    "ClientEventBatch",
    "ClientEventBody",
    "CommandAck",
    "Consent",
    "ConversationCreate",
    "ConversationSummary",
    "ConversationUpdate",
    "Device",
    "DeviceCommand",
    "DeviceCommandBody",
    "DeviceConsentBody",
    "DeviceRegistration",
    "DeviceUpdateBody",
    "DocumentSummary",
    "EnvironmentStatus",
    "ExecRequest",
    "FileWrite",
    "InboxMessage",
    "InsightSummary",
    "JobHandle",
    "KnowledgeCreate",
    "KnowledgeFeedbackBody",
    "KnowledgeItemDto",
    "KnowledgePromote",
    "KnowledgeUpdate",
    "LoginRequest",
    "LoginResponse",
    "MessageDto",
    "ModelCatalog",
    "ModelInfo",
    "ModelSelect",
    "Notification",
    "OrganizationSummary",
    "Page",
    "PairingClaim",
    "PairingCreate",
    "PairingSession",
    "PasswordChange",
    "RefreshRequest",
    "Run",
    "RunEventDto",
    "RunTimeline",
    "SendMessageRequest",
    "SendReceipt",
    "ServerInfo",
    "SnapshotCreate",
    "TrendPoint",
    "WorkspaceCreate",
    "WorkspaceFileContent",
    "WorkspaceFileEntry",
    "WorkspaceSnapshot",
    "WorkspaceSummary",
    "WorkspaceUpdate",
    "WorkspaceUsageDto",
]
