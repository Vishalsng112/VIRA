"""Agent definitions, runs, events and schedule HTTP routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from vira_server.agent.contracts import (
    AgentDefinition,
    AgentDefinitionCreate,
    AgentDefinitionUpdate,
    AgentMetrics,
    ChatRequest,
    ChatResponse,
    Conversation,
    ConversationBranch,
    ConversationCreateRequest,
    ConversationEditRequest,
    ConversationForkRequest,
    ConversationMessage,
    ConversationMessageRequest,
    ConversationRegenerateRequest,
    Lesson,
    LessonCreateRequest,
    MailboxMessage,
    MailboxSendRequest,
    PromptVersion,
    Question,
    QuestionCreateRequest,
    Run,
    RunBranchRequest,
    RunCheckpoint,
    RunCreateRequest,
    RunEvent,
    Schedule,
    ScheduleCreateRequest,
    SubagentCreateRequest,
    TaskRequest,
    Todo,
    TodoCreateRequest,
    VerificationResult,
    Workflow,
    WorkflowCreateRequest,
)
from vira_server.agent.service import AgentService
from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import NotFoundError
from vira_server.execution.contracts import WorkspaceCreateRequest
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService


def _resolve_workspace(
    workspaces,
    user: UserPrincipal,
    workspace_id: str | None,
    organization_id: str | None = None,
) -> str | None:
    if workspaces is None:
        return workspace_id
    if workspace_id:
        return workspaces.get(workspace_id, user.user_id).workspace_id
    existing = workspaces.list_for_user(user.user_id)
    if existing:
        return existing[0].workspace_id
    try:
        return workspaces.create(WorkspaceCreateRequest(
            user_id=user.user_id,
            name="Chat",
            organization_id=organization_id,
        )).workspace_id
    except OSError:
        return None


def build_agent_router(
    identity: IdentityService,
    agents: AgentService,
    workspaces=None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    @router.get("/agents", response_model=list[AgentDefinition])
    def list_agents(user: UserPrincipal = Depends(current_user)) -> list[AgentDefinition]:
        return agents.list_definitions(user.user_id, is_admin=user.is_admin)

    @router.post("/agents", response_model=AgentDefinition)
    def create_agent(
        body: AgentDefinitionCreate,
        user: UserPrincipal = Depends(current_user),
    ) -> AgentDefinition:
        return agents.create_agent(body, user.user_id)

    @router.patch("/agents/{agent_id}", response_model=AgentDefinition)
    def update_agent(
        agent_id: str,
        body: AgentDefinitionUpdate,
        user: UserPrincipal = Depends(current_user),
    ) -> AgentDefinition:
        return agents.update_agent(
            agent_id, body, user.user_id, is_admin=user.is_admin)

    @router.delete("/agents/{agent_id}")
    def delete_agent(
        agent_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": agents.delete_agent(
            agent_id, user.user_id, is_admin=user.is_admin)}

    @router.post("/agents/{agent_id}/runs", response_model=Run)
    async def create_run(
        agent_id: str,
        body: RunCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Run:
        return await agents.run(agent_id, TaskRequest(
            message=body.message,
            principal=user,
            user_id=user.user_id,
            conversation_id=body.conversation_id,
        ))

    @router.post("/agents/{agent_id}/runs/stream")
    async def stream_run(
        agent_id: str,
        body: RunCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> StreamingResponse:
        async def events():
            async for event in agents.stream(agent_id, TaskRequest(
                message=body.message,
                principal=user,
                user_id=user.user_id,
                conversation_id=body.conversation_id,
            )):
                yield f"data: {event.model_dump_json()}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    @router.get("/runs/metrics", response_model=AgentMetrics)
    def run_metrics(user: UserPrincipal = Depends(current_user)) -> AgentMetrics:
        return agents.metrics(user.user_id)

    @router.post("/conversations", response_model=Conversation)
    def create_conversation(
        body: ConversationCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Conversation:
        return agents.create_conversation(user.user_id, body.title)

    @router.delete("/conversations")
    def delete_all_conversations(
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, int]:
        return {"deleted": agents.delete_all_conversations(user.user_id)}

    @router.get("/conversations", response_model=list[Conversation])
    def list_conversations(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[Conversation]:
        return agents.list_conversations(user.user_id, limit)

    @router.get("/conversations/{conversation_id}", response_model=Conversation)
    def get_conversation(
        conversation_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Conversation:
        conversation = agents.get_conversation(conversation_id, user.user_id)
        if conversation is None:
            raise NotFoundError("conversation not found")
        return conversation

    @router.delete("/conversations/{conversation_id}")
    def delete_conversation(
        conversation_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": agents.delete_conversation(
            conversation_id, user.user_id
        )}

    @router.get(
        "/conversations/{conversation_id}/messages",
        response_model=list[ConversationMessage],
    )
    def list_conversation_messages(
        conversation_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[ConversationMessage]:
        if agents.get_conversation(conversation_id, user.user_id) is None:
            raise NotFoundError("conversation not found")
        return agents.list_conversation_messages(conversation_id)

    @router.patch(
        "/conversations/{conversation_id}",
        response_model=Conversation,
    )
    def update_conversation(
        conversation_id: str,
        body: ConversationCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Conversation:
        conversation = agents.update_conversation_title(
            conversation_id, user.user_id, body.title)
        if conversation is None:
            raise NotFoundError("conversation not found")
        return conversation

    @router.get(
        "/conversations/{conversation_id}/branches",
        response_model=list[ConversationBranch],
    )
    def list_conversation_branches(
        conversation_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[ConversationBranch]:
        return agents.list_conversation_branches(
            conversation_id, user.user_id)

    @router.post(
        "/conversations/{conversation_id}/messages/{message_id}/edit",
        response_model=ConversationMessage,
    )
    def edit_conversation_message(
        conversation_id: str,
        message_id: str,
        body: ConversationEditRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> ConversationMessage:
        return agents.edit_conversation_message(
            conversation_id, user.user_id, message_id, body.content)

    @router.post(
        "/conversations/{conversation_id}/messages/{message_id}/revert",
        response_model=Conversation,
    )
    def revert_conversation(
        conversation_id: str,
        message_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Conversation:
        return agents.revert_conversation(
            conversation_id, user.user_id, message_id)

    @router.post(
        "/conversations/{conversation_id}/branches/{branch_id}/activate",
        response_model=Conversation,
    )
    def activate_conversation_branch(
        conversation_id: str,
        branch_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Conversation:
        return agents.switch_conversation_branch(
            conversation_id, user.user_id, branch_id)

    @router.post(
        "/conversations/{conversation_id}/messages/{message_id}/regenerate",
        response_model=ConversationMessage,
    )
    async def regenerate_conversation_message(
        conversation_id: str,
        message_id: str,
        body: ConversationRegenerateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> ConversationMessage:
        return await agents.regenerate_conversation_message(
            conversation_id,
            user.user_id,
            message_id,
            agent_id=body.agent_id,
            principal=user,
            organization_id=body.organization_id,
            workspace_id=_resolve_workspace(
                workspaces,
                user,
                body.workspace_id,
                body.organization_id,
            ),
        )

    @router.post(
        "/conversations/{conversation_id}/fork",
        response_model=Conversation,
    )
    def fork_conversation(
        conversation_id: str,
        body: ConversationForkRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Conversation:
        return agents.fork_conversation(
            conversation_id,
            user.user_id,
            body.message_id,
            body.title,
        )

    @router.post(
        "/conversations/{conversation_id}/chat",
        response_model=ConversationMessage,
    )
    async def chat_conversation(
        conversation_id: str,
        body: ConversationMessageRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> ConversationMessage:
        return await agents.chat_conversation(
            conversation_id,
            user.user_id,
            body.content,
            principal=user,
            workspace_id=_resolve_workspace(
                workspaces, user, body.workspace_id),
        )

    @router.post("/conversations/{conversation_id}/chat/stream")
    async def stream_conversation(
        conversation_id: str,
        body: ConversationMessageRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> StreamingResponse:
        async def events():
            async for event in agents.stream_conversation(
                conversation_id,
                user.user_id,
                body.content,
                principal=user,
                workspace_id=_resolve_workspace(
                    workspaces, user, body.workspace_id),
            ):
                yield f"data: {event.model_dump_json()}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    @router.get("/runs", response_model=list[Run])
    def list_runs(
        limit: int = Query(default=50, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[Run]:
        return agents.list_runs(user.user_id, limit)

    @router.get("/runs/{run_id}", response_model=Run)
    def get_run(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Run:
        run = agents.get_run(run_id, user.user_id)
        if run is None:
            raise NotFoundError("run not found")
        return run

    @router.get("/runs/{run_id}/timeline")
    def run_timeline(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        if agents.get_run(run_id, user.user_id) is None:
            raise NotFoundError("run not found")
        return agents.timeline(run_id)

    @router.get(
        "/runs/{run_id}/checkpoints",
        response_model=list[RunCheckpoint],
    )
    def list_run_checkpoints(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[RunCheckpoint]:
        if agents.get_run(run_id, user.user_id) is None:
            raise NotFoundError("run not found")
        return agents.store.list_checkpoints(run_id)

    @router.post(
        "/runs/{run_id}/checkpoints/{checkpoint_id}/branch",
        response_model=Run,
    )
    async def branch_run_checkpoint(
        run_id: str,
        checkpoint_id: str,
        body: RunBranchRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Run:
        return await agents.branch_from_checkpoint(
            run_id,
            checkpoint_id,
            user.user_id,
            body.message,
            principal=user,
            workspace_id=_resolve_workspace(
                workspaces,
                user,
                body.workspace_id,
                body.organization_id,
            ),
            organization_id=body.organization_id,
        )

    @router.get("/runs/{run_id}/verify", response_model=VerificationResult)
    def verify_run(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> VerificationResult:
        return agents.verify(run_id, user.user_id)

    @router.post("/runs/{run_id}/todos", response_model=Todo)
    def add_todo(
        run_id: str,
        body: TodoCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Todo:
        if agents.get_run(run_id, user.user_id) is None:
            raise NotFoundError("run not found")
        return agents.add_todo(run_id, body.content)

    @router.get("/runs/{run_id}/todos", response_model=list[Todo])
    def list_todos(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[Todo]:
        if agents.get_run(run_id, user.user_id) is None:
            raise NotFoundError("run not found")
        return agents.list_todos(run_id)

    @router.post("/todos/{todo_id}/complete")
    def complete_todo(
        todo_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"completed": agents.complete_todo(todo_id)}

    @router.post("/runs/{run_id}/questions", response_model=Question)
    def add_question(
        run_id: str,
        body: QuestionCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Question:
        if agents.get_run(run_id, user.user_id) is None:
            raise NotFoundError("run not found")
        return agents.add_question(run_id, body.header, body.body)

    @router.get("/runs/{run_id}/questions", response_model=list[Question])
    def list_questions(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[Question]:
        if agents.get_run(run_id, user.user_id) is None:
            raise NotFoundError("run not found")
        return agents.list_questions(run_id)

    @router.get("/runs/{run_id}/events", response_model=list[RunEvent])
    def list_events(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[RunEvent]:
        if agents.get_run(run_id, user.user_id) is None:
            raise NotFoundError("run not found")
        return agents.list_events(run_id)

    @router.post("/runs/{run_id}/cancel")
    def cancel_run(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        if agents.get_run(run_id, user.user_id) is None:
            raise NotFoundError("run not found")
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

    @router.post("/runs/{run_id}/subagents", response_model=Run)
    async def run_subagent(
        run_id: str,
        body: SubagentCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Run:
        run = await agents.run_subagent(
            run_id,
            body.agent_id,
            body.message,
            user.user_id,
            user,
        )
        if run is None:
            raise NotFoundError("run not found")
        return run

    @router.get("/lessons", response_model=list[Lesson])
    def list_lessons(
        limit: int = Query(default=100, ge=1, le=500),
        user: UserPrincipal = Depends(current_user),
    ) -> list[Lesson]:
        return agents.list_lessons(user.user_id, limit)

    @router.post("/lessons", response_model=Lesson)
    def add_lesson(
        body: LessonCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Lesson:
        return agents.add_lesson(user.user_id, body.content, body.agent_id)

    @router.get("/agents/{agent_id}/prompts", response_model=list[PromptVersion])
    def prompt_history(
        agent_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[PromptVersion]:
        return agents.prompt_history(
            agent_id,
            user.user_id,
            is_admin=user.is_admin,
        )

    @router.post("/mailbox", response_model=MailboxMessage)
    def send_mail(
        body: MailboxSendRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> MailboxMessage:
        return agents.send_mail(
            body.sender_id or str(user.user_id),
            body.recipient_id,
            body.content,
        )

    @router.get("/mailbox", response_model=list[MailboxMessage])
    def list_mail(
        recipient_id: str = Query(default=""),
        user: UserPrincipal = Depends(current_user),
    ) -> list[MailboxMessage]:
        return agents.list_mail(recipient_id or str(user.user_id))

    @router.post("/workflows", response_model=Workflow)
    def create_workflow(
        body: WorkflowCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Workflow:
        return agents.create_workflow(user.user_id, body.steps, body.input)

    @router.get("/workflows/{workflow_id}", response_model=Workflow)
    def get_workflow(
        workflow_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Workflow:
        workflow = agents.get_workflow(workflow_id, user.user_id)
        if workflow is None:
            raise NotFoundError("workflow not found")
        return workflow

    @router.post("/workflows/{workflow_id}/advance", response_model=Workflow)
    def advance_workflow(
        workflow_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Workflow:
        workflow = agents.advance_workflow(workflow_id, user.user_id)
        if workflow is None:
            raise NotFoundError("workflow not found")
        return workflow

    @router.post("/schedules/run-due", response_model=list[Run])
    async def run_due_schedules(
        user: UserPrincipal = Depends(current_user),
    ) -> list[Run]:
        return await agents.run_due_schedules()

    @router.get("/schedules", response_model=list[Schedule])
    def list_schedules(user: UserPrincipal = Depends(current_user)) -> list[Schedule]:
        return agents.list_schedules(user.user_id)

    @router.post("/schedules", response_model=Schedule)
    def create_schedule(
        body: ScheduleCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Schedule:
        return agents.create_schedule(
            user.user_id,
            body.agent_id,
            body.cron,
            body.input,
            body.enabled,
        )

    return router


def build_chat_router(
    identity: IdentityService,
    agents: AgentService,
    workspaces=None,
) -> APIRouter:
    router = APIRouter()
    current_user = current_user_dependency(identity)

    @router.post("/chat", response_model=ChatResponse)
    @router.post("/api/v1/chat", response_model=ChatResponse)
    async def chat(
        body: ChatRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> ChatResponse:
        return await agents.chat(
            body.agent_id or "chat",
            user.user_id,
            body.message,
            principal=user,
            conversation_id=body.conversation_id,
            title=body.title,
            organization_id=body.organization_id,
            workspace_id=_resolve_workspace(
                workspaces,
                user,
                body.workspace_id,
                body.organization_id,
            ),
            attachments=body.attachments,
        )

    @router.post("/chat/stream")
    async def chat_stream(
        body: ChatRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> StreamingResponse:
        conversation_id = body.conversation_id
        if conversation_id is None:
            conversation = agents.create_conversation(user.user_id, body.title)
            conversation_id = conversation.conversation_id

        async def events():
            async for event in agents.stream_conversation(
                conversation_id,
                user.user_id,
                body.message,
                agent_id=body.agent_id or "chat",
                principal=user,
                organization_id=body.organization_id,
                workspace_id=_resolve_workspace(
                    workspaces,
                    user,
                    body.workspace_id,
                    body.organization_id,
                ),
                attachments=body.attachments,
            ):
                yield f"data: {event.model_dump_json()}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    @router.post("/api/v1/chat/stream")
    async def legacy_chat_stream(
        body: ChatRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> StreamingResponse:
        conversation_id = body.conversation_id
        if conversation_id is None:
            conversation = agents.create_conversation(user.user_id, body.title)
            conversation_id = conversation.conversation_id

        async def events():
            text = ""
            run_id = ""
            try:
                async for event in agents.stream_conversation(
                    conversation_id,
                    user.user_id,
                    body.message,
                    agent_id=body.agent_id or "chat",
                    principal=user,
                    organization_id=body.organization_id,
                    workspace_id=_resolve_workspace(
                        workspaces,
                        user,
                        body.workspace_id,
                        body.organization_id,
                    ),
                    attachments=body.attachments,
                ):
                    if event.run_id:
                        run_id = event.run_id
                    if event.event_type == "llm.response":
                        chunk = str(event.payload.get("text") or "")
                        if chunk:
                            text = chunk
                            yield json.dumps({
                                "type": "assistant_delta",
                                "text": chunk,
                                "run_id": run_id,
                            }) + "\n"
                    elif event.event_type == "run.finished":
                        text = str(event.payload.get("text") or text)
                    else:
                        yield json.dumps({
                            "type": event.event_type,
                            "run_id": run_id,
                            **event.payload,
                        }) + "\n"
                yield json.dumps({
                    "type": "done",
                    "response": text,
                    "run_id": run_id,
                }) + "\n"
            except Exception as exc:
                yield json.dumps({
                    "type": "error",
                    "message": str(exc),
                    "run_id": run_id,
                }) + "\n"

        return StreamingResponse(events(), media_type="application/x-ndjson")

    return router
