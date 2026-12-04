"""Structured planner and plan persistence tests."""

from __future__ import annotations

import asyncio
import json
import unittest

from vira_server.agent.contracts import AgentDefinition, TaskRequest
from vira_server.agent.planner import PlanError, Planner
from vira_server.integrations.contracts import LLMResponse
from vira_server.tools.packs import build_builtin_registry


class FakeProvider:
    def __init__(self, text: str) -> None:
        self.text = text

    async def chat(self, request):
        return LLMResponse(text=self.text, model="fake")


def definition() -> AgentDefinition:
    return AgentDefinition(
        name="planner-test",
        description="test",
        prompt="test",
        strategy="plan_execute",
        max_steps=6,
    )


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.tools = build_builtin_registry().list_tools()

    def test_model_plan_is_parsed_and_ordered(self):
        payload = {
            "goal": "answer the question",
            "steps": [
                {
                    "step_id": "a",
                    "goal": "inspect",
                    "tools": ["core.echo", "missing.tool"],
                },
                {
                    "step_id": "b",
                    "goal": "answer",
                    "depends_on": ["a"],
                },
            ],
        }
        planner = Planner(
            FakeProvider(json.dumps(payload)),
            self.tools,
        )
        plan = asyncio.run(planner.create(
            definition(),
            TaskRequest(message="question", user_id=1),
        ))
        self.assertEqual(plan.source, "model")
        self.assertEqual(
            [step.step_id for step in planner.ordered_steps(plan)],
            ["a", "b"],
        )
        self.assertEqual(plan.steps[0].tools, ("core.echo",))

    def test_invalid_model_output_falls_back(self):
        planner = Planner(FakeProvider("not json"), self.tools)
        plan = asyncio.run(planner.create(
            definition(),
            TaskRequest(message="question", user_id=1),
        ))
        self.assertEqual(plan.source, "fallback")
        self.assertGreaterEqual(len(plan.steps), 2)

    def test_dependency_cycle_falls_back(self):
        payload = {
            "goal": "cycle",
            "steps": [
                {"step_id": "a", "goal": "a", "depends_on": ["b"]},
                {"step_id": "b", "goal": "b", "depends_on": ["a"]},
            ],
        }
        planner = Planner(FakeProvider(json.dumps(payload)), self.tools)
        plan = asyncio.run(planner.create(
            definition(),
            TaskRequest(message="question", user_id=1),
        ))
        self.assertEqual(plan.source, "fallback")

    def test_ordered_steps_rejects_unknown_dependency(self):
        planner = Planner(FakeProvider(""), self.tools)
        plan = planner.fallback("question")
        plan.steps[0] = plan.steps[0].model_copy(
            update={"depends_on": ("missing",)}
        )
        with self.assertRaises(PlanError):
            planner.ordered_steps(plan)


if __name__ == "__main__":
    unittest.main()
