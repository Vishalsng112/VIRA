"""Reviewer parsing and fallback tests."""

from __future__ import annotations

import asyncio
import json
import unittest

from vira_server.agent.contracts import AgentDefinition, TaskRequest, TaskStep
from vira_server.agent.reviewer import Reviewer
from vira_server.integrations.contracts import LLMResponse


class FakeProvider:
    def __init__(self, text: str) -> None:
        self.text = text

    async def chat(self, request):
        return LLMResponse(text=self.text, model="fake")


def definition() -> AgentDefinition:
    return AgentDefinition(
        name="reviewer-test",
        description="test",
        prompt="test",
        strategy="review",
    )


class ReviewerTests(unittest.TestCase):
    def test_structured_review_is_parsed(self):
        payload = {
            "passed": False,
            "issues": ["answer is unsupported"],
            "required_fixes": ["cite the evidence"],
            "summary": "missing citation",
        }
        reviewer = Reviewer(FakeProvider(json.dumps(payload)))
        result = asyncio.run(reviewer.review(
            definition(),
            TaskRequest(message="question", user_id=1),
            "draft answer",
        ))
        self.assertFalse(result.passed)
        self.assertEqual(result.issues, ("answer is unsupported",))
        self.assertEqual(result.required_fixes, ("cite the evidence",))
        self.assertEqual(result.source, "model")

    def test_invalid_review_uses_deterministic_fallback(self):
        reviewer = Reviewer(FakeProvider("not json"))
        result = asyncio.run(reviewer.review(
            definition(),
            TaskRequest(message="question", user_id=1),
            "answer",
        ))
        self.assertTrue(result.passed)
        self.assertEqual(result.source, "fallback")

    def test_empty_answer_fails_fallback(self):
        reviewer = Reviewer(FakeProvider("not json"))
        result = asyncio.run(reviewer.review(
            definition(),
            TaskRequest(message="question", user_id=1),
            " ",
        ))
        self.assertFalse(result.passed)
        self.assertIn("the answer is empty", result.issues)

    def test_tool_failure_fails_fallback(self):
        reviewer = Reviewer(FakeProvider("not json"))
        result = asyncio.run(reviewer.review(
            definition(),
            TaskRequest(message="question", user_id=1),
            "answer",
            steps=(TaskStep(index=0, tool="core.echo", error="failed"),),
        ))
        self.assertFalse(result.passed)
        self.assertIn("tool failures", result.issues[0])


if __name__ == "__main__":
    unittest.main()
