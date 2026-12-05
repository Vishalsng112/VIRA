"""Agent profiles, context, streaming, orchestration and API parity tests."""

from __future__ import annotations

import asyncio
import base64
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.agent.contracts import (
    AgentDefinition,
    ChatAttachment,
    AgentDefinitionCreate,
    AgentDefinitionUpdate,
    RunStatus,
    TaskRequest,
    TodoCreateRequest,
)
from vira_server.agent.profiles import ProfileCatalog, load_profiles
from vira_server.agent.runtime import AgentRuntime
from vira_server.agent.service import AgentService
from vira_server.agent.store import AgentStore
from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import ForbiddenError
from vira_server.identity.contracts import UserPrincipal
from vira_server.integrations.contracts import LLMResponse
from vira_server.knowledge.contracts import KnowledgeCreateRequest
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.settings import ServerSettings
from vira_server.security.contracts import PolicyRule
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.packs import build_builtin_registry
from vira_server.tools.store import ToolCallStore


class CapturingProvider:
    def __init__(self, responses=None) -> None:
        self.responses = list(responses or [])
        self.requests = []

    async def chat(self, request):
        self.requests.append(request)
        if self.responses:
            return self.responses.pop(0)
        return LLMResponse(text=f"Echo: {request.messages[-1].content}", model=request.model)


class TwoToolProvider:
    def __init__(self) -> None:
        self.calls = 0
        self.requests = []

    async def chat(self, request):
        self.calls += 1
        self.requests.append(request)
        if self.calls == 1:
            return LLMResponse(
                text="",
                model="fake",
                tool_calls=[
                    {"id": "a", "name": "core.echo", "arguments": {"text": "x" * 500}},
                    {"id": "b", "name": "core.now", "arguments": {}},
                ],
            )
        return LLMResponse(text="finished", model="fake")


class AgentParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.ownership = build_ownership_registry()
        self.principal = UserPrincipal(
            user_id=1,
            public_id="public",
            username="admin",
            roles=("admin",),
        )
        self.store = AgentStore(self.database, self.ownership)
        self.knowledge = KnowledgeService(
            KnowledgeStore(self.database, self.ownership),
            MemoryStore(self.database, self.ownership),
            DocumentStore(self.database, self.ownership),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _service(self, provider=None, settings=None):
        active = settings or self.settings
        security = SecurityService(
            PolicyEngine((
                PolicyRule(
                    rule_id="allow",
                    effect="allow",
                    capability="tool.execute",
                    resource_pattern="core.*",
                ),
            )),
            ApprovalStore(self.database, self.ownership),
            GrantStore(self.database, self.ownership),
        )
        self.tools = ToolExecutor(
            build_builtin_registry(),
            security,
            ToolCallStore(self.database, self.ownership),
        )
        self.runtime = AgentRuntime(
            self.store,
            self.tools,
            provider=provider,
            knowledge=self.knowledge,
            settings=active,
        )
        return AgentService(self.store, self.runtime, active)

    def test_profiles_catalog_and_prompt_history(self):
        profiles = load_profiles()
        names = {profile.name for profile in profiles}
        self.assertTrue({"chat", "curator", "researcher", "reviewer"} <= names)
        catalog = ProfileCatalog()
        self.assertIsNotNone(catalog.get("curator"))
        service = self._service()
        definitions = service.list_definitions()
        names = {definition.name for definition in definitions}
        self.assertTrue({"assistant", "chat", "curator"} <= names)
        curator = service.definition("curator")
        self.assertEqual(curator.strategy, "plan_execute")
        versions = service.prompt_history("curator")
        self.assertGreaterEqual(len(versions), 1)

    def test_create_update_delete_agent_definition(self):
        service = self._service()
        created = service.create_agent(AgentDefinitionCreate(
            name="helper",
            description="Custom helper",
            prompt="Help the user with workspace tasks.",
            tools=("core.echo",),
            max_steps=3,
        ))
        self.assertEqual(created.name, "helper")
        self.assertIsNotNone(service.definition("helper"))
        self.assertIn("helper", [
            item.name for item in service.list_definitions()
        ])
        with self.assertRaises(Exception):
            service.create_agent(AgentDefinitionCreate(
                name="helper", prompt="duplicate"
            ))
        with self.assertRaises(Exception):
            service.create_agent(AgentDefinitionCreate(
                name="bad-tools",
                prompt="bad",
                tools=("missing.tool",),
            ))
        updated = service.update_agent("helper", AgentDefinitionUpdate(
            prompt="Updated helper prompt.",
            max_steps=4,
        ))
        self.assertEqual(updated.max_steps, 4)
        self.assertGreaterEqual(len(service.prompt_history("helper")), 2)
        self.assertTrue(service.delete_agent("helper"))
        with self.assertRaises(Exception):
            service.delete_agent("assistant")

    def test_private_agent_reads_are_owner_scoped(self):
        service = self._service()
        service.create_agent(AgentDefinitionCreate(
            name="private",
            description="Private agent",
            prompt="SECRET-PROMPT-MARKER",
        ), user_id=1)
        self.assertEqual(
            service.definition_for_user("private", 1).name,
            "private",
        )
        with self.assertRaises(Exception):
            service.definition_for_user("private", 2)
        with self.assertRaises(Exception):
            service.prompt_history("private", 2)

    def test_chat_attachments_are_injected(self):
        provider = CapturingProvider()
        service = self._service(provider)
        attachment = ChatAttachment(
            filename="notes.txt",
            content_base64=base64.b64encode(b"attachment secret").decode(),
            content_type="text/plain",
        )
        run = asyncio.run(service.chat(
            "chat", 1, "Summarize the file",
            attachments=[attachment],
        ))
        self.assertEqual(run.status, "succeeded")
        content = provider.requests[-1].messages[-1].content
        self.assertIn("attachment secret", content)
        self.assertIn("notes.txt", content)

    def test_run_context_event_order(self):
        service = self._service()
        run = asyncio.run(service.run(
            "assistant", TaskRequest(message="hello", user_id=1)
        ))
        types = [
            event.event_type
            for event in service.list_events(run.run_id)
        ]
        self.assertEqual(types, [
            "run.started",
            "context.assembled",
            "run.checkpoint",
            "llm.response",
            "run.checkpoint",
            "run.finished",
            "run.checkpoint",
        ])

    def test_chat_agent_is_builtin(self):
        service = self._service()
        chat = service.definition("chat")
        self.assertEqual(chat.name, "chat")
        self.assertEqual(chat.strategy, "react")
        run = asyncio.run(service.run(
            "chat",
            TaskRequest(message="hello chat", user_id=1),
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertIn("Echo", run.result)

    def test_knowledge_context_and_plan_strategy(self):
        self.knowledge.write(
            KnowledgeCreateRequest(content="The release codename is Aurora"),
            user_id=1,
        )
        provider = CapturingProvider()
        service = self._service(provider)
        run = asyncio.run(service.run(
            "curator",
            TaskRequest(message="What is the release codename?", user_id=1),
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        system = provider.requests[0].messages[0].content
        self.assertIn("Aurora", system)
        events = [event.event_type for event in service.list_events(run.run_id)]
        self.assertIn("context.assembled", events)
        self.assertIn("run.plan", events)
        plans = self.store.list_plans(run.run_id)
        self.assertTrue(plans)
        self.assertTrue(plans[0].steps)
        self.assertTrue(all(
            step.status == "completed" for step in plans[0].steps
        ))

    def test_reflexion_retries_without_prompt_mutation(self):
        reflection = json.dumps({
            "failure": "invalid tool arguments",
            "lesson": "call core.echo with a text field",
        })
        provider = CapturingProvider([
            LLMResponse(
                text="",
                model="fake",
                tool_calls=[{
                    "id": "bad",
                    "name": "core.echo",
                    "arguments": {},
                }],
            ),
            LLMResponse(text="draft", model="fake"),
            LLMResponse(text=reflection, model="fake"),
            LLMResponse(text="recovered", model="fake"),
        ])
        service = self._service(provider)
        created = service.create_agent(AgentDefinitionCreate(
            name="reflector",
            description="reflection test",
            prompt="Do not change this prompt.",
            strategy="reflexion",
            max_steps=5,
        ))
        run = asyncio.run(service.run(
            "reflector", TaskRequest(message="try the tool", user_id=1)
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertEqual(run.result, "recovered")
        reflections = self.store.list_reflections(run.run_id)
        self.assertEqual(len(reflections), 1)
        self.assertIn("text field", reflections[0].lesson)
        self.assertEqual(
            service.definition("reflector").prompt,
            "Do not change this prompt.",
        )
        events = [
            event.event_type for event in service.list_events(run.run_id)
        ]
        self.assertIn("run.reflection", events)

    def test_review_failure_repairs_once(self):
        first_review = json.dumps({
            "passed": False,
            "issues": ["missing evidence"],
            "required_fixes": ["add evidence"],
            "summary": "needs repair",
        })
        second_review = json.dumps({
            "passed": True,
            "issues": [],
            "required_fixes": [],
            "summary": "accepted",
        })
        provider = CapturingProvider([
            LLMResponse(text="draft", model="fake"),
            LLMResponse(text=first_review, model="fake"),
            LLMResponse(text="fixed", model="fake"),
            LLMResponse(text=second_review, model="fake"),
        ])
        service = self._service(provider)
        run = asyncio.run(service.run(
            "reviewer", TaskRequest(message="review this", user_id=1)
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertEqual(run.result, "fixed")
        reviews = self.store.list_reviews(run.run_id)
        self.assertEqual(len(reviews), 2)
        self.assertFalse(reviews[0].passed)
        self.assertTrue(reviews[1].passed)
        events = [
            event.event_type for event in service.list_events(run.run_id)
        ]
        self.assertEqual(events.count("run.review"), 2)

    def test_plan_failure_replans_once(self):
        first_plan = json.dumps({
            "goal": "recover from a failed step",
            "steps": [
                {
                    "step_id": "a",
                    "goal": "call echo with invalid arguments",
                    "tools": ["core.echo"],
                },
                {
                    "step_id": "b",
                    "goal": "return the answer",
                    "depends_on": ["a"],
                },
            ],
        })
        second_plan = json.dumps({
            "goal": "recover from a failed step",
            "steps": [
                {"step_id": "b", "goal": "return the answer"},
            ],
        })
        provider = CapturingProvider([
            LLMResponse(text=first_plan, model="fake"),
            LLMResponse(
                text="",
                model="fake",
                tool_calls=[{
                    "id": "bad",
                    "name": "core.echo",
                    "arguments": {},
                }],
            ),
            LLMResponse(text=second_plan, model="fake"),
            LLMResponse(text="recovered", model="fake"),
        ])
        service = self._service(provider)
        run = asyncio.run(service.run(
            "curator", TaskRequest(message="recover", user_id=1)
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertEqual(run.result, "recovered")
        events = [
            event.event_type for event in service.list_events(run.run_id)
        ]
        self.assertIn("run.replan", events)
        plans = self.store.list_plans(run.run_id)
        self.assertEqual(len(plans), 2)
        self.assertEqual(plans[0].steps[0].status, "failed")
        self.assertEqual(plans[1].steps[0].status, "completed")

    def test_review_strategy_event(self):
        service = self._service()
        run = asyncio.run(service.run(
            "reviewer", TaskRequest(message="review this", user_id=1)
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        events = [
            event.event_type for event in service.list_events(run.run_id)
        ]
        self.assertIn("run.review", events)

    def test_todos_questions_lessons_and_verification(self):
        service = self._service()
        run = asyncio.run(service.run(
            "assistant", TaskRequest(message="hello", user_id=1)
        ))
        todo = service.add_todo(run.run_id, "follow up")
        self.assertTrue(service.complete_todo(todo.todo_id))
        question = service.add_question(run.run_id, "Which format?", "Choose one")
        self.assertTrue(service.list_questions(run.run_id))
        lesson = service.add_lesson(1, "Prefer concise answers", "assistant")
        self.assertTrue(service.list_lessons(1))
        self.assertEqual(lesson.agent_id, "assistant")
        verification = service.verify(run.run_id, 1)
        self.assertTrue(verification.verified)
        timeline = service.timeline(run.run_id)
        self.assertTrue(timeline["events"])
        self.assertTrue(timeline["messages"])
        metrics = service.metrics(1)
        self.assertEqual(metrics.runs, 1)
        self.assertEqual(metrics.succeeded, 1)
        self.assertEqual(question.status, "open")

    def test_streaming_events(self):
        service = self._service()

        async def collect():
            events = []
            async for event in service.stream(
                "assistant",
                TaskRequest(message="stream", user_id=1),
            ):
                events.append(event)
            return events

        events = asyncio.run(collect())
        types = [event.event_type for event in events]
        self.assertEqual(types[0], "run.started")
        self.assertIn("run.finished", types)

    def test_subagent_limits_and_depth(self):
        settings = self.settings.model_copy(update={
            "agent_max_subagent_depth": 1,
            "agent_max_subagents_per_run": 1,
        })
        service = self._service(settings=settings)
        parent = asyncio.run(service.run(
            "assistant", TaskRequest(message="parent", user_id=1)
        ))
        child = asyncio.run(service.run_subagent(
            parent.run_id, "researcher", "child", 1, self.principal
        ))
        self.assertIsNotNone(child)
        self.assertEqual(child.depth, 1)
        second = asyncio.run(service.run_subagent(
            parent.run_id, "researcher", "second", 1, self.principal
        ))
        self.assertIsNone(second)
        too_deep = asyncio.run(service.run_subagent(
            child.run_id, "researcher", "grandchild", 1, self.principal
        ))
        self.assertIsNone(too_deep)

    def test_tool_truncation_and_parallel_calls(self):
        settings = self.settings.model_copy(update={"agent_tool_result_max_chars": 128})
        provider = TwoToolProvider()
        service = self._service(provider=provider, settings=settings)
        run = asyncio.run(service.run(
            "assistant",
            TaskRequest(
                message="tools",
                user_id=1,
                principal=self.principal,
            ),
        ))
        self.assertEqual(run.result, "finished")
        tool_events = [
            event for event in service.list_events(run.run_id)
            if event.event_type == "tool.call"
        ]
        self.assertEqual(len(tool_events), 2)
        messages = service.list_messages(run.run_id)
        self.assertTrue(messages)
        steps = [
            event for event in service.list_events(run.run_id)
            if event.event_type == "tool.call"
        ]
        self.assertTrue(all(step.payload.get("ok") for step in steps))
        tool_messages = [
            message.content
            for message in provider.requests[-1].messages
            if message.role.value == "tool"
        ]
        self.assertTrue(tool_messages)
        self.assertTrue(any("[truncated]" in item for item in tool_messages))

    def test_run_timeout_is_enforced(self):
        class SlowProvider:
            async def chat(self, request):
                await asyncio.sleep(0.2)
                return LLMResponse(text="late", model="slow")

        settings = self.settings.model_copy(update={"agent_run_timeout_seconds": 0.01})
        service = self._service(provider=SlowProvider(), settings=settings)
        run = asyncio.run(service.run(
            "assistant", TaskRequest(message="slow", user_id=1)
        ))
        self.assertEqual(run.status, RunStatus.FAILED)
        self.assertIn("timed out", run.error)

    def test_agent_ownership_isolation(self):
        service = self._service()
        service.create_agent(AgentDefinitionCreate(
            name="private-helper",
            description="owned by user 1",
            prompt="Private helper.",
        ), user_id=1)
        visible = [item.name for item in service.list_definitions(2)]
        self.assertNotIn("private-helper", visible)
        with self.assertRaises(ForbiddenError):
            service.update_agent(
                "private-helper",
                AgentDefinitionUpdate(prompt="hijacked"),
                user_id=2,
            )
        with self.assertRaises(ForbiddenError):
            asyncio.run(service.run(
                "private-helper",
                TaskRequest(message="hello", user_id=2),
            ))

    def test_legacy_tool_names_migrate_to_dev_tools(self):
        self.store.upsert_definition(AgentDefinition(
            name="legacy-tools",
            description="legacy",
            prompt="Legacy agent.",
            tools=("workspace.read", "workspace.write", "shell.run"),
        ))
        migrated = self._service()
        definition = migrated.definition("legacy-tools")
        self.assertEqual(
            definition.tools,
            ("dev.read", "dev.write", "dev.exec"),
        )

    def test_schedule_ignores_client_user_id(self):
        service = self._service()
        now = datetime.now(timezone.utc)
        cron = f"{now.minute} {now.hour} * * *"
        schedule = service.create_schedule(
            1,
            "assistant",
            cron,
            {"message": "scheduled", "user_id": 2},
        )
        self.assertEqual(schedule.user_id, 1)
        self.assertNotIn("user_id", schedule.input)
        runs = asyncio.run(service.run_due_schedules(now))
        self.assertTrue(runs)
        self.assertEqual(runs[-1].user_id, 1)

    def test_schedule_mailbox_and_workflow(self):
        service = self._service()
        now = datetime.now(timezone.utc)
        cron = f"{now.minute} {now.hour} * * *"
        schedule = service.create_schedule(
            1, "assistant", cron, {"message": "scheduled", "user_id": 1}
        )
        runs = asyncio.run(service.run_due_schedules(now))
        self.assertTrue(runs)
        self.assertEqual(runs[-1].conversation_id, f"schedule:{schedule.schedule_id}")
        self.assertFalse(asyncio.run(service.run_due_schedules(now)))
        mail = service.send_mail("agent-a", "agent-b", "hello")
        self.assertEqual(service.list_mail("agent-b")[0].message_id, mail.message_id)
        workflow = service.create_workflow(1, [{"task": "one"}, {"task": "two"}], {})
        self.assertEqual(workflow.status, "pending")
        started = service.advance_workflow(workflow.workflow_id, 1)
        self.assertEqual(started.status, "running")
        finished = service.advance_workflow(workflow.workflow_id, 1)
        self.assertEqual(finished.status, "running")
        self.assertEqual(
            service.advance_workflow(workflow.workflow_id, 1).status,
            "succeeded",
        )


class AgentParityApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        self.app = create_app(self.settings)
        self.client_context = TestClient(self.app)
        self.client = self.client_context.__enter__()
        self.client.post("/api/v1/auth/setup", json={
            "username": "admin", "password": "password123",
        })
        self.client.post("/api/v1/auth/login", json={
            "username": "admin", "password": "password123",
        })

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_stream_timeline_metrics_and_verification(self):
        stream = self.client.post("/api/v1/agents/assistant/runs/stream", json={
            "message": "stream api",
        })
        self.assertEqual(stream.status_code, 200)
        self.assertIn("run.started", stream.text)
        self.assertIn("run.finished", stream.text)
        run = self.client.post("/api/v1/agents/assistant/runs", json={
            "message": "api run",
        })
        run_id = run.json()["run_id"]
        self.assertEqual(
            self.client.get(f"/api/v1/runs/{run_id}/timeline").status_code,
            200,
        )
        self.assertEqual(
            self.client.get(f"/api/v1/runs/{run_id}/verify").json()["verified"],
            True,
        )
        metrics = self.client.get("/api/v1/runs/metrics")
        self.assertGreaterEqual(metrics.json()["runs"], 1)
        prompt = self.client.get("/api/v1/agents/assistant/prompts")
        self.assertEqual(prompt.status_code, 200)
        self.assertTrue(prompt.json())

    def test_private_agent_read_routes_are_owner_scoped(self):
        created = self.client.post("/api/v1/agents", json={
            "name": "private-agent",
            "description": "Private agent",
            "prompt": "SECRET-PROMPT-MARKER",
            "tools": [],
            "max_steps": 3,
            "strategy": "react",
        })
        self.assertEqual(created.status_code, 200)
        member = self.client.post("/api/v1/admin/users", json={
            "username": "member",
            "password": "password123",
            "role": "user",
        })
        self.assertEqual(member.status_code, 200)
        self.client.post("/api/v1/auth/logout")
        self.client.post("/api/v1/auth/login", json={
            "username": "member",
            "password": "password123",
        })
        for path in (
            "/api/v1/agents/private-agent",
            "/api/v1/agents/private-agent/versions",
            "/api/v1/agents/private-agent/prompts",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_agent_creation_and_chat_endpoints(self):
        created = self.client.post("/api/v1/agents", json={
            "name": "support",
            "description": "Support agent",
            "prompt": "Answer support questions clearly.",
            "tools": ["core.echo"],
            "max_steps": 3,
            "strategy": "react",
        })
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["name"], "support")
        updated = self.client.patch("/api/v1/agents/support", json={
            "prompt": "Answer support questions with empathy.",
            "max_steps": 4,
        })
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["max_steps"], 4)
        chat = self.client.post("/api/v1/chat", json={
            "message": "hello support",
            "agent_id": "support",
        })
        self.assertEqual(chat.status_code, 200)
        self.assertEqual(chat.json()["status"], "succeeded")
        self.assertEqual(chat.json()["agent_id"], "support")
        conversation_id = chat.json()["conversation_id"]
        self.assertEqual(conversation_id, chat.json()["conversation_id"])
        second = self.client.post("/chat", json={
            "message": "second turn",
            "agent_id": "support",
            "conversation_id": conversation_id,
        })
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["conversation_id"], conversation_id)
        stream = self.client.post("/chat/stream", json={
            "message": "stream chat",
            "agent_id": "chat",
        })
        self.assertEqual(stream.status_code, 200)
        self.assertIn("run.started", stream.text)
        legacy_stream = self.client.post("/api/v1/chat/stream", json={
            "message": "legacy stream",
            "agent_id": None,
        })
        self.assertEqual(legacy_stream.status_code, 200)
        lines = [json.loads(line) for line in legacy_stream.text.splitlines() if line]
        self.assertTrue(any(item["type"] == "assistant_delta" for item in lines))
        self.assertEqual(lines[-1]["type"], "done")
        deleted = self.client.delete("/api/v1/agents/support")
        self.assertTrue(deleted.json()["deleted"])

    def test_todos_lessons_mailbox_workflows_and_schedules(self):
        run = self.client.post("/api/v1/agents/assistant/runs", json={
            "message": "api orchestration",
        })
        run_id = run.json()["run_id"]
        todo = self.client.post(f"/api/v1/runs/{run_id}/todos", json={
            "content": "follow up",
        })
        self.assertEqual(todo.status_code, 200)
        self.assertTrue(self.client.post(
            f"/api/v1/todos/{todo.json()['todo_id']}/complete"
        ).json()["completed"])
        self.assertTrue(self.client.get(f"/api/v1/runs/{run_id}/todos").json())
        question = self.client.post(f"/api/v1/runs/{run_id}/questions", json={
            "header": "Question", "body": "Body",
        })
        self.assertEqual(question.status_code, 200)
        lesson = self.client.post("/api/v1/lessons", json={
            "content": "lesson", "agent_id": "assistant",
        })
        self.assertEqual(lesson.status_code, 200)
        self.assertTrue(self.client.get("/api/v1/lessons").json())
        mail = self.client.post("/api/v1/mailbox", json={
            "recipient_id": "agent-b", "content": "hello",
        })
        self.assertEqual(mail.status_code, 200)
        self.assertTrue(self.client.get("/api/v1/mailbox", params={
            "recipient_id": "agent-b",
        }).json())
        workflow = self.client.post("/api/v1/workflows", json={
            "steps": [{"task": "one"}],
        })
        self.assertEqual(workflow.status_code, 200)
        advanced = self.client.post(
            f"/api/v1/workflows/{workflow.json()['workflow_id']}/advance"
        )
        self.assertEqual(advanced.status_code, 200)
        due = self.client.post("/api/v1/schedules/run-due")
        self.assertEqual(due.status_code, 200)


if __name__ == "__main__":
    unittest.main()
