"""Agent runtime, run persistence, cancellation and schedule tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from httpx import Response

from vira_server.agent.contracts import AgentDefinitionUpdate, RunStatus, TaskRequest
from vira_server.agent.runtime import AgentRuntime
from vira_server.agent.service import AgentService
from vira_server.agent.store import AgentStore
from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.identity.contracts import UserPrincipal
from vira_server.integrations.contracts import LLMResponse
from vira_server.platform.settings import ServerSettings
from vira_server.security.contracts import PolicyRule
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.packs import build_builtin_registry
from vira_server.tools.store import ToolCallStore


class ToolCallingProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def chat(self, request):
        self.calls += 1
        if self.calls == 1:
            return LLMResponse(
                text="",
                model="fake",
                tool_calls=[{
                    "id": "call-1",
                    "name": "core.echo",
                    "arguments": {"text": "tool-result"},
                }],
            )
        return LLMResponse(text="finished", model="fake")


class LoopingProvider:
    def __init__(self) -> None:
        self.calls = 0
        self.tool_calls = 0

    async def chat(self, request):
        self.calls += 1
        if not request.tools:
            return LLMResponse(text="partial summary", model="fake")
        self.tool_calls += 1
        return LLMResponse(
            text="",
            model="fake",
            tool_calls=[{
                "id": f"call-{self.calls}",
                "name": "core.echo",
                "arguments": {"text": "same"},
            }],
        )


class SteppingProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def chat(self, request):
        self.calls += 1
        if not request.tools:
            return LLMResponse(text="step summary", model="fake")
        return LLMResponse(
            text="",
            model="fake",
            tool_calls=[{
                "id": f"call-{self.calls}",
                "name": "core.echo",
                "arguments": {"text": f"step-{self.calls}"},
            }],
        )


class CapturingKnowledge:
    def __init__(self) -> None:
        self.captured = []

    def search(self, query):
        return []

    def capture_run(self, run, message, organization_id):
        self.captured.append((run, message, organization_id))
        return "memory-1"


class AgentServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.principal = UserPrincipal(
            user_id=1,
            public_id="public",
            username="admin",
            roles=("admin",),
        )
        security = SecurityService(
            PolicyEngine((
                PolicyRule(
                    rule_id="allow",
                    effect="allow",
                    capability="tool.execute",
                    resource_pattern="core.*",
                ),
            )),
            ApprovalStore(self.database, self.registry),
            GrantStore(self.database, self.registry),
        )
        self.store = AgentStore(self.database, self.registry)
        self.tools = ToolExecutor(
            build_builtin_registry(),
            security,
            ToolCallStore(self.database, self.registry),
        )
        self.runtime = AgentRuntime(self.store, self.tools)
        self.agents = AgentService(self.store, self.runtime)

    def tearDown(self):
        self.tmp.cleanup()

    def test_run_persists_result_and_events(self):
        run = __import__("asyncio").run(self.agents.run(
            "assistant",
            TaskRequest(message="hello", principal=self.principal, user_id=1),
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertEqual(run.result, "Echo: hello")
        events = self.agents.list_events(run.run_id)
        self.assertEqual(events[0].event_type, "run.started")
        self.assertIn("run.finished", [event.event_type for event in events])
        self.assertEqual(events[-1].event_type, "run.checkpoint")
        self.assertEqual(events[-1].payload["reason"], "run.finished")
        self.assertEqual(len(self.agents.list_messages(run.run_id)), 2)

    def test_tool_call_is_executed(self):
        runtime = AgentRuntime(self.store, self.tools, ToolCallingProvider())
        service = AgentService(self.store, runtime)
        run = __import__("asyncio").run(service.run(
            "assistant",
            TaskRequest(message="use tool", principal=self.principal, user_id=1),
        ))
        self.assertEqual(run.result, "finished")
        events = service.list_events(run.run_id)
        event_types = [event.event_type for event in events]
        self.assertIn("tool.call", event_types)
        tool_event = next(
            event for event in events if event.event_type == "tool.call"
        )
        self.assertEqual(tool_event.payload["tool"], "core.echo")
        self.assertEqual(
            tool_event.payload["input"], {"text": "tool-result"}
        )
        self.assertIn("tool-result", tool_event.payload["output"])
        self.assertTrue(tool_event.payload["ok"])
        self.assertEqual(tool_event.payload["error"], "")

    def test_successful_run_captures_episode(self):
        knowledge = CapturingKnowledge()
        runtime = AgentRuntime(
            self.store, self.tools, knowledge=knowledge)
        service = AgentService(self.store, runtime)
        run = __import__("asyncio").run(service.run(
            "assistant",
            TaskRequest(message="remember this", principal=self.principal, user_id=1),
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertEqual(len(knowledge.captured), 1)
        captured, message, _ = knowledge.captured[0]
        self.assertEqual(captured.run_id, run.run_id)
        self.assertEqual(message, "remember this")

    def test_repeated_tool_calls_end_with_partial_answer(self):
        provider = LoopingProvider()
        runtime = AgentRuntime(self.store, self.tools, provider)
        service = AgentService(self.store, runtime)
        service.update_agent("assistant", AgentDefinitionUpdate(max_steps=10), 1)
        run = __import__("asyncio").run(service.run(
            "assistant",
            TaskRequest(message="loop", principal=self.principal, user_id=1),
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertEqual(run.result, "partial summary")
        self.assertEqual(provider.tool_calls, 3)
        self.assertEqual(sum(
            1 for event in service.list_events(run.run_id)
            if event.event_type == "tool.call"
        ), 2)
        finished = next(
            event for event in service.list_events(run.run_id)
            if event.event_type == "run.finished"
        )
        self.assertTrue(finished.payload["partial"])
        self.assertEqual(finished.payload["reason"], "repeated_tool_calls")

    def test_step_budget_ends_with_partial_answer(self):
        provider = SteppingProvider()
        runtime = AgentRuntime(self.store, self.tools, provider)
        service = AgentService(self.store, runtime)
        service.update_agent("assistant", AgentDefinitionUpdate(max_steps=2), 1)
        run = __import__("asyncio").run(service.run(
            "assistant",
            TaskRequest(message="steps", principal=self.principal, user_id=1),
        ))
        self.assertEqual(run.status, RunStatus.SUCCEEDED)
        self.assertEqual(run.result, "step summary")
        self.assertEqual(provider.calls, 3)
        finished = next(
            event for event in service.list_events(run.run_id)
            if event.event_type == "run.finished"
        )
        self.assertTrue(finished.payload["partial"])
        self.assertEqual(finished.payload["reason"], "step_budget")

    def test_cancelled_run_stops(self):
        run = self.store.create_run("assistant", 1, "hello")
        self.store.request_cancel(run.run_id)
        result = __import__("asyncio").run(self.runtime.execute(
            self.agents.definition("assistant"),
            TaskRequest(message="hello", principal=self.principal, user_id=1, run_id=run.run_id),
        ))
        self.assertEqual(result.stopped, "cancelled")
        self.assertEqual(self.store.get_run_any(run.run_id).status, RunStatus.CANCELLED)

    def test_schedule_create_list(self):
        schedule = self.agents.create_schedule(1, "assistant", "0 * * * *", {"message": "hi"})
        self.assertEqual(schedule.agent_id, "assistant")
        self.assertEqual(self.agents.list_schedules(1)[0].schedule_id, schedule.schedule_id)


class AgentApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        self.client_context = TestClient(create_app(self.settings))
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

    def test_agent_run_and_events(self):
        agents = self.client.get("/api/v1/agents")
        self.assertEqual(agents.status_code, 200)
        self.assertEqual(agents.json()[0]["name"], "assistant")
        run = self.client.post("/api/v1/agents/assistant/runs", json={
            "message": "hello",
        })
        self.assertEqual(run.status_code, 200)
        payload = run.json()
        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["result"], "Echo: hello")
        events = self.client.get(f"/api/v1/runs/{payload['run_id']}/events")
        self.assertEqual(events.status_code, 200)
        self.assertEqual(events.json()[0]["event_type"], "run.started")
        child = self.client.post(f"/api/v1/runs/{payload['run_id']}/subagents", json={
            "agent_id": "researcher",
            "message": "check sources",
        })
        self.assertEqual(child.status_code, 200)
        self.assertEqual(child.json()["agent_id"], "researcher")

    def test_agent_list_includes_stable_agent_id(self):
        listed: Response = self.client.get("/api/v1/agents")
        self.assertEqual(listed.status_code, 200)
        items: list[dict] = listed.json()
        self.assertTrue(items)
        for item in items:
            self.assertEqual(item["agent_id"], item["name"])
            detail: Response = self.client.get(
                f"/api/v1/agents/{item['name']}"
            )
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(
                detail.json()["agent"]["agent_id"],
                item["agent_id"],
            )

    def test_delete_single_and_all_conversations(self):
        first = self.client.post("/api/v1/conversations", json={"title": "One"})
        second = self.client.post("/api/v1/conversations", json={"title": "Two"})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        deleted = self.client.delete(
            f"/api/v1/conversations/{first.json()['id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["deleted"])
        remaining = self.client.get("/api/v1/conversations")
        self.assertEqual([item["id"] for item in remaining.json()],
                         [second.json()["id"]])
        missing = self.client.delete("/api/v1/conversations/does-not-exist")
        self.assertEqual(missing.status_code, 200)
        self.assertFalse(missing.json()["deleted"])
        cleared = self.client.delete("/api/v1/conversations")
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.json()["deleted"], 1)
        self.assertEqual(self.client.get("/api/v1/conversations").json(), [])

    def test_schedules(self):
        created = self.client.post("/api/v1/schedules", json={
            "agent_id": "assistant",
            "cron": "0 * * * *",
            "input": {"message": "morning"},
        })
        self.assertEqual(created.status_code, 200)
        listed = self.client.get("/api/v1/schedules")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()[0]["schedule_id"], created.json()["schedule_id"])


if __name__ == "__main__":
    unittest.main()
