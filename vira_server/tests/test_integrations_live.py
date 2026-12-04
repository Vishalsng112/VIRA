"""Gated live LLM provider tests."""

from __future__ import annotations

import asyncio
import os
import unittest

from vira_server.integrations.contracts import LLMMessage, LLMRequest, LLMRole
from vira_server.integrations.providers import (
    AnthropicProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
)


def _request(model: str) -> LLMRequest:
    return LLMRequest(
        model=model,
        messages=[LLMMessage(role=LLMRole.USER, content="Reply with the word OK.")],
        max_tokens=16,
    )


@unittest.skipUnless(os.environ.get("VIRA_TEST_OPENAI_BASE_URL"), "set OpenAI test env")
class OpenAILiveTests(unittest.TestCase):
    def test_live_chat(self):
        provider = OpenAICompatibleProvider(
            os.environ["VIRA_TEST_OPENAI_BASE_URL"],
            os.environ.get("VIRA_TEST_OPENAI_API_KEY", ""),
        )
        response = asyncio.run(provider.chat(
            _request(os.environ.get("VIRA_TEST_OPENAI_MODEL", "gpt-4o-mini"))
        ))
        self.assertTrue(response.text)
        self.assertEqual(response.provider, "openai")


@unittest.skipUnless(os.environ.get("VIRA_TEST_OLLAMA_BASE_URL"), "set Ollama test env")
class OllamaLiveTests(unittest.TestCase):
    def test_live_chat(self):
        provider = OllamaProvider(os.environ["VIRA_TEST_OLLAMA_BASE_URL"])
        response = asyncio.run(provider.chat(
            _request(os.environ.get("VIRA_TEST_OLLAMA_MODEL", "llama3.2"))
        ))
        self.assertTrue(response.text)
        self.assertEqual(response.provider, "ollama")


@unittest.skipUnless(os.environ.get("VIRA_TEST_ANTHROPIC_API_KEY"), "set Anthropic test env")
class AnthropicLiveTests(unittest.TestCase):
    def test_live_chat(self):
        provider = AnthropicProvider(os.environ["VIRA_TEST_ANTHROPIC_API_KEY"])
        response = asyncio.run(provider.chat(
            _request(os.environ.get(
                "VIRA_TEST_ANTHROPIC_MODEL",
                "claude-3-5-haiku-latest",
            ))
        ))
        self.assertTrue(response.text)
        self.assertEqual(response.provider, "anthropic")


if __name__ == "__main__":
    unittest.main()
