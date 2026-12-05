"""Mapping between internal records and public client DTOs."""

from __future__ import annotations

from vira_server.agent.contracts import AgentDefinition, Conversation, ConversationMessage, RunEvent
from vira_server.client_api.contracts import (
    AgentSummary,
    ApprovalDto,
    AppUser,
    ConversationSummary,
    DocumentSummary,
    EnvironmentStatus,
    KnowledgeItemDto,
    MessageDto,
    RunEventDto,
    WorkspaceSummary,
    WorkspaceUsageDto,
)
from vira_server.devices.contracts import Device
from vira_server.execution.contracts import WorkspaceRef
from vira_server.execution.service import WorkspaceService
from vira_server.identity.contracts import UserPrincipal
from vira_server.knowledge.contracts import DocumentRef, KnowledgeItem, KnowledgeResult
from vira_server.platform.settings import ServerSettings
from vira_server.security.contracts import Approval

PUBLIC_EVENTS = {
    "run.started": "run.started",
    "llm.response": "assistant.delta",
    "tool.call": "tool.call",
    "approval_required": "approval.required",
    "approval_resolved": "approval.resolved",
    "run.finished": "run.finished",
    "run.failed": "run.failed",
    "run.cancelled": "run.finished",
}


def app_user(principal: UserPrincipal, organization_ids: list[str]) -> AppUser:
    return AppUser(
        user_id=principal.user_id,
        public_id=principal.public_id,
        username=principal.username,
        roles=list(principal.roles),
        organization_ids=organization_ids,
    )


def agent_summary(definition: AgentDefinition, user_id: int) -> AgentSummary:
    return AgentSummary(
        agent_id=definition.name,
        name=definition.name,
        description=definition.description,
        mode=definition.mode.value,
        strategy=definition.strategy,
        model=definition.model,
        owned_by_user=definition.user_id == user_id,
        built_in=definition.user_id is None,
    )


def conversation_summary(conversation: Conversation, preview: str = "") -> ConversationSummary:
    return ConversationSummary(
        conversation_id=conversation.conversation_id,
        agent_id="",
        title=conversation.title,
        updated_at=conversation.updated_at or conversation.created_at,
        last_message_preview=preview,
    )


def message_dto(message: ConversationMessage, run_id: str | None = None) -> MessageDto:
    return MessageDto(
        message_id=message.message_id,
        role=message.role,
        content=message.content,
        created_at=message.created_at,
        run_id=run_id,
    )


def approval_dto(approval: Approval) -> ApprovalDto:
    return ApprovalDto(
        approval_id=approval.approval_id,
        action=approval.action,
        tool=approval.capability,
        resource=approval.resource,
        status=approval.status,
        expires_at=approval.expires_at,
    )


def environment_status(
    workspace_id: str,
    user_id: int,
    sandboxes,
    settings: ServerSettings,
) -> EnvironmentStatus:
    sandbox = sandboxes.store.get_active_sandbox(workspace_id, user_id)
    state = "stopped"
    started_at = ""
    last_error = ""
    if sandbox is not None:
        state = "running" if sandbox.get("status") in {"ready", "created"} else "stopped"
        started_at = str(sandbox.get("created_at") or "")
        if sandbox.get("status") == "stopped":
            state = "stopped"
    return EnvironmentStatus(
        state=state,
        image=settings.sandbox_image,
        network_enabled=settings.sandbox_network_enabled,
        started_at=started_at,
        last_error=last_error,
    )


def workspace_summary(
    workspace: WorkspaceRef,
    workspaces: WorkspaceService,
    sandboxes,
    settings: ServerSettings,
) -> WorkspaceSummary:
    usage = workspaces.usage(workspace.workspace_id, workspace.user_id)
    return WorkspaceSummary(
        workspace_id=workspace.workspace_id,
        name=workspace.name,
        owner_user_id=workspace.user_id,
        usage=WorkspaceUsageDto(
            files=usage.files,
            bytes=usage.bytes,
            quota=usage.quota,
            percent=usage.percent,
        ),
        environment=environment_status(
            workspace.workspace_id, workspace.user_id, sandboxes, settings),
    )


def knowledge_item_dto(item: KnowledgeItem, score: float | None = None) -> KnowledgeItemDto:
    return KnowledgeItemDto(
        item_id=item.item_id,
        title=item.title or item.content[:80],
        excerpt=item.content[:280],
        scope=item.scope.value,
        kind=item.kind.value,
        status=item.status.value,
        updated_at=item.updated_at or item.created_at,
        score=score,
    )


def knowledge_result_dto(result: KnowledgeResult) -> KnowledgeItemDto:
    return knowledge_item_dto(result.item, result.score)


def document_summary(document: DocumentRef) -> DocumentSummary:
    return DocumentSummary(
        document_id=document.document_id,
        title=document.title,
        source=document.source,
        version=document.version,
        chunk_count=document.chunk_count,
        organization_id=document.organization_id,
    )


def device_summary(device: Device) -> Device:
    return device


def public_event(event: RunEvent) -> RunEventDto:
    return RunEventDto(
        sequence=event.sequence,
        type=PUBLIC_EVENTS.get(event.event_type, "run.checkpoint"),
        run_id=event.run_id,
        payload=event.payload,
    )
