"""Deterministic LLM provider for the initial runtime slice."""

from __future__ import annotations

from vira_server.integrations.contracts import LLMMessage, LLMRequest, LLMResponse, LLMRole


class EchoProvider:
    def __init__(self, model: str = "echo") -> None:
        self.model = model

    async def chat(self, request: LLMRequest) -> LLMResponse:
        messages = [
            message.content
            for message in request.messages
            if message.role is LLMRole.USER
        ]
        text = messages[-1] if messages else ""
        return LLMResponse(
            text=f"Echo: {text}",
            model=request.model or self.model,
            provider="echo",
        )

    async def stream(self, request: LLMRequest):
        response = await self.chat(request)
        for index in range(0, len(response.text), 16):
            yield response.text[index:index + 16]
