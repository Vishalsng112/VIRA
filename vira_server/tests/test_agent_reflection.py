"""Reflection parsing and fallback tests."""

from __future__ import annotations

import asyncio
import json
import unittest

from vira_server.agent.contracts import AgentDefinition, TaskRequest, TaskStep
from vira_server.agent.reflection import Reflector
from vira_server.integrations.contracts import LLMResponse


class FakeProvider:
    def __init__(self, text: str) -> None:
        self.text = text

    async def chat(self, request):
        return LLMResponse(text=self.text, model="fake")


def definition() -> AgentDefinition:
    return AgentDefinition(
        name="reflection-test",
        description="test",
        prompt="unchanged",
        strategy="reflexion",
    )


class ReflectionTests(unittest.TestCase):
    def test_structured_reflection_is_parsed(self):
        payload = {
            "failure": "wrong tool arguments",
            "lesson": "pass the required text field",
        }
        reflector = Reflector(FakeProvider(json.dumps(payload)))
        result = asyncio.run(reflector.create(
            definition(),
            TaskRequest(message="question", user_id=1),
            "tool failed",
        ))
        self.assertEqual(result.failure, "wrong tool arguments")
        self.assertEqual(result.lesson, "pass the required text field")
        self.assertEqual(result.source, "model")

    def test_invalid_reflection_uses_fallback(self):
        reflector = Reflector(FakeProvider("not json"))
        result = asyncio.run(reflector.create(
            definition(),
            TaskRequest(message="question", user_id=1),
            "tool failed",
            steps=(TaskStep(index=0, tool="core.echo", error="bad args"),),
        ))
        self.assertEqual(result.source, "fallback")
        self.assertIn("different tool", result.lesson)

    def test_reflection_does_not_change_definition(self):
        agent = definition()
        reflector = Reflector(FakeProvider("not json"))
        asyncio.run(reflector.create(
            agent,
            TaskRequest(message="question", user_id=1),
            "failure",
        ))
        self.assertEqual(agent.prompt, "unchanged")


if __name__ == "__main__":
    unittest.main()
