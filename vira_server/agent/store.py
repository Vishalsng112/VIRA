"""Persistence for agent definitions, runs, events, messages and schedules."""

from __future__ import annotations

import json
import uuid

from vira_server.agent.contracts import (
    AgentDefinition,
    AgentMetrics,
    AgentMode,
    Conversation,
    ConversationMessage,
    Lesson,
    MailboxMessage,
    PromptVersion,
    Question,
    Run,
    RunEvent,
    RunStatus,
    Schedule,
    Todo,
    Workflow,
    WorkflowStep,
)
from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope

MODULE = "agent"
TABLES = (
    "agent_definitions",
    "agent_runs",
    "agent_run_events",
    "agent_messages",
    "agent_todos",
    "agent_questions",
    "agent_schedules",
    "agent_mailbox",
    "workflows",
    "workflow_steps",
)


def _json(value) -> str:
    return json.dumps(value, default=str)


def _load(value: str) -> dict:
    try:
        loaded = json.loads(value or "{}")
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _load_list(value: str) -> list:
    try:
        loaded = json.loads(value or "[]")
    except json.JSONDecodeError:
        return []
    return loaded if isinstance(loaded, list) else []


class AgentStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def upsert_definition(self, definition: AgentDefinition, agent_id: str = "") -> AgentDefinition:
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_definitions
                    (agent_id, name, description, prompt, mode, policy,
                     max_steps, max_tokens, model, tools, hidden, strategy,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (agent_id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    prompt = excluded.prompt,
                    mode = excluded.mode,
                    policy = excluded.policy,
                    max_steps = excluded.max_steps,
                    max_tokens = excluded.max_tokens,
                    model = excluded.model,
                    tools = excluded.tools,
                    hidden = excluded.hidden,
                    strategy = excluded.strategy,
                    updated_at = excluded.updated_at
                """,
                (
                    agent_id or definition.name,
                    definition.name,
                    definition.description,
                    definition.prompt,
                    definition.mode.value,
                    definition.policy,
                    definition.max_steps,
                    definition.max_tokens,
                    definition.model,
                    _json(list(definition.tools)),
                    int(definition.hidden),
                    definition.strategy,
                    now,
                    now,
                ),
            )
            version_row = connection.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 AS version "
                "FROM agent_prompt_versions WHERE agent_id = ?",
                (agent_id or definition.name,),
            ).fetchone()
            connection.execute(
                """
                INSERT INTO agent_prompt_versions
                    (version_id, agent_id, version, prompt, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    agent_id or definition.name,
                    int(version_row["version"]),
                    definition.prompt,
                    now,
                ),
            )
        return definition

    def get_definition(self, agent_id: str) -> AgentDefinition | None:
        row = self.scope.fetchone(
            "SELECT * FROM agent_definitions WHERE agent_id = ?",
            (agent_id,),
        )
        return self._definition(row) if row else None

    def delete_definition(self, agent_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM agent_definitions WHERE agent_id = ?",
                (agent_id,),
            )
            return cursor.rowcount == 1

    def list_definitions(self) -> list[AgentDefinition]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_definitions ORDER BY name"
        )
        return [self._definition(row) for row in rows]

    def create_run(
        self,
        agent_id: str,
        user_id: int,
        message: str,
        conversation_id: str = "",
        parent_run_id: str = "",
        depth: int = 0,
    ) -> Run:
        now = iso_now()
        run = Run(
            run_id=str(uuid.uuid4()),
            conversation_id=conversation_id,
            user_id=user_id,
            status=RunStatus.QUEUED,
            agent_id=agent_id,
            parent_run_id=parent_run_id,
            depth=depth,
            created_at=now,
            updated_at=now,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_runs
                    (run_id, agent_id, user_id, conversation_id, status,
                     input, result, error, cancel_requested, parent_run_id,
                     depth, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, '', '', 0, ?, ?, ?, ?)
                """,
                (
                    run.run_id,
                    run.agent_id,
                    run.user_id,
                    run.conversation_id,
                    run.status.value,
                    message,
                    parent_run_id,
                    depth,
                    now,
                    now,
                ),
            )
        return run

    def get_run(self, run_id: str, user_id: int) -> Run | None:
        row = self.scope.fetchone(
            "SELECT * FROM agent_runs WHERE run_id = ? AND user_id = ?",
            (run_id, user_id),
        )
        return self._run(row) if row else None

    def get_run_any(self, run_id: str) -> Run | None:
        row = self.scope.fetchone(
            "SELECT * FROM agent_runs WHERE run_id = ?",
            (run_id,),
        )
        return self._run(row) if row else None

    def count_children(self, parent_run_id: str) -> int:
        row = self.scope.fetchone(
            "SELECT COUNT(*) AS count FROM agent_runs WHERE parent_run_id = ?",
            (parent_run_id,),
        )
        return int(row["count"]) if row else 0

    def run_metrics(self, user_id: int) -> AgentMetrics:
        rows = self.scope.fetchall(
            "SELECT status, COUNT(*) AS count FROM agent_runs "
            "WHERE user_id = ? GROUP BY status",
            (user_id,),
        )
        counts = {row["status"]: int(row["count"]) for row in rows}
        tool_calls = self.scope.fetchone(
            "SELECT COUNT(*) AS count FROM agent_run_events WHERE event_type = 'tool.call' "
            "AND run_id IN (SELECT run_id FROM agent_runs WHERE user_id = ?)",
            (user_id,),
        )
        return AgentMetrics(
            runs=sum(counts.values()),
            succeeded=counts.get("succeeded", 0),
            failed=counts.get("failed", 0),
            cancelled=counts.get("cancelled", 0),
            running=counts.get("running", 0) + counts.get("queued", 0),
            tool_calls=int(tool_calls["count"]) if tool_calls else 0,
        )

    def list_runs(self, user_id: int, limit: int = 50) -> list[Run]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_runs WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        )
        return [self._run(row) for row in rows]

    def update_run(
        self,
        run_id: str,
        status: RunStatus,
        result: str = "",
        error: str = "",
    ) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_runs
                SET status = ?, result = ?, error = ?, updated_at = ?
                WHERE run_id = ?
                """,
                (status.value, result, error, iso_now(), run_id),
            )
            return cursor.rowcount == 1

    def request_cancel(self, run_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE agent_runs SET cancel_requested = 1, updated_at = ? WHERE run_id = ?",
                (iso_now(), run_id),
            )
            return cursor.rowcount == 1

    def is_cancel_requested(self, run_id: str) -> bool:
        row = self.scope.fetchone(
            "SELECT cancel_requested FROM agent_runs WHERE run_id = ?",
            (run_id,),
        )
        return bool(row["cancel_requested"]) if row else False

    def get_run_input(self, run_id: str) -> str | None:
        row = self.scope.fetchone(
            "SELECT input FROM agent_runs WHERE run_id = ?",
            (run_id,),
        )
        return str(row["input"]) if row else None

    def reset_run(self, run_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_runs
                SET status = ?, result = '', error = '', cancel_requested = 0,
                    updated_at = ?
                WHERE run_id = ?
                """,
                (RunStatus.QUEUED.value, iso_now(), run_id),
            )
            return cursor.rowcount == 1

    def append_event(self, run_id: str, event_type: str, payload: dict) -> RunEvent:
        row = self.scope.fetchone(
            "SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence "
            "FROM agent_run_events WHERE run_id = ?",
            (run_id,),
        )
        sequence = int(row["next_sequence"])
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_run_events
                    (event_id, run_id, sequence, event_type, payload, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    run_id,
                    sequence,
                    event_type,
                    _json(payload),
                    iso_now(),
                ),
            )
        return RunEvent(
            run_id=run_id,
            sequence=sequence,
            event_type=event_type,
            payload=payload,
        )

    def list_events(self, run_id: str) -> list[RunEvent]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_run_events WHERE run_id = ? ORDER BY sequence",
            (run_id,),
        )
        return [
            RunEvent(
                run_id=row["run_id"],
                sequence=int(row["sequence"]),
                event_type=row["event_type"],
                payload=_load(row["payload"]),
            )
            for row in rows
        ]

    def append_message(self, run_id: str, role: str, content: str) -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_messages
                    (message_id, run_id, role, content, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), run_id, role, content, iso_now()),
            )

    def list_messages(self, run_id: str) -> list[dict]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_messages WHERE run_id = ? ORDER BY created_at",
            (run_id,),
        )
        return [dict(row) for row in rows]

    def add_todo(self, run_id: str, content: str) -> Todo:
        todo = Todo(
            todo_id=str(uuid.uuid4()),
            run_id=run_id,
            content=content,
            created_at=iso_now(),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO agent_todos (todo_id, run_id, content, status, created_at) "
                "VALUES (?, ?, ?, 'open', ?)",
                (todo.todo_id, run_id, content, todo.created_at),
            )
        return todo

    def list_todos(self, run_id: str) -> list[Todo]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_todos WHERE run_id = ? ORDER BY created_at",
            (run_id,),
        )
        return [
            Todo(
                todo_id=row["todo_id"],
                run_id=row["run_id"],
                content=row["content"],
                status=row["status"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def update_todo(self, todo_id: str, status: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE agent_todos SET status = ? WHERE todo_id = ?",
                (status, todo_id),
            )
            return cursor.rowcount == 1

    def add_question(self, run_id: str, header: str, body: str) -> Question:
        question = Question(
            question_id=str(uuid.uuid4()),
            run_id=run_id,
            header=header,
            body=body,
            created_at=iso_now(),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO agent_questions "
                "(question_id, run_id, header, body, status, created_at) "
                "VALUES (?, ?, ?, ?, 'open', ?)",
                (
                    question.question_id,
                    run_id,
                    header,
                    body,
                    question.created_at,
                ),
            )
        return question

    def list_questions(self, run_id: str) -> list[Question]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_questions WHERE run_id = ? ORDER BY created_at",
            (run_id,),
        )
        return [
            Question(
                question_id=row["question_id"],
                run_id=row["run_id"],
                header=row["header"],
                body=row["body"],
                status=row["status"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def add_lesson(self, user_id: int, content: str, agent_id: str = "") -> Lesson:
        lesson = Lesson(
            lesson_id=str(uuid.uuid4()),
            user_id=user_id,
            agent_id=agent_id,
            content=content,
            created_at=iso_now(),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO agent_lessons "
                "(lesson_id, user_id, agent_id, content, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (lesson.lesson_id, user_id, agent_id, content, lesson.created_at),
            )
        return lesson

    def list_lessons(self, user_id: int, limit: int = 100) -> list[Lesson]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_lessons WHERE user_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (user_id, max(1, min(int(limit), 500))),
        )
        return [
            Lesson(
                lesson_id=row["lesson_id"],
                user_id=int(row["user_id"]),
                agent_id=row["agent_id"],
                content=row["content"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def prompt_history(self, agent_id: str) -> list[PromptVersion]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_prompt_versions WHERE agent_id = ? ORDER BY version",
            (agent_id,),
        )
        return [
            PromptVersion(
                version_id=row["version_id"],
                agent_id=row["agent_id"],
                version=int(row["version"]),
                prompt=row["prompt"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def send_mail(self, sender_id: str, recipient_id: str, content: str) -> MailboxMessage:
        message = MailboxMessage(
            message_id=str(uuid.uuid4()),
            sender_id=sender_id,
            recipient_id=recipient_id,
            content=content,
            created_at=iso_now(),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO agent_mailbox "
                "(message_id, sender_id, recipient_id, content, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    message.message_id,
                    sender_id,
                    recipient_id,
                    content,
                    message.created_at,
                ),
            )
        return message

    def list_mail(self, recipient_id: str) -> list[MailboxMessage]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_mailbox WHERE recipient_id = ? ORDER BY created_at",
            (recipient_id,),
        )
        return [
            MailboxMessage(
                message_id=row["message_id"],
                sender_id=row["sender_id"],
                recipient_id=row["recipient_id"],
                content=row["content"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def create_workflow(self, user_id: int, steps: list[dict], input_data: dict) -> Workflow:
        workflow = Workflow(
            workflow_id=str(uuid.uuid4()),
            user_id=user_id,
            status="pending",
            input=input_data,
            created_at=iso_now(),
            updated_at=iso_now(),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO workflows "
                "(workflow_id, user_id, status, input, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    workflow.workflow_id,
                    user_id,
                    workflow.status,
                    _json(input_data),
                    workflow.created_at,
                    workflow.updated_at,
                ),
            )
            for index, payload in enumerate(steps):
                connection.execute(
                    "INSERT INTO workflow_steps "
                    "(step_id, workflow_id, step_index, status, payload, created_at) "
                    "VALUES (?, ?, ?, 'pending', ?, ?)",
                    (
                        str(uuid.uuid4()),
                        workflow.workflow_id,
                        index,
                        _json(payload),
                        iso_now(),
                    ),
                )
        return self.get_workflow(workflow.workflow_id, user_id) or workflow

    def get_workflow(self, workflow_id: str, user_id: int) -> Workflow | None:
        row = self.scope.fetchone(
            "SELECT * FROM workflows WHERE workflow_id = ? AND user_id = ?",
            (workflow_id, user_id),
        )
        if row is None:
            return None
        steps = self.scope.fetchall(
            "SELECT * FROM workflow_steps WHERE workflow_id = ? ORDER BY step_index",
            (workflow_id,),
        )
        return Workflow(
            workflow_id=row["workflow_id"],
            user_id=int(row["user_id"]),
            status=row["status"],
            input=_load(row["input"]),
            steps=[
                WorkflowStep(
                    step_id=step["step_id"],
                    workflow_id=step["workflow_id"],
                    index=int(step["step_index"]),
                    status=step["status"],
                    payload=_load(step["payload"]),
                )
                for step in steps
            ],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_workflows(self, user_id: int, limit: int = 100) -> list[Workflow]:
        rows = self.scope.fetchall(
            "SELECT workflow_id FROM workflows WHERE user_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        )
        return [
            item for item in (
                self.get_workflow(row["workflow_id"], user_id)
                for row in rows
            ) if item is not None
        ]

    def set_workflow_status(self, workflow_id: str, user_id: int, status: str) -> Workflow | None:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE workflows SET status = ?, updated_at = ? "
                "WHERE workflow_id = ? AND user_id = ?",
                (status, iso_now(), workflow_id, user_id),
            )
            if cursor.rowcount != 1:
                return None
        return self.get_workflow(workflow_id, user_id)

    def advance_workflow(self, workflow_id: str, user_id: int) -> Workflow | None:
        workflow = self.get_workflow(workflow_id, user_id)
        if workflow is None:
            return None
        pending = next((step for step in workflow.steps if step.status == "pending"), None)
        with self.scope.transaction() as connection:
            if pending is None:
                connection.execute(
                    "UPDATE workflows SET status = 'succeeded', updated_at = ? "
                    "WHERE workflow_id = ?",
                    (iso_now(), workflow_id),
                )
            else:
                connection.execute(
                    "UPDATE workflow_steps SET status = 'succeeded' WHERE step_id = ?",
                    (pending.step_id,),
                )
                connection.execute(
                    "UPDATE workflows SET status = 'running', updated_at = ? "
                    "WHERE workflow_id = ?",
                    (iso_now(), workflow_id),
                )
        return self.get_workflow(workflow_id, user_id)

    def create_conversation(self, user_id: int, title: str = "") -> Conversation:
        now = iso_now()
        conversation_id = str(uuid.uuid4())
        conversation = Conversation(
            conversation_id=conversation_id,
            id=conversation_id,
            user_id=user_id,
            title=title,
            created_at=now,
            updated_at=now,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO conversations "
                "(conversation_id, user_id, title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    conversation.conversation_id,
                    user_id,
                    title,
                    now,
                    now,
                ),
            )
        return conversation

    def list_conversations(self, user_id: int, limit: int = 100) -> list[Conversation]:
        rows = self.scope.fetchall(
            "SELECT * FROM conversations WHERE user_id = ? "
            "ORDER BY updated_at DESC LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        )
        return [
            Conversation(
                conversation_id=row["conversation_id"],
                id=row["conversation_id"],
                user_id=int(row["user_id"]),
                title=row["title"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def get_conversation(self, conversation_id: str, user_id: int) -> Conversation | None:
        row = self.scope.fetchone(
            "SELECT * FROM conversations WHERE conversation_id = ? AND user_id = ?",
            (conversation_id, user_id),
        )
        if row is None:
            return None
        return Conversation(
            conversation_id=row["conversation_id"],
            user_id=int(row["user_id"]),
            title=row["title"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def delete_conversation(self, conversation_id: str, user_id: int) -> bool:
        with self.scope.transaction() as connection:
            existing = connection.execute(
                "SELECT 1 FROM conversations WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            if existing is None:
                return False
            connection.execute(
                "DELETE FROM conversation_messages WHERE conversation_id = ?",
                (conversation_id,),
            )
            connection.execute(
                "DELETE FROM conversations WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
            return True

    def delete_all_conversations(self, user_id: int) -> int:
        with self.scope.transaction() as connection:
            conversation_ids = [
                row["conversation_id"]
                for row in connection.execute(
                    "SELECT conversation_id FROM conversations WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
            ]
            for conversation_id in conversation_ids:
                connection.execute(
                    "DELETE FROM conversation_messages WHERE conversation_id = ?",
                    (conversation_id,),
                )
            cursor = connection.execute(
                "DELETE FROM conversations WHERE user_id = ?",
                (user_id,),
            )
            return cursor.rowcount

    def add_conversation_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
    ) -> ConversationMessage:
        message_id = str(uuid.uuid4())
        message = ConversationMessage(
            message_id=message_id,
            id=message_id,
            conversation_id=conversation_id,
            role=role,
            content=content,
            created_at=iso_now(),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO conversation_messages "
                "(message_id, conversation_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    message.message_id,
                    conversation_id,
                    role,
                    content,
                    message.created_at,
                ),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                (message.created_at, conversation_id),
            )
        return message

    def list_conversation_messages(self, conversation_id: str) -> list[ConversationMessage]:
        rows = self.scope.fetchall(
            "SELECT * FROM conversation_messages WHERE conversation_id = ? "
            "ORDER BY created_at",
            (conversation_id,),
        )
        return [
            ConversationMessage(
                message_id=row["message_id"],
                id=row["message_id"],
                conversation_id=row["conversation_id"],
                role=row["role"],
                content=row["content"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def delete_user_data(self, user_id: int) -> dict[str, int]:
        with self.scope.transaction() as connection:
            run_ids = [
                row["run_id"]
                for row in connection.execute(
                    "SELECT run_id FROM agent_runs WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
            ]
            counts = {"runs": len(run_ids), "events": 0, "messages": 0, "schedules": 0}
            for run_id in run_ids:
                counts["events"] += connection.execute(
                    "DELETE FROM agent_run_events WHERE run_id = ?", (run_id,)
                ).rowcount
                counts["messages"] += connection.execute(
                    "DELETE FROM agent_messages WHERE run_id = ?", (run_id,)
                ).rowcount
            connection.execute("DELETE FROM agent_runs WHERE user_id = ?", (user_id,))
            counts["schedules"] = connection.execute(
                "DELETE FROM agent_schedules WHERE user_id = ?", (user_id,)
            ).rowcount
            connection.execute(
                "DELETE FROM workflows WHERE user_id = ?", (user_id,)
            )
            connection.execute(
                "DELETE FROM agent_lessons WHERE user_id = ?", (user_id,)
            )
            conversation_ids = [
                row["conversation_id"]
                for row in connection.execute(
                    "SELECT conversation_id FROM conversations WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
            ]
            for conversation_id in conversation_ids:
                connection.execute(
                    "DELETE FROM conversation_messages WHERE conversation_id = ?",
                    (conversation_id,),
                )
            connection.execute(
                "DELETE FROM conversations WHERE user_id = ?", (user_id,)
            )
            return counts

    def create_schedule(
        self,
        user_id: int,
        agent_id: str,
        cron: str,
        input_data: dict,
        enabled: bool = True,
    ) -> Schedule:
        schedule = Schedule(
            schedule_id=str(uuid.uuid4()),
            agent_id=agent_id,
            cron=cron,
            enabled=enabled,
            input=input_data,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_schedules
                    (schedule_id, user_id, agent_id, cron, enabled, input, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    schedule.schedule_id,
                    user_id,
                    schedule.agent_id,
                    schedule.cron,
                    int(schedule.enabled),
                    _json(schedule.input),
                    iso_now(),
                ),
            )
        return schedule

    def list_all_schedules(self) -> list[Schedule]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_schedules WHERE enabled = 1 ORDER BY created_at"
        )
        return [self._schedule(row) for row in rows]

    def delete_schedule(self, schedule_id: str, user_id: int) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM agent_schedules WHERE schedule_id = ? AND user_id = ?",
                (schedule_id, user_id),
            )
            return cursor.rowcount == 1

    def set_schedule_enabled(self, schedule_id: str, user_id: int, enabled: bool) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE agent_schedules SET enabled = ? WHERE schedule_id = ? AND user_id = ?",
                (int(enabled), schedule_id, user_id),
            )
            return cursor.rowcount == 1

    def mark_schedule_run(self, schedule_id: str, next_run_at: str = "") -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE agent_schedules SET last_run_at = ?, next_run_at = ? "
                "WHERE schedule_id = ?",
                (iso_now(), next_run_at, schedule_id),
            )
            return cursor.rowcount == 1

    def list_schedules(self, user_id: int) -> list[Schedule]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_schedules WHERE user_id = ? ORDER BY created_at",
            (user_id,),
        )
        return [
            Schedule(
                schedule_id=row["schedule_id"],
                agent_id=row["agent_id"],
                cron=row["cron"],
                enabled=bool(row["enabled"]),
                input=_load(row["input"]),
                last_run_at=row["last_run_at"] if "last_run_at" in row.keys() else "",
                next_run_at=row["next_run_at"] if "next_run_at" in row.keys() else "",
            )
            for row in rows
        ]

    @staticmethod
    def _schedule(row) -> Schedule:
        return Schedule(
            schedule_id=row["schedule_id"],
            agent_id=row["agent_id"],
            cron=row["cron"],
            enabled=bool(row["enabled"]),
            input=_load(row["input"]),
            last_run_at=row["last_run_at"] if "last_run_at" in row.keys() else "",
            next_run_at=row["next_run_at"] if "next_run_at" in row.keys() else "",
        )

    @staticmethod
    def _definition(row) -> AgentDefinition:
        return AgentDefinition(
            name=row["name"],
            description=row["description"],
            prompt=row["prompt"],
            mode=AgentMode(row["mode"]),
            policy=row["policy"],
            max_steps=int(row["max_steps"]),
            max_tokens=row["max_tokens"],
            model=row["model"],
            tools=tuple(_load_list(row["tools"])),
            hidden=bool(row["hidden"]),
            strategy=row["strategy"] if "strategy" in row.keys() else "react",
        )

    @staticmethod
    def _run(row) -> Run:
        return Run(
            run_id=row["run_id"],
            conversation_id=row["conversation_id"],
            user_id=int(row["user_id"]),
            status=RunStatus(row["status"]),
            agent_id=row["agent_id"],
            result=row["result"],
            error=row["error"],
            parent_run_id=row["parent_run_id"] if "parent_run_id" in row.keys() else "",
            depth=int(row["depth"]) if "depth" in row.keys() else 0,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
