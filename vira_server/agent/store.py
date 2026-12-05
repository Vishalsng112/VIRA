"""Persistence for agent definitions, runs, events, messages and schedules."""

from __future__ import annotations

import json
import uuid

from vira_server.agent.contracts import (
    AgentDefinition,
    AgentMetrics,
    AgentMode,
    Conversation,
    ConversationBranch,
    ConversationMessage,
    Lesson,
    MailboxMessage,
    Plan,
    PlanStep,
    PromptVersion,
    Reflection,
    ReviewResult,
    Question,
    Run,
    RunCheckpoint,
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
    "agent_run_plans",
    "agent_run_plan_steps",
    "agent_run_reviews",
    "agent_run_reflections",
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


TOOL_ALIASES = {
    "workspace.list": "dev.list",
    "workspace.search": "dev.list",
    "workspace.glob": "dev.list",
    "workspace.read": "dev.read",
    "workspace.write": "dev.write",
    "shell.run": "dev.exec",
    "shell.job": "dev.exec",
    "sandbox.create": "dev.reset",
    "sandbox.stop": "dev.reset",
    "sandbox.list": "dev.list",
    "sandbox.read": "dev.read",
    "sandbox.write": "dev.write",
}


class AgentStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def normalize_tool_names(self) -> int:
        changed = 0
        rows = self.scope.fetchall(
            "SELECT agent_id, tools FROM agent_definitions")
        for row in rows:
            names = _load_list(row["tools"])
            mapped = list(dict.fromkeys(
                TOOL_ALIASES.get(str(name), str(name)) for name in names
            ))
            if mapped != names:
                with self.scope.transaction() as connection:
                    connection.execute(
                        "UPDATE agent_definitions SET tools = ? WHERE agent_id = ?",
                        (_json(mapped), row["agent_id"]),
                    )
                changed += 1
        return changed

    def upsert_definition(self, definition: AgentDefinition, agent_id: str = "") -> AgentDefinition:
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_definitions
                    (agent_id, name, description, prompt, mode, policy,
                     max_steps, max_tokens, model, tools, hidden, strategy,
                     user_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    user_id = excluded.user_id,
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
                    definition.user_id,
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

    def save_plan(self, plan: Plan) -> Plan:
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_run_plans
                    (plan_id, run_id, revision, goal, source, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (plan_id) DO UPDATE SET
                    revision = excluded.revision,
                    goal = excluded.goal,
                    source = excluded.source,
                    status = excluded.status
                """,
                (
                    plan.plan_id,
                    plan.run_id,
                    plan.revision,
                    plan.goal,
                    plan.source,
                    plan.status,
                    plan.created_at or now,
                ),
            )
            for index, step in enumerate(plan.steps):
                connection.execute(
                    """
                    INSERT INTO agent_run_plan_steps
                        (step_id, plan_id, step_index, goal, tools, acceptance,
                         depends_on, status, result, error, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (step_id) DO UPDATE SET
                        goal = excluded.goal,
                        tools = excluded.tools,
                        acceptance = excluded.acceptance,
                        depends_on = excluded.depends_on,
                        status = excluded.status,
                        result = excluded.result,
                        error = excluded.error,
                        updated_at = excluded.updated_at
                    """,
                    (
                        f"{plan.plan_id}:{step.step_id}",
                        plan.plan_id,
                        index,
                        step.goal,
                        _json(list(step.tools)),
                        step.acceptance,
                        _json(list(step.depends_on)),
                        step.status,
                        step.result,
                        step.error,
                        plan.created_at or now,
                        now,
                    ),
                )
        return plan

    def update_plan_step(self, plan_id: str, step_id: str, *,
                         status: str, result: str = "",
                         error: str = "") -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_run_plan_steps
                SET status = ?, result = ?, error = ?, updated_at = ?
                WHERE plan_id = ? AND step_id = ?
                """,
                (
                    status,
                    result,
                    error,
                    iso_now(),
                    plan_id,
                    f"{plan_id}:{step_id}",
                ),
            )
            return cursor.rowcount > 0

    def save_review(self, review: ReviewResult) -> ReviewResult:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_run_reviews
                    (review_id, run_id, attempt, passed, issues,
                     required_fixes, source, summary, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (review_id) DO UPDATE SET
                    passed = excluded.passed,
                    issues = excluded.issues,
                    required_fixes = excluded.required_fixes,
                    source = excluded.source,
                    summary = excluded.summary
                """,
                (
                    review.review_id,
                    review.run_id,
                    review.attempt,
                    int(review.passed),
                    _json(list(review.issues)),
                    _json(list(review.required_fixes)),
                    review.source,
                    review.summary,
                    review.created_at or iso_now(),
                ),
            )
        return review

    def save_reflection(self, reflection: Reflection) -> Reflection:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_run_reflections
                    (reflection_id, run_id, attempt, failure, lesson,
                     source, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (reflection_id) DO UPDATE SET
                    failure = excluded.failure,
                    lesson = excluded.lesson,
                    source = excluded.source
                """,
                (
                    reflection.reflection_id,
                    reflection.run_id,
                    reflection.attempt,
                    reflection.failure,
                    reflection.lesson,
                    reflection.source,
                    reflection.created_at or iso_now(),
                ),
            )
        return reflection

    def list_reflections(self, run_id: str) -> list[Reflection]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_run_reflections WHERE run_id = ? "
            "ORDER BY attempt, created_at",
            (run_id,),
        )
        return [
            Reflection(
                reflection_id=row["reflection_id"],
                run_id=row["run_id"],
                attempt=int(row["attempt"]),
                failure=row["failure"],
                lesson=row["lesson"],
                source=row["source"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def save_checkpoint(self, checkpoint: RunCheckpoint) -> RunCheckpoint:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_run_checkpoints
                    (checkpoint_id, run_id, conversation_id, branch_id,
                     step_index, reason, strategy, messages, steps, plan,
                     metadata, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (checkpoint_id) DO UPDATE SET
                    reason = excluded.reason,
                    strategy = excluded.strategy,
                    messages = excluded.messages,
                    steps = excluded.steps,
                    plan = excluded.plan,
                    metadata = excluded.metadata
                """,
                (
                    checkpoint.checkpoint_id,
                    checkpoint.run_id,
                    checkpoint.conversation_id,
                    checkpoint.branch_id,
                    checkpoint.step_index,
                    checkpoint.reason,
                    checkpoint.strategy,
                    _json([
                        message.model_dump(mode="json")
                        for message in checkpoint.messages
                    ]),
                    _json([
                        step.model_dump(mode="json")
                        for step in checkpoint.steps
                    ]),
                    _json(
                        checkpoint.plan.model_dump(mode="json")
                        if checkpoint.plan else None
                    ),
                    _json(checkpoint.metadata),
                    checkpoint.created_at or iso_now(),
                ),
            )
        return checkpoint

    def get_checkpoint(self, checkpoint_id: str) -> RunCheckpoint | None:
        row = self.scope.fetchone(
            "SELECT * FROM agent_run_checkpoints WHERE checkpoint_id = ?",
            (checkpoint_id,),
        )
        return self._checkpoint(row) if row else None

    def list_checkpoints(self, run_id: str) -> list[RunCheckpoint]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_run_checkpoints WHERE run_id = ? "
            "ORDER BY step_index, created_at",
            (run_id,),
        )
        return [self._checkpoint(row) for row in rows]

    @staticmethod
    def _checkpoint(row) -> RunCheckpoint:
        plan = _load(row["plan"]) if row["plan"] and row["plan"] != "null" else None
        return RunCheckpoint.model_validate({
            "checkpoint_id": row["checkpoint_id"],
            "run_id": row["run_id"],
            "conversation_id": row["conversation_id"],
            "branch_id": row["branch_id"],
            "step_index": int(row["step_index"]),
            "reason": row["reason"],
            "strategy": row["strategy"],
            "messages": _load_list(row["messages"]),
            "steps": _load_list(row["steps"]),
            "plan": plan,
            "metadata": _load(row["metadata"]),
            "created_at": row["created_at"],
        })

    def list_reviews(self, run_id: str) -> list[ReviewResult]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_run_reviews WHERE run_id = ? "
            "ORDER BY attempt, created_at",
            (run_id,),
        )
        return [
            ReviewResult(
                review_id=row["review_id"],
                run_id=row["run_id"],
                attempt=int(row["attempt"]),
                passed=bool(row["passed"]),
                issues=tuple(_load_list(row["issues"])),
                required_fixes=tuple(_load_list(row["required_fixes"])),
                source=row["source"],
                summary=row["summary"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def list_plans(self, run_id: str) -> list[Plan]:
        rows = self.scope.fetchall(
            "SELECT * FROM agent_run_plans WHERE run_id = ? ORDER BY revision",
            (run_id,),
        )
        return [self._plan(row) for row in rows]

    def latest_plan(self, run_id: str) -> Plan | None:
        plans = self.list_plans(run_id)
        return plans[-1] if plans else None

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
        checkpoint_id: str = "",
        branch_of_run_id: str = "",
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
            checkpoint_id=checkpoint_id,
            branch_of_run_id=branch_of_run_id,
            created_at=now,
            updated_at=now,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO agent_runs
                    (run_id, agent_id, user_id, conversation_id, status,
                     input, result, error, cancel_requested, parent_run_id,
                     depth, checkpoint_id, branch_of_run_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, '', '', 0, ?, ?, ?, ?, ?, ?)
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
                    checkpoint_id,
                    branch_of_run_id,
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

    def previous_run_failed(
        self,
        conversation_id: str,
        user_id: int,
        exclude_run_id: str = "",
    ) -> bool:
        if not conversation_id:
            return False
        row = self.scope.fetchone(
            "SELECT status FROM agent_runs "
            "WHERE conversation_id = ? AND user_id = ? AND run_id != ? "
            "ORDER BY created_at DESC LIMIT 1",
            (conversation_id, user_id, exclude_run_id),
        )
        return bool(row and row["status"] == RunStatus.FAILED.value)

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

    @staticmethod
    def _conversation(row) -> Conversation:
        return Conversation(
            conversation_id=row["conversation_id"],
            id=row["conversation_id"],
            user_id=int(row["user_id"]),
            title=row["title"],
            active_branch_id=row["active_branch_id"],
            active_head_message_id=row["active_head_message_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _conversation_message(row) -> ConversationMessage:
        return ConversationMessage(
            message_id=row["message_id"],
            id=row["message_id"],
            conversation_id=row["conversation_id"],
            role=row["role"],
            content=row["content"],
            parent_message_id=row["parent_message_id"],
            branch_id=row["branch_id"],
            revision=int(row["revision"]),
            status=row["status"],
            edited_at=row["edited_at"],
            created_at=row["created_at"],
        )

    def create_conversation(self, user_id: int, title: str = "") -> Conversation:
        now = iso_now()
        conversation_id = str(uuid.uuid4())
        branch_id = str(uuid.uuid4())
        conversation = Conversation(
            conversation_id=conversation_id,
            id=conversation_id,
            user_id=user_id,
            title=title,
            active_branch_id=branch_id,
            created_at=now,
            updated_at=now,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO conversations "
                "(conversation_id, user_id, title, active_branch_id, "
                " active_head_message_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, '', ?, ?)",
                (
                    conversation.conversation_id,
                    user_id,
                    title,
                    branch_id,
                    now,
                    now,
                ),
            )
            connection.execute(
                "INSERT INTO conversation_branches "
                "(branch_id, conversation_id, parent_branch_id, "
                " forked_from_message_id, created_at) "
                "VALUES (?, ?, '', '', ?)",
                (branch_id, conversation_id, now),
            )
        return conversation

    def list_conversations(self, user_id: int, limit: int = 100) -> list[Conversation]:
        rows = self.scope.fetchall(
            "SELECT * FROM conversations WHERE user_id = ? "
            "ORDER BY updated_at DESC LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        )
        return [self._conversation(row) for row in rows]

    def get_conversation(self, conversation_id: str, user_id: int) -> Conversation | None:
        row = self.scope.fetchone(
            "SELECT * FROM conversations WHERE conversation_id = ? AND user_id = ?",
            (conversation_id, user_id),
        )
        return self._conversation(row) if row else None

    def update_conversation_title(
        self,
        conversation_id: str,
        user_id: int,
        title: str,
    ) -> Conversation | None:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE conversations SET title = ?, updated_at = ? "
                "WHERE conversation_id = ? AND user_id = ?",
                (title, iso_now(), conversation_id, user_id),
            )
            if cursor.rowcount != 1:
                return None
        return self.get_conversation(conversation_id, user_id)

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
                "DELETE FROM conversation_branches WHERE conversation_id = ?",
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
                connection.execute(
                    "DELETE FROM conversation_branches WHERE conversation_id = ?",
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
        *,
        parent_message_id: str = "",
        branch_id: str = "",
        revision: int = 1,
        status: str = "active",
        edited_at: str = "",
    ) -> ConversationMessage:
        conversation = self.scope.fetchone(
            "SELECT * FROM conversations WHERE conversation_id = ?",
            (conversation_id,),
        )
        if conversation is None:
            raise ValueError("conversation not found")
        selected_branch = (
            branch_id
            or conversation["active_branch_id"]
            or conversation_id
        )
        selected_parent = (
            parent_message_id
            if parent_message_id
            else conversation["active_head_message_id"]
        )
        message_id = str(uuid.uuid4())
        message = ConversationMessage(
            message_id=message_id,
            id=message_id,
            conversation_id=conversation_id,
            role=role,
            content=content,
            parent_message_id=selected_parent,
            branch_id=selected_branch,
            revision=revision,
            status=status,
            edited_at=edited_at,
            created_at=iso_now(),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO conversation_messages "
                "(message_id, conversation_id, role, content, parent_message_id, "
                " branch_id, revision, status, edited_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    message.message_id,
                    conversation_id,
                    role,
                    content,
                    message.parent_message_id,
                    message.branch_id,
                    message.revision,
                    message.status,
                    message.edited_at,
                    message.created_at,
                ),
            )
            connection.execute(
                "UPDATE conversations SET active_branch_id = ?, "
                "active_head_message_id = ?, updated_at = ? "
                "WHERE conversation_id = ?",
                (
                    message.branch_id,
                    message.message_id,
                    message.created_at,
                    conversation_id,
                ),
            )
        return message

    def _message_path(
        self,
        conversation_id: str,
        head_message_id: str,
        messages: dict[str, ConversationMessage] | None = None,
    ) -> list[ConversationMessage]:
        if messages is None:
            rows = self.scope.fetchall(
                "SELECT * FROM conversation_messages WHERE conversation_id = ? "
                "ORDER BY created_at, rowid",
                (conversation_id,),
            )
            messages = {
                row["message_id"]: self._conversation_message(row)
                for row in rows
            }
        path: list[ConversationMessage] = []
        seen: set[str] = set()
        current = head_message_id
        while current and current in messages and current not in seen:
            seen.add(current)
            message = messages[current]
            path.append(message)
            current = message.parent_message_id
        return list(reversed(path))

    def list_conversation_messages(
        self,
        conversation_id: str,
        branch_id: str = "",
    ) -> list[ConversationMessage]:
        conversation = self.scope.fetchone(
            "SELECT * FROM conversations WHERE conversation_id = ?",
            (conversation_id,),
        )
        if conversation is None:
            return []
        rows = self.scope.fetchall(
            "SELECT * FROM conversation_messages WHERE conversation_id = ? "
            "ORDER BY created_at, rowid",
            (conversation_id,),
        )
        messages = {
            row["message_id"]: self._conversation_message(row)
            for row in rows
        }
        if not messages:
            return []
        selected_branch = branch_id or conversation["active_branch_id"]
        if selected_branch and selected_branch != conversation["active_branch_id"]:
            branch_messages = [
                message for message in messages.values()
                if message.branch_id == selected_branch
            ]
            if not branch_messages:
                return []
            head = max(
                branch_messages,
                key=lambda message: (message.created_at, message.message_id),
            ).message_id
        else:
            head = conversation["active_head_message_id"]
        path = self._message_path(conversation_id, head, messages)
        if not path:
            return []
        branches = {message.branch_id for message in messages.values()}
        legacy = (
            len(branches) == 1
            and all(not message.parent_message_id for message in messages.values())
        )
        if legacy:
            return sorted(
                messages.values(),
                key=lambda message: (message.created_at, message.message_id),
            )
        return path

    def conversation_path_to_message(
        self,
        conversation_id: str,
        message_id: str,
    ) -> list[ConversationMessage]:
        rows = self.scope.fetchall(
            "SELECT * FROM conversation_messages WHERE conversation_id = ? "
            "ORDER BY created_at, rowid",
            (conversation_id,),
        )
        messages = {
            row["message_id"]: self._conversation_message(row)
            for row in rows
        }
        if message_id not in messages:
            return []
        return self._message_path(conversation_id, message_id, messages)

    def get_conversation_message(
        self,
        conversation_id: str,
        message_id: str,
    ) -> ConversationMessage | None:
        row = self.scope.fetchone(
            "SELECT * FROM conversation_messages "
            "WHERE conversation_id = ? AND message_id = ?",
            (conversation_id, message_id),
        )
        return self._conversation_message(row) if row else None

    def create_conversation_branch(
        self,
        conversation_id: str,
        *,
        parent_branch_id: str = "",
        forked_from_message_id: str = "",
    ) -> ConversationBranch:
        branch = ConversationBranch(
            branch_id=str(uuid.uuid4()),
            conversation_id=conversation_id,
            parent_branch_id=parent_branch_id,
            forked_from_message_id=forked_from_message_id,
            created_at=iso_now(),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO conversation_branches "
                "(branch_id, conversation_id, parent_branch_id, "
                " forked_from_message_id, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    branch.branch_id,
                    branch.conversation_id,
                    branch.parent_branch_id,
                    branch.forked_from_message_id,
                    branch.created_at,
                ),
            )
        return branch

    def list_conversation_branches(self, conversation_id: str) -> list[ConversationBranch]:
        rows = self.scope.fetchall(
            "SELECT * FROM conversation_branches WHERE conversation_id = ? "
            "ORDER BY created_at, rowid",
            (conversation_id,),
        )
        return [
            ConversationBranch(
                branch_id=row["branch_id"],
                conversation_id=row["conversation_id"],
                parent_branch_id=row["parent_branch_id"],
                forked_from_message_id=row["forked_from_message_id"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def edit_conversation_message(
        self,
        conversation_id: str,
        user_id: int,
        message_id: str,
        content: str,
    ) -> ConversationMessage | None:
        if self.get_conversation(conversation_id, user_id) is None:
            return None
        row = self.scope.fetchone(
            "SELECT * FROM conversation_messages "
            "WHERE conversation_id = ? AND message_id = ?",
            (conversation_id, message_id),
        )
        if row is None:
            return None
        original = self._conversation_message(row)
        now = iso_now()
        branch_id = str(uuid.uuid4())
        revised_id = str(uuid.uuid4())
        revised = ConversationMessage(
            message_id=revised_id,
            id=revised_id,
            conversation_id=conversation_id,
            role=original.role,
            content=content,
            parent_message_id=original.parent_message_id,
            branch_id=branch_id,
            revision=original.revision + 1,
            status="active",
            edited_at=now,
            created_at=now,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO conversation_branches "
                "(branch_id, conversation_id, parent_branch_id, "
                " forked_from_message_id, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    branch_id,
                    conversation_id,
                    original.branch_id,
                    original.parent_message_id,
                    now,
                ),
            )
            connection.execute(
                "INSERT INTO conversation_messages "
                "(message_id, conversation_id, role, content, parent_message_id, "
                " branch_id, revision, status, edited_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    revised.message_id,
                    conversation_id,
                    revised.role,
                    revised.content,
                    revised.parent_message_id,
                    revised.branch_id,
                    revised.revision,
                    revised.status,
                    revised.edited_at,
                    revised.created_at,
                ),
            )
            connection.execute(
                "UPDATE conversations SET active_branch_id = ?, "
                "active_head_message_id = ?, updated_at = ? "
                "WHERE conversation_id = ?",
                (branch_id, revised.message_id, now, conversation_id),
            )
        return revised

    def revert_conversation(
        self,
        conversation_id: str,
        user_id: int,
        message_id: str,
    ) -> Conversation | None:
        if self.get_conversation(conversation_id, user_id) is None:
            return None
        row = self.scope.fetchone(
            "SELECT * FROM conversation_messages "
            "WHERE conversation_id = ? AND message_id = ?",
            (conversation_id, message_id),
        )
        if row is None:
            return None
        message = self._conversation_message(row)
        with self.scope.transaction() as connection:
            connection.execute(
                "UPDATE conversations SET active_branch_id = ?, "
                "active_head_message_id = ?, updated_at = ? "
                "WHERE conversation_id = ? AND user_id = ?",
                (
                    message.branch_id,
                    message.message_id,
                    iso_now(),
                    conversation_id,
                    user_id,
                ),
            )
        return self.get_conversation(conversation_id, user_id)

    def switch_conversation_branch(
        self,
        conversation_id: str,
        user_id: int,
        branch_id: str,
    ) -> Conversation | None:
        if self.get_conversation(conversation_id, user_id) is None:
            return None
        row = self.scope.fetchone(
            "SELECT * FROM conversation_messages "
            "WHERE conversation_id = ? AND branch_id = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (conversation_id, branch_id),
        )
        if row is None:
            return None
        message = self._conversation_message(row)
        with self.scope.transaction() as connection:
            connection.execute(
                "UPDATE conversations SET active_branch_id = ?, "
                "active_head_message_id = ?, updated_at = ? "
                "WHERE conversation_id = ? AND user_id = ?",
                (
                    branch_id,
                    message.message_id,
                    iso_now(),
                    conversation_id,
                    user_id,
                ),
            )
        return self.get_conversation(conversation_id, user_id)

    def fork_conversation(
        self,
        conversation_id: str,
        user_id: int,
        message_id: str,
        title: str = "",
    ) -> Conversation | None:
        source = self.get_conversation(conversation_id, user_id)
        if source is None:
            return None
        rows = self.scope.fetchall(
            "SELECT * FROM conversation_messages WHERE conversation_id = ? "
            "ORDER BY created_at, rowid",
            (conversation_id,),
        )
        messages = {
            row["message_id"]: self._conversation_message(row)
            for row in rows
        }
        if message_id not in messages:
            return None
        path = self._message_path(conversation_id, message_id, messages)
        forked = self.create_conversation(
            user_id,
            title or (f"{source.title} (fork)" if source.title else "Fork"),
        )
        for message in path:
            self.add_conversation_message(
                forked.conversation_id,
                message.role,
                message.content,
            )
        return self.get_conversation(forked.conversation_id, user_id)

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
                    "DELETE FROM conversation_branches WHERE conversation_id = ?",
                    (conversation_id,),
                )
            connection.execute(
                "DELETE FROM conversations WHERE user_id = ?", (user_id,)
            )
            agent_ids = [
                row["agent_id"]
                for row in connection.execute(
                    "SELECT agent_id FROM agent_definitions WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
            ]
            for agent_id in agent_ids:
                connection.execute(
                    "DELETE FROM agent_prompt_versions WHERE agent_id = ?",
                    (agent_id,),
                )
            counts["agent_definitions"] = connection.execute(
                "DELETE FROM agent_definitions WHERE user_id = ?",
                (user_id,),
            ).rowcount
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
            user_id=user_id,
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
                user_id=int(row["user_id"]),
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
            user_id=int(row["user_id"]),
            agent_id=row["agent_id"],
            cron=row["cron"],
            enabled=bool(row["enabled"]),
            input=_load(row["input"]),
            last_run_at=row["last_run_at"] if "last_run_at" in row.keys() else "",
            next_run_at=row["next_run_at"] if "next_run_at" in row.keys() else "",
        )

    def _plan(self, row) -> Plan:
        steps = self.scope.fetchall(
            "SELECT * FROM agent_run_plan_steps "
            "WHERE plan_id = ? ORDER BY step_index",
            (row["plan_id"],),
        )
        return Plan(
            plan_id=row["plan_id"],
            run_id=row["run_id"],
            revision=int(row["revision"]),
            goal=row["goal"],
            source=row["source"],
            status=row["status"],
            created_at=row["created_at"],
            steps=[
                PlanStep(
                    step_id=step["step_id"].split(":", 1)[-1],
                    goal=step["goal"],
                    tools=tuple(_load_list(step["tools"])),
                    acceptance=step["acceptance"],
                    depends_on=tuple(_load_list(step["depends_on"])),
                    status=step["status"],
                    result=step["result"],
                    error=step["error"],
                )
                for step in steps
            ],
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
            tools=tuple(dict.fromkeys(
                TOOL_ALIASES.get(name, name)
                for name in _load_list(row["tools"])
            )),
            hidden=bool(row["hidden"]),
            strategy=row["strategy"] if "strategy" in row.keys() else "react",
            user_id=row["user_id"] if "user_id" in row.keys() else None,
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
            checkpoint_id=row["checkpoint_id"] if "checkpoint_id" in row.keys() else "",
            branch_of_run_id=row["branch_of_run_id"] if "branch_of_run_id" in row.keys() else "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
