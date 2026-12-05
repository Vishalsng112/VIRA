"""Agent definitions, runs, streams, schedules and orchestration service."""

from __future__ import annotations

import asyncio
import base64
import binascii
import re
from datetime import datetime, timezone

from vira_server.agent.contracts import (
    AgentDefinition,
    AgentMetrics,
    AgentMode,
    Conversation,
    ConversationBranch,
    ConversationMessage,
    Lesson,
    MailboxMessage,
    PromptVersion,
    Question,
    Run,
    RunEvent,
    RunStatus,
    Schedule,
    TaskRequest,
    Todo,
    VerificationResult,
    Workflow,
)
from vira_server.agent.definitions import builtin_definitions
from vira_server.knowledge.ingest import IngestionError, extract_text
from vira_server.agent.profiles import ProfileCatalog
from vira_server.agent.runtime import AgentRuntime
from vira_server.agent.scheduler import cron_matches
from vira_server.agent.strategies import STRATEGIES
from vira_server.agent.store import AgentStore
from vira_server.core.contracts import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from vira_server.integrations.contracts import LLMMessage, LLMRole
from vira_server.platform.settings import ServerSettings

_NAME = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")

DEFAULT_DEFINITION = AgentDefinition(
    name="assistant",
    description="Default VIRA assistant",
    prompt="Answer the user clearly and use tools when useful.",
    mode=AgentMode.PRIMARY,
    policy="chat",
    max_steps=12,
    strategy="react",
)


class AgentService:
    def __init__(
        self,
        store: AgentStore,
        runtime: AgentRuntime,
        settings: ServerSettings | None = None,
        catalog: ProfileCatalog | None = None,
    ) -> None:
        self.store = store
        self.runtime = runtime
        self.settings = settings or ServerSettings()
        self.catalog = catalog or ProfileCatalog()
        self.outbox = None
        self._normalized_tools = False
        self.runtime.subagent_runner = self.run_subagent
        self.runtime.definition_provider = self.list_definitions

    def _ensure_tool_migration(self) -> None:
        if self._normalized_tools:
            return
        self._normalized_tools = True
        self.store.normalize_tool_names()

    def list_definitions(
        self,
        user_id: int | None = None,
        is_admin: bool = False,
    ) -> list[AgentDefinition]:
        self._ensure_tool_migration()
        definitions = self.store.list_definitions()
        known = {definition.name for definition in definitions}
        seed = [
            DEFAULT_DEFINITION,
            *self.catalog.list(),
            *builtin_definitions(),
        ]
        for definition in seed:
            if definition.name not in known:
                self.store.upsert_definition(definition)
                definitions.append(definition)
        if not definitions:
            definitions = seed
        if user_id is None or is_admin:
            return definitions
        builtins = self._builtin_names()
        return [
            definition for definition in definitions
            if definition.name in builtins or definition.user_id in (0, user_id)
        ]

    def _can_manage(
        self,
        definition: AgentDefinition,
        user_id: int,
        is_admin: bool = False,
    ) -> bool:
        if is_admin:
            return True
        if definition.user_id == 0:
            return True
        if definition.user_id is None:
            return definition.name in self._builtin_names()
        return definition.user_id == user_id

    def create_agent(
        self,
        request,
        user_id: int = 0,
    ) -> AgentDefinition:
        name = request.name.strip().lower()
        if not _NAME.match(name):
            raise ValidationError("agent name must use lowercase letters, digits, _ or -")
        if self.store.get_definition(name) is not None or name in self._builtin_names():
            raise ConflictError(f"agent already exists: {name}")
        definition = AgentDefinition(
            name=name,
            description=request.description,
            prompt=request.prompt,
            mode=request.mode,
            policy=request.policy,
            max_steps=request.max_steps,
            max_tokens=request.max_tokens,
            model=request.model,
            tools=request.tools,
            hidden=request.hidden,
            strategy=request.strategy,
            user_id=user_id,
        )
        self._validate_definition(definition)
        self.store.upsert_definition(definition)
        self._emit("agent.definition.created", {
            "agent_id": name,
            "user_id": user_id,
        })
        return self.store.get_definition(name) or definition

    def update_agent(
        self,
        agent_id: str,
        request,
        user_id: int = 0,
        is_admin: bool = False,
    ) -> AgentDefinition:
        current = self.store.get_definition(agent_id)
        if current is None:
            current = self.catalog.get(agent_id)
        if current is None and agent_id in self._builtin_names():
            current = self.definition(agent_id)
        if current is None:
            raise NotFoundError("agent not found")
        if not self._can_manage(current, user_id, is_admin):
            raise ForbiddenError("agent belongs to another user")
        updates = {
            key: value for key, value in request.model_dump(exclude_none=True).items()
        }
        definition = current.model_copy(update=updates)
        self._validate_definition(definition)
        self.store.upsert_definition(definition)
        self._emit("agent.definition.updated", {
            "agent_id": definition.name,
            "user_id": user_id,
        })
        return self.store.get_definition(definition.name) or definition

    def delete_agent(
        self,
        agent_id: str,
        user_id: int = 0,
        is_admin: bool = False,
    ) -> bool:
        if agent_id in self._builtin_names() or agent_id == DEFAULT_DEFINITION.name:
            raise ValidationError("built-in agents cannot be deleted")
        current = self.store.get_definition(agent_id)
        if current is None:
            return False
        if not self._can_manage(current, user_id, is_admin):
            raise ForbiddenError("agent belongs to another user")
        deleted = self.store.delete_definition(agent_id)
        if deleted:
            self._emit("agent.definition.deleted", {
                "agent_id": agent_id,
                "user_id": user_id,
            })
        return deleted

    def definition(self, agent_id: str) -> AgentDefinition:
        self._ensure_tool_migration()
        stored = self.store.get_definition(agent_id)
        if stored is not None:
            return stored
        if agent_id in (DEFAULT_DEFINITION.name, ""):
            return DEFAULT_DEFINITION
        return self.catalog.get(agent_id) or DEFAULT_DEFINITION

    def definition_for_user(
        self,
        agent_id: str,
        user_id: int,
        is_admin: bool = False,
    ) -> AgentDefinition:
        definition = self.definition(agent_id)
        if not self._can_manage(definition, user_id, is_admin):
            raise NotFoundError("agent not found")
        return definition

    async def run(
        self,
        agent_id: str,
        request: TaskRequest,
        parent_run_id: str = "",
        depth: int = 0,
        checkpoint_id: str = "",
        branch_of_run_id: str = "",
    ) -> Run:
        definition = self.definition(agent_id)
        if not self._can_manage(
            definition, request.user_id or 0,
            bool(getattr(request.principal, "is_admin", False)),
        ):
            raise ForbiddenError("agent belongs to another user")
        if self.store.get_definition(definition.name) is None:
            self.store.upsert_definition(definition)
        metadata = dict(request.metadata or {})
        if "previous_failure" not in metadata:
            metadata["previous_failure"] = self.store.previous_run_failed(
                request.conversation_id or "",
                request.user_id or 0,
            )
        run = self.store.create_run(
            definition.name if agent_id == "" else agent_id,
            request.user_id or 0,
            request.message,
            request.conversation_id or "",
            parent_run_id=parent_run_id,
            depth=depth,
            checkpoint_id=checkpoint_id,
            branch_of_run_id=branch_of_run_id,
        )
        request = request.model_copy(update={
            "run_id": run.run_id,
            "metadata": {
                **metadata,
                "depth": depth,
                "parent_run_id": parent_run_id,
                "run_id": run.run_id,
            },
        })
        timeout = (
            self.settings.agent_subagent_timeout_seconds
            if parent_run_id
            else self.settings.agent_run_timeout_seconds
        )
        try:
            await asyncio.wait_for(self.runtime.execute(definition, request), timeout)
        except asyncio.TimeoutError:
            self.store.update_run(run.run_id, RunStatus.FAILED, error="run timed out")
            self.store.append_event(run.run_id, "run.failed", {"error": "run timed out"})
        current = self.store.get_run_any(run.run_id)
        self._emit("agent.run.finished", {
            "run_id": run.run_id,
            "agent_id": definition.name,
            "status": current.status.value if current else "unknown",
        })
        if current is not None and current.status == RunStatus.SUCCEEDED:
            capture = getattr(self.runtime.knowledge, "capture_run", None)
            if callable(capture):
                try:
                    capture(
                        current,
                        request.message,
                        (request.metadata or {}).get("organization_id"),
                    )
                except Exception:
                    pass
        return current or run

    async def stream(self, agent_id: str, request: TaskRequest):
        definition = self.definition(agent_id)
        run = self.store.create_run(
            definition.name if agent_id == "" else agent_id,
            request.user_id or 0,
            request.message,
            request.conversation_id or "",
        )
        request = request.model_copy(update={"run_id": run.run_id})
        task = asyncio.create_task(self.runtime.execute(definition, request))
        last_sequence = 0
        while True:
            events = self.store.list_events(run.run_id)
            for event in events:
                if event.sequence > last_sequence:
                    last_sequence = event.sequence
                    yield event
            if task.done():
                break
            await asyncio.sleep(0.02)
        for event in self.store.list_events(run.run_id):
            if event.sequence > last_sequence:
                yield event

    async def run_subagent(
        self,
        parent_run_id: str,
        agent_id: str,
        message: str,
        user_id: int,
        principal=None,
    ) -> Run | None:
        parent = self.store.get_run(parent_run_id, user_id)
        if parent is None:
            return None
        if parent.depth + 1 > self.settings.agent_max_subagent_depth:
            return None
        if self.store.count_children(parent_run_id) >= self.settings.agent_max_subagents_per_run:
            return None
        return await self.run(
            agent_id,
            TaskRequest(
                message=message,
                principal=principal,
                user_id=user_id,
                conversation_id=f"sub:{parent_run_id}",
            ),
            parent_run_id=parent_run_id,
            depth=parent.depth + 1,
        )

    async def branch_from_checkpoint(
        self,
        run_id: str,
        checkpoint_id: str,
        user_id: int,
        message: str,
        *,
        principal=None,
        workspace_id: str | None = None,
        organization_id: str | None = None,
    ) -> Run:
        run = self.store.get_run(run_id, user_id)
        checkpoint = self.store.get_checkpoint(checkpoint_id)
        if run is None or checkpoint is None or checkpoint.run_id != run_id:
            raise NotFoundError("run checkpoint not found")
        if not message.strip():
            raise ValidationError("branch message is required")
        history = [
            item for item in checkpoint.messages
            if item.role.value in {"user", "assistant"}
        ]
        return await self.run(
            run.agent_id,
            TaskRequest(
                message=message,
                principal=principal,
                user_id=user_id,
                conversation_id=(
                    checkpoint.conversation_id or run.conversation_id
                ),
                history=history,
                metadata={
                    **self._run_metadata(organization_id, workspace_id),
                    "checkpoint_id": checkpoint_id,
                    "branch_of_run_id": run_id,
                },
            ),
            parent_run_id=run.parent_run_id,
            depth=run.depth,
            checkpoint_id=checkpoint_id,
            branch_of_run_id=run_id,
        )

    def get_run(self, run_id: str, user_id: int) -> Run | None:
        return self.store.get_run(run_id, user_id)

    def list_runs(self, user_id: int, limit: int = 50) -> list[Run]:
        return self.store.list_runs(user_id, limit)

    def list_events(self, run_id: str) -> list[RunEvent]:
        return self.store.list_events(run_id)

    def list_messages(self, run_id: str) -> list[dict]:
        return self.store.list_messages(run_id)

    def timeline(self, run_id: str) -> dict:
        events = self.store.list_events(run_id)
        run = self.store.get_run_any(run_id)
        return {
            "events": [event.model_dump() for event in events],
            "messages": self.store.list_messages(run_id),
            "todos": [item.model_dump() for item in self.store.list_todos(run_id)],
            "questions": [item.model_dump() for item in self.store.list_questions(run_id)],
            "run": run.model_dump(mode="json") if run else {},
            "timeline": [
                {
                    "type": event.event_type,
                    "seq": event.sequence,
                    "data": event.payload,
                }
                for event in events
            ],
        }

    def metrics(self, user_id: int) -> AgentMetrics:
        return self.store.run_metrics(user_id)

    def run_metrics(self, run_id: str) -> dict:
        run = self.store.get_run_any(run_id)
        events = self.store.list_events(run_id)
        messages = self.store.list_messages(run_id)
        model_calls = [
            event for event in events if event.event_type == "llm.response"
        ]
        tool_events = [
            event for event in events if event.event_type == "tool.call"
        ]
        review_events = [
            event for event in events if event.event_type == "run.review"
        ]
        decision = next(
            (
                event.payload for event in events
                if event.event_type == "run.strategy"
            ),
            None,
        )
        started = next(
            (
                event.payload for event in events
                if event.event_type == "run.started"
            ),
            {},
        )
        finished = next(
            (
                event.payload for event in reversed(events)
                if event.event_type == "run.finished"
            ),
            {},
        )
        retries = sum(
            1 for event in events
            if event.event_type in {"run.replan", "run.reflection"}
        ) + sum(
            1 for event in review_events
            if int(event.payload.get("attempt", 1) or 1) > 1
        )
        input_tokens = sum(
            int(event.payload.get("input_tokens", 0) or 0)
            for event in model_calls
        )
        output_tokens = sum(
            int(event.payload.get("output_tokens", 0) or 0)
            for event in model_calls
        )
        duration_ms = 0.0
        if run is not None and run.created_at and run.updated_at:
            try:
                start = datetime.fromisoformat(run.created_at)
                end = datetime.fromisoformat(run.updated_at)
                duration_ms = max(0.0, (end - start).total_seconds() * 1000)
            except ValueError:
                duration_ms = 0.0
        return {
            "run_id": run_id,
            "status": run.status.value if run else "unknown",
            "events": len(events),
            "messages": len(messages),
            "model_calls": len(model_calls),
            "steps": len(model_calls),
            "tool_calls": len(tool_events),
            "tool_failures": sum(
                1 for event in tool_events
                if event.payload.get("ok") is False
                or bool(event.payload.get("error"))
            ),
            "plans": sum(
                1 for event in events if event.event_type == "run.plan"
            ),
            "plan_steps": sum(
                1 for event in events
                if event.event_type == "plan.step.finished"
            ),
            "plan_failures": sum(
                1 for event in events
                if event.event_type == "plan.step.finished"
                and event.payload.get("status") == "failed"
            ),
            "reviews": len(review_events),
            "review_passes": sum(
                1 for event in review_events if event.payload.get("passed")
            ),
            "review_failures": sum(
                1 for event in review_events if not event.payload.get("passed")
            ),
            "reflections": sum(
                1 for event in events
                if event.event_type == "run.reflection"
            ),
            "retries": retries,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "duration_ms": round(duration_ms, 3),
            "strategy": (
                decision.get("strategy")
                if decision else started.get("strategy", "")
            ),
            "strategy_source": "auto" if decision else "explicit",
            "strategy_reason": decision.get("reason", "") if decision else "",
            "strategy_signals": (
                decision.get("signals", {}) if decision else {}
            ),
            "partial": bool(finished.get("partial")),
        }

    def metrics(self, user_id: int) -> AgentMetrics:
        return self.store.run_metrics(user_id)

    def cancel(self, run_id: str) -> bool:
        return self.store.request_cancel(run_id)

    async def resume(self, run_id: str, user_id: int) -> Run | None:
        run = self.store.get_run(run_id, user_id)
        if run is None:
            return None
        message = self.store.get_run_input(run_id)
        if message is None:
            return None
        self.store.reset_run(run_id)
        definition = self.definition(run.agent_id)
        await self.runtime.execute(
            definition,
            TaskRequest(
                message=message,
                user_id=user_id,
                conversation_id=run.conversation_id,
                run_id=run_id,
            ),
        )
        return self.store.get_run(run_id, user_id)

    def create_conversation(self, user_id: int, title: str = "") -> Conversation:
        return self.store.create_conversation(user_id, title)

    def list_conversations(self, user_id: int, limit: int = 100) -> list[Conversation]:
        return self.store.list_conversations(user_id, limit)

    def get_conversation(self, conversation_id: str, user_id: int) -> Conversation | None:
        return self.store.get_conversation(conversation_id, user_id)

    def list_conversation_messages(self, conversation_id: str) -> list[ConversationMessage]:
        return self.store.list_conversation_messages(conversation_id)

    def delete_conversation(self, conversation_id: str, user_id: int) -> bool:
        return self.store.delete_conversation(conversation_id, user_id)

    def delete_all_conversations(self, user_id: int) -> int:
        return self.store.delete_all_conversations(user_id)

    async def chat(
        self,
        agent_id: str,
        user_id: int,
        content: str,
        principal=None,
        conversation_id: str | None = None,
        title: str = "Chat",
        organization_id: str | None = None,
        workspace_id: str | None = None,
        attachments: tuple | list = (),
    ):
        from vira_server.agent.contracts import ChatResponse

        conversation = (
            self.store.get_conversation(conversation_id, user_id)
            if conversation_id else None
        )
        if conversation is None:
            conversation = self.store.create_conversation(user_id, title)
        message = self._with_attachments(content, attachments)
        history = self._conversation_history(
            conversation.conversation_id, user_id)
        user_message = self.store.add_conversation_message(
            conversation.conversation_id, "user", content
        )
        run = await self.run(agent_id, TaskRequest(
            message=message,
            principal=principal,
            user_id=user_id,
            conversation_id=conversation.conversation_id,
            history=history,
            metadata={
                **self._run_metadata(organization_id, workspace_id),
                "message_id": user_message.message_id,
                "branch_id": user_message.branch_id,
            },
        ))
        text = run.result or run.error
        self.store.add_conversation_message(
            conversation.conversation_id, "assistant", text
        )
        return ChatResponse(
            conversation_id=conversation.conversation_id,
            run_id=run.run_id,
            agent_id=run.agent_id,
            text=text,
            status=run.status.value,
        )

    async def chat_conversation(
        self,
        conversation_id: str,
        user_id: int,
        content: str,
        agent_id: str = "assistant",
        principal=None,
        organization_id: str | None = None,
        workspace_id: str | None = None,
        attachments: tuple | list = (),
    ) -> ConversationMessage:
        conversation = self.store.get_conversation(conversation_id, user_id)
        if conversation is None:
            from vira_server.core.contracts import NotFoundError

            raise NotFoundError("conversation not found")
        message = self._with_attachments(content, attachments)
        history = self._conversation_history(conversation_id, user_id)
        user_message = self.store.add_conversation_message(
            conversation_id, "user", content
        )
        run = await self.run(agent_id, TaskRequest(
            message=message,
            principal=principal,
            user_id=user_id,
            conversation_id=conversation_id,
            history=history,
            metadata={
                **self._run_metadata(organization_id, workspace_id),
                "message_id": user_message.message_id,
                "branch_id": user_message.branch_id,
            },
        ))
        return self.store.add_conversation_message(
            conversation_id,
            "assistant",
            run.result or run.error,
        )

    async def stream_conversation(
        self,
        conversation_id: str,
        user_id: int,
        content: str,
        agent_id: str = "assistant",
        principal=None,
        organization_id: str | None = None,
        workspace_id: str | None = None,
        attachments: tuple | list = (),
    ):
        conversation = self.store.get_conversation(conversation_id, user_id)
        if conversation is None:
            from vira_server.core.contracts import NotFoundError

            raise NotFoundError("conversation not found")
        message = self._with_attachments(content, attachments)
        history = self._conversation_history(conversation_id, user_id)
        user_message = self.store.add_conversation_message(
            conversation_id, "user", content
        )
        text = ""
        async for event in self.stream(agent_id, TaskRequest(
            message=message,
            principal=principal,
            user_id=user_id,
            conversation_id=conversation_id,
            history=history,
            metadata={
                **self._run_metadata(organization_id, workspace_id),
                "message_id": user_message.message_id,
                "branch_id": user_message.branch_id,
            },
        )):
            if event.event_type == "llm.response":
                text = str(event.payload.get("text") or text)
            yield event
        self.store.add_conversation_message(conversation_id, "assistant", text)

    def add_todo(self, run_id: str, content: str) -> Todo:
        return self.store.add_todo(run_id, content)

    def list_todos(self, run_id: str) -> list[Todo]:
        return self.store.list_todos(run_id)

    def complete_todo(self, todo_id: str) -> bool:
        return self.store.update_todo(todo_id, "done")

    def add_question(self, run_id: str, header: str, body: str) -> Question:
        return self.store.add_question(run_id, header, body)

    def list_questions(self, run_id: str) -> list[Question]:
        return self.store.list_questions(run_id)

    def add_lesson(self, user_id: int, content: str, agent_id: str = "") -> Lesson:
        return self.store.add_lesson(user_id, content, agent_id)

    def list_lessons(self, user_id: int, limit: int = 100) -> list[Lesson]:
        return self.store.list_lessons(user_id, limit)

    def prompt_history(
        self,
        agent_id: str,
        user_id: int | None = None,
        is_admin: bool = False,
    ) -> list[PromptVersion]:
        if user_id is not None:
            self.definition_for_user(agent_id, user_id, is_admin)
        return self.store.prompt_history(agent_id)

    def verify(self, run_id: str, user_id: int) -> VerificationResult:
        run = self.store.get_run(run_id, user_id)
        if run is None:
            return VerificationResult(run_id=run_id, verified=False, detail="run not found")
        events = self.store.list_events(run_id)
        types = {event.event_type for event in events}
        checks = {
            "succeeded": run.status is RunStatus.SUCCEEDED,
            "has_result": bool(run.result),
            "started": "run.started" in types,
            "finished": "run.finished" in types,
            "tools_ok": all(
                event.payload.get("ok", True)
                for event in events if event.event_type == "tool.call"
            ),
        }
        return VerificationResult(
            run_id=run_id,
            verified=all(checks.values()),
            checks=checks,
            detail="all checks passed" if all(checks.values()) else "verification failed",
        )

    def send_mail(self, sender_id: str, recipient_id: str, content: str) -> MailboxMessage:
        return self.store.send_mail(sender_id, recipient_id, content)

    def list_mail(self, recipient_id: str) -> list[MailboxMessage]:
        return self.store.list_mail(recipient_id)

    def create_workflow(self, user_id: int, steps: list[dict], input_data: dict) -> Workflow:
        return self.store.create_workflow(user_id, steps, input_data)

    def get_workflow(self, workflow_id: str, user_id: int) -> Workflow | None:
        return self.store.get_workflow(workflow_id, user_id)

    def list_workflows(self, user_id: int, limit: int = 100) -> list[Workflow]:
        return self.store.list_workflows(user_id, limit)

    def advance_workflow(self, workflow_id: str, user_id: int) -> Workflow | None:
        return self.store.advance_workflow(workflow_id, user_id)

    def set_workflow_status(self, workflow_id: str, user_id: int, status: str) -> Workflow | None:
        return self.store.set_workflow_status(workflow_id, user_id, status)

    async def run_schedule(self, schedule_id: str, user_id: int) -> Run | None:
        schedule = next(
            (
                item for item in self.store.list_schedules(user_id)
                if item.schedule_id == schedule_id
            ),
            None,
        )
        if schedule is None:
            return None
        message = str(schedule.input.get("message") or "Scheduled task")
        run = await self.run(schedule.agent_id, TaskRequest(
            message=message,
            user_id=user_id,
            conversation_id=f"schedule:{schedule.schedule_id}",
        ))
        self.store.mark_schedule_run(schedule.schedule_id)
        return run

    def create_schedule(
        self,
        user_id: int,
        agent_id: str,
        cron: str,
        input_data: dict,
        enabled: bool = True,
    ) -> Schedule:
        definition = self.definition(agent_id)
        if not self._can_manage(definition, user_id):
            raise ForbiddenError("agent belongs to another user")
        sanitized = {
            key: value for key, value in (input_data or {}).items()
            if key != "user_id"
        }
        return self.store.create_schedule(
            user_id, agent_id, cron, sanitized, enabled)

    def list_schedules(self, user_id: int) -> list[Schedule]:
        return self.store.list_schedules(user_id)

    def set_schedule_enabled(self, schedule_id: str, user_id: int, enabled: bool) -> bool:
        return self.store.set_schedule_enabled(schedule_id, user_id, enabled)

    def delete_schedule(self, schedule_id: str, user_id: int) -> bool:
        return self.store.delete_schedule(schedule_id, user_id)

    async def run_due_schedules(self, now: datetime | None = None) -> list[Run]:
        moment = now or datetime.now(timezone.utc)
        runs = []
        for schedule in self.store.list_all_schedules():
            if schedule.last_run_at and schedule.last_run_at[:16] == moment.isoformat()[:16]:
                continue
            if not cron_matches(schedule.cron, moment):
                continue
            message = str(schedule.input.get("message") or "Scheduled task")
            run = await self.run(
                schedule.agent_id,
                TaskRequest(
                    message=message,
                    user_id=schedule.user_id,
                    conversation_id=f"schedule:{schedule.schedule_id}",
                ),
            )
            self.store.mark_schedule_run(schedule.schedule_id)
            runs.append(run)
        return runs

    def export_user_data(self, user_id: int) -> dict:
        return {
            "runs": [run.model_dump() for run in self.list_runs(user_id, limit=1000)],
            "schedules": [schedule.model_dump() for schedule in self.list_schedules(user_id)],
            "lessons": [lesson.model_dump() for lesson in self.list_lessons(user_id)],
        }

    def delete_user_data(self, user_id: int) -> dict[str, int]:
        return self.store.delete_user_data(user_id)

    def update_conversation_title(
        self,
        conversation_id: str,
        user_id: int,
        title: str,
    ) -> Conversation | None:
        return self.store.update_conversation_title(
            conversation_id, user_id, title)

    def list_conversation_branches(
        self,
        conversation_id: str,
        user_id: int,
    ) -> list[ConversationBranch]:
        if self.store.get_conversation(conversation_id, user_id) is None:
            raise NotFoundError("conversation not found")
        return self.store.list_conversation_branches(conversation_id)

    async def regenerate_conversation_message(
        self,
        conversation_id: str,
        user_id: int,
        message_id: str,
        *,
        agent_id: str = "chat",
        principal=None,
        organization_id: str | None = None,
        workspace_id: str | None = None,
    ) -> ConversationMessage:
        conversation = self.store.get_conversation(conversation_id, user_id)
        if conversation is None:
            raise NotFoundError("conversation not found")
        assistant = self.store.get_conversation_message(
            conversation_id, message_id)
        if assistant is None:
            raise NotFoundError("conversation message not found")
        if assistant.role != "assistant" or not assistant.parent_message_id:
            raise ValidationError("regenerate requires an assistant message")
        path = self.store.conversation_path_to_message(
            conversation_id, assistant.parent_message_id)
        if not path or path[-1].message_id != assistant.parent_message_id:
            raise NotFoundError("parent message not found")
        user_message = path[-1]
        history = self._message_history(path[:-1])
        branch = self.store.create_conversation_branch(
            conversation_id,
            parent_branch_id=assistant.branch_id,
            forked_from_message_id=user_message.message_id,
        )
        run = await self.run(agent_id, TaskRequest(
            message=user_message.content,
            principal=principal,
            user_id=user_id,
            conversation_id=conversation_id,
            history=history,
            metadata={
                **self._run_metadata(organization_id, workspace_id),
                "message_id": user_message.message_id,
                "branch_id": branch.branch_id,
            },
        ))
        return self.store.add_conversation_message(
            conversation_id,
            "assistant",
            run.result or run.error,
            parent_message_id=user_message.message_id,
            branch_id=branch.branch_id,
        )

    def edit_conversation_message(
        self,
        conversation_id: str,
        user_id: int,
        message_id: str,
        content: str,
    ) -> ConversationMessage:
        message = self.store.edit_conversation_message(
            conversation_id, user_id, message_id, content)
        if message is None:
            raise NotFoundError("conversation message not found")
        return message

    def revert_conversation(
        self,
        conversation_id: str,
        user_id: int,
        message_id: str,
    ) -> Conversation:
        conversation = self.store.revert_conversation(
            conversation_id, user_id, message_id)
        if conversation is None:
            raise NotFoundError("conversation message not found")
        return conversation

    def switch_conversation_branch(
        self,
        conversation_id: str,
        user_id: int,
        branch_id: str,
    ) -> Conversation:
        conversation = self.store.switch_conversation_branch(
            conversation_id, user_id, branch_id)
        if conversation is None:
            raise NotFoundError("conversation branch not found")
        return conversation

    def fork_conversation(
        self,
        conversation_id: str,
        user_id: int,
        message_id: str,
        title: str = "",
    ) -> Conversation:
        conversation = self.store.fork_conversation(
            conversation_id, user_id, message_id, title)
        if conversation is None:
            raise NotFoundError("conversation message not found")
        return conversation

    @staticmethod
    def _message_history(messages) -> list[LLMMessage]:
        roles = {
            "user": LLMRole.USER,
            "assistant": LLMRole.ASSISTANT,
            "system": LLMRole.SYSTEM,
            "tool": LLMRole.TOOL,
        }
        return [
            LLMMessage(role=roles[message.role], content=message.content)
            for message in messages
            if message.role in roles and message.status == "active"
        ]

    def _conversation_history(
        self,
        conversation_id: str,
        user_id: int,
    ) -> list[LLMMessage]:
        if not conversation_id:
            return []
        if self.store.get_conversation(conversation_id, user_id) is None:
            return []
        return self._message_history(
            self.store.list_conversation_messages(conversation_id))

    @staticmethod
    def _run_metadata(
        organization_id: str | None = None,
        workspace_id: str | None = None,
    ) -> dict:
        metadata = {}
        if organization_id:
            metadata["organization_id"] = organization_id
        if workspace_id:
            metadata["workspace"] = workspace_id
        return metadata

    def _with_attachments(self, content: str, attachments) -> str:
        if not attachments:
            return content
        parts = [content]
        for attachment in attachments:
            try:
                data = base64.b64decode(attachment.content_base64, validate=True)
                text = extract_text(attachment.filename, data)
            except (binascii.Error, IngestionError, ValueError) as exc:
                raise ValidationError(f"attachment {attachment.filename}: {exc}") from exc
            parts.append(
                f"\n\n[Attached file: {attachment.filename}]\n{text[:20000]}"
            )
        return "\n".join(parts)

    def _emit(self, event_type: str, payload: dict) -> None:
        if self.outbox is not None:
            self.outbox.enqueue(event_type, payload)

    def _validate_definition(self, definition: AgentDefinition) -> None:
        if not definition.prompt.strip():
            raise ValidationError("agent prompt is required")
        if definition.max_steps < 1 or definition.max_steps > 50:
            raise ValidationError("max_steps must be between 1 and 50")
        if definition.strategy not in STRATEGIES and definition.strategy != "auto":
            choices = ", ".join((*STRATEGIES, "auto"))
            raise ValidationError(f"strategy must be one of: {choices}")
        registry = getattr(getattr(self.runtime, "tools", None), "registry", None)
        if registry is not None:
            known = set(registry.names())
            missing = [name for name in definition.tools if name not in known]
            if missing:
                raise ValidationError(
                    "unknown tools: " + ", ".join(sorted(missing))
                )

    def _builtin_names(self) -> set[str]:
        return {
            definition.name
            for definition in (DEFAULT_DEFINITION, *self.catalog.list(), *builtin_definitions())
        }

    def status(self, run_id: str, user_id: int) -> RunStatus | None:
        run = self.store.get_run(run_id, user_id)
        return run.status if run else None
