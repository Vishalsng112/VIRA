"""Chat, conversation, run and approval routes for the client application."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from vira_server.agent.contracts import RunStatus
from vira_server.agent.service import AgentService
from vira_server.api.dependencies import current_user_dependency
from vira_server.client_api.contracts import (
    AgentSummary,
    ApprovalDecision,
    ApprovalDto,
    ConversationCreate,
    ConversationSummary,
    ConversationUpdate,
    MessageDto,
    Page,
    Run,
    RunEventDto,
    RunTimeline,
    SendMessageRequest,
    SendReceipt,
)
from vira_server.client_api.mapping import (
    agent_summary,
    approval_dto,
    conversation_summary,
    message_dto,
    public_event,
)
from vira_server.client_api.pagination import paginate
from vira_server.core.contracts import ForbiddenError, NotFoundError, UnavailableError, ValidationError
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.security.service import SecurityService
from vira_server.security.store import principal_id

TERMINAL_STATES = {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED}


class RunLauncher:
    def __init__(self) -> None:
        self.tasks: set[asyncio.Task] = set()

    async def start(
        self,
        agents: AgentService,
        conversation_id: str,
        user_id: int,
        content: str,
        principal: UserPrincipal,
        workspace_id: str | None,
    ) -> str:
        queue: asyncio.Queue[str | None] = asyncio.Queue()

        async def pump() -> None:
            announced = False
            try:
                async for event in agents.stream_conversation(
                    conversation_id,
                    user_id,
                    content,
                    principal=principal,
                    workspace_id=workspace_id,
                ):
                    if not announced:
                        announced = True
                        queue.put_nowait(event.run_id)
            finally:
                if not announced:
                    queue.put_nowait(None)

        task = asyncio.create_task(pump())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        run_id = await queue.get()
        if run_id is None:
            raise UnavailableError("agent run could not be started")
        return run_id


def build_chat_router(
    identity: IdentityService,
    agents: AgentService,
    security: SecurityService,
    launcher: RunLauncher,
) -> APIRouter:
    router = APIRouter(prefix="/app/v1")
    current_user = current_user_dependency(identity)

    def owned_run(run_id: str, user: UserPrincipal) -> Run:
        run = agents.get_run(run_id, user.user_id)
        if run is None:
            raise NotFoundError("run not found")
        return run

    @router.get("/agents", response_model=Page[AgentSummary])
    def list_agents(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[AgentSummary]:
        definitions = agents.list_definitions(user.user_id, is_admin=user.is_admin)
        items = [agent_summary(item, user.user_id) for item in definitions]
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.get("/conversations", response_model=Page[ConversationSummary])
    def list_conversations(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[ConversationSummary]:
        conversations = agents.list_conversations(user.user_id, limit=1000)
        window, next_cursor = paginate(conversations, cursor, limit)
        items = []
        for conversation in window:
            messages = agents.list_conversation_messages(
                conversation.conversation_id)
            preview = messages[-1].content[:120] if messages else ""
            items.append(conversation_summary(conversation, preview))
        return Page(items=items, next_cursor=next_cursor)

    @router.post("/conversations", response_model=ConversationSummary)
    def create_conversation(
        body: ConversationCreate,
        user: UserPrincipal = Depends(current_user),
    ) -> ConversationSummary:
        conversation = agents.create_conversation(user.user_id, body.title)
        return conversation_summary(conversation)

    @router.get("/conversations/{conversation_id}", response_model=ConversationSummary)
    def get_conversation(
        conversation_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> ConversationSummary:
        conversation = agents.get_conversation(conversation_id, user.user_id)
        if conversation is None:
            raise NotFoundError("conversation not found")
        messages = agents.list_conversation_messages(conversation_id)
        preview = messages[-1].content[:120] if messages else ""
        return conversation_summary(conversation, preview)

    @router.patch("/conversations/{conversation_id}", response_model=ConversationSummary)
    def update_conversation(
        conversation_id: str,
        body: ConversationUpdate,
        user: UserPrincipal = Depends(current_user),
    ) -> ConversationSummary:
        if body.archived is not None:
            raise ValidationError("archived is not supported")
        if body.title is not None:
            conversation = agents.update_conversation_title(
                conversation_id, user.user_id, body.title)
            if conversation is None:
                raise NotFoundError("conversation not found")
            return conversation_summary(conversation)
        conversation = agents.get_conversation(conversation_id, user.user_id)
        if conversation is None:
            raise NotFoundError("conversation not found")
        return conversation_summary(conversation)

    @router.delete("/conversations/{conversation_id}")
    def delete_conversation(
        conversation_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": agents.delete_conversation(conversation_id, user.user_id)}

    @router.get("/conversations/{conversation_id}/messages", response_model=Page[MessageDto])
    def list_messages(
        conversation_id: str,
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[MessageDto]:
        if agents.get_conversation(conversation_id, user.user_id) is None:
            raise NotFoundError("conversation not found")
        messages = list(reversed(agents.list_conversation_messages(conversation_id)))
        window, next_cursor = paginate(messages, cursor, limit)
        return Page(
            items=[message_dto(item) for item in window],
            next_cursor=next_cursor,
        )

    @router.post(
        "/conversations/{conversation_id}/messages",
        response_model=SendReceipt,
    )
    async def send_message(
        conversation_id: str,
        body: SendMessageRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> SendReceipt:
        conversation = agents.get_conversation(conversation_id, user.user_id)
        if conversation is None:
            raise NotFoundError("conversation not found")
        if body.attachment_ids:
            raise ValidationError("attachments are not supported yet")
        run_id = await launcher.start(
            agents,
            conversation_id,
            user.user_id,
            body.content,
            user,
            body.workspace_id,
        )
        messages = agents.list_conversation_messages(conversation_id)
        user_messages = [item for item in messages if item.role == "user"]
        message_id = user_messages[-1].message_id if user_messages else ""
        return SendReceipt(
            message_id=message_id,
            run_id=run_id,
            stream_url=f"/app/v1/runs/{run_id}/stream",
        )

    @router.get("/runs", response_model=Page[Run])
    def list_runs(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[Run]:
        runs = agents.list_runs(user.user_id, limit=1000)
        window, next_cursor = paginate(runs, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.get("/runs/{run_id}", response_model=Run)
    def get_run(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Run:
        return owned_run(run_id, user)

    @router.get("/runs/{run_id}/timeline", response_model=RunTimeline)
    def run_timeline(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> RunTimeline:
        run = owned_run(run_id, user)
        payload = agents.timeline(run_id)
        return RunTimeline(
            run=run,
            events=[
                public_event(item)
                for item in agents.list_events(run_id)
            ],
            messages=payload.get("messages", []),
        )

    @router.get("/runs/{run_id}/stream")
    async def stream_run(
        run_id: str,
        request: Request,
        user: UserPrincipal = Depends(current_user),
    ) -> StreamingResponse:
        owned_run(run_id, user)
        header = request.headers.get("last-event-id", "")
        last_sequence = int(header) if header.isdigit() else 0

        async def events():
            idle = 0.0
            seen = last_sequence
            while True:
                emitted = False
                for item in agents.list_events(run_id):
                    if item.sequence <= seen:
                        continue
                    seen = item.sequence
                    event = public_event(item)
                    yield (
                        f"id: {event.sequence}\n"
                        f"event: {event.type}\n"
                        f"data: {json.dumps(event.model_dump(mode='json'))}\n\n"
                    )
                    emitted = True
                status = agents.status(run_id, user.user_id)
                if status in TERMINAL_STATES and not emitted:
                    break
                if not emitted:
                    await asyncio.sleep(0.05)
                    idle += 0.05
                    if idle >= 15:
                        idle = 0.0
                        yield "event: heartbeat\ndata: {}\n\n"
                else:
                    idle = 0.0

        return StreamingResponse(events(), media_type="text/event-stream")

    @router.post("/runs/{run_id}/cancel")
    def cancel_run(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        owned_run(run_id, user)
        return {"cancelled": agents.cancel(run_id)}

    @router.post("/runs/{run_id}/resume", response_model=Run)
    async def resume_run(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Run:
        run = await agents.resume(run_id, user.user_id)
        if run is None:
            raise NotFoundError("run not found")
        return run

    @router.get("/approvals", response_model=Page[ApprovalDto])
    def list_approvals(
        status: str | None = Query(default=None),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[ApprovalDto]:
        items = security.list_approvals(principal_id(user))
        if status:
            items = [item for item in items if item.status == status]
        window, next_cursor = paginate(items, cursor, limit)
        return Page(
            items=[approval_dto(item) for item in window],
            next_cursor=next_cursor,
        )

    def owned_approval(approval_id: str, user: UserPrincipal):
        approval = security.get_approval(approval_id)
        if approval is None:
            raise NotFoundError("approval not found")
        if approval.principal_id != principal_id(user) and not user.is_admin:
            raise ForbiddenError("approval belongs to another principal")
        return approval

    @router.post("/approvals/{approval_id}/approve", response_model=ApprovalDto)
    def approve(
        approval_id: str,
        body: ApprovalDecision | None = None,
        user: UserPrincipal = Depends(current_user),
    ) -> ApprovalDto:
        owned_approval(approval_id, user)
        security.approve(approval_id)
        approval = security.get_approval(approval_id)
        if approval is None:
            raise NotFoundError("approval not found")
        return approval_dto(approval)

    @router.post("/approvals/{approval_id}/deny", response_model=ApprovalDto)
    def deny(
        approval_id: str,
        body: ApprovalDecision | None = None,
        user: UserPrincipal = Depends(current_user),
    ) -> ApprovalDto:
        owned_approval(approval_id, user)
        security.deny(approval_id)
        approval = security.get_approval(approval_id)
        if approval is None:
            raise NotFoundError("approval not found")
        return approval_dto(approval)

    return router
