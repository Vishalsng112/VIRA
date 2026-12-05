"""Agent definition, task, run and orchestration contracts."""

from __future__ import annotations

from enum import Enum
from typing import Any, Protocol, runtime_checkable

from pydantic import computed_field

from vira_server.core.contracts import StrictModel
from vira_server.identity.contracts import Principal
from vira_server.integrations.contracts import LLMMessage


class AgentMode(str, Enum):
    PRIMARY = "primary"
    SUBAGENT = "subagent"
    ALL = "all"


class AgentDefinition(StrictModel):
    name: str
    description: str
    prompt: str
    mode: AgentMode = AgentMode.SUBAGENT
    policy: str = "chat"
    max_steps: int = 8
    max_tokens: int | None = None
    model: str | None = None
    tools: tuple[str, ...] = ()
    hidden: bool = False
    strategy: str = "react"
    user_id: int | None = None

    @computed_field
    @property
    def agent_id(self) -> str:
        return self.name


class AgentDefinitionCreate(StrictModel):
    name: str
    description: str = ""
    prompt: str
    mode: AgentMode = AgentMode.SUBAGENT
    policy: str = "chat"
    max_steps: int = 8
    max_tokens: int | None = None
    model: str | None = None
    tools: tuple[str, ...] = ()
    hidden: bool = False
    strategy: str = "react"


class AgentDefinitionUpdate(StrictModel):
    description: str | None = None
    prompt: str | None = None
    mode: AgentMode | None = None
    policy: str | None = None
    max_steps: int | None = None
    max_tokens: int | None = None
    model: str | None = None
    tools: tuple[str, ...] | None = None
    hidden: bool | None = None
    strategy: str | None = None


class ChatAttachment(StrictModel):
    filename: str
    content_base64: str
    content_type: str = "application/octet-stream"


class ChatRequest(StrictModel):
    message: str
    agent_id: str | None = "chat"
    conversation_id: str | None = None
    title: str = "Chat"
    organization_id: str | None = None
    workspace_id: str | None = None
    attachments: list[ChatAttachment] = []


class ChatResponse(StrictModel):
    conversation_id: str
    run_id: str
    agent_id: str
    text: str
    status: str = "succeeded"


class TaskRequest(StrictModel):
    message: str
    principal: Principal | None = None
    user_id: int | None = None
    conversation_id: str | None = None
    run_id: str | None = None
    history: list[LLMMessage] = []
    metadata: dict[str, Any] = {}


class RunCreateRequest(StrictModel):
    message: str
    conversation_id: str = ""


class ScheduleCreateRequest(StrictModel):
    agent_id: str
    cron: str
    input: dict[str, Any] = {}
    enabled: bool = True


class SubagentCreateRequest(StrictModel):
    agent_id: str
    message: str


class TaskStep(StrictModel):
    index: int
    tool: str = ""
    input: dict[str, Any] = {}
    output: str = ""
    error: str = ""


class TaskResult(StrictModel):
    text: str
    steps: list[TaskStep] = []
    stopped: str = "final"
    metadata: dict[str, Any] = {}


class PlanStep(StrictModel):
    step_id: str
    goal: str
    tools: tuple[str, ...] = ()
    acceptance: str = ""
    depends_on: tuple[str, ...] = ()
    status: str = "pending"
    result: str = ""
    error: str = ""


class Plan(StrictModel):
    plan_id: str = ""
    goal: str
    steps: list[PlanStep]
    revision: int = 1
    source: str = "model"
    status: str = "active"
    run_id: str = ""
    created_at: str = ""


class Reflection(StrictModel):
    reflection_id: str
    run_id: str = ""
    attempt: int = 1
    failure: str = ""
    lesson: str = ""
    source: str = "model"
    created_at: str = ""


class ReviewResult(StrictModel):
    review_id: str
    run_id: str = ""
    attempt: int = 1
    passed: bool = False
    issues: tuple[str, ...] = ()
    required_fixes: tuple[str, ...] = ()
    source: str = "model"
    summary: str = ""
    created_at: str = ""


class RunStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Run(StrictModel):
    run_id: str
    conversation_id: str
    user_id: int
    status: RunStatus = RunStatus.QUEUED
    agent_id: str = ""
    result: str = ""
    error: str = ""
    parent_run_id: str = ""
    depth: int = 0
    checkpoint_id: str = ""
    branch_of_run_id: str = ""
    created_at: str = ""
    updated_at: str = ""


class RunCheckpoint(StrictModel):
    checkpoint_id: str
    run_id: str
    conversation_id: str = ""
    branch_id: str = ""
    step_index: int = 0
    reason: str = ""
    strategy: str = ""
    messages: list[LLMMessage] = []
    steps: list[TaskStep] = []
    plan: Plan | None = None
    metadata: dict[str, Any] = {}
    created_at: str = ""


class RunBranchRequest(StrictModel):
    message: str
    workspace_id: str | None = None
    organization_id: str | None = None


class RunEvent(StrictModel):
    run_id: str
    sequence: int
    event_type: str
    payload: dict[str, Any] = {}


class Schedule(StrictModel):
    schedule_id: str
    user_id: int = 0
    agent_id: str
    cron: str
    enabled: bool = True
    input: dict[str, Any] = {}
    last_run_at: str = ""
    next_run_at: str = ""


class Lesson(StrictModel):
    lesson_id: str
    user_id: int
    agent_id: str = ""
    content: str
    created_at: str = ""


class LessonCreateRequest(StrictModel):
    content: str
    agent_id: str = ""


class VerificationResult(StrictModel):
    run_id: str
    verified: bool
    checks: dict[str, bool] = {}
    detail: str = ""


class Todo(StrictModel):
    todo_id: str
    run_id: str
    content: str
    status: str = "open"
    created_at: str = ""


class TodoCreateRequest(StrictModel):
    content: str


class Question(StrictModel):
    question_id: str
    run_id: str
    header: str
    body: str = ""
    status: str = "open"
    created_at: str = ""


class QuestionCreateRequest(StrictModel):
    header: str
    body: str = ""


class PromptVersion(StrictModel):
    version_id: str
    agent_id: str
    version: int
    prompt: str
    created_at: str = ""


class MailboxMessage(StrictModel):
    message_id: str
    sender_id: str
    recipient_id: str
    content: str
    created_at: str = ""


class MailboxSendRequest(StrictModel):
    recipient_id: str
    content: str
    sender_id: str = ""


class WorkflowStep(StrictModel):
    step_id: str
    workflow_id: str
    index: int
    status: str = "pending"
    payload: dict[str, Any] = {}


class Workflow(StrictModel):
    workflow_id: str
    user_id: int
    status: str = "pending"
    input: dict[str, Any] = {}
    steps: list[WorkflowStep] = []
    created_at: str = ""
    updated_at: str = ""


class WorkflowCreateRequest(StrictModel):
    steps: list[dict[str, Any]] = []
    input: dict[str, Any] = {}


class Conversation(StrictModel):
    conversation_id: str
    id: str = ""
    user_id: int
    title: str = ""
    active_branch_id: str = ""
    active_head_message_id: str = ""
    created_at: str = ""
    updated_at: str = ""


class ConversationBranch(StrictModel):
    branch_id: str
    conversation_id: str
    parent_branch_id: str = ""
    forked_from_message_id: str = ""
    created_at: str = ""


class ConversationMessage(StrictModel):
    message_id: str
    id: str = ""
    conversation_id: str
    role: str
    content: str
    parent_message_id: str = ""
    branch_id: str = ""
    revision: int = 1
    status: str = "active"
    edited_at: str = ""
    created_at: str = ""


class ConversationCreateRequest(StrictModel):
    title: str = ""


class ConversationMessageRequest(StrictModel):
    content: str
    workspace_id: str | None = None


class ConversationEditRequest(StrictModel):
    content: str


class ConversationForkRequest(StrictModel):
    message_id: str
    title: str = ""


class ConversationBranchRequest(StrictModel):
    branch_id: str


class ConversationRegenerateRequest(StrictModel):
    agent_id: str = "chat"
    workspace_id: str | None = None
    organization_id: str | None = None


class AgentMetrics(StrictModel):
    runs: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    running: int = 0
    tool_calls: int = 0


@runtime_checkable
class AgentRuntime(Protocol):
    async def execute(self, definition: AgentDefinition, request: TaskRequest) -> TaskResult: ...


@runtime_checkable
class AgentService(Protocol):
    async def start_run(self, request: TaskRequest, agent_id: str) -> Run: ...

    def get_run(self, run_id: str, user_id: int) -> Run: ...

    def append_event(self, event: RunEvent) -> None: ...

    def cancel(self, run_id: str) -> bool: ...
